<script setup lang="ts">
import { ref, watch, nextTick, computed, onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'

const { locale } = useI18n()
const { t } = useI18n()

const props = defineProps<{
  lines: string[]
  height?: string
  title?: string
}>()

const termRef = ref<HTMLElement | null>(null)

// ── Typewriter state ──────────────────────────────────────────────────────────
// First 3 lines get typewriter effect, rest appear instantly
const TYPEWRITER_LINES = 3
const typewriterDisplayed = ref<string[]>([])
const typewriterDone = ref(false)

let twQueue: string[] = []
let twRunning = false
const activeIntervals = new Set<ReturnType<typeof setInterval>>()

function typewriterWrite(text: string): Promise<void> {
  if (!text) return Promise.resolve()
  return new Promise(resolve => {
    let i = 0
    typewriterDisplayed.value.push('')
    const idx = typewriterDisplayed.value.length - 1
    const interval = setInterval(() => {
      typewriterDisplayed.value[idx] = text.slice(0, ++i)
      if (i >= text.length) {
        clearInterval(interval)
        activeIntervals.delete(interval)
        resolve()
      }
    }, 18) // ~55 chars/sec
    activeIntervals.add(interval)
  })
}

onUnmounted(() => {
  activeIntervals.forEach(clearInterval)
  activeIntervals.clear()
  twRunning = false
})

async function runTypewriterQueue() {
  if (twRunning) return
  twRunning = true
  while (twQueue.length > 0) {
    const line = twQueue.shift()!
    await typewriterWrite(line)
    await nextTick()
    if (termRef.value) termRef.value.scrollTop = termRef.value.scrollHeight
  }
  twRunning = false
}

// Reset on new analysis (lines cleared to 0)
watch(() => props.lines.length, async (newLen, _oldLen) => {
  if (newLen === 0) {
    typewriterDisplayed.value = []
    typewriterDone.value = false
    twQueue = []
    twRunning = false
    return
  }
  // New line arrived
  const idx = newLen - 1
  if (idx < TYPEWRITER_LINES) {
    twQueue.push(props.lines[idx])
    runTypewriterQueue()
  } else {
    if (!typewriterDone.value) typewriterDone.value = true
  }
  await nextTick()
  if (termRef.value) termRef.value.scrollTop = termRef.value.scrollHeight
})

// ── EN→PL post-processing for backend output ─────────────────────────────────
const PL_MAP: [RegExp, string][] = [
  // Regimes
  [/STEALTH ACCUMULATION \(Swing Bottom\)/g,  'UKRYTA AKUMULACJA (Dno Swingowe)'],
  [/TOP PROXIMITY \(Distribution\)/g,          'BLISKOŚĆ SZCZYTU (Dystrybucja)'],
  [/SWING ACCUMULATION/g,                      'SWING AKUMULACJA'],
  [/SWING DISTRIBUTION/g,                      'SWING DYSTRYBUCJA'],
  [/NEUTRAL \/ NOISE/g,                        'NEUTRALNY / SZUM'],
  // Divergence alerts
  [/BULLISH DIVERGENCE: Price falling while DP shows sustained institutional accumulation\./g,
    'DYWERGENCJA BYCZA: Cena spada, ale DP pokazuje utrzymującą się akumulację instytucjonalną.'],
  [/Watch for reversal confirmation\./g,        'Szukaj potwierdzenia odwrócenia.'],
  [/BEARISH DIVERGENCE: Price rising while DP shows sustained institutional distribution\./g,
    'DYWERGENCJA NIEDŹWIEDZIA: Cena rośnie, ale DP pokazuje utrzymującą się dystrybucję instytucjonalną.'],
  [/Large players unloading into retail strength\. Watch for topping pattern\./g,
    'Duzi gracze sprzedają w siłę detaliczną. Szukaj wzorca szczytowania.'],
  [/CONFIRMED SELL PRESSURE: Price decline backed by institutional distribution in DP\./g,
    'POTWIERDZONA PRESJA SPRZEDAŻY: Spadek ceny poparty dystrybucją instytucjonalną w DP.'],
  [/CONFIRMED BUY PRESSURE: Price rise backed by institutional accumulation in DP\./g,
    'POTWIERDZONA PRESJA KUPNA: Wzrost ceny poparty akumulacją instytucjonalną w DP.'],
  [/NO STRONG SIGNAL: Price and DP flows are not confirming each other clearly\./g,
    'BRAK SILNEGO SYGNAŁU: Cena i przepływy DP nie potwierdzają się wyraźnie.'],
  // Summary fields
  [/Current regime:/g,        'Aktualny reżim:'],
  [/Price change \(20D\):/g,  'Zmiana ceny (20D):'],
  [/Combined CVD \(20D\):/g,  'Łączny CVD (20D):'],
  [/Intraday CVD:/g,           'CVD Intraday:'],
  [/Block CVD:/g,              'CVD Blokowy:'],
  [/Block flow \(20D\):/g,     'Przepływ bloków (20D):'],
  [/Structural CVD \(20D\):/g, 'CVD Strukturalny (20D):'],
  [/Passive vol \(20D\):/g,    'Wol. pasywny (20D):'],
  [/Whale trades \(20D\):/g,   'Transakcje wielorybów (20D):'],
  [/Avg DP dominance:/g,       'Śr. dominacja DP:'],
  [/Dynamic calibration:/g,    'Kalibracja dynamiczna:'],
  [/Noise floor=/g,            'Próg szumu='],
  [/streak:/g,                 'seria:'],
  [/sessions\)/g,              'sesji)'],
  [/\bsessions\b/g,            'sesji'],
  [/blocks ≥/g,                'bloków ≥'],
  [/rolling 20D bias/g,        'rolling 20D bias'],
  [/aggressive/g,              'agresywne'],
  [/KEY SWING SIGNAL/g,        'KLUCZOWY SYGNAŁ SWINGOWY'],
  [/VWAP crossings/g,          'krzyżowania VWAP'],
  // Data lake messages
  [/Starting tiered-CVD ingestion:/g,       'Rozpoczynam ingestion tiered-CVD:'],
  [/Creating pre-merge backup:/g,           'Tworzę backup przed mergem:'],
  [/Merging with existing lake, deduplicating by ticker\/date\.\.\./g,
    'Mergowanie z istniejącym lake, deduplikacja po ticker/date...'],
  [/Creating new Parquet lake\.\.\./g,      'Tworzę nowe jezioro Parquet...'],
  [/Saved\. Lake contains/g,               'Zapisano. Lake zawiera'],
  [/daily sessions\./g,                    'dziennych sesji.'],
  // Integrity check messages
  [/Running post-ingest integrity checks\.\.\./g, 'Trwa weryfikacja integralności po imporcie...'],
  [/All lake integrity checks passed\./g,         'Wszystkie testy integralności zdane.'],
  [/ALL checks PASSED — data is clean\./g,        'WSZYSTKIE testy zdane — dane są czyste.'],
  [/SOME checks FAILED — see messages above\./g,  'NIEKTÓRE testy nie powiodły się — sprawdź komunikaty powyżej.'],
  [/Integrity checks error:/g,                    'Błąd testów integralności:'],
  [/Integrity: ALL checks passed/g,               'Integralność: WSZYSTKIE testy zdane'],
  [/Integrity: SOME checks failed/g,              'Integralność: NIEKTÓRE testy nie powiodły się'],
  [/Fetching public context/g,             'Pobieranie kontekstu rynkowego'],
  [/No data for/g,                         'Brak danych dla'],
  [/Load data with --update_file first\./g,'Załaduj dane przez --update_file najpierw.'],
  [/No overlapping dates/g,                'Brak wspólnych dat'],
  [/Chart saved:/g,                        'Wykres zapisany:'],
  [/Chart rendering failed:/g,             'Błąd renderowania wykresu:'],
  // Sections headers
  [/WHALE FLOW SUMMARY/g,   'PODSUMOWANIE PRZEPŁYWÓW WIELORYBÓW'],
  [/SESSION DETAIL/g,        'SZCZEGÓŁY SESJI'],
  [/LAST 20 SESSIONS/g,      'OSTATNIE 20 SESJI'],
  [/LAST 10 SESSIONS/g,      'OSTATNIE 10 SESJI'],
  [/WHALE FLOW ANALYSIS:/g,  'ANALIZA PRZEPŁYWÓW WIELORYBÓW:'],
  [/Dominance threshold:/g,  'Próg dominacji:'],
]

function translateLine(line: string): string {
  if (locale.value !== 'pl') return line
  let out = line
  for (const [re, pl] of PL_MAP) out = out.replace(re, pl)
  return out
}

// Lines to render: typewriter lines + instant lines
const visibleLines = computed(() => {
  const total = props.lines.length
  if (total === 0) return []
  const twCount = Math.min(TYPEWRITER_LINES, total)
  const instantLines = props.lines.slice(twCount)
  return [
    ...typewriterDisplayed.value.map((text, i) => ({ text: translateLine(text ?? ''), tw: true, idx: i })),
    ...instantLines.map((text, i) => ({ text: translateLine(text ?? ''), tw: false, idx: twCount + i })),
  ].filter((e): e is { text: string; tw: boolean; idx: number } => e !== undefined && e !== null)
})

// Color-code terminal output lines
function colorize(line: string): string {
  if (line.includes('❌') || line.includes('ERROR')) return 'text-red-400'
  if (line.includes('✅') || line.includes('ACCUMULATION')) return 'text-emerald-400'
  if (line.includes('⚠️') || line.includes('DIVERGENCE'))  return 'text-amber-400'
  if (line.includes('🔬') || line.includes('integrity') || line.includes('Integrity')) return 'text-violet-400'
  if (line.includes('🎯') || line.includes('SUMMARY'))      return 'text-accent-cyan font-semibold'
  if (line.includes('📊') || line.includes('SESSION'))      return 'text-blue-300'
  if (line.includes('🔹')) return 'text-gray-300'
  if (line.includes('🌊') || line.includes('Data Lake'))    return 'text-purple-400'
  if (line.includes('REGIME') || line.includes('SWING'))    return 'text-accent-cyan'
  if (line.startsWith('=') || line.startsWith('-'))         return 'text-surface-500'
  return 'text-gray-400'
}
</script>

<template>
  <div class="panel overflow-hidden">
    <!-- Title bar -->
    <div v-if="title" class="flex items-center justify-between px-4 py-3 border-b border-border-subtle">
      <div class="flex items-center gap-2">
        <div class="flex gap-1.5">
          <div class="w-3 h-3 rounded-full bg-red-500/70"></div>
          <div class="w-3 h-3 rounded-full bg-amber-500/70"></div>
          <div class="w-3 h-3 rounded-full bg-emerald-500/70"></div>
        </div>
        <span class="text-xs font-mono text-gray-500 ml-2">{{ title }}</span>
      </div>
      <!-- Line counter -->
      <span v-if="lines.length > 0" class="text-xs font-mono text-gray-600">
        {{ lines.length }} {{ lines.length === 1 ? 'line' : 'lines' }}
      </span>
    </div>

    <!-- Terminal body -->
    <div ref="termRef" class="terminal" :style="{ height: height ?? '380px' }">
      <template v-if="visibleLines.length === 0">
        <div class="text-gray-600 italic">{{ t('terminal.awaiting') }}</div>
      </template>
      <template v-else>
        <div
          v-for="entry in visibleLines"
          :key="entry.idx"
          class="leading-5"
          :class="colorize(entry.text)"
        >
          <span>{{ entry.text || '\u00a0' }}</span>
          <!-- Blinking cursor on last typewriter line in progress -->
          <span
            v-if="entry.tw && entry.idx === typewriterDisplayed.length - 1 && !typewriterDone"
            class="inline-block w-1.5 h-3.5 bg-accent-cyan ml-0.5 align-middle animate-[blink_0.9s_step-end_infinite]"
          />
        </div>
      </template>
    </div>
  </div>
</template>
