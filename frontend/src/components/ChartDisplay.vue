<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from "vue";
import { useI18n } from "vue-i18n";
import {
  ZoomIn,
  Download,
  ImageOff,
  TrendingUp,
  TrendingDown,
  Minus,
  X,
} from "lucide-vue-next";

const { t } = useI18n();

const props = defineProps<{
  chartUrl: string | null;
  ticker?: string;
  mode?: "main" | "beta";
  summaryJson?: string | null;
}>();

const lightbox = ref(false);
const imgError = ref(false);

const fullUrl = computed(() => props.chartUrl ?? null);

const summary = computed(() => {
  try {
    return props.summaryJson ? JSON.parse(props.summaryJson) : null;
  } catch {
    return null;
  }
});

const regime = computed<string>(() => summary.value?.regime ?? "");

const regimeClass = computed(() => {
  const r = regime.value;
  if (r.includes("ACCUMULATION")) return "regime-accumulation";
  if (r.includes("DISTRIBUTION")) return "regime-distribution";
  if (r.includes("TOP PROXIMITY")) return "regime-top";
  if (r.includes("STEALTH")) return "regime-stealth";
  if (r) return "regime-neutral";
  return "";
});

const regimeIcon = computed(() => {
  const r = regime.value;
  if (r.includes("ACCUMULATION")) return TrendingUp;
  if (r.includes("DISTRIBUTION")) return TrendingDown;
  return Minus;
});

const dpVol = computed(() => {
  const v = summary.value?.dp_total_vol;
  if (!v) return null;
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1_000) return `${(v / 1_000).toFixed(0)}K`;
  return String(v);
});

const lastDate = computed(() => summary.value?.last_date?.slice(0, 10) ?? null);
const minDom = computed(() => summary.value?.min_dom ?? null);

function onImgError() {
  imgError.value = true;
}
function onImgLoad() {
  imgError.value = false;
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === "Escape") lightbox.value = false;
}
onMounted(() => window.addEventListener("keydown", onKeydown));
onUnmounted(() => window.removeEventListener("keydown", onKeydown));
</script>

<template>
  <div class="panel overflow-hidden">
    <!-- Header -->
    <div
      class="flex items-center justify-between px-4 py-3 border-b border-border-subtle"
    >
      <h3 class="text-sm font-semibold text-gray-300">
        {{
          ticker ? `${ticker} — ${t("chart.flowChart")}` : t("chart.flowChart")
        }}
        <span v-if="mode" class="ml-2 text-xs font-normal text-gray-500"
          >({{ mode }})</span
        >
      </h3>
      <div v-if="fullUrl && !imgError" class="flex gap-2">
        <button
          class="btn-secondary px-3 py-1.5 text-xs"
          @click="lightbox = true"
        >
          <ZoomIn class="w-3.5 h-3.5" /> {{ t("chart.fullscreen") }}
        </button>
        <a :href="fullUrl" download class="btn-secondary px-3 py-1.5 text-xs">
          <Download class="w-3.5 h-3.5" /> {{ t("chart.savePng") }}
        </a>
      </div>
    </div>

    <!-- ── Overlay Stats Bar ────────────────────────────────────────────────── -->
    <div
      v-if="summary && fullUrl"
      class="flex items-center gap-0 border-b border-border-subtle divide-x divide-border-subtle animate-fade-in"
    >
      <!-- Regime -->
      <div v-if="regime" class="flex items-center gap-2 px-4 py-2.5 min-w-0">
        <div
          class="w-6 h-6 rounded-md flex items-center justify-center shrink-0"
          :class="regimeClass"
          style="padding: 3px"
        >
          <component :is="regimeIcon" class="w-3.5 h-3.5" />
        </div>
        <div>
          <p
            class="text-xs text-gray-600 uppercase tracking-wider leading-none"
          >
            Regime
          </p>
          <p class="text-xs font-semibold text-white truncate max-w-[140px]">
            {{ regime }}
          </p>
        </div>
      </div>

      <!-- DP Volume -->
      <div v-if="dpVol" class="flex items-center gap-2 px-4 py-2.5">
        <div>
          <p
            class="text-xs text-gray-600 uppercase tracking-wider leading-none"
          >
            DP Vol
          </p>
          <p class="text-sm font-mono font-bold text-accent-cyan">
            {{ dpVol }}
          </p>
        </div>
      </div>

      <!-- Min Dom threshold used -->
      <div v-if="minDom !== null" class="flex items-center gap-2 px-4 py-2.5">
        <div>
          <p
            class="text-xs text-gray-600 uppercase tracking-wider leading-none"
          >
            Min Dom
          </p>
          <p class="text-sm font-mono font-bold text-gray-300">{{ minDom }}%</p>
        </div>
      </div>

      <!-- Last date -->
      <div v-if="lastDate" class="flex items-center gap-2 px-4 py-2.5 ml-auto">
        <div>
          <p
            class="text-xs text-gray-600 uppercase tracking-wider leading-none"
          >
            Last session
          </p>
          <p class="text-sm font-mono font-bold text-gray-300">
            {{ lastDate }}
          </p>
        </div>
      </div>
    </div>

    <!-- Chart image / states -->
    <div class="p-4">
      <div
        v-if="!fullUrl"
        class="h-64 flex flex-col items-center justify-center text-gray-600"
      >
        <ImageOff class="w-10 h-10 mb-3" />
        <p class="text-sm">{{ t("chart.noChart") }}</p>
      </div>
      <div
        v-else-if="imgError"
        class="h-64 flex flex-col items-center justify-center text-gray-600"
      >
        <ImageOff class="w-10 h-10 mb-3 text-red-500/50" />
        <p class="text-sm text-red-400">{{ t("chart.loadError") }}</p>
      </div>
      <img
        v-else
        :src="fullUrl"
        :alt="`${ticker} dark pool chart`"
        class="w-full rounded-lg cursor-zoom-in hover:opacity-90 transition-opacity"
        loading="lazy"
        @error="onImgError"
        @load="onImgLoad"
        @click="lightbox = true"
      />
    </div>

    <!-- Lightbox -->
    <Teleport to="body">
      <div
        v-if="lightbox"
        class="fixed inset-0 z-50 bg-black/90 flex items-center justify-center p-4"
        @click.self="lightbox = false"
      >
        <!-- Close button — always visible in top-right corner -->
        <button
          class="absolute top-3 right-3 z-10 flex items-center gap-1.5 bg-surface-800/80 hover:bg-surface-700 text-gray-400 hover:text-white rounded-lg px-3 py-1.5 text-sm transition-colors backdrop-blur-sm"
          @click="lightbox = false"
        >
          <X class="w-4 h-4" /> {{ t("chart.closeHint") }}
        </button>
        <div class="relative max-w-7xl w-full">
          <img
            :src="fullUrl!"
            :alt="ticker ? `${ticker} chart fullscreen` : 'chart fullscreen'"
            class="w-full rounded-xl shadow-2xl cursor-zoom-out"
            @click="lightbox = false"
          />
        </div>
      </div>
    </Teleport>
  </div>
</template>
