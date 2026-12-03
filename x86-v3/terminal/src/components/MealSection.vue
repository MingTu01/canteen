<script setup lang="ts">
/**
 * 餐别区块(选菜页用)—— 一天一行,行内 4 列方形菜品格
 *
 * 结构(日期分页版):
 *   [餐别胶囊标题]                早橙 / 午绿 / 晚紫;锁定态附「已订餐」
 *   [ 格 ][ 格 ][ 格 ][ 格 ]      4 列网格,每格一道菜;不足 4 道时右侧留空
 *
 * 为什么从「单列横条」改成「4 列网格」:
 *   单列横条下,一餐 4 道菜就是 4 个全宽横条(每个约 90px 高),一天 3 餐
 *   = 12 条 ≈ 1100px,一屏放不下,才需要整页上下滚动 —— 而滚动正是用户
 *   抱怨的体感问题来源。改成 4 列网格后,三行(早/午/晚)正好铺满一屏。
 *
 * 交互沿用原设计(对齐 H5,不改变用户习惯):
 *   整格点击 —— 数量 0 时 +1,数量 > 0 时 -1;另有 + / - 按钮精调。
 *   已订餐别(locked)整块不可操作,已订菜品显示固定数量。
 *
 * ★ 间距一律用 Grid gap:线上内核是 QtWebEngine 5.15 / Chrome 83,
 *   flexbox 的 gap 要到 Chrome 84 才支持,写在 flex 容器里等于没写。
 */
import { useMealConfig } from '@/composables/useMealConfig'
import { formatMoney } from '@/composables/useFormat'
import { dishQuantity } from '@/store/order'
import { Plus, Minus, Lock } from 'lucide-vue-next'
import ChiliIcon from '@/components/ChiliIcon.vue'

interface MenuItem {
  dishId: number
  dishName: string
  price: number | string
  category?: string
  /** 辣度: 0-不辣, 1-微辣, 2-中辣, 3-重辣 */
  spiceLevel?: number
}

const props = defineProps<{
  mealType: number
  /** 本区块所属日期(yyyy-MM-dd),用于查购物车数量 */
  date: string
  items: MenuItem[]
  /** 该餐别是否已订餐(整块锁定,不可再加菜,已订菜品框出) */
  locked?: boolean
  /** 该餐别下已订餐的菜品映射:dishId -> quantity(用于框出"已订"菜品并显示固定数量) */
  orderedItems?: Map<number, number>
}>()

/**
 * 事件载荷带上 date + mealType,让父组件的监听器可以是具名函数:
 * 内联箭头 `@inc="(item) => onInc(item, mealType, d)"` 每次父组件重渲染
 * 都是新函数对象,而组件监听器本质是子组件 props ⇒ 子组件被判为 props
 * 变化而整块重刷。载荷带上上下文后父组件直接 `@inc="onInc"`,引用恒定。
 */
const emit = defineEmits<{
  (e: 'inc', payload: { item: MenuItem; date: string; mealType: number }): void
  (e: 'dec', payload: { item: MenuItem; date: string; mealType: number }): void
}>()

/** 统一发事件:自动补齐本区块的 date / mealType */
const fire = (type: 'inc' | 'dec', item: MenuItem) => {
  const payload = { item, date: props.date, mealType: props.mealType }
  if (type === 'inc') emit('inc', payload)
  else emit('dec', payload)
}

const { mealPillStyle, mealIconColor, mealIconMap } = useMealConfig()

/** 该菜品在本日期 + 本餐别下的购物车数量(>0 视为已选) */
const qty = (dishId: number) => dishQuantity(dishId, props.date, props.mealType)

const mealName = (t: number) =>
  ({ 1: '早餐', 2: '午餐', 3: '晚餐' } as Record<number, string>)[t] || '未知'

/** 菜品是否已订餐(锁定状态下,在 orderedItems 中) */
const isOrdered = (dishId: number) =>
  props.locked && props.orderedItems?.has(dishId) === true

/** 已订菜品的固定数量(从 orderedItems 取) */
const orderedQty = (dishId: number) => props.orderedItems?.get(dishId) ?? 0

/** 辣度(0-3),未配置视为不辣 */
const spiceOf = (item: MenuItem) => item.spiceLevel ?? 0

/**
 * 点击菜品格子(对齐 H5 交互):
 * - 数量为 0 时:+1(首次选择)
 * - 数量 > 0 时:-1(再次点击减一份)
 * - 加数量点 + 按钮,避免误操作
 * - 锁定/已订状态不响应
 */
const onClick = (item: MenuItem) => {
  if (props.locked) return
  if (qty(item.dishId) === 0) {
    fire('inc', item)
  } else {
    fire('dec', item)
  }
}
</script>

<template>
  <section class="meal-section" :class="{ 'meal-section--locked': locked }">
    <!-- 餐别胶囊标题 -->
    <div class="meal-section__pill">
      <component
        :is="mealIconMap[mealType]"
        :size="18"
        :stroke-width="2.5"
        :color="mealIconColor(mealType)"
      />
      <span class="meal-section__name" :style="mealPillStyle(mealType)">
        {{ mealName(mealType) }}
      </span>
      <span v-if="locked" class="meal-section__locked-tag">
        <Lock :size="12" stroke-width="2.5" />
        已订餐
      </span>
    </div>

    <!-- 菜品网格:4 列方形格 -->
    <div class="meal-section__grid no-scrollbar">
      <!-- 该餐无菜单(后端未配置) -->
      <div v-if="items.length === 0" class="meal-section__empty">当日暂无可订菜品</div>

      <div
        v-for="item in items"
        v-else
        :key="item.dishId"
        class="dish"
        :class="{
          'dish--selected': qty(item.dishId) > 0,
          'dish--ordered': isOrdered(item.dishId),
          'dish--locked': locked,
        }"
        @click="onClick(item)"
      >
        <!-- 上:菜名(左) + 辣度角标(右) -->
        <div class="dish__top">
          <span class="dish__name">{{ item.dishName }}</span>
          <div v-if="spiceOf(item) > 0" class="dish__spice-badge">
            <span class="dish__spice-label">辣</span>
            <ChiliIcon v-for="n in spiceOf(item)" :key="n" :size="12" />
          </div>
        </div>

        <!-- 下:价格(左) + 操作区(右) -->
        <div class="dish__bottom">
          <span class="dish__price">¥{{ formatMoney(item.price) }}</span>

          <!-- 已订菜品:显示固定数量(像购物车那样框出,不可调) -->
          <div v-if="isOrdered(item.dishId)" class="dish__ordered-qty">
            <span class="dish__ordered-num">×{{ orderedQty(item.dishId) }}</span>
            <span class="dish__ordered-label">已订</span>
          </div>
          <!-- 未锁定时:数量调整 -->
          <div v-else-if="!locked" class="dish__action" @click.stop>
            <template v-if="qty(item.dishId) > 0">
              <button
                type="button"
                class="dish__step-btn dish__step-btn--dec"
                aria-label="减少"
                @click.stop="fire('dec', item)"
              >
                <Minus :size="20" stroke-width="2.5" />
              </button>
              <span class="dish__step-num">{{ qty(item.dishId) }}</span>
              <button
                type="button"
                class="dish__step-btn dish__step-btn--inc"
                aria-label="增加"
                @click.stop="fire('inc', item)"
              >
                <Plus :size="20" stroke-width="2.5" />
              </button>
            </template>
            <!-- 数量为 0:整格可点 +1,这里放一个 + 号作为视觉提示 -->
            <button
              v-else
              type="button"
              class="dish__add-btn"
              aria-label="加入购物车"
              @click.stop="fire('inc', item)"
            >
              <Plus :size="22" stroke-width="2.5" />
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
/*
 * 区块 = 标题行(自适应) + 网格(占满剩余)。作为父级 3 行网格的子项,
 * min-height:0 是必须的,否则内容会顶开父级的 1fr 分配。
 */
.meal-section {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  gap: 8px;
  min-height: 0;
}
.meal-section--locked {
  opacity: 0.92;
}
/* 图标 · 名称 · 已订标签 横向一排:用 grid 而非 flex —— 内核 Chrome 83 下 flex gap 不生效 */
.meal-section__pill {
  display: grid;
  grid-auto-flow: column;
  justify-content: start;
  align-items: center;
  gap: 8px;
}
.meal-section__name {
  font-size: var(--fs-base);
  font-weight: 700;
  padding: 2px 12px;
  border-radius: 999px;
  border: 1px solid;
}
.meal-section__locked-tag {
  display: inline-grid;
  grid-auto-flow: column;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--doubao-success, #07c160);
  color: #fff;
  font-size: var(--fs-xs);
  font-weight: 700;
}

/* 菜品网格:4 列,行高均分;菜品超过 4 道时网格内部纵向滚动兜底 */
.meal-section__grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  grid-auto-rows: minmax(0, 1fr);
  /* 2026-09-26:间距 12 → 10,给购物车右栏腾出横向空间(三栏常驻后菜品区变窄) */
  gap: 10px;
  min-height: 0;
  overflow-y: auto;
}
/* 无菜品占位:跨满整行 */
.meal-section__empty {
  grid-column: 1 / -1;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px dashed var(--doubao-border);
  border-radius: var(--doubao-radius);
  color: var(--doubao-muted-foreground);
  font-size: var(--fs-sm);
}

/* 单个菜品格子(近似方形:宽度由 4 列均分,高度由 3 行均分) */
.dish {
  display: grid;
  grid-template-rows: minmax(0, 1fr) auto;
  gap: 6px;
  /* 2026-09-26:内边距 14/16 → 11/13,让格子在小屏上也能放下菜名与价格 */
  padding: 11px 13px;
  background: var(--doubao-card);
  border: 1px solid var(--doubao-border);
  border-radius: var(--doubao-radius);
  cursor: pointer;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  transition: border-color 0.15s ease, background 0.15s ease;
}
.dish:active {
  opacity: 0.92;
}
.dish--selected {
  border: 2px solid var(--doubao-primary);
  padding: 10px 12px;
  background: rgba(0, 101, 253, 0.05);
}
/* 已订餐菜品:绿色框 + 浅绿背景,显示固定数量,不可再加 */
.dish--ordered {
  border: 2px solid var(--doubao-success, #07c160);
  padding: 10px 12px;
  background: rgba(7, 193, 96, 0.08);
  cursor: not-allowed;
}
.dish--ordered:active {
  opacity: 1;
}
/* 锁定餐别下未订菜品:灰色不可选 */
.dish--locked:not(.dish--ordered) {
  opacity: 0.55;
  cursor: not-allowed;
}

/* 上:菜名 + 辣度角标 */
.dish__top {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
  align-content: start;
  min-height: 0;
  overflow: hidden;
}
.dish__name {
  /* 字号随视口自适应:窄屏(1024/1366)下比原固定 22px 小一档,避免撑破格子 */
  font-size: clamp(17px, 1.5vw, 22px);
  font-weight: 700;
  line-height: 1.25;
  color: var(--doubao-card-foreground);
  /* 最多 3 行,超出省略号 */
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-all;
  min-width: 0;
}

/* 下:价格 + 操作区 */
.dish__bottom {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
  align-items: center;
  min-width: 0;
}
.dish__price {
  /* 与菜名同步降一档,保证「¥12.00」在窄格子里不被截断 */
  font-size: clamp(16px, 1.4vw, 20px);
  font-weight: 700;
  color: var(--doubao-primary);
  font-variant-numeric: tabular-nums;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 辣度角标:「辣」字 + N 个辣椒图标,用 grid 保证 icon 间距生效 */
.dish__spice-badge {
  display: inline-grid;
  grid-auto-flow: column;
  align-items: center;
  gap: 2px;
  padding: 2px 6px;
  background: rgba(239, 68, 68, 0.08);
  border-radius: 8px;
  color: #ef4444;
  line-height: 1;
  align-self: start;
}
.dish__spice-label {
  font-size: 12px;
  font-weight: 700;
  line-height: 1;
}

/* 操作区:横向排列 + 间距,用 Grid 而非 flex(gap 在内核下不生效) */
.dish__action {
  display: grid;
  grid-auto-flow: column;
  gap: 6px;
  align-items: center;
  flex-shrink: 0;
}
.dish__step-num {
  min-width: 20px;
  text-align: center;
  font-size: 18px;
  font-weight: 700;
  color: var(--doubao-foreground);
  font-variant-numeric: tabular-nums;
}
.dish__step-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  /* 38 → 32:三栏常驻后格子变窄,按钮同步缩小以免挤掉价格 */
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: none;
  cursor: pointer;
  font-family: inherit;
  padding: 0;
  transition: opacity 0.15s ease;
}
.dish__step-btn:active {
  opacity: 0.85;
}
.dish__step-btn--inc {
  background: var(--doubao-primary);
  color: var(--doubao-primary-foreground);
}
.dish__step-btn--dec {
  background: var(--doubao-muted);
  color: var(--doubao-secondary-foreground);
  border: 1px solid var(--doubao-border);
}
/* "+" 按钮(数量为 0 时,整格可点 +1,这里仅作视觉提示) */
.dish__add-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  /* 42 → 36:与 step 按钮同步缩小 */
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: var(--doubao-primary);
  color: var(--doubao-primary-foreground);
  border: none;
  cursor: pointer;
  padding: 0;
  font-family: inherit;
  transition: opacity 0.15s ease;
}
.dish__add-btn:active {
  opacity: 0.85;
}

/* 已订菜品固定数量显示 */
.dish__ordered-qty {
  display: inline-grid;
  grid-auto-flow: column;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border-radius: 999px;
  background: var(--doubao-success, #07c160);
  color: #fff;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  flex-shrink: 0;
}
.dish__ordered-num {
  font-size: 16px;
}
.dish__ordered-label {
  font-size: 12px;
  font-weight: 700;
  opacity: 0.9;
}
</style>
