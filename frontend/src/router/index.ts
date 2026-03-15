import { createRouter, createWebHistory } from 'vue-router'
import MainView from '../views/MainView.vue'
import LegacyView from '../views/LegacyView.vue'
import HistoryView from '../views/HistoryView.vue'
import GuideView from '../views/GuideView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/',        component: MainView },
    { path: '/legacy',  component: LegacyView },
    { path: '/history', component: HistoryView },
    { path: '/guide',   component: GuideView },
  ],
})

export default router

