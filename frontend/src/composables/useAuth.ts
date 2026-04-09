/**
 * useAuth.ts — JWT-aware fetch wrapper composable.
 *
 * Provides authFetch() that:
 *   1. Attaches `Authorization: Bearer <token>` to every request
 *   2. On 401: attempts token refresh, then retries the request once
 *   3. On second 401: clears tokens and redirects to /login
 *
 * Usage:
 *   const { authFetch } = useAuth()
 *   const res = await authFetch('/api/auth/me')
 */
import { useRouter } from 'vue-router'
import { useAuthStore } from '../stores/authStore'

export function useAuth() {
  const authStore = useAuthStore()
  const router = useRouter()

  /**
   * Fetch wrapper that handles JWT attachment and 401 auto-refresh.
   *
   * @param input - URL or Request object
   * @param init  - Standard RequestInit options
   * @returns Response from the server
   */
  async function authFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
    const headers = new Headers(init.headers)

    if (authStore.accessToken) {
      headers.set('Authorization', `Bearer ${authStore.accessToken}`)
    }

    let res = await fetch(input, { ...init, headers })

    if (res.status === 401) {
      // Attempt token refresh
      const refreshed = await authStore.refreshAccessToken()

      if (refreshed && authStore.accessToken) {
        // Retry the original request with the new access token
        headers.set('Authorization', `Bearer ${authStore.accessToken}`)
        res = await fetch(input, { ...init, headers })
      } else {
        // Refresh failed — redirect to login
        authStore.logout()
        await router.push('/login')
      }
    }

    return res
  }

  return { authFetch }
}
