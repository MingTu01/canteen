<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { showFailToast, showSuccessToast } from 'vant'
import { BrowserMultiFormatReader } from '@zxing/browser'
import type { IScannerControls } from '@zxing/browser'
import { getDailyRedeemRecords, getMyVoucherPermissions, redeemVoucher, verifyVoucher } from '@/api/voucher'
import type { VoucherDailySummary, VoucherPermissions, VoucherPreview } from '@/api/voucher'
import { isWechatBrowser, scanQrCode } from '@/utils/wechat'

defineOptions({ name: 'VoucherRedeem' })

interface ScanCard {
  key: string
  code: string
  voucherNo: string
  issuerName: string
  peopleCount: number
  expireAt: string
  statusText: string
  tone: 'ok' | 'bad'
  mode: 'auto' | 'manual'
  committed: boolean
  detail: string
}

interface HistoryItem {
  key: string
  voucherNo: string
  issuerName: string
  peopleCount: number
  statusText: string
  tone: 'ok' | 'bad'
  time: string
}

const AUTO_SECONDS = 3
const FLOAT_EXTRA_MS = 2000 // 3 秒倒计时结束后再浮空 2 秒,合计 5 秒
const SAME_CODE_MS = 5000
const REDEEMED_IGNORE_MS = 30000

const router = useRouter()
const loading = ref(true)
const perms = ref<VoucherPermissions | null>(null)
const videoEl = ref<HTMLVideoElement | null>(null)
const cameraError = ref('')
const cameraStarted = ref(false)
const starting = ref(false)
const processing = ref(false)
const card = ref<ScanCard | null>(null)
const countdown = ref(0)
const history = ref<HistoryItem[]>([])
const manualOpen = ref(false)
const manualCode = ref('')
// 扫码情况弹窗(默认今日,可选历史日期)
const summaryOpen = ref(false)
const calendarOpen = ref(false)
const summaryLoading = ref(false)
const summaryDate = ref(todayKey())
const summary = ref<VoucherDailySummary | null>(null)

const wx = isWechatBrowser()
// 250ms 扫描一次,比默认 500ms 更快识别
const reader = new BrowserMultiFormatReader(undefined, { delayBetweenScanAttempts: 250 })
let controls: IScannerControls | null = null
let trackRef: MediaStreamTrack | null = null
let lastTapAt = 0
const zoomLevel = ref(1)
const zoomCapMax = ref(1)
const cssZoom = ref(1)
const zoomSupported = ref(false)

// 软件变焦:裁剪画面中心区域后再送识别,是真实提升识别效果(不依赖设备变焦能力)
const roiReader = new BrowserMultiFormatReader(undefined, { delayBetweenScanAttempts: 250 })
const roiCanvas = document.createElement('canvas')
const ROI_STEPS = [1, 0.72, 0.5]
let roiTimer: number | null = null
let roiCrop = 1
let roiStepIndex = 0
let roiLastHitAt = Date.now()

// 提示音:iOS 需在用户手势里解锁音频上下文
let audioCtx: AudioContext | null = null
let dayRollTimer: number | null = null
let currentDay = todayKey()
let countdownTimer: number | null = null
let hideTimer: number | null = null
let lastScanCode = ''
let lastScanAt = 0
const recentRedeemed = new Map<string, number>()

onMounted(async () => {
  try {
    perms.value = await getMyVoucherPermissions()
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
  if (perms.value?.canVerify) {
    void loadHistory()
    // 0 点自动切到新的一天
    dayRollTimer = window.setInterval(() => {
      const key = todayKey()
      if (key !== currentDay) {
        currentDay = key
        void loadHistory()
        if (summaryOpen.value) {
          summaryDate.value = key
          void loadSummary()
        }
      }
    }, 30000)
    document.addEventListener('visibilitychange', onVisible)
    // 不自动开启摄像头:微信/浏览器要求由用户手势触发,否则会被静默拒绝
    if (!window.isSecureContext) {
      cameraError.value = '当前页面不是 HTTPS，浏览器会禁止调用摄像头'
    } else if (!navigator.mediaDevices?.getUserMedia) {
      cameraError.value =
        '当前浏览器不支持网页摄像头（iPhone 微信常见），请使用微信扫一扫或手动输入券码'
    }
  } else {
    router.replace('/profile')
  }
})

onBeforeUnmount(() => {
  stopCamera()
  clearTimers()
  if (dayRollTimer !== null) window.clearInterval(dayRollTimer)
  document.removeEventListener('visibilitychange', onVisible)
})

function onVisible(): void {
  if (document.visibilityState !== 'visible') return
  const key = todayKey()
  if (key !== currentDay) {
    currentDay = key
    void loadHistory()
  }
}

async function startCamera(): Promise<void> {
  if (!videoEl.value || starting.value) return
  if (!window.isSecureContext) {
    cameraError.value = '当前页面不是 HTTPS，浏览器会禁止调用摄像头'
    return
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    cameraError.value = '当前浏览器不支持网页摄像头（iPhone 微信常见），请使用微信扫一扫或手动输入券码'
    return
  }
  starting.value = true
  cameraError.value = ''
  ensureAudio()
  const onResult = (result: { getText: () => string } | null | undefined): void => {
    if (result) onDecoded(result.getText())
  }
  try {
    controls = await reader.decodeFromConstraints(
      {
        video: {
          facingMode: { ideal: 'environment' },
          // 请求更高分辨率,小二维码也能识别
          width: { ideal: 1920 },
          height: { ideal: 1080 },
        },
        audio: false,
      },
      videoEl.value,
      onResult,
    )
    cameraStarted.value = true
  } catch (err) {
    try {
      // 后置摄像头不可用时退回任意摄像头
      controls = await reader.decodeFromConstraints({ video: true, audio: false }, videoEl.value, onResult)
      cameraStarted.value = true
    } catch (err2) {
      cameraError.value = explainCameraError(err2, err)
    }
  } finally {
    starting.value = false
  }
  if (cameraStarted.value) {
    startRoiLoop()
    void setupTrack()
  }
}

/** 独立识别循环:取画面中心区域放大后识别,弱设备/远距离也能扫到 */
function startRoiLoop(): void {
  stopRoiLoop()
  roiCrop = 1
  roiStepIndex = 0
  roiLastHitAt = Date.now()
  cssZoom.value = 1
  roiTimer = window.setInterval(() => void decodeRoi(), 220)
}

function stopRoiLoop(): void {
  if (roiTimer) {
    window.clearInterval(roiTimer)
    roiTimer = null
  }
}

function decodeRoi(): void {
  const video = videoEl.value
  if (!video || !video.videoWidth) return
  if (processing.value || card.value) return
  // 设备支持硬件变焦时画面本身已被放大,无需再裁切
  if (zoomSupported.value && zoomLevel.value > 1.2) return
  // 2.5 秒没扫到就逐级收紧取景区域(真实裁切,越近越清晰)
  if (Date.now() - roiLastHitAt > 2500 && roiStepIndex < ROI_STEPS.length - 1) {
    roiStepIndex += 1
    roiCrop = ROI_STEPS[roiStepIndex]
    cssZoom.value = Number((1 / roiCrop).toFixed(2))
  }
  const vw = video.videoWidth
  const vh = video.videoHeight
  const size = Math.floor(Math.min(vw, vh) * roiCrop)
  if (size <= 0) return
  const sx = Math.floor((vw - size) / 2)
  const sy = Math.floor((vh - size) / 2)
  // 放大到 720~960,保证二维码模块有足够像素
  const out = Math.min(960, Math.max(size, 720))
  roiCanvas.width = out
  roiCanvas.height = out
  const ctx = roiCanvas.getContext('2d')
  if (!ctx) return
  ctx.drawImage(video, sx, sy, size, size, 0, 0, out, out)
  try {
    const result = roiReader.decodeFromCanvas(roiCanvas)
    if (result) onDecoded(result.getText())
  } catch {
    /* 未识别到二维码,继续下一帧 */
  }
}

/** 开启连续对焦 + 自动放大,并记录硬件变焦能力 */
async function setupTrack(): Promise<void> {
  const stream = videoEl.value?.srcObject as MediaStream | null
  const track = stream?.getVideoTracks?.()[0] || null
  trackRef = track
  if (!track) return
  const caps = (track.getCapabilities?.() || {}) as {
    zoom?: { min?: number; max?: number }
    focusMode?: string[]
  }
  try {
    const advanced: Record<string, unknown>[] = []
    if (caps.focusMode?.includes('continuous')) advanced.push({ focusMode: 'continuous' })
    if (caps.zoom?.max && caps.zoom.max > 1) {
      zoomCapMax.value = caps.zoom.max
      zoomSupported.value = true
      // 自动放大到 1.6 倍(不超过设备上限),提升远距离识别率
      const target = Math.min(Math.max(caps.zoom.min || 1, 1.6), caps.zoom.max)
      advanced.push({ zoom: target })
      zoomLevel.value = target
    }
    if (advanced.length) {
      await track.applyConstraints({ advanced } as unknown as MediaTrackConstraints)
    }
  } catch {
    /* 部分机型不支持这些约束,忽略 */
  }
  if (!zoomSupported.value) {
    // 不支持硬件变焦时,默认放大画面帮助对准
    cssZoom.value = 1.6
  }
}

/** 双击画面:1x / 2x 切换 */
function onScannerTap(): void {
  const now = Date.now()
  if (now - lastTapAt > 300) {
    lastTapAt = now
    return
  }
  lastTapAt = 0
  void toggleZoom()
}

async function toggleZoom(): Promise<void> {
  const next = zoomSupported.value ? (zoomLevel.value > 1.2 ? 1 : 2) : cssZoom.value > 1.2 ? 1 : 1.8
  if (zoomSupported.value && trackRef) {
    const value = Math.min(next, zoomCapMax.value)
    try {
      await trackRef.applyConstraints({ advanced: [{ zoom: value }] } as unknown as MediaTrackConstraints)
      zoomLevel.value = value
      return
    } catch {
      /* 失败则退回 CSS 放大 */
      zoomSupported.value = false
    }
  }
  cssZoom.value = next
  roiCrop = next > 1.2 ? 0.5 : 1
  roiStepIndex = next > 1.2 ? ROI_STEPS.length - 1 : 0
  roiLastHitAt = Date.now()
}

const videoStyle = computed(() => ({
  transform: `scale(${cssZoom.value})`,
}))

function stopCamera(): void {
  try {
    controls?.stop()
  } catch {
    /* ignore */
  }
  controls = null
  trackRef = null
  stopRoiLoop()
  roiCrop = 1
  roiStepIndex = 0
  zoomLevel.value = 1
  zoomCapMax.value = 1
  zoomSupported.value = false
  cssZoom.value = 1
  cameraStarted.value = false
}

function explainCameraError(err: unknown, firstErr?: unknown): string {
  const name = (err as { name?: string } | null)?.name || ''
  const firstName = (firstErr as { name?: string } | null)?.name || ''
  const suffix = name || firstName ? `（${name || firstName}）` : ''
  if (name === 'NotAllowedError' || firstName === 'NotAllowedError') {
    return `摄像头权限被拒绝，请在浏览器/微信设置中允许访问摄像头${suffix}`
  }
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return `未检测到可用摄像头${suffix}`
  if (name === 'NotSupportedError' || name === 'SecurityError' || name === 'TypeError') {
    return `当前环境不支持网页摄像头（iPhone 微信常见），请使用微信扫一扫或手动输入券码${suffix}`
  }
  if (name === 'NotReadableError' || name === 'AbortError') {
    return `摄像头被其他应用占用或启动失败，请关闭相机类应用后重试${suffix}`
  }
  return `摄像头不可用，请使用手动输入券码或微信扫一扫${suffix}`
}

function isBlocked(): boolean {
  if (processing.value) return true
  if (card.value && card.value.mode === 'manual') return true
  if (card.value && !card.value.committed) return true
  return false
}

function onDecoded(raw: string): void {
  const code = (raw || '').trim()
  if (!code || isBlocked()) return
  const now = Date.now()
  const redeemedAt = recentRedeemed.get(code)
  if (redeemedAt && now - redeemedAt < REDEEMED_IGNORE_MS) return
  if (code === lastScanCode && now - lastScanAt < SAME_CODE_MS) return
  lastScanCode = code
  lastScanAt = now
  roiLastHitAt = now
  void handleCode(code)
}

async function handleCode(code: string): Promise<void> {
  processing.value = true
  if (card.value?.committed) commitCardToHistory(card.value)
  card.value = null
  clearTimers()
  try {
    const p = await verifyVoucher(code)
    if (p.canRedeem) {
      beep(true)
      card.value = {
        key: `${code}-${Date.now()}`,
        code,
        voucherNo: p.voucherNo,
        issuerName: p.issuerName,
        peopleCount: p.peopleCount,
        expireAt: p.expireAt,
        statusText: '待核销',
        tone: 'ok',
        mode: 'auto',
        committed: false,
        detail: '',
      }
      startCountdown()
    } else {
      beep(false)
      card.value = buildInvalidCard(code, p)
    }
  } catch {
    beep(false)
    card.value = {
      key: `${code}-${Date.now()}`,
      code,
      voucherNo: code,
      issuerName: '—',
      peopleCount: 0,
      expireAt: '',
      statusText: '查询失败',
      tone: 'bad',
      mode: 'manual',
      committed: true,
      detail: '无法识别该券码，请核对后重试',
    }
  } finally {
    if (!card.value || card.value.mode === 'manual') processing.value = false
  }
}

function buildInvalidCard(code: string, p: VoucherPreview): ScanCard {
  let detail = ''
  if (p.redeemedByName) {
    detail = `已被 ${p.redeemedByName} 于 ${fmt(p.redeemedAt)} 核销`
  } else if (p.voidReason) {
    detail = `作废原因：${p.voidReason}`
  }
  return {
    key: `${code}-${Date.now()}`,
    code,
    voucherNo: p.voucherNo,
    issuerName: p.issuerName,
    peopleCount: p.peopleCount,
    expireAt: p.expireAt,
    statusText: p.statusText || '不可核销',
    tone: 'bad',
    mode: 'manual',
    committed: true,
    detail,
  }
}

function startCountdown(): void {
  countdown.value = AUTO_SECONDS
  countdownTimer = window.setInterval(() => {
    countdown.value -= 1
    if (countdown.value <= 0) {
      clearCountdown()
      void doAutoRedeem()
    }
  }, 1000)
}

async function doAutoRedeem(): Promise<void> {
  const current = card.value
  if (!current || current.mode !== 'auto') return
  try {
    const r = await redeemVoucher(current.code)
    current.voucherNo = r.voucherNo
    current.statusText = '已核销'
    current.tone = 'ok'
    recentRedeemed.set(current.code, Date.now())
    showSuccessToast('核销成功')
  } catch {
    current.statusText = '核销失败'
    current.tone = 'bad'
    current.mode = 'manual'
    current.detail = '核销未完成，请确认后重试'
    current.committed = true
    processing.value = false
    return
  }
  current.committed = true
  processing.value = false
  hideTimer = window.setTimeout(() => {
    if (card.value && card.value.key === current.key) {
      commitCardToHistory(current)
      card.value = null
    }
  }, FLOAT_EXTRA_MS)
}

function closeCard(): void {
  if (!card.value) return
  const current = card.value
  if (current.mode === 'manual' && current.tone === 'bad') {
    recentRedeemed.set(current.code, Date.now() - REDEEMED_IGNORE_MS + SAME_CODE_MS)
  }
  commitCardToHistory(current)
  card.value = null
  clearTimers()
  processing.value = false
}

function commitCardToHistory(c: ScanCard): void {
  // 记录以后端当日核销数据为准,本地不再维护,重新进入也不会丢
  if (c.tone === 'ok') void loadHistory()
}

function todayKey(): string {
  const d = new Date()
  const p = (n: number): string => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

/** 拉取当天核销记录(0 点后自动切换为新的一天) */
async function loadHistory(): Promise<void> {
  if (!perms.value?.canVerify) return
  try {
    const data = await getDailyRedeemRecords()
    currentDay = data.date || todayKey()
    history.value = (data.records || []).map((r, idx) => ({
      key: `${r.voucherNo}-${idx}`,
      voucherNo: r.voucherNo,
      issuerName: r.issuerName,
      peopleCount: r.peopleCount,
      statusText: '已核销',
      tone: 'ok' as const,
      time: r.redeemedAt ? r.redeemedAt.replace('T', ' ').slice(11, 19) : '',
    })).reverse()
  } catch {
    /* 拦截器已提示 */
  }
}

function openSummary(): void {
  summaryDate.value = currentDay
  summaryOpen.value = true
  void loadSummary()
}

async function loadSummary(): Promise<void> {
  summaryLoading.value = true
  try {
    summary.value = await getDailyRedeemRecords(summaryDate.value)
  } catch {
    summary.value = null
  } finally {
    summaryLoading.value = false
  }
}

function onPickDate(value: Date | Date[]): void {
  const d = Array.isArray(value) ? value[0] : value
  const p = (n: number): string => String(n).padStart(2, '0')
  summaryDate.value = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
  calendarOpen.value = false
  void loadSummary()
}

function summaryLabel(): string {
  return summaryDate.value === currentDay ? '今日' : summaryDate.value.slice(5)
}

/** 识别到券时的提示音 + 震动,避免只靠画面判断有没有扫到 */
function ensureAudio(): void {
  try {
    if (!audioCtx) {
      const Ctor = window.AudioContext
        || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
      if (Ctor) audioCtx = new Ctor()
    }
    void audioCtx?.resume()
  } catch {
    /* 不支持音频则只震动 */
  }
}

function beep(ok: boolean): void {
  try {
    const ctx = audioCtx
    if (ctx) {
      const t = ctx.currentTime
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.connect(gain)
      gain.connect(ctx.destination)
      gain.gain.setValueAtTime(ok ? 0.14 : 0.1, t)
      if (ok) {
        osc.type = 'sine'
        osc.frequency.setValueAtTime(880, t)
        osc.frequency.setValueAtTime(1320, t + 0.1)
      } else {
        osc.type = 'square'
        osc.frequency.setValueAtTime(240, t)
      }
      gain.gain.exponentialRampToValueAtTime(0.001, t + (ok ? 0.3 : 0.25))
      osc.start(t)
      osc.stop(t + (ok ? 0.32 : 0.27))
    }
  } catch {
    /* ignore */
  }
  try {
    navigator.vibrate?.(ok ? 60 : [40, 60, 40])
  } catch {
    /* ignore */
  }
}

function clearCountdown(): void {
  if (countdownTimer !== null) {
    window.clearInterval(countdownTimer)
    countdownTimer = null
  }
}

function clearTimers(): void {
  clearCountdown()
  if (hideTimer !== null) {
    window.clearTimeout(hideTimer)
    hideTimer = null
  }
}

async function doWxScan(): Promise<void> {
  try {
    const code = await scanQrCode()
    if (code) await handleCode(code)
  } catch (err) {
    showFailToast(err instanceof Error ? err.message : '扫码失败')
  }
}

async function submitManual(): Promise<void> {
  ensureAudio()
  const code = manualCode.value.trim()
  if (!code) {
    showFailToast('请输入券码')
    return
  }
  manualCode.value = ''
  manualOpen.value = false
  await handleCode(code)
}

function fmt(t?: string): string {
  return t ? t.replace('T', ' ').slice(0, 16) : '—'
}
</script>

<template>
  <div class="voucher-redeem">
    <van-nav-bar title="核销餐券" left-arrow @click-left="router.back()" />

    <div v-if="loading" class="center-tip">加载中…</div>

    <div v-else-if="perms?.canVerify" class="redeem">
      <!-- 上方:扫码历史 -->
      <section class="history">
        <div class="history__head">
          <span>扫码记录</span>
          <div class="history__actions">
            <span class="history__count">{{ history.length }} 条</span>
            <button class="history__total-btn" type="button" @click="openSummary">总数</button>
          </div>
        </div>
        <div v-if="!history.length" class="history__empty">
          暂无记录，将餐券二维码对准下方摄像头
        </div>
        <div v-else class="history__list">
          <div v-for="h in history" :key="h.key" class="history__item">
            <div class="hi__main">
              <span class="hi__issuer">{{ h.issuerName }}</span>
              <span class="hi__people">{{ h.peopleCount }} 人</span>
              <span class="hi__badge" :class="h.tone === 'ok' ? 'is-ok' : 'is-bad'">
                {{ h.statusText }}
              </span>
            </div>
            <div class="hi__sub">
              <span>{{ h.time }}</span>
              <span class="hi__no">{{ h.voucherNo }}</span>
            </div>
          </div>
        </div>
      </section>

      <!-- 扫码情况:默认今日,可按日历查看历史 -->
      <van-popup v-model:show="summaryOpen" position="bottom" round class="summary-pop">
        <div class="summary__head">
          <span class="summary__title">扫码情况</span>
          <button class="summary__date" type="button" @click="calendarOpen = true">
            {{ summaryLabel() }}
            <van-icon name="calendar-o" />
          </button>
        </div>
        <div v-if="summaryLoading" class="summary__tip">加载中…</div>
        <template v-else>
          <div v-if="!summary || !summary.groups.length" class="summary__tip">当日暂无核销记录</div>
          <div v-else class="summary__list">
            <div v-for="g in summary.groups" :key="g.issuerName" class="summary__row">
              <span class="summary__name">{{ g.issuerName }}</span>
              <span class="summary__people">{{ g.people }} 人</span>
            </div>
          </div>
          <div class="summary__total">
            <span>总数</span>
            <span class="summary__total-people">{{ summary?.totalPeople || 0 }} 人</span>
          </div>
        </template>
      </van-popup>
      <van-calendar
        v-model:show="calendarOpen"
        :max-date="new Date()"
        @confirm="onPickDate"
      />

      <!-- 下方:摄像头 -->
      <section class="scanner">
        <video
          ref="videoEl"
          class="scanner__video"
          :style="videoStyle"
          autoplay
          muted
          playsinline
          @click="onScannerTap"
        />

        <template v-if="cameraStarted && !cameraError">
          <div class="scanner__overlay">
            <div class="scanner__frame">
              <div class="scanner__line" />
            </div>
            <p class="scanner__hint">
              {{ card ? '正在处理，请稍候…' : '将餐券二维码放入框内，自动识别' }}
            </p>
            <p class="scanner__hint scanner__hint--sub">双击画面可放大</p>
          </div>
          <span class="scanner__zoom">{{ (zoomSupported ? zoomLevel : cssZoom).toFixed(1) }}x</span>
          <button class="scanner__manual-btn" type="button" @click="manualOpen = true">
            手输券码
          </button>
        </template>

        <!-- 未开启相机:必须由用户点击触发(微信/浏览器要求手势) -->
        <div v-else-if="!cameraError" class="scanner__start">
          <p class="scanner__start-title">开启摄像头扫码核销</p>
          <p class="scanner__start-tip">微信/浏览器需要你主动点击后才允许使用摄像头</p>
          <van-button type="primary" round :loading="starting" @click="startCamera">
            开启摄像头
          </van-button>
          <button class="scanner__manual-btn" type="button" @click="manualOpen = true">
            手输券码
          </button>
        </div>

        <!-- 相机不可用降级 -->
        <div v-else class="fallback">
          <p class="fallback__title">摄像头不可用</p>
          <p class="fallback__msg">{{ cameraError }}</p>
          <van-button v-if="wx" type="success" block round icon="scan" @click="doWxScan">
            微信扫一扫
          </van-button>
          <van-field
            v-model="manualCode"
            class="fallback__field"
            placeholder="或手动输入券码"
            clearable
            @keyup.enter="submitManual"
          />
          <van-button type="primary" block round @click="submitManual">查询核销</van-button>
          <van-button plain block round :loading="starting" @click="startCamera">重试相机</van-button>
        </div>

        <!-- 浮空卡片 -->
        <transition name="float">
          <div v-if="card" class="float-card" :class="card.tone === 'ok' ? 'is-ok' : 'is-bad'">
            <div class="fc__top">
              <div class="fc__issuer">
                <span class="fc__avatar">{{ (card.issuerName || '?').slice(0, 1) }}</span>
                <div class="fc__issuer-text">
                  <p class="fc__label">派发人</p>
                  <p class="fc__name">{{ card.issuerName || '—' }}</p>
                </div>
              </div>
              <span class="fc__status">{{ card.statusText }}</span>
            </div>

            <div v-if="card.tone === 'ok'" class="fc__people">
              <span class="fc__people-num">{{ card.peopleCount }}</span>
              <span class="fc__people-unit">人用餐</span>
            </div>

            <div class="fc__meta">
              <span>有效期至 {{ fmt(card.expireAt) }}</span>
              <span class="fc__no">券码 {{ card.voucherNo }}</span>
            </div>

            <p v-if="card.detail" class="fc__detail">{{ card.detail }}</p>

            <template v-if="card.mode === 'auto'">
              <div class="fc__countdown">
                <span>{{ countdown }} 秒后自动核销</span>
                <span class="fc__countdown-hint">期间不响应下一次扫码</span>
              </div>
              <div class="fc__bar">
                <div
                  class="fc__bar-inner"
                  :style="{ width: `${(countdown / AUTO_SECONDS) * 100}%` }"
                />
              </div>
            </template>

            <van-button
              v-if="card.mode === 'manual'"
              type="primary"
              block
              round
              class="fc__confirm"
              @click="closeCard"
            >
              知道了
            </van-button>
          </div>
        </transition>
      </section>
    </div>

    <van-empty v-else description="暂无餐券核销权限" />

    <van-dialog
      v-model:show="manualOpen"
      title="手动输入券码"
      show-cancel-button
      confirm-button-text="查询核销"
      @confirm="submitManual"
    >
      <div class="manual-dialog">
        <van-field v-model="manualCode" placeholder="请输入客户券码" clearable autofocus />
      </div>
    </van-dialog>
  </div>
</template>

<style scoped lang="scss">
.voucher-redeem {
  height: 100dvh;
  overflow: hidden;
  background: #f5f6f8;
  display: flex;
  flex-direction: column;
}

.center-tip {
  padding: 40px 0;
  text-align: center;
  color: #969799;
  font-size: 14px;
}

.redeem {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.history {
  flex: 4 1 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 10px 12px 6px;
  overflow: hidden;

  &__head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 4px 2px 10px;
    font-size: 14px;
    font-weight: 700;
    color: #1f2329;
  }

  &__count {
    font-size: 12px;
    font-weight: 400;
    color: #a9afb8;
  }

  &__actions {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  &__total-btn {
    padding: 3px 10px;
    border: 1px solid #ff7a1a;
    border-radius: 999px;
    background: #fff5ec;
    color: #ff7a1a;
    font-size: 12px;
    font-weight: 600;
  }

  &__empty {
    margin-top: 6px;
    padding: 22px 10px;
    border: 1px dashed #e4e7ec;
    border-radius: 12px;
    text-align: center;
    color: #a9afb8;
    font-size: 12px;
    line-height: 1.6;
  }

  &__list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    -webkit-overflow-scrolling: touch;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  &__item {
    background: #fff;
    border: 1px solid #f0f2f5;
    border-radius: 12px;
    padding: 10px 12px;
    box-shadow: 0 1px 2px rgba(16, 24, 40, 0.03);
  }
}

.hi {
  &__main {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  &__issuer {
    font-size: 14px;
    font-weight: 600;
    color: #1f2329;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__people {
    flex-shrink: 0;
    padding: 1px 8px;
    border-radius: 999px;
    background: #e8f7ee;
    color: #07c160;
    font-size: 11px;
    font-weight: 600;
  }

  &__badge {
    margin-left: auto;
    font-size: 11px;
    padding: 1px 8px;
    border-radius: 999px;

    &.is-ok {
      background: #e8f7ee;
      color: #07c160;
    }

    &.is-bad {
      background: #fdecec;
      color: #ee0a24;
    }
  }

  &__sub {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-top: 5px;
    font-size: 11px;
    color: #969799;
  }

  &__no {
    color: #c8c9cc;
    font-size: 10px;
    letter-spacing: 0.3px;
  }
}

.scanner {
  position: relative;
  flex: 6 1 0;
  min-height: 0;
  background: #000;
  overflow: hidden;

  &__video {
    position: absolute;
    inset: 0;
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
    transition: transform 0.25s ease;
    transform-origin: center;
  }

  &__zoom {
    position: absolute;
    right: 12px;
    bottom: 12px;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 12px;
    color: #fff;
    background: rgba(0, 0, 0, 0.45);
    pointer-events: none;
  }

  &__start {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 10px;
    padding: 24px;
    text-align: center;
    color: #fff;
    background: radial-gradient(circle at 50% 40%, rgba(0, 0, 0, 0.35), rgba(0, 0, 0, 0.75));
  }

  &__start-title {
    font-size: 16px;
    font-weight: 600;
    margin: 0;
  }

  &__start-tip {
    font-size: 12px;
    line-height: 1.5;
    color: rgba(255, 255, 255, 0.78);
    margin: 0 0 4px;
  }

  &__overlay {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 16px;
    pointer-events: none;
  }

  &__frame {
    position: relative;
    width: 56vw;
    max-width: 200px;
    aspect-ratio: 1 / 1;
    border: 2px solid #07c160;
    border-radius: 14px;
    overflow: hidden;
    box-shadow: 0 0 0 9999px rgba(0, 0, 0, 0.45);
  }

  &__line {
    position: absolute;
    left: 0;
    right: 0;
    height: 2px;
    background: linear-gradient(90deg, rgba(7, 193, 96, 0), #07c160, rgba(7, 193, 96, 0));
    box-shadow: 0 0 8px rgba(7, 193, 96, 0.9);
    animation: scanline 2.4s linear infinite;
  }

  &__hint {
    margin: 0;
    padding: 0 20px;
    text-align: center;
    font-size: 16px;
    font-weight: 600;
    color: #fff;
    text-shadow: 0 1px 6px rgba(0, 0, 0, 0.65);
  }

  &__hint--sub {
    margin-top: -8px;
    font-size: 12px;
    font-weight: 400;
    color: rgba(255, 255, 255, 0.78);
  }

  &__manual-btn {
    position: absolute;
    top: 10px;
    right: 12px;
    border: 1px solid rgba(255, 255, 255, 0.5);
    background: rgba(0, 0, 0, 0.35);
    color: #fff;
    font-size: 12px;
    padding: 4px 10px;
    border-radius: 999px;
  }
}

@keyframes scanline {
  0% {
    top: 0;
    opacity: 0;
  }
  10% {
    opacity: 1;
  }
  90% {
    opacity: 1;
  }
  100% {
    top: calc(100% - 2px);
    opacity: 0;
  }
}

.fallback {
  position: absolute;
  inset: 0;
  background: rgba(0, 0, 0, 0.86);
  padding: 40px 24px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  color: #fff;

  &__title {
    margin: 0;
    font-size: 17px;
    font-weight: 600;
  }

  &__msg {
    margin: 0 0 6px;
    font-size: 13px;
    color: rgba(255, 255, 255, 0.75);
    line-height: 1.6;
  }

  &__field {
    background: rgba(255, 255, 255, 0.12);
    border-radius: 10px;
    overflow: hidden;
    color: #fff;
  }
}

.float-card {
  position: fixed;
  left: 50%;
  right: auto;
  top: 50%;
  bottom: auto;
  width: min(calc(100vw - 24px), 406px);
  transform: translate(-50%, -50%);
  z-index: 60;
  max-height: calc(100vh - 32px);
  overflow: auto;
  background: #fff;
  border-radius: 14px;
  padding: 12px 14px;
  box-shadow: 0 8px 30px rgba(0, 0, 0, 0.3);
  border-top: 4px solid #07c160;

  &.is-bad {
    border-top-color: #ee0a24;
  }
}

.fc {
  &__top {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
  }

  &__issuer {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }

  &__avatar {
    width: 44px;
    height: 44px;
    flex-shrink: 0;
    border-radius: 50%;
    background: linear-gradient(135deg, #07c160, #4ad991);
    color: #fff;
    font-size: 20px;
    font-weight: 700;
    display: flex;
    align-items: center;
    justify-content: center;
  }

  &__issuer-text {
    min-width: 0;
  }

  &__label {
    margin: 0;
    font-size: 11px;
    color: #969799;
  }

  &__name {
    margin: 2px 0 0;
    font-size: 18px;
    font-weight: 700;
    color: #1f2329;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__status {
    flex-shrink: 0;
    font-size: 12px;
    padding: 2px 10px;
    border-radius: 999px;
    background: #e8f7ee;
    color: #07c160;
  }

  &__people {
    display: flex;
    align-items: baseline;
    gap: 6px;
    margin-top: 12px;
    padding: 10px 12px;
    background: #f2fbf5;
    border-radius: 12px;
  }

  &__people-num {
    font-size: 34px;
    font-weight: 800;
    line-height: 1;
    color: #07c160;
  }

  &__people-unit {
    font-size: 15px;
    font-weight: 600;
    color: #07c160;
  }

  &__meta {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-top: 10px;
    font-size: 12px;
    color: #969799;
  }

  &__no {
    font-size: 11px;
    color: #c8c9cc;
  }

  &__detail {
    margin: 8px 0 0;
    font-size: 12px;
    color: #ee0a24;
  }

  &__countdown {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    margin-top: 10px;
    font-size: 13px;
    font-weight: 600;
    color: #07c160;
  }

  &__countdown-hint {
    font-size: 11px;
    font-weight: 400;
    color: #969799;
  }

  &__bar {
    margin-top: 6px;
    height: 4px;
    background: #ebedf0;
    border-radius: 999px;
    overflow: hidden;
  }

  &__bar-inner {
    height: 100%;
    background: #07c160;
    transition: width 1s linear;
  }

  &__confirm {
    margin-top: 12px;
  }
}

.float-card.is-bad .fc__status {
  background: #fdecec;
  color: #ee0a24;
}

.manual-dialog {
  padding: 16px;
}

.float-enter-active,
.float-leave-active {
  transition: all 0.22s ease;
}

.float-enter-from,
.float-leave-to {
  opacity: 0;
  transform: translate(-50%, calc(-50% + 14px));
}

.summary-pop {
  padding: 16px 16px calc(16px + env(safe-area-inset-bottom));
  max-height: 70vh;
  display: flex;
  flex-direction: column;
}

.summary__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.summary__title {
  font-size: 16px;
  font-weight: 700;
  color: #1f2329;
}

.summary__date {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  border: 1px solid #e6e8eb;
  border-radius: 999px;
  background: #f7f8fa;
  color: #4e5969;
  font-size: 12px;
}

.summary__tip {
  padding: 24px 0;
  text-align: center;
  font-size: 13px;
  color: #a9afb8;
}

.summary__list {
  overflow-y: auto;
  max-height: 46vh;
}

.summary__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 11px 2px;
  border-bottom: 1px solid #f2f3f5;
  font-size: 14px;
  color: #1f2329;
}

.summary__people {
  font-weight: 700;
  color: #ff7a1a;
}

.summary__total {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 10px;
  padding: 12px 2px 0;
  border-top: 1px dashed #e6e8eb;
  font-size: 15px;
  font-weight: 700;
  color: #1f2329;
}

.summary__total-people {
  font-size: 18px;
  color: #ff7a1a;
}
</style>
