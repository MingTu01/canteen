<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { useRouter } from 'vue-router'
import { showConfirmDialog, showFailToast, showSuccessToast } from 'vant'
import { getMyIssued, oneVoucherPayload, voidVoucher } from '@/api/voucher'
import type { VoucherIssueResult, VoucherRecord } from '@/api/voucher'
import { composeVoucherImage } from '@/utils/voucherImage'

defineOptions({ name: 'VoucherMyIssued' })

const router = useRouter()

const activeTab = ref('all')
const tabStatus = ref<number | undefined>(undefined)
const list = ref<VoucherRecord[]>([])
const page = ref(1)
const loading = ref(false)
const finished = ref(false)
let requesting = false

async function onLoad(): Promise<void> {
  if (requesting) return
  requesting = true
  loading.value = true
  try {
    const res = await getMyIssued({ status: tabStatus.value, page: page.value, size: 10 })
    if (page.value === 1) {
      list.value = res.records ?? []
    } else {
      list.value = [...list.value, ...(res.records ?? [])]
    }
    page.value += 1
    finished.value = list.value.length >= (res.total ?? 0) || (res.records ?? []).length === 0
  } catch {
    finished.value = true
  } finally {
    loading.value = false
    requesting = false
  }
}

function onTabChange(name: string | number): void {
  const map: Record<string, number | undefined> = { all: undefined, valid: 0, redeemed: 1, voided: 2 }
  tabStatus.value = map[String(name)]
  list.value = []
  page.value = 1
  finished.value = false
  loading.value = false
  nextTick(() => onLoad())
}

function statusOf(r: VoucherRecord): { text: string; cls: string } {
  if (r.status === 1) return { text: '已核销', cls: 'is-info' }
  if (r.status === 2) return { text: '已作废', cls: 'is-muted' }
  if (r.expireAt && new Date(r.expireAt).getTime() < Date.now()) return { text: '已过期', cls: 'is-muted' }
  return { text: '有效', cls: 'is-ok' }
}

const isActionable = (r: VoucherRecord) => statusOf(r).text === '有效'

/* ---------- 重发图片 ---------- */
const showImage = ref(false)
const imageUrl = ref('')
const regenInfo = ref<VoucherIssueResult | null>(null)

async function regen(r: VoucherRecord): Promise<void> {
  try {
    const info = await oneVoucherPayload(r.id)
    regenInfo.value = info
    try {
      imageUrl.value = await composeVoucherImage({
        templateUrl: info.templateImageUrl,
        payload: info.payload,
        qrX: info.qrX,
        qrY: info.qrY,
        qrSize: info.qrSize,
      })
    } catch (err) {
      showFailToast(err instanceof Error ? err.message : '图片生成失败')
      return
    }
    showImage.value = true
  } catch {
    /* 拦截器已提示 */
  }
}

async function onVoid(r: VoucherRecord): Promise<void> {
  try {
    await showConfirmDialog({
      title: '作废餐券',
      message: `确认作废券码 ${r.voucherNo}?作废后不可恢复。`,
    })
  } catch {
    return
  }
  try {
    await voidVoucher(r.id)
    showSuccessToast('已作废')
    onTabChange(activeTab.value)
  } catch {
    /* 拦截器已提示 */
  }
}

function fmt(t?: string): string {
  return t ? t.replace('T', ' ').slice(0, 16) : '—'
}
</script>

<template>
  <div class="voucher-list">
    <van-nav-bar title="我的派发" left-arrow @click-left="router.back()" />

    <van-tabs v-model:active="activeTab" @change="onTabChange">
      <van-tab title="全部" name="all" />
      <van-tab title="有效" name="valid" />
      <van-tab title="已核销" name="redeemed" />
      <van-tab title="已作废" name="voided" />
    </van-tabs>

    <van-list
      v-model:loading="loading"
      :finished="finished"
      finished-text="没有更多了"
      @load="onLoad"
    >
      <div class="body">
        <div v-for="item in list" :key="item.id" class="item card">
          <div class="item__head">
            <span class="item__no">{{ item.voucherNo }}</span>
            <span class="item__status" :class="statusOf(item).cls">{{ statusOf(item).text }}</span>
          </div>
          <div class="item__meta">
            <span>人数:{{ item.peopleCount }} 人</span>
            <span>有效期至:{{ fmt(item.expireAt) }}</span>
          </div>
          <div class="item__meta">
            <span>派发时间:{{ fmt(item.createdAt) }}</span>
            <span v-if="item.redeemedByName">核销人:{{ item.redeemedByName }}</span>
          </div>
          <div v-if="isActionable(item)" class="item__actions">
            <van-button size="small" type="primary" plain round @click="regen(item)">重发图片</van-button>
            <van-button size="small" type="danger" plain round @click="onVoid(item)">作废</van-button>
          </div>
        </div>
      </div>
    </van-list>

    <van-empty v-if="finished && list.length === 0" description="暂无派发记录" />

    <van-popup
      v-model:show="showImage"
      position="bottom"
      round
      closeable
      :close-on-click-overlay="false"
      :style="{ maxHeight: '92%' }"
    >
      <div v-if="regenInfo" class="result">
        <div class="result__title">餐券图片</div>
        <div class="result__sub">共 {{ regenInfo.peopleCount }} 人 · {{ regenInfo.voucherNo }}</div>
        <img :src="imageUrl" class="result__img" alt="餐券" />
        <div class="result__hint">长按图片保存后发送给客户</div>
        <van-button type="primary" block round @click="showImage = false">完成</van-button>
      </div>
    </van-popup>
  </div>
</template>

<style scoped lang="scss">
.voucher-list {
  min-height: 100vh;
  background: #f5f6f8;
  padding-bottom: 24px;
}

.body {
  padding: 12px 16px;
}

.card {
  background: #fff;
  border-radius: 14px;
}

.item {
  padding: 14px 16px;
  margin-bottom: 12px;

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 8px;
  }

  &__no {
    font-size: 15px;
    font-weight: 700;
    color: #1f2329;
    letter-spacing: 0.5px;
    word-break: break-all;
  }

  &__status {
    flex-shrink: 0;
    font-size: 12px;
    padding: 2px 10px;
    border-radius: 999px;

    &.is-ok {
      background: #e8f7ee;
      color: #07c160;
    }

    &.is-info {
      background: #eef3ff;
      color: #0065fd;
    }

    &.is-muted {
      background: #f2f3f5;
      color: #969799;
    }
  }

  &__meta {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    font-size: 12px;
    color: #646a73;
    margin-top: 4px;
  }

  &__actions {
    display: flex;
    gap: 10px;
    margin-top: 12px;
  }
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
    margin-bottom: 14px;
  }
}
</style>
