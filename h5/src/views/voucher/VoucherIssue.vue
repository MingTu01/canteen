<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { showConfirmDialog, showFailToast, showSuccessToast } from 'vant'
import { Ticket, Users, CalendarDays, Send, ChevronRight } from 'lucide-vue-next'
import {
  getMyIssued,
  getMyVoucherPermissions,
  issueVoucher,
  oneVoucherPayload,
  voidVoucher,
} from '@/api/voucher'
import type { VoucherIssueResult, VoucherPermissions, VoucherRecord } from '@/api/voucher'
import { composeVoucherImage, preloadVoucherTemplate } from '@/utils/voucherImage'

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
const peopleOptions = computed(() => Array.from({ length: maxPeople.value }, (_, i) => i + 1))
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
function fmt(t?: string): string {
  return t ? t.replace('T', ' ').slice(0, 16) : '—'
}

onMounted(async () => {
  try {
    perms.value = await getMyVoucherPermissions()
    if (!perms.value?.canIssue) {
      router.replace('/profile')
      return
    }
    expireDate.value = endOfDay(addDays(new Date(), perms.value.config.defaultValidDays || 7))
    // 预热背景图:生成时无需再等网络
    preloadVoucherTemplate(perms.value.config.templateImageUrl)
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
  onTabChange('all')
})

function onDateConfirm(v: Date | Date[]): void {
  const d = Array.isArray(v) ? v[0] : v
  if (d) expireDate.value = endOfDay(d)
  showCalendar.value = false
}

function pickPeople(n: number): void {
  form.peopleCount = n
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
    imageUrl.value = await composeVoucherImage({
      templateUrl: r.templateImageUrl,
      payload: r.payload,
      qrX: r.qrX,
      qrY: r.qrY,
      qrSize: r.qrSize,
      qrStyle: r.qrStyle,
      qrEyeStyle: r.qrEyeStyle,
      qrLevel: r.qrLevel,
      qrGradient: r.qrGradient,
      qrGradientColor: r.qrGradientColor,
      qrMargin: r.qrMargin,
      qrDarkColor: r.qrDarkColor,
      qrLightColor: r.qrLightColor,
      qrLogoUrl: r.qrLogoUrl,
      voucherNo: r.voucherNo,
      peopleCount: r.peopleCount,
      codeBgColor: r.codeBgColor,
      codeTextColor: r.codeTextColor,
      peopleX: r.peopleX,
      peopleY: r.peopleY,
      peopleFont: r.peopleFont,
      peopleFontFamily: r.peopleFontFamily,
      peopleBold: r.peopleBold,
      peopleVisible: r.peopleVisible,
      peopleColor: r.peopleColor,
      peopleBgColor: r.peopleBgColor,
      codeX: r.codeX,
      codeY: r.codeY,
      codeFont: r.codeFont,
      codeFontFamily: r.codeFontFamily,
      codeBold: r.codeBold,
      codeVisible: r.codeVisible,
    })
    showResult.value = true
    showSuccessToast('餐券已生成')
    onTabChange(activeTab.value)
  } catch (err) {
    if (err instanceof Error) showFailToast(err.message)
  } finally {
    submitting.value = false
  }
}

async function copyText(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text)
    showSuccessToast('券码已复制')
  } catch {
    showFailToast('复制失败，请手动长按选择')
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

/* ==================== 派发记录(内嵌) ==================== */
const activeTab = ref('all')
const tabStatus = ref<number | undefined>(undefined)
/** 派发记录默认只看当天 */
const todayOnly = ref(true)
const list = ref<VoucherRecord[]>([])
const page = ref(1)
const listLoading = ref(false)
const finished = ref(false)
let requesting = false

function localDateStr(): string {
  const d = new Date()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${m}-${day}`
}

async function onLoad(): Promise<void> {
  if (requesting) return
  requesting = true
  listLoading.value = true
  try {
    const res = await getMyIssued({
      status: tabStatus.value,
      date: todayOnly.value ? localDateStr() : undefined,
      page: page.value,
      size: 10,
    })
    if (page.value === 1) list.value = res.records ?? []
    else list.value = [...list.value, ...(res.records ?? [])]
    page.value += 1
    finished.value = list.value.length >= (res.total ?? 0) || (res.records ?? []).length === 0
  } catch {
    finished.value = true
  } finally {
    listLoading.value = false
    requesting = false
  }
}

const TABS = [
  { name: 'all', label: '全部' },
  { name: 'valid', label: '有效' },
  { name: 'redeemed', label: '已核销' },
  { name: 'voided', label: '已作废' },
]

function onTabChange(name: string | number): void {
  activeTab.value = String(name)
  const map: Record<string, number | undefined> = { all: undefined, valid: 0, redeemed: 1, voided: 2 }
  tabStatus.value = map[String(name)]
  list.value = []
  page.value = 1
  finished.value = false
  listLoading.value = false
  nextTick(() => onLoad())
}

function setToday(v: boolean): void {
  if (todayOnly.value === v) return
  todayOnly.value = v
  onTabChange(activeTab.value)
}

function statusOf(r: VoucherRecord): { text: string; cls: string } {
  if (r.status === 1) return { text: '已核销', cls: 'is-info' }
  if (r.status === 2) return { text: '已作废', cls: 'is-muted' }
  if (r.expireAt && new Date(r.expireAt).getTime() < Date.now()) return { text: '已过期', cls: 'is-muted' }
  return { text: '有效', cls: 'is-ok' }
}
const isActionable = (r: VoucherRecord) => statusOf(r).text === '有效'

const showRegen = ref(false)
const regenImage = ref('')
const regenInfo = ref<VoucherIssueResult | null>(null)

async function regen(r: VoucherRecord): Promise<void> {
  try {
    const info = await oneVoucherPayload(r.id)
    regenInfo.value = info
    regenImage.value = await composeVoucherImage({
      templateUrl: info.templateImageUrl,
      payload: info.payload,
      qrX: info.qrX,
      qrY: info.qrY,
      qrSize: info.qrSize,
      qrStyle: info.qrStyle,
      qrEyeStyle: info.qrEyeStyle,
      qrLevel: info.qrLevel,
      qrGradient: info.qrGradient,
      qrGradientColor: info.qrGradientColor,
      qrMargin: info.qrMargin,
      qrDarkColor: info.qrDarkColor,
      qrLightColor: info.qrLightColor,
      qrLogoUrl: info.qrLogoUrl,
      voucherNo: info.voucherNo,
      peopleCount: info.peopleCount,
      codeBgColor: info.codeBgColor,
      codeTextColor: info.codeTextColor,
      peopleX: info.peopleX,
      peopleY: info.peopleY,
      peopleFont: info.peopleFont,
      peopleFontFamily: info.peopleFontFamily,
      peopleBold: info.peopleBold,
      peopleVisible: info.peopleVisible,
      peopleColor: info.peopleColor,
      peopleBgColor: info.peopleBgColor,
      codeX: info.codeX,
      codeY: info.codeY,
      codeFont: info.codeFont,
      codeFontFamily: info.codeFontFamily,
      codeBold: info.codeBold,
      codeVisible: info.codeVisible,
    })
    showRegen.value = true
  } catch (err) {
    if (err instanceof Error) showFailToast(err.message)
  }
}

async function onVoid(r: VoucherRecord): Promise<void> {
  try {
    await showConfirmDialog({ title: '作废餐券', message: `确认作废券码 ${r.voucherNo}?作废后不可恢复。` })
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
</script>

<template>
  <div class="voucher-issue">
    <van-nav-bar title="派发餐券" left-arrow @click-left="router.back()" />

    <div v-if="loading" class="center-tip">加载中…</div>

    <div v-else class="body">
      <!-- 顶部说明卡 -->
      <div class="hero">
        <div class="hero__icon"><Ticket :size="22" /></div>
        <div class="hero__text">
          <h3>客户用餐资格</h3>
          <p>选择人数即可生成带二维码的餐券图片,直接发给客户</p>
        </div>
        <span class="hero__badge">最多 {{ maxPeople }} 人</span>
      </div>

      <!-- 表单 -->
      <div class="card">
        <div class="section-title"><Users :size="16" /><span>用餐人数</span><em>单张最多 {{ maxPeople }} 人</em></div>
        <div class="people">
          <button
            v-for="n in peopleOptions"
            :key="n"
            type="button"
            class="people__item"
            :class="{ 'is-active': form.peopleCount === n }"
            @click="pickPeople(n)"
          >
            {{ n }}
          </button>
        </div>

        <button type="button" class="row" @click="showCalendar = true">
          <span class="row__label"><CalendarDays :size="16" />有效期至</span>
          <span class="row__value">{{ expireText }}<ChevronRight /></span>
        </button>
        <van-field v-model="form.remark" label="备注" placeholder="选填,如客户单位名称" maxlength="50" class="remark" />

        <van-button class="submit" type="primary" block round :loading="submitting" @click="submit">
          <Send :size="16" class="submit__icon" />
          {{ submitting ? '生成中…' : '生成餐券' }}
        </van-button>
      </div>

      <!-- 派发记录 -->
      <div class="records">
        <div class="records__head">
          <span class="records__title">派发记录</span>
          <div class="records__head-right">
            <button
              type="button"
              class="records__filter"
              :class="{ 'is-active': todayOnly }"
              @click="setToday(true)"
            >
              今天
            </button>
            <button
              type="button"
              class="records__filter"
              :class="{ 'is-active': !todayOnly }"
              @click="setToday(false)"
            >
              全部
            </button>
            <span class="records__count">{{ list.length }} 条</span>
          </div>
        </div>
        <div class="seg">
          <button
            v-for="t in TABS"
            :key="t.name"
            type="button"
            class="seg__item"
            :class="{ 'is-active': activeTab === t.name }"
            @click="onTabChange(t.name)"
          >
            {{ t.label }}
          </button>
        </div>

        <van-list v-model:loading="listLoading" :finished="finished" finished-text="没有更多了" @load="onLoad">
          <div v-for="item in list" :key="item.id" class="rec">
            <div class="rec__main">
              <div class="rec__people">{{ item.peopleCount }}<small>人</small></div>
              <div class="rec__info">
                <div class="rec__no">{{ item.voucherNo }}</div>
                <div class="rec__date">有效期至 {{ fmt(item.expireAt) }}</div>
                <div class="rec__date">
                  派发 {{ fmt(item.createdAt) }}
                  <template v-if="item.redeemedByName"> · 核销人 {{ item.redeemedByName }}</template>
                </div>
                <div v-if="item.remark" class="rec__remark">备注：{{ item.remark }}</div>
              </div>
              <span class="rec__status" :class="statusOf(item).cls">{{ statusOf(item).text }}</span>
            </div>
            <div v-if="isActionable(item)" class="rec__actions">
              <van-button size="small" type="primary" plain round @click="regen(item)">重发图片</van-button>
              <van-button size="small" type="danger" plain round @click="onVoid(item)">作废</van-button>
            </div>
          </div>
        </van-list>
        <van-empty v-if="finished && list.length === 0" description="暂无派发记录" image-size="80" />
      </div>
    </div>

    <van-calendar
      v-model:show="showCalendar"
      :min-date="minDate"
      :max-date="maxDate"
      :default-date="expireDate"
      @confirm="onDateConfirm"
    />

    <!-- 生成结果 -->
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
        <div class="result__sub">共 {{ result.peopleCount }} 人 · 有效期至 {{ formatDate(new Date(result.expireAt)) }}</div>
        <div class="result__code">
          <span>券码 {{ result.voucherNo }}</span>
          <button type="button" @click="copyText(result.voucherNo)">复制</button>
        </div>
        <img :src="imageUrl" class="result__img" alt="餐券" />
        <div class="result__hint">长按图片保存后发送给客户(微信中可长按保存/转发)</div>
        <div class="result__actions">
          <van-button v-if="canShare" type="primary" block round @click="shareImage">分享图片</van-button>
          <van-button plain block round @click="showResult = false">完成</van-button>
        </div>
      </div>
    </van-popup>

    <!-- 重发图片 -->
    <van-popup
      v-model:show="showRegen"
      position="bottom"
      round
      closeable
      :close-on-click-overlay="false"
      :style="{ maxHeight: '92%' }"
    >
      <div v-if="regenInfo" class="result">
        <div class="result__title">餐券图片</div>
        <div class="result__sub">共 {{ regenInfo.peopleCount }} 人 · {{ regenInfo.voucherNo }}</div>
        <div class="result__code">
          <span>券码 {{ regenInfo.voucherNo }}</span>
          <button type="button" @click="copyText(regenInfo.voucherNo)">复制</button>
        </div>
        <img :src="regenImage" class="result__img" alt="餐券" />
        <div class="result__hint">长按图片保存后发送给客户</div>
        <van-button type="primary" block round @click="showRegen = false">完成</van-button>
      </div>
    </van-popup>
  </div>
</template>

<style scoped lang="scss">
.voucher-issue {
  min-height: 100vh;
  background: #f4f5f7;
  padding-bottom: 28px;
}

.body {
  padding: 14px 14px 0;
}

.center-tip {
  padding: 48px 0;
  text-align: center;
  color: #969799;
  font-size: 14px;
}

.hero {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 18px;
  border-radius: 18px;
  overflow: hidden;
  color: #fff;
  background: linear-gradient(120deg, #ff9a52 0%, #ff6b2c 62%, #ff5a1f 100%);
  box-shadow: 0 10px 24px rgba(255, 107, 44, 0.24);

  &::after {
    content: '';
    position: absolute;
    right: -44px;
    top: -44px;
    width: 148px;
    height: 148px;
    border-radius: 50%;
    background: rgba(255, 255, 255, 0.12);
  }

  &__icon {
    width: 44px;
    height: 44px;
    border-radius: 13px;
    background: rgba(255, 255, 255, 0.22);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }

  &__text {
    flex: 1;
    min-width: 0;

    h3 {
      margin: 0;
      font-size: 17px;
      font-weight: 700;
      letter-spacing: 0.2px;
    }

    p {
      margin: 5px 0 0;
      font-size: 12px;
      line-height: 1.55;
      opacity: 0.9;
    }
  }

  &__badge {
    position: relative;
    z-index: 1;
    flex-shrink: 0;
    padding: 4px 10px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.2);
    font-size: 11px;
    font-weight: 600;
    white-space: nowrap;
  }
}

.card {
  margin-top: 14px;
  background: #fff;
  border-radius: 16px;
  padding: 16px;
}

.section-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 14px;
  font-weight: 600;
  color: #1f2329;

  em {
    margin-left: auto;
    font-style: normal;
    font-size: 12px;
    font-weight: 400;
    color: #969799;
  }
}

.people {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
  margin: 14px 0 8px;

  &__item {
    position: relative;
    height: 46px;
    border-radius: 12px;
    border: 1px solid #e8eaee;
    background: #fafbfc;
    color: #1f2329;
    font-size: 17px;
    font-weight: 600;
    transition: all 0.15s;

    &.is-active {
      border-color: #ff6b2c;
      background: #fff4ee;
      color: #ff6b2c;
      box-shadow: 0 4px 10px rgba(255, 107, 44, 0.16);

      &::after {
        content: '';
        position: absolute;
        right: 6px;
        top: 6px;
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: #ff6b2c;
      }
    }
  }
}

.row {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 0;
  border: none;
  border-top: 1px solid #f2f3f5;
  background: transparent;
  font-size: 14px;

  &__label {
    display: flex;
    align-items: center;
    gap: 6px;
    color: #1f2329;
  }

  &__value {
    display: flex;
    align-items: center;
    gap: 2px;
    color: #646a73;
  }
}

.remark {
  padding-left: 0;
  padding-right: 0;
  border-top: 1px solid #f2f3f5;
}

.submit {
  margin-top: 16px;
  height: 46px;
  font-size: 16px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
}

.records {
  margin-top: 24px;
}

.records__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin: 0 4px 10px;
}

.records__title {
  font-size: 16px;
  font-weight: 700;
  color: #1f2329;
}

.records__count {
  font-size: 12px;
  color: #a9afb8;
}

.records__head-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.records__filter {
  padding: 2px 10px;
  border: 1px solid #e5e6eb;
  border-radius: 999px;
  background: #fff;
  font-size: 12px;
  color: #6b7280;
  line-height: 18px;
}

.records__filter.is-active {
  border-color: var(--van-primary-color, #0065fd);
  background: rgba(0, 101, 253, 0.08);
  color: var(--van-primary-color, #0065fd);
  font-weight: 600;
}

.rec__remark {
  margin-top: 2px;
  font-size: 12px;
  color: #6b7280;
  word-break: break-all;
}

.seg {
  display: flex;
  gap: 6px;
  padding: 4px;
  margin-bottom: 12px;
  background: #eceef2;
  border-radius: 12px;

  &__item {
    flex: 1;
    height: 32px;
    border: none;
    border-radius: 9px;
    background: transparent;
    font-size: 13px;
    color: #66707c;
    transition: all 0.15s;

    &.is-active {
      background: #fff;
      color: #1f2329;
      font-weight: 600;
      box-shadow: 0 1px 3px rgba(16, 24, 40, 0.1);
    }
  }
}

.rec {
  background: #fff;
  border-radius: 16px;
  padding: 14px 16px;
  margin-top: 10px;
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.03);

  &__main {
    display: flex;
    align-items: center;
    gap: 12px;
  }

  &__people {
    width: 46px;
    height: 46px;
    flex-shrink: 0;
    border-radius: 12px;
    background: #f2fbf5;
    color: #07c160;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 1px;
    font-size: 20px;
    font-weight: 800;

    small {
      font-size: 10px;
      font-weight: 500;
    }
  }

  &__info {
    flex: 1;
    min-width: 0;
  }

  &__no {
    font-size: 14px;
    font-weight: 700;
    color: #1f2329;
    letter-spacing: 0.3px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  &__status {
    flex-shrink: 0;
    align-self: flex-start;
    font-size: 11px;
    padding: 3px 9px;
    border-radius: 999px;
    white-space: nowrap;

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

  &__date {
    margin-top: 3px;
    font-size: 11px;
    color: #969ca6;
  }

  &__actions {
    display: flex;
    gap: 10px;
    margin-top: 12px;
    padding-top: 10px;
    border-top: 1px solid #f3f4f6;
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

  &__code {
    margin: 10px auto 0;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    font-size: 13px;
    color: #1f2329;
    background: #f4f5f7;
    border-radius: 999px;
    padding: 8px 14px;
    width: fit-content;

    button {
      border: none;
      background: transparent;
      color: #ff6b2c;
      font-size: 13px;
      font-weight: 600;
      padding: 0;
    }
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
