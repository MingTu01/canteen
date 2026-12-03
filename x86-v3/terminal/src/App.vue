<script setup lang="ts">
import { RouterView } from 'vue-router'
import { onMounted, onUnmounted, watch, computed } from 'vue'
import { useRoute } from 'vue-router'
import { loadConfig } from '@/api'
import { initLocalCache, destroyLocalCache } from '@/utils/cache'
import { initEmployeeCache, destroyEmployeeCache } from '@/utils/employeeCache'
import AdminEntryZone from '@/components/AdminEntryZone.vue'
import BrandingBg from '@/components/BrandingBg.vue'
import UpdateBadge from '@/components/UpdateBadge.vue'
import { brandingState, purgeOldBrandingCache, fetchBranding } from '@/store/branding'
import { loadRuntimeConfig } from '@/store/terminalSettings'
import { startServerTimeSync, startServerTimeTick } from '@/utils/serverTime'

const route = useRoute()

/**
 * 跨路由缓存白名单(按组件名匹配,<script setup> 以文件名自动作为组件 name)。
 *
 * 背景:此前这里是裸 <RouterView/>,每次切页都是「旧页整树卸载 + 新页整树挂载」,
 * 新页 onMounted 还要重跑 loadConfig / loadMenu / fetchOrderedOrders ——
 * 这正是用户感知到的「切换画面卡一下」。
 *
 * 只缓存「订餐流程里会被反复来回切换、且重建成本高」的页面:
 *   OrderQuery 查询页 —— 与选菜页来回切,重建要重拉订单列表
 *   (OrderSelect 选菜页在重构为三栏布局后加入,见实施文档阶段 C)
 *
 * 明确不缓存:
 *   OrderStandby / PickupStandby 待机页 —— 每次进入必须重置流程状态
 *   PickupVerify / PickupInfo    取餐页 —— 含员工姓名与余额,且时效敏感,必须整树重建
 *   OrderMenu                    菜单页 —— 10 秒中转页,每次需显示最新余额
 *   Home / Settings              首页与设置 —— 需重新拉取配置与绑定状态
 */
const KEEP_ALIVE_VIEWS = ['OrderQuery']

/**
 * 品牌信息(Logo / 背景图)定时校验间隔。
 *
 * 终端开机后常长期停留在待机页,若只靠"启动 + 路由变化"两个时机拉取,
 * 后台换图后可能长时间不生效。定时后台校验保证最迟 5 分钟内自动更新。
 * 请求带 ETag(后端数据未变返回 304),且新旧图片路径相同时不会覆盖已有
 * blob URL,因此不会引发背景闪烁。
 */
const BRANDING_REFRESH_INTERVAL = 5 * 60 * 1000
let brandingTimer = 0

/** 根据终端绑定状态初始化本地缓存(SSE + IndexedDB + 员工/头像预加载) */
function syncCache() {
  const config = loadConfig()
  if (config?.storeId && config?.token) {
    initLocalCache(config.storeId).catch(() => {
      /* 静默失败,不影响主流程 */
    })
    // 后台预加载员工列表 + 头像(不阻塞启动,店铺隔离)
    initEmployeeCache(config.storeId).catch(() => {})
    // 加载品牌信息(含背景图),全局 BrandingBg 依赖此数据
    fetchBranding({ background: true }).catch(() => {})
  } else {
    destroyLocalCache()
    destroyEmployeeCache().catch(() => {})
  }
}

/**
 * 全局背景遮罩透明度:取餐验证页需更暗(0.5)让弹窗清晰,其余页面 0.15
 */
const bgOverlayOpacity = computed(() => {
  return route.path === '/pickup/verify' ? 0.5 : 0.15
})

onMounted(() => {
  // 清理旧版本 branding 缓存(含相对路径 URL 的数据)
  purgeOldBrandingCache()
  syncCache()
  // 加载 Python 侧运行时配置(window_mode/card_interval/idle_timeout)
  // 浏览器环境静默跳过(保留默认值)
  loadRuntimeConfig().catch(() => {})
  // 启动服务器时间同步(所有业务时间以服务器为准,防止改本机时间)
  startServerTimeSync()
  // 启动响应式服务器时钟:驱动「今天 / 可订日期窗口 / 截止时间判定」跨天自动重算
  // (终端 7x24 常驻,页面里一次性取的时间快照会在跨天后失效)
  startServerTimeTick()

  // 定时后台校验品牌信息:后台更换 Logo/背景图后,无需重启终端即可生效
  brandingTimer = window.setInterval(() => {
    const config = loadConfig()
    if (config?.storeId && config?.token) {
      fetchBranding({ background: true }).catch(() => {})
    }
  }, BRANDING_REFRESH_INTERVAL)
})

onUnmounted(() => {
  if (brandingTimer) clearInterval(brandingTimer)
})

// 路由变化时检查(终端绑定/解绑后自动同步)
watch(() => route.path, () => {
  syncCache()
})
</script>

<template>
  <div class="app-root">
    <!-- 全局品牌背景:所有页面共享,避免页面切换时背景卸载/重载导致闪烁黑屏 -->
    <BrandingBg
      :bg-url="brandingState.data?.terminalBackgroundUrl"
      :overlay-opacity="bgOverlayOpacity"
    />
    <!-- 页面内容层:z-index 1 确保在品牌背景之上 -->
    <div class="app-content">
      <!--
        KeepAlive 包裹:白名单内的页面切走时不销毁,切回时直接复用已有 DOM 与状态,
        省掉整树卸载/挂载与 onMounted 的数据重拉(见 KEEP_ALIVE_VIEWS 注释)。
        :max 兜底,防止白名单未来扩大后无上限占用内存。
      -->
      <RouterView v-slot="{ Component }">
        <KeepAlive :include="KEEP_ALIVE_VIEWS" :max="4">
          <component :is="Component" />
        </KeepAlive>
      </RouterView>
    </div>
    <!-- 全局管理入口:右上角 6 次点击触发,任何页面都可用 -->
    <AdminEntryZone />
    <!--
      在线升级入口:后台检测 + 自动下载由 Python 侧完成,下载完成后
      在左下角浮出"发现新版本"按钮。挂在根组件上 ⇒ 待机页 / 订餐流程 /
      取餐流程都可见(订餐端与取餐端共用同一套升级流程)。
    -->
    <UpdateBadge />
  </div>
</template>

<style>
.app-root {
  position: relative;
  min-height: 100vh;
  /* 全局深色底色:无品牌图时显示,有品牌图时作为预加载前的兜底(不黑屏) */
  background: #0e1115;
}
.app-content {
  position: relative;
  z-index: 1;
}
</style>
