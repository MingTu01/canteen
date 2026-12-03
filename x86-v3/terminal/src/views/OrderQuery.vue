<script setup lang="ts">
/**
 * 订单查询页(日期分页 + 方格展示)
 *
 * 交互:左侧日期栏点选某天 → 右侧只展示当天三餐(早/午/晚三行 × 4 列方格)。
 * 一天固定三行,行高均分,天然一屏,页面内不再有任何纵向滚动。
 *
 * 日期栏规则(2026-09-26,老大明确):
 *   1) 最上面一项永远是「今天」——即使今天没订餐,也保留一项,
 *      右侧显示「今天没有订餐」(区分「今天没订」与「今天被漏了」)。
 *   2) 今天之后、确实有订单的日期跟在后面。
 *   3) 过去的日子默认隐藏,不占列表位置。
 *   4) 想翻任意日子(含过去)→ 用日期栏顶部的日历选取器挑,挑中即钉进列表。
 *   这样列表通常只有 1–8 项,不需要滚动。
 *
 * 相比旧实现(2026-09-26 改造):
 *   1) 删除「全窗口堆叠 + 滚动」与随之而来的 IntersectionObserver 滚动高亮、
 *      sticky 日期指示器、分批加载(earliestShownDate)。
 *      滚动既然不存在,这些机制就失去意义;其中为滚动写的 content-visibility
 *      适配在内核(Chrome 83)下从未生效过。
 *   2) 订单卡片从「卡片 + 竖向菜品行」改成「餐别行 + 4 列方格」(见 OrderCard.vue),
 *      这是滚动条消失的直接原因。
 *   3) 页面被 App.vue 的 KeepAlive 缓存,重新进入时数据刷新走 onActivated
 *      (见下方 ensureLoaded 的说明)。
 *
 * items fallback:
 *   后端 getOrdersByEmployee 可能未填充 items(旧版容器),对 items 为空的订单
 *   批量调用 GET /order/{id} 补充菜品明细(getOrderDetail 返回 {order, items})。
 */
import { ref, computed, onMounted, onActivated, watch } from 'vue'
import { useRouter } from 'vue-router'
import api, { loadConfig as loadTerminalConfig } from '@/api'
import { orderStore, resetOrderFlow } from '@/store/order'
import { useIdleTimer } from '@/composables/useIdleTimer'
import { useOrderConfig } from '@/composables/useOrderConfig'
import { toDateKey, shortDate, dateRelLabel, relativeLabel } from '@/utils'
import { serverDate, serverNowRef } from '@/utils/serverTime'
import { menuInvalidated } from '@/utils/cache'
import TopBar from '@/components/TopBar.vue'
import DateSidebar from '@/components/DateSidebar.vue'
import DatePicker from '@/components/DatePicker.vue'
import OrderCard from '@/components/OrderCard.vue'
import Modal from '@/components/Modal.vue'

const router = useRouter()

/**
 * 今天(以服务器时间为准,防止改本机时间)。
 * 响应式:由 startServerTimeTick 每分钟刷新。终端 7x24 常驻,
 * 若用一次性快照,跨天后整个日期窗口都会错位。
 */
const today = computed(() => toDateKey(new Date(serverNowRef.value)))

/** 当前选中日期 —— 日期分页的唯一状态,点击左侧栏即切换 */
const selectedDate = ref<string>(today.value)

/**
 * 通过「日历选取器」显式选中的日期。
 *
 * ★ 2026-09-26(老大反馈「最上面应该是今天、旧日期隐藏、要能翻任意日子」):
 *   日期栏默认只列「今天 + 未来有订单的日期」——过去的日子一律不占列表位置,
 *   否则 17 天全列必然滚动,而其中大部分是空的。
 *   用户想看这些日子(比如翻某天吃了什么),用日历选取器挑,
 *   挑中的日期钉进列表,同时也成为当前选中日。
 */
const pinnedDates = ref<string[]>([])

const orders = ref<any[]>([])
const canceling = ref<number | null>(null)
const loading = ref(false)

useIdleTimer(() => {
  resetOrderFlow()
  router.replace('/order')
})

/** 有效订单(待用餐 status=1 + 已用餐 status=2,排除已取消 status=3) */
const activeOrders = computed(() =>
  orders.value.filter((o) => o.status === 1 || o.status === 2),
)

/** 有订单的日期集合 */
const availableSet = computed(() => {
  const s = new Set<string>()
  for (const o of activeOrders.value) {
    if (o.date) s.add(o.date)
  }
  return s
})

/**
 * 左侧日期栏列表。
 *
 * 组成(升序,今天固定排第一):
 *   1) 今天 —— 永远在,哪怕当天没订餐(右侧显示「今天没有订餐」)
 *   2) 今天之后、确实有订单的日期
 *   3) 用户通过日历选取器钉进来的日期
 *
 * ★ 2026-09-26 改版(老大:最上面应该是今天、旧日期隐藏、日历选才显示):
 *   此前列出窗口内全部 17 天,列表必然要滚动,而其中大半是空日子。
 *   现在不列的部分 = 过去的日子 + 未来没订餐的日子,需要时用日历挑选。
 */
const sidebarDates = computed(() => {
  const set = new Set<string>()
  set.add(today.value)
  for (const d of availableSet.value) {
    if (d > today.value) set.add(d)
  }
  for (const d of pinnedDates.value) set.add(d)
  const rest = Array.from(set)
    .filter((d) => d !== today.value)
    .sort()
  return [today.value, ...rest]
})

/** 日历选取器选中某天:钉进日期栏 + 立即切换过去 */
const onPickDate = (d: string) => {
  if (!d) return
  if (!pinnedDates.value.includes(d)) {
    pinnedDates.value = [...pinnedDates.value, d].sort()
  }
  selectedDate.value = d
}

/** 空态标题:今天/明天用相对说法,其余用「X月X日」 */
const emptyTitle = computed(() => {
  const d = selectedDate.value
  const rel = relativeLabel(d)
  if (d === today.value || rel === '今天') return '今天没有订餐'
  return rel ? `${rel}没有订餐` : `${shortDate(d)} 没有订餐`
})

/** 各日期已订餐的餐别(左侧栏圆点提示) */
const mealTypesMap = computed(() => {
  const m: Record<string, number[]> = {}
  for (const o of activeOrders.value) {
    if (!o.date) continue
    if (!m[o.date]) m[o.date] = []
    if (!m[o.date].includes(o.mealType)) m[o.date].push(o.mealType)
  }
  for (const k in m) m[k].sort((a, b) => a - b)
  return m
})

const mealTypesFor = (date: string) => mealTypesMap.value[date] || []

/**
 * 订单查表:`${date}|${mealType}` -> order。
 * 建表而非每次线性 find —— 模板里每张卡要查 3 次(order/canceling/cancellable),
 * 一天 3 张卡即 9 次;建表后 O(1),且只在 orders 变化时重建一次。
 */
const orderMap = computed(() => {
  const m: Record<string, any> = {}
  for (const o of activeOrders.value) {
    if (!o.date) continue
    m[`${o.date}|${Number(o.mealType)}`] = o
  }
  return m
})

const orderFor = (date: string, mealType: number) => orderMap.value[`${date}|${mealType}`]

const mealTypes = [1, 2, 3]

/** 订餐截止配置:驱动取消按钮可见性(过截止时间的订单隐藏取消按钮) */
const { loadConfig, isCancellableByDeadline } = useOrderConfig()

const orderCancellable = (order: any) => {
  if (!order?.date) return true
  return isCancellableByDeadline(order.date, serverDate())
}

const fetchOrders = async () => {
  loading.value = true
  try {
    const resp = await api.get(`/order/employee/${orderStore.employee?.id}`)
    if (resp.data.code === 200) {
      orders.value = resp.data.data || []
      await fillMissingItems()
    }
  } catch {
    orders.value = []
  } finally {
    loading.value = false
  }
}

/**
 * items fallback:对 items 为空的订单批量补充菜品明细,限制 5 并发。
 * getOrderDetail 返回 {order, items},items 为菜品列表。
 */
const fillMissingItems = async () => {
  const needFill = orders.value.filter(
    (o) => (!o.items || o.items.length === 0) && o.id,
  )
  if (needFill.length === 0) return
  const concurrency = 5
  const queue = [...needFill]
  const workers = Array.from({ length: Math.min(concurrency, queue.length) }, async () => {
    while (queue.length) {
      const o = queue.shift()
      if (!o) break
      try {
        const resp = await api.get(`/order/${o.id}`)
        const data = resp.data?.data
        if (data && data.items) {
          o.items = data.items
        }
      } catch {
        /* 单个订单详情获取失败不影响整体 */
      }
    }
  })
  await Promise.all(workers)
}

/* ============ 取消订餐:Modal 二次确认 + 错误提示 ============ */
const cancelTarget = ref<any | null>(null)
const showCancelModal = ref(false)
const showErrorModal = ref(false)
const errorMsg = ref('')

const onCancelClick = (order: any) => {
  cancelTarget.value = order
  showCancelModal.value = true
}

const confirmCancel = async () => {
  const order = cancelTarget.value
  if (!order) return
  showCancelModal.value = false
  canceling.value = order.id
  try {
    await api.put(`/order/${order.id}/cancel`)
    await fetchOrders()
  } catch (e: any) {
    errorMsg.value = e?.response?.data?.message || '取消失败,请稍后重试'
    showErrorModal.value = true
  } finally {
    canceling.value = null
    cancelTarget.value = null
  }
}

/* ============ 数据加载(KeepAlive 适配) ============ */

/** 当前已加载数据所属的员工 id,用于识别"换人刷卡后缓存串数据" */
let lastEmployeeId: number | null = null
/** onActivated 首次触发紧跟 onMounted,跳过以免重复请求 */
let activatedOnce = false

/**
 * 加载 / 刷新页面数据。
 *
 * 为什么入口同时挂在 onMounted 与 onActivated:
 *   页面被 KeepAlive 缓存后,再次进入不触发 onMounted。若只写 onMounted,
 *   第二次进来拿到的还是上次的订单(刚下单/刚取消都看不到)。
 *
 * 为什么要比对员工 id:
 *   终端是共用设备,员工 A 查完回待机、员工 B 刷卡进来时,KeepAlive 里
 *   残留的仍是 A 的 orders。不重置就会把别人的订单显示给 B(串数据)。
 */
const ensureLoaded = async () => {
  const emp = orderStore.employee
  if (!emp) {
    router.replace('/order')
    return
  }
  if (lastEmployeeId !== emp.id) {
    // 换人或首次进入:订单整页重置,并按门店重新加载订餐截止配置
    lastEmployeeId = emp.id
    orders.value = []
    await loadConfig(loadTerminalConfig()?.storeId ?? null)
  }
  // ★ 2026-09-26 老大反馈「每次进订单查询页都该停在今天,现在停在上次点的那页;
  //    从日历挑过的日期(如 9月2号)回来/重新刷卡后也不该还在」。
  //   此前同一员工重新进入走的是「只刷新订单、保留已选日期」分支 ⇒ 日期残留。
  //   现在改为:不管换不换人,每次进入都收回今天并清空日历钉进来的日期。
  //   页内点日期不受影响(不触发 onActivated,不会被重置)。
  selectedDate.value = today.value
  pinnedDates.value = []
  await fetchOrders()
}

onMounted(() => {
  void ensureLoaded()
})

onActivated(() => {
  // KeepAlive 首次激活紧跟 onMounted(onMounted 已加载),跳过以免重复请求
  if (!activatedOnce) {
    activatedOnce = true
    return
  }
  void ensureLoaded()
})

/** 跨天时把选中日期顺移到新的今天(终端常驻,不能停在昨天) */
watch(today, (t, prev) => {
  if (selectedDate.value === prev) selectedDate.value = t
})

/**
 * 监听 SSE 菜单失效事件:菜单变更时重新加载订单数据
 * (cache.ts 触发 menuInvalidated ref)。
 */
watch(menuInvalidated, (v) => {
  if (!v || !v.date) return
  const storeId = orderStore.employee?.storeId
  if (v.storeId !== storeId) return // 仅本门店事件
  void fetchOrders()
})
</script>

<template>
  <main class="query">
    <TopBar title="订单查询" @back="router.push('/order/menu')" />

    <!-- 左右布局:左侧日期栏 + 右侧当天三餐方格 -->
    <div class="query__body">
      <DateSidebar
        :dates="sidebarDates"
        :selected-date="selectedDate"
        :meal-types-for-date="mealTypesFor"
        @select="selectedDate = $event"
      >
        <!-- 头部换成日历选取器:可挑任意日期(含过去的日子),挑中即钉进左侧列表 -->
        <template #header>
          <div class="query__picker">
            <DatePicker
              :selected-date="selectedDate"
              :available-set="availableSet"
              unrestricted
              @select="onPickDate"
            />
          </div>
        </template>
      </DateSidebar>

      <section class="query__day">
        <!-- 当天日期标题胶囊 -->
        <header class="query__day-head">
          <span class="query__day-num">{{ shortDate(selectedDate) }}</span>
          <span class="query__day-rel">{{ dateRelLabel(selectedDate) }}</span>
        </header>

        <div class="query__content no-scrollbar">
          <!-- 加载中 -->
          <div v-if="loading" class="query__hint">
            <div class="query__spinner spinner"></div>
            <span>加载订单中...</span>
          </div>

          <!-- 该日无订单(今天没订餐时也走这里,文案随之变成「今天没有订餐」) -->
          <div v-else-if="!availableSet.has(selectedDate)" class="query__hint">
            <div class="query__hint-icon">📭</div>
            <div class="query__hint-title">{{ emptyTitle }}</div>
            <div class="query__hint-sub">可用左上角日历选择其它日期</div>
          </div>

          <!-- 三餐方格:早/午/晚三行,行高均分,一屏放下不再滚动 -->
          <div v-else class="query__meals">
            <OrderCard
              v-for="t in mealTypes"
              :key="t"
              :meal-type="t"
              :order="orderFor(selectedDate, t) || null"
              :canceling="canceling === orderFor(selectedDate, t)?.id"
              :cancellable="orderCancellable(orderFor(selectedDate, t))"
              @cancel="onCancelClick"
            />
          </div>
        </div>
      </section>
    </div>

    <!-- 取消订餐二次确认 -->
    <Modal
      v-model="showCancelModal"
      title="确认取消订餐?"
      message="取消后无法恢复,余额将原路退回。"
      variant="danger"
      confirm-text="确认取消"
      cancel-text="再想想"
      @confirm="confirmCancel"
    />

    <!-- 取消失败错误提示 -->
    <!--
      ★ 必须显式绑定 @confirm / @cancel:
      Modal 的确认按钮只 emit('confirm'),不自己关闭 —— 不绑就点不动,
      而这里又设了 cancel-text='' 且默认不显示取消态,用户只剩右上角 X 能出。
    -->
    <Modal
      v-model="showErrorModal"
      title="取消失败"
      :message="errorMsg"
      variant="warning"
      :cancel-text="''"
      confirm-text="知道了"
      @confirm="showErrorModal = false"
      @cancel="showErrorModal = false"
    />
  </main>
</template>

<style scoped>
.query {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
  /* 内容页:不显示品牌背景,用不透明白色遮住全局背景 */
  background: var(--doubao-background);
}

/*
 * 左右两栏。用 Grid 而非 flex:内核是 Chrome 83,flexbox 的 gap 不支持,
 * 而这里需要明确的分栏边界与间距控制。
 *
 * ★ 2026-09-26:日期栏列宽改为 clamp 自适应(88–130px)。此前写死 130px,
 *   而 DateSidebar 组件内部又写死了一次 130px,窄屏下两处不一致会互相压叠。
 *   现在两边都不写死尺寸,宽度只由这一行决定。
 */
.query__body {
  flex: 1;
  display: grid;
  grid-template-columns: clamp(88px, 9vw, 130px) minmax(0, 1fr);
  min-height: 0;
  overflow: hidden;
}

/* 日期栏头部的日历选取器:压扁成 sidebar 尺寸(原始样式是给独立区块用的) */
.query__picker {
  min-width: 0;
}
.query__picker :deep(.date-picker__trigger) {
  padding: 8px 4px;
  gap: 3px;
  border: none;
  background: transparent;
}
.query__picker :deep(.date-picker__trigger svg) {
  width: 20px;
  height: 20px;
}
.query__picker :deep(.date-picker__trigger-md) {
  font-size: var(--fs-sm);
}
.query__picker :deep(.date-picker__trigger-rel) {
  font-size: var(--fs-xs);
}

/* 右侧:标题行自适应 + 内容区占满剩余高度 */
.query__day {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  min-width: 0;
  min-height: 0;
}

.query__day-head {
  display: flex;
  justify-content: center;
  align-items: center;
  padding: 16px 0 4px;
}
.query__day-num,
.query__day-rel {
  display: inline-flex;
  align-items: center;
  padding: 8px 18px;
  font-size: var(--fs-lg);
  font-weight: 700;
  border-radius: 999px;
}
.query__day-num {
  color: var(--doubao-secondary-foreground);
  background: var(--doubao-card);
  border: 1px solid var(--doubao-border);
  border-top-right-radius: 0;
  border-bottom-right-radius: 0;
  border-right: none;
}
.query__day-rel {
  color: var(--doubao-primary);
  background: rgba(0, 101, 253, 0.08);
  border: 1px solid rgba(0, 101, 253, 0.2);
  border-top-left-radius: 0;
  border-bottom-left-radius: 0;
}

/*
 * 内容区:不再滚动。
 * ★ 2026-09-26(老大:订单页菜品改方格,现在会出现滚动条):
 *   原实现是「卡片 + 竖向菜品行」,三张卡叠加必然超出一屏 ⇒ 天生带滚动条。
 *   改成 3 行 × 4 列方格后,早/午/晚三行正好铺满一屏,overflow 改 hidden。
 *   菜品多得离谱时由 .order-meal__grid 内部滚动兜底(见 OrderCard.vue)。
 */
.query__content {
  display: grid;
  grid-template-rows: minmax(0, 1fr);
  min-height: 0;
  overflow: hidden;
  padding: 0 20px 16px;
}

/* 三餐方格:三行等高撑满,与选菜页 .select__meals 同构 */
.query__meals {
  display: grid;
  grid-template-rows: repeat(3, minmax(0, 1fr));
  gap: 12px;
  min-height: 0;
  min-width: 0;
}

/* 加载中 / 空态:用 Grid 而非 flex(flex gap 在内核下不生效) */
.query__hint {
  display: grid;
  justify-items: center;
  align-content: center;
  gap: 12px;
  color: var(--doubao-muted-foreground);
  font-size: var(--fs-base);
}
.query__hint-icon {
  font-size: 56px;
}
.query__hint-title {
  font-size: var(--fs-lg);
  font-weight: 700;
  color: var(--doubao-foreground);
}
.query__hint-sub {
  font-size: var(--fs-sm);
}
.query__spinner {
  width: 40px;
  height: 40px;
  border: 4px solid var(--doubao-border);
  border-top-color: var(--doubao-primary);
  border-radius: 50%;
}
</style>
