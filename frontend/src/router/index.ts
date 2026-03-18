import { createRouter, createWebHistory } from 'vue-router'
import MainView from '../views/MainView.vue'
import LegacyView from '../views/LegacyView.vue'
import HistoryView from '../views/HistoryView.vue'
import GuideView from '../views/GuideView.vue'
import BetaView from '../views/BetaView.vue'
import SwingView from '../views/SwingView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/',        component: MainView },
    { path: '/beta',    component: BetaView },
    { path: '/legacy',  component: LegacyView },
    { path: '/history', component: HistoryView },
    { path: '/guide',   component: GuideView },
    { path: '/swing',   component: SwingView },
  ],
})

export default router

