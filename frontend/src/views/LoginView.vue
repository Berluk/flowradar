<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { Waves, LogIn } from 'lucide-vue-next'
import { useAuthStore } from '../stores/authStore'
import { useDataReadinessStore } from '../stores/dataReadinessStore'
import { useWatchlistStore } from '../stores/watchlistStore'

const router = useRouter()
const { t } = useI18n()
const authStore = useAuthStore()
const readinessStore = useDataReadinessStore()
const watchlistStore = useWatchlistStore()

const email = ref('')
const password = ref('')
const error = ref<string | null>(null)
const loading = ref(false)

async function handleLogin() {
  error.value = null
  loading.value = true
  try {
    await authStore.login(email.value.trim(), password.value)
    readinessStore.fetchReadiness()
    watchlistStore.fetchWatchlist()
    await router.push('/')
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : t('auth.loginError')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="min-h-screen bg-surface-900 flex items-center justify-center px-4">
    <div class="w-full max-w-sm">

      <!-- Logo -->
      <div class="flex items-center justify-center gap-2.5 mb-8">
        <div class="w-10 h-10 rounded-xl bg-accent-cyan/10 flex items-center justify-center">
          <Waves class="w-5 h-5 text-accent-cyan" />
        </div>
        <div>
          <div class="font-bold text-white text-lg tracking-tight leading-tight">WhalePool</div>
          <div class="text-xs text-gray-500 font-mono">Dark Pool Flow</div>
        </div>
      </div>

      <!-- Card -->
      <div class="bg-surface-800 border border-border-subtle rounded-xl p-8">
        <h1 class="text-white font-semibold text-lg mb-1">{{ t('auth.loginTitle') }}</h1>
        <p class="text-gray-400 text-sm mb-6">{{ t('auth.loginSubtitle') }}</p>

        <form @submit.prevent="handleLogin" class="flex flex-col gap-4">
          <!-- Email -->
          <div>
            <label class="block text-xs text-gray-400 mb-1.5 font-mono uppercase tracking-wide">
              {{ t('auth.emailLabel') }}
            </label>
            <input
              v-model="email"
              type="email"
              autocomplete="email"
              required
              :placeholder="t('auth.emailPlaceholder')"
              class="w-full bg-surface-900 border border-border-subtle rounded-lg px-3 py-2.5
                     text-white text-sm placeholder-gray-600 focus:outline-none
                     focus:border-accent-cyan/50 transition-colors"
            />
          </div>

          <!-- Password -->
          <div>
            <label class="block text-xs text-gray-400 mb-1.5 font-mono uppercase tracking-wide">
              {{ t('auth.passwordLabel') }}
            </label>
            <input
              v-model="password"
              type="password"
              autocomplete="current-password"
              required
              :placeholder="t('auth.passwordPlaceholder')"
              class="w-full bg-surface-900 border border-border-subtle rounded-lg px-3 py-2.5
                     text-white text-sm placeholder-gray-600 focus:outline-none
                     focus:border-accent-cyan/50 transition-colors"
            />
          </div>

          <!-- Error -->
          <div v-if="error" class="text-red-400 text-sm bg-red-400/10 border border-red-400/20 rounded-lg px-3 py-2">
            {{ error }}
          </div>

          <!-- Submit -->
          <button
            type="submit"
            :disabled="loading"
            class="mt-1 w-full flex items-center justify-center gap-2 bg-accent-cyan text-surface-900
                   font-semibold text-sm rounded-lg px-4 py-2.5 hover:bg-accent-cyan/90
                   disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
          >
            <LogIn v-if="!loading" class="w-4 h-4" />
            <span>{{ loading ? t('auth.loggingIn') : t('auth.loginButton') }}</span>
          </button>
        </form>
      </div>

      <!-- Register link -->
      <p class="text-center text-sm text-gray-500 mt-4">
        {{ t('auth.noAccount') }}
        <router-link to="/register" class="text-accent-cyan hover:underline">
          {{ t('auth.registerLink') }}
        </router-link>
      </p>
    </div>
  </div>
</template>
