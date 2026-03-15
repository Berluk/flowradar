<script setup lang="ts">
/**
 * HeroHeader.vue — Animated hero with CSS wave + gradient title pulse.
 * Used at the top of MainView and LegacyView.
 */
import { useI18n } from 'vue-i18n'

defineProps<{
  mode: 'main' | 'legacy'
  ticker?: string
  running?: boolean
}>()

const { locale } = useI18n()
const t = (en: string, pl: string) => locale.value === 'pl' ? pl : en
</script>

<template>
  <div class="relative overflow-hidden rounded-2xl mb-2"
       :class="mode === 'main' ? 'hero-main' : 'hero-legacy'">

    <!-- Animated wave background -->
    <div class="absolute inset-0 pointer-events-none">
      <div class="wave wave-1" :class="mode === 'main' ? 'wave-cyan' : 'wave-purple'"></div>
      <div class="wave wave-2" :class="mode === 'main' ? 'wave-cyan' : 'wave-purple'"></div>
      <div class="wave wave-3" :class="mode === 'main' ? 'wave-cyan' : 'wave-purple'"></div>
    </div>

    <!-- Scan line effect -->
    <div class="absolute inset-0 scanlines pointer-events-none opacity-20"></div>

    <div class="relative px-6 py-5 flex items-center justify-between gap-4">
      <div>
        <!-- Gradient animated title -->
        <h1
          class="text-2xl font-bold tracking-tight"
          :class="mode === 'main' ? 'gradient-title-cyan' : 'gradient-title-purple'"
        >
          <span v-if="mode === 'main'">🐋 {{ t('Whale Pool — Main', 'Whale Pool — Main') }}</span>
          <span v-else>⚗️ {{ t('Whale Pool — Legacy', 'Whale Pool — Legacy') }}</span>
        </h1>

        <p class="text-sm mt-1" :class="mode === 'main' ? 'text-cyan-700' : 'text-purple-700'">
          <span v-if="mode === 'main'">{{ t('Dual-stream · Tiered CVD · Block VWAP Direction', 'Dual-stream · Tiered CVD · Kierunek VWAP bloków') }}</span>
          <span v-else>{{ t('Weighted CVD v1 · Classic Lee-Ready · Archive', 'Ważone CVD v1 · Klasyczny Lee-Ready · Archiwum') }}</span>
        </p>
      </div>

      <!-- Live analysis indicator -->
      <div v-if="running" class="flex items-center gap-2 px-3 py-2 rounded-xl bg-black/30 border"
           :class="mode === 'main' ? 'border-accent-cyan/20' : 'border-purple-500/20'">
        <span class="relative flex h-2 w-2">
          <span class="animate-ping absolute inline-flex h-full w-full rounded-full opacity-75"
                :class="mode === 'main' ? 'bg-accent-cyan' : 'bg-purple-400'"></span>
          <span class="relative inline-flex rounded-full h-2 w-2"
                :class="mode === 'main' ? 'bg-accent-cyan' : 'bg-purple-400'"></span>
        </span>
        <span class="text-xs font-mono" :class="mode === 'main' ? 'text-accent-cyan' : 'text-purple-400'">
          {{ ticker ? `${ticker} — ` : '' }}{{ t('Analyzing…', 'Analizowanie…') }}
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.hero-main {
  background: linear-gradient(135deg, rgba(0,255,204,0.04) 0%, rgba(10,14,26,0) 60%);
  border: 1px solid rgba(0,255,204,0.08);
}
.hero-legacy {
  background: linear-gradient(135deg, rgba(139,92,246,0.05) 0%, rgba(10,14,26,0) 60%);
  border: 1px solid rgba(139,92,246,0.08);
}

/* Gradient animated title */
.gradient-title-cyan {
  background: linear-gradient(90deg, #00ffcc, #ffffff, #00ffcc);
  background-size: 200% auto;
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  animation: shine 4s linear infinite;
}
.gradient-title-purple {
  background: linear-gradient(90deg, #a78bfa, #ffffff, #a78bfa);
  background-size: 200% auto;
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  animation: shine 4s linear infinite;
}
@keyframes shine {
  0%   { background-position: 0% center; }
  100% { background-position: 200% center; }
}

/* Floating waves */
.wave {
  position: absolute;
  bottom: -10px;
  left: -20px;
  right: -20px;
  height: 60px;
  border-radius: 50%;
  opacity: 0.06;
}
.wave-cyan  { background: #00ffcc; }
.wave-purple { background: #8b5cf6; }
.wave-1 { animation: wave1 6s ease-in-out infinite; }
.wave-2 { animation: wave1 8s ease-in-out infinite reverse; opacity: 0.04 !important; }
.wave-3 { animation: wave1 10s ease-in-out infinite; opacity: 0.03 !important; transform: scaleX(1.1); }

@keyframes wave1 {
  0%, 100% { transform: translateY(0) scaleX(1); }
  50%       { transform: translateY(-12px) scaleX(1.05); }
}

/* CRT scanlines */
.scanlines {
  background: repeating-linear-gradient(
    0deg,
    transparent,
    transparent 2px,
    rgba(0,0,0,0.15) 2px,
    rgba(0,0,0,0.15) 4px
  );
}
</style>

