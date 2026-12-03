<script setup lang="ts">
/**
 * 取餐信息页(菜品展示页)
 *
 * - 顶栏(右侧倒计时 + 暂停按钮)
 * - 员工头像 + 姓名 + 部门
 * - 餐别信息卡片(对齐 useMealConfig 餐别配色)+ 菜品横条列表(辣度角标+名称+数量单价)
 * - 关闭按钮:关掉菜品展示、返回待机,不必等 30 秒倒计时
 * - 30 秒倒计时,到时自动返回待机
 * - 刷卡切换:展示当前员工菜品时,新员工刷卡直接切换显示,无需返回待机
 *
 * 核销时机:
 * **核销在验证页完成,且与「查询订单」是同一次请求**(`POST /terminal/pickup`,
 * 服务端在同一事务内定位订单 + 原子核销)。
 *
 * 为什么必须合并成一次请求:此前是「先查订单、菜品显示后再另发一次核销」,
 * 两次调用之间隔着约 1.2 秒的验证动画——这期间网络抖动或后端不可写会让核销
 * 静默失败:菜品照常显示、订单却停留在 status=1(待取餐),界面完全无感知。
 * 更严重的是核销窗口极短:就餐时段一结束,OrderStatusScheduler 就会把未核销
 * 订单标记为「未就餐」,此后再也补不回来(补核销会被「仅支持核销当日订单」和
 * 「未到用餐时间」双重拒绝)。合并成一个事务后架构上不存在中间态:
 * 拿到响应即已核销,失败则菜品根本不显示、当场提示。
 *
 * 因此本页**不发起任何核销请求**,只负责展示与切换:
 * - 下一位刷卡直接替换:switchEmployee 调用同一个原子接口
 * - 「关闭」按钮只关窗口,不碰订单
 */
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import api, { loadConfig } from '@/api'
import { pickupStore, resetPickupFlow, type PickupOrder } from '@/store/pickup'
import { useMealConfig } from '@/composables/useMealConfig'
import { useMealTimeSlots } from '@/composables/useMealTimeSlots'
import { mealTypeLabel, mealTypeTime } from '@/utils'
import { getCachedAvatar } from '@/utils/imageCache'
import { Pause, Play } from 'lucide-vue-next'
import BrandingHeader from '@/components/BrandingHeader.vue'
import Modal from '@/components/Modal.vue'
import ChiliIcon from '@/components/ChiliIcon.vue'

import { fetchBranding } from '@/store/branding'
import { useCardReader } from '@/composables/useCardReader'

const router = useRouter()
const employee = computed(() => pickupStore.employee)
const order = computed(() => pickupStore.order)

const COUNTDOWN_TOTAL = 30
const remaining = ref(COUNTDOWN_TOTAL)
const paused = ref(false)
let timer = 0

/** 头像缓存处理 */
const avatarError = ref(false)
const avatarSrc = ref('')
let avatarObjectUrl = ''

const revokeAvatarUrl = () => {
  if (avatarObjectUrl && avatarObjectUrl.startsWith('blob:')) {
    URL.revokeObjectURL(avatarObjectUrl)
  }
  avatarObjectUrl = ''
}

watch(
  () => employee.value?.avatar,
  async (raw) => {
    avatarError.value = false
    revokeAvatarUrl()
    if (!raw) {
      avatarSrc.value = ''
      return
    }
    const config = loadConfig()
    const baseUrl = config?.serverUrl || ''
    const url = await getCachedAvatar(raw, baseUrl)
    if (url.startsWith('blob:')) avatarObjectUrl = url
    avatarSrc.value = url
  },
  { immediate: true },
)

const { mealBadgeStyle, mealIconMap, mealIconColor } = useMealConfig()
const { slots: mealSlots, loadMealSlots, getCurrentMealType } = useMealTimeSlots()

/* 错误弹窗(与待机页 PickupStandby 完全一致的交互:动态标题 + 5 秒自动消失) */
const showError = ref(false)
const errorTitle = ref('')
const errorMsg = ref('')
/** 错误弹窗自动关闭延迟(毫秒) */
const ERROR_AUTO_CLOSE_DELAY = 5000
let errorTimer: ReturnType<typeof setTimeout> | null = null

/** 关闭错误弹窗并清除自动关闭定时器(不导航) */
const dismissError = () => {
  showError.value = false
  if (errorTimer) {
    clearTimeout(errorTimer)
    errorTimer = null
  }
}

/**
 * 显示错误弹窗并启动 5 秒自动关闭。
 * 自动消失后停留在当前菜品页(不打断展示),下一位员工刷卡
 * 也会先关闭弹窗再处理新输入。
 */
const showErrorWithAutoClose = (title: string, msg: string) => {
  errorTitle.value = title
  errorMsg.value = msg
  showError.value = true
  if (errorTimer) clearTimeout(errorTimer)
  errorTimer = setTimeout(() => {
    dismissError()
  }, ERROR_AUTO_CLOSE_DELAY)
}

/* 切换中提示(新员工刷卡后正在加载订单) */
const switching = ref(false)

const countdownText = computed(() =>
  paused.value ? '已暂停' : `${remaining.value}秒后自动返回`,
)

const goBack = () => {
  resetPickupFlow()
  router.replace('/pickup')
}

const tick = () => {
  // 错误弹窗显示时暂停倒计时,避免用户来不及阅读
  if (paused.value || switching.value || showError.value) return
  remaining.value -= 1
  if (remaining.value <= 0) goBack()
}

const togglePause = () => {
  paused.value = !paused.value
}

/** 重置倒计时(切换员工后重新计时 30 秒) */
const resetCountdown = () => {
  remaining.value = COUNTDOWN_TOTAL
  paused.value = false
}

/**
 * 「关闭」按钮:唯一作用是关闭菜品展示、返回待机页,不必干等 30 秒倒计时。
 *
 * 注意:这里**不做任何核销**。订单在验证页已由 /terminal/pickup 核销完毕,
 * 点击本按钮只是关窗口。
 */
const closePickup = () => {
  goBack()
}

/* ============ 刷卡/扫码切换 ============
 * 统一走 useCardReader composable(见下方 switchEmployee 之后),
 * 同时覆盖两条链路:
 *   - Python Shell 驱动读卡器(IPC/DLL 模式,window.__onCardRead 推送卡号)
 *   - USB HID 键盘模拟读卡器/扫码枪(keydown 捕获,Enter 或 80ms 超时提交)
 * 旧版此处自建的 keydown 缓冲只覆盖 HID 路径,驱动读卡器在本页无人接收,
 * 导致"必须等 30 秒倒计时结束回到待机页才能再刷"——该实现已移除。
 */

/**
 * 解析刷卡/扫码内容 → 员工对象(无法识别返回 null)。
 * 识别顺序与待机页/验证页保持一致:
 *   1. 旧版身份二维码(JSON,含 sign 签名)→ /terminal/verify-qrcode
 *   2. 一次性支付码(32 位 hex,扫码枪)→ /terminal/verify-paycode
 *   3. 卡号(驱动读卡器 / HID 读卡器)→ /terminal/employee/{cardNo}
 */
const resolveEmployee = async (code: string): Promise<any | null> => {
  const trimmed = code.trim()
  if (!trimmed) return null

  // 1. 旧版身份二维码:内容为 JSON 对象(以 { 开头,含 sign 签名)→ 兼容
  if (trimmed.startsWith('{')) {
    try {
      const qr = JSON.parse(trimmed)
      if (qr.sign && qr.cardNo && qr.storeId && qr.employeeId && qr.expire) {
        const resp = await api.post('/terminal/verify-qrcode', qr)
        if (resp.data.code === 200 && resp.data.data) return resp.data.data
      }
    } catch {
      /* 非合法二维码 JSON,继续按其他方式处理 */
    }
  }

  // 2. 一次性支付码:32 位 hex(小写)→ /terminal/verify-paycode
  //    核销即失效,因此仅在确实需要切换时才调用(由调用方保证)
  const payCode = trimmed.toLowerCase()
  if (/^[0-9a-f]{32}$/.test(payCode)) {
    try {
      const resp = await api.post('/terminal/verify-paycode', { code: payCode })
      if (resp.data.code === 200 && resp.data.data) return resp.data.data
    } catch {
      /* 支付码无效或已使用,继续尝试卡号识别 */
    }
  }

  // 3. 作为卡号识别员工
  try {
    const resp = await api.get(`/terminal/employee/${encodeURIComponent(trimmed)}`)
    if (resp.data.code === 200 && resp.data.data) return resp.data.data
  } catch {
    /* 非员工卡 */
  }
  return null
}

/**
 * 切换员工:识别身份(卡号 / 支付码 / 身份二维码)→ 一次请求完成「查订单 + 核销」
 * → 更新 store → 重置倒计时。不返回待机页,直接在当前页面刷新显示新员工的菜品。
 *
 * 取餐即核销:查询与核销必须在同一次请求里完成(服务端同一事务)。否则中间
 * 网络抖动会让核销静默丢失——菜品照常显示、订单却仍是待取餐,而核销窗口
 * (就餐时段内)一旦错过就被定时任务标记为「未就餐」,再也补不回来。
 * 失败时保留原员工状态,避免显示"新员工姓名 + 旧员工订单"的数据错配。
 */
const switchEmployee = async (code: string) => {
  if (switching.value) return
  switching.value = true
  // 暂存原 employee,订单拉取失败时恢复,避免 store 数据不一致导致错拿餐品
  const oldEmployee = pickupStore.employee
  const oldOrder = pickupStore.order
  try {
    // 时段校验:空档期(不在任何餐次的 [startTime,endTime] 内)直接拒绝,省一次网络往返;
    // 放在身份解析之前,避免支付码被无谓核销(服务端同样会校验)
    const curMealType = getCurrentMealType()
    if (curMealType === null) {
      showErrorWithAutoClose('未到用餐时间', '未到用餐时间,请在就餐时段内取餐')
      return
    }
    const newEmp = await resolveEmployee(code)
    if (!newEmp) {
      // 身份无法识别(卡号不存在 / 身份二维码或支付码无效):保留原状态,仅弹提示
      showErrorWithAutoClose('取餐失败', '卡号不存在')
      return
    }
    // 取餐即核销:一个事务内完成订单定位与核销,拿到响应即订单已完成
    const pickupResp = await api.post('/terminal/pickup', { employeeId: newEmp.id })
    if (pickupResp.data?.code !== 200 || !pickupResp.data.data) {
      showErrorWithAutoClose(
        '取餐失败',
        pickupResp.data?.message || `${newEmp.name || '该员工'}未订餐`,
      )
      return
    }
    const o = pickupResp.data.data
    const newOrder: PickupOrder = {
      id: Number(o.id),
      mealType: Number(o.mealType),
      date: String(o.date),
      totalAmount: Number(o.totalAmount ?? 0),
      // 订单来源:0-正常订餐,1-未订餐用餐(用于取餐页标识)
      orderSource: Number(o.orderSource ?? 0),
      orderItems: (o.items ?? []).map((it: any) => ({
        dishName: String(it.dishName || ''),
        price: Number(it.price ?? 0),
        quantity: Number(it.quantity ?? 1),
        dishImage: String(it.dishImage || it.dish_image || ''),
        // 辣度: 0-3,后端字段 spiceLevel / spice_level 任一存在即可
        spiceLevel: Number(it.spiceLevel ?? it.spice_level ?? 0),
      })),
    }
    // 核销成功后再动 store,原子替换 employee + order
    pickupStore.employee = newEmp
    pickupStore.order = newOrder
    resetCountdown()
  } catch (e: any) {
    // 异常时恢复原状态,避免 store 数据不一致
    pickupStore.employee = oldEmployee
    pickupStore.order = oldOrder
    // 404 = 后端尚未升级到原子取餐接口,与"未订餐"区分开,便于现场排查
    if (e?.response?.status === 404) {
      showErrorWithAutoClose('后端版本过旧', '终端已更新,但后端不支持取餐接口,请先更新后端服务')
      return
    }
    showErrorWithAutoClose('取餐失败', e?.response?.data?.message || '切换失败,请重试')
  } finally {
    switching.value = false
  }
}

/**
 * 刷卡/扫码统一入口(Python 驱动读卡器 + USB HID 读卡器/扫码枪)。
 *
 * 交互与待机页/验证页保持一致:
 * - 展示菜品时下一位员工刷卡/扫码,直接在当前页替换显示其餐品,无需等倒计时
 *   (核销已由 switchEmployee 调用的原子接口在同一事务内完成)
 * - 错误弹窗显示时刷卡:先关闭弹窗再处理新输入,下一位无需等待
 *
 * 防抖:卡片一直压在感应区不拿开时,DLL/IPC 模式会按 card_interval
 * (读卡防抖间隔,默认 2 秒)重复上报同一卡号。此处对"与当前展示员工相同
 * 的纯数字卡号"直接忽略,避免反复重置 30 秒倒计时导致页面无法返回;
 * 不同卡号(下一位员工)不受影响,立即切换。
 */
useCardReader((raw) => {
  const code = raw.trim()
  if (!code) return
  const curCardNo = pickupStore.employee?.cardNo
  // 卡片未拿开导致的同卡号重复上报:忽略
  if (curCardNo && /^\d+$/.test(code) && code === String(curCardNo)) return
  // 错误弹窗显示时:先关闭弹窗(含清除自动关闭定时器),再处理新输入
  if (showError.value) dismissError()
  switchEmployee(code)
})

onMounted(() => {
  if (!employee.value) {
    router.replace('/pickup')
    return
  }
  // 本页只负责展示:订单在验证页由 /terminal/pickup 一次性完成「查询 + 核销」,
  // store 里的订单必然已是已核销状态,本页不再发起任何核销请求
  fetchBranding()
  // 加载就餐时段配置(admin-web 时间管理),用于时段校验和真实时段展示
  loadMealSlots()
  timer = window.setInterval(tick, 1000)
})
onUnmounted(() => {
  if (timer) clearInterval(timer)
  if (errorTimer) clearTimeout(errorTimer)
  // 释放头像 ObjectURL,避免内存泄漏
  revokeAvatarUrl()
})
</script>

<template>
  <main v-if="employee" class="pickup-info">
    <BrandingHeader>
      <template #right>
        <div class="pickup-info__countdown">
          <span class="pickup-info__countdown-text">{{ countdownText }}</span>
          <button
            class="pickup-info__pause btn-press"
            :aria-label="paused ? '继续倒计时' : '暂停倒计时'"
            @click="togglePause"
          >
            <Pause v-if="!paused" :size="16" />
            <Play v-else :size="16" />
          </button>
        </div>
      </template>
    </BrandingHeader>

    <div class="pickup-info__body" :class="{ 'pickup-info__body--switching': switching }">
      <!-- 切换中提示遮罩 -->
      <div v-if="switching" class="pickup-info__switching">
        <div class="pickup-info__switching-spinner spinner"></div>
        <span>正在切换员工...</span>
      </div>

      <!-- 正常态:展示员工 + 订单详情 -->
      <template v-else>
        <!-- 员工信息条:头像 · 部门 · 名字(横向一行,压缩纵向占用) -->
        <div class="pickup-info__user-row">
          <div class="pickup-info__avatar">
            <img
              v-if="avatarSrc && !avatarError"
              :src="avatarSrc"
              :alt="employee.name"
              class="pickup-info__avatar-img"
              decoding="async"
              @error="avatarError = true"
            />
            <span v-else>{{ employee.name?.charAt(0) }}</span>
          </div>
          <span class="pickup-info__dept-name">
            {{ employee.departmentName || '未分配部门' }} · {{ employee.name }}
          </span>
        </div>

      <!-- 餐别信息卡片 -->
      <div v-if="order" class="pickup-info__card" :class="{ 'pickup-info__card--unsolicited': order.orderSource === 1 }">
        <div class="pickup-info__meal-head">
          <div class="pickup-info__badge" :style="mealBadgeStyle(order.mealType)">
            <component
              :is="mealIconMap[order.mealType]"
              :size="18"
              :stroke-width="2.5"
              :color="mealIconColor(order.mealType)"
            />
            <span>{{ mealTypeLabel(order.mealType) }}</span>
          </div>
          <span class="pickup-info__time">{{ mealTypeTime(order.mealType, mealSlots) }}时段</span>
          <!-- 未订餐用餐标识 -->
          <span v-if="order.orderSource === 1" class="pickup-info__source-tag">
            未订餐用餐
          </span>
        </div>
        <hr class="pickup-info__divider" />

        <div class="pickup-info__dishes">
          <div
            v-for="(it, idx) in order.orderItems"
            :key="idx"
            class="pickup-info__dish"
          >
            <!-- 左:菜品名称(放大加粗) -->
            <span class="pickup-info__dish-name">{{ it.dishName }}</span>
            <!-- 右:辣度角标 + 数量 + 单价 -->
            <div class="pickup-info__dish-right">
              <span
                v-if="Number(it.spiceLevel ?? 0) > 0"
                class="pickup-info__spice-tag pickup-info__spice-tag--spicy"
              >
                辣
                <ChiliIcon
                  v-for="n in Number(it.spiceLevel ?? 0)"
                  :key="n"
                  :size="20"
                />
              </span>
              <span class="pickup-info__dish-qty">×{{ it.quantity }}</span>
              <span class="pickup-info__dish-price">¥{{ Number(it.price ?? 0).toFixed(2) }}</span>
            </div>
          </div>
          <div v-if="!order.orderItems.length" class="pickup-info__empty">暂无菜品</div>
        </div>
      </div>

      <!-- 关闭按钮:只关掉菜品展示、返回待机,不必等 30 秒倒计时(不做核销) -->
      <button class="pickup-info__confirm" @click="closePickup">关闭</button>
      </template>
    </div>

    <!-- 错误弹窗:动态标题 + 5 秒自动消失(与待机页一致),下一位刷卡自动关闭 -->
    <Modal
      v-model="showError"
      :title="errorTitle"
      :message="errorMsg"
      variant="warning"
      :close-on-overlay="false"
      :cancel-text="''"
      confirm-text="知道了"
      @confirm="dismissError"
      @cancel="dismissError"
    />
  </main>
</template>

<style scoped>
.pickup-info {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
  /* 背景由 App.vue 全局提供(深色底色 + 品牌图),此处透明避免遮挡 */
  background: transparent;
}
.pickup-info__countdown {
  display: flex;
  align-items: center;
  gap: 8px;
}
.pickup-info__countdown-text {
  font-size: var(--fs-sm);
  color: rgba(255, 255, 255, 0.85);
}
.pickup-info__pause {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border-radius: 50%;
  border: none;
  background: transparent;
  color: rgba(255, 255, 255, 0.85);
  cursor: pointer;
}

/* 完成态已移除:点击「关闭」直接返回主页,核销在菜品显示时已完成 */

.pickup-info__body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 16px 20px;
  /* ★ 底部额外留白:把菜品卡片的垂直中心往上提(2026-10-08)。
     卡片是 `margin: auto 0` 垂直居中,靠上下 auto 边距吃剩余空间。
     原来底部只留 16px ⇒ auto 上下均分 ⇒ 中线落在 610px(屏高 56%),
     员工信息条(130~186)与卡片之间空出 334px —— 看着就是「菜品太下」。

     给底部加 28vh 留白后:auto 边距按剩余空间**重新分配**,
     实测中线 610 → 467(屏高 43%),正好落进平视舒适区;
     且 **1 个菜与 4 个菜的中线仍保持一致**(原设计意图不变),
     眼睛只需要落在一条固定的横线上。

     为什么用 vh 而不是固定 px:不同终端屏幕高度不同,vh 会自动缩放;
     ⚠️ 这里必须写 `padding` 简写**之后**才会生效(否则被简写覆盖),
     也**不能用 100dvh**(Chrome 83 不认)。 */
  padding-bottom: 28vh;
  /* ⚠️ gap 必须保留:postcss 会把它编译成 `> * + * { margin-top: 12px }`
     (Chrome 83 不认 flex gap),删掉会让员工信息条与卡片贴死。 */
  gap: 12px;
  position: relative;
  /* 关键:整页不再滚动,纵向空间全部交给卡片内的菜品区,
     避免菜品多时把头像/姓名顶出可视区(即原来的"遮挡"问题) */
  overflow: hidden;
}
/* 切换中遮罩:半透明覆盖,提示正在切换员工 */
.pickup-info__body--switching {
  opacity: 0.5;
  pointer-events: none;
}
.pickup-info__switching {
  position: absolute;
  inset: 0;
  z-index: 10;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  font-size: var(--fs-lg);
  font-weight: 700;
  color: #ffffff;
  background: var(--doubao-foreground);
}
.pickup-info__switching-spinner {
  width: 40px;
  height: 40px;
  border: 4px solid rgba(255, 255, 255, 0.2);
  border-top-color: var(--doubao-primary);
  border-radius: 50%;
}
/* 员工信息条:头像 · 部门 · 名字 横向一行,贴顶固定,不参与菜品区滚动 */
.pickup-info__user-row {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  max-width: 100%;
}
.pickup-info__avatar {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 56px;
  border-radius: 50%;
  background: var(--doubao-primary);
  border: 2px solid rgba(255, 255, 255, 0.25);
  color: var(--doubao-primary-foreground);
  font-size: 24px;
  font-weight: 700;
  flex-shrink: 0;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.25);
  overflow: hidden;
}
.pickup-info__avatar-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.pickup-info__dept-name {
  font-size: var(--fs-xl);
  font-weight: 700;
  color: #ffffff;
  line-height: 1.2;
  text-shadow: 0 2px 6px rgba(0, 0, 0, 0.35);
  /* 超长「部门 · 姓名」省略,避免把信息条撑破 */
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pickup-info__card {
  /* 高度随菜品数量自适应,不再撑满剩余空间:
     之前是 flex:1,菜品少时卡片下方会留一大片空的深色块(「一堆空位」)。
     空间不足时(超 4 个菜 / 矮屏)允许收缩,由菜品区内部滚动兜底 */
  flex: 0 1 auto;
  min-height: 0;
  /* 上下 auto 外边距:让卡片在「信息条之下的剩余空间」里垂直居中。
     效果是不管 1 个菜还是 4 个菜,菜品区的中线都固定在同一位置——
     1 个菜时菜就在中间,4 个菜时以同一条中线向上下各扩展。
     信息条自身仍贴顶(flex-start),位置不随菜品数量变化。
     auto 边距在空间不足时自动归零,不影响超 4 个菜时的滚动 */
  margin: auto 0;
  width: 100%;
  max-width: 720px;
  display: flex;
  flex-direction: column;
  padding: 16px 18px 14px;
  border-radius: var(--doubao-radius);
  border: 1px solid rgba(255, 255, 255, 0.15);
  /* X86 低端集显禁用 backdrop-filter:GPU 重绘导致整页闪烁 */
  /* 降低透明度(更不透明),让菜品名称等内容在品牌背景上更清晰 */
  background: rgba(0, 0, 0, 0.62);
}
.pickup-info__meal-head {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  margin-bottom: 16px;
}
.pickup-info__badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  border-radius: 999px;
  border: 1px solid;
  font-size: var(--fs-lg);
  font-weight: 700;
}
.pickup-info__time {
  font-size: var(--fs-base);
  color: rgba(255, 255, 255, 0.7);
}
.pickup-info__divider {
  border: none;
  border-top: 1px solid rgba(255, 255, 255, 0.15);
  margin: 0;
}

/* 未订餐用餐订单标识:卡片加橙色边框 + 标签 */
.pickup-info__card--unsolicited {
  border: 2px solid #ff9800;
  box-shadow: 0 0 16px rgba(255, 152, 0, 0.3);
}
.pickup-info__source-tag {
  display: inline-flex;
  align-items: center;
  padding: 4px 12px;
  border-radius: 999px;
  background: #ff9800;
  color: #fff;
  font-size: var(--fs-sm);
  font-weight: 700;
  margin-left: 8px;
  letter-spacing: 1px;
  box-shadow: 0 2px 8px rgba(255, 152, 0, 0.4);
}

/* 菜品区:高度随菜品数量自适应,最多容纳 4 行。
   - 1~4 个菜:区域内不滚动,高度贴合菜品数量(2 个菜 = 2 行高,不留空位)
   - 超过 4 个菜:区域高度封顶在 4 行,只在本区域内滚动,信息条与餐别头始终可见

   4 行封顶高度算式(与行高联动,改字号/padding 时需同步重算):
     单行 = 菜品名 28px × 1.3(36.4) + 上下 padding 24 + 上下 border 2 ≈ 62.4px
     4 行 = 62.4 × 4 + 行间距 8 × 3 = 273.6px
     再加本区上下 padding 12 × 2 = 24px  ⇒ 理论值 297.6px
     取 304px 留约 6px 余量:足以吸收 subpixel 行高误差(避免第 4 行被挤出滚动条),
     又远不足以露出第 5 行(露出第 5 行需再加 62.4 + 8 = 70.4px) */
.pickup-info__dishes {
  flex: 0 1 auto;
  min-height: 0;
  max-height: 304px;
  overflow-y: auto;
  overscroll-behavior: contain;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 6px;
}
/* 横条卡片:左菜品名(放大加粗) + 右辣度&数量&单价 */
.pickup-info__dish {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 12px 18px;
  border-radius: var(--doubao-radius-sm);
  /* 降低透明度(更不透明),菜品行背景更实,菜品名更清晰 */
  background: rgba(0, 0, 0, 0.35);
  border: 1px solid rgba(255, 255, 255, 0.12);
}
/* 辣度角标(仅有辣度时显示) */
.pickup-info__spice-tag {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 4px 10px;
  border-radius: 6px;
  font-size: 18px;
  font-weight: 700;
  line-height: 1.2;
  white-space: nowrap;
}
.pickup-info__spice-tag--spicy {
  background: rgba(244, 67, 54, 0.18);
  color: #ff6b5b;
}
.pickup-info__dish-name {
  flex: 1;
  min-width: 0;
  font-size: 28px;
  font-weight: 700;
  color: #ffffff;
  line-height: 1.3;
  /* 超长菜品名省略号 */
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pickup-info__dish-right {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 16px;
}
.pickup-info__dish-qty {
  font-size: 24px;
  font-weight: 700;
  color: rgba(255, 255, 255, 0.95);
  font-variant-numeric: tabular-nums;
}
.pickup-info__dish-price {
  font-size: 20px;
  font-weight: 600;
  color: rgba(255, 255, 255, 0.8);
  min-width: 72px;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.pickup-info__empty {
  font-size: var(--fs-lg);
  color: rgba(255, 255, 255, 0.7);
  text-align: center;
  padding: 40px 0;
}

/* 「关闭」按钮:从纵向布局中剥离,固定悬浮在右下角,不占用菜品区空间。
   只关闭菜品展示返回待机(核销已在验证页由 /terminal/pickup 完成) */
.pickup-info__confirm {
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 30;
  padding: 10px 30px;
  font-size: var(--fs-base);
  font-weight: 700;
  border-radius: 999px;
  background: var(--doubao-primary);
  color: var(--doubao-primary-foreground);
  border: 1px solid rgba(255, 255, 255, 0.18);
  cursor: pointer;
  font-family: inherit;
  transition: opacity 0.15s ease;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
}
.pickup-info__confirm:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.pickup-info__confirm:not(:disabled):active {
  opacity: 0.85;
}
</style>
