<script setup lang="ts">
import { onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useI18n } from "vue-i18n";
import {
  Activity,
  History,
  Waves,
  BookOpen,
  TestTube2,
  TrendingUp,
  LogOut,
  User,
} from "lucide-vue-next";
import LangSwitcher from "./components/LangSwitcher.vue";
import MarketStatus from "./components/MarketStatus.vue";
import DataTicker from "./components/DataTicker.vue";
import DataReadinessBanner from "./components/DataReadinessBanner.vue";
import { useAuthStore } from "./stores/authStore";
import { useDataReadinessStore } from "./stores/dataReadinessStore";

const route = useRoute();
const router = useRouter();
const { t } = useI18n();
const authStore = useAuthStore();
const readinessStore = useDataReadinessStore();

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
        <div class="grid grid-cols-[auto_1fr_auto] items-center h-14 gap-x-2 lg:gap-x-4">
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
            class="flex gap-0.5 lg:gap-1 min-w-0 overflow-x-auto scrollbar-none"
          >
            <button
              v-for="tab in tabs"
              :key="tab.name"
              class="nav-tab shrink-0"
              :class="{ active: isActive(tab.path) }"
              @click="router.push(tab.path)"
            >
              <component
                :is="tab.icon"
                class="w-4 h-4"
                :class="isActive(tab.path) ? tab.accent : ''"
              />
              <span class="hidden xl:inline">{{ t(tab.labelKey) }}</span>
            </button>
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
