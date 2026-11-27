<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { showFailToast, showSuccessToast } from 'vant'
import { getMyVoucherPermissions, issueVoucher } from '@/api/voucher'
import type { VoucherIssueResult, VoucherPermissions } from '@/api/voucher'
import { composeVoucherImage } from '@/utils/voucherImage'

defineOptions({ name: 'VoucherIssue' })

const router = useRouter()
const loading = ref(true)
const submitting = ref(false)
const perms = ref<VoucherPermissions | null>(null)
const form = reactive({ peopleCount: 1, remark: '' })

const minDate = new Date()
const maxDate = (() => {
  const d = new Date()
  d.setFullYear(d.getFullYear() + 2)
  return d
})()

const expireDate = ref<Date>(endOfDay(addDays(new Date(), 7)))
const showCalendar = ref(false)

const result = ref<VoucherIssueResult | null>(null)
const imageUrl = ref('')
const showResult = ref(false)

const maxPeople = computed(() => perms.value?.config.maxPeople ?? 10)
const expireText = computed(() => formatDate(expireDate.value))

const canShare = typeof navigator !== 'undefined' && typeof (navigator as unknown as { share?: unknown }).share === 'function'

function addDays(base: Date, days: number): Date {
  const d = new Date(base)
  d.setDate(d.getDate() + days)
  return d
}
function endOfDay(d: Date): Date {
  const x = new Date(d)
  x.setHours(23, 59, 59, 0)
  return x
}
function pad(n: number): string {
  return String(n).padStart(2, '0')
}
function formatDate(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
function toIso(d: Date): string {
  return `${formatDate(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

onMounted(async () => {
  try {
    perms.value = await getMyVoucherPermissions()
    if (perms.value?.canIssue) {
      expireDate.value = endOfDay(addDays(new Date(), perms.value.config.defaultValidDays || 7))
    }
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
})

function onDateConfirm(v: Date | Date[]): void {
  const d = Array.isArray(v) ? v[0] : v
  if (d) expireDate.value = endOfDay(d)
  showCalendar.value = false
}

async function submit(): Promise<void> {
  if (!perms.value?.canIssue) return
  if (form.peopleCount < 1 || form.peopleCount > maxPeople.value) {
    showFailToast(`人数需在 1~${maxPeople.value} 之间`)
    return
  }
  submitting.value = true
  try {
    const r = await issueVoucher({
      peopleCount: form.peopleCount,
      expireAt: toIso(expireDate.value),
      remark: form.remark || undefined,
    })
    result.value = r
    try {
      imageUrl.value = await composeVoucherImage({
        templateUrl: r.templateImageUrl,
        payload: r.payload,
        qrX: r.qrX,
        qrY: r.qrY,
        qrSize: r.qrSize,
      })
    } catch (err) {
      showFailToast(err instanceof Error ? err.message : '图片生成失败')
      return
    }
    showResult.value = true
    showSuccessToast('餐券已生成')
  } catch {
    /* API 错误已由拦截器提示 */
  } finally {
    submitting.value = false
  }
}

async function shareImage(): Promise<void> {
  if (!imageUrl.value || !result.value) return
  try {
    const blob = await (await fetch(imageUrl.value)).blob()
    const file = new File([blob], `餐券-${result.value.voucherNo}.png`, { type: 'image/png' })
    const nav = navigator as unknown as { canShare?: (d: unknown) => boolean; share?: (d: unknown) => Promise<void> }
    if (nav.canShare && nav.canShare({ files: [file] }) && nav.share) {
      await nav.share({ files: [file], title: '用餐餐券' })
    } else {
      showFailToast('当前环境不支持直接分享,请长按图片保存')
    }
  } catch {
    showFailToast('分享已取消')
  }
}
</script>

<template>
  <div class="voucher-issue">
    <van-nav-bar title="派发餐券" left-arrow @click-left="router.back()" />

    <div v-if="loading" class="center-tip">加载中…</div>

    <div v-else-if="perms?.canIssue" class="body">
      <div class="card">
        <van-cell title="用餐人数" center>
          <template #right-icon>
            <van-stepper v-model="form.peopleCount" :min="1" :max="maxPeople" integer />
          </template>
        </van-cell>
        <van-cell title="有效期至" :value="expireText" is-link @click="showCalendar = true" />
        <van-field v-model="form.remark" label="备注" placeholder="选填" maxlength="50" />
      </div>

      <p class="tips">
        单张券最多可选 {{ maxPeople }} 人;客户到店由核销员扫码,整张一次性核销。
      </p>

      <van-button type="primary" block round :loading="submitting" @click="submit">
        生成餐券
      </van-button>
    </div>

    <van-empty v-else description="暂无餐券派发权限" />

    <van-calendar
      v-model:show="showCalendar"
      :min-date="minDate"
      :max-date="maxDate"
      :default-date="expireDate"
      @confirm="onDateConfirm"
    />

    <van-popup
      v-model:show="showResult"
      position="bottom"
      round
      closeable
      :close-on-click-overlay="false"
      :style="{ maxHeight: '92%' }"
    >
      <div v-if="result" class="result">
        <div class="result__title">餐券已生成</div>
        <div class="result__sub">
          共 {{ result.peopleCount }} 人 · 有效期至 {{ formatDate(new Date(result.expireAt)) }}
        </div>
        <img :src="imageUrl" class="result__img" alt="餐券" />
        <div class="result__hint">长按上方图片保存,或直接发送给客户(微信中请长按识别/保存为图片)</div>
        <div class="result__actions">
          <van-button v-if="canShare" type="primary" block round @click="shareImage">分享图片</van-button>
          <van-button plain block round @click="showResult = false">完成</van-button>
        </div>
      </div>
    </van-popup>
  </div>
</template>

<style scoped lang="scss">
.voucher-issue {
  min-height: 100vh;
  background: #f5f6f8;
  padding-bottom: 24px;
}

.body {
  padding: 16px;
}

.center-tip {
  padding: 40px 0;
  text-align: center;
  color: #969799;
  font-size: 14px;
}

.card {
  background: #fff;
  border-radius: 14px;
  overflow: hidden;
}

.tips {
  margin: 14px 4px 20px;
  font-size: 12px;
  line-height: 1.6;
  color: #969799;
}

.result {
  padding: 20px 18px calc(20px + env(safe-area-inset-bottom));

  &__title {
    font-size: 18px;
    font-weight: 700;
    text-align: center;
    color: #1f2329;
  }

  &__sub {
    margin-top: 6px;
    text-align: center;
    font-size: 13px;
    color: #646a73;
  }

  &__img {
    display: block;
    width: 100%;
    max-height: 58vh;
    object-fit: contain;
    margin: 16px 0 8px;
    border-radius: 10px;
    background: #f2f3f5;
  }

  &__hint {
    font-size: 12px;
    color: #969799;
    text-align: center;
    line-height: 1.5;
  }

  &__actions {
    display: flex;
    flex-direction: column;
    gap: 10px;
    margin-top: 16px;
  }
}
</style>
