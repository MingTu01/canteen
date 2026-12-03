import { createRouter, createWebHashHistory } from 'vue-router'
import { loadConfig } from '@/api'
import { perfNavStart, perfNavEnd } from '@/utils/runtimePerf'

const routes = [
  { path: '/', name: 'Home', component: () => import('@/views/Home.vue') },
  { path: '/settings', name: 'Settings', component: () => import('@/views/Settings.vue') },
  // ===== 订餐流程 =====
  { path: '/order', name: 'OrderStandby', component: () => import('@/views/OrderStandby.vue') },
  { path: '/order/menu', name: 'OrderMenu', component: () => import('@/views/OrderMenu.vue') },
  { path: '/order/select', name: 'OrderSelect', component: () => import('@/views/OrderSelect.vue') },
  { path: '/order/query', name: 'OrderQuery', component: () => import('@/views/OrderQuery.vue') },
  // ===== 取餐流程 =====
  { path: '/pickup', name: 'PickupStandby', component: () => import('@/views/PickupStandby.vue') },
  { path: '/pickup/verify', name: 'PickupVerify', component: () => import('@/views/PickupVerify.vue') },
  { path: '/pickup/info', name: 'PickupInfo', component: () => import('@/views/PickupInfo.vue') },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

// 路由守卫:未绑定终端时强制跳转 /settings;已绑定时 /settings 也允许访问(操作需管理员密码)
router.beforeEach((to, from, next) => {
  // 运行期度量:记录切换起点。用户抱怨的"切页卡一下"正是这一段
  perfNavStart(to.path, from.path)
  const cfg = loadConfig()
  if (!cfg && to.path !== '/settings') {
    next('/settings')
  } else {
    next()
  }
})

/**
 * 运行期度量:记录切换终点。
 *
 * 用「两层 rAF」而不是 nextTick:nextTick 只保证 DOM 已更新,
 * 而用户感知的卡顿还包括样式计算与首次绘制;跨过一帧才算真正"看到了新页面"。
 * 代价是每次测量含约 1 帧(~16ms)的固定偏移 —— 绝对值略偏大,
 * 但各版本口径一致,做优化前后对比是有效的。
 */
router.afterEach(() => {
  requestAnimationFrame(() => requestAnimationFrame(perfNavEnd))
})

export default router
