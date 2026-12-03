<script setup lang="ts">
/**
 * 订餐餐别区块(订单查询页用)—— 一天一行,行内 4 列方形菜品格
 *
 * 结构(与选菜页 MealSection 同构,视觉语言统一):
 *   [餐别胶囊][状态标签]  ............  [N道·¥X][取消订餐]   标题行(右组贴行尾)
 *   [ 格 ][ 格 ][ 格 ][ 格 ]                                4 列菜品方格
 *
 * ★ 2026-09-26 改版(老大反馈「订单页菜品也改方格,现在会出现滚动条」):
 *   原实现是「卡片 + 竖向菜品行列表」:一天最多 3 张卡,每张卡里菜品一行一条,
 *   单卡高度随菜量线性增长,三张卡叠加必然超出一屏 ⇒ 天生带纵向滚动条。
 *   改成与选菜页一致的「3 行 × 4 列方格」后,早/午/晚三行正好铺满一屏,
 *   格子宽度由 4 列均分、高度由 3 行均分,滚动条自然消失。
 *
 * 三态:
 *   - 待用餐(status=1):餐别色标题条 + 菜品方格 + 取消按钮
 *   - 已用餐(status=2):浅灰底 + 「已用餐」标签 + 菜品方格(无取消按钮)
 *   - 未订餐(order=null):灰色胶囊 + 占位方格(保持行高,三行位置不跳动)
 *
 * 餐别配色对齐 H5 useMealConfig(早橙/午绿/晚紫)。
 * 后端返回订单菜品在 order.items 字段(批量查询填充)。
 *
 * ★ 间距一律用 Grid gap:线上内核 QtWebEngine 5.15 / Chrome 83,
 *   flexbox 的 gap 要到 Chrome 84 才支持,写在 flex 容器里等于没写。
 */
import { computed } from 'vue'
import { formatMoney } from '@/composables/useFormat'
import { mealTypeLabel } from '@/utils'
import { useMealConfig } from '@/composables/useMealConfig'
import { CheckCircle2 } from 'lucide-vue-next'

interface OrderItem {
  dishName: string
  price: number | string
  quantity?: number
}
interface Order {
  id: number
  mealType: number
  status?: number
  totalAmount?: number | string
  /** 后端返回的菜品列表(字段名 items) */
  items?: OrderItem[]
}

const props = withDefaults(defineProps<{
  mealType: number
  /** 订单数据,null 时渲染"未订餐"态 */
  order?: Order | null
  /** 是否正在取消该订单(禁用按钮) */
  canceling?: boolean
  /** 是否允许取消(由订餐截止配置驱动;过期订单隐藏取消按钮) */
  cancellable?: boolean
}>(), {
  cancellable: true,
})

const emit = defineEmits<{ (e: 'cancel', order: Order): void }>()

const { mealPillStyle, mealIconColor, mealIconMap } = useMealConfig()

const mealName = computed(() => mealTypeLabel(props.mealType))

/** 后端返回的菜品列表(字段名 items) */
const orderItems = computed<OrderItem[]>(() => props.order?.items ?? [])

/** 总份数(数量求和,一个菜点 2 份算 2) */
const itemCount = computed(() =>
  orderItems.value.reduce((s, it) => s + Number(it.quantity || 1), 0),
)

const lineTotal = (it: OrderItem) => Number(it.price) * Number(it.quantity || 1)
const orderTotal = computed(() => {
  if (props.order?.totalAmount != null) return Number(props.order.totalAmount)
  return orderItems.value.reduce((s, it) => s + lineTotal(it), 0)
})

/** 单份数量(>1 时格子上显示 ×N) */
const qtyOf = (it: OrderItem) => Number(it.quantity || 1)

/** 是否已用餐(status=2),已用餐不显示取消按钮 */
const isCompleted = computed(() => Number(props.order?.status) === 2)
</script>

<template>
  <!-- 已订餐(status=1 待用餐 / status=2 已用餐) -->
  <section
    v-if="order"
    class="order-meal"
    :class="isCompleted ? 'order-meal--completed' : 'order-meal--active'"
  >
    <!-- 标题行:左侧=餐别胶囊(+已用餐标签),右侧=「N道·¥X」+ 取消按钮 -->
    <header class="order-meal__head">
      <div class="order-meal__meta">
        <span class="order-meal__pill" :style="mealPillStyle(mealType)">
          <component
            :is="mealIconMap[mealType]"
            :size="18"
            :stroke-width="2.5"
            :color="mealIconColor(mealType)"
          />
          <span class="order-meal__name">{{ mealName }}</span>
        </span>

        <span v-if="isCompleted" class="order-meal__status order-meal__status--done">
          <CheckCircle2 :size="13" stroke-width="2.5" />
          已用餐
        </span>
      </div>

      <div class="order-meal__right">
        <span class="order-meal__sub">{{ itemCount }}道 · ¥{{ formatMoney(orderTotal) }}</span>

        <!-- 取消按钮(仅待用餐且在取消截止时间内显示) -->
        <button
          v-if="!isCompleted && cancellable"
          class="order-meal__cancel btn-press"
          :disabled="canceling"
          @click="emit('cancel', order as Order)"
        >
          {{ canceling ? '取消中...' : '取消订餐' }}
        </button>
      </div>
    </header>

    <!-- 菜品方格:4 列(不足 4 道右侧留空;超出则网格内滚动兜底,整页不滚) -->
    <div class="order-meal__grid no-scrollbar">
      <div v-for="(it, idx) in orderItems" :key="idx" class="odish">
        <span class="odish__name">{{ it.dishName }}</span>
        <div class="odish__bottom">
          <span class="odish__price">¥{{ formatMoney(lineTotal(it)) }}</span>
          <span v-if="qtyOf(it) > 1" class="odish__qty">×{{ qtyOf(it) }}</span>
        </div>
      </div>

      <!-- 菜品明细为空(后端未填充且补拉失败) -->
      <div v-if="orderItems.length === 0" class="order-meal__empty">菜品明细待同步</div>
    </div>
  </section>

  <!-- 未订餐:占位行,保持三行位置固定不跳动 -->
  <section v-else class="order-meal order-meal--empty">
    <header class="order-meal__head">
      <div class="order-meal__meta">
        <span class="order-meal__pill order-meal__pill--muted">
          <component
            :is="mealIconMap[mealType]"
            :size="18"
            :stroke-width="2"
          />
          <span class="order-meal__name order-meal__name--muted">{{ mealName }}</span>
        </span>
      </div>
      <div class="order-meal__right">
        <span class="order-meal__sub order-meal__sub--muted">未订餐</span>
      </div>
    </header>

    <div class="order-meal__grid no-scrollbar">
      <div class="order-meal__empty">未订餐</div>
    </div>
  </section>
</template>

<style scoped>
/*
 * 区块 = 标题行(自适应) + 方格区(占满剩余)。
 * 作为父级 3 行网格的子项,min-height:0 是必须的,
 * 否则内容会顶开父级的 1fr 分配,把整页撑出滚动条。
 */
.order-meal {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  gap: 8px;
  min-height: 0;
  min-width: 0;
}
/* 已用餐:整块降透明度表示"已过去" */
.order-meal--completed {
  opacity: 0.82;
}
.order-meal--empty {
  opacity: 0.72;
}

/* ============ 标题行 ============ */
/*
 * 两列:左 = 餐别胶囊组(占满剩余),右 = 「N道·¥X」+ 取消按钮(靠最右)。
 * 全程用 grid 而非 flex —— 内核 Chrome 83 下 flex gap 不生效。
 *
 * ★ 2026-09-26 老大反馈「X道/多少钱/取消按钮 这几个放在最右边」:
 *   原实现是单行 `grid-auto-flow: column; justify-content: start`,
 *   外面靠 `.order-meal__cancel { margin-left: auto }` 想把它推右 —— 无效。
 *   自动流列的列宽由内容决定(轨道宽度 = 内容宽 + 外边距),auto 外边距
 *   在该轨道内没有可分配空间,恒等于 0,按钮就紧跟在数字后面。
 *   改成「1fr + auto」两列后,右侧那组才真正贴到行尾。
 */
.order-meal__head {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
/* 左组:胶囊 + 状态标签,靠左排列 */
.order-meal__meta {
  display: inline-grid;
  grid-auto-flow: column;
  justify-content: start;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
/* 右组:统计 + 取消按钮,贴行尾 */
.order-meal__right {
  display: inline-grid;
  grid-auto-flow: column;
  align-items: center;
  gap: 12px;
  justify-self: end;
  white-space: nowrap;
}
.order-meal__pill {
  display: inline-grid;
  grid-auto-flow: column;
  align-items: center;
  gap: 8px;
  padding: 5px 14px;
  border-radius: 999px;
  border: 1px solid;
  white-space: nowrap;
}
.order-meal__pill--muted {
  background: var(--doubao-muted);
  border-color: var(--doubao-border);
  color: var(--doubao-muted-foreground);
}
.order-meal__name {
  font-size: var(--fs-base);
  font-weight: 700;
}
.order-meal__name--muted {
  color: var(--doubao-muted-foreground);
  font-weight: 400;
}
.order-meal__sub {
  font-size: var(--fs-sm);
  color: var(--doubao-muted-foreground);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.order-meal__sub--muted {
  color: var(--doubao-muted-foreground);
}

/* 已用餐标签 */
.order-meal__status {
  display: inline-grid;
  grid-auto-flow: column;
  align-items: center;
  gap: 4px;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: var(--fs-xs);
  font-weight: 700;
  white-space: nowrap;
}
.order-meal__status--done {
  background: var(--doubao-success, #07c160);
  color: #fff;
}

/* 取消按钮:靠最右 —— 由父级 `.order-meal__right` 的 justify-self:end 负责 */
.order-meal__cancel {
  height: 38px;
  padding: 0 18px;
  border-radius: var(--doubao-radius-sm);
  background: transparent;
  border: 1.5px solid var(--doubao-destructive);
  color: var(--doubao-destructive);
  font-size: var(--fs-sm);
  font-weight: 700;
  font-family: inherit;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.15s ease;
}
.order-meal__cancel:active {
  background: rgba(239, 68, 68, 0.06);
}
.order-meal__cancel:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* ============ 菜品方格 ============ */
.order-meal__grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  grid-auto-rows: minmax(0, 1fr);
  gap: 12px;
  min-height: 0;
  min-width: 0;
  /* 菜品超过 4 道时网格内部滚动兜底(业务上一餐 2–4 道,正常不出现) */
  overflow-y: auto;
}
/* 空态占位:跨满整行,撑住行高避免三行跳动 */
.order-meal__empty {
  grid-column: 1 / -1;
  display: grid;
  align-content: center;
  justify-items: center;
  border: 1px dashed var(--doubao-border);
  border-radius: var(--doubao-radius);
  color: var(--doubao-muted-foreground);
  font-size: var(--fs-sm);
}

/* 单个菜品格:上菜名 / 下金额,与选菜页菜格同构 */
.odish {
  display: grid;
  grid-template-rows: minmax(0, 1fr) auto;
  gap: 6px;
  padding: 12px 14px;
  background: var(--doubao-card);
  border: 1px solid var(--doubao-border);
  border-radius: var(--doubao-radius);
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
.odish__name {
  font-size: clamp(17px, 1.5vw, 22px);
  font-weight: 700;
  line-height: 1.25;
  color: var(--doubao-foreground);
  /* 最多 3 行,超出省略号 */
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-all;
  min-width: 0;
}
.odish__bottom {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
  align-items: center;
  min-width: 0;
}
.odish__price {
  font-size: clamp(16px, 1.4vw, 20px);
  font-weight: 700;
  color: var(--doubao-primary);
  font-variant-numeric: tabular-nums;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* 数量角标(点了 2 份以上才出现) */
.odish__qty {
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--doubao-muted);
  color: var(--doubao-secondary-foreground);
  font-size: var(--fs-sm);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
</style>
