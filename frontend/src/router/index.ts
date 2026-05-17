import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '../stores/authStore'
import MainView from '../views/MainView.vue'
import HistoryView from '../views/HistoryView.vue'
import GuideView from '../views/GuideView.vue'
import BetaView from '../views/BetaView.vue'
import SwingView from '../views/SwingView.vue'
import AssistantView from '../views/AssistantView.vue'
import ChatHistoryView from '../views/ChatHistoryView.vue'
import MarginView from '../views/MarginView.vue'
import LoginView from '../views/LoginView.vue'
import RegisterView from '../views/RegisterView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    // ── Public routes (no auth required) ───────────────────────────────────────
    { path: '/login', component: LoginView, meta: { requiresAuth: false } },
    { path: '/register', component: RegisterView, meta: { requiresAuth: false } },

    // ── Protected routes ───────────────────────────────────────────────────────
    { path: '/', component: MainView, meta: { requiresAuth: true } },
    { path: '/beta', component: BetaView, meta: { requiresAuth: true } },
    { path: '/history', component: HistoryView, meta: { requiresAuth: true } },
    { path: '/guide', component: GuideView, meta: { requiresAuth: true } },
    { path: '/swing', component: SwingView, meta: { requiresAuth: true } },
    { path: '/assistant', component: AssistantView, meta: { requiresAuth: true } },
    { path: '/chat-history', component: ChatHistoryView, meta: { requiresAuth: true } },
    { path: '/margin', component: MarginView, meta: { requiresAuth: true } },
    {
      path: '/earnings',
      name: 'earnings',
      component: () => import('../views/EarningsView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/crypto',
      name: 'crypto',
      component: () => import('../views/CryptoView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/earnings-history',
      name: 'earnings-history',
      component: () => import('../views/EarningsHistoryView.vue'),
      meta: { requiresAuth: true },
    },
  ],
})

// ── Navigation guard ───────────────────────────────────────────────────────────
router.beforeEach(async (to) => {
  const authStore = useAuthStore()

  if (to.meta.requiresAuth) {
    // No token at all → redirect immediately
    if (!authStore.isAuthenticated) {
      return { path: '/login' }
    }
    // Token exists in localStorage but user not yet validated against the server.
    // This catches the "server was restarted, old token still in localStorage" case.
    if (!authStore.user) {
      await authStore.fetchMe()
      if (!authStore.isAuthenticated) {
        // Server rejected the token (401) — clear tokens and send to login
        return { path: '/login' }
      }
    }
  }

  // Redirect already-authenticated users away from login/register
  if (!to.meta.requiresAuth && authStore.isAuthenticated) {
    return { path: '/' }
  }
})

export default router
