import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WithdrawalView from '@/views/WithdrawalView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/withdrawal-flow', name: 'withdrawal-flow', component: WithdrawalView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
