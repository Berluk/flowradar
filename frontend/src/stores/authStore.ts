/**
 * authStore.ts — Pinia store for authentication state.
 *
 * Manages:
 *   - JWT access/refresh token lifecycle (persisted in localStorage)
 *   - Current user profile
 *   - login(), register(), logout(), fetchMe(), refreshAccessToken()
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

export interface AuthUser {
  id: number
  email: string
  username: string
  plan_tier: string
  is_beta_tester: boolean
  date_joined: string
  last_login: string | null
}

export const useAuthStore = defineStore('auth', () => {
  // ── State ────────────────────────────────────────────────────────────────────
  const user = ref<AuthUser | null>(null)
  const accessToken = ref<string | null>(localStorage.getItem('fr_access'))
  const refreshToken = ref<string | null>(localStorage.getItem('fr_refresh'))

  // ── Computed ─────────────────────────────────────────────────────────────────
  const isAuthenticated = computed(() => !!accessToken.value)

  // ── Token helpers ─────────────────────────────────────────────────────────────
  function _setTokens(access: string, refresh: string): void {
    accessToken.value = access
    refreshToken.value = refresh
    localStorage.setItem('fr_access', access)
    localStorage.setItem('fr_refresh', refresh)
  }

  function _clearTokens(): void {
    accessToken.value = null
    refreshToken.value = null
    user.value = null
    localStorage.removeItem('fr_access')
    localStorage.removeItem('fr_refresh')
  }

  // ── Actions ───────────────────────────────────────────────────────────────────

  /**
   * Authenticate with email + password. Stores JWT tokens and user profile.
   * @throws Error with a human-readable message on failure.
   */
  async function login(email: string, password: string): Promise<void> {
    const res = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    })
    const data = await res.json()
    if (!res.ok) {
      const msg = data.non_field_errors?.[0] ?? data.detail ?? 'Login failed'
      throw new Error(msg)
    }
    _setTokens(data.access, data.refresh)
    user.value = data.user
  }

  /**
   * Create a new account. Stores JWT tokens and user profile on success.
   * @throws Error with the first validation error message on failure.
   */
  async function register(
    email: string,
    username: string,
    password: string,
    passwordConfirm: string,
  ): Promise<void> {
    const res = await fetch('/api/auth/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, username, password, password_confirm: passwordConfirm }),
    })
    const data = await res.json()
    if (!res.ok) {
      const firstError = (Object.values(data).flat()[0] as string) ?? 'Registration failed'
      throw new Error(firstError)
    }
    _setTokens(data.access, data.refresh)
    user.value = data.user
  }

  /**
   * Fetch current user profile using stored access token.
   * On 401, attempts a silent token refresh before giving up.
   * Only clears tokens if the refresh token is also expired/missing.
   */
  async function fetchMe(): Promise<void> {
    if (!accessToken.value) return
    const res = await fetch('/api/auth/me', {
      headers: { Authorization: `Bearer ${accessToken.value}` },
    })
    if (res.ok) {
      user.value = await res.json()
      return
    }
    if (res.status === 401) {
      // Access token expired — try silent refresh before logging the user out
      const refreshed = await refreshAccessToken()
      if (!refreshed) return // refreshAccessToken already called _clearTokens()
      const retry = await fetch('/api/auth/me', {
        headers: { Authorization: `Bearer ${accessToken.value}` },
      })
      if (retry.ok) {
        user.value = await retry.json()
      } else {
        _clearTokens()
      }
      return
    }
    _clearTokens()
  }

  /**
   * Attempt to get a new access token using the stored refresh token.
   * @returns true if refresh succeeded, false if refresh token is expired/missing.
   */
  async function refreshAccessToken(): Promise<boolean> {
    if (!refreshToken.value) return false
    const res = await fetch('/api/auth/token/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh: refreshToken.value }),
    })
    if (!res.ok) {
      _clearTokens()
      return false
    }
    const data = await res.json()
    _setTokens(data.access, data.refresh ?? refreshToken.value!)
    return true
  }

  /** Clear tokens and user profile — effectively logs the user out. */
  function logout(): void {
    _clearTokens()
  }

  return {
    // state
    user,
    accessToken,
    // computed
    isAuthenticated,
    // actions
    login,
    register,
    fetchMe,
    refreshAccessToken,
    logout,
  }
})
