import { createApp } from 'vue'
import router from './router'
import './style.css'
import App from './App.vue'
import { cleanExpiredCache as cleanAvatarCache } from './utils/imageCache'
import { initBrandingFromCache } from './store/branding'
import { initTokenFromShell } from './api'
import { vOsk } from './directives/osk'
import { applyDeviceTier, deviceTier } from './utils/deviceTier'
import { installRuntimePerf } from './utils/runtimePerf'

/**
 * V3:安装运行期性能度量(长任务 / 路由切换耗时 / 刷卡耗时 / 定时器存活数)。
 *
 * 必须是**最先执行**的一步:它会包装 window.setInterval/clearInterval 以统计
 * 存活定时器数,晚于业务代码注册就统计不到。度量本身是事件驱动的,
 * 空闲时开销为 0(逐帧采样默认关闭),详见 utils/runtimePerf.ts。
 */
installRuntimePerf()

/**
 * V2:必须在 createApp 之前套用设备分级。
 * 它给 <html> 打上 data-tier,style.css 里的降级规则(关闭装饰性无限动画、
 * 缩短过渡)从**首帧**就生效,不会先渲染一帧带动画的再关掉造成闪烁。
 */
applyDeviceTier()
if (deviceTier === 'low') {
  console.info('[perf] 低配模式已启用:已关闭装饰性动画与昂贵视觉效果')
}

// 启动时清理过期头像缓存
cleanAvatarCache()

/**
 * 启动早期从 Python shell 恢复终端 token(DPAPI 加密主存储)。
 * 异步执行不阻塞首屏;shell 返回非空且与 localStorage 不同时以 shell 为准更新,
 * 避免QtWebEngine持久化目录被清理后 localStorage 明文兜底丢失导致失绑。
 */
initTokenFromShell()

/**
 * 从本地缓存恢复品牌数据(不请求网络),让背景在应用挂载前就准备好。
 * 这样软件一打开,背景图片已经是本地 IndexedDB 的 blob URL,加载极快,
 * 页面切换时背景实例不卸载,彻底消除闪烁/黑屏。
 * 后续 App.vue onMounted 会调用 fetchBranding({ background: true }) 异步校验更新。
 */
initBrandingFromCache()

/**
 * 全局错误兜底:7x24 终端任意未捕获错误不得导致白屏无响应。
 * - errorHandler:捕获 Vue 组件渲染/生命周期错误
 * - window error:捕获脚本/资源加载错误
 * - unhandledrejection:捕获未处理 Promise rejection
 * 全部仅记录日志,不抛错,避免连锁崩溃。
 */
const logError = (kind: string, err: unknown) => {
  try {
    const msg = err instanceof Error ? `${err.name}: ${err.message}` : String(err)
    console.error(`[global ${kind}]`, msg)
  } catch {
    /* 日志失败本身不能再抛错 */
  }
}

const app = createApp(App)
app.config.errorHandler = (err, _instance, info) => {
  logError('vue', err)
  if (typeof info === 'string' && info.length > 0) {
    console.error('[vue info]', info)
  }
}

window.addEventListener('error', (e) => {
  logError('error', e.error ?? e.message)
  // 资源加载错误不阻止默认行为,脚本错误也只记录,避免页面无出口
  e.preventDefault()
})

window.addEventListener('unhandledrejection', (e) => {
  logError('promise', e.reason)
  e.preventDefault()
})

app.use(router)
// v-osk:触屏设备点击输入框自动唤起屏幕键盘(仅 Python Shell + osk_mode 非 off)
app.directive('osk', vOsk)
app.mount('#app')