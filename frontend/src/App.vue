<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { Activity, FlaskConical, History, Waves, BookOpen, TestTube2, TrendingUp } from 'lucide-vue-next'
import LangSwitcher from './components/LangSwitcher.vue'
import MarketStatus from './components/MarketStatus.vue'
import DataTicker from './components/DataTicker.vue'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const tabs = [
  { name: 'main',    labelKey: 'nav.whalePool', path: '/',        icon: Activity,     accent: 'text-accent-cyan' },
  { name: 'swing',   labelKey: 'nav.swing',     path: '/swing',   icon: TrendingUp,   accent: 'text-emerald-400' },
  { name: 'beta',    labelKey: 'nav.beta',      path: '/beta',    icon: TestTube2,    accent: 'text-orange-400' },
  { name: 'legacy',  labelKey: 'nav.legacy',    path: '/legacy',  icon: FlaskConical, accent: 'text-purple-400' },
  { name: 'history', labelKey: 'nav.history',   path: '/history', icon: History,      accent: 'text-amber-400' },
  { name: 'guide',   labelKey: 'nav.guide',     path: '/guide',   icon: BookOpen,     accent: 'text-emerald-400' },
]

function isActive(path: string) {
  return route.path === path
}
</script>

<template>
  <div class="min-h-screen bg-surface-900 font-sans relative">
    <nav class="sticky top-0 z-40 bg-surface-800/90 backdrop-blur-md border-b border-border-subtle">
      <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div class="flex items-center gap-4 h-14">
          <!-- Logo -->
          <div class="flex items-center gap-2.5 mr-4">
            <div class="w-8 h-8 rounded-lg bg-accent-cyan/10 flex items-center justify-center">
              <Waves class="w-4 h-4 text-accent-cyan" />
            </div>
            <span class="font-bold text-white text-sm tracking-tight">WhalePool</span>
            <span class="text-xs text-gray-600 font-mono hidden sm:block">Dark Pool</span>
          </div>

          <!-- Tabs -->
          <div class="flex gap-1">
            <button
              v-for="tab in tabs"
              :key="tab.name"
              class="nav-tab"
              :class="{ active: isActive(tab.path) }"
              @click="router.push(tab.path)"
            >
              <component :is="tab.icon" class="w-4 h-4" :class="isActive(tab.path) ? tab.accent : ''" />
              <span>{{ t(tab.labelKey) }}</span>
            </button>
          </div>

          <div class="ml-auto flex items-center gap-3">
            <MarketStatus />
            <LangSwitcher />
          </div>
        </div>
      </div>
    </nav>

    <!-- Scrolling data ticker below navbar -->
    <DataTicker />

    <main class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 relative z-10">
      <router-view />
    </main>
  </div>
</template>
