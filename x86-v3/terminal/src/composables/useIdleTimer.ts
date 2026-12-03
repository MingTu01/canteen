/**
 * 无操作超时 composable
 *
 * 提取自 OrderMenu / OrderSelect / OrderQuery 中重复的 idle 逻辑。
 * 注册 click/keydown/touchstart 监听 + 定时检查,超过 timeout 无操作则触发回调
 * (通常是重置流程并返回待机页)。
 *
 * ★ KeepAlive 安全:App.vue 用 <KeepAlive> 缓存了部分订餐页面,被缓存的组件
 *   不会触发 onBeforeUnmount。若只在 unmount 时停表,它在后台仍会走到 onTimeout
 *   (resetOrderFlow + 跳回待机),把用户当前正在看的页面弹走。故改为
 *   onActivated 起表 / onDeactivated 停表(非 KeepAlive 组件这两个钩子不触发,
 *   onMounted / onBeforeUnmount 仍按原逻辑工作)。
 *
 * 用法:
 *   // 使用配置文件中的 idle_timeout(推荐,默认行为)
 *   const { resetActivity } = useIdleTimer(() => {
 *     resetOrderFlow()
 *     router.replace('/order')
 *   })
 *
 *   // 显式指定超时(覆盖配置值,如 OrderMenu 的 10 秒)
 *   useIdleTimer(() => { ... }, 10_000, 1_000)
 */
import { ref, onMounted, onActivated, onDeactivated, onBeforeUnmount } from 'vue'
import { idleTimeoutSeconds } from '@/store/terminalSettings'

export function useIdleTimer(
  onTimeout: () => void,
  /** 超时毫秒数。不传或传 0 时从终端配置 idle_timeout 读取(秒→毫秒) */
  timeout?: number,
  checkInterval = 5000,
) {
  const lastActivity = ref(Date.now())
  let timer = 0

  /** 获取当前生效的超时(支持配置热更新:每次 check 都读最新值) */
  const getEffectiveTimeout = () => {
    if (timeout && timeout > 0) return timeout
    // 0 表示永不超时
    if (idleTimeoutSeconds.value <= 0) return Infinity
    return idleTimeoutSeconds.value * 1000
  }

  const resetActivity = () => {
    lastActivity.value = Date.now()
  }

  const check = () => {
    if (Date.now() - lastActivity.value >= getEffectiveTimeout()) {
      onTimeout()
    }
  }

  /** 起表并绑定监听(幂等:onMounted 与 onActivated 都会调用) */
  const start = () => {
    if (timer) return
    // 恢复时必须重置时间戳:被 KeepAlive 缓存期间没有用户事件产生,
    // 若沿用离开前的时间戳,会在恢复的第一次 check 就判定超时
    resetActivity()
    window.addEventListener('click', resetActivity)
    window.addEventListener('keydown', resetActivity)
    window.addEventListener('touchstart', resetActivity)
    timer = window.setInterval(check, checkInterval)
  }

  /** 停表并解绑监听(幂等) */
  const stop = () => {
    window.removeEventListener('click', resetActivity)
    window.removeEventListener('keydown', resetActivity)
    window.removeEventListener('touchstart', resetActivity)
    if (timer) {
      clearInterval(timer)
      timer = 0
    }
  }

  onMounted(start)
  onBeforeUnmount(stop)
  // KeepAlive:缓存时停表,恢复时重新起表(见文件头说明)
  onActivated(start)
  onDeactivated(stop)

  return { resetActivity }
}
