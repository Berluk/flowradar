<script setup lang="ts">
/**
 * OdometerNumber.vue — Animated odometer-style number display.
 * Each digit "rolls in" from above when value changes.
 */
import { computed, ref, watch } from 'vue'

const props = defineProps<{ value: number }>()

const displayed = ref(props.value)

// Split number into individual digit characters (including commas)
const digits = computed(() => {
  return displayed.value.toLocaleString('en-US').split('')
})

// Bump key to re-trigger animation on change
const animKey = ref(0)

watch(() => props.value, (newVal) => {
  displayed.value = newVal
  animKey.value++
})
</script>

<template>
  <span class="inline-flex items-end font-mono font-bold tabular-nums">
    <span
      v-for="(char, i) in digits"
      :key="`${animKey}-${i}`"
      :class="char === ',' ? 'text-gray-600 mx-px' : 'odo-digit'"
    >
      <span v-if="char !== ','">{{ char }}</span>
      <template v-else>{{ char }}</template>
    </span>
  </span>
</template>

