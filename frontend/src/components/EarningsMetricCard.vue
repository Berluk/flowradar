<script setup lang="ts">
/**
 * EarningsMetricCard.vue — Single key-metric display card.
 */
import { computed } from 'vue'

const props = defineProps<{
    label: string
    value: string | number
    beatMiss?: 'beat' | 'miss' | 'inline' | 'unknown'
}>()

const badgeClass = computed(() => {
    switch (props.beatMiss) {
        case 'beat':   return 'bg-green-500/20 text-green-300'
        case 'miss':   return 'bg-red-500/20 text-red-300'
        case 'inline': return 'bg-gray-500/20 text-gray-300'
        default:       return null
    }
})

const badgeLabel = computed(() => {
    switch (props.beatMiss) {
        case 'beat':   return 'Beat'
        case 'miss':   return 'Miss'
        case 'inline': return 'In-line'
        default:       return null
    }
})
</script>

<template>
    <div class="bg-gray-800 rounded-lg p-4 flex flex-col gap-1">
        <span class="text-xs text-gray-400 uppercase tracking-wide">{{ label }}</span>
        <div class="flex items-center gap-2">
            <span class="text-base font-semibold text-gray-100">{{ value ?? '—' }}</span>
            <span v-if="badgeClass" :class="['text-xs px-2 py-0.5 rounded-full font-medium', badgeClass]">
                {{ badgeLabel }}
            </span>
        </div>
    </div>
</template>
