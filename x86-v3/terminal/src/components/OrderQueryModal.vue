<script setup lang="ts">
/**
 * 菜品查询弹窗(取餐端 X86)
 *
 * 在取餐待机页右下角触发,提供两大功能:
 * 1. 员工订餐查询:按日期 / 姓名/卡号 / 餐别 / 状态 筛选订单列表,
 *    点击订单行弹出小票形式的订单详情。
 * 2. 订单汇总:按餐别(早/午/晚)分组统计当天各菜品的剩余份数(跟随已用餐减少)。
 *
 * 数据来源:GET /api/order/store/{storeId}(终端 token 自动携带)。
 * 订单状态统一口径(X86 全局一致):1 待用餐 / 2 已用餐 / 3 已取消 / 4 未用餐。
 * 汇总中的"剩余份数"= 待用餐(1) + 未用餐(4) 的菜品数量之和,即"已生产总数 − 已取走数";
 * "订购总份数"= 待用餐 + 已用餐 + 未用餐(不含已取消,取消的餐未生产)。
 * 员工取餐后订单变为 status=2(已用餐),剩余份数随之减少;
 * 订单超时未取变为 status=4(未用餐)时餐并未被取走,仍计入剩余(不能从统计里消失)。
 *
 * 主面板(查询/汇总)不随遮罩点击关闭,只能通过关闭按钮关闭;
 * 订单详情小票子弹窗支持点击四周蒙版关闭。
 */
import { ref, computed, watch } from 'vue'
import api, { loadConfig } from '@/api'
import { useMealConfig } from '@/composables/useMealConfig'
import { formatMoney, formatDateTime } from '@/composables/useFormat'
import {
  mealTypeLabel, toDateKey,
} from '@/utils'
import { serverDate } from '@/utils/serverTime'
import {
  Search, X, ChevronLeft, Loader2, FileText,
  CheckCircle2, Clock, Utensils,
} from 'lucide-vue-next'
import DatePicker from '@/components/DatePicker.vue'
import FilterDropdown from '@/components/FilterDropdown.vue'

interface OrderItem {
  dishId: number
  dishName: string
  price: number | string
  quantity: number
}
interface Order {
  id: number
  orderNo: string
  storeId: number
  employeeId: number
  date: string
  mealType: number
  totalAmount: number | string
  status: number
  orderSource?: string
  createdAt: string
  updatedAt?: string
  employeeName?: string
  cardNo?: string
  departmentName?: string
  items?: OrderItem[]
}

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>()

const { mealBadgeStyle } = useMealConfig()

/** 当前终端绑定的门店 */
const storeId = computed(() => loadConfig()?.storeId ?? null)
const storeName = computed(() => loadConfig()?.storeName || '当前门店')

/** 视图:list=查询主界面,summary=订单汇总 */
const view = ref<'list' | 'summary'>('list')

const today = toDateKey(serverDate())

/* ============ 日期选择器(复用订餐页月历组件,无限制筛选模式) ============
 * 作为纯筛选器使用,不做任何日期限制:
 *   - 默认今天,可翻月历查看任意过去/未来日期
 *   - 任意日期均可点击选中并立即查询(不管当天有没有菜)
 *   - 传入 unrestricted=true,DatePicker 忽略 dates/availableSet 限制
 */

/* ============ 查询主界面 ============ */
const queryDate = ref(today)
const keyword = ref('')
/** 餐别筛选:0=全部 1=早 2=午 3=晚 */
const mealFilter = ref(0)
/** 就餐状态筛选(X86 统一口径):all=全部 pending=待用餐 eaten=已用餐 missed=未用餐 cancelled=已取消 */
const statusFilter = ref<'all' | 'pending' | 'eaten' | 'missed' | 'cancelled'>('all')

/**
 * 下拉选项(自绘 FilterDropdown,X86 老机禁用原生 select:
 * 原生 select 弹出列表是 Chromium 原生窗口控件,独立于页面 DOM 的
 * 渲染合成路径,软件渲染/低端 GPU 上点击直接卡死界面)。
 */
const mealOptions = [
  { value: 0, label: '全部' },
  { value: 1, label: '早餐' },
  { value: 2, label: '午餐' },
  { value: 3, label: '晚餐' },
]
const statusOptions = [
  { value: 'all', label: '全部' },
  { value: 'pending', label: '待用餐' },
  { value: 'eaten', label: '已用餐' },
  { value: 'missed', label: '未用餐' },
  { value: 'cancelled', label: '已取消' },
]

/** 状态筛选值 → 后端 status 码(1 待用餐 / 2 已用餐 / 3 已取消 / 4 未用餐) */
const STATUS_CODE: Record<string, number> = { pending: 1, eaten: 2, cancelled: 3, missed: 4 }

const orders = ref<Order[]>([])
const loading = ref(false)
const page = ref(1)
const PAGE_SIZE = 20
const total = ref(0)
const hasMore = computed(() => orders.value.length < total.value)

/** 订单详情(小票子弹窗) */
const detailOrder = ref<Order | null>(null)

/* ============ 订单汇总 ============ */
const summaryDate = ref(today)
const summaryLoading = ref(false)
interface SummaryRow {
  dishName: string
  price: number | string
  /** 剩余份数(待用餐 1 + 未用餐 4,即还没被取走的份数) */
  remaining: number
  /** 订购总份数(待用餐 + 已用餐 + 未用餐,不含已取消) */
  total: number
}
/** 餐别 -> 菜品行数组 */
const summaryMap = ref<Record<number, SummaryRow[]>>({ 1: [], 2: [], 3: [] })

const MEAL_TYPES = [1, 2, 3]

/** 列表行 / 小票状态信息(文字 + 样式类),文案与 X86 全局状态口径一致 */
const statusInfo = (s: number) => {
  switch (s) {
    case 1: return { text: '待用餐', cls: 'is-uneaten' }
    case 2: return { text: '已用餐', cls: 'is-eaten' }
    case 3: return { text: '已取消', cls: 'is-cancelled' }
    case 4: return { text: '未用餐', cls: 'is-timeout' }
    default: return { text: '未知', cls: 'is-cancelled' }
  }
}

/**
 * 拉取订单列表(reset=true 时回到第一页)。
 * 低性能设备优化:reset 不立即清空旧列表,新数据到达后一次性替换,
 * 避免列表先闪空白再闪数据的两次重排(旧数据保留期间列表高度稳定)。
 */
const fetchOrders = async (reset = false) => {
  if (storeId.value == null) return
  loading.value = true
  if (reset) page.value = 1
  try {
    const params: Record<string, number | string> = {
      startDate: queryDate.value,
      endDate: queryDate.value,
      page: page.value,
      size: PAGE_SIZE,
    }
    if (mealFilter.value) params.mealType = mealFilter.value
    if (statusFilter.value !== 'all') params.status = STATUS_CODE[statusFilter.value]
    const kw = keyword.value.trim()
    if (kw) params.keyword = kw

    const resp = await api.get(`/order/store/${storeId.value}`, { params })
    if (resp.data.code === 200) {
      const data = resp.data.data || {}
      const recs: Order[] = data.records || []
      orders.value = reset ? recs : [...orders.value, ...recs]
      total.value = data.total || 0
    }
  } catch {
    /* 请求失败保留旧列表,不清空(避免闪烁) */
  } finally {
    loading.value = false
  }
}

/** 加载更多(分页) */
const loadMore = () => {
  if (loading.value || !hasMore.value) return
  page.value++
  fetchOrders(false)
}

/**
 * 餐别变化:重置列表查询 + 重算底部统计条
 * (统计条的分组维度由餐别决定:全部→分餐别人数,选定某餐→已订/已吃/未吃)
 */
const onMealChange = () => {
  fetchOrders(true)
  fetchStats()
}
/**
 * 状态变化:只重置列表。
 * 统计条**有意**不看状态筛选 —— 否则选「已用餐」后「未吃」会恒为 0,统计条失去意义。
 */
const onStatusChange = () => fetchOrders(true)
/** 关键字回车查询(同样不影响统计条) */
const onKeywordEnter = () => fetchOrders(true)

/* ============ 日期选择器交互 ============ */
/** 选择日期(主界面):立即查询列表 + 重算底部统计 */
const onSelectQueryDate = (d: string) => {
  if (queryDate.value === d) return
  queryDate.value = d
  fetchOrders(true)
  fetchStats()
}

/** 选择日期(汇总):立即查询 */
const onSelectSummaryDate = (d: string) => {
  if (summaryDate.value === d) return
  summaryDate.value = d
  fetchSummary()
}

/* ============ 订单汇总:客户端聚合 ============ */
/**
 * 拉取指定日期全部订单(分页循环),按餐别 + 菜品聚合:
 * - remaining(剩余)= 待用餐(1) + 未用餐(4),即还没被取走的份数
 * - total(订购)= 待用餐(1) + 已用餐(2) + 未用餐(4),不含已取消(3)
 */
const fetchSummary = async () => {
  if (storeId.value == null) return
  summaryLoading.value = true
  try {
    const allOrders: Order[] = []
    let p = 1
    const pageSize = 500
    // 分页循环拉满当天订单(安全上限 20 页)
    while (p <= 20) {
      const resp = await api.get(`/order/store/${storeId.value}`, {
        params: { startDate: summaryDate.value, endDate: summaryDate.value, page: p, size: pageSize },
      })
      if (resp.data.code !== 200) break
      const data = resp.data.data || {}
      const recs: Order[] = data.records || []
      allOrders.push(...recs)
      const t = data.total || 0
      if (recs.length < pageSize || allOrders.length >= t) break
      p++
    }

    // 聚合:餐别 -> 菜品(key) -> 行
    const map: Record<number, Record<string, SummaryRow>> = { 1: {}, 2: {}, 3: {} }
    for (const o of allOrders) {
      // 仅排除已取消(status=3,餐未生产);待用餐/已用餐/未用餐都参与统计
      if (o.status === 3) continue
      const mt = o.mealType
      if (!map[mt]) map[mt] = {}
      for (const it of (o.items || [])) {
        const key = `${it.dishId}|${it.dishName}|${it.price}`
        if (!map[mt][key]) {
          map[mt][key] = { dishName: it.dishName, price: it.price, remaining: 0, total: 0 }
        }
        const qty = Number(it.quantity || 1)
        map[mt][key].total += qty
        // 已用餐(2)已被取走,从剩余里扣除;未用餐(4)的餐还在,计入剩余
        if (o.status === 1 || o.status === 4) map[mt][key].remaining += qty
      }
    }

    const result: Record<number, SummaryRow[]> = { 1: [], 2: [], 3: [] }
    for (const mt of MEAL_TYPES) {
      result[mt] = Object.values(map[mt] || {}).sort(
        (a, b) => b.remaining - a.remaining || b.total - a.total,
      )
    }
    summaryMap.value = result
  } catch {
    summaryMap.value = { 1: [], 2: [], 3: [] }
  } finally {
    summaryLoading.value = false
  }
}

/** 汇总某餐别总剩余份数 */
const mealRemaining = (mt: number) =>
  (summaryMap.value[mt] || []).reduce((s, r) => s + r.remaining, 0)
/** 汇总某餐别订购总份数 */
const mealTotal = (mt: number) =>
  (summaryMap.value[mt] || []).reduce((s, r) => s + r.total, 0)
/** 汇总全部剩余份数 */
const allRemaining = computed(() =>
  MEAL_TYPES.reduce((s, mt) => s + mealRemaining(mt), 0))

/** 切换到汇总视图并拉取数据 */
const goSummary = () => {
  view.value = 'summary'
  fetchSummary()
}
/** 返回查询主界面 */
const backToList = () => { view.value = 'list' }

/* ============ 底部固定统计条 ============
 * 需求(2026-10-01 老大):
 *   - 餐别=全部       → 早餐已订 X 人 / 午餐已订 X 人 / 晚餐已订 X 人
 *   - 餐别=某一餐(如早餐) → 早餐已订 X 人 / 已吃 X 人 / 未吃 X 人
 *   - 固定在面板底部,不随列表滚动
 *
 * ★ 口径(X86 全局一致:1 待用餐 / 2 已用餐 / 3 已取消 / 4 未用餐):
 *     已订 = 已吃 + 未吃 = 该餐次**非已取消**的订单数(1 + 2 + 4)
 *     已吃 = 已用餐(2)
 *     未吃 = 待用餐(1) + 未用餐(4),即"还没来取"
 *   ⇒ 已取消(3)不计入任何一项 —— 取消的餐根本没生产,算进"已订"会虚高。
 *
 * ★ 为什么"订单数"就等于"人数":后端 OrderMapper.selectByEmployeeDateMeal
 *   有防重校验,一个员工 × 一天 × 一个餐次最多一条订单,故无需再去重。
 *
 * ★ 数据来源:复用列表接口 GET /order/store/{storeId} 返回的 statusCounts
 *   (后端 OrderController 已按当前筛选条件做 GROUP BY status,忽略分页)。
 *   它只按 status 分组、没有餐别维度,因此:
 *     餐别=全部 → 并发 3 次请求(各带一个 mealType),餐别=X → 1 次请求。
 *   每次 size=1 只为取 statusCounts,records 直接丢弃。
 *   (理想做法是后端加一个 GROUP BY meal_type,status 的轻量统计接口,
 *    可把 3 次请求压成 1 次;后端不归本仓库改动范围,故先用现有接口凑。)
 *
 * ★ 有意为之:统计**只看 日期 + 餐别**,不受「状态」「姓名/卡号」影响。
 *   否则筛选「已用餐」后「未吃」恒为 0、搜索某个人后统计只剩 1 —— 都会误导。
 *   注:未订餐用餐(orderSource=1)计入统计,否则会出现"已吃 > 已订"的矛盾。
 */
interface MealStat {
  /** 已订人数(非已取消)。null = 没取到,与 0(真的没有)区分开 */
  ordered: number | null
  /** 已吃人数(status=2) */
  eaten: number | null
  /** 未吃人数(待用餐 + 未用餐) */
  uneaten: number | null
}

/** 未知态:三个口径都置 null,UI 显示「—」。绝不用 0 冒充"没有数据" */
const emptyStat = (): MealStat => ({ ordered: null, eaten: null, uneaten: null })

/** 餐别 -> 统计 */
const statsMap = ref<Record<number, MealStat>>({
  1: emptyStat(),
  2: emptyStat(),
  3: emptyStat(),
})

/** 统计是否获取失败(失败必须可见,不能静默显示成 0) */
const statsFailed = ref(false)

/** 已知状态码,用于识破"接口有返回但字段名对不上"的静默归零 */
const KNOWN_STATUS = [1, 2, 3, 4]

/**
 * 把后端 statusCounts([{status, cnt}]) 折算成本餐次的三个口径数字。
 * 返回 null 表示"这条响应不可用"(前端按失败处理)。
 *
 * 防静默归零:若返回了非空数组却一条状态码都认不出来(字段名/结构改变),
 * 直接判失败 —— 否则 4 个 readCnt 全取到 0,界面会显示成"真的没人订餐"。
 */
const toMealStat = (rows: any[]): MealStat | null => {
  const readStatus = (r: any) => Number(r?.status ?? r?.STATUS)
  const readCnt = (code: number) => {
    const hit = rows.find((r) => readStatus(r) === code)
    return hit == null ? 0 : Number(hit.cnt ?? hit.CNT ?? 0) || 0
  }
  if (rows.length && rows.every((r) => !KNOWN_STATUS.includes(readStatus(r)))) {
    return null
  }
  const pending = readCnt(1)
  const eaten = readCnt(2)
  const missed = readCnt(4)
  return { ordered: pending + eaten + missed, eaten, uneaten: pending + missed }
}

/** 请求序号:快速切换日期/餐别时丢弃过期响应,避免旧数据覆盖新数据 */
let statsSeq = 0

/** 拉取底部统计(只带 日期 + 餐别,不带状态/关键字) */
const fetchStats = async () => {
  const sid = storeId.value
  if (sid == null) return
  const seq = ++statsSeq
  const targets = mealFilter.value === 0 ? MEAL_TYPES : [mealFilter.value]
  statsFailed.value = false
  try {
    const results = await Promise.all(
      targets.map(async (mt) => {
        const resp = await api.get(`/order/store/${sid}`, {
          params: {
            startDate: queryDate.value,
            endDate: queryDate.value,
            mealType: mt,
            page: 1,
            size: 1,
          },
        })
        if (resp.data?.code !== 200) return [mt, null] as const
        const rows = resp.data?.data?.statusCounts
        if (!Array.isArray(rows)) return [mt, null] as const
        return [mt, toMealStat(rows)] as const
      }),
    )
    if (seq !== statsSeq) return
    const next: Record<number, MealStat> = { 1: emptyStat(), 2: emptyStat(), 3: emptyStat() }
    let anyFail = false
    for (const [mt, st] of results) {
      if (st) next[mt] = st
      else anyFail = true
    }
    statsMap.value = next
    statsFailed.value = anyFail
  } catch {
    if (seq !== statsSeq) return
    statsMap.value = { 1: emptyStat(), 2: emptyStat(), 3: emptyStat() }
    statsFailed.value = true
  }
}

/** 底部统计条的三格内容:餐别=全部时按餐别,选定餐别时按 已订/已吃/未吃 */
const statItems = computed(() => {
  if (mealFilter.value === 0) {
    return MEAL_TYPES.map((mt) => ({
      key: `meal-${mt}`,
      label: `${mealTypeLabel(mt)}已订`,
      value: statsMap.value[mt]?.ordered ?? null,
      tone: `meal-${mt}`,
    }))
  }
  const s = statsMap.value[mealFilter.value] || emptyStat()
  return [
    { key: 'ordered', label: `${mealTypeLabel(mealFilter.value)}已订`, value: s.ordered, tone: 'primary' },
    { key: 'eaten', label: '已吃', value: s.eaten, tone: 'success' },
    { key: 'uneaten', label: '未吃', value: s.uneaten, tone: 'warning' },
  ]
})

/** 关闭弹窗 */
const close = () => {
  emit('update:modelValue', false)
}

/** 订单详情:小计 = 单品行金额 */
const lineTotal = (it: OrderItem) => Number(it.price) * Number(it.quantity || 1)
/** 订单详情:合计金额(优先用后端 totalAmount) */
const orderTotal = (o: Order) => {
  if (o.totalAmount != null) return Number(o.totalAmount)
  return (o.items || []).reduce((s, it) => s + lineTotal(it), 0)
}

// 弹窗打开时初始化并拉取当天订单;关闭时清理状态与列表
watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      view.value = 'list'
      queryDate.value = today
      summaryDate.value = today
      keyword.value = ''
      mealFilter.value = 0
      statusFilter.value = 'all'
      detailOrder.value = null
      fetchOrders(true)
      fetchStats()
    } else {
      // 关闭时清空列表,释放 DOM(低性能设备减负),下次打开重新加载
      detailOrder.value = null
      orders.value = []
      total.value = 0
      // 统计同样回默认态:下次打开先显示「—」,拿到数据再填,
      // 避免把上一次(可能是别的日期)的数字当成当前日期的
      statsMap.value = { 1: emptyStat(), 2: emptyStat(), 3: emptyStat() }
      statsFailed.value = false
      statsSeq++   // 让在途响应失效
    }
  },
)
</script>

<template>
  <Teleport to="body">
    <!-- 低性能设备优化:不用 Transition 过渡(透明度渐变会整帧重绘大 DOM,低端 GPU 上表现为"闪一下"),直接渲染 -->
    <div v-if="modelValue" class="oqm__overlay">
        <div class="oqm__panel">
          <!-- ========== 查询主界面 ========== -->
          <template v-if="view === 'list'">
            <!-- 顶部工具栏 -->
            <header class="oqm__toolbar">
              <div class="oqm__toolbar-left">
                <FileText :size="22" class="oqm__toolbar-icon" />
                <span class="oqm__toolbar-title">订单查询</span>
              </div>
              <div class="oqm__toolbar-right">
                <button class="oqm__btn oqm__btn--summary btn-press" @click="goSummary">
                  <Utensils :size="16" />
                  订单汇总
                </button>
                <button class="oqm__btn oqm__btn--close btn-press" aria-label="关闭" @click="close">
                  <X :size="18" />
                </button>
              </div>
            </header>

            <!-- 筛选条(含日期选择器,复用订餐页月历) -->
            <div class="oqm__filters">
              <!-- 日期选择(点击弹出月历,无限制筛选模式,任意日期可选) -->
              <label class="oqm__field oqm__field--date">
                <span class="oqm__field-label">日期</span>
                <DatePicker
                  :selected-date="queryDate"
                  unrestricted
                  @select="onSelectQueryDate"
                />
              </label>

              <!-- 姓名/卡号搜索 -->
              <label class="oqm__field oqm__field--search">
                <span class="oqm__field-label">姓名/卡号</span>
                <div class="oqm__search-wrap">
                  <input
                    v-model="keyword"
                    v-osk
                    type="text"
                    placeholder="输入姓名或卡号"
                    class="oqm__text-input"
                    @keyup.enter="onKeywordEnter"
                  />
                  <button class="oqm__search-btn btn-press" aria-label="搜索" @click="onKeywordEnter">
                    <Search :size="20" />
                  </button>
                </div>
              </label>

              <!-- 餐别选择(自绘下拉,原生 select 在 X86 老机点击卡死) -->
              <label class="oqm__field">
                <span class="oqm__field-label">餐别</span>
                <FilterDropdown
                  v-model="mealFilter"
                  :options="mealOptions"
                  @change="onMealChange"
                />
              </label>

              <!-- 就餐状态选择(自绘下拉,同上) -->
              <label class="oqm__field">
                <span class="oqm__field-label">状态</span>
                <FilterDropdown
                  v-model="statusFilter"
                  :options="statusOptions"
                  @change="onStatusChange"
                />
              </label>
            </div>

            <!-- 列表表头 -->
            <div class="oqm__list-head">
              <span class="oqm__col oqm__col--no">单号</span>
              <span class="oqm__col oqm__col--card">会员卡号</span>
              <span class="oqm__col oqm__col--name">姓名</span>
              <span class="oqm__col oqm__col--meal">餐次</span>
              <span class="oqm__col oqm__col--status">状态</span>
            </div>

            <!-- 列表区(可滚动) -->
            <div class="oqm__list no-scrollbar">
              <!-- 加载中(首次) -->
              <div v-if="loading && orders.length === 0" class="oqm__state">
                <Loader2 :size="32" class="oqm__spin" />
                <span>加载中...</span>
              </div>

              <!-- 空状态 -->
              <div v-else-if="orders.length === 0" class="oqm__state">
                <div class="oqm__state-icon">📭</div>
                <span>没有符合条件的订单</span>
              </div>

              <!-- 订单行 -->
              <template v-else>
                <button
                  v-for="o in orders"
                  :key="o.id"
                  type="button"
                  class="oqm__row btn-press"
                  @click="detailOrder = o"
                >
                  <span class="oqm__col oqm__col--no oqm__ellipsis">{{ o.orderNo || '-' }}</span>
                  <span class="oqm__col oqm__col--card oqm__ellipsis">{{ o.cardNo || '-' }}</span>
                  <span class="oqm__col oqm__col--name oqm__ellipsis">{{ o.employeeName || '-' }}</span>
                  <span class="oqm__col oqm__col--meal">
                    <span class="oqm__meal-badge" :style="mealBadgeStyle(o.mealType)">
                      {{ mealTypeLabel(o.mealType) }}
                    </span>
                  </span>
                  <span class="oqm__col oqm__col--status">
                    <span class="oqm__status" :class="statusInfo(o.status).cls">
                      {{ statusInfo(o.status).text }}
                    </span>
                  </span>
                </button>

                <!-- 加载更多 -->
                <div v-if="hasMore" class="oqm__more">
                  <button
                    class="oqm__more-btn btn-press"
                    :disabled="loading"
                    @click="loadMore"
                  >
                    <Loader2 v-if="loading" :size="16" />
                    {{ loading ? '加载中...' : '加载更多' }}
                  </button>
                </div>
                <div v-else class="oqm__list-end">
                  共 {{ orders.length }} 条 · 已全部加载
                </div>
              </template>
            </div>

            <!-- 底部固定统计条:不随列表滚动。
                 餐别=全部 → 分餐别「已订 X 人」;选定餐别 → 「已订 / 已吃 / 未吃 X 人」 -->
            <footer class="oqm__stats">
              <div class="oqm__stats-grid">
                <div
                  v-for="it in statItems"
                  :key="it.key"
                  class="oqm__stat"
                  :class="`oqm__stat--${it.tone}`"
                >
                  <span class="oqm__stat-label">{{ it.label }}</span>
                  <span class="oqm__stat-num">
                    <template v-if="it.value === null">—</template>
                    <template v-else>{{ it.value }}<em class="oqm__stat-unit">人</em></template>
                  </span>
                </div>
              </div>
              <div v-if="statsFailed" class="oqm__stats-tip">统计获取失败,请检查网络后重试</div>
            </footer>
          </template>

          <!-- ========== 订单汇总界面 ========== -->
          <template v-else>
            <!-- 顶部工具栏 -->
            <header class="oqm__toolbar">
              <div class="oqm__toolbar-left">
                <button class="oqm__btn oqm__btn--back btn-press" aria-label="返回" @click="backToList">
                  <ChevronLeft :size="20" />
                </button>
                <Utensils :size="22" class="oqm__toolbar-icon" />
                <span class="oqm__toolbar-title">订单汇总</span>
              </div>
              <div class="oqm__toolbar-right">
                <button class="oqm__btn oqm__btn--close btn-press" aria-label="关闭" @click="close">
                  <X :size="18" />
                </button>
              </div>
            </header>

            <!-- 汇总信息条(含日期选择器,复用订餐页月历) -->
            <div class="oqm__filters">
              <!-- 日期选择(点击弹出月历,无限制筛选模式,任意日期可选) -->
              <label class="oqm__field oqm__field--date">
                <span class="oqm__field-label">日期</span>
                <DatePicker
                  :selected-date="summaryDate"
                  unrestricted
                  @select="onSelectSummaryDate"
                />
              </label>
              <div class="oqm__field oqm__field--store">
                <span class="oqm__field-label">店铺</span>
                <span class="oqm__store-name oqm__ellipsis">{{ storeName }}</span>
              </div>
              <div class="oqm__field oqm__field--total">
                <span class="oqm__field-label">剩余总份数</span>
                <span class="oqm__total-num">{{ allRemaining }}</span>
              </div>
            </div>

            <!-- 汇总小票(不滚动,所有菜一屏显示) -->
            <div class="oqm__receipt-summary">
              <div v-if="summaryLoading" class="oqm__state">
                <Loader2 :size="32" class="oqm__spin" />
                <span>统计中...</span>
              </div>

              <div v-else-if="allRemaining === 0 && !MEAL_TYPES.some(m => mealTotal(m) > 0)" class="oqm__state">
                <div class="oqm__state-icon">🍱</div>
                <span>该日期暂无订餐数据</span>
              </div>

              <template v-else>
                <!-- 小票头部 -->
                <div class="oqm__rs-head">
                  <div class="oqm__rs-title">{{ storeName }}</div>
                  <div class="oqm__rs-date">{{ summaryDate }}</div>
                </div>
                <div class="oqm__rs-divider"></div>

                <!-- 按餐别分组(三列布局,紧凑小票风格) -->
                <div class="oqm__rs-body">
                  <section
                    v-for="mt in MEAL_TYPES"
                    :key="mt"
                    class="oqm__rs-meal"
                  >
                    <div class="oqm__rs-meal-head">
                      <span class="oqm__rs-meal-name">{{ mealTypeLabel(mt) }}</span>
                      <span class="oqm__rs-meal-stat">{{ mealRemaining(mt) }}/{{ mealTotal(mt) }}</span>
                    </div>
                    <div v-if="(summaryMap[mt] || []).length" class="oqm__rs-dishes">
                      <div
                        v-for="(row, idx) in summaryMap[mt]"
                        :key="`${mt}-${idx}`"
                        class="oqm__rs-dish"
                        :class="{ 'oqm__rs-dish--zero': row.remaining === 0 }"
                      >
                        <span class="oqm__rs-dish-name">{{ row.dishName }}</span>
                        <span class="oqm__rs-dish-qty">{{ row.remaining }}</span>
                      </div>
                    </div>
                    <div v-else class="oqm__rs-dish-empty">无</div>
                  </section>
                </div>

                <div class="oqm__rs-divider"></div>
                <div class="oqm__rs-foot">剩余份数 / 订购总份数</div>
              </template>
            </div>
          </template>
        </div>

        <!-- ========== 订单详情(小票子弹窗,直接渲染无过渡) ==========
             点击四周蒙版关闭(主面板不这样,只能点关闭按钮) -->
        <div v-if="detailOrder" class="oqm__detail-overlay" @click.self="detailOrder = null">
            <div class="oqm__receipt">
              <!-- 关闭按钮 -->
              <button class="oqm__receipt-close btn-press" aria-label="关闭" @click="detailOrder = null">
                <X :size="18" />
              </button>

              <!-- 小票头部 -->
              <div class="oqm__receipt-head">
                <div class="oqm__receipt-store">{{ storeName }}</div>
                <div class="oqm__receipt-sub">取餐凭证</div>
              </div>

              <!-- 订单元信息 -->
              <div class="oqm__receipt-meta">
                <div class="oqm__receipt-meta-row">
                  <span class="oqm__receipt-meta-label">单号</span>
                  <span class="oqm__receipt-meta-value">{{ detailOrder.orderNo || '-' }}</span>
                </div>
                <div class="oqm__receipt-meta-row">
                  <span class="oqm__receipt-meta-label">姓名</span>
                  <span class="oqm__receipt-meta-value">{{ detailOrder.employeeName || '-' }}</span>
                </div>
                <div class="oqm__receipt-meta-row">
                  <span class="oqm__receipt-meta-label">卡号</span>
                  <span class="oqm__receipt-meta-value">{{ detailOrder.cardNo || '-' }}</span>
                </div>
                <div class="oqm__receipt-meta-row">
                  <span class="oqm__receipt-meta-label">餐次</span>
                  <span class="oqm__receipt-meta-value">
                    <span class="oqm__meal-badge" :style="mealBadgeStyle(detailOrder.mealType)">
                      {{ mealTypeLabel(detailOrder.mealType) }}
                    </span>
                  </span>
                </div>
                <div class="oqm__receipt-meta-row">
                  <span class="oqm__receipt-meta-label">时间</span>
                  <span class="oqm__receipt-meta-value oqm__receipt-time">
                    <Clock :size="13" />
                    {{ formatDateTime(detailOrder.createdAt) || '-' }}
                  </span>
                </div>
                <div class="oqm__receipt-meta-row">
                  <span class="oqm__receipt-meta-label">状态</span>
                  <span class="oqm__receipt-meta-value">
                    <span class="oqm__status" :class="statusInfo(detailOrder.status).cls">
                      <CheckCircle2 v-if="detailOrder.status === 2" :size="13" />
                      {{ statusInfo(detailOrder.status).text }}
                    </span>
                  </span>
                </div>
              </div>

              <!-- 分隔线 -->
              <div class="oqm__receipt-divider"></div>

              <!-- 菜品列表 -->
              <div class="oqm__receipt-items">
                <div class="oqm__receipt-items-head">
                  <span>菜品</span>
                  <span>金额</span>
                </div>
                <div
                  v-for="(it, idx) in (detailOrder.items || [])"
                  :key="idx"
                  class="oqm__receipt-item"
                >
                  <span class="oqm__receipt-dish">
                    {{ it.dishName }}
                    <span v-if="Number(it.quantity || 1) > 1" class="oqm__receipt-qty">×{{ it.quantity }}</span>
                  </span>
                  <span class="oqm__receipt-price">¥{{ formatMoney(lineTotal(it)) }}</span>
                </div>
                <div v-if="!(detailOrder.items && detailOrder.items.length)" class="oqm__receipt-no-items">
                  暂无菜品明细
                </div>
              </div>

              <!-- 分隔线 -->
              <div class="oqm__receipt-divider"></div>

              <!-- 合计 -->
              <div class="oqm__receipt-total">
                <span>合计</span>
                <span class="oqm__receipt-total-num">¥{{ formatMoney(orderTotal(detailOrder)) }}</span>
              </div>

              <!-- 小票底部 -->
              <div class="oqm__receipt-foot">
                —— 感谢您的使用 ——
              </div>
            </div>
        </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* 遮罩层 */
.oqm__overlay {
  position: fixed;
  inset: 0;
  z-index: 200;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: rgba(14, 17, 21, 0.32);
}

/* 主面板:自适应大小,最大 90vw × 85vh */
.oqm__panel {
  position: relative;
  width: 90vw;
  max-width: 1100px;
  height: 85vh;
  max-height: 85vh;
  display: flex;
  flex-direction: column;
  background: var(--doubao-background);
  border: 1px solid var(--doubao-border);
  border-radius: var(--doubao-radius);
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.28);
  overflow: hidden;
}

/* ============ 顶部工具栏 ============ */
.oqm__toolbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 20px;
  background: var(--doubao-card);
  border-bottom: 1px solid var(--doubao-border);
}
.oqm__toolbar-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.oqm__toolbar-icon {
  color: var(--doubao-primary);
  flex-shrink: 0;
}
.oqm__toolbar-title {
  font-size: var(--fs-xl);
  font-weight: 700;
  color: var(--doubao-foreground);
  white-space: nowrap;
}
.oqm__toolbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

/* 通用按钮(低性能设备:不做 transition 过渡,状态切换瞬时完成) */
.oqm__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 40px;
  padding: 0 14px;
  border-radius: var(--doubao-radius-sm);
  border: none;
  font-family: inherit;
  font-size: var(--fs-sm);
  font-weight: 700;
  cursor: pointer;
}
.oqm__btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.oqm__btn--summary {
  background: var(--doubao-accent);
  color: var(--doubao-primary);
}
/* 触屏优化:hover 仅鼠标设备生效,触屏不粘滞 */
@media (hover: hover) and (pointer: fine) {
  .oqm__btn--summary:hover {
    background: var(--doubao-primary);
    color: var(--doubao-primary-foreground);
  }
}
.oqm__btn--back,
.oqm__btn--close {
  /* 触屏优化:最小点击区域 44px(原 40px) */
  width: 44px;
  height: 44px;
  padding: 0;
  background: var(--doubao-muted);
  color: var(--doubao-secondary-foreground);
}
/* 触屏优化:hover 仅鼠标设备生效,触屏不粘滞 */
@media (hover: hover) and (pointer: fine) {
  .oqm__btn--back:hover,
  .oqm__btn--close:hover {
    background: var(--doubao-border);
    color: var(--doubao-foreground);
  }
}

/* ============ 筛选条 ============ */
.oqm__filters {
  flex-shrink: 0;
  display: flex;
  align-items: flex-end;
  gap: 14px;
  flex-wrap: wrap;
  padding: 14px 20px;
  background: var(--doubao-card);
  border-bottom: 1px solid var(--doubao-border);
}
.oqm__field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}
.oqm__field--search { flex: 1; min-width: 220px; }
.oqm__field--store { flex: 1; min-width: 160px; }
.oqm__field--total { width: auto; }
.oqm__field-label {
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--doubao-muted-foreground);
}
.oqm__text-input {
  height: 40px;
  padding: 0 12px;
  border: 1.5px solid var(--doubao-border);
  border-radius: var(--doubao-radius-sm);
  background: var(--doubao-background);
  color: var(--doubao-foreground);
  font-family: inherit;
  font-size: var(--fs-base);
  outline: none;
  /* X86 终端禁用 box-shadow 过渡:0 -> 3px 会触发合成层重建,低端机闪烁 */
  transition: border-color 0.15s ease;
}
.oqm__text-input:focus {
  border-color: var(--doubao-primary);
}

/* ============ 日期选择器(复用 DatePicker 月历组件) ============
 * DatePicker 原为 DateSidebar 竖向触发按钮,此处覆盖为横向紧凑布局,
 * 使其在筛选条内与其它字段(姓名/餐别/状态)高度对齐、视觉协调。
 * 仅作用于本组件作用域,不影响订餐页原 DatePicker。
 *
 * z-index: DatePicker overlay 已在组件内设为 1000,无需再覆盖。
 */
.oqm__field--date {
  flex-shrink: 0;
}
.oqm__field--date :deep(.date-picker) {
  width: auto;
}
.oqm__field--date :deep(.date-picker__trigger) {
  flex-direction: row;
  gap: 8px;
  width: auto;
  height: 40px;
  padding: 0 14px;
}
.oqm__field--date :deep(.date-picker__trigger svg) {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
}
.oqm__field--date :deep(.date-picker__trigger-md) {
  font-size: var(--fs-base);
}
.oqm__field--date :deep(.date-picker__trigger-rel) {
  font-size: var(--fs-xs);
}
.oqm__search-wrap {
  position: relative;
  display: flex;
  align-items: center;
}
.oqm__search-wrap .oqm__text-input {
  width: 100%;
  /* 触屏优化:右侧搜索按钮放大到 44px,加大右侧留白避免文字被遮挡 */
  padding-right: 54px;
}
.oqm__search-btn {
  position: absolute;
  right: 2px;
  top: 50%;
  transform: translateY(-50%);
  /* 触屏优化:最小点击区域 44px(原 32px 触屏易误触) */
  width: 44px;
  height: 44px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: var(--doubao-radius-xs);
  background: var(--doubao-primary);
  color: var(--doubao-primary-foreground);
  cursor: pointer;
}
.oqm__store-name {
  height: 40px;
  display: flex;
  align-items: center;
  padding: 0 12px;
  border: 1.5px solid var(--doubao-border);
  border-radius: var(--doubao-radius-sm);
  background: var(--doubao-muted);
  color: var(--doubao-foreground);
  font-size: var(--fs-base);
  font-weight: 700;
}
.oqm__total-num {
  height: 40px;
  display: flex;
  align-items: center;
  padding: 0 16px;
  border-radius: var(--doubao-radius-sm);
  background: linear-gradient(135deg, rgba(0, 101, 253, 0.12), rgba(0, 101, 253, 0.2));
  color: var(--doubao-primary);
  font-size: var(--fs-lg);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

/* ============ 列表表头 ============ */
.oqm__list-head {
  flex-shrink: 0;
  display: grid;
  grid-template-columns: 1.4fr 1fr 0.9fr 0.8fr 0.7fr;
  gap: 12px;
  padding: 10px 20px;
  background: var(--doubao-muted);
  border-bottom: 1px solid var(--doubao-border);
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--doubao-muted-foreground);
}

/* ============ 列表区 ============ */
.oqm__list {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
  /* 触屏优化:滚动到边界时不连锁滚动背后的页面 */
  overscroll-behavior: contain;
  padding: 8px 12px 16px;
}
.oqm__row {
  display: grid;
  grid-template-columns: 1.4fr 1fr 0.9fr 0.8fr 0.7fr;
  gap: 12px;
  align-items: center;
  width: 100%;
  padding: 14px 8px;
  border: none;
  border-bottom: 1px solid var(--doubao-border);
  background: transparent;
  font-family: inherit;
  font-size: var(--fs-base);
  color: var(--doubao-foreground);
  text-align: left;
  cursor: pointer;
  transition: background 0.15s ease;
}
/* 触屏优化:hover 仅鼠标设备生效,触屏不粘滞 */
@media (hover: hover) and (pointer: fine) {
  .oqm__row:hover {
    background: var(--doubao-muted);
  }
}
.oqm__row:active {
  background: var(--doubao-accent);
}
.oqm__col { min-width: 0; }
.oqm__ellipsis {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.oqm__col--name { font-weight: 700; }

/* 餐别胶囊 */
.oqm__meal-badge {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid;
  font-size: var(--fs-xs);
  font-weight: 700;
  white-space: nowrap;
}

/* 状态标签 */
.oqm__status {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: var(--fs-xs);
  font-weight: 700;
  white-space: nowrap;
}
.oqm__status.is-uneaten {
  background: rgba(255, 151, 106, 0.15);
  color: var(--doubao-warning);
}
.oqm__status.is-eaten {
  background: rgba(7, 193, 96, 0.12);
  color: var(--doubao-success);
}
.oqm__status.is-cancelled {
  background: var(--doubao-muted);
  color: var(--doubao-muted-foreground);
}
.oqm__status.is-timeout {
  background: rgba(239, 68, 68, 0.12);
  color: var(--doubao-destructive);
}

/* ============ 底部固定统计条 ============
 * 固定在面板底部:它是 .oqm__panel(flex 列)的最后一项且 flex-shrink:0,
 * 而列表区 .oqm__list 是 flex:1 + overflow-y:auto,
 * 所以统计条永远可见、不随列表滚动。
 *
 * 三格等宽用 grid + gap:内核 Chrome 83 下 flex 的 gap 恒为 0,只能用 grid。
 */
.oqm__stats {
  flex-shrink: 0;
  padding: 10px 20px 14px;
  background: var(--doubao-card);
  border-top: 1px solid var(--doubao-border);
}
.oqm__stats-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.oqm__stat {
  /* 左标签占满剩余、右数字贴右:
     用「minmax(0,1fr) auto + justify-self:end」而不是 grid-auto-flow:column
     + margin-left:auto —— 后者在 Chrome 83 下恒为 0,数字会贴着标签不走右 */
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: baseline;
  gap: 8px;
  padding: 8px 14px;
  border-radius: var(--doubao-radius-sm);
  background: var(--doubao-muted);
}
.oqm__stat-label {
  font-size: var(--fs-sm);
  font-weight: 700;
  color: var(--doubao-secondary-foreground);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.oqm__stat-num {
  justify-self: end;
  font-size: var(--fs-xl);
  font-weight: 700;
  color: var(--doubao-foreground);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.oqm__stat-unit {
  margin-left: 4px;
  font-style: normal;
  font-size: var(--fs-sm);
  font-weight: 400;
  color: var(--doubao-muted-foreground);
}
/* 标签配色:餐别=全部时按餐别配色(与列表里的餐别胶囊同一套语言);
   选定餐别时按语义配色(已订=主色 / 已吃=成功绿 / 未吃=警示橙) */
.oqm__stat--meal-1 .oqm__stat-label { color: var(--doubao-meal-breakfast); }
.oqm__stat--meal-2 .oqm__stat-label { color: var(--doubao-meal-lunch); }
.oqm__stat--meal-3 .oqm__stat-label { color: var(--doubao-meal-dinner); }
.oqm__stat--primary .oqm__stat-label { color: var(--doubao-primary); }
.oqm__stat--success .oqm__stat-label { color: var(--doubao-success); }
.oqm__stat--warning .oqm__stat-label { color: var(--doubao-warning); }
.oqm__stats-tip {
  margin-top: 6px;
  font-size: var(--fs-xs);
  color: var(--doubao-destructive);
}

/* 列表状态(加载/空) */
.oqm__state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 64px 0;
  color: var(--doubao-muted-foreground);
  font-size: var(--fs-base);
}
.oqm__state-icon { font-size: 48px; }
.oqm__spin { color: var(--doubao-primary); }

/* 加载更多 */
.oqm__more {
  display: flex;
  justify-content: center;
  padding: 16px 0;
}
.oqm__more-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 40px;
  padding: 0 24px;
  border: 1.5px solid var(--doubao-border);
  border-radius: 999px;
  background: var(--doubao-card);
  color: var(--doubao-secondary-foreground);
  font-family: inherit;
  font-size: var(--fs-sm);
  font-weight: 700;
  cursor: pointer;
}
.oqm__more-btn:disabled { opacity: 0.6; cursor: not-allowed; }
.oqm__list-end {
  text-align: center;
  padding: 14px 0;
  font-size: var(--fs-xs);
  color: var(--doubao-muted-foreground);
}

/* ============ 订单汇总(小票模式,不滚动) ============ */
.oqm__receipt-summary {
  flex: 1;
  overflow: hidden;
  min-height: 0;
  padding: 12px 20px 16px;
  display: flex;
  flex-direction: column;
}
/* 小票头部 */
.oqm__rs-head {
  text-align: center;
  padding: 2px 0 6px;
}
.oqm__rs-title {
  font-size: var(--fs-lg);
  font-weight: 700;
  color: var(--doubao-foreground);
}
.oqm__rs-date {
  margin-top: 2px;
  font-size: var(--fs-xs);
  color: var(--doubao-muted-foreground);
  font-variant-numeric: tabular-nums;
}
.oqm__rs-divider {
  height: 0;
  border-top: 1px dashed var(--doubao-border);
  margin: 4px 0;
}
/* 三列餐别布局 */
.oqm__rs-body {
  flex: 1;
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 10px;
  min-height: 0;
  overflow: hidden;
}
.oqm__rs-meal {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border: 1px solid var(--doubao-border);
  border-radius: var(--doubao-radius-sm);
  background: var(--doubao-card);
  overflow: hidden;
}
.oqm__rs-meal-head {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 10px;
  background: var(--doubao-muted);
  border-bottom: 1px solid var(--doubao-border);
}
.oqm__rs-meal-name {
  font-size: var(--fs-sm);
  font-weight: 700;
  color: var(--doubao-foreground);
}
.oqm__rs-meal-stat {
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--doubao-muted-foreground);
  font-variant-numeric: tabular-nums;
}
.oqm__rs-dishes {
  flex: 1;
  overflow-y: auto;
  padding: 2px 0;
}
.oqm__rs-dish {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 5px 10px;
  border-bottom: 1px dashed var(--doubao-border);
  /* 菜品行字号放大:原 --fs-xs(10-12px) 触屏看不清,提升至 14-17px */
  font-size: clamp(14px, 1.2vw, 17px);
}
.oqm__rs-dish:last-child { border-bottom: none; }
.oqm__rs-dish--zero { opacity: 0.4; }
.oqm__rs-dish-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--doubao-foreground);
  font-weight: 600;
  font-size: clamp(15px, 1.3vw, 17px);
}
.oqm__rs-dish-qty {
  flex-shrink: 0;
  font-size: clamp(15px, 1.3vw, 17px);
  font-weight: 700;
  color: var(--doubao-primary);
  font-variant-numeric: tabular-nums;
  min-width: 28px;
  text-align: right;
}
.oqm__rs-dish--zero .oqm__rs-dish-qty { color: var(--doubao-muted-foreground); }
.oqm__rs-dish-empty {
  padding: 12px 10px;
  text-align: center;
  font-size: var(--fs-xs);
  color: var(--doubao-muted-foreground);
}
.oqm__rs-foot {
  text-align: center;
  font-size: var(--fs-xs);
  color: var(--doubao-muted-foreground);
  padding: 2px 0;
}

/* ============ 订单详情(小票) ============ */
.oqm__detail-overlay {
  position: fixed;
  inset: 0;
  z-index: 210;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: rgba(14, 17, 21, 0.45);
}
.oqm__receipt {
  position: relative;
  width: 100%;
  max-width: 380px;
  max-height: 86vh;
  overflow-y: auto;
  padding: 24px 22px;
  background: var(--doubao-card);
  border: 1px solid var(--doubao-border);
  border-radius: var(--doubao-radius);
  box-shadow: 0 16px 40px rgba(0, 0, 0, 0.24);
}
.oqm__receipt-close {
  position: absolute;
  top: 10px;
  right: 10px;
  width: 32px;
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 50%;
  background: var(--doubao-muted);
  color: var(--doubao-muted-foreground);
  cursor: pointer;
}
/* 触屏优化:hover 仅鼠标设备生效,触屏不粘滞 */
@media (hover: hover) and (pointer: fine) {
  .oqm__receipt-close:hover {
    background: var(--doubao-border);
    color: var(--doubao-foreground);
  }
}

/* 小票头部 */
.oqm__receipt-head {
  text-align: center;
  padding-bottom: 14px;
}
.oqm__receipt-store {
  font-size: var(--fs-lg);
  font-weight: 700;
  color: var(--doubao-foreground);
}
.oqm__receipt-sub {
  margin-top: 2px;
  font-size: var(--fs-xs);
  color: var(--doubao-muted-foreground);
  letter-spacing: 2px;
}

/* 小票元信息 */
.oqm__receipt-meta {
  padding: 12px 0 4px;
}
.oqm__receipt-meta-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 5px 0;
  font-size: var(--fs-sm);
}
.oqm__receipt-meta-label {
  color: var(--doubao-muted-foreground);
  flex-shrink: 0;
}
.oqm__receipt-meta-value {
  color: var(--doubao-foreground);
  font-weight: 700;
  text-align: right;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.oqm__receipt-time {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-weight: 400;
}

/* 分隔线(虚线,小票风格) */
.oqm__receipt-divider {
  height: 0;
  margin: 10px 0;
  border-top: 1px dashed var(--doubao-border);
}

/* 菜品列表 */
.oqm__receipt-items-head {
  display: flex;
  justify-content: space-between;
  padding-bottom: 6px;
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--doubao-muted-foreground);
}
.oqm__receipt-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 0;
  font-size: var(--fs-base);
}
.oqm__receipt-dish {
  color: var(--doubao-foreground);
  font-weight: 700;
  /* 小票菜名字号放大:原继承 --fs-base(14-16px)偏小,提升至 15-17px */
  font-size: clamp(15px, 1.4vw, 17px);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.oqm__receipt-qty {
  margin-left: 4px;
  font-size: var(--fs-sm);
  font-weight: 400;
  color: var(--doubao-muted-foreground);
}
.oqm__receipt-price {
  font-weight: 700;
  color: var(--doubao-primary);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.oqm__receipt-no-items {
  padding: 16px 0;
  text-align: center;
  font-size: var(--fs-sm);
  color: var(--doubao-muted-foreground);
}

/* 合计 */
.oqm__receipt-total {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 0 4px;
  font-size: var(--fs-lg);
  font-weight: 700;
  color: var(--doubao-foreground);
}
.oqm__receipt-total-num {
  color: var(--doubao-destructive);
  font-size: var(--fs-xl);
  font-variant-numeric: tabular-nums;
}

/* 小票底部 */
.oqm__receipt-foot {
  margin-top: 12px;
  text-align: center;
  font-size: var(--fs-xs);
  color: var(--doubao-muted-foreground);
  letter-spacing: 1px;
}

/* ============ 响应式 ============ */
@media (max-width: 768px) {
  .oqm__panel { width: 96vw; height: 90vh; }
  .oqm__filters { gap: 10px; padding: 12px 14px; }
  .oqm__field--search { min-width: 100%; }
  .oqm__list-head { display: none; }
  .oqm__row {
    grid-template-columns: 1fr 1fr;
    gap: 6px;
    padding: 12px 8px;
  }
}
</style>
