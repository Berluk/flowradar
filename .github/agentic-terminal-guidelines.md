# Wytyczne dla Agentic AI — Praca z Terminalem (macOS / PyCharm / JetBrains)

## Problem
Terminal wbudowany w PyCharm/JetBrains (i ogólnie terminale IDE) **zamraża się** gdy agent
próbuje wykonać wieloliniowe komendy przez:
- heredoc (`<< 'EOF' ... EOF`)
- wieloliniowe `python3 -c "..."`
- bardzo długie pipe-chainy

Objawia się to brakiem outputu — terminal czeka na domknięcie bloku i nic nie zwraca.

---

## Zasady Obowiązkowe dla Agenta

### ✅ ZAWSZE tak — bezpieczne wzorce

#### 1. Pisanie plików — przez `insert_edit_into_file` / `replace_string_in_file`
Nigdy nie używaj heredoc do zapisu plików. Zawsze używaj narzędzi edycji IDE.

```
# DOBRZE: narzędzie insert_edit_into_file lub replace_string_in_file
# ŹLE: cat > plik.py << 'EOF' ... EOF
```

#### 2. Komendy terminalowe — krótkie, jednolinijkowe
Każda komenda terminala musi być **jedną linią** lub łańcuchem `&&`.

```bash
# DOBRZE
cd /Users/lukasz/finra && npm run build 2>&1 | tail -20

# DOBRZE
python3 -m pytest tests/integration/ -m integration -v --tb=short 2>&1 | head -50

# ŹLE — heredoc BLOKUJE terminal
python3 << 'EOF'
print("hello")
EOF
```

#### 3. Skrypty Python — zapisz do pliku, potem uruchom
Gdy potrzebujesz uruchomić wieloliniowy kod Python, najpierw zapisz go do pliku
przez `insert_edit_into_file`, potem uruchom jedną komendą.

```bash
# DOBRZE:
# Krok 1: insert_edit_into_file → /tmp/agent_script.py
# Krok 2: python3 /tmp/agent_script.py

# ŹLE:
python3 - << 'PYEOF'
import os
print(os.getcwd())
PYEOF
```

#### 4. Odblokowywanie zamrożonego terminala — AppleScript
Gdy terminal przestaje odpowiadać (brak outputu przez >5s), odblokuj przez:

```bash
osascript -e 'tell application "Terminal" to do script "echo ready"'
```

Ta komenda otwiera nowy tab w Terminal.app i odblokowuje sesję agenta w IDE.

#### 5. Weryfikacja że terminal żyje — przed długimi operacjami
Przed każdą złożoną operacją sprawdź czy terminal odpowiada:

```bash
echo "ping_$(date +%s)"
```

Jeśli brak outputu w ciągu 3s — uruchom AppleScript recovery (punkt 4).

#### 6. Długie outputy — zawsze przycinaj
Każda komenda która może zwrócić dużo danych MUSI mieć `| head -N` lub `| tail -N`.

```bash
# DOBRZE
npm run build 2>&1 | tail -20
pytest tests/ -v 2>&1 | tail -40
cat plik.log | tail -50

# ŹLE — może zawiesić terminal na dużym outputcie
npm run build
pytest tests/ -v
```

#### 7. Procesy w tle — zawsze `isBackground: true`
Serwery, watchery, długotrwałe procesy MUSZĄ być uruchamiane z `isBackground: true`.

```bash
# DOBRZE: make start z isBackground=true
# ŹLE: make start z isBackground=false — blokuje terminal na zawsze
```

---

## Kolejność Działań przy Edycji Plików

1. **Czytaj** plik przez `read_file` (znaj kontekst przed edycją)
2. **Edytuj** przez `replace_string_in_file` (preferowane) lub `insert_edit_into_file`
3. **Waliduj** przez `get_errors` (sprawdź błędy kompilatora w IDE)
4. **Testuj** przez terminal jednolinijkową komendą z `| tail -N`

**Nigdy** nie zapisuj pliku przez terminal (heredoc, echo redirect, python -c).

---

## Struktura Projektu — Szybka Referencja

```
/Users/lukasz/finra/
├── whale_pool_feed.py          # Główny silnik — dual-stream tiered CVD
├── whale_pool_feed_legacy.py   # Legacy — weighted CVD v1
├── bulk_udpate_db_data.py      # Bulk CSV ingestion (make build / buildall)
├── lake_integrity.py           # Post-ingest integrity runner (auto po każdym upload)
├── backend/
│   ├── main.py
│   ├── routers/                # FastAPI routers (analysis, lake, history)
│   └── services/               # Service wrappers (whale_main, whale_legacy)
├── frontend/
│   └── src/
│       ├── views/              # MainView, LegacyView, HistoryView, GuideView
│       ├── components/         # CsvUpload, IntegrityPanel, LiveTerminal, ...
│       ├── stores/             # analysisStore.ts (Pinia)
│       └── i18n/               # en.ts, pl.ts
├── tests/
│   ├── main/                   # Testy jednostkowe whale_pool_feed
│   ├── legacy/                 # Testy jednostkowe whale_pool_feed_legacy
│   └── integration/            # Testy integralności lake (CSV vs parquet)
└── dark_pool_feed/             # Surowe pliki CSV (dp-eod-report-YYYY-MM-DD.csv)
```

---

## Komendy Ratunkowe — Cheatsheet

| Sytuacja | Komenda |
|---|---|
| Terminal zamrożony | `osascript -e 'tell application "Terminal" to do script "echo ready"'` |
| Sprawdź czy terminal żyje | `echo "ping_$(date +%s)"` |
| Build frontend | `cd /Users/lukasz/finra/frontend && npm run build 2>&1 \| tail -20` |
| Testy jednostkowe | `cd /Users/lukasz/finra && source env/bin/activate && python -m pytest tests/main/ tests/legacy/ -v --tb=short 2>&1 \| tail -30` |
| Testy integracyjne | `cd /Users/lukasz/finra && source env/bin/activate && python -m pytest tests/integration/ -m integration -v 2>&1 \| tail -30` |
| Weryfikacja lake | `cd /Users/lukasz/finra && source env/bin/activate && python lake_integrity.py 2>&1` |
| Start aplikacji | `make start` (z isBackground=true) |

---

## TL;DR dla Agenta

1. **Plik → zawsze przez narzędzia IDE**, nigdy przez terminal
2. **Terminal → tylko jednolinijkowe komendy** z `| tail -N`
3. **Heredoc → NIGDY** — blokuje terminal w PyCharm/JetBrains
4. **Zamrożony terminal → `osascript`** recovery
5. **Długie procesy → `isBackground: true`**

