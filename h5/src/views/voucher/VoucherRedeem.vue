<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { showFailToast, showSuccessToast } from 'vant'
import { getMyVoucherPermissions, redeemVoucher, verifyVoucher } from '@/api/voucher'
import type { VoucherPermissions, VoucherPreview } from '@/api/voucher'
import { isWechatBrowser, scanQrCode } from '@/utils/wechat'

defineOptions({ name: 'VoucherRedeem' })

const router = useRouter()
const loading = ref(true)
const perms = ref<VoucherPermissions | null>(null)
const scanning = ref(false)
const querying = ref(false)
const redeeming = ref(false)
const manualCode = ref('')
const preview = ref<VoucherPreview | null>(null)
const lastCode = ref('')
const redeemed = ref(false)

const wx = isWechatBrowser()

onMounted(async () => {
  try {
    perms.value = await getMyVoucherPermissions()
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
})

async function doScan(): Promise<void> {
  scanning.value = true
  try {
    const code = await scanQrCode()
    if (code) await query(code)
  } catch (err) {
    showFailToast(err instanceof Error ? err.message : '扫码失败')
  } finally {
    scanning.value = false
  }
}

async function queryManual(): Promise<void> {
  const code = manualCode.value.trim()
  if (!code) {
    showFailToast('请输入券码')
    return
  }
  await query(code)
}

async function query(code: string): Promise<void> {
  querying.value = true
  redeemed.value = false
  try {
    preview.value = await verifyVoucher(code)
    lastCode.value = code
  } catch {
    preview.value = null
  } finally {
    querying.value = false
  }
}

async function confirmRedeem(): Promise<void> {
  if (!preview.value?.canRedeem || !lastCode.value) return
  redeeming.value = true
  try {
    const r = await redeemVoucher(lastCode.value)
    preview.value = r
    redeemed.value = true
    showSuccessToast('核销成功')
  } catch {
    /* 拦截器已提示 */
  } finally {
    redeeming.value = false
  }
}

function reset(): void {
  preview.value = null
  lastCode.value = ''
  manualCode.value = ''
  redeemed.value = false
}

function fmt(t?: string): string {
  return t ? t.replace('T', ' ').slice(0, 16) : '—'
}
</script>

<template>
  <div class="voucher-redeem">
    <van-nav-bar title="核销餐券" left-arrow @click-left="router.back()" />

    <div v-if="loading" class="center-tip">加载中…</div>

    <div v-else-if="perms?.canVerify" class="body">
      <div class="scan-card">
        <van-button
          v-if="wx"
          type="primary"
          block
          round
          icon="scan"
          :loading="scanning"
          @click="doScan"
        >
          扫一扫核销
        </van-button>
        <p class="scan-card__hint">
          {{ wx ? '扫描客户出示的餐券二维码' : '当前非微信环境,请手动输入券码核销' }}
        </p>
      </div>

      <div class="manual">
        <van-field
          v-model="manualCode"
          label="券码"
          placeholder="手动输入客户券码"
          clearable
          @keyup.enter="queryManual"
        />
        <van-button type="default" block round :loading="querying" @click="queryManual">查询</van-button>
      </div>

      <div v-if="preview" class="preview card">
        <div class="preview__head">
          <span class="preview__no">{{ preview.voucherNo }}</span>
          <span class="preview__status" :class="{ 'preview__status--ok': preview.canRedeem }">
            {{ preview.statusText }}
          </span>
        </div>
        <van-cell title="派发人" :value="preview.issuerName || '—'" />
        <van-cell title="用餐人数" :value="`${preview.peopleCount} 人`" />
        <van-cell title="有效期至" :value="fmt(preview.expireAt)" />
        <van-cell v-if="preview.redeemedByName" title="核销人" :value="preview.redeemedByName" />
        <van-cell v-if="preview.redeemedAt" title="核销时间" :value="fmt(preview.redeemedAt)" />

        <div class="preview__actions">
          <van-button
            v-if="preview.canRedeem && !redeemed"
            type="primary"
            block
            round
            :loading="redeeming"
            @click="confirmRedeem"
          >
            确认核销({{ preview.peopleCount }} 人)
          </van-button>
          <van-button v-else-if="redeemed" type="success" block round disabled>已核销</van-button>
          <van-button plain block round @click="reset">继续核销</van-button>
        </div>
      </div>
    </div>

    <van-empty v-else description="暂无餐券核销权限" />
  </div>
</template>

<style scoped lang="scss">
.voucher-redeem {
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

.scan-card {
  background: #fff;
  border-radius: 14px;
  padding: 18px 16px 10px;
  margin-bottom: 14px;

  &__hint {
    margin: 10px 0 4px;
    text-align: center;
    font-size: 12px;
    color: #969799;
  }
}

.manual {
  background: #fff;
  border-radius: 14px;
  padding: 8px 16px 16px;
  margin-bottom: 14px;
}

.card {
  background: #fff;
  border-radius: 14px;
  overflow: hidden;
}

.preview {
  padding-top: 6px;

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 12px 16px 8px;
  }

  &__no {
    font-size: 15px;
    font-weight: 700;
    color: #1f2329;
    letter-spacing: 0.5px;
  }

  &__status {
    font-size: 12px;
    padding: 2px 10px;
    border-radius: 999px;
    background: #fdecec;
    color: #ee0a24;

    &--ok {
      background: #e8f7ee;
      color: #07c160;
    }
  }

  &__actions {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 14px 16px calc(16px + env(safe-area-inset-bottom));
  }
}
</style>
