<script setup lang="ts">
/**
 * 取餐验证页
 *
 * 刷卡后拉取员工今日待取餐订单,选第一条 status===1 的,
 * 设置 store 后跳转取餐信息页。至少展示 1.2s "验证中" 动画。
 */
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import api, { loadConfig } from '@/api'
import { getEmployeeByCardNo } from '@/utils/employeeCache'
import { pickupStore, resetPickupFlow, type PickupOrder } from '@/store/pickup'
import { fetchBranding } from '@/store/branding'
import { useMealTimeSlots } from '@/composables/useMealTimeSlots'
import { getCachedAvatar } from '@/utils/imageCache'
import { useCardReader } from '@/composables/useCardReader'
import { User } from 'lucide-vue-next'

import Modal from '@/components/Modal.vue'
import BrandingHeader from '@/components/BrandingHeader.vue'

const router = useRouter()
const employee = computed(() => pickupStore.employee)
const { loadMealSlots, getCurrentMealType } = useMealTimeSlots()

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
const startedAt = ref(0)
let done = false
let advanceTimer: ReturnType<typeof setTimeout> | null = null

/* 错误弹窗 */
const showError = ref(false)
const errorMsg = ref('')
const errorVariant = ref<'warning' | 'info'>('warning')
const errorTitle = ref('')
/** 错误弹窗 5 秒自动关闭定时器 */
let errorTimer: ReturnType<typeof setTimeout> | null = null
/** 错误弹窗自动关闭延迟(毫秒) */
const ERROR_AUTO_CLOSE_DELAY = 5000

/** 关闭错误弹窗并清除定时器(不导航) */
const dismissError = () => {
  showError.value = false
  if (errorTimer) {
    clearTimeout(errorTimer)
    errorTimer = null
  }
}

/**
 * 显示错误弹窗并启动 5 秒自动关闭。
 * 自动关闭后返回取餐待机页,不影响下一位员工刷卡。
 */
const showErrorWithAutoClose = (
  title: string,
  msg: string,
  variant: 'warning' | 'info' = 'warning',
) => {
  errorTitle.value = title
  errorMsg.value = msg
  errorVariant.value = variant
  showError.value = true
  if (errorTimer) clearTimeout(errorTimer)
  errorTimer = setTimeout(() => {
    dismissError()
    router.replace('/pickup')
  }, ERROR_AUTO_CLOSE_DELAY)
}

/**
 * 取餐:一次请求完成「查订单 + 核销」(服务端同一事务),成功后跳转取餐信息页。
 *
 * 取餐即核销——查询与核销必须是同一次请求。若拆成两次(先查订单、稍后单独核销),
 * 中间这段时间网络抖动或后端不可写会让核销静默失败:菜品照常显示,订单却仍是
 * 待取餐,而核销窗口(就餐时段内)一旦错过就被定时任务标记为「未就餐」,再也补不回来。
 * 合并后:拿到响应即已核销,失败则菜品根本不显示、当场提示。
 */
const fetchAndAdvance = async () => {
  if (!employee.value) {
    router.replace('/pickup')
    return
  }
  // 时段校验:空档期(不在任何餐次的 [startTime,endTime] 内)直接拒绝,省一次网络往返
  // (服务端同样会校验,这里只为提示更快)
  const curMealType = getCurrentMealType()
  if (curMealType === null) {
    showErrorWithAutoClose('未到用餐时间', '未到用餐时间,请在就餐时段内取餐', 'warning')
    return
  }
  try {
    const resp = await api.post('/terminal/pickup', { employeeId: employee.value.id })
    if (resp.data?.code !== 200 || !resp.data.data) {
      showErrorWithAutoClose('取餐失败', resp.data?.message ?? '取餐失败,请重试', 'info')
      return
    }
    const o = resp.data.data
    const order: PickupOrder = {
      id: Number(o.id),
      mealType: Number(o.mealType),
      date: String(o.date),
      totalAmount: Number(o.totalAmount ?? 0),
      // 订单来源:0-正常订餐,1-未订餐用餐(用于取餐页标识)
      orderSource: Number(o.orderSource ?? 0),
      // 后端已填充 items(含菜品图片),映射用于取餐页大图展示
      orderItems: (o.items ?? []).map((it: any) => ({
        dishName: String(it.dishName || ''),
        price: Number(it.price ?? 0),
        quantity: Number(it.quantity ?? 1),
        dishImage: String(it.dishImage || it.dish_image || ''),
        // 辣度: 0-3,后端字段 spiceLevel / spice_level 任一存在即可
        spiceLevel: Number(it.spiceLevel ?? it.spice_level ?? 0),
      })),
    }
    pickupStore.order = order
    // 至少展示 1.2s 的"验证中"动画
    const elapsed = Date.now() - startedAt.value
    const wait = Math.max(0, 1200 - elapsed)
    advanceTimer = setTimeout(() => {
      if (done) return
      done = true
      router.replace('/pickup/info')
    }, wait)
  } catch (e: any) {
    // 404 = 后端尚未升级到原子取餐接口。必须与"未订餐"区分开:
    // 否则部署顺序颠倒时,现场会看到全体员工都"取餐失败",排查成本极高
    if (e?.response?.status === 404) {
      showErrorWithAutoClose('后端版本过旧', '终端已更新,但后端不支持取餐接口,请先更新后端服务')
      return
    }
    // 业务拒绝(未订餐/已取餐/未到时段)与网络异常都走这里,直接展示后端文案,
    // 保证终端提示与后端判定一致
    showErrorWithAutoClose('取餐失败', e?.response?.data?.message ?? '取餐失败,请重试')
  }
}

/**
 * 处理新刷卡/扫码(弹窗显示时):识别员工并重新查询订单。
 * 不导航到待机页,直接在当前页处理新输入,实现"刷卡/扫码即切换"。
 * 识别顺序与待机页 handleInput 一致:身份二维码 → 一次性支付码 → 卡号。
 */
const handleNewCard = async (code: string) => {
  const trimmed = code.trim()
  if (!trimmed) return
  /** 识别成功:重置流程,设置新员工,重新查询订单 */
  const startNewFlow = (emp: NonNullable<typeof pickupStore.employee>) => {
    resetPickupFlow()
    pickupStore.employee = emp
    done = false
    startedAt.value = Date.now()
    fetchAndAdvance()
  }
  try {
    // 1. 旧版身份二维码:内容为 JSON 对象(以 { 开头,含 sign 签名)→ 兼容
    if (trimmed.startsWith('{')) {
      try {
        const qr = JSON.parse(trimmed)
        if (qr.sign && qr.cardNo && qr.storeId && qr.employeeId && qr.expire) {
          const resp = await api.post('/terminal/verify-qrcode', qr)
          if (resp.data.code === 200 && resp.data.data) {
            startNewFlow(resp.data.data)
            return
          }
        }
      } catch {
        /* 非合法二维码 JSON,继续按其他方式处理 */
      }
    }

    // 2. 一次性支付码:32 位 hex(小写)→ /terminal/verify-paycode
    //    大小写归一化:部分 HID 扫码枪出厂输出大写,后端按小写 key 核销
    const payCode = trimmed.toLowerCase()
    if (/^[0-9a-f]{32}$/.test(payCode)) {
      try {
        const resp = await api.post('/terminal/verify-paycode', { code: payCode })
        if (resp.data.code === 200 && resp.data.data) {
          startNewFlow(resp.data.data)
          return
        }
      } catch {
        /* 支付码无效或已使用,继续尝试卡号识别 */
      }
    }

    // 3. 作为卡号识别员工(读卡器/扫码枪,优先查本地缓存,毫秒级)
    try {
      const emp = await getEmployeeByCardNo(trimmed)
      if (emp) {
        startNewFlow(emp)
        return
      }
    } catch { /* 非员工卡 */ }

    // 所有方式均未匹配
    showErrorWithAutoClose('取餐失败', '卡号不存在')
  } catch {
    showErrorWithAutoClose('取餐失败', '卡号不存在')
  }
}

/**
 * 读卡器:弹窗显示时接受刷卡/扫码,关闭弹窗并处理新输入。
 * 弹窗未显示时(验证中/跳转中)不接受输入,避免干扰流程。
 */
useCardReader((cardNo) => {
  if (!showError.value) return
  dismissError()
  handleNewCard(cardNo)
})

/** 错误弹窗确认后返回待机 */
const onErrorConfirm = () => {
  dismissError()
  router.replace('/pickup')
}

onMounted(() => {
  startedAt.value = Date.now()
  fetchBranding({ background: true })
  // 加载就餐时段配置(admin-web 时间管理),用于时段校验
  loadMealSlots().then(() => fetchAndAdvance())
})
onUnmounted(() => {
  done = true
  if (advanceTimer) clearTimeout(advanceTimer)
  if (errorTimer) clearTimeout(errorTimer)
  revokeAvatarUrl()
})
</script>

<template>
  <main class="verify">
    <BrandingHeader />
    <div class="verify__inner">
      <!-- Spinner -->
      <div class="verify__spinner spinner"></div>

      <!-- 验证中 -->
      <div class="verify__title">验证中...</div>

      <!-- 用户信息卡片 -->
      <div v-if="employee" class="verify__card">
        <div class="verify__avatar">
          <img
            v-if="avatarSrc && !avatarError"
            :src="avatarSrc"
            :alt="employee.name"
            class="verify__avatar-img"
            decoding="async"
            @error="avatarError = true"
          />
          <User v-else :size="32" />
        </div>
        <div class="verify__user">
          {{ employee.name }} · {{ employee.departmentName || '未分配部门' }} · 工号 {{ employee.cardNo }}
        </div>
        <div class="verify__hint">正在查询您的订餐信息...</div>
      </div>
    </div>

    <!-- 错误弹窗:无待取餐订单 / 查询失败(5 秒自动消失,下一位刷卡也会关闭) -->
    <Modal
      v-model="showError"
      :title="errorTitle"
      :message="errorMsg"
      :variant="errorVariant"
      :cancel-text="''"
      :close-on-overlay="false"
      confirm-text="知道了"
      @confirm="onErrorConfirm"
      @cancel="onErrorConfirm"
    />
  </main>
</template>

<style scoped>
.verify {
  position: relative;
  height: 100vh;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  /* 背景由 App.vue 全局提供(深色底色 + 品牌图),此处透明避免遮挡 */
  background: transparent;
}
.verify__inner {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  flex: 1;
  gap: 32px;
  padding: 40px 24px;
}
.verify__spinner {
  width: 56px;
  height: 56px;
  border: 4px solid rgba(255, 255, 255, 0.2);
  border-top-color: var(--doubao-primary);
  border-radius: 50%;
}
.verify__title {
  font-size: var(--fs-xl);
  font-weight: 700;
  color: #ffffff;
}
.verify__card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
  padding: 32px 48px;
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.15);
  border-radius: var(--doubao-radius);
  min-width: 360px;
}
.verify__avatar {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 64px;
  height: 64px;
  border-radius: 50%;
  background: var(--doubao-accent);
  color: var(--doubao-primary);
  overflow: hidden;
}
.verify__avatar-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.verify__user {
  font-size: var(--fs-lg);
  font-weight: 700;
  color: #ffffff;
  text-align: center;
}
.verify__hint {
  font-size: var(--fs-base);
  color: rgba(255, 255, 255, 0.7);
  margin-top: 4px;
}
</style>
