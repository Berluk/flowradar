<script setup lang="ts">
/**
 * MarketStatus.vue — Live NYSE market hours indicator.
 * Shows OPEN/CLOSED + countdown to next open/close.
 * Updates every second. No external API needed — pure time math.
 */
import { ref, computed, onMounted, onUnmounted } from 'vue'

// NYSE: Mon–Fri 09:30–16:00 ET (UTC-5 standard / UTC-4 daylight)
function getNYOffset(): number {
  // Quick DST approximation: 2nd Sun Mar → 1st Sun Nov = EDT (UTC-4), else EST (UTC-5)
  const now = new Date()
  const year = now.getUTCFullYear()
  const dstStart = new Date(Date.UTC(year, 2, 8))  // ~Mar 8
  dstStart.setUTCDate(8 + (7 - dstStart.getUTCDay()) % 7)   // 2nd Sunday Mar
  const dstEnd   = new Date(Date.UTC(year, 10, 1)) // ~Nov 1
  dstEnd.setUTCDate(1 + (7 - dstEnd.getUTCDay()) % 7)       // 1st Sunday Nov
  return (now >= dstStart && now < dstEnd) ? -4 : -5
}

function getNYTime() {
  const now = new Date()
  const offset = getNYOffset()
  const ny = new Date(now.getTime() + offset * 3600_000)
  return {
    dow:     ny.getUTCDay(),       // 0=Sun, 6=Sat
    hours:   ny.getUTCHours(),
    minutes: ny.getUTCMinutes(),
    seconds: ny.getUTCSeconds(),
    totalMinutes: ny.getUTCHours() * 60 + ny.getUTCMinutes(),
  }
}

const OPEN_MIN  = 9  * 60 + 30   // 570
const CLOSE_MIN = 16 * 60         // 960

const now = ref(new Date())
let timer: ReturnType<typeof setInterval>

const isWeekday = computed(() => {
  const { dow } = getNYTime()
  return dow >= 1 && dow <= 5
})

const isOpen = computed(() => {
  if (!isWeekday.value) return false
  const { totalMinutes } = getNYTime()
  return totalMinutes >= OPEN_MIN && totalMinutes < CLOSE_MIN
})

function pad(n: number) { return String(n).padStart(2, '0') }

const countdown = computed(() => {
  now.value // reactive trigger
  const { totalMinutes, seconds } = getNYTime()

  if (isOpen.value) {
    // time to close
    const rem = (CLOSE_MIN - totalMinutes) * 60 - seconds
    const h = Math.floor(rem / 3600)
    const m = Math.floor((rem % 3600) / 60)
    const s = rem % 60
    return h > 0 ? `${h}h ${pad(m)}m` : `${pad(m)}m ${pad(s)}s`
  } else {
    // time to next open — find next weekday 09:30
    const { dow } = getNYTime()
    let minutesToOpen = OPEN_MIN - totalMinutes
    if (minutesToOpen <= 0 || !isWeekday.value) {
      // add full days until next weekday
      let daysAhead = 1
      let nextDow = (dow + daysAhead) % 7
      while (nextDow === 0 || nextDow === 6) {
        daysAhead++
        nextDow = (dow + daysAhead) % 7
      }
      minutesToOpen = daysAhead * 1440 + OPEN_MIN - (isWeekday.value ? totalMinutes : getNYTime().totalMinutes)
    }
    const rem = Math.max(0, minutesToOpen * 60 - seconds)
    const h = Math.floor(rem / 3600)
    const m = Math.floor((rem % 3600) / 60)
    return h > 0 ? `${h}h ${pad(m)}m` : `${pad(m)}m`
  }
})

onMounted(() => { timer = setInterval(() => { now.value = new Date() }, 1000) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="hidden sm:flex items-center gap-2 px-3 py-1.5 rounded-lg border transition-all duration-500"
       :class="isOpen
         ? 'bg-emerald-900/20 border-emerald-700/30'
         : 'bg-gray-800/40 border-gray-700/30'"
  >
    <!-- Animated dot -->
    <span class="relative flex h-2 w-2">
      <span
        v-if="isOpen"
        class="animate-ping absolute inline-flex h-full w-full rounded-full opacity-75 bg-emerald-400"
      />
      <span
        class="relative inline-flex rounded-full h-2 w-2"
        :class="isOpen ? 'bg-emerald-400' : 'bg-gray-500'"
      />
    </span>

    <span class="text-xs font-mono font-semibold"
          :class="isOpen ? 'text-emerald-400' : 'text-gray-500'">
      {{ isOpen ? 'NYSE OPEN' : 'CLOSED' }}
    </span>

    <span class="text-xs font-mono text-gray-600">·</span>

    <span class="text-xs font-mono"
          :class="isOpen ? 'text-emerald-600' : 'text-gray-600'">
      {{ isOpen ? 'closes' : 'opens' }} {{ countdown }}
    </span>
  </div>
</template>

