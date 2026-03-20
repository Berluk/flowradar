import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '../stores/authStore'
import MainView from '../views/MainView.vue'
import LegacyView from '../views/LegacyView.vue'
import HistoryView from '../views/HistoryView.vue'
import GuideView from '../views/GuideView.vue'
import BetaView from '../views/BetaView.vue'
import SwingView from '../views/SwingView.vue'
import LoginView from '../views/LoginView.vue'
import RegisterView from '../views/RegisterView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    // ── Public routes (no auth required) ───────────────────────────────────────
    { path: '/login',    component: LoginView,    meta: { requiresAuth: false } },
    { path: '/register', component: RegisterView, meta: { requiresAuth: false } },

    // ── Protected routes ───────────────────────────────────────────────────────
    { path: '/',        component: MainView,    meta: { requiresAuth: true } },
    { path: '/beta',    component: BetaView,    meta: { requiresAuth: true } },
    { path: '/legacy',  component: LegacyView,  meta: { requiresAuth: true } },
    { path: '/history', component: HistoryView, meta: { requiresAuth: true } },
    { path: '/guide',   component: GuideView,   meta: { requiresAuth: true } },
    { path: '/swing',   component: SwingView,   meta: { requiresAuth: true } },
  ],
})

// ── Navigation guard ───────────────────────────────────────────────────────────
router.beforeEach(async (to) => {
  const authStore = useAuthStore()

  if (to.meta.requiresAuth && !authStore.isAuthenticated) {
    return { path: '/login' }
  }

  // Redirect already-authenticated users away from login/register
  if (!to.meta.requiresAuth && authStore.isAuthenticated) {
    return { path: '/' }
  }
})

export default router
