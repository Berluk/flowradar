<script setup lang="ts">
import { onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useI18n } from "vue-i18n";
import {
  Activity,
  Bitcoin,
  Bot,
  FileText,
  History,
  Waves,
  BookOpen,
  TestTube2,
  TrendingUp,
  ShieldAlert,
  LogOut,
  User,
} from "lucide-vue-next";
import LangSwitcher from "./components/LangSwitcher.vue";
import MarketStatus from "./components/MarketStatus.vue";
import DataTicker from "./components/DataTicker.vue";
import DataReadinessBanner from "./components/DataReadinessBanner.vue";
import { useAuthStore } from "./stores/authStore";
import { useDataReadinessStore } from "./stores/dataReadinessStore";
import { useWatchlistStore } from "./stores/watchlistStore";

const route = useRoute();
const router = useRouter();
const { t } = useI18n();
const authStore = useAuthStore();
const readinessStore = useDataReadinessStore();
const watchlistStore = useWatchlistStore();

// Rehydrate user profile on app load (token already in localStorage).
// If the server rejects the token (e.g. after a restart), clear tokens and
// redirect to login so the user never sees a broken partial view.
onMounted(async () => {
  if (authStore.isAuthenticated && !authStore.user) {
    await authStore.fetchMe();
    if (!authStore.isAuthenticated) {
      router.push("/login");
      return;
    }
  }
  if (authStore.isAuthenticated) {
    readinessStore.fetchReadiness();
    watchlistStore.fetchWatchlist();
  }
});

const tabs = [
  {
    name: "main",
    labelKey: "nav.whalePool",
    path: "/",
    icon: Activity,
    accent: "text-accent-cyan",
  },
  {
    name: "swing",
    labelKey: "nav.swing",
    path: "/swing",
    icon: TrendingUp,
    accent: "text-emerald-400",
  },
  {
    name: "beta",
    labelKey: "nav.beta",
    path: "/beta",
    icon: TestTube2,
    accent: "text-orange-400",
  },
  {
    name: "history",
    labelKey: "nav.history",
    path: "/history",
    icon: History,
    accent: "text-amber-400",
  },
  {
    name: "guide",
    labelKey: "nav.guide",
    path: "/guide",
    icon: BookOpen,
    accent: "text-emerald-400",
  },
  {
    name: "assistant",
    labelKey: "nav.assistant",
    path: "/assistant",
    icon: Bot,
    accent: "text-violet-400",
  },
  {
    name: "margin",
    labelKey: "nav.margin",
    path: "/margin",
    icon: ShieldAlert,
    accent: "text-red-400",
  },
  {
    name: "earnings",
    labelKey: "nav.earnings",
    path: "/earnings",
    icon: FileText,
    accent: "text-violet-400",
  },
  {
    name: "crypto",
    labelKey: "nav.crypto",
    path: "/crypto",
    icon: Bitcoin,
    accent: "text-yellow-400",
  },
];

function isActive(path: string) {
  return route.path === path;
}

async function handleLogout() {
  authStore.logout();
  await router.push("/login");
}
</script>

<template>
  <div class="min-h-screen bg-surface-900 font-sans relative overflow-x-hidden">
    <nav
      class="sticky top-0 z-40 bg-surface-800/90 backdrop-blur-md border-b border-border-subtle"
    >
      <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div
          class="grid grid-cols-[auto_1fr_auto] items-center h-14 gap-x-2 lg:gap-x-4"
        >
          <!-- Logo -->
          <div class="flex items-center gap-2.5 shrink-0">
            <div
              class="w-8 h-8 rounded-lg bg-accent-cyan/10 flex items-center justify-center"
            >
              <Waves class="w-4 h-4 text-accent-cyan" />
            </div>
            <span class="font-bold text-white text-sm tracking-tight"
              >WhalePool</span
            >
            <span class="text-xs text-gray-600 font-mono hidden sm:block"
              >Dark Pool</span
            >
          </div>

          <!-- Tabs (only when authenticated) -->
          <div
            v-if="authStore.isAuthenticated"
            class="flex gap-0.5 lg:gap-1 min-w-0"
          >
            <div
              v-for="tab in tabs"
              :key="tab.name"
              class="relative group shrink-0"
            >
              <button
                class="nav-tab"
                :class="{ active: isActive(tab.path) }"
                @click="router.push(tab.path)"
              >
                <component
                  :is="tab.icon"
                  class="w-4 h-4"
                  :class="isActive(tab.path) ? tab.accent : ''"
                />
              </button>
              <!-- Tooltip -->
              <div
                class="pointer-events-none absolute top-full left-1/2 -translate-x-1/2 mt-2
                       px-2 py-1 rounded-md bg-surface-700 border border-border-subtle
                       text-xs text-gray-300 whitespace-nowrap shadow-lg
                       opacity-0 group-hover:opacity-100 transition-opacity delay-300 duration-150 z-50"
              >
                {{ t(tab.labelKey) }}
                <div class="absolute -top-1 left-1/2 -translate-x-1/2 w-2 h-2 bg-surface-700 border-l border-t border-border-subtle rotate-45" />
              </div>
            </div>
          </div>
          <div v-else />

          <div class="flex items-center gap-2 lg:gap-3 shrink-0">
            <MarketStatus />
            <LangSwitcher />

            <!-- User menu (authenticated) -->
            <template v-if="authStore.isAuthenticated">
              <div
                class="flex items-center gap-2 text-gray-400 text-xs font-mono"
              >
                <User class="w-3.5 h-3.5" />
                <span class="hidden sm:block">{{
                  authStore.user?.username ?? "…"
                }}</span>
              </div>
              <button
                class="flex items-center gap-1.5 text-gray-500 hover:text-red-400 text-xs transition-colors"
                :title="t('nav.logout')"
                @click="handleLogout"
              >
                <LogOut class="w-3.5 h-3.5" />
                <span class="hidden sm:block">{{ t("nav.logout") }}</span>
              </button>
            </template>
          </div>
        </div>
      </div>
    </nav>

    <!-- Scrolling data ticker below navbar -->
    <DataTicker />

    <!-- NYSE-calendar data readiness banner (visible when authenticated) -->
    <DataReadinessBanner v-if="authStore.isAuthenticated" />

    <main class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 relative z-10">
      <router-view />
    </main>
  </div>
</template>
