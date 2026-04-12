<script setup lang="ts">
/**
 * GuideView.vue — Interactive "How to Read" guide for WhalePool output.
 * Explains every field, regime, divergence alert and CVD tier from the tear sheet.
 */
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  BookOpen, TrendingUp, TrendingDown, Activity, BarChart2,
  Layers, AlertTriangle, CheckCircle, Minus, ChevronDown, ChevronUp,
  Info, Zap, Fish, Eye, Filter, Database, Bot, MessageSquare, BriefcaseBusiness
} from 'lucide-vue-next'

const { locale } = useI18n()

// ── Collapsible sections ──────────────────────────────────────────────────────
const open = ref<Record<string, boolean>>({
  assistant: false,
  workflow: true,
  summary: true,
  divergence: false,
  regimes: false,
  tiers: false,
  sessions: false,
  tips: false,
})
function toggle(key: string) { open.value[key] = !open.value[key] }

// ── Content (EN + PL) ─────────────────────────────────────────────────────────
const t = (en: string, pl: string) => locale.value === 'pl' ? pl : en
</script>

<template>
  <div class="space-y-4 max-w-5xl mx-auto">

    <!-- Header -->
    <div class="flex items-center gap-4">
      <div class="w-12 h-12 rounded-2xl bg-accent-cyan/10 flex items-center justify-center shrink-0">
        <BookOpen class="w-6 h-6 text-accent-cyan" />
      </div>
      <div>
        <h1 class="text-2xl font-bold text-white">
          {{ t('How to Read WhalePool', 'Jak czytać WhalePool') }}
        </h1>
        <p class="text-sm text-gray-500 mt-0.5">
          {{ t(
            'Complete guide to interpreting dark pool institutional flow signals',
            'Kompletny przewodnik interpretacji sygnałów przepływów instytucjonalnych'
          ) }}
        </p>
      </div>
    </div>

    <!-- Quick-start banner -->
    <div class="panel-glass-cyan p-5 rounded-2xl">
      <div class="flex items-start gap-3">
        <Zap class="w-5 h-5 text-accent-cyan shrink-0 mt-0.5" />
        <div class="space-y-1 text-sm">
          <p class="font-semibold text-white">{{ t('Quick Start', 'Szybki Start') }}</p>
          <p class="text-gray-400">
            {{ t(
              '1 · Upload today\'s CSV (dark pool EOD report) → 2 · Enter ticker → 3 · Read the terminal output and chart',
              '1 · Wgraj dzisiejszy CSV (raport EOD dark pool) → 2 · Wpisz ticker → 3 · Odczytaj output terminala i wykres'
            ) }}
          </p>
          <p class="text-gray-500 text-xs mt-2">
            {{ t(
              'Minimum reliable history: 60 sessions (~3 months). Below that, Rolling 20D CVD is unstable.',
              'Minimalna wiarygodna historia: 60 sesji (~3 miesiące). Poniżej — Rolling 20D CVD jest niestabilny.'
            ) }}
          </p>
        </div>
      </div>
    </div>

    <!-- ── SECTION 1: Workflow ─────────────────────────────────────────────── -->
    <div class="panel overflow-hidden">
      <button class="w-full flex items-center justify-between px-5 py-4 hover:bg-surface-700/30 transition-colors" @click="toggle('workflow')">
        <div class="flex items-center gap-3">
          <Database class="w-5 h-5 text-accent-cyan" />
          <span class="font-semibold text-white">{{ t('Data Workflow', 'Przepływ Danych') }}</span>
        </div>
        <component :is="open.workflow ? ChevronUp : ChevronDown" class="w-4 h-4 text-gray-500" />
      </button>
      <div v-if="open.workflow" class="px-5 pb-5 space-y-3 border-t border-border-subtle pt-4">
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div class="bg-surface-700/50 rounded-xl p-4 space-y-2">
            <div class="w-8 h-8 rounded-lg bg-blue-500/10 flex items-center justify-center">
              <span class="text-blue-400 font-bold text-sm">1</span>
            </div>
            <p class="font-semibold text-white text-sm">{{ t('Upload CSV', 'Wgraj CSV') }}</p>
            <p class="text-xs text-gray-500">
              {{ t(
                'Daily EOD dark pool report. One file = one trading day for all tickers.',
                'Dzienny raport EOD dark pool. Jeden plik = jeden dzień handlowy dla wszystkich tickerów.'
              ) }}
            </p>
            <div class="mt-2 px-2 py-1 bg-black/30 rounded font-mono text-xs text-gray-400">dp-eod-report-YYYY-MM-DD.csv</div>
          </div>
          <div class="bg-surface-700/50 rounded-xl p-4 space-y-2">
            <div class="w-8 h-8 rounded-lg bg-accent-cyan/10 flex items-center justify-center">
              <span class="text-accent-cyan font-bold text-sm">2</span>
            </div>
            <p class="font-semibold text-white text-sm">{{ t('Data Lake', 'Data Lake') }}</p>
            <p class="text-xs text-gray-500">
              {{ t(
                'CSV is parsed, aggregated into tiered CVD buckets, deduplicated, and stored in Parquet format.',
                'CSV jest parsowany, agregowany w tiery CVD, deduplikowany i zapisywany w formacie Parquet.'
              ) }}
            </p>
            <div class="mt-2 px-2 py-1 bg-black/30 rounded font-mono text-xs text-gray-400">whale_pool_lake.parquet</div>
          </div>
          <div class="bg-surface-700/50 rounded-xl p-4 space-y-2">
            <div class="w-8 h-8 rounded-lg bg-emerald-500/10 flex items-center justify-center">
              <span class="text-emerald-400 font-bold text-sm">3</span>
            </div>
            <p class="font-semibold text-white text-sm">{{ t('Analyze Ticker', 'Analiza Tickera') }}</p>
            <p class="text-xs text-gray-500">
              {{ t(
                'Enter ticker → system pulls lake data + Yahoo Finance context → computes CVD, regimes, divergences → chart.',
                'Wpisz ticker → system pobiera dane z lake + kontekst Yahoo Finance → oblicza CVD, reżimy, dywergencje → wykres.'
              ) }}
            </p>
            <div class="mt-2 px-2 py-1 bg-black/30 rounded font-mono text-xs text-gray-400">NVDA · min_dom 15%</div>
          </div>
        </div>
      </div>
    </div>

    <!-- ── SECTION 2: Summary Fields ──────────────────────────────────────── -->
    <div class="panel overflow-hidden">
      <button class="w-full flex items-center justify-between px-5 py-4 hover:bg-surface-700/30 transition-colors" @click="toggle('summary')">
        <div class="flex items-center gap-3">
          <BarChart2 class="w-5 h-5 text-accent-cyan" />
          <span class="font-semibold text-white">{{ t('🎯 WHALE FLOW SUMMARY — All Fields', '🎯 WHALE FLOW SUMMARY — Wszystkie Pola') }}</span>
        </div>
        <component :is="open.summary ? ChevronUp : ChevronDown" class="w-4 h-4 text-gray-500" />
      </button>
      <div v-if="open.summary" class="border-t border-border-subtle">
        <div class="divide-y divide-border-subtle">

          <!-- Current regime -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20">
            <div class="col-span-4">
              <p class="font-mono text-xs text-accent-cyan">Current regime</p>
              <p class="text-xs text-gray-600 mt-0.5">{{ t('streak: N sessions', 'streak: N sesji') }}</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'Dominant swing regime over last 20 sessions. Streak shows how many consecutive sessions share this regime. A long streak = conviction.',
                'Dominujący reżim swingowy w ostatnich 20 sesjach. Streak = ile kolejnych sesji ten sam reżim. Długi streak = przekonanie.'
              ) }}
            </div>
          </div>

          <!-- Price change -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20">
            <div class="col-span-4">
              <p class="font-mono text-xs text-accent-cyan">Price change (20D)</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'Price % change over last 20 sessions. Used to detect divergence against CVD direction.',
                'Procentowa zmiana ceny w ostatnich 20 sesjach. Używana do wykrywania dywergencji z kierunkiem CVD.'
              ) }}
            </div>
          </div>

          <!-- Combined CVD -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20">
            <div class="col-span-4">
              <p class="font-mono text-xs text-accent-cyan">Combined CVD (20D)</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'Sum of Intraday CVD + Block CVD over 20 sessions. Positive = net institutional buying, negative = net selling. Units: shares.',
                'Suma Intraday CVD + Block CVD w 20 sesjach. Dodatni = netto kupno instytucjonalne, ujemny = netto sprzedaż. Jednostki: akcje.'
              ) }}
            </div>
          </div>

          <!-- Intraday CVD -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20 bg-surface-700/10">
            <div class="col-span-4">
              <p class="font-mono text-xs text-blue-400">├─ Intraday CVD</p>
              <p class="text-xs text-gray-600 mt-0.5">{{ t('aggressive ≥$150k prints', 'agresywne druki ≥$150k') }}</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'Cumulative Volume Delta of standard dark pool prints ≥ dynamic noise floor. Direction via hybrid Lee-Ready (NBBO edge + midpoint). Reflects intraday institutional aggression.',
                'Skumulowany CVD standardowych druków dark pool ≥ dynamicznemu progowi szumu. Kierunek przez hybrydalny Lee-Ready (NBBO edge + midpoint). Odzwierciedla agresję instytucjonalną w ciągu dnia.'
              ) }}
            </div>
          </div>

          <!-- Block CVD -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20 bg-surface-700/10">
            <div class="col-span-4">
              <p class="font-mono text-xs text-amber-400">└─ Block CVD ★</p>
              <p class="text-xs text-gray-600 mt-0.5">{{ t('KEY SWING SIGNAL', 'KLUCZOWY SYGNAŁ SWINGOWY') }}</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'VWAP block crossings — average_price_trade executions (4–14% of daily volume). Direction: price > daily VWAP = buy, price < VWAP = sell. These are the moments institutions build or close positions. Watch multi-day trends, not single sessions.',
                'Krzyżowania bloków VWAP — egzekucje average_price_trade (4–14% dziennego wolumenu). Kierunek: cena > VWAP dnia = kupno, cena < VWAP = sprzedaż. To właśnie momenty kiedy instytucje budują lub zamykają pozycje. Obserwuj trend wielodniowy, nie pojedynczą sesję.'
              ) }}
              <span class="inline-flex items-center gap-1 ml-2 px-2 py-0.5 rounded-full bg-amber-900/40 text-amber-400 text-xs font-semibold border border-amber-700/30">
                ★ {{ t('Most important', 'Najważniejszy') }}
              </span>
            </div>
          </div>

          <!-- Block flow -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20">
            <div class="col-span-4">
              <p class="font-mono text-xs text-accent-cyan">Block flow (20D)</p>
              <p class="text-xs text-gray-600 mt-0.5">BUY / SELL / NET</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'Raw buy/sell volume from block trades in shares. NET = BUY_VOL − SELL_VOL. Confirms Block CVD direction. Bias label (BULLISH/BEARISH/BALANCED) shown alongside.',
                'Surowy wolumen kupna/sprzedaży z transakcji blokowych w akcjach. NET = BUY_VOL − SELL_VOL. Potwierdza kierunek Block CVD. Obok pokazana etykieta bias (BULLISH/BEARISH/BALANCED).'
              ) }}
            </div>
          </div>

          <!-- Structural CVD -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20">
            <div class="col-span-4">
              <p class="font-mono text-xs text-accent-cyan">Structural CVD (20D)</p>
              <p class="text-xs text-gray-600 mt-0.5">{{ t('rolling 20D bias', 'rolling 20D bias') }}</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'Rolling 20-session CVD — smooths out daily noise. Stable only after ~60 sessions of history. Primary input for regime classification alongside 5D CVD.',
                'Rolling CVD z 20 sesji — wygładza dzienny szum. Stabilny dopiero po ~60 sesjach historii. Główne wejście do klasyfikacji reżimów razem z 5D CVD.'
              ) }}
            </div>
          </div>

          <!-- Passive vol -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20">
            <div class="col-span-4">
              <p class="font-mono text-xs text-accent-cyan">Passive vol (20D)</p>
              <p class="text-xs text-gray-600 mt-0.5">{{ t('midpoint absorption', 'absorpcja midpointowa') }}</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'Volume executed at the midpoint (passive — neither aggressor nor liquidity provider). High passive vol during price dip = stealth accumulation. Invisible to standard Level 2.',
                'Wolumen wykonany na midpoincie (pasywny — ani agresywna strona, ani liquidity provider). Wysoki passive vol przy spadku ceny = ukryta akumulacja. Niewidoczna na standardowym Level 2.'
              ) }}
            </div>
          </div>

          <!-- Whale trades -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20">
            <div class="col-span-4">
              <p class="font-mono text-xs text-accent-cyan">Whale trades (20D)</p>
              <p class="text-xs text-gray-600 mt-0.5">{{ t('blocks ≥ $5M', 'bloki ≥ $5M') }}</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'Count of individual dark pool prints ≥$5M in the 20-session window. Even 1–2 whale prints in a week signals serious institutional interest.',
                'Liczba pojedynczych druków dark pool ≥$5M w oknie 20 sesji. Nawet 1–2 whale printy w tygodniu sygnalizują poważne zainteresowanie instytucji.'
              ) }}
            </div>
          </div>

          <!-- Avg DP dominance -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20">
            <div class="col-span-4">
              <p class="font-mono text-xs text-accent-cyan">Avg DP dominance</p>
              <p class="text-xs text-gray-600 mt-0.5">20D · 5D rolling</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'Dark pool volume as % of total consolidated volume (DP_Vol / Yahoo_Vol × 100). Typical market: 30–45%. Signal quality filter: below min_dom threshold → NEUTRAL / NOISE regardless of CVD.',
                'Wolumen dark pool jako % całkowitego wolumenu skonsolidowanego (DP_Vol / Yahoo_Vol × 100). Typowy rynek: 30–45%. Filtr jakości sygnału: poniżej progu min_dom → NEUTRAL / NOISE niezależnie od CVD.'
              ) }}
            </div>
          </div>

          <!-- Dynamic calibration -->
          <div class="px-5 py-4 grid grid-cols-12 gap-4 hover:bg-surface-700/20">
            <div class="col-span-4">
              <p class="font-mono text-xs text-accent-cyan">Dynamic calibration</p>
              <p class="text-xs text-gray-600 mt-0.5">Noise floor · OB · OS</p>
            </div>
            <div class="col-span-8 text-sm text-gray-300">
              {{ t(
                'Per-ticker adaptive thresholds: Noise floor = ADV × 0.05% (clip $25k–$500k). OB/OS = ±ATR_20D% × 15 from EMA200 (clip 8–35%). High-vol stocks need wider bands — this prevents false TOP PROXIMITY signals.',
                'Adaptacyjne progi per ticker: Próg szumu = ADV × 0.05% (clip $25k–$500k). OB/OS = ±ATR_20D% × 15 od EMA200 (clip 8–35%). Spółki high-vol potrzebują szerszych przedziałów — to zapobiega fałszywym sygnałom TOP PROXIMITY.'
              ) }}
            </div>
          </div>

        </div>
      </div>
    </div>

    <!-- ── SECTION 3: Divergence Alerts ───────────────────────────────────── -->
    <div class="panel overflow-hidden">
      <button class="w-full flex items-center justify-between px-5 py-4 hover:bg-surface-700/30 transition-colors" @click="toggle('divergence')">
        <div class="flex items-center gap-3">
          <AlertTriangle class="w-5 h-5 text-amber-400" />
          <span class="font-semibold text-white">{{ t('Divergence Alerts', 'Alerty Dywergencji') }}</span>
        </div>
        <component :is="open.divergence ? ChevronUp : ChevronDown" class="w-4 h-4 text-gray-500" />
      </button>
      <div v-if="open.divergence" class="border-t border-border-subtle divide-y divide-border-subtle">

        <div class="px-5 py-4 flex gap-4 hover:bg-surface-700/20">
          <div class="w-8 h-8 rounded-lg bg-amber-500/10 flex items-center justify-center shrink-0">
            <TrendingUp class="w-4 h-4 text-amber-400" />
          </div>
          <div class="space-y-1">
            <p class="font-mono text-sm text-amber-400">⚠️ BULLISH DIVERGENCE</p>
            <p class="text-sm text-gray-300">
              {{ t(
                'Price is falling but CVD is rising — institutions are absorbing the sell-off in the dark. Watch for reversal confirmation on price.',
                'Cena spada, ale CVD rośnie — instytucje absorbują wyprzedaż w dark poolu. Szukaj potwierdzenia odwrócenia na cenie.'
              ) }}
            </p>
            <p class="text-xs text-amber-700 mt-1">
              {{ t('→ Large players buying the dip. Potential swing long setup.', '→ Duzi gracze skupują dołki. Potencjalny setup swingowy long.') }}
            </p>
          </div>
        </div>

        <div class="px-5 py-4 flex gap-4 hover:bg-surface-700/20">
          <div class="w-8 h-8 rounded-lg bg-amber-500/10 flex items-center justify-center shrink-0">
            <TrendingDown class="w-4 h-4 text-amber-400" />
          </div>
          <div class="space-y-1">
            <p class="font-mono text-sm text-amber-400">⚠️ BEARISH DIVERGENCE</p>
            <p class="text-sm text-gray-300">
              {{ t(
                'Price is rising but CVD is falling — institutions are unloading into retail strength. Classic distribution pattern.',
                'Cena rośnie, ale CVD spada — instytucje sprzedają w siłę detaliczną. Klasyczny wzorzec dystrybucji.'
              ) }}
            </p>
            <p class="text-xs text-amber-700 mt-1">
              {{ t('→ Tighten stop-losses, reduce position size. Watch for topping pattern.', '→ Zacieśnij stop-lossy, zmniejsz wielkość pozycji. Szukaj wzorca szczytowania.') }}
            </p>
          </div>
        </div>

        <div class="px-5 py-4 flex gap-4 hover:bg-surface-700/20">
          <div class="w-8 h-8 rounded-lg bg-emerald-500/10 flex items-center justify-center shrink-0">
            <CheckCircle class="w-4 h-4 text-emerald-400" />
          </div>
          <div class="space-y-1">
            <p class="font-mono text-sm text-emerald-400">✅ CONFIRMED BUY PRESSURE</p>
            <p class="text-sm text-gray-300">
              {{ t(
                'Price rising AND CVD rising — institutional accumulation is confirmed and visible in price action. Strongest signal.',
                'Cena rośnie I CVD rośnie — akumulacja instytucjonalna potwierdzona i widoczna w akcji cenowej. Najsilniejszy sygnał.'
              ) }}
            </p>
          </div>
        </div>

        <div class="px-5 py-4 flex gap-4 hover:bg-surface-700/20">
          <div class="w-8 h-8 rounded-lg bg-red-500/10 flex items-center justify-center shrink-0">
            <CheckCircle class="w-4 h-4 text-red-400" />
          </div>
          <div class="space-y-1">
            <p class="font-mono text-sm text-red-400">✅ CONFIRMED SELL PRESSURE</p>
            <p class="text-sm text-gray-300">
              {{ t(
                'Price falling AND CVD falling — institutional distribution confirmed. Avoid longs, consider shorts with confirmation.',
                'Cena spada I CVD spada — dystrybucja instytucjonalna potwierdzona. Unikaj longów, rozważ shorty z potwierdzeniem.'
              ) }}
            </p>
          </div>
        </div>

        <div class="px-5 py-4 flex gap-4 hover:bg-surface-700/20">
          <div class="w-8 h-8 rounded-lg bg-gray-700/50 flex items-center justify-center shrink-0">
            <Minus class="w-4 h-4 text-gray-400" />
          </div>
          <div class="space-y-1">
            <p class="font-mono text-sm text-gray-400">➖ NO STRONG SIGNAL</p>
            <p class="text-sm text-gray-300">
              {{ t(
                'Price and CVD not confirming each other. Could be accumulation/distribution in transition, or genuine noise. Wait for clarity.',
                'Cena i CVD nie potwierdzają się nawzajem. Może być akumulacja/dystrybucja w przejściu lub zwykły szum. Czekaj na klarowność.'
              ) }}
            </p>
          </div>
        </div>

      </div>
    </div>

    <!-- ── SECTION 4: Regimes ──────────────────────────────────────────────── -->
    <div class="panel overflow-hidden">
      <button class="w-full flex items-center justify-between px-5 py-4 hover:bg-surface-700/30 transition-colors" @click="toggle('regimes')">
        <div class="flex items-center gap-3">
          <Activity class="w-5 h-5 text-accent-cyan" />
          <span class="font-semibold text-white">{{ t('Swing Regimes', 'Reżimy Swingowe') }}</span>
        </div>
        <component :is="open.regimes ? ChevronUp : ChevronDown" class="w-4 h-4 text-gray-500" />
      </button>
      <div v-if="open.regimes" class="border-t border-border-subtle divide-y divide-border-subtle">

        <div class="px-5 py-4 flex gap-4 hover:bg-surface-700/20">
          <div class="px-3 py-2 rounded-xl regime-stealth text-sm font-bold whitespace-nowrap shrink-0 self-start">🕵️ STEALTH</div>
          <div class="space-y-1">
            <p class="font-semibold text-white text-sm">{{ t('Stealth Accumulation (Swing Bottom)', 'Ukryta Akumulacja (Dno Swingowe)') }}</p>
            <p class="text-sm text-gray-400">
              {{ t(
                'CVD 5D and 20D both positive + extreme dominance + price deeply below EMA200 (ATR-scaled threshold). Institutions are quietly loading while retail is fearful. Highest conviction buy setup.',
                'CVD 5D i 20D oba dodatnie + ekstremalna dominacja + cena głęboko pod EMA200 (próg skalowany do ATR). Instytucje cicho akumulują podczas gdy retail się boi. Najbardziej przekonujący setup kupna.'
              ) }}
            </p>
            <p class="text-xs text-blue-500">
              {{ t('Condition: both 5D+20D CVD positive + extreme dom + price oversold vs EMA200', 'Warunek: CVD 5D+20D oba dodatnie + ekstremalna dominacja + cena wyprzedana vs EMA200') }}
            </p>
          </div>
        </div>

        <div class="px-5 py-4 flex gap-4 hover:bg-surface-700/20">
          <div class="px-3 py-2 rounded-xl regime-top text-sm font-bold whitespace-nowrap shrink-0 self-start">🌋 TOP</div>
          <div class="space-y-1">
            <p class="font-semibold text-white text-sm">{{ t('Top Proximity (Distribution)', 'Bliskość Szczytu (Dystrybucja)') }}</p>
            <p class="text-sm text-gray-400">
              {{ t(
                'CVD 5D and 20D both negative + extreme dominance + price far above EMA200. Institutions distributing into overbought price action. High-risk zone for longs.',
                'CVD 5D i 20D oba ujemne + ekstremalna dominacja + cena daleko powyżej EMA200. Instytucje dystrybuują w wykupioną akcję cenową. Strefa wysokiego ryzyka dla longów.'
              ) }}
            </p>
            <p class="text-xs text-amber-600">
              {{ t('Condition: both 5D+20D CVD negative + extreme dom + price overbought vs EMA200', 'Warunek: CVD 5D+20D oba ujemne + ekstremalna dominacja + cena wykupiona vs EMA200') }}
            </p>
          </div>
        </div>

        <div class="px-5 py-4 flex gap-4 hover:bg-surface-700/20">
          <div class="px-3 py-2 rounded-xl regime-accumulation text-sm font-bold whitespace-nowrap shrink-0 self-start">🟢 ACCUM</div>
          <div class="space-y-1">
            <p class="font-semibold text-white text-sm">{{ t('Swing Accumulation', 'Swing Akumulacja') }}</p>
            <p class="text-sm text-gray-400">
              {{ t(
                'CVD 5D and 20D both positive + dominance above min_dom threshold. Sustained institutional buying without extreme price extension. Standard bullish swing setup.',
                'CVD 5D i 20D oba dodatnie + dominacja powyżej progu min_dom. Utrzymujące się kupno instytucjonalne bez ekstremalnego rozciągnięcia ceny. Standardowy bullish setup swingowy.'
              ) }}
            </p>
          </div>
        </div>

        <div class="px-5 py-4 flex gap-4 hover:bg-surface-700/20">
          <div class="px-3 py-2 rounded-xl regime-distribution text-sm font-bold whitespace-nowrap shrink-0 self-start">🔴 DISTR</div>
          <div class="space-y-1">
            <p class="font-semibold text-white text-sm">{{ t('Swing Distribution', 'Swing Dystrybucja') }}</p>
            <p class="text-sm text-gray-400">
              {{ t(
                'CVD 5D and 20D both negative + dominance above threshold. Sustained institutional selling. Avoid new longs, manage existing positions.',
                'CVD 5D i 20D oba ujemne + dominacja powyżej progu. Utrzymująca się sprzedaż instytucjonalna. Unikaj nowych longów, zarządzaj istniejącymi pozycjami.'
              ) }}
            </p>
          </div>
        </div>

        <div class="px-5 py-4 flex gap-4 hover:bg-surface-700/20">
          <div class="px-3 py-2 rounded-xl regime-neutral text-sm font-bold whitespace-nowrap shrink-0 self-start">⚖️ NEUTRAL</div>
          <div class="space-y-1">
            <p class="font-semibold text-white text-sm">{{ t('Neutral / Noise', 'Neutralny / Szum') }}</p>
            <p class="text-sm text-gray-400">
              {{ t(
                '5D and 20D CVD disagree, or dominance below min_dom threshold. No reliable directional signal. Wait for regime clarity before trading.',
                'CVD 5D i 20D się nie zgadzają, lub dominacja poniżej progu min_dom. Brak wiarygodnego sygnału kierunkowego. Czekaj na klarowność reżimu przed tradingiem.'
              ) }}
            </p>
          </div>
        </div>

      </div>
    </div>

    <!-- ── SECTION 5: CVD Tiers ────────────────────────────────────────────── -->
    <div class="panel overflow-hidden">
      <button class="w-full flex items-center justify-between px-5 py-4 hover:bg-surface-700/30 transition-colors" @click="toggle('tiers')">
        <div class="flex items-center gap-3">
          <Layers class="w-5 h-5 text-purple-400" />
          <span class="font-semibold text-white">{{ t('CVD Value Tiers (Lake Architecture)', 'Tiery Wartości CVD (Architektura Lake)') }}</span>
        </div>
        <component :is="open.tiers ? ChevronUp : ChevronDown" class="w-4 h-4 text-gray-500" />
      </button>
      <div v-if="open.tiers" class="border-t border-border-subtle px-5 py-5 space-y-4">
        <p class="text-sm text-gray-400">
          {{ t(
            'Instead of one CVD sum, the lake stores intraday CVD in 6 separate value-tier buckets. During analysis, only tiers above the ADV-based dynamic noise floor are included — no lake rebuild needed when you change the threshold.',
            'Zamiast jednej sumy CVD, lake przechowuje intraday CVD w 6 osobnych kubełkach wartości. Podczas analizy uwzględniane są tylko tiery powyżej dynamicznego progu szumu opartego na ADV — nie trzeba przebudowywać lake przy zmianie progu.'
          ) }}
        </p>
        <div class="space-y-2">
          <div v-for="tier in [
            { range: '$10k – $50k',    col: 'DP_CVD_Intraday_t10k_50k',    label: 'Algo / Fragmentation noise', labelPl: 'Algo / fragmentacja (szum)', color: 'text-gray-500', bg: 'bg-gray-800/50' },
            { range: '$50k – $150k',   col: 'DP_CVD_Intraday_t50k_150k',   label: 'Iceberg fragment candidates', labelPl: 'Potencjalne fragmenty iceberg', color: 'text-blue-400', bg: 'bg-blue-900/20' },
            { range: '$150k – $500k',  col: 'DP_CVD_Intraday_t150k_500k',  label: 'Standard institutional slice', labelPl: 'Standardowy slice instytucjonalny', color: 'text-accent-cyan', bg: 'bg-cyan-900/20' },
            { range: '$500k – $2M',    col: 'DP_CVD_Intraday_t500k_2m',    label: 'Block trade', labelPl: 'Transakcja blokowa', color: 'text-emerald-400', bg: 'bg-emerald-900/20' },
            { range: '$2M – $5M',      col: 'DP_CVD_Intraday_t2m_5m',      label: 'Large block', labelPl: 'Duży blok', color: 'text-amber-400', bg: 'bg-amber-900/20' },
            { range: '$5M+',           col: 'DP_CVD_Intraday_t5m_plus',    label: 'Whale 🐋', labelPl: 'Wieloryb 🐋', color: 'text-purple-400', bg: 'bg-purple-900/20' },
          ]" :key="tier.col"
            class="flex items-center gap-3 px-3 py-2.5 rounded-lg"
            :class="tier.bg"
          >
            <span class="font-mono text-sm font-bold w-28 shrink-0" :class="tier.color">{{ tier.range }}</span>
            <span class="font-mono text-xs text-gray-500 flex-1 hidden md:block">{{ tier.col }}</span>
            <span class="text-xs text-gray-300">{{ locale === 'pl' ? tier.labelPl : tier.label }}</span>
          </div>
        </div>
        <div class="flex items-start gap-2 mt-3 p-3 rounded-lg bg-surface-700/40 text-xs text-gray-500">
          <Info class="w-4 h-4 shrink-0 mt-0.5 text-gray-600" />
          {{ t(
            'Trades < $10k (retail PFOF) are excluded at ingestion time. Block CVD (VWAP crossings) is stored separately in DP_CVD_Block — not in the tier buckets.',
            'Transakcje < $10k (retail PFOF) są wykluczone na etapie ingestion. Block CVD (krzyżowania VWAP) przechowywany jest osobno w DP_CVD_Block — nie w kubełkach tierów.'
          ) }}
        </div>
      </div>
    </div>

    <!-- ── SECTION 6: Session table ────────────────────────────────────────── -->
    <div class="panel overflow-hidden">
      <button class="w-full flex items-center justify-between px-5 py-4 hover:bg-surface-700/30 transition-colors" @click="toggle('sessions')">
        <div class="flex items-center gap-3">
          <Eye class="w-5 h-5 text-accent-cyan" />
          <span class="font-semibold text-white">{{ t('Session Detail Table (last 10 days)', 'Tabela Sesji (ostatnie 10 dni)') }}</span>
        </div>
        <component :is="open.sessions ? ChevronUp : ChevronDown" class="w-4 h-4 text-gray-500" />
      </button>
      <div v-if="open.sessions" class="border-t border-border-subtle divide-y divide-border-subtle">
        <div v-for="col in [
          { name: 'CVD Intraday', desc: { en: 'Per-session aggressive intraday dark pool flow (after ADV noise floor filter). Daily value, not cumulative.', pl: 'Agresywny intraday przepływ dark pool per sesja (po filtrze ADV noise floor). Wartość dzienna, nie skumulowana.' }},
          { name: 'CVD Block ★', desc: { en: 'Per-session VWAP block crossing net. Multiple consecutive negative days = systematic distribution. Multiple positive = accumulation campaign.', pl: 'Netto krzyżowań bloków VWAP per sesja. Kilka kolejnych ujemnych dni = systematyczna dystrybucja. Kilka pozytywnych = kampania akumulacji.' }},
          { name: 'CVD 20D', desc: { en: 'Structural rolling bias at that date. Watch for trend changes — a crossover from negative to positive is significant.', pl: 'Strukturalny rolling bias na tę datę. Obserwuj zmiany trendu — przejście z ujemnego na dodatni jest istotne.' }},
          { name: 'Dom 5D', desc: { en: 'Signal quality filter for that week. Below min_dom threshold → NEUTRAL regardless of CVD. Confirms whether dark pool is actually active.', pl: 'Filtr jakości sygnału na dany tydzień. Poniżej progu min_dom → NEUTRAL niezależnie od CVD. Potwierdza czy dark pool jest faktycznie aktywny.' }},
        ]" :key="col.name" class="px-5 py-3 grid grid-cols-12 gap-4 hover:bg-surface-700/20">
          <div class="col-span-3">
            <p class="font-mono text-xs text-accent-cyan">{{ col.name }}</p>
          </div>
          <div class="col-span-9 text-sm text-gray-300">{{ locale === 'pl' ? col.desc.pl : col.desc.en }}</div>
        </div>
      </div>
    </div>

    <!-- ── SECTION 7: Pro tips ─────────────────────────────────────────────── -->
    <div class="panel overflow-hidden">
      <button class="w-full flex items-center justify-between px-5 py-4 hover:bg-surface-700/30 transition-colors" @click="toggle('tips')">
        <div class="flex items-center gap-3">
          <Fish class="w-5 h-5 text-accent-cyan" />
          <span class="font-semibold text-white">{{ t('Operational Tips', 'Wskazówki Operacyjne') }}</span>
        </div>
        <component :is="open.tips ? ChevronUp : ChevronDown" class="w-4 h-4 text-gray-500" />
      </button>
      <div v-if="open.tips" class="border-t border-border-subtle px-5 py-5">
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div v-for="tip in [
            {
              icon: Filter, color: 'text-accent-cyan', bg: 'bg-accent-cyan/10',
              en: 'min_dom default is 15%. For small-caps lower to 10% — they have naturally lower dark pool activity.',
              pl: 'min_dom domyślnie 15%. Dla small-capów obniż do 10% — mają naturalnie mniejszą aktywność dark pool.'
            },
            {
              icon: BarChart2, color: 'text-emerald-400', bg: 'bg-emerald-500/10',
              en: 'Minimum 60 sessions (3 months) for reliable Rolling 20D CVD. Below that — treat structural signals with skepticism.',
              pl: 'Minimum 60 sesji (3 miesiące) dla wiarygodnego Rolling 20D CVD. Poniżej — traktuj sygnały strukturalne sceptycznie.'
            },
            {
              icon: Fish, color: 'text-purple-400', bg: 'bg-purple-500/10',
              en: 'Block CVD: look for multi-day trends, not single sessions. One big block can be a one-off hedge.',
              pl: 'Block CVD: szukaj trendu wielodniowego, nie pojedynczych sesji. Jeden duży blok może być jednorazowym hedgem.'
            },
            {
              icon: Activity, color: 'text-amber-400', bg: 'bg-amber-500/10',
              en: 'Check Dynamic calibration first — it tells you which tiers are active and what OB/OS means for this specific ticker today.',
              pl: 'Sprawdź Dynamic calibration najpierw — mówi które tiery są aktywne i co OB/OS oznacza dla tego konkretnego tickera dziś.'
            },
            {
              icon: AlertTriangle, color: 'text-red-400', bg: 'bg-red-500/10',
              en: 'After changing lake architecture (new schema): run make build to rebuild from all CSVs. Old lake is not compatible.',
              pl: 'Po zmianie architektury lake (nowy schemat): uruchom make build żeby przebudować ze wszystkich CSV. Stary lake nie jest kompatybilny.'
            },
            {
              icon: CheckCircle, color: 'text-blue-400', bg: 'bg-blue-500/10',
              en: 'CSV ingestion order does not matter — Polars deduplicates by ticker/date. Upload files in any order.',
              pl: 'Kolejność wgrywania CSV nie ma znaczenia — Polars deduplikuje po ticker/date. Wgrywaj pliki w dowolnej kolejności.'
            },
          ]" :key="tip.en"
            class="flex items-start gap-3 p-3 rounded-xl bg-surface-700/40"
          >
            <div class="w-7 h-7 rounded-lg flex items-center justify-center shrink-0" :class="tip.bg">
              <component :is="tip.icon" class="w-3.5 h-3.5" :class="tip.color" />
            </div>
            <p class="text-xs text-gray-400 leading-relaxed">{{ locale === 'pl' ? tip.pl : tip.en }}</p>
          </div>
        </div>
      </div>
    </div>

    <!-- ── SECTION 8: Portfolio Assistant ──────────────────────────────────── -->
    <div class="panel overflow-hidden">
      <button class="w-full flex items-center justify-between px-5 py-4 hover:bg-surface-700/30 transition-colors" @click="toggle('assistant')">
        <div class="flex items-center gap-3">
          <Bot class="w-5 h-5 text-violet-400" />
          <span class="font-semibold text-white">{{ t('Portfolio Assistant (Claude AI)', 'Asystent Portfelowy (Claude AI)') }}</span>
          <span class="px-2 py-0.5 rounded-full bg-violet-500/15 text-violet-400 text-xs font-semibold border border-violet-500/25">
            {{ t('NEW', 'NOWOŚĆ') }}
          </span>
        </div>
        <component :is="open.assistant ? ChevronUp : ChevronDown" class="w-4 h-4 text-gray-500" />
      </button>
      <div v-if="open.assistant" class="px-5 pb-6 space-y-5 border-t border-border-subtle pt-5">

        <!-- Intro -->
        <p class="text-sm text-gray-400">
          {{ t(
            'The Portfolio Assistant is a conversational AI analyst powered by Claude. It automatically fetches dark pool data for your tracked positions and provides structured, data-grounded analysis in real time.',
            'Asystent Portfelowy to konwersacyjny analityk AI oparty na Claude. Automatycznie pobiera dane dark pool dla Twoich pozycji i dostarcza ustrukturyzowaną, opartą na danych analizę w czasie rzeczywistym.'
          ) }}
        </p>

        <!-- How to start -->
        <div class="space-y-3">
          <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide">{{ t('How to start', 'Jak zacząć') }}</p>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div class="bg-surface-700/50 rounded-xl p-4 space-y-2">
              <div class="w-8 h-8 rounded-lg bg-violet-500/10 flex items-center justify-center">
                <BriefcaseBusiness class="w-4 h-4 text-violet-400" />
              </div>
              <p class="font-semibold text-white text-sm">{{ t('1 · Add positions', '1 · Dodaj pozycje') }}</p>
              <p class="text-xs text-gray-500">
                {{ t(
                  'Click Portfolio (top right) → add each ticker with quantity and average cost. This defines the universe the AI has data for.',
                  'Kliknij Portfel (prawy górny róg) → dodaj każdy ticker z ilością i średnim kosztem. To definiuje universe danych dostępnych dla AI.'
                ) }}
              </p>
            </div>
            <div class="bg-surface-700/50 rounded-xl p-4 space-y-2">
              <div class="w-8 h-8 rounded-lg bg-violet-500/10 flex items-center justify-center">
                <MessageSquare class="w-4 h-4 text-violet-400" />
              </div>
              <p class="font-semibold text-white text-sm">{{ t('2 · Ask anything', '2 · Pytaj o co chcesz') }}</p>
              <p class="text-xs text-gray-500">
                {{ t(
                  'No need to run Whale Pool analysis first — the assistant fetches the last 20 sessions of CVD and VAP/POC automatically on every message.',
                  'Nie musisz najpierw uruchamiać analizy Whale Pool — asystent automatycznie pobiera ostatnie 20 sesji CVD i VAP/POC przy każdej wiadomości.'
                ) }}
              </p>
            </div>
            <div class="bg-surface-700/50 rounded-xl p-4 space-y-2">
              <div class="w-8 h-8 rounded-lg bg-violet-500/10 flex items-center justify-center">
                <Bot class="w-4 h-4 text-violet-400" />
              </div>
              <p class="font-semibold text-white text-sm">{{ t('3 · Follow up', '3 · Kontynuuj rozmowę') }}</p>
              <p class="text-xs text-gray-500">
                {{ t(
                  'The assistant builds on the conversation — follow-up questions are understood in context. No need to repeat the ticker or re-explain the setup.',
                  'Asystent buduje na kontekście rozmowy — pytania uzupełniające są rozumiane w kontekście. Nie musisz powtarzać tickera ani tłumaczyć setupu od nowa.'
                ) }}
              </p>
            </div>
          </div>
        </div>

        <!-- Context sources -->
        <div class="space-y-2">
          <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide">{{ t('What Claude sees automatically', 'Co Claude widzi automatycznie') }}</p>
          <div class="divide-y divide-border-subtle border border-border-subtle rounded-xl overflow-hidden">
            <div v-for="source in [
              { icon: Database, color: 'text-accent-cyan', bg: 'bg-accent-cyan/10',
                en: 'Dark pool CVD · last 20 sessions per portfolio ticker (dp_vol_raw, cvd_block, net_cvd, whale count, block bias)',
                pl: 'CVD dark pool · ostatnie 20 sesji per ticker z portfela (dp_vol_raw, cvd_block, net_cvd, whale count, block bias)' },
              { icon: BarChart2, color: 'text-emerald-400', bg: 'bg-emerald-500/10',
                en: 'Volume Profile (VAP/POC) · last 30 trading days · point of control + top-5 concentration nodes per ticker',
                pl: 'Volume Profile (VAP/POC) · ostatnie 30 dni · punkt kontroli + 5 węzłów koncentracji wolumenu per ticker' },
              { icon: Activity, color: 'text-amber-400', bg: 'bg-amber-500/10',
                en: 'Recent AI analysis runs · last 3 Gemini/AI analyses for your tickers (regime verdict, truncated to 600 chars each)',
                pl: 'Ostatnie analizy AI · ostatnie 3 analizy Gemini/AI dla Twoich tickerów (werdykt reżimu, skrócony do 600 znaków)' },
              { icon: BriefcaseBusiness, color: 'text-violet-400', bg: 'bg-violet-500/10',
                en: 'Your portfolio positions · ticker, quantity, avg cost, position type (long/short), open date',
                pl: 'Twoje pozycje portfelowe · ticker, ilość, średni koszt, typ pozycji (long/short), data otwarcia' },
            ]" :key="source.en"
              class="flex items-start gap-3 px-4 py-3 hover:bg-surface-700/20"
            >
              <div class="w-6 h-6 rounded-md flex items-center justify-center shrink-0 mt-0.5" :class="source.bg">
                <component :is="source.icon" class="w-3.5 h-3.5" :class="source.color" />
              </div>
              <p class="text-xs text-gray-300 leading-relaxed">{{ locale === 'pl' ? source.pl : source.en }}</p>
            </div>
          </div>
        </div>

        <!-- Models -->
        <div class="space-y-2">
          <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide">{{ t('Models', 'Modele') }}</p>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div class="bg-surface-700/40 rounded-xl p-4 space-y-1 border border-border-subtle">
              <p class="font-semibold text-white text-sm">{{ t('Quick (Sonnet)', 'Szybki (Sonnet)') }}</p>
              <p class="font-mono text-xs text-gray-500">claude-sonnet-4-6</p>
              <p class="text-xs text-gray-400 mt-1">
                {{ t(
                  'Default model. Fast responses (~5–10 seconds). Suitable for most questions — CVD reads, regime checks, follow-ups.',
                  'Domyślny model. Szybkie odpowiedzi (~5–10 sekund). Odpowiedni do większości pytań — odczyt CVD, sprawdzenie reżimu, pytania uzupełniające.'
                ) }}
              </p>
            </div>
            <div class="bg-surface-700/40 rounded-xl p-4 space-y-1 border border-border-subtle">
              <p class="font-semibold text-white text-sm">{{ t('Deep (Opus)', 'Głęboki (Opus)') }}</p>
              <p class="font-mono text-xs text-gray-500">claude-opus-4-6</p>
              <p class="text-xs text-gray-400 mt-1">
                {{ t(
                  'Most intelligent model. Slower (~20–40 seconds). Use for complex multi-ticker reads, contradiction resolution, full position analysis.',
                  'Najbardziej inteligentny model. Wolniejszy (~20–40 sekund). Używaj do złożonych analiz wielu tickerów, rozwiązywania sprzeczności, pełnej analizy pozycji.'
                ) }}
              </p>
            </div>
          </div>
        </div>

        <!-- Limits & tips -->
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div class="flex items-start gap-3 p-3 rounded-xl bg-amber-900/20 border border-amber-700/25">
            <AlertTriangle class="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
            <div class="text-xs text-gray-400 space-y-1">
              <p class="font-semibold text-amber-400">{{ t('Scope limit', 'Ograniczenie zakresu') }}</p>
              <p>{{ t(
                'Data context is limited to tickers in your portfolio. If you ask about AAPL but it\'s not in the Portfolio Manager, Claude has no dark pool data for it.',
                'Kontekst danych ograniczony jest do tickerów z Twojego portfela. Jeśli zapytasz o AAPL ale nie ma go w Portfolio Managerze, Claude nie ma dla niego danych dark pool.'
              ) }}</p>
            </div>
          </div>
          <div class="flex items-start gap-3 p-3 rounded-xl bg-surface-700/40 border border-border-subtle">
            <Info class="w-4 h-4 text-gray-500 shrink-0 mt-0.5" />
            <div class="text-xs text-gray-400 space-y-1">
              <p class="font-semibold text-gray-300">{{ t('Limits', 'Limity') }}</p>
              <p>{{ t(
                '20 requests / hour · messages max 4000 characters · session history: last 50 turns',
                '20 zapytań / godzinę · maksymalnie 4000 znaków na wiadomość · historia sesji: ostatnie 50 wiadomości'
              ) }}</p>
            </div>
          </div>
        </div>

      </div>
    </div>

    <!-- ── SECTION 8: Portfolio Assistant ────────────────────────────────────── -->
    <div class="panel overflow-hidden">
      <button class="w-full flex items-center justify-between px-5 py-4 hover:bg-surface-700/30 transition-colors" @click="toggle('assistant')">
        <div class="flex items-center gap-3">
          <Bot class="w-5 h-5 text-violet-400" />
          <span class="font-semibold text-white">{{ t('Portfolio Assistant (Claude AI)', 'Asystent Portfelowy (Claude AI)') }}</span>
          <span class="px-2 py-0.5 rounded-full bg-violet-500/15 text-violet-400 text-xs font-semibold border border-violet-500/25">
            {{ t('NEW', 'NOWOŚĆ') }}
          </span>
        </div>
        <component :is="open.assistant ? ChevronUp : ChevronDown" class="w-4 h-4 text-gray-500" />
      </button>
      <div v-if="open.assistant" class="px-5 pb-6 space-y-5 border-t border-border-subtle pt-5">

        <!-- Intro -->
        <p class="text-sm text-gray-400">
          {{ t(
            'The Portfolio Assistant is a conversational AI analyst powered by Claude. It automatically fetches dark pool data for your tracked positions and provides structured, data-grounded analysis in real time.',
            'Asystent Portfelowy to konwersacyjny analityk AI oparty na Claude. Automatycznie pobiera dane dark pool dla Twoich pozycji i dostarcza ustrukturyzowaną, opartą na danych analizę w czasie rzeczywistym.'
          ) }}
        </p>

        <!-- How to start -->
        <div class="space-y-3">
          <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide">{{ t('How to start', 'Jak zacząć') }}</p>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div class="bg-surface-700/50 rounded-xl p-4 space-y-2">
              <div class="w-8 h-8 rounded-lg bg-violet-500/10 flex items-center justify-center">
                <BriefcaseBusiness class="w-4 h-4 text-violet-400" />
              </div>
              <p class="font-semibold text-white text-sm">{{ t('1 · Add positions', '1 · Dodaj pozycje') }}</p>
              <p class="text-xs text-gray-500">
                {{ t(
                  'Click Portfolio (top right) → add each ticker with quantity and average cost. This defines the universe the AI has data for.',
                  'Kliknij Portfel (prawy górny róg) → dodaj każdy ticker z ilością i średnim kosztem. To definiuje universe danych dostępnych dla AI.'
                ) }}
              </p>
            </div>
            <div class="bg-surface-700/50 rounded-xl p-4 space-y-2">
              <div class="w-8 h-8 rounded-lg bg-violet-500/10 flex items-center justify-center">
                <MessageSquare class="w-4 h-4 text-violet-400" />
              </div>
              <p class="font-semibold text-white text-sm">{{ t('2 · Ask anything', '2 · Pytaj o co chcesz') }}</p>
              <p class="text-xs text-gray-500">
                {{ t(
                  'No need to run Whale Pool analysis first — the assistant fetches the last 20 sessions of CVD and VAP/POC automatically on every message.',
                  'Nie musisz najpierw uruchamiać analizy Whale Pool — asystent automatycznie pobiera ostatnie 20 sesji CVD i VAP/POC przy każdej wiadomości.'
                ) }}
              </p>
            </div>
            <div class="bg-surface-700/50 rounded-xl p-4 space-y-2">
              <div class="w-8 h-8 rounded-lg bg-violet-500/10 flex items-center justify-center">
                <Bot class="w-4 h-4 text-violet-400" />
              </div>
              <p class="font-semibold text-white text-sm">{{ t('3 · Follow up', '3 · Kontynuuj rozmowę') }}</p>
              <p class="text-xs text-gray-500">
                {{ t(
                  'The assistant builds on the conversation — follow-up questions are understood in context. No need to repeat the ticker or re-explain the setup.',
                  'Asystent buduje na kontekście rozmowy — pytania uzupełniające są rozumiane w kontekście. Nie musisz powtarzać tickera ani tłumaczyć setupu od nowa.'
                ) }}
              </p>
            </div>
          </div>
        </div>

        <!-- Context sources -->
        <div class="space-y-2">
          <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide">{{ t('What Claude sees automatically', 'Co Claude widzi automatycznie') }}</p>
          <div class="divide-y divide-border-subtle border border-border-subtle rounded-xl overflow-hidden">
            <div v-for="source in [
              { icon: Database, color: 'text-accent-cyan', bg: 'bg-accent-cyan/10',
                en: 'Dark pool CVD · last 20 sessions per portfolio ticker (raw volume, block CVD, net CVD, whale count, block bias)',
                pl: 'CVD dark pool · ostatnie 20 sesji per ticker z portfela (wolumen raw, block CVD, net CVD, whale count, block bias)' },
              { icon: BarChart2, color: 'text-emerald-400', bg: 'bg-emerald-500/10',
                en: 'Volume Profile (VAP/POC) · last 30 trading days · point of control + top-5 concentration nodes per ticker',
                pl: 'Volume Profile (VAP/POC) · ostatnie 30 dni · punkt kontroli + 5 węzłów koncentracji wolumenu per ticker' },
              { icon: Activity, color: 'text-amber-400', bg: 'bg-amber-500/10',
                en: 'Recent AI analysis runs · last 3 Gemini/AI analyses for your tickers (regime verdict, truncated to 600 chars each)',
                pl: 'Ostatnie analizy AI · ostatnie 3 analizy Gemini/AI dla Twoich tickerów (werdykt reżimu, skrócony do 600 znaków)' },
              { icon: BriefcaseBusiness, color: 'text-violet-400', bg: 'bg-violet-500/10',
                en: 'Your portfolio positions · ticker, quantity, avg cost, position type (long/short), open date',
                pl: 'Twoje pozycje portfelowe · ticker, ilość, średni koszt, typ pozycji (long/short), data otwarcia' },
            ]" :key="source.en"
              class="flex items-start gap-3 px-4 py-3 hover:bg-surface-700/20"
            >
              <div class="w-6 h-6 rounded-md flex items-center justify-center shrink-0 mt-0.5" :class="source.bg">
                <component :is="source.icon" class="w-3.5 h-3.5" :class="source.color" />
              </div>
              <p class="text-xs text-gray-300 leading-relaxed">{{ locale === 'pl' ? source.pl : source.en }}</p>
            </div>
          </div>
        </div>

        <!-- Models -->
        <div class="space-y-2">
          <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide">{{ t('Models', 'Modele') }}</p>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div class="bg-surface-700/40 rounded-xl p-4 space-y-1 border border-border-subtle">
              <p class="font-semibold text-white text-sm">{{ t('Quick (Sonnet)', 'Szybki (Sonnet)') }}</p>
              <p class="font-mono text-xs text-gray-500">claude-sonnet-4-6</p>
              <p class="text-xs text-gray-400 mt-1">
                {{ t(
                  'Default model. Fast responses (~5–10 seconds). Suitable for most questions — CVD reads, regime checks, follow-ups.',
                  'Domyślny model. Szybkie odpowiedzi (~5–10 sekund). Odpowiedni do większości pytań — odczyt CVD, sprawdzenie reżimu, pytania uzupełniające.'
                ) }}
              </p>
            </div>
            <div class="bg-surface-700/40 rounded-xl p-4 space-y-1 border border-border-subtle">
              <p class="font-semibold text-white text-sm">{{ t('Deep (Opus)', 'Głęboki (Opus)') }}</p>
              <p class="font-mono text-xs text-gray-500">claude-opus-4-6</p>
              <p class="text-xs text-gray-400 mt-1">
                {{ t(
                  'Most intelligent model. Slower (~20–40 seconds). Use for complex multi-ticker reads, contradiction resolution, full position analysis.',
                  'Najbardziej inteligentny model. Wolniejszy (~20–40 sekund). Używaj do złożonych analiz wielu tickerów, rozwiązywania sprzeczności, pełnej analizy pozycji.'
                ) }}
              </p>
            </div>
          </div>
        </div>

        <!-- Limits & tips -->
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div class="flex items-start gap-3 p-3 rounded-xl bg-amber-900/20 border border-amber-700/25">
            <AlertTriangle class="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
            <div class="text-xs text-gray-400 space-y-1">
              <p class="font-semibold text-amber-400">{{ t('Scope limit', 'Ograniczenie zakresu') }}</p>
              <p>{{ t(
                "Data context is limited to tickers in your portfolio. If you ask about AAPL but it's not in the Portfolio Manager, Claude has no dark pool data for it.",
                'Kontekst danych ograniczony jest do tickerów z Twojego portfela. Jeśli zapytasz o AAPL ale nie ma go w Portfolio Managerze, Claude nie ma dla niego danych dark pool.'
              ) }}</p>
            </div>
          </div>
          <div class="flex items-start gap-3 p-3 rounded-xl bg-surface-700/40 border border-border-subtle">
            <Info class="w-4 h-4 text-gray-500 shrink-0 mt-0.5" />
            <div class="text-xs text-gray-400 space-y-1">
              <p class="font-semibold text-gray-300">{{ t('Limits', 'Limity') }}</p>
              <p>{{ t(
                '20 requests / hour · messages max 4000 characters · session history: last 50 turns',
                '20 zapytań / godzinę · maksymalnie 4000 znaków na wiadomość · historia sesji: ostatnie 50 wiadomości'
              ) }}</p>
            </div>
          </div>
        </div>

      </div>
    </div>

  </div>
</template>
