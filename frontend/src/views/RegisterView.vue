<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { Waves, UserPlus } from 'lucide-vue-next'
import { useAuthStore } from '../stores/authStore'

const router = useRouter()
const { t } = useI18n()
const authStore = useAuthStore()

const email = ref('')
const username = ref('')
const password = ref('')
const passwordConfirm = ref('')
const error = ref<string | null>(null)
const loading = ref(false)

async function handleRegister() {
  error.value = null
  if (password.value !== passwordConfirm.value) {
    error.value = t('auth.passwordMismatch')
    return
  }
  loading.value = true
  try {
    await authStore.register(
      email.value.trim(),
      username.value.trim(),
      password.value,
      passwordConfirm.value,
    )
    await router.push('/')
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : t('auth.registerError')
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
        <h1 class="text-white font-semibold text-lg mb-1">{{ t('auth.registerTitle') }}</h1>
        <p class="text-gray-400 text-sm mb-6">{{ t('auth.registerSubtitle') }}</p>

        <form @submit.prevent="handleRegister" class="flex flex-col gap-4">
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

          <!-- Username -->
          <div>
            <label class="block text-xs text-gray-400 mb-1.5 font-mono uppercase tracking-wide">
              {{ t('auth.usernameLabel') }}
            </label>
            <input
              v-model="username"
              type="text"
              autocomplete="username"
              required
              :placeholder="t('auth.usernamePlaceholder')"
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
              autocomplete="new-password"
              required
              minlength="8"
              :placeholder="t('auth.passwordNewPlaceholder')"
              class="w-full bg-surface-900 border border-border-subtle rounded-lg px-3 py-2.5
                     text-white text-sm placeholder-gray-600 focus:outline-none
                     focus:border-accent-cyan/50 transition-colors"
            />
          </div>

          <!-- Confirm Password -->
          <div>
            <label class="block text-xs text-gray-400 mb-1.5 font-mono uppercase tracking-wide">
              {{ t('auth.passwordConfirmLabel') }}
            </label>
            <input
              v-model="passwordConfirm"
              type="password"
              autocomplete="new-password"
              required
              :placeholder="t('auth.passwordConfirmPlaceholder')"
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
            <UserPlus v-if="!loading" class="w-4 h-4" />
            <span>{{ loading ? t('auth.registering') : t('auth.registerButton') }}</span>
          </button>
        </form>
      </div>

      <!-- Login link -->
      <p class="text-center text-sm text-gray-500 mt-4">
        {{ t('auth.hasAccount') }}
        <router-link to="/login" class="text-accent-cyan hover:underline">
          {{ t('auth.loginLink') }}
        </router-link>
      </p>
    </div>
  </div>
</template>
