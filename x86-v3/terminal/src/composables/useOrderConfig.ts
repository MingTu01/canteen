import { ref } from 'vue'
import api from '@/api'

/**
 * 订餐截止配置 composable(对齐后端 GET /api/system/order-config)。
 *
 * 模块级单例 ref 缓存配置,并每 10 分钟静默重拉一次(对齐 useMealTimeSlots)。
 * 终端是 7x24 常驻的:管理员在 admin-web「订餐配置」改了订餐截止时间 /
 * 取消时间后必须能自动感知,否则终端会一直用启动那一刻的旧配置,
 * 表现出来就是「后台改了截止时间但终端没生效」。仅靠 loaded 标志位
 * 缓存、永不失效正是此前的缺陷。
 *
 * 默认值与后端 checkAdvanceOrderDeadline 旧逻辑一致(15:00 截止、提前 7 天)。
 */

export interface OrderConfig {
  order_advance_days: number
  order_deadline_time: string
  cancel_deadline_time: string
  max_order_quantity: number
  allow_cross_day_order: boolean
}

const config = ref<OrderConfig>({
  order_advance_days: 7,
  order_deadline_time: '15:00',
  cancel_deadline_time: '15:00',
  max_order_quantity: 10,
  allow_cross_day_order: true,
})
let loaded = false
let loadedStoreId: number | null = null

/** 定时刷新周期:10 分钟(与 useMealTimeSlots 一致) */
const REFRESH_INTERVAL = 10 * 60 * 1000
/** 定时器句柄(全进程仅启动一次) */
let refreshTimer: ReturnType<typeof setInterval> | null = null
/** 最近一次加载使用的门店 ID,供定时刷新复用 */
let lastStoreId: number | null = null

/**
 * 拉取一次订餐配置并写入单例 config。
 * 失败时保留旧值(首次失败则沿用默认值),不抛错、不打断页面。
 */
async function fetchOrderConfig(storeId: number | null): Promise<void> {
  try {
    const params = storeId ? { storeId } : undefined
    const res = await api.get('/system/order-config', { params })
    if (res.data?.data) {
      const d = res.data.data
      config.value = {
        // 0=不限制提前天数;负数或异常回退默认 7
        order_advance_days: d.order_advance_days != null && d.order_advance_days !== ''
          ? (parseInt(d.order_advance_days) || 0)
          : 7,
        order_deadline_time: d.order_deadline_time || '15:00',
        cancel_deadline_time: d.cancel_deadline_time || '15:00',
        // 0=不限制单次最大订餐数
        max_order_quantity: d.max_order_quantity != null && d.max_order_quantity !== ''
          ? (parseInt(d.max_order_quantity) || 0)
          : 10,
        allow_cross_day_order: d.allow_cross_day_order === 'true',
      }
      loaded = true
      loadedStoreId = storeId
    }
  } catch {
    /* 使用旧值/默认值 */
  }
}

/**
 * 启动定时刷新(仅启动一次)。
 * 管理员在 admin-web 改完订餐配置后,终端最迟 10 分钟自动感知,无需重启。
 */
function ensureRefreshTimer(): void {
  if (refreshTimer !== null) return
  refreshTimer = setInterval(() => {
    void fetchOrderConfig(lastStoreId)
  }, REFRESH_INTERVAL)
}

/**
 * 强制重新加载配置(忽略缓存)。
 */
export function resetOrderConfigCache() {
  loaded = false
  loadedStoreId = null
}

export function useOrderConfig() {
  const loadConfig = async (storeId?: number | null, force = false) => {
    const sid = storeId ?? null
    // 门店切换后或强制刷新时重新加载
    if (!force && loaded && loadedStoreId === sid) return config.value
    lastStoreId = sid
    await fetchOrderConfig(sid)
    // 首次加载后启动定时刷新(仅启动一次)
    ensureRefreshTimer()
    return config.value
  }

  const parseTimeToMinutes = (time: string): number => {
    const [h, m] = time.split(':').map(Number)
    return h * 60 + m
  }

  /**
   * 判断指定日期是否仍可订餐(对齐 H5 逻辑)。
   * - 今天及之前:截止时间已过 → 不可订
   * - 明天:截止时间是今天 deadline → deadline 前可订
   * - 后天及以后:
   *   - order_advance_days > 0:在提前天数范围内可订
   *   - order_advance_days <= 0(0=不限制):可订
   */
  const isOrderableByDeadline = (orderDate: string, now: Date): boolean => {
    const order = new Date(orderDate + 'T00:00:00')
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
    const diffDays = Math.round((order.getTime() - today.getTime()) / 86400000)
    if (diffDays <= 0) return false // 今天及之前:截止时间已过
    const deadlineMinutes = parseTimeToMinutes(config.value.order_deadline_time)
    const nowMinutes = now.getHours() * 60 + now.getMinutes()
    if (diffDays === 1) return nowMinutes < deadlineMinutes
    // 后天及以后:受提前天数限制(0=不限制)
    if (config.value.order_advance_days <= 0) return true
    return diffDays <= config.value.order_advance_days
  }

  const isCancellableByDeadline = (orderDate: string, now: Date): boolean => {
    const order = new Date(orderDate + 'T00:00:00')
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
    const diffDays = Math.round((order.getTime() - today.getTime()) / 86400000)
    if (diffDays <= 0) return false
    const deadlineMinutes = parseTimeToMinutes(config.value.cancel_deadline_time)
    const nowMinutes = now.getHours() * 60 + now.getMinutes()
    if (diffDays === 1) return nowMinutes < deadlineMinutes
    return true
  }

  return { config, loadConfig, isOrderableByDeadline, isCancellableByDeadline, parseTimeToMinutes }
}
