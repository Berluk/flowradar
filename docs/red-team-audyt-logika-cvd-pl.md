# Red Team Audyt — Logika Dark Pool CVD Swing Model

**Data:** 2026-04-09
**Zakres:** `whale_pool_feed.py` — mikrostruktura rynku, statystyka, psychologia instytucjonalna
**Perspektywa:** Lead Quantitative Researcher, firma HFT (NYSE/NASDAQ)

---

## Podsumowanie

Architektura jest znacząco powyżej poziomu amatorskiego. Wielowarstwowe przechowywanie CVD, dynamiczne progi szumu oparte na ADV i separacja dwóch strumieni to autentyczne decyzje projektowe chroniące alfę. Niemniej znaleziono **siedem strukturalnych podatności**, które będą generować fałszywe sygnały — część z nich krytyczna dla strategii swingowej.

---

## 1. KIERUNEK BLOCK CVD — Paradoks `average_price_trade`

### Co zostało zrobione dobrze
`average_price_trade` prawidłowo przeniesiony do `NEUTRAL_VOL_ONLY` — cena ≈ VWAP z definicji rozliczenia, więc kierunek jest nieokreślony.

### Co cię zniszczy
`contingent_trade` i `derivative_priced` nadal są w strumieniu BLOCK, a ich kierunek jest klasyfikowany przez `price > daily_vwap`. To ma krytyczną wadę:

Dzienny VWAP jest obliczany **wyłącznie z intraday dark pool prints** (linie 214–225 w `whale_pool_feed.py`):

```python
vwap = (
    df_raw.filter(pl.col("stream") == "INTRADAY")
    .group_by(["ticker", "date"]).agg(...)
)
```

To jest **dark pool VWAP**, nie VWAP ze skonsolidowanego tape'a. Dark pool prints to obciążona próba całkowitego flow — skośność w kierunku midpointu i pasywnych realizacji. VWAP jest systematycznie niższy niż prawdziwy skonsolidowany VWAP w dniach wzrostowych i wyższy w dniach spadkowych, bo agresywne lit-market prints, które pchają cenę, są wykluczone.

**Konsekwencja:** W dniu +2% wzrostu, DP-only VWAP jest opóźniony względem skonsolidowanego VWAP. Block prints po prawdziwym VWAP zostają sklasyfikowane jako `BUY_SIDE` (price > niski_vwap) mimo że są neutralne. **To tworzy systematyczny bullish bias w DP_CVD_Block w dniach wzrostowych i bearish bias w dniach spadkowych.** Sygnał „blokowy" częściowo po prostu odzwierciedla trend cenowy — niszcząc dokładnie ten sygnał dywergencji, który jest celem głównym.

### Poprawka
Obliczaj VWAP z Yahoo Finance OHLCV jako proxy dla skonsolidowanego VWAP:

$$VWAP_{skonsolidowany} \approx \frac{High + Low + Close}{3}$$

Ta „cena typowa" to dobrze znany proxy, eliminujący bias próbki dark-pool-only. Porównuj cenę bloku z tym, nie z DP-computed VWAP. Niedoskonały, ale znacznie mniej obciążony niż VWAP liczony wyłącznie z dark pooli.

---

## 2. LEE-READY NA DANYCH EOD — Walka z duchami

### Główny problem
Lee-Ready (1991) klasyfikuje kierunek transakcji porównując cenę z midpointem NBBO. Oryginalny paper zakłada **sekwencyjne dane tick-by-tick**, gdzie NBBO jest współczesny z transakcją.

Dane tutaj to **agregaty EOD**. `nbbo_bid` i `nbbo_ask` w CSV to snapshoty — prawdopodobnie NBBO **w momencie printu**, ale nie ma gwarancji uporządkowania czasowego w obrębie dnia. Dwa printy po $100.05 mogły mieć zupełnie różne NBBO o 10:02 i 15:47. Traktowane są identycznie.

**Co gorsza:** Dla dark pool prints konkretnie, NBBO to **cena referencyjna** (dark poole muszą realizować na lub w ramach NBBO). Oznacza to, że transakcje dark pool mechanicznie grupują się wokół midpointu z powodu regulacji (Rule 606 / NMS). Lee-Ready sklasyfikuje ~50% transakcji jako `dir_intraday = 0` (na midpoincie), a pozostały sygnał kierunkowy jest zdominowany przez **po której stronie midpointu print akurat wylądował** — często determinowane przez sub-penny price improvement, nie przez intencję instytucji.

Kod to potwierdza — midpoint prints są liczone jako „passive volume":
```python
pl.when(
    (pl.col("stream") == "INTRADAY")
    & (pl.col("dir_intraday") == 0)
    & (pl.col("trade_value") >= TIER_HARD_FLOOR_USD)
)
.then(pl.col("size").cast(pl.Float64))
```

### Co to oznacza dla P&L
W typowy dzień ~60-70% wolumenu dark pool realizuje się w spreadzie. Intraday CVD budowane jest na pozostałych 30-40%, które lądują na bid lub ask — a nawet te są skażone przez programy sub-penny price improvement (retailowi wholesalerzy jak Citadel/Virtu realizują at-or-better-than NBBO specjalnie żeby wyglądać jako „buy side" kiedy faktycznie internalizują sell flow).

**Intraday CVD ma znacząco gorszy stosunek sygnał-do-szumu niż założono.** Strumień block CVD wykonuje większość prawdziwej pracy.

### Poprawka
1. **Zmniejsz wagę intraday CVD w sygnale łączonym.** Obecnie: `DP_Weighted_Net_CVD = Intraday + Block` — równa waga. Rozważ:

$$CVD_{łączony} = \alpha \cdot CVD_{intraday} + (1 - \alpha) \cdot CVD_{block}, \quad \alpha \in [0.3, 0.5]$$

Przetestuj α na istniejących 42 sesjach.

2. **Dodaj filtr szerokości spreadu.** Gdy `nbbo_ask - nbbo_bid` jest bardzo wąski (< 1 cent), kierunek Lee-Ready to szum. Ufaj klasyfikacji kierunkowej tylko gdy spread > mediany spreadu dla danego tickera.

---

## 3. OPEX / WITCHING FRIDAY — Brakujący filtr kalendarza

### Martwy punkt
Klasyfikator reżimów i obliczanie CVD mają **zerową świadomość wygasania opcji**. W miesięczny OPEX (3. piątek) i szczególnie kwartalny witching (marzec/czerwiec/wrzesień/grudzień), wolumen dark pool skacze o 40-80% z powodu:

- **Rozwijanie hedgu delta** — Market makerzy, którzy byli short gamma przez cały miesiąc, agresywnie hedgują/odhedgowują przez dark poole. To generuje masywny wolumen z **zerowym zamiarem kierunkowym** — jest mechaniczny, nie dyskrecjonalny.
- **Zarządzanie ryzykiem pin** — Blisko max-pain strikes, MM realizują duże pozycje offsetujące przez dark poole do zarządzania ich księgą. To wygląda jak „akumulacja" lub „dystrybucja" w CVD, ale to ubezpieczenie portfela, nie budowanie pozycji.
- **Rebalansowanie indeksów** — Przepływy kreacji/redempcji ETF w dniach kwartalnego rebalansowania przepływają intensywnie przez dark poole. Masywny wolumen, zero alfy.

**Model odczyta tydzień OPEX jako „SWING ACCUMULATION" lub „SWING DISTRIBUTION" w zależności od tego, po której stronie VWAP wylądował hedgingowy flow.** To fabryka fałszywych pozytywów.

Uwaga: `opex_calendar.py` istnieje w repo — ale nigdy nie jest importowany ani referencjonowany w `whale_pool_feed.py`.

### Kwantyfikacja wpływu
Zakres dat: 2026-02-02 → 2026-04-08 = ~45 sesji. Miesięczny OPEX wypadł 20 lut, 20 mar, 17 kwi. Kwartalny witching był 20 mar. **Co najmniej 3-4 sesje (7-9% datasetu) są skażone bezdrunkowym flow hedgingowym** — a otaczające dni (T-2 do T+1 wokół OPEX) też są dotknięte dostosowaniami pozycjonowania gamma.

### Poprawka
```python
# Proponowane: współczynnik tłumienia OPEX
# W OPEX ±1 dzień, skaluj wkład CVD przez 0.3-0.5x
# W kwartalny witching ±1 dzień, skaluj przez 0.2x
# To zachowuje dane w lake, ale redukuje ich wagę w oknach kroczących
opex_weight = 1.0  # normalny dzień
if is_opex_window(date):
    opex_weight = 0.3
elif is_quarterly_witching_window(date):
    opex_weight = 0.2
```

Stosuj tę wagę **w czasie analizy** (w `analyze_quantamental_flow`), nie przy ingestion — spójne z filozofią projektową nieuszzkadzania danych w lake.

---

## 4. SYGNAŁ DYWERGENCJI — Statystycznie nieokreślony

### Aktualna logika dywergencji (linie 656–672):
```python
if price_change_20d < -1.0 and cvd_sum_20d > 0 and structural_cvd_20d > 0:
    print("⚠️  BULLISH DIVERGENCE: ...")
```

### Trzy problemy

**A. Próg -1% jest arbitralny i nie jest dostosowany do zmienności.**
Ruch -1% na SPY (14% rocznej zmienności) to zdarzenie 0.8σ. Ruch -1% na MARA (90% zmienności) to zdarzenie 0.12σ — ledwo szum. Poprawka:

$$\text{próg} = k \cdot \sigma_{20D}, \quad k \in [-0.5, -1.0]$$

**B. Brak testu istotności statystycznej na CVD.**
"CVD > 0" może oznaczać +1 akcję lub +10M akcji. CVD nie jest normalizowane przez własny rozkład historyczny. CVD +50 000 akcji na AAPL (200M dziennego wolumenu) jest bez znaczenia. Na micro-capie z 500K dziennego wolumenu — to jest teza.

Normalizacja:

$$z_{CVD} = \frac{CVD_{20D} - \mu_{CVD,60D}}{\sigma_{CVD,60D}}$$

Odpalaj sygnał dywergencji tylko gdy $z_{CVD} > 1.5$ i $z_{cena} < -1.0$.

**C. Brak analizy base rate.**
Jak często sygnał „bullish divergence" odpala? Jeśli odpala na 30% wszystkich okien 20D, nie ma edge'u — opisuje zwykły szum rynkowy. Wymagane sprawdzenie:

$$P(\text{cena rośnie w kolejnych 20D} \mid \text{bullish divergence}) \quad \text{vs} \quad P(\text{cena rośnie w kolejnych 20D} \mid \text{brak sygnału})$$

Beta engine ma `validate_cvd_predictiveness()` obliczający korelację Spearmana na block CVD — rozszerz to na sygnał dywergencji specyficznie.

---

## 5. WSKAŹNIK DOMINACJI — PROBLEM MIANOWNIKA

### Aktualna formuła (linia 546):
```python
df["DP_Dominance_Pct"] = (df["DP_Total_Vol_Raw"] / df["Public_Total_Vol"]) * 100
```

### Problem
`Public_Total_Vol` to wolumen Yahoo Finance = **wolumen skonsolidowanego tape'a** (giełdy lit + dark poole + TRF). Wolumen dark pool jest już **zawarty** w liczbie Yahoo. Wskaźnik dominacji to:

$$Dom = \frac{V_{DP}}{V_{DP} + V_{lit}} \quad \checkmark$$

To jest matematycznie poprawne (odnotowane w komentarzu w kodzie). **Jednak** `DP_Total_Vol_Raw` to tylko wolumen z **źródła danych CSV** — to nie jest całkowity wolumen dark pool. To podzbiór, który raportuje dostawca danych. Różne venue ATS mają różne raportowanie. Licznik to próba wolumenu dark pool, a mianownik to całkowity wolumen skonsolidowany.

**Konsekwencja:** Metryka „dominacji" to tak naprawdę „udział DP raportowany przez dostawcę danych". Dzienne wahania tego wskaźnika mogą odzwierciedlać **zmiany w tym, które venue raportowały** lub **opóźnienia w raportowaniu TRF**, nie faktyczne zmiany w aktywności instytucjonalnej dark pool.

### Kiedy to zabije
Jeśli dostawca danych doda nowe venue ATS w środku datasetu, dominacja skacze z dnia na dzień — fałszywa zmiana reżimu. Jeśli venue'a ma problemy z raportowaniem przez 2 dni, dominacja spada — fałszywy sygnał dystrybucji.

### Poprawka
Używaj dominacji jako metryki **relatywnej**, nie absolutnej. Zamień stały próg `min_dom` na z-score:

$$z_{dom} = \frac{Dom_t - \overline{Dom}_{60D}}{\sigma_{Dom,60D}}$$

Istniejący `Dynamic_Dom_Threshold` (90% średniej 30D) częściowo to adresuje, ale 30D to za krótko — jeden tydzień OPEX zaburza średnią. Używaj minimum 60D.

---

## 6. ŚLEPOTA NA SPOOFING / WASH TRADING

### Czego zupełnie brakuje w modelu
Model nie posiada **żadnej obrony przed sfałszowanymi lub zmanipulowanymi dark pool prints**. Konkretne wektory ataku:

**A. Opóźnione/skorygowane printy.** Filtr `.C` (cancel) działa, ale skorygowane printy, które przychodzą następnego dnia, tworzą fantomowy wolumen z niewłaściwą datą. Deduplikacja używa `keep="last"` na `[ticker, date]` — to obsługuje duplikaty wierszy w lake, ale nie duplikaty **transakcji w ramach jednego dziennego CSV**.

**B. Skażenie closing cross.** Aukcja zamknięcia NYSE/NASDAQ (16:00) generuje masywny wolumen po cenie zamknięcia. Część tego przepływa przez dark poole jako „closing cross" printy. Są one bezdrunkowe (dopasowane aukcyjnie), ale Lee-Ready sklasyfikuje je jako kierunkowe na podstawie close-vs-midpoint. W dniach gdzie close jest powyżej VWAP, cały wolumen closing cross zostaje otagowany jako BUY — wzmacniając problem echa trendu z Punktu 1.

**C. Self-matching / wash prints.** Niektórzy broker-dealerzy internalizują obie strony transakcji i raportują to jako wolumen dark pool. Wolumen jest realny w sensie TRF, ale ma zerową informację kierunkową. Tego nie można odfiltrować z danych EOD, ale trzeba wiedzieć, że zawyża `DP_Total_Vol_Raw` bez dodawania sygnału.

### Częściowa poprawka
Dodaj **filtr godziny zamknięcia**. Jeśli CSV ma timestampy (choćby przybliżone), wyklucz lub obniż wagę printów w ostatnich 15 minutach (15:45-16:00). Jeśli brak timestampów: zaakceptuj to jako znane ograniczenie i udokumentuj w scoringu pewności reżimu.

---

## 7. STREAK REŻIMU — BIAS PRZEŻYWALNOŚCI W MAŁYCH PRÓBACH

### Aktualna logika streaka:
```python
regime_series = df["Swing_Regime"].values[::-1]
_diff_mask = np.not_equal(regime_series, current_regime)
regime_streak = int(np.argmax(_diff_mask)) if bool(_diff_mask.any()) else len(regime_series)
```

Z zaledwie **42 sesjami** w lake, „streak 10 sesji" pokrywa 24% całego datasetu. To nie jest statystycznie znaczące dla klasyfikacji reżimu. Nie da się rozróżnić pomiędzy:
- Autentyczną instytucjonalną akumulacją przez 2 tygodnie
- 2-tygodniowym okresem, w którym bias VWAP i skażenie OPEX akurat się zbiegły

### Minimalny viable dataset
Dla modelu reżimowego z oknem kroczącym 5D/20D, potrzeba **minimum 250 sesji (1 rok)** żeby mieć sensowną moc statystyczną. Przy 42 sesjach, okno 20D ma dokładnie 2.1 niezależnych próbek. Każdy backtest na tym datasecie ma przedział ufności szerszy niż sam sygnał.

**To nie jest fix w kodzie — to fundamentalne ograniczenie.** Udokumentuj to i nie ufaj klasyfikacjom reżimowym dopóki nie zbierzesz 6+ miesięcy danych.

---

## Podsumowanie — Poprawki uszeregowane priorytetowo

| # | Podatność | Waga | Złożoność poprawki | Wpływ na fałszywe pozytywy |
|---|---|---|---|---|
| 1 | DP-only VWAP obciąża Block CVD | **KRYTYCZNA** | Niska — użyj HLC/3 z Yahoo | Eliminuje echo trendu w głównym sygnale |
| 3 | OPEX/witching niefiltrowany | **WYSOKA** | Niska — `opex_calendar.py` już istnieje | Usuwa 7-9% skażonych sesji |
| 4 | Progi dywergencji niedostosowane do vol | **WYSOKA** | Średnia — dodaj normalizację z-score | Eliminuje fałszywe dywergencje na high-beta |
| 2 | Lee-Ready na EOD dark pool jest słaby | **ŚREDNIA** | Niska — waga intraday CVD na 0.3-0.5x | Redukuje szum w CVD łączonym |
| 5 | Wskaźnik dominacji = artefakt próby | **ŚREDNIA** | Niska — przejdź na 60D z-score | Zapobiega fałszywym zmianom reżimu z powodu zmian pokrycia danych |
| 6 | Closing cross / opóźnione printy | **NISKA** | Trudna — wymaga danych z timestampami | Zaakceptuj jako znane ograniczenie |
| 7 | Próba 42 sesji | **NISKA** | Brak — czas to rozwiąże | Nie ufaj za bardzo do 250+ sesji |

Poprawki 1 i 3 mają najwyższy ROI — minimalne zmiany kodu, maksymalna redukcja fałszywych pozytywów. Zacznij od nich.
