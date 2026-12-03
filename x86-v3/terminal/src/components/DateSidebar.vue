<script setup lang="ts">
/**
 * 左侧日期竖列
 *
 * 提取自 OrderSelect / OrderQuery 中重复的日期栏。
 * - 顶部:日期标题(header slot,可被父组件覆盖 —— 订单页塞的是日历选取器)
 * - 列表:日期项,选中态高亮,右侧显示 3 个餐别圆点(已点对应色高亮,未点灰色)
 *
 * ★ 2026-09-26 修正(老大反馈「菜品叠到日期栏上」):
 *   此前这里写死了 `width: 130px`,但本组件是父级 Grid 的一个列项 ——
 *   窄屏下父级把第一列压到 104px 时,本组件仍然硬撑 130px,
 *   于是向右溢出 26px 压住菜品区,表现为两栏重叠。
 *   现已改为 width:100%,宽度完全交给父级 grid-template-columns 决定。
 *
 * 2026-09-26 调整(配合日期分页改版):
 *   - 去掉「下拉/滚动到顶加载更早历史」:日期窗口已收窄到业务实际范围。
 *   - 行高进一步压到 46px,并把「今天/明天」标签提到日期同一行、星期单列第二行,
 *     让窗口内日期尽可能一屏列全,减少日期栏自身的滚动。
 */
import { computed } from 'vue'
import { shortDate, relativeLabel, weekdayLabel } from '@/utils'
import { MEAL_COLORS } from '@/composables/useMealConfig'

const props = withDefaults(defineProps<{
  dates: string[]
  selectedDate: string
  /**
   * 由父组件传入"某日期已订餐的餐别列表"函数。
   * 返回 [1,3] 表示该日期已选早餐+晚餐,午餐未选。
   */
  mealTypesForDate?: (date: string) => number[]
  /**
   * 可显示的日期集合(可选)。设置后只显示该集合内的日期,
   * 用于"无菜单日期不显示"场景。未设置时显示 dates 全部日期。
   */
  availableSet?: Set<string>
}>(), {
  mealTypesForDate: () => [],
  availableSet: undefined,
})

/** 实际渲染的日期列表:若提供 availableSet 则过滤,否则用 dates */
const visibleDates = computed(() => {
  if (!props.availableSet) return props.dates
  return props.dates.filter((d) => props.availableSet!.has(d))
})

const emit = defineEmits<{
  (e: 'select', date: string): void
}>()

/** 三餐固定顺序:1早 2午 3晚 */
const MEAL_ORDER = [1, 2, 3]
</script>

<template>
  <aside class="date-sidebar">
    <!-- 顶部:日期标题(默认) —— 父组件可用 header slot 覆盖 -->
    <div class="date-sidebar__head">
      <slot name="header">
        <!-- 默认:显示当前日期文字 -->
        <span class="date-sidebar__cur">{{ shortDate(selectedDate) }}</span>
        <span class="date-sidebar__cur-rel">{{ relativeLabel(selectedDate) }}</span>
      </slot>
    </div>

    <!-- 日期列表(过滤后只显示有菜单/有订单的日期) -->
    <div class="date-sidebar__list no-scrollbar">
      <button
        v-for="d in visibleDates"
        :key="d"
        type="button"
        class="date-sidebar__item"
        :class="{ 'date-sidebar__item--active': d === selectedDate }"
        @click="emit('select', d)"
      >
        <div class="date-sidebar__date-wrap">
          <!-- 第一行:数字日期(独占一行,窄列下才不会被「今天/明天」挤到溢出) -->
          <span class="date-sidebar__date">{{ shortDate(d) }}</span>
          <!-- 第二行:相对标签(今天/明天,主色) + 星期(灰) -->
          <div class="date-sidebar__meta">
            <span class="date-sidebar__rel">{{ relativeLabel(d) }}</span>
            <span class="date-sidebar__weekday">{{ weekdayLabel(d) }}</span>
          </div>
        </div>
        <!-- 3 个餐别圆点(竖向排列在日期右侧):已点高亮(早橙/午绿/晚紫),未点灰色 -->
        <div class="date-sidebar__dots">
          <span
            v-for="mt in MEAL_ORDER"
            :key="mt"
            class="date-sidebar__dot"
            :class="{ 'date-sidebar__dot--on': mealTypesForDate(d).includes(mt) }"
            :style="mealTypesForDate(d).includes(mt)
              ? { background: MEAL_COLORS[mt].text }
              : undefined"
          />
        </div>
      </button>
    </div>
  </aside>
</template>

<style scoped>
.date-sidebar {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  /*
   * ★ 不要写死宽度:本组件是父级 Grid 的列项,列宽由父级
   * grid-template-columns 决定。此前写死 130px,窄屏(列宽被压到 104px)
   * 时会向右溢出 26px 压住菜品区 —— 已改为撑满自己的那一列。
   */
  width: 100%;
  min-width: 0;
  min-height: 0;
  border-right: 1px solid var(--doubao-border);
  background: var(--doubao-secondary);
}
/* 头部:默认日期文字(竖排);订单页会在 slot 里塞日历选取器覆盖掉它 */
.date-sidebar__head {
  display: grid;
  gap: 2px;
  padding: 10px 8px;
  border-bottom: 1px solid var(--doubao-border);
  min-width: 0;
}
.date-sidebar__cur {
  font-size: clamp(12px, 1.05vw, 15px);
  font-weight: 700;
  color: var(--doubao-foreground);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.date-sidebar__cur-rel {
  font-size: var(--fs-xs);
  color: var(--doubao-primary);
  white-space: nowrap;
}

.date-sidebar__list {
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  display: grid;
  align-content: start;
}
.date-sidebar__item {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 6px;
  align-items: center;
  /* 固定高度:为「星期」行与「今天/明天」标签预留位置,避免有/无标签时列表跳动 */
  min-height: 46px;
  padding: 6px 8px;
  border: none;
  border-top: 1px solid var(--doubao-border);
  background: transparent;
  cursor: pointer;
  font-family: inherit;
  text-align: left;
  min-width: 0;
  transition: background 0.15s ease;
}
.date-sidebar__item--active {
  background: var(--doubao-primary);
  border-top-color: transparent;
}
/* 日期文字 + 元信息(相对标签/星期)的容器(两行) */
.date-sidebar__date-wrap {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.date-sidebar__date {
  /* 字号随列宽自适应:窄屏(≤1024)下 13px 也能容下「9月27日」 */
  font-size: clamp(12px, 1.05vw, 15px);
  font-weight: 400;
  color: var(--doubao-muted-foreground);
  line-height: 1.15;
  white-space: nowrap;
}
.date-sidebar__item--active .date-sidebar__date {
  color: var(--doubao-primary-foreground);
  font-weight: 700;
}
/*
 * 第二行:「明天」+「周日」并排。
 * 用 grid 而非 flex —— 内核 Chrome 83 下 flex gap 不生效。
 * 相比旧版把「9月27日 明天」塞进同一行,这里拆成两行:
 * 窄列(最小 88px)下四五个汉字一行必然溢出,拆开后各自都有位置。
 */
.date-sidebar__meta {
  display: grid;
  grid-auto-flow: column;
  justify-content: start;
  gap: 4px;
  align-items: baseline;
  min-width: 0;
}
/* 相对标签:未激活时用主色强调「今天/明天」 */
.date-sidebar__rel {
  font-size: var(--fs-xs);
  color: var(--doubao-primary);
  line-height: 1;
  white-space: nowrap;
}
.date-sidebar__item--active .date-sidebar__rel {
  color: var(--doubao-primary-foreground);
}
/* 星期(周一…):字重弱于日期便于区分主次 */
.date-sidebar__weekday {
  font-size: var(--fs-xs);
  color: var(--doubao-muted-foreground);
  font-weight: 400;
  line-height: 1;
  white-space: nowrap;
}
.date-sidebar__item--active .date-sidebar__weekday {
  color: var(--doubao-primary-foreground);
  opacity: 0.85;
}

/* 3 个餐别圆点(竖向排列在日期右侧) */
.date-sidebar__dots {
  display: grid;
  gap: 5px;
  justify-items: center;
}
.date-sidebar__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--doubao-muted);
  opacity: 0.5;
  transition: opacity 0.15s ease;
}
.date-sidebar__dot--on {
  opacity: 1;
  box-shadow: 0 0 0 1.5px var(--doubao-card);
}
.date-sidebar__item--active .date-sidebar__dot {
  background: rgba(255, 255, 255, 0.4);
}
/* 选中日期下已点圆点保持各自餐别色(内联 style 优先级高于此规则) */
</style>
