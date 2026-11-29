<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import {
  ElButton,
  ElColorPicker,
  ElDatePicker,
  ElDialog,
  ElEmpty,
  ElInput,
  ElInputNumber,
  ElMessage,
  ElMessageBox,
  ElOption,
  ElPagination,
  ElSelect,
  ElSlider,
  ElSwitch,
  ElTable,
  ElTableColumn,
  ElTabPane,
  ElTabs,
  ElTag,
} from 'element-plus'
import { Plus, Trash2, Download, ShieldCheck, Image as ImageIcon, QrCode, Type as TypeIcon } from 'lucide-vue-next'
import QRCodeStyling from 'qr-code-styling'
import Layout from '@/components/Layout.vue'
import PageContainer from '@/components/PageContainer.vue'
import ImageUploader from '@/components/ImageUploader.vue'
import { useAuthStore } from '@/stores/auth'
import { voucherApi } from '@/api/voucher'
import type { VoucherConfig, VoucherRecord, VoucherStaff, VoucherStat } from '@/api/voucher'

const authStore = useAuthStore()
const storeId = computed(() => authStore.storeId || 0)
const activeTab = ref('settings')

/* ==================== 基础设置 ==================== */
const config = reactive<VoucherConfig>({
  enabled: true,
  maxPeople: 10,
  defaultValidDays: 7,
  templateImageUrl: '',
  qrX: 0.34,
  qrY: 0.42,
  qrSize: 0.32,
  qrStyle: 'rounded',
  qrDarkColor: '#1F2329',
  qrLightColor: '#FFFFFF',
  qrLogoUrl: '',
  codeBgColor: 'transparent',
  codeTextColor: '#1F2329',
})
const configLoading = ref(false)
const savingConfig = ref(false)

const loadConfig = async () => {
  if (!storeId.value) return
  configLoading.value = true
  try {
    const c = await voucherApi.getConfig(storeId.value)
    Object.assign(config, c)
    await nextTick()
    scheduleQrPreview()
  } catch {
    /* 拦截器已提示 */
  } finally {
    configLoading.value = false
  }
}

const saveConfig = async () => {
  if (!storeId.value) return
  if (!config.templateImageUrl) {
    ElMessage.warning('请先上传餐券背景图')
    return
  }
  savingConfig.value = true
  try {
    await voucherApi.saveConfig(storeId.value, { ...config })
    ElMessage.success('保存成功')
  } catch {
    /* 拦截器已提示 */
  } finally {
    savingConfig.value = false
  }
}

/* ---------- 二维码位置可视化调整 ---------- */
const QR_PREVIEW_W = 240
const imgRatio = ref(1) // 背景图 高/宽
const previewH = computed(() => Math.max(1, Math.round(QR_PREVIEW_W * imgRatio.value)))

const onImgLoad = (e: Event) => {
  const img = e.target as HTMLImageElement
  if (img.naturalWidth > 0) {
    imgRatio.value = img.naturalHeight / img.naturalWidth
  }
}

const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v))

const maxQrY = computed(() => {
  if (previewH.value <= 0) return 1
  return Math.max(0, 1 - (config.qrSize * QR_PREVIEW_W) / previewH.value)
})

const boxStyle = computed(() => ({
  left: `${config.qrX * QR_PREVIEW_W}px`,
  top: `${config.qrY * previewH.value}px`,
  width: `${config.qrSize * QR_PREVIEW_W}px`,
  height: `${config.qrSize * QR_PREVIEW_W}px`,
}))

/* ===== 二维码实时预览(示例数据,仅用于看样式/大小/位置) ===== */
const qrPreviewUrl = ref('')
const qrPreviewError = ref('')
let qrPreviewTimer: ReturnType<typeof setTimeout> | null = null
let qrPreviewObjectUrl = ''

const samplePeople = 3
const sampleCode = 'V202611270000000001'
const PREVIEW_QR_DATA = `${sampleCode}ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcdef`

/** 底色透明开关(二维码 / 券码文字 各自独立) */
const qrBgTransparent = computed({
  get: () => config.qrLightColor === 'transparent',
  set: (v: boolean) => {
    config.qrLightColor = v ? 'transparent' : '#FFFFFF'
  },
})
const codeBgTransparent = computed({
  get: () => config.codeBgColor === 'transparent',
  set: (v: boolean) => {
    config.codeBgColor = v ? 'transparent' : '#FFFFFF'
  },
})

/** 色板拖动时即时生效(Element 默认要等面板确认) */
const onActiveColor = (
  key: 'qrDarkColor' | 'qrLightColor' | 'codeBgColor' | 'codeTextColor',
  c: string | null,
) => {
  if (c) config[key] = c
}

/** 透明时色板显示白色占位,避免把 transparent 传给色板 */
const qrLightPicker = computed({
  get: () => (qrBgTransparent.value ? '#FFFFFF' : config.qrLightColor),
  set: (v: string | null) => {
    if (v) config.qrLightColor = v
  },
})
const codeBgPicker = computed({
  get: () => (codeBgTransparent.value ? '#FFFFFF' : config.codeBgColor),
  set: (v: string | null) => {
    if (v) config.codeBgColor = v
  },
})

const sampleStyle = computed(() => {
  const boxW = config.qrSize * QR_PREVIEW_W
  const fs = Math.max(8, Math.round(boxW * 0.085))
  const blockH = Math.round(fs * 3.1)
  const gap = Math.round(boxW * 0.06)
  const top = config.qrY * previewH.value + boxW + gap
  const above = top + blockH > previewH.value
  const transparent = config.codeBgColor === 'transparent'
  return {
    left: `${config.qrX * QR_PREVIEW_W}px`,
    width: `${boxW}px`,
    top: `${above ? Math.max(0, config.qrY * previewH.value - blockH - gap) : top}px`,
    fontSize: `${fs}px`,
    padding: `${Math.round(fs * 0.35)}px ${Math.round(fs * 0.45)}px`,
    background: transparent ? 'transparent' : config.codeBgColor,
    boxShadow: transparent ? 'none' : '0 2px 8px rgba(0, 0, 0, 0.12)',
  }
})
const sampleTextColor = computed(() => config.codeTextColor || '#1F2329')

function dotType(style: string): string {
  if (style === 'square') return 'square'
  if (style === 'dots') return 'dot'
  return 'extra-rounded'
}

async function renderQrPreview(): Promise<void> {
  try {
    const dark = config.qrDarkColor || '#1F2329'
    const logo = config.qrLogoUrl ? await toDataUrl(config.qrLogoUrl) : undefined
    const qr = new QRCodeStyling({
      width: 360,
      height: 360,
      type: 'canvas',
      data: PREVIEW_QR_DATA,
      margin: 0,
      qrOptions: { errorCorrectionLevel: logo ? 'H' : 'M' },
      dotsOptions: { color: dark, type: (config.qrStyle || 'rounded') as never },
      cornersSquareOptions: { color: dark, type: dotType(config.qrStyle) as never },
      cornersDotOptions: { color: dark, type: (config.qrStyle === 'dots' ? 'dot' : 'square') as never },
      backgroundOptions: { color: config.qrLightColor === 'transparent' ? 'rgba(0,0,0,0)' : (config.qrLightColor || '#FFFFFF') },
      image: logo,
      imageOptions: { crossOrigin: 'anonymous', margin: 4, imageSize: 0.35, hideBackgroundDots: true },
    })
    const blob = (await qr.getRawData('png')) as Blob | null
    if (!blob) throw new Error('二维码生成结果为空')
    if (qrPreviewObjectUrl) URL.revokeObjectURL(qrPreviewObjectUrl)
    qrPreviewObjectUrl = URL.createObjectURL(blob)
    qrPreviewUrl.value = qrPreviewObjectUrl
    qrPreviewError.value = ''
  } catch (err) {
    qrPreviewError.value = err instanceof Error ? err.message : String(err)
  }
}

/** 把图片取成 dataURL,避免 canvas 绘制时受跨域/签名影响 */
async function toDataUrl(url: string): Promise<string | undefined> {
  try {
    const res = await fetch(url, { credentials: 'same-origin' })
    if (!res.ok) return undefined
    const blob = await res.blob()
    return await new Promise<string | undefined>((resolve) => {
      const reader = new FileReader()
      reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : undefined)
      reader.onerror = () => resolve(undefined)
      reader.readAsDataURL(blob)
    })
  } catch {
    return undefined
  }
}

function scheduleQrPreview(): void {
  if (qrPreviewTimer) clearTimeout(qrPreviewTimer)
  qrPreviewTimer = setTimeout(() => {
    void renderQrPreview()
  }, 150)
}

watch(
  () => [config.qrStyle, config.qrDarkColor, config.qrLightColor, config.qrLogoUrl],
  scheduleQrPreview,
)

let dragging = false
let dragStartX = 0
let dragStartY = 0
let startQrX = 0
let startQrY = 0

const onBoxPointerDown = (e: PointerEvent) => {
  dragging = true
  dragStartX = e.clientX
  dragStartY = e.clientY
  startQrX = config.qrX
  startQrY = config.qrY
  ;(e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId)
}

const onBoxPointerMove = (e: PointerEvent) => {
  if (!dragging) return
  const dx = (e.clientX - dragStartX) / QR_PREVIEW_W
  const dy = (e.clientY - dragStartY) / previewH.value
  config.qrX = clamp(startQrX + dx, 0, Math.max(0, 1 - config.qrSize))
  config.qrY = clamp(startQrY + dy, 0, maxQrY.value)
}

const onBoxPointerUp = () => {
  dragging = false
}

const onSizeChange = () => {
  config.qrSize = clamp(config.qrSize, 0.1, 0.6)
  config.qrX = clamp(config.qrX, 0, Math.max(0, 1 - config.qrSize))
  config.qrY = clamp(config.qrY, 0, maxQrY.value)
}

/* ==================== 人员权限 ==================== */
const staff = ref<VoucherStaff[]>([])
const staffLoading = ref(false)
const issueStaff = computed(() => staff.value.filter((s) => s.permissionType === 1))
const verifyStaff = computed(() => staff.value.filter((s) => s.permissionType === 2))

const loadStaff = async () => {
  if (!storeId.value) return
  staffLoading.value = true
  try {
    staff.value = await voucherApi.listStaff(storeId.value)
  } catch {
    /* 忽略 */
  } finally {
    staffLoading.value = false
  }
}

const addDialog = ref(false)
const addPermissionType = ref(1)
const employeeKeyword = ref('')
const employeeOptions = ref<Array<{ employeeId: number; name: string; cardNo: string; phone?: string }>>([])
const employeeSearching = ref(false)

const openAddDialog = (type: number) => {
  addPermissionType.value = type
  addDialog.value = true
  employeeKeyword.value = ''
  employeeOptions.value = []
  searchEmployees()
}

const searchEmployees = async () => {
  if (!storeId.value) return
  employeeSearching.value = true
  try {
    employeeOptions.value = await voucherApi.searchEmployees(storeId.value, employeeKeyword.value || undefined)
  } catch {
    /* 忽略 */
  } finally {
    employeeSearching.value = false
  }
}

const isStaff = (employeeId: number, type: number) =>
  staff.value.some((s) => s.employeeId === employeeId && s.permissionType === type)

const addStaff = async (employeeId: number) => {
  try {
    await voucherApi.addStaff(storeId.value, employeeId, addPermissionType.value)
    ElMessage.success('已添加')
    addDialog.value = false
    loadStaff()
  } catch {
    /* 忽略 */
  }
}

const removeStaff = async (s: VoucherStaff) => {
  try {
    await ElMessageBox.confirm(`确认移除「${s.name}」的${s.permissionType === 1 ? '派发' : '核销'}权限?`, '提示', {
      type: 'warning',
    })
    await voucherApi.removeStaff(storeId.value, s.employeeId, s.permissionType)
    ElMessage.success('已移除')
    loadStaff()
  } catch {
    /* 取消或异常 */
  }
}

/* ==================== 派发记录 ==================== */
const records = ref<VoucherRecord[]>([])
const recordsLoading = ref(false)
const recordsTotal = ref(0)
const page = ref(1)
const size = ref(10)
const filters = reactive<{
  status: number | undefined
  dateRange: [string, string] | null
  keyword: string
}>({ status: undefined, dateRange: null, keyword: '' })

const recordStatus = (r: VoucherRecord) => {
  if (r.status === 1) return { label: '已核销', type: 'info' as const }
  if (r.status === 2) return { label: '已作废', type: 'danger' as const }
  if (r.expireAt && new Date(r.expireAt).getTime() < Date.now()) return { label: '已过期', type: 'warning' as const }
  return { label: '有效', type: 'success' as const }
}

const loadRecords = async () => {
  if (!storeId.value) return
  recordsLoading.value = true
  try {
    const res = await voucherApi.records({
      storeId: storeId.value,
      page: page.value,
      size: size.value,
      status: filters.status,
      startDate: filters.dateRange?.[0],
      endDate: filters.dateRange?.[1],
      keyword: filters.keyword || undefined,
    })
    records.value = res.records ?? []
    recordsTotal.value = res.total ?? 0
  } catch {
    /* 忽略 */
  } finally {
    recordsLoading.value = false
  }
}

const searchRecords = () => {
  page.value = 1
  loadRecords()
}
const resetRecords = () => {
  filters.status = undefined
  filters.dateRange = null
  filters.keyword = ''
  page.value = 1
  loadRecords()
}

const exportRecords = async () => {
  if (!storeId.value) return
  try {
    const blob = await voucherApi.exportCsv({
      storeId: storeId.value,
      status: filters.status,
      startDate: filters.dateRange?.[0],
      endDate: filters.dateRange?.[1],
      keyword: filters.keyword || undefined,
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `餐券记录-${Date.now()}.csv`
    a.click()
    URL.revokeObjectURL(url)
  } catch {
    /* 忽略 */
  }
}

const voidRecord = async (r: VoucherRecord) => {
  try {
    const { value } = await ElMessageBox.prompt('请输入作废原因(可选)', '作废餐券', {
      inputValue: '',
      confirmButtonText: '确认作废',
      cancelButtonText: '取消',
      type: 'warning',
    })
    await voucherApi.voidVoucher(storeId.value, r.id, value || undefined)
    ElMessage.success('已作废')
    loadRecords()
  } catch {
    /* 取消或异常 */
  }
}

/* ==================== 统计 ==================== */
const stats = ref<VoucherStat[]>([])
const statsLoading = ref(false)
const statDateRange = ref<[string, string] | null>(null)

const loadStats = async () => {
  if (!storeId.value) return
  statsLoading.value = true
  try {
    stats.value = await voucherApi.stats(storeId.value, statDateRange.value?.[0], statDateRange.value?.[1])
  } catch {
    /* 忽略 */
  } finally {
    statsLoading.value = false
  }
}

const statTotals = computed(() => {
  return stats.value.reduce(
    (acc, s) => {
      acc.issueCount += Number(s.issueCount || 0)
      acc.issuePeople += Number(s.issuePeople || 0)
      acc.redeemCount += Number(s.redeemCount || 0)
      acc.redeemPeople += Number(s.redeemPeople || 0)
      return acc
    },
    { issueCount: 0, issuePeople: 0, redeemCount: 0, redeemPeople: 0 },
  )
})

/* ==================== 初始化 ==================== */
watch(activeTab, (tab) => {
  if (tab === 'staff' && staff.value.length === 0) loadStaff()
  if (tab === 'records' && records.value.length === 0) loadRecords()
  if (tab === 'stats' && stats.value.length === 0) loadStats()
})

watch(storeId, () => {
  loadConfig()
  staff.value = []
  records.value = []
  stats.value = []
})

onMounted(() => {
  loadConfig()
  loadStaff()
})

const fmt = (t?: string) => (t ? t.replace('T', ' ').slice(0, 19) : '—')
</script>

<template>
  <Layout>
    <PageContainer title="餐券管理" description="客户用餐资格派发与核销:配置背景图、维护派发/核销人员、查看记录与统计">
      <template #actions>
        <ElButton v-if="activeTab === 'records'" :icon="Download" @click="exportRecords">导出记录</ElButton>
      </template>

      <ElEmpty v-if="!storeId" description="请先在右上角切换到具体食堂" />

      <ElTabs v-else v-model="activeTab" class="voucher-tabs">
        <!-- ========== 基础设置 ========== -->
        <ElTabPane label="基础设置" name="settings">
          <div v-loading="configLoading" class="settings-grid">
            <section class="panel">
              <header class="panel__hd">
                <div class="panel__icon is-blue"><ShieldCheck :size="18" /></div>
                <div>
                  <h3 class="panel__title">派发规则</h3>
                  <p class="panel__desc">控制派发开关、人数上限与默认有效期</p>
                </div>
              </header>
              <div class="set-list">
                <div class="set-row">
                  <div class="set-row__text"><span>启用派发</span><small>关闭后 H5 将无法派发餐券</small></div>
                  <ElSwitch v-model="config.enabled" />
                </div>
                <div class="set-row">
                  <div class="set-row__text"><span>单券人数上限</span><small>派发员单张券最多可选人数</small></div>
                  <ElInputNumber v-model="config.maxPeople" :min="1" :max="999" controls-position="right" />
                </div>
                <div class="set-row">
                  <div class="set-row__text"><span>默认有效天数</span><small>派发时默认截止日期,可修改</small></div>
                  <ElInputNumber v-model="config.defaultValidDays" :min="1" :max="3650" controls-position="right" />
                </div>
              </div>
            </section>

            <section class="panel">
              <header class="panel__hd">
                <div class="panel__icon is-orange"><ImageIcon :size="18" /></div>
                <div>
                  <h3 class="panel__title">餐券背景图</h3>
                  <p class="panel__desc">竖版模板,建议 750×1200,二维码将合成到指定位置</p>
                </div>
              </header>
              <ImageUploader v-model="config.templateImageUrl" label="背景图" loose hint="支持 JPG / PNG" />
              <p class="panel__tip">上传后在下方预览区拖动二维码调整位置。</p>
            </section>

            <section class="panel">
              <header class="panel__hd">
                <div class="panel__icon is-violet"><QrCode :size="18" /></div>
                <div>
                  <h3 class="panel__title">二维码</h3>
                  <p class="panel__desc">调整样式、颜色与 LOGO，左侧实时预览成品</p>
                </div>
              </header>
              <div class="qr-editor">
                <div class="qr-editor__preview">
                  <div class="qr-editor__stage" :style="{ width: QR_PREVIEW_W + 'px', height: previewH + 'px' }">
                    <img
                      v-if="config.templateImageUrl"
                      :src="config.templateImageUrl"
                      class="qr-editor__bg"
                      alt="背景图"
                      @load="onImgLoad"
                    />
                    <div v-else class="qr-editor__placeholder">请先上传背景图</div>
                    <div
                      v-if="config.templateImageUrl"
                      class="qr-editor__box"
                      :class="{ 'has-qr': qrPreviewUrl }"
                      :style="boxStyle"
                      @pointerdown="onBoxPointerDown"
                      @pointermove="onBoxPointerMove"
                      @pointerup="onBoxPointerUp"
                      @pointercancel="onBoxPointerUp"
                    >
                      <img
                        v-if="qrPreviewUrl"
                        :src="qrPreviewUrl"
                        class="qr-editor__qr"
                        alt="二维码预览"
                        draggable="false"
                      />
                      <span v-else>{{ qrPreviewError || '二维码' }}</span>
                    </div>
                    <div
                      v-if="config.templateImageUrl && qrPreviewUrl"
                      class="qr-editor__sample"
                      :style="sampleStyle"
                    >
                      <strong :style="{ color: sampleTextColor }">{{ samplePeople }} 人用餐</strong>
                      <span :style="{ color: sampleTextColor }">券码 {{ sampleCode }}</span>
                    </div>
                  </div>
                  <div class="qr-editor__size">
                    <span>大小</span>
                    <ElSlider
                      v-model="config.qrSize"
                      :min="0.1"
                      :max="0.6"
                      :step="0.01"
                      style="flex: 1"
                      @change="onSizeChange"
                    />
                    <b>{{ Math.round(config.qrSize * 100) }}%</b>
                  </div>
                  <p class="qr-editor__coord">
                    拖动二维码调整位置 · X {{ config.qrX.toFixed(2) }} / Y {{ config.qrY.toFixed(2) }}
                  </p>
                </div>

                <div class="qr-editor__controls">
                  <div class="field">
                    <label>点样式</label>
                    <ElSelect v-model="config.qrStyle">
                      <ElOption label="圆点" value="rounded" />
                      <ElOption label="圆角方块" value="extra-rounded" />
                      <ElOption label="小圆点" value="dots" />
                      <ElOption label="经典" value="classy" />
                      <ElOption label="优雅圆角" value="classy-rounded" />
                      <ElOption label="方块" value="square" />
                    </ElSelect>
                  </div>
                  <div class="field">
                    <label>前景色</label>
                    <div class="color-line">
                      <ElColorPicker
                        v-model="config.qrDarkColor"
                        @active-change="(c) => onActiveColor('qrDarkColor', c)"
                      />
                      <code>{{ config.qrDarkColor }}</code>
                    </div>
                  </div>
                  <div class="field">
                    <label>底色</label>
                    <div class="color-line">
                      <ElColorPicker
                        v-model="qrLightPicker"
                        :disabled="qrBgTransparent"
                        @active-change="(c) => onActiveColor('qrLightColor', c)"
                      />
                      <code>{{ qrBgTransparent ? '透明' : config.qrLightColor }}</code>
                    </div>
                  </div>
                  <div class="set-row set-row--plain">
                    <div class="set-row__text">
                      <span>透明底色</span>
                      <small>直接叠在背景图上</small>
                    </div>
                    <ElSwitch v-model="qrBgTransparent" />
                  </div>
                  <div class="field">
                    <label>居中 LOGO</label>
                    <ImageUploader
                      v-model="config.qrLogoUrl"
                      label="LOGO"
                      :preview-size="48"
                      loose
                      hint="PNG 透明底最佳"
                    />
                  </div>
                </div>
              </div>
            </section>

            <section class="panel">
              <header class="panel__hd">
                <div class="panel__icon is-green"><TypeIcon :size="18" /></div>
                <div>
                  <h3 class="panel__title">券码文字</h3>
                  <p class="panel__desc">独立于二维码,控制「X 人用餐 / 券码」的底色与文字颜色</p>
                </div>
              </header>
              <div class="set-list">
                <div class="set-row set-row--plain">
                  <div class="set-row__text"><span>透明背景</span><small>透出模板底图，适合浅色背景</small></div>
                  <ElSwitch v-model="codeBgTransparent" />
                </div>
              </div>
              <div class="field-row code-colors">
                <div class="field">
                  <label>文字底色</label>
                  <div class="color-line">
                    <ElColorPicker
                      v-model="codeBgPicker"
                      :disabled="codeBgTransparent"
                      @active-change="(c) => onActiveColor('codeBgColor', c)"
                    />
                    <code>{{ codeBgTransparent ? '透明' : config.codeBgColor }}</code>
                  </div>
                </div>
                <div class="field">
                  <label>文字颜色</label>
                  <div class="color-line">
                    <ElColorPicker
                      v-model="config.codeTextColor"
                      @active-change="(c) => onActiveColor('codeTextColor', c)"
                    />
                    <code>{{ config.codeTextColor }}</code>
                  </div>
                </div>
              </div>
              <div class="code-sample">
                <span class="code-sample__label">效果预览</span>
                <div
                  class="code-sample__box"
                  :class="{ 'is-transparent': codeBgTransparent }"
                  :style="{ background: codeBgTransparent ? 'transparent' : config.codeBgColor }"
                >
                  <strong :style="{ color: config.codeTextColor }">3 人用餐</strong>
                  <span :style="{ color: config.codeTextColor }">券码 V202611290000000001</span>
                </div>
              </div>
              <p class="panel__tip">券码文字与二维码同宽，固定在二维码下方；空间不足时自动翻到上方。</p>
            </section>
          </div>

          <div class="save-bar">
            <span class="save-bar__tip">修改后需保存才会应用到 H5 派发</span>
            <ElButton type="primary" size="large" :loading="savingConfig" @click="saveConfig">保存设置</ElButton>
          </div>
        </ElTabPane>

        <!-- ========== 人员权限 ========== -->
        <ElTabPane label="派发/核销人员" name="staff">
          <div class="staff-grid">
            <div class="panel">
              <div class="panel__head">
                <h3 class="panel__title">派发员 ({{ issueStaff.length }})</h3>
                <ElButton type="primary" :icon="Plus" size="small" @click="openAddDialog(1)">添加派发员</ElButton>
              </div>
              <ElTable :data="issueStaff" v-loading="staffLoading" size="small" empty-text="暂无派发员">
                <ElTableColumn prop="name" label="姓名" min-width="90" />
                <ElTableColumn prop="cardNo" label="工号" min-width="100" />
                <ElTableColumn prop="phone" label="手机号" min-width="120" />
                <ElTableColumn label="操作" width="90" align="center">
                  <template #default="{ row }">
                    <ElButton type="danger" link :icon="Trash2" @click="removeStaff(row as VoucherStaff)">移除</ElButton>
                  </template>
                </ElTableColumn>
              </ElTable>
            </div>

            <div class="panel">
              <div class="panel__head">
                <h3 class="panel__title">核销员 ({{ verifyStaff.length }})</h3>
                <ElButton type="primary" :icon="Plus" size="small" @click="openAddDialog(2)">添加核销员</ElButton>
              </div>
              <ElTable :data="verifyStaff" v-loading="staffLoading" size="small" empty-text="暂无核销员">
                <ElTableColumn prop="name" label="姓名" min-width="90" />
                <ElTableColumn prop="cardNo" label="工号" min-width="100" />
                <ElTableColumn prop="phone" label="手机号" min-width="120" />
                <ElTableColumn label="操作" width="90" align="center">
                  <template #default="{ row }">
                    <ElButton type="danger" link :icon="Trash2" @click="removeStaff(row as VoucherStaff)">移除</ElButton>
                  </template>
                </ElTableColumn>
              </ElTable>
            </div>
          </div>
        </ElTabPane>

        <!-- ========== 派发记录 ========== -->
        <ElTabPane label="派发记录" name="records">
          <div class="filter-bar">
            <ElInput v-model="filters.keyword" placeholder="券码 / 派发人" clearable style="width: 200px" @keyup.enter="searchRecords" />
            <ElSelect v-model="filters.status" placeholder="全部状态" clearable style="width: 140px">
              <ElOption :value="0" label="有效" />
              <ElOption :value="1" label="已核销" />
              <ElOption :value="2" label="已作废" />
            </ElSelect>
            <ElDatePicker
              v-model="filters.dateRange"
              type="daterange"
              value-format="YYYY-MM-DD"
              start-placeholder="开始日期"
              end-placeholder="结束日期"
              style="width: 260px"
            />
            <ElButton type="primary" @click="searchRecords">搜索</ElButton>
            <ElButton @click="resetRecords">重置</ElButton>
          </div>

          <ElTable :data="records" v-loading="recordsLoading" size="small" empty-text="暂无记录">
            <ElTableColumn prop="voucherNo" label="券码" min-width="150" />
            <ElTableColumn prop="issuerName" label="派发人" min-width="90" />
            <ElTableColumn prop="peopleCount" label="人数" width="70" align="center" />
            <ElTableColumn label="状态" width="90" align="center">
              <template #default="{ row }">
                <ElTag :type="recordStatus(row as VoucherRecord).type" size="small">{{ recordStatus(row as VoucherRecord).label }}</ElTag>
              </template>
            </ElTableColumn>
            <ElTableColumn label="有效期至" min-width="150">
              <template #default="{ row }">{{ fmt(row.expireAt) }}</template>
            </ElTableColumn>
            <ElTableColumn label="派发时间" min-width="150">
              <template #default="{ row }">{{ fmt(row.createdAt) }}</template>
            </ElTableColumn>
            <ElTableColumn label="核销人" min-width="90">
              <template #default="{ row }">{{ row.redeemedByName || '—' }}</template>
            </ElTableColumn>
            <ElTableColumn label="核销时间" min-width="150">
              <template #default="{ row }">{{ fmt(row.redeemedAt) }}</template>
            </ElTableColumn>
            <ElTableColumn label="操作" width="90" align="center">
              <template #default="{ row }">
                <ElButton
                  v-if="recordStatus(row as VoucherRecord).label === '有效'"
                  type="danger"
                  link
                  @click="voidRecord(row as VoucherRecord)"
                >
                  作废
                </ElButton>
                <span v-else>—</span>
              </template>
            </ElTableColumn>
          </ElTable>
          <div class="pager">
            <ElPagination
              v-model:current-page="page"
              v-model:page-size="size"
              :total="recordsTotal"
              :page-sizes="[10, 20, 50, 100]"
              layout="total, sizes, prev, pager, next"
              @size-change="loadRecords"
              @current-change="loadRecords"
            />
          </div>
        </ElTabPane>

        <!-- ========== 统计 ========== -->
        <ElTabPane label="统计" name="stats">
          <div class="filter-bar">
            <ElDatePicker
              v-model="statDateRange"
              type="daterange"
              value-format="YYYY-MM-DD"
              start-placeholder="开始日期"
              end-placeholder="结束日期"
              style="width: 260px"
            />
            <ElButton type="primary" @click="loadStats">查询</ElButton>
            <span class="hint">按员工统计派发/核销张数与人数</span>
          </div>

          <div class="stat-cards">
            <div class="stat-card">
              <span class="stat-card__label">派发张数</span>
              <span class="stat-card__value">{{ statTotals.issueCount }}</span>
            </div>
            <div class="stat-card">
              <span class="stat-card__label">派发人数</span>
              <span class="stat-card__value">{{ statTotals.issuePeople }}</span>
            </div>
            <div class="stat-card">
              <span class="stat-card__label">核销张数</span>
              <span class="stat-card__value">{{ statTotals.redeemCount }}</span>
            </div>
            <div class="stat-card">
              <span class="stat-card__label">核销人数</span>
              <span class="stat-card__value">{{ statTotals.redeemPeople }}</span>
            </div>
          </div>

          <ElTable :data="stats" v-loading="statsLoading" size="small" empty-text="暂无统计数据">
            <ElTableColumn prop="issuerName" label="派发人" min-width="100" />
            <ElTableColumn prop="issueCount" label="派发张数" width="100" align="center" />
            <ElTableColumn prop="issuePeople" label="派发人数" width="100" align="center" />
            <ElTableColumn prop="redeemCount" label="核销张数" width="100" align="center" />
            <ElTableColumn prop="redeemPeople" label="核销人数" width="100" align="center" />
            <ElTableColumn prop="validCount" label="仍有效" width="90" align="center" />
            <ElTableColumn prop="expiredCount" label="已过期" width="90" align="center" />
            <ElTableColumn prop="voidCount" label="已作废" width="90" align="center" />
          </ElTable>
        </ElTabPane>
      </ElTabs>

      <!-- 添加人员弹窗 -->
      <ElDialog v-model="addDialog" :title="addPermissionType === 1 ? '添加派发员' : '添加核销员'" width="560px">
        <div class="dialog-search">
          <ElInput v-model="employeeKeyword" placeholder="姓名 / 工号 / 手机号" clearable @keyup.enter="searchEmployees" />
          <ElButton type="primary" @click="searchEmployees">搜索</ElButton>
        </div>
        <ElTable :data="employeeOptions" v-loading="employeeSearching" size="small" max-height="360" empty-text="未找到员工">
          <ElTableColumn prop="name" label="姓名" min-width="90" />
          <ElTableColumn prop="cardNo" label="工号" min-width="100" />
          <ElTableColumn prop="phone" label="手机号" min-width="120" />
          <ElTableColumn label="操作" width="90" align="center">
            <template #default="{ row }">
              <ElButton
                type="primary"
                link
                :disabled="isStaff(row.employeeId, addPermissionType)"
                @click="addStaff(row.employeeId)"
              >
                {{ isStaff(row.employeeId, addPermissionType) ? '已添加' : '添加' }}
              </ElButton>
            </template>
          </ElTableColumn>
        </ElTable>
      </ElDialog>
    </PageContainer>
  </Layout>
</template>

<style scoped>
.voucher-tabs :deep(.el-tabs__content) {
  padding-top: 8px;
}

.settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  align-items: stretch;
}

.staff-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

@media (max-width: 1100px) {
  .settings-grid,
  .staff-grid {
    grid-template-columns: 1fr;
  }
}

.panel {
  border: 1px solid #edf0f3;
  border-radius: 14px;
  background: #fff;
  padding: 20px;
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.03);
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.panel__hd {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 16px;
}

.panel__icon {
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;

  &.is-blue {
    background: #eef4ff;
    color: #2f6fed;
  }
  &.is-orange {
    background: #fff3ea;
    color: #f97316;
  }
  &.is-violet {
    background: #f3efff;
    color: #7c5cff;
  }
  &.is-green {
    background: #eafaf1;
    color: #12b76a;
  }
}

.panel__title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: #101828;
  line-height: 1.4;
}

.panel__desc {
  margin: 2px 0 0;
  font-size: 12px;
  color: #98a2b3;
  line-height: 1.5;
}

.panel__head .panel__title {
  margin-bottom: 0;
}

.panel__tip {
  margin: 12px 0 0;
  font-size: 12px;
  color: #98a2b3;
  line-height: 1.6;
}

.set-list {
  display: flex;
  flex-direction: column;
}

.set-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 0;

  & + & {
    border-top: 1px solid #f2f4f7;
  }
}

.set-row__text {
  display: flex;
  flex-direction: column;
  gap: 2px;

  span {
    font-size: 13px;
    color: #344054;
  }

  small {
    font-size: 12px;
    color: #98a2b3;
  }
}

.hint {
  margin-left: 8px;
  font-size: 12px;
  color: #909399;
}

.qr-editor {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
  gap: 26px;
  align-items: start;
}

.qr-editor__preview {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.qr-editor__stage {
  margin: 0 auto;
  position: relative;
  border: 1px solid #e4e7ec;
  border-radius: 12px;
  overflow: hidden;
  background: #f7f8fa;
  touch-action: none;
}

.qr-editor__bg {
  width: 100%;
  height: 100%;
  object-fit: fill;
  display: block;
  user-select: none;
  -webkit-user-drag: none;
}

.qr-editor__placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: #98a2b3;
  font-size: 13px;
}

.qr-editor__box {
  position: absolute;
  border: 2px solid #2f6fed;
  background: rgba(47, 111, 237, 0.16);
  color: #1d4ed8;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: move;
  border-radius: 6px;
  user-select: none;

  &.has-qr {
    background: transparent;
    border-style: dashed;
  }
}

.qr-editor__qr {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: contain;
  border-radius: 2px;
  pointer-events: none;
}

.qr-editor__sample {
  position: absolute;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 1px;
  border-radius: 6px;
  text-align: center;
  color: #1f2329;
  pointer-events: none;
  line-height: 1.3;

  strong {
    font-weight: 700;
  }

  span {
    font-size: 0.82em;
    opacity: 0.7;
    word-break: break-all;
  }
}

.qr-editor__size {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 240px;
  max-width: 100%;
  margin: 14px auto 0;
  font-size: 12px;
  color: #667085;

  b {
    width: 42px;
    text-align: right;
    font-variant-numeric: tabular-nums;
    color: #101828;
  }
}

.qr-editor__coord {
  margin: 6px 0 0;
  font-size: 12px;
  color: #98a2b3;
  text-align: center;
}

.qr-editor__controls {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.field-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.color-line {
  display: flex;
  align-items: center;
  gap: 8px;

  code {
    flex: 1;
    min-width: 0;
    max-width: 132px;
    padding: 5px 8px;
    border: 1px solid #eef0f3;
    border-radius: 6px;
    background: #f8f9fb;
    color: #475467;
    font-size: 12px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

.set-row--plain {
  padding: 0;
}

.code-colors {
  margin-top: 12px;
}

.code-sample {
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 14px 14px 12px;
  border: 1px dashed #e4e7ec;
  border-radius: 12px;
  background: #fafbfc;
}

.code-sample__label {
  align-self: flex-start;
  font-size: 12px;
  color: #98a2b3;
}

.code-sample__box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  width: 220px;
  max-width: 100%;
  padding: 10px 12px;
  border-radius: 8px;
  box-shadow: 0 2px 8px rgba(16, 24, 40, 0.08);

  strong {
    font-size: 13px;
    font-weight: 700;
    line-height: 1.4;
  }

  span {
    font-size: 10px;
    line-height: 1.4;
    opacity: 0.7;
    word-break: break-all;
  }

  &.is-transparent {
    box-shadow: none;
    border: 1px dashed #d0d5dd;
  }
}

.field {
  display: flex;
  flex-direction: column;
  gap: 8px;

  label {
    font-size: 12px;
    color: #667085;
  }
}

.save-bar {
  position: sticky;
  bottom: 0;
  z-index: 5;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 16px;
  padding: 12px 18px;
  border: 1px solid #edf0f3;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(8px);
  box-shadow: 0 -4px 16px rgba(16, 24, 40, 0.05);
}

.save-bar__tip {
  font-size: 12px;
  color: #98a2b3;
}

.filter-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}

.stat-cards {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

@media (max-width: 720px) {
  .stat-cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .qr-editor {
    grid-template-columns: 1fr;
    gap: 20px;
  }
}

.stat-card {
  border: 1px solid var(--border, #e5e7eb);
  border-radius: 10px;
  padding: 14px 16px;
  background: var(--card, #fff);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.stat-card__label {
  font-size: 12px;
  color: #909399;
}

.stat-card__value {
  font-size: 22px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.dialog-search {
  display: flex;
  gap: 10px;
  margin-bottom: 12px;
}
</style>
