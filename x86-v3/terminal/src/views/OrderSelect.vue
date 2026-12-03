<script setup lang="ts">
/**
 * 选菜页(日期分页 · 三栏版)
 *
 * 布局(三栏网格):
 *   列1 日期栏      130px            7–14 天,点选即切换,列表不跟随滚动
 *   列2 当天菜品区  1fr              早/午/晚 三行 × 4 列方形格 = 一屏一天
 *   列3 购物车      clamp(240,20vw,300)  常驻右栏,含合计/余额/确认订餐
 *
 * 核心改动(2026-09-26,承接 09-25 实施文档):
 *   1) 取消「全窗口纵向堆叠 + 上下滚动」。原实现把 30 天的餐别区块一路排下来,
 *      一天 3 餐 × 4 道菜 = 12 个全宽横条 ≈ 1100px,一屏放不下 —— 这是用户
 *      体感卡顿的直接来源。改为「一天一屏」后滚动基本消失。
 *   2) 切天用「已访问缓存 + v-show」,不用 v-if:
 *      首次进页面只渲染当前天(≥12 个格子),不拖慢刷卡后的首屏;
 *      切到某天首次重建,之后切回来只切 display,成本≈0。
 *      若直接全量渲染 14 天,会把「滚动卡顿」换成「进页面卡顿」;
 *      若纯 v-if,每次切天都要重建 —— 已访问缓存两者兼得。
 *   3) 购物车从「悬浮条 + 弹窗」搬到右侧常驻栏,少一次切换;
 *      确认页(OrderConfirm)随之删除,改为一次轻量二次确认弹窗。
 *   4) 删除 IntersectionObserver 滚动高亮、sticky 日期指示器 —— 滚动不存在了,
 *      这些机制失去意义(其中为滚动写的 content-visibility 适配在内核下从未生效)。
 *
 * ★ 间距一律用 Grid gap:线上内核 QtWebEngine 5.15 / Chrome 83,
 *   flexbox 的 gap 要到 Chrome 84 才支持,写在 flex 里等于没写。
 *
 * 日期规则:不显示今天;从明天起,若已过今天截止时间(默认 15:00)则从后天起。
 */
import { ref, reactive, computed, onMounted, onActivated, watch } from 'vue'
import { useRouter } from 'vue-router'
import api, { loadConfig as loadTerminalConfig } from '@/api'
import {
  orderStore,
  resetOrderFlow,
  addDish,
  decDish,
  getMealTypesForDate,
  getCartDateGroups,
  cartTotalCount,
  cartTotalAmount,
  clearCart,
  setLastOrder,
  removeCartGroup,
} from '@/store/order'
import { useIdleTimer } from '@/composables/useIdleTimer'
import { useOrderConfig } from '@/composables/useOrderConfig'
import { MEAL_COLORS } from '@/composables/useMealConfig'
import { formatMoney } from '@/composables/useFormat'
import {
  toDateKey,
  dateWindow,
  parseDateKey,
  relativeLabel,
  pad2,
  shortDate,
  dateRelLabel,
  mealTypeLabel,
  shiftKey,
} from '@/utils'
import { serverNowRef } from '@/utils/serverTime'
import { menuInvalidated, getCachedMenu, cacheMenu } from '@/utils/cache'
import { submitOrders } from '@/utils/orderSubmit'
import { ShoppingCart, Minus, Plus } from 'lucide-vue-next'
import TopBar from '@/components/TopBar.vue'
import DateSidebar from '@/components/DateSidebar.vue'
import MealSection from '@/components/MealSection.vue'
import Modal from '@/components/Modal.vue'

const router = useRouter()

/* ============ 日期窗口 ============ */
const { loadConfig, isOrderableByDeadline } = useOrderConfig()

/**
 * 当前服务器时间(响应式,由 startServerTimeTick 每分钟刷新)。
 * 必须用 computed 而非一次性快照:终端常驻不重启,若固定为挂载那一刻,
 * 跨天后「明天/后天」的基准就错了,过了截止时间也不会重算。
 */
const now = computed(() => new Date(serverNowRef.value))

/**
 * 可订餐首日:从明天起,第一个「仍在截止时间内」的日期。
 *
 * 为什么不直接写"明天 / 过了截止就后天":
 *   截止时间只对「明天」这一档生效(isOrderableByDeadline 里 diffDays===1
 *   才会比 now < deadline)。逐日向后探一次,任何配置(截止时间、提前天数)
 *   变化都能自动得到正确首日,不用改这里。
 */
const startDateKey = computed(() => {
  const cur = now.value
  const todayKey = toDateKey(cur)
  for (let i = 1; i <= 14; i++) {
    const d = shiftKey(todayKey, i)
    if (isOrderableByDeadline(d, cur)) return d
  }
  return shiftKey(todayKey, 1)
})

/**
 * 可订餐日期窗口:首日起 14 天。
 * 业务上菜单一次上架 7–10 天、员工一次订一周,14 天足够覆盖且留余量;
 * 原来的 30 天远超需要,只会让日期栏变长、并发拉更多菜单。
 */
const allDates = computed(() => dateWindow(startDateKey.value, 14, 1))
const sidebarDates = computed(() => allDates.value)

/** 当前选中日期(双向绑定 orderStore,跨页返回时保持) */
const selectedDate = computed({
  get: () => orderStore.selectedDate || startDateKey.value,
  set: (v: string) => { orderStore.selectedDate = v },
})

/* ============ 菜单数据 ============ */
/** 日期 -> 转换后的菜单数组 [{id, mealType, menuItems}] */
const menuCache = ref<Record<string, any[]>>({})
const loadingSet = ref<Set<string>>(new Set())
/** 已下单订单(status=1 待用餐,用于锁定已订餐别) */
const orderedOrders = ref<any[]>([])

/**
 * 后端菜单响应拍平。
 * 后端返回 [{menu:{id,mealType,...}, items:[{item,dish}]}]
 * 前端拍平成 [{id, mealType, menuItems:[{dishId,dishName,price,category,spiceLevel}]}]
 * 注:image 字段已不再使用(菜品图片移除),不传递以避免触发签名请求拖慢加载。
 */
const transformMenu = (raw: any[]) =>
  raw.map((m: any) => ({
    id: m.menu?.id,
    mealType: Number(m.menu?.mealType),
    menuItems: (m.items || []).map((it: any) => ({
      dishId: it.dish?.id,
      dishName: it.dish?.name,
      price: it.dish?.price,
      category: it.dish?.category,
      spiceLevel: it.dish?.spiceLevel,
    })),
  }))

/** 加载某日菜单(三级:内存 → IndexedDB → 后端) */
const loadMenu = async (date: string) => {
  if (!date || (menuCache.value[date] && menuCache.value[date].length > 0) || loadingSet.value.has(date)) return
  loadingSet.value.add(date)
  const storeId = orderStore.employee?.storeId
  try {
    if (storeId) {
      const local = await getCachedMenu<any[]>(storeId, date)
      if (local && local.length > 0) {
        menuCache.value[date] = transformMenu(local)
        // 后台静默刷新后端数据(不阻塞 UI,有变化时覆盖)
        refreshMenuFromBackend(storeId, date).catch(() => {})
        return
      }
    }
    await fetchAndCacheMenu(storeId, date)
  } catch {
    menuCache.value[date] = []
  } finally {
    loadingSet.value.delete(date)
  }
}

/** 从后端拉取菜单并写入 IndexedDB + 内存 */
const fetchAndCacheMenu = async (storeId: number | undefined, date: string) => {
  const resp = await api.get(`/menu/store/${storeId}/date/${date}`)
  const raw = resp.data.code === 200 ? resp.data.data || [] : []
  menuCache.value[date] = transformMenu(raw)
  if (storeId) {
    await cacheMenu(storeId, date, raw).catch(() => {})
  }
}

/** 后台静默刷新:拉最新菜单,有变化时更新内存 + IndexedDB */
const refreshMenuFromBackend = async (storeId: number | undefined, date: string) => {
  const resp = await api.get(`/menu/store/${storeId}/date/${date}`)
  const raw = resp.data.code === 200 ? resp.data.data || [] : []
  const transformed = transformMenu(raw)
  const current = JSON.stringify(menuCache.value[date] || [])
  if (JSON.stringify(transformed) !== current) {
    menuCache.value[date] = transformed
    if (storeId) {
      await cacheMenu(storeId, date, raw).catch(() => {})
    }
  }
}

/** 并发加载窗口内全部菜单(限制并发 5) */
const loadAllMenus = async () => {
  const queue = [...allDates.value]
  const workers = Array.from({ length: 5 }, async () => {
    while (queue.length) {
      const d = queue.shift()
      if (d) await loadMenu(d)
    }
  })
  await Promise.all(workers)
}

/** 拉取员工已下单订单(status=1,用于锁定已订餐别) */
const fetchOrderedOrders = async () => {
  try {
    const empId = orderStore.employee?.id
    if (!empId) return
    const resp = await api.get(`/order/employee/${empId}`)
    const list: any[] = resp.data?.code === 200 ? resp.data.data || [] : []
    orderedOrders.value = list.filter((o) => o.status === 1)
    await fillMissingOrderItems(orderedOrders.value)
  } catch {
    orderedOrders.value = []
  }
}

/**
 * items fallback:后端可能未填充 items,对 items 为空的订单批量补明细
 * (getOrderDetail 返回 {order, items}),限制 5 并发。
 */
const fillMissingOrderItems = async (orderList: any[]) => {
  const needFill = orderList.filter((o) => (!o.items || o.items.length === 0) && o.id)
  if (needFill.length === 0) return
  const queue = [...needFill]
  const workers = Array.from({ length: Math.min(5, queue.length) }, async () => {
    while (queue.length) {
      const o = queue.shift()
      if (!o) break
      try {
        const resp = await api.get(`/order/${o.id}`)
        const data = resp.data?.data
        if (data && data.items) o.items = data.items
      } catch {
        /* 单个订单详情获取失败不影响整体 */
      }
    }
  })
  await Promise.all(workers)
}

/** 有菜单的日期集合(日期栏过滤用) */
const availableSet = computed(() => {
  const s = new Set<string>()
  for (const d of allDates.value) {
    const list = menuCache.value[d]
    if (list && list.length > 0) s.add(d)
  }
  return s
})

/**
 * 窗口内第一个「确实有菜单」的日期 —— 作为默认选中日。
 *
 * ★ 2026-09-26 修正(老大反馈「今日默认日期是明天,可明天并没有菜单」):
 *   此前默认选中 startDateKey(理论可订首日 = 明天),但菜单并非一定从明天
 *   起上架,于是进页面就看到「明天 · 当日暂无可订菜品」的空屏。
 *   约定改为:默认落在菜单的第一天。菜单是异步加载的,故此项是 computed,
 *   菜单到位后由 autoSelectFirstMenuDate 负责把选中日搬过去。
 */
const firstMenuDate = computed(() => {
  for (const d of allDates.value) {
    if (availableSet.value.has(d)) return d
  }
  return ''
})

/** 各日期的菜单(按餐别排序),供模板 O(1) 查表 */
const mealsByDate = computed(() => {
  const out: Record<string, any[]> = {}
  for (const d of allDates.value) {
    const list = menuCache.value[d]
    if (list && list.length > 0) {
      out[d] = [...list].sort((a: any, b: any) => Number(a.mealType) - Number(b.mealType))
    }
  }
  return out
})

/** 三餐固定顺序:1早 2午 3晚 */
const MEAL_TYPES = [1, 2, 3]

/** 某日某餐的菜单(未配置返回 undefined,该行显示空态占位) */
const menuForMeal = (date: string, mealType: number): any | undefined =>
  (mealsByDate.value[date] || []).find((m: any) => Number(m.mealType) === mealType)

/* ============ 锁定态查表 ============ */
/** 已下单餐别:date -> Set<mealType> */
const lockedTypesMap = computed(() => {
  const m: Record<string, Set<number>> = {}
  for (const o of orderedOrders.value) {
    if (o.status !== 1 || !o.date) continue
    const set = m[o.date] || (m[o.date] = new Set<number>())
    set.add(Number(o.mealType))
  }
  return m
})
const isLocked = (date: string, mealType: number): boolean =>
  lockedTypesMap.value[date]?.has(mealType) === true

/** 已下单菜品:`${date}|${mealType}` -> Map<dishId, quantity> */
const orderedItemsMap = computed(() => {
  const m: Record<string, Map<number, number>> = {}
  for (const o of orderedOrders.value) {
    if (o.status !== 1 || !o.date) continue
    const key = `${o.date}|${Number(o.mealType)}`
    let mm = m[key]
    if (!mm) {
      mm = new Map<number, number>()
      m[key] = mm
    }
    const items: any[] = o.items ?? []
    for (const it of items) {
      const id = Number(it.dishId ?? it.dish_id ?? it.dishID ?? 0)
      const qty = Number(it.quantity ?? 1)
      if (id > 0) mm.set(id, qty)
    }
  }
  return m
})
const orderedItemsFor = (date: string, mealType: number): Map<number, number> | undefined =>
  orderedItemsMap.value[`${date}|${mealType}`]

/** 某日期已订餐的餐别(已下单 + 购物车已选),供日期栏圆点提示 */
const mealTypesFor = (date: string) => {
  const set = new Set<number>(getMealTypesForDate(date))
  for (const o of orderedOrders.value) {
    if (o.date === date && o.status === 1) set.add(Number(o.mealType))
  }
  return Array.from(set).sort((a, b) => a - b)
}

/* ============ 切天:已访问缓存 + v-show ============ */
/** 已访问(已渲染)过的日期 —— 访问过就留在 DOM,靠 v-show 切换 */
const visitedDates = reactive(new Set<string>())

/** 当前实际参与渲染的日期(按窗口顺序) */
const renderedDates = computed(() =>
  allDates.value.filter((d) => visitedDates.has(d)),
)

/**
 * 用户是否手动点过日期。
 * 点过之后就不再自动把选中日搬到「菜单第一天」—— 否则用户刚点完某天,
 * 后台菜单加载完成又把视线挪走,体验很糟。
 */
let userPickedDate = false

/**
 * 点选日期栏:切换选中天 + 确保已渲染 + 拉该天菜单。
 * 不用 v-if 重建 —— 见文件头「切天策略」说明。
 *
 * @param byUser 是否用户主动点击(自动跳转传 false,不计入 userPickedDate)
 */
const selectDate = (d: string, byUser = true) => {
  if (!d) return
  if (byUser) userPickedDate = true
  selectedDate.value = d
  if (!visitedDates.has(d)) visitedDates.add(d)
  void loadMenu(d)
}

/**
 * 菜单加载完成后,若当前选中日没有菜单,自动搬到菜单第一天。
 *
 * 两个前提才搬:
 *   1) 用户没手动点过日期(尊重用户输入);
 *   2) 当前选中日确实没有菜单(上次记住的日期仍然有效时不打扰)。
 */
const autoSelectFirstMenuDate = () => {
  if (userPickedDate) return
  if (availableSet.value.has(selectedDate.value)) return
  const first = firstMenuDate.value
  if (!first) return
  const stale = selectedDate.value
  selectDate(first, false)
  // 自动跳走后,把「没菜单的旧选中日」从渲染集合里摘掉,不白占 DOM
  if (stale !== first && !availableSet.value.has(stale)) visitedDates.delete(stale)
}

/**
 * 日期栏的可显示日期集合。
 *
 * 菜单还没加载出来时返回 undefined(= 不过滤,先列全窗口),
 * 否则日期栏会空白一片,用户以为坏了;
 * 加载完成后收敛为「只列有菜单的日期」,避免一屏塞不下的长列表。
 */
const sidebarAvailableSet = computed(() =>
  availableSet.value.size > 0 ? availableSet.value : undefined,
)

/* ============ 购物车(右栏) ============ */
const cartCount = cartTotalCount
const cartTotal = cartTotalAmount
const cartGroups = computed(() => getCartDateGroups())
const balance = computed(() => Number(orderStore.employee?.balance ?? 0))
const insufficient = computed(() => cartTotal.value > balance.value)
/** 提交次数 = 购物车中「日期 + 餐别」的组合数 */
const mealCount = computed(() => cartGroups.value.reduce((s, g) => s + g.meals.length, 0))

/** 日期格式化:07-27 明天 */
const formatDate = (date: string): string => {
  const d = parseDateKey(date)
  const rel = relativeLabel(date)
  return rel
    ? `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${rel}`
    : `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
}

/** `${date}|${mealType}` -> "07-27 明天 午餐"(用于提交结果文案) */
const keyLabel = (key: string): string => {
  const [d, m] = key.split('|')
  return `${formatDate(d)} ${mealTypeLabel(Number(m))}`
}

/** 菜品 +:载荷带 date/mealType,父组件用具名函数,监听器引用恒定 */
const onInc = (p: { item: any; mealType: number; date: string }) => {
  if (isLocked(p.date, p.mealType)) return
  addDish(p.item, p.mealType, p.date)
}
const onDec = (p: { item: any; mealType: number; date: string }) => {
  if (isLocked(p.date, p.mealType)) return
  decDish(p.item.dishId, p.mealType, p.date)
}

/** 购物车内 + / -(减到 0 自动移除) */
const onCartInc = (it: any) => addDish(
  { dishId: it.dishId, dishName: it.name, price: it.price, category: it.category },
  it.mealType,
  it.date,
)
const onCartDec = (it: any) => decDish(it.dishId, it.mealType, it.date)

/* ============ 提交(二次确认 + 并发) ============ */
const submitting = ref(false)
const showConfirmModal = ref(false)
const showResultModal = ref(false)
const resultTitle = ref('')
const resultMessages = ref<string[]>([])
const resultVariant = ref<'info' | 'success' | 'danger' | 'warning'>('warning')
const resultConfirmText = ref('确认')

/** 二次确认文案:让用户在提交前看清「几个餐次 / 多少钱 / 余额够不够」 */
const confirmMessage = computed(() => [
  `共 ${mealCount.value} 个餐次,合计 ¥${formatMoney(cartTotal.value)}`,
  `账户余额 ¥${formatMoney(balance.value)}`,
])

const onSubmitClick = () => {
  if (cartCount.value === 0 || insufficient.value || submitting.value) return
  showConfirmModal.value = true
}

/** 二次确认后真正提交:一次并发发出全部餐次(见 utils/orderSubmit.ts) */
const doSubmit = async () => {
  showConfirmModal.value = false
  const emp = orderStore.employee
  if (!emp || submitting.value) return
  submitting.value = true
  try {
    const outcome = await submitOrders(emp, getCartDateGroups())
    const paidTotal = cartTotal.value

    // 无真正失败:记录最近下单并清空购物车
    // (setLastOrder 内部读购物车生成标签,必须在清空前调用)
    if (outcome.failures.length === 0 && outcome.successKeys.length > 0) {
      setLastOrder(paidTotal)
      clearCart()
      // 刷新员工余额
      try {
        const resp = await api.get(`/terminal/employee/${encodeURIComponent(emp.cardNo)}`)
        if (resp.data.code === 200 && resp.data.data) {
          orderStore.employee = { ...emp, ...resp.data.data }
        }
      } catch {
        /* 余额刷新失败不影响下单结果 */
      }
    } else {
      // 部分成功 / 全部失败:成功的餐次与「已订餐」的餐次从购物车移除,
      // 真正失败的保留供重试
      for (const key of [...outcome.successKeys, ...outcome.alreadyOrderedKeys]) {
        const [d, mt] = key.split('|')
        removeCartGroup(d, Number(mt))
      }
    }

    // ★ 2026-09-26 老大反馈「已经订餐了,确认之后对应的餐又变回可订的样子,
    //    要退出页面重进才刷新」。
    //   锁定态(lockedTypesMap / orderedItemsMap)来自 orderedOrders,而此前
    //   **只有「部分失败」分支才刷新**;全部成功(最常见路径)只清了购物车,
    //   于是菜格显示成「未订」。这里把刷新提到分支外,并且 await ——
    //   保证结果弹窗出现时菜格已经是锁定态,不会再看到「可订」的错觉。
    if (outcome.successKeys.length > 0 || outcome.alreadyOrderedKeys.length > 0) {
      await fetchOrderedOrders()
    }

    // 结果文案
    const lines: string[] = []
    if (outcome.successKeys.length > 0) {
      lines.push(`已成功下单 ${outcome.successKeys.length} 个餐次`)
    }
    if (outcome.alreadyOrderedKeys.length > 0) {
      lines.push(`已订餐(自动清理):${outcome.alreadyOrderedKeys.map(keyLabel).join('、')}`)
    }
    if (outcome.failures.length > 0) {
      lines.push('失败项:')
      for (const f of outcome.failures) lines.push(`${keyLabel(f.key)}:${f.message}`)
      lines.push('失败项已保留,可修改后重试')
    }

    if (outcome.failures.length === 0) {
      resultTitle.value = '下单完成'
      resultVariant.value = 'success'
      resultConfirmText.value = '确认'
    } else if (outcome.successKeys.length > 0) {
      resultTitle.value = '部分下单失败'
      resultVariant.value = 'warning'
      resultConfirmText.value = '知道了'
    } else {
      resultTitle.value = '下单失败'
      resultVariant.value = 'danger'
      resultConfirmText.value = '知道了'
    }
    resultMessages.value = lines
    showResultModal.value = true
  } catch (e: any) {
    resultTitle.value = '下单失败'
    resultMessages.value = [e?.response?.data?.message || '下单失败,请重试']
    resultVariant.value = 'danger'
    resultConfirmText.value = '知道了'
    showResultModal.value = true
  } finally {
    submitting.value = false
  }
}

/**
 * 结果弹窗"确认"按钮:关掉弹窗即可。
 *
 * 这里曾漏绑 @confirm —— Modal 的确认按钮只 emit('confirm'),不自己关,
 * 于是点确认毫无反应(下单成功了但出不来),只能点右上角 X。
 */
const onResultConfirm = () => {
  showResultModal.value = false
}

/* ============ 加载(KeepAlive 适配) ============ */
let lastEmployeeId: number | null = null
/** onActivated 首次触发紧跟 onMounted,跳过以免重复请求 */
let activatedOnce = false

/**
 * 加载 / 刷新页面数据。
 *
 * KeepAlive:页面被缓存后再次进入不触发 onMounted,故入口同挂在 onActivated。
 * 换人必须重置:终端是共用设备,A 订完回待机、B 刷卡进来时,KeepAlive 里
 * 残留的菜单与选中日期都是 A 的上下文,不清理会串数据。
 */
const ensureLoaded = async () => {
  const emp = orderStore.employee
  if (!emp) {
    router.replace('/order')
    return
  }
  if (lastEmployeeId === emp.id) {
    // 同一员工:菜单沿用内存缓存(SSE 会推变更),只刷新已订订单
    void fetchOrderedOrders()
    return
  }
  lastEmployeeId = emp.id
  menuCache.value = {}
  visitedDates.clear()
  userPickedDate = false
  await loadConfig(loadTerminalConfig()?.storeId ?? null)
  if (!orderStore.selectedDate || !allDates.value.includes(orderStore.selectedDate)) {
    orderStore.selectedDate = startDateKey.value
  }
  const initial = orderStore.selectedDate
  visitedDates.add(initial)
  // 先加载当前天(秒开),其余日期与已订订单后台并发
  await loadMenu(initial)
  void Promise.all([loadAllMenus(), fetchOrderedOrders()]).then(() => {
    // 菜单全部到位后再决定默认落点(详见 autoSelectFirstMenuDate 注释)
    autoSelectFirstMenuDate()
  })
}

onMounted(() => {
  void ensureLoaded()
})

onActivated(() => {
  if (!activatedOnce) {
    activatedOnce = true
    return
  }
  void ensureLoaded()
})

useIdleTimer(() => {
  resetOrderFlow()
  router.replace('/order')
})

/** 跨天:窗口整体后移;选中日期若已不在窗口内,重置到新的首日并重新自动定位 */
watch(startDateKey, () => {
  if (!allDates.value.includes(selectedDate.value)) {
    userPickedDate = false
    selectDate(startDateKey.value, false)
  }
})

/**
 * SSE 菜单失效:清对应日期的内存缓存并重拉。
 * (cache.ts 触发 menuInvalidated ref)
 */
watch(menuInvalidated, (v) => {
  if (!v || !v.date) return
  const storeId = orderStore.employee?.storeId
  if (v.storeId !== storeId) return
  delete menuCache.value[v.date]
  if (v.date === selectedDate.value) void loadMenu(v.date)
})
</script>

<template>
  <main class="select">
    <TopBar title="选菜" @back="router.push('/order/menu')" />

    <div class="select__body">
      <!-- 列1:日期栏(只列有菜单的日期;菜单未加载完时先列全窗口) -->
      <DateSidebar
        :dates="sidebarDates"
        :selected-date="selectedDate"
        :meal-types-for-date="mealTypesFor"
        :available-set="sidebarAvailableSet"
        @select="selectDate"
      />

      <!-- 列2:当天菜品(早/午/晚三行 × 4 列方形格) -->
      <section class="select__day">
        <header class="select__day-head">
          <span class="select__day-num">{{ shortDate(selectedDate) }}</span>
          <span class="select__day-rel">{{ dateRelLabel(selectedDate) }}</span>
        </header>

        <div class="select__day-body">
          <div
            v-for="d in renderedDates"
            v-show="d === selectedDate"
            :key="d"
            class="select__meals"
          >
            <!-- 菜单未加载 -->
            <div v-if="!menuCache[d]" class="select__hint">
              <div class="select__spinner spinner"></div>
              <span>加载菜单中...</span>
            </div>

            <!-- 早/午/晚三行,位置固定不跳动(某餐无菜单则显示占位) -->
            <template v-else>
              <MealSection
                v-for="mt in MEAL_TYPES"
                :key="mt"
                :meal-type="mt"
                :date="d"
                :items="menuForMeal(d, mt)?.menuItems ?? []"
                :locked="isLocked(d, mt)"
                :ordered-items="orderedItemsFor(d, mt)"
                @inc="onInc"
                @dec="onDec"
              />
            </template>
          </div>

          <!-- 窗口内一个可订日期都没有 -->
          <div v-if="renderedDates.length === 0" class="select__hint">
            <div class="select__hint-icon">📭</div>
            <div class="select__hint-title">暂无可订餐日期</div>
            <div class="select__hint-sub">请稍后再试</div>
          </div>
        </div>
      </section>

      <!-- 列3:常驻购物车(三栏始终并存,不再降级为抽屉) -->
      <aside class="select__cart">
        <header class="select__cart-head">
          <ShoppingCart :size="20" />
          <span class="select__cart-title">已选 {{ cartCount }} 道</span>
        </header>

        <div class="select__cart-list no-scrollbar">
          <p v-if="cartGroups.length === 0" class="select__cart-empty">购物车为空</p>
          <div v-for="dg in cartGroups" :key="dg.date" class="cart-day">
            <div class="cart-day__head">
              <span class="cart-day__date">{{ formatDate(dg.date) }}</span>
              <span class="cart-day__sum">¥{{ formatMoney(dg.dateSubtotal) }}</span>
            </div>
            <div v-for="mg in dg.meals" :key="`${dg.date}-${mg.mealType}`" class="cart-meal">
              <div class="cart-meal__head">
                <span class="cart-meal__dot" :style="{ background: MEAL_COLORS[mg.mealType]?.text }" />
                <span class="cart-meal__name">{{ mealTypeLabel(mg.mealType) }}</span>
                <span class="cart-meal__sum">¥{{ formatMoney(mg.subtotal) }}</span>
              </div>
              <div
                v-for="it in mg.items"
                :key="`${it.dishId}-${it.mealType}`"
                class="cart-item"
              >
                <span class="cart-item__name text-ellipsis">{{ it.name }}</span>
                <div class="cart-item__ctrl">
                  <button class="cart-item__btn cart-item__btn--dec btn-press" aria-label="减少" @click="onCartDec(it)">
                    <Minus :size="16" stroke-width="2.5" />
                  </button>
                  <span class="cart-item__num">{{ it.quantity }}</span>
                  <button class="cart-item__btn cart-item__btn--inc btn-press" aria-label="增加" @click="onCartInc(it)">
                    <Plus :size="16" stroke-width="2.5" />
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <footer class="select__cart-foot">
          <div class="select__cart-sum">
            <div class="select__cart-row">
              <span>合计</span>
              <span class="select__cart-total">¥{{ formatMoney(cartTotal) }}</span>
            </div>
            <div class="select__cart-row select__cart-row--sub">
              <span>余额</span>
              <span :class="{ 'select__cart-low': insufficient }">¥{{ formatMoney(balance) }}</span>
            </div>
          </div>
          <p v-if="insufficient" class="select__cart-warn">余额不足,请联系管理员充值</p>
          <button
            class="select__cart-submit btn-press"
            :disabled="cartCount === 0 || insufficient || submitting"
            @click="onSubmitClick"
          >
            {{ submitting ? '提交中...' : '确认订餐' }}
          </button>
        </footer>
      </aside>
    </div>

    <!-- 二次确认(替代原确认页) -->
    <Modal
      v-model="showConfirmModal"
      title="确认订餐?"
      :message="confirmMessage"
      variant="info"
      confirm-text="确认提交"
      cancel-text="再检查一下"
      @confirm="doSubmit"
    />

    <!-- 提交结果 -->
    <!--
      ★ @confirm 必须绑:Modal 的确认按钮 only emit('confirm'),自己不关弹窗。
      本轮改版删掉 OrderSuccess.vue 时漏了这一句,导致"下单完成后点确认没反应",
      而 close-on-overlay=false 又禁了遮罩关闭 —— 用户只能点右上角 X。
    -->
    <Modal
      v-model="showResultModal"
      :title="resultTitle"
      :message="resultMessages"
      :variant="resultVariant"
      :confirm-text="resultConfirmText"
      :cancel-text="''"
      :close-on-overlay="false"
      @confirm="onResultConfirm"
      @cancel="onResultConfirm"
    />
  </main>
</template>

<style scoped>
.select {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
  /* 内容页:不显示品牌背景,用不透明白色遮住全局背景 */
  background: var(--doubao-background);
}

/*
 * 三栏:日期栏 | 菜品区 | 购物车。
 * 用 Grid 而非 flex —— 内核是 Chrome 83,flex gap 不生效,而这里必须要有间距。
 *
 * ★ 2026-09-26(老大反馈「菜品叠到日期栏上」「购物车被隐藏」):
 *   1) 三栏宽度全部改为随视口自适应(clamp),不再靠媒体查询切换形态;
 *   2) 删除了原先 max-width:1180px 的「购物车变 fixed 抽屉」分支 ——
 *      真实终端就落在那个区间里,结果购物车被藏到屏幕外,老大要求它常驻可见。
 *   3) 日期栏列宽最小 88px(够放「9月27日」+ 3 个餐别圆点),
 *      购物车最小 196px(够放菜名 + 加减号 + 金额)。
 */
.select__body {
  flex: 1;
  display: grid;
  grid-template-columns:
    clamp(88px, 9vw, 130px)
    minmax(0, 1fr)
    clamp(196px, 19vw, 280px);
  min-height: 0;
  overflow: hidden;
}

/* 列2:标题行(自适应) + 菜品区(占满剩余) */
.select__day {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  gap: 8px;
  min-width: 0;
  min-height: 0;
  padding: 10px 14px 14px;
}
.select__day-head {
  display: flex;
  justify-content: center;
  align-items: center;
}
.select__day-num,
.select__day-rel {
  display: inline-flex;
  align-items: center;
  padding: 6px 16px;
  font-size: var(--fs-lg);
  font-weight: 700;
  border-radius: 999px;
}
.select__day-num {
  color: var(--doubao-secondary-foreground);
  background: var(--doubao-card);
  border: 1px solid var(--doubao-border);
  border-top-right-radius: 0;
  border-bottom-right-radius: 0;
  border-right: none;
}
.select__day-rel {
  color: var(--doubao-primary);
  background: rgba(0, 101, 253, 0.08);
  border: 1px solid rgba(0, 101, 253, 0.2);
  border-top-left-radius: 0;
  border-bottom-left-radius: 0;
}

/* 用 Grid 保证内部只有「当前天」一个可见子项被撑满(v-show 隐藏项不参与布局) */
.select__day-body {
  display: grid;
  grid-template-rows: minmax(0, 1fr);
  min-height: 0;
  overflow: hidden;
}

/* 一天 = 早/午/晚三行,高度均分撑满 —— 三行正好一屏,不再需要整页滚动 */
.select__meals {
  display: grid;
  grid-template-rows: repeat(3, minmax(0, 1fr));
  gap: 12px;
  min-height: 0;
}

/* 加载中 / 空态 */
.select__hint {
  display: grid;
  justify-items: center;
  align-content: center;
  gap: 12px;
  height: 100%;
  color: var(--doubao-muted-foreground);
  font-size: var(--fs-base);
}
.select__hint-icon {
  font-size: 56px;
}
.select__hint-title {
  font-size: var(--fs-lg);
  font-weight: 700;
  color: var(--doubao-foreground);
}
.select__hint-sub {
  font-size: var(--fs-sm);
}
.select__spinner {
  width: 40px;
  height: 40px;
  border: 4px solid var(--doubao-border);
  border-top-color: var(--doubao-primary);
  border-radius: 50%;
}

/* ============ 列3:常驻购物车 ============ */
.select__cart {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  min-height: 0;
  min-width: 0;
  background: var(--doubao-secondary);
  border-left: 1px solid var(--doubao-border);
}
.select__cart-head {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 8px;
  align-items: center;
  padding: 12px 12px 8px;
  color: var(--doubao-foreground);
  min-width: 0;
}
.select__cart-title {
  font-size: var(--fs-base);
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.select__cart-list {
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 0 12px;
}
.select__cart-empty {
  margin: 24px 0;
  text-align: center;
  color: var(--doubao-muted-foreground);
  font-size: var(--fs-sm);
}

.cart-day {
  display: grid;
  gap: 6px;
  margin-bottom: 12px;
}
.cart-day__head {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
  align-items: baseline;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--doubao-border);
}
.cart-day__date {
  font-size: var(--fs-sm);
  font-weight: 700;
  color: var(--doubao-foreground);
}
.cart-day__sum {
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--doubao-muted-foreground);
  font-variant-numeric: tabular-nums;
}

.cart-meal {
  display: grid;
  gap: 2px;
}
.cart-meal__head {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 6px;
  align-items: center;
  padding: 2px 0;
}
.cart-meal__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}
.cart-meal__name {
  font-size: var(--fs-xs);
  color: var(--doubao-secondary-foreground);
}
.cart-meal__sum {
  font-size: var(--fs-xs);
  color: var(--doubao-muted-foreground);
  font-variant-numeric: tabular-nums;
}

.cart-item {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
  align-items: center;
  padding: 3px 0 3px 12px;
}
.cart-item__name {
  font-size: var(--fs-sm);
  color: var(--doubao-foreground);
  min-width: 0;
}
.cart-item__ctrl {
  display: grid;
  grid-auto-flow: column;
  gap: 4px;
  align-items: center;
}
.cart-item__btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: none;
  cursor: pointer;
  font-family: inherit;
  padding: 0;
}
.cart-item__btn--inc {
  background: var(--doubao-primary);
  color: var(--doubao-primary-foreground);
}
.cart-item__btn--dec {
  background: var(--doubao-muted);
  color: var(--doubao-secondary-foreground);
  border: 1px solid var(--doubao-border);
}
.cart-item__num {
  min-width: 18px;
  text-align: center;
  font-size: var(--fs-sm);
  font-weight: 700;
  color: var(--doubao-foreground);
  font-variant-numeric: tabular-nums;
}

.select__cart-foot {
  display: grid;
  gap: 8px;
  padding: 12px 14px 14px;
  border-top: 1px solid var(--doubao-border);
}
.select__cart-sum {
  display: grid;
  gap: 2px;
}
.select__cart-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
  align-items: baseline;
  font-size: var(--fs-sm);
  color: var(--doubao-muted-foreground);
}
.select__cart-row--sub {
  font-size: var(--fs-xs);
}
.select__cart-total {
  font-size: var(--fs-xl);
  font-weight: 700;
  color: var(--doubao-primary);
  font-variant-numeric: tabular-nums;
}
.select__cart-low {
  color: var(--doubao-destructive);
  font-weight: 700;
}
.select__cart-warn {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--doubao-destructive);
}
.select__cart-submit {
  height: 52px;
  border: none;
  border-radius: var(--doubao-radius-sm);
  background: var(--doubao-primary);
  color: var(--doubao-primary-foreground);
  font-size: var(--fs-base);
  font-weight: 700;
  font-family: inherit;
  cursor: pointer;
  transition: opacity 0.15s ease;
}
.select__cart-submit:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.select__cart-submit:active:not(:disabled) {
  opacity: 0.85;
}

/* ============ 窄屏适配 ============
 * 三栏宽度已由 .select__body 的 clamp() 自适应,不再需要媒体查询切换形态。
 *
 * ★ 2026-09-26 删除:原先这里有一段 @media (max-width: 1180px),
 * 把购物车改成 position:fixed 的右侧抽屉(translateX(100%) 藏在屏幕外),
 * 并提供遮罩层与右下角悬浮唤起按钮。真实终端恰好落在该区间,
 * 表现为「购物车不见了」—— 正是老大反馈的问题。现改为三栏始终并存。
 */
</style>
