<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { setLocale, type Locale } from '../i18n'

const { locale } = useI18n()

const langs: { code: Locale; flag: string; label: string }[] = [
  { code: 'en', flag: '🇺🇸', label: 'EN' },
  { code: 'pl', flag: '🇵🇱', label: 'PL' },
]

function select(code: Locale) {
  setLocale(code)
}
</script>

<template>
  <div class="flex items-center gap-0.5 bg-surface-700 rounded-lg p-0.5 border border-border-muted">
    <button
      v-for="lang in langs"
      :key="lang.code"
      class="flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium transition-all duration-150"
      :class="locale === lang.code
        ? 'bg-surface-500 text-white shadow-sm'
        : 'text-gray-500 hover:text-gray-300'"
      @click="select(lang.code)"
    >
      <span>{{ lang.flag }}</span>
      <span>{{ lang.label }}</span>
    </button>
  </div>
</template>

