<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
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
import { Plus, Trash2, Download, ShieldCheck, Image as ImageIcon, QrCode, RotateCcw } from 'lucide-vue-next'
import QRCodeStyling from 'qr-code-styling'
import Layout from '@/components/Layout.vue'
import PageContainer from '@/components/PageContainer.vue'
import ImageUploader from '@/components/ImageUploader.vue'
import { useAuthStore } from '@/stores/auth'
import { voucherApi } from '@/api/voucher'
import type { VoucherConfig, VoucherRecord, VoucherStaff, VoucherStat } from '@/api/voucher'

const authStore = useAuthStore()
const storeId = computed(() => authStore.storeId || 0)
const activeTab = ref('records')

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
  qrEyeStyle: 'auto',
  qrLevel: 'M',
  qrGradient: 'none',
  qrGradientColor: '#0065FD',
  qrMargin: 0,
  qrDarkColor: '#1F2329',
  qrLightColor: '#FFFFFF',
  qrLogoUrl: '',
  codeBgColor: 'transparent',
  codeTextColor: '#1F2329',
  peopleX: 0.34,
  peopleY: 0.75,
  peopleFont: 0.055,
  peopleFontFamily: 'default',
  peopleBold: true,
  peopleVisible: true,
  peopleColor: '#1F2329',
  peopleBgColor: 'transparent',
  codeX: 0.34,
  codeY: 0.83,
  codeFont: 0.038,
  codeFontFamily: 'default',
  codeBold: false,
  codeVisible: true,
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
/** 预览宽度跟随容器自适应,窗口缩小时元素按同一基准缩放,不会溢出预览区 */
const previewW = ref(340)
const previewRef = ref<HTMLElement | null>(null)
let previewObserver: ResizeObserver | null = null
const imgRatio = ref(1) // 背景图 高/宽
const previewH = computed(() => Math.max(1, Math.round(previewW.value * imgRatio.value)))

onMounted(() => {
  if (!previewRef.value) return
  previewObserver = new ResizeObserver((entries) => {
    const w = Math.floor(entries[0].contentRect.width)
    if (w > 0) previewW.value = Math.min(w, 460)
  })
  previewObserver.observe(previewRef.value)
})

onBeforeUnmount(() => previewObserver?.disconnect())

const onImgLoad = (e: Event) => {
  const img = e.target as HTMLImageElement
  if (img.naturalWidth > 0) {
    imgRatio.value = img.naturalHeight / img.naturalWidth
  }
}

const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v))

const maxQrY = computed(() => {
  if (previewH.value <= 0) return 1
  return Math.max(0, 1 - (config.qrSize * previewW.value) / previewH.value)
})

const boxStyle = computed(() => ({
  left: `${config.qrX * previewW.value}px`,
  top: `${config.qrY * previewH.value}px`,
  width: `${config.qrSize * previewW.value}px`,
  height: `${config.qrSize * previewW.value}px`,
}))

/* ===== 二维码实时预览(示例数据,仅用于看样式/大小/位置) ===== */
const qrPreviewUrl = ref('')
const qrPreviewError = ref('')
let qrPreviewTimer: ReturnType<typeof setTimeout> | null = null
let qrPreviewObjectUrl = ''

const samplePeople = 3
const sampleCode = 'V202611270000000001'
const PREVIEW_QR_DATA = `${sampleCode}ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcdef`

/* 三个元素(二维码 / 人数 / 券码)各自独立定位、字号与颜色 */
type ElKey = 'qr' | 'people' | 'code'
const selected = ref<ElKey>('qr')

/** 色板拖动时即时生效(Element 默认要等面板确认) */
type ColorKey =
  | 'qrDarkColor'
  | 'qrLightColor'
  | 'peopleColor'
  | 'peopleBgColor'
  | 'codeTextColor'
  | 'codeBgColor'
const onActiveColor = (key: ColorKey, c: string | null) => {
  if (c) config[key] = c
}

/** 底色可选"透明" */
const BG_PRESETS = ['transparent', '#FFFFFF', '#F2F4F7', '#1F2329', '#FF6B2C', '#0065FD']

/** 可选免费商用字体(H5 合成端使用同一套字体文件,保证预览与成品一致) */
const FONT_OPTIONS = [
  { label: '默认(系统黑体)', value: 'default' },
  { label: '思源黑体', value: 'sans' },
  { label: '思源黑体 · 中黑', value: 'sansMedium' },
  { label: '思源宋体', value: 'serif' },
  { label: '思源宋体 · 粗宋', value: 'serifBold' },
]
const FONT_STACKS: Record<string, string> = {
  default: '-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif',
  sans: '"Voucher Sans", "PingFang SC", sans-serif',
  sansMedium: '"Voucher Sans Medium", "PingFang SC", sans-serif',
  serif: '"Voucher Serif", "Songti SC", serif',
  serifBold: '"Voucher Serif Bold", "Songti SC", serif',
}

function textBoxStyle(
  x: number,
  y: number,
  font: number,
  color: string,
  bg: string,
  family: string,
  bold: boolean,
) {
  const fs = Math.max(7, font * previewW.value)
  const filled = !!bg && bg !== 'transparent'
  return {
    left: `${x * previewW.value}px`,
    top: `${y * previewH.value}px`,
    fontSize: `${fs}px`,
    lineHeight: '1.3',
    color: color || '#1F2329',
    fontFamily: FONT_STACKS[family] || FONT_STACKS.default,
    fontWeight: bold ? 700 : 400,
    background: filled ? bg : 'transparent',
    padding: `${Math.round(fs * 0.22)}px ${Math.round(fs * 0.35)}px`,
    borderRadius: `${Math.round(fs * 0.35)}px`,
    boxShadow: filled ? '0 2px 8px rgba(16, 24, 40, 0.10)' : 'none',
  }
}

const peopleStyle = computed(() =>
  textBoxStyle(
    config.peopleX,
    config.peopleY,
    config.peopleFont,
    config.peopleColor,
    config.peopleBgColor,
    config.peopleFontFamily,
    config.peopleBold,
  ),
)
const codeStyle = computed(() =>
  textBoxStyle(
    config.codeX,
    config.codeY,
    config.codeFont,
    config.codeTextColor,
    config.codeBgColor,
    config.codeFontFamily,
    config.codeBold,
  ),
)

const isTransparent = (c: string) => !c || c === 'transparent'
/** 透明时颜色选择器显示白色,避免 '#transparent' 进入取色器报错 */
const pickValue = (c: string) => (isTransparent(c) ? '#FFFFFF' : c)
type BgKey = 'qrLightColor' | 'peopleBgColor' | 'codeBgColor'
const setBg = (key: BgKey, c: string | null) => {
  config[key] = c || '#FFFFFF'
}

function posOf(key: ElKey): { x: number; y: number } {
  if (key === 'qr') return { x: config.qrX, y: config.qrY }
  if (key === 'people') return { x: config.peopleX, y: config.peopleY }
  return { x: config.codeX, y: config.codeY }
}

function setPos(key: ElKey, x: number, y: number): void {
  const cx = clamp(x, 0, 1)
  const cy = clamp(y, 0, 1)
  if (key === 'qr') {
    config.qrX = clamp(cx, 0, Math.max(0, 1 - config.qrSize))
    config.qrY = clamp(cy, 0, maxQrY.value)
  } else if (key === 'people') {
    // 文字元素保留 10% 以上可见,避免拖出预览区后无法再选中
    config.peopleX = clamp(cx, 0, 0.9)
    config.peopleY = clamp(cy, 0, 0.92)
  } else {
    config.codeX = clamp(cx, 0, 0.9)
    config.codeY = clamp(cy, 0, 0.92)
  }
}

/** 一键把二维码 / 人数 / 券码摆回默认位置 */
function resetLayout(): void {
  config.qrX = 0.34
  config.qrY = 0.42
  config.peopleX = 0.34
  config.peopleY = 0.75
  config.codeX = 0.34
  config.codeY = 0.83
  ElMessage.success('位置已重置')
}

const SIZES: Record<ElKey, { min: number; max: number; step: number }> = {
  qr: { min: 0.1, max: 0.6, step: 0.01 },
  people: { min: 0.02, max: 0.14, step: 0.002 },
  code: { min: 0.015, max: 0.1, step: 0.002 },
}
const sizeRange = computed(() => SIZES[selected.value])
const sizeTitle = computed(() =>
  selected.value === 'qr' ? '二维码大小' : selected.value === 'people' ? '人数文字大小' : '券码文字大小',
)
const sizeValue = computed({
  get: () => {
    if (selected.value === 'qr') return config.qrSize
    if (selected.value === 'people') return config.peopleFont
    return config.codeFont
  },
  set: (v: number) => {
    if (selected.value === 'qr') {
      config.qrSize = v
      onSizeChange()
    } else if (selected.value === 'people') {
      config.peopleFont = v
    } else {
      config.codeFont = v
    }
  },
})

const sizeText = computed(() => {
  const v = sizeValue.value
  return selected.value === 'qr' ? `${Math.round(v * 100)}%` : `${(v * 100).toFixed(1)}%`
})
const selectedPos = computed(() => posOf(selected.value))

function dotType(style: string): string {
  if (style === 'square') return 'square'
  if (style === 'dots') return 'dot'
  return 'extra-rounded'
}

/** 码眼样式:auto 时跟随码点样式(与 H5 合成逻辑保持一致) */
function eyeSquareType(style: string, eye: string): string {
  if (eye === 'auto') return dotType(style)
  return eye === 'rounded' ? 'extra-rounded' : eye
}
function eyeDotType(style: string, eye: string): string {
  if (eye === 'auto') return style === 'dots' ? 'dot' : 'square'
  return eye === 'dot' ? 'dot' : 'square'
}

async function renderQrPreview(): Promise<void> {
  try {
    const dark = config.qrDarkColor || '#1F2329'
    const logo = config.qrLogoUrl ? await toDataUrl(config.qrLogoUrl) : undefined
    const level = logo ? 'H' : (config.qrLevel || 'M')
    const dotsOptions = (config.qrGradient || 'none') === 'none'
      ? { color: dark, type: (config.qrStyle || 'rounded') as never }
      : {
          type: (config.qrStyle || 'rounded') as never,
          gradient: {
            type: config.qrGradient as 'linear' | 'radial',
            rotation: Math.PI / 4,
            colorStops: [
              { offset: 0, color: dark },
              { offset: 1, color: config.qrGradientColor || dark },
            ],
          },
        }
    const qr = new QRCodeStyling({
      width: 360,
      height: 360,
      type: 'canvas',
      data: PREVIEW_QR_DATA,
      margin: Math.round(360 * Math.max(0, Math.min(0.1, config.qrMargin || 0))),
      qrOptions: { errorCorrectionLevel: level as never },
      dotsOptions,
      cornersSquareOptions: {
        color: dark,
        type: eyeSquareType(config.qrStyle, config.qrEyeStyle || 'auto') as never,
      },
      cornersDotOptions: {
        color: dark,
        type: eyeDotType(config.qrStyle, config.qrEyeStyle || 'auto') as never,
      },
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
  () => [config.qrStyle, config.qrEyeStyle, config.qrLevel, config.qrGradient, config.qrGradientColor, config.qrMargin, config.qrDarkColor, config.qrLightColor, config.qrLogoUrl],
  scheduleQrPreview,
)

let dragging: { key: ElKey; sx: number; sy: number; x0: number; y0: number } | null = null

const startDrag = (key: ElKey, e: PointerEvent) => {
  selected.value = key
  const p = posOf(key)
  dragging = { key, sx: e.clientX, sy: e.clientY, x0: p.x, y0: p.y }
  ;(e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId)
}

const onDragMove = (e: PointerEvent) => {
  if (!dragging) return
  const dx = (e.clientX - dragging.sx) / previewW.value
  const dy = (e.clientY - dragging.sy) / previewH.value
  setPos(dragging.key, dragging.x0 + dx, dragging.y0 + dy)
}

const endDrag = () => {
  dragging = null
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

/** 派发记录默认只查当天 */
function todayRange(): [string, string] {
  const d = new Date()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  const s = `${d.getFullYear()}-${m}-${day}`
  return [s, s]
}

const filters = reactive<{
  status: number | undefined
  dateRange: [string, string] | null
  keyword: string
}>({ status: undefined, dateRange: todayRange(), keyword: '' })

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
  filters.dateRange = todayRange()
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
  loadRecords()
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
            <ElTableColumn prop="remark" label="备注" min-width="140" show-overflow-tooltip>
              <template #default="{ row }">{{ row.remark || '—' }}</template>
            </ElTableColumn>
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
              <p class="panel__tip">上传后可在下方预览区分别拖动二维码、人数、券码调整位置。</p>
            </section>

            <section class="panel panel--wide">
              <header class="panel__hd">
                <div class="panel__icon is-violet"><QrCode :size="18" /></div>
                <div>
                  <h3 class="panel__title">元素布局</h3>
                  <p class="panel__desc">二维码 / 人数 / 券码可分别拖动调整位置、大小、点样式与配色</p>
                </div>
                <ElButton class="panel__reset" size="small" plain @click="resetLayout">
                  <RotateCcw :size="14" style="margin-right: 4px" />
                  重置位置
                </ElButton>
              </header>
              <div class="qr-editor">
                <div class="qr-editor__preview" ref="previewRef">
                  <div class="qr-editor__stage" :style="{ width: previewW + 'px', height: previewH + 'px' }">
                    <img
                      v-if="config.templateImageUrl"
                      :src="config.templateImageUrl"
                      class="qr-editor__bg"
                      alt="背景图"
                      @load="onImgLoad"
                    />
                    <div v-else class="qr-editor__placeholder">请先上传背景图</div>
                    <template v-if="config.templateImageUrl">
                      <div
                        class="qr-el qr-el--qr"
                        :class="{ 'is-active': selected === 'qr' }"
                        :style="boxStyle"
                        @pointerdown.stop="startDrag('qr', $event)"
                        @pointermove="onDragMove"
                        @pointerup="endDrag"
                        @pointercancel="endDrag"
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
                        v-show="config.peopleVisible"
                        class="qr-el qr-el--text"
                        :class="{ 'is-active': selected === 'people' }"
                        :style="peopleStyle"
                        @pointerdown.stop="startDrag('people', $event)"
                        @pointermove="onDragMove"
                        @pointerup="endDrag"
                        @pointercancel="endDrag"
                      >{{ samplePeople }} 人用餐</div>
                      <div
                        v-show="config.codeVisible"
                        class="qr-el qr-el--text"
                        :class="{ 'is-active': selected === 'code' }"
                        :style="codeStyle"
                        @pointerdown.stop="startDrag('code', $event)"
                        @pointermove="onDragMove"
                        @pointerup="endDrag"
                        @pointercancel="endDrag"
                      >券码 {{ sampleCode }}</div>
                    </template>
                  </div>
                  <p class="qr-editor__coord">拖动二维码、人数、券码可分别调整位置</p>
                </div>

                <div class="qr-editor__controls">
                  <div class="el-switch">
                    <button type="button" :class="{ active: selected === 'qr' }" @click="selected = 'qr'">二维码</button>
                    <button type="button" :class="{ active: selected === 'people' }" @click="selected = 'people'">人数</button>
                    <button type="button" :class="{ active: selected === 'code' }" @click="selected = 'code'">券码</button>
                  </div>
                  <div class="field">
                    <label>{{ sizeTitle }}</label>
                    <div class="size-line">
                      <ElSlider
                        v-model="sizeValue"
                        :min="sizeRange.min"
                        :max="sizeRange.max"
                        :step="sizeRange.step"
                        style="flex: 1"
                      />
                      <b>{{ sizeText }}</b>
                    </div>
                  </div>

                  <template v-if="selected === 'qr'">
                    <div class="field">
                      <label>码点样式</label>
                      <ElSelect v-model="config.qrStyle" style="width: 100%">
                        <ElOption label="圆点" value="rounded" />
                        <ElOption label="圆角方块" value="extra-rounded" />
                        <ElOption label="小圆点" value="dots" />
                        <ElOption label="经典" value="classy" />
                        <ElOption label="优雅圆角" value="classy-rounded" />
                        <ElOption label="方块" value="square" />
                      </ElSelect>
                    </div>
                    <div class="field">
                      <label>填充方式</label>
                      <ElSelect v-model="config.qrGradient" style="width: 100%">
                        <ElOption label="纯色" value="none" />
                        <ElOption label="线性渐变" value="linear" />
                        <ElOption label="径向渐变" value="radial" />
                      </ElSelect>
                    </div>
                    <div v-if="config.qrGradient !== 'none'" class="field">
                      <label>渐变第二色</label>
                      <div class="color-line">
                        <ElColorPicker
                          v-model="config.qrGradientColor"
                          @active-change="(c) => c && (config.qrGradientColor = c)"
                        />
                        <code>{{ config.qrGradientColor }}</code>
                      </div>
                    </div>
                    <div class="field">
                      <label>留白</label>
                      <div class="size-line">
                        <ElSlider v-model="config.qrMargin" :min="0" :max="0.1" :step="0.01" style="flex: 1" />
                        <b>{{ Math.round(config.qrMargin * 100) }}%</b>
                      </div>
                    </div>
                    <div class="field">
                      <label>码眼样式</label>
                      <ElSelect v-model="config.qrEyeStyle" style="width: 100%">
                        <ElOption label="跟随码点样式" value="auto" />
                        <ElOption label="方角" value="square" />
                        <ElOption label="圆角" value="rounded" />
                        <ElOption label="圆形" value="dot" />
                      </ElSelect>
                    </div>
                    <div class="field">
                      <label>容错等级</label>
                      <ElSelect v-model="config.qrLevel" style="width: 100%">
                        <ElOption label="L · 7%（画面最干净）" value="L" />
                        <ElOption label="M · 15%（默认）" value="M" />
                        <ElOption label="Q · 25%（更耐污损）" value="Q" />
                        <ElOption label="H · 30%（最强，适合加 LOGO）" value="H" />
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
                      <label>二维码底色</label>
                      <div class="color-line">
                        <ElColorPicker
                          :model-value="pickValue(config.qrLightColor)"
                          @update:model-value="(c) => setBg('qrLightColor', c)"
                          @active-change="(c) => c && onActiveColor('qrLightColor', c)"
                        />
                        <code>{{ isTransparent(config.qrLightColor) ? '透明' : config.qrLightColor }}</code>
                      </div>
                      <div class="bg-presets">
                        <button
                          v-for="c in BG_PRESETS"
                          :key="c"
                          type="button"
                          class="bg-swatch"
                          :class="{ 'is-on': config.qrLightColor === c, 'is-transparent': c === 'transparent' }"
                          :style="c === 'transparent' ? undefined : { background: c }"
                          :title="c === 'transparent' ? '透明' : c"
                          @click="setBg('qrLightColor', c)"
                        />
                      </div>
                    </div>
                    <div class="field">
                      <label>居中 LOGO</label>
                      <ImageUploader v-model="config.qrLogoUrl" label="LOGO" :preview-size="48" loose hint="PNG 透明底最佳" />
                    </div>
                  </template>

                  <template v-else-if="selected === 'people'">
                    <div class="field field--inline">
                      <label>在餐券上显示人数</label>
                      <ElSwitch v-model="config.peopleVisible" />
                    </div>
                    <div class="field">
                      <label>字体</label>
                      <ElSelect v-model="config.peopleFontFamily" style="width: 100%">
                        <ElOption v-for="f in FONT_OPTIONS" :key="f.value" :label="f.label" :value="f.value" />
                      </ElSelect>
                    </div>
                    <div class="field field--inline">
                      <label>加粗</label>
                      <ElSwitch v-model="config.peopleBold" />
                    </div>
                    <div class="field">
                      <label>文字颜色</label>
                      <div class="color-line">
                        <ElColorPicker
                          v-model="config.peopleColor"
                          @active-change="(c) => onActiveColor('peopleColor', c)"
                        />
                        <code>{{ config.peopleColor }}</code>
                      </div>
                    </div>
                    <div class="field">
                      <label>文字底色</label>
                      <div class="color-line">
                        <ElColorPicker
                          :model-value="pickValue(config.peopleBgColor)"
                          @update:model-value="(c) => setBg('peopleBgColor', c)"
                          @active-change="(c) => c && onActiveColor('peopleBgColor', c)"
                        />
                        <code>{{ isTransparent(config.peopleBgColor) ? '透明' : config.peopleBgColor }}</code>
                      </div>
                      <div class="bg-presets">
                        <button
                          v-for="c in BG_PRESETS"
                          :key="c"
                          type="button"
                          class="bg-swatch"
                          :class="{ 'is-on': config.peopleBgColor === c, 'is-transparent': c === 'transparent' }"
                          :style="c === 'transparent' ? undefined : { background: c }"
                          :title="c === 'transparent' ? '透明' : c"
                          @click="setBg('peopleBgColor', c)"
                        />
                      </div>
                    </div>
                  </template>

                  <template v-else>
                    <div class="field field--inline">
                      <label>在餐券上显示券码</label>
                      <ElSwitch v-model="config.codeVisible" />
                    </div>
                    <div class="field">
                      <label>字体</label>
                      <ElSelect v-model="config.codeFontFamily" style="width: 100%">
                        <ElOption v-for="f in FONT_OPTIONS" :key="f.value" :label="f.label" :value="f.value" />
                      </ElSelect>
                    </div>
                    <div class="field field--inline">
                      <label>加粗</label>
                      <ElSwitch v-model="config.codeBold" />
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
                    <div class="field">
                      <label>文字底色</label>
                      <div class="color-line">
                        <ElColorPicker
                          :model-value="pickValue(config.codeBgColor)"
                          @update:model-value="(c) => setBg('codeBgColor', c)"
                          @active-change="(c) => c && onActiveColor('codeBgColor', c)"
                        />
                        <code>{{ isTransparent(config.codeBgColor) ? '透明' : config.codeBgColor }}</code>
                      </div>
                      <div class="bg-presets">
                        <button
                          v-for="c in BG_PRESETS"
                          :key="c"
                          type="button"
                          class="bg-swatch"
                          :class="{ 'is-on': config.codeBgColor === c, 'is-transparent': c === 'transparent' }"
                          :style="c === 'transparent' ? undefined : { background: c }"
                          :title="c === 'transparent' ? '透明' : c"
                          @click="setBg('codeBgColor', c)"
                        />
                      </div>
                    </div>
                  </template>

                  <div class="pos-readout">
                    <span>当前位置</span>
                    <code>X {{ selectedPos.x.toFixed(2) }} / Y {{ selectedPos.y.toFixed(2) }}</code>
                  </div>
                  <p class="panel__tip">预览按模板实际比例渲染，保存后 H5 合成成品与预览一致。</p>
                </div>
              </div>
            </section>

          </div>

          <div class="save-bar">
            <span class="save-bar__tip">修改后需保存才会应用到 H5 派发</span>
            <ElButton type="primary" size="large" :loading="savingConfig" @click="saveConfig">保存设置</ElButton>
          </div>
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

/* 跨两列的整宽面板(元素布局已合并样式设置) */
.panel--wide {
  grid-column: 1 / -1;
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

.panel__reset {
  margin-left: auto;
  flex: none;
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
  /* 左侧大预览、右侧紧凑控件 */
  grid-template-columns: minmax(0, 1fr) minmax(300px, 420px);
  gap: 18px;
  align-items: start;
}

.qr-editor__preview {
  grid-column: 1;
  grid-row: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  min-width: 0;
}

.qr-editor__controls {
  grid-column: 2;
  grid-row: 1;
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

.qr-el {
  position: absolute;
  box-sizing: border-box;
  cursor: move;
  user-select: none;
  touch-action: none;
  transition: outline-color 0.15s ease;

  &.is-active {
    outline: 1.5px dashed #2f6fed;
    outline-offset: 3px;
  }
}

.qr-el--qr {
  display: flex;
  align-items: center;
  justify-content: center;
  border: 2px dashed rgba(47, 111, 237, 0.45);
  border-radius: 6px;
  background: transparent;
  color: #1d4ed8;
  font-size: 11px;
}

.qr-el--text {
  white-space: nowrap;
}

.qr-editor__qr {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: contain;
  border-radius: 2px;
  pointer-events: none;
}

.size-line {
  display: flex;
  align-items: center;
  gap: 12px;

  b {
    width: 48px;
    text-align: right;
    font-size: 12px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: #101828;
  }
}

.pos-readout {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 10px;
  border: 1px solid #eef0f3;
  border-radius: 8px;
  background: #f8f9fb;
  font-size: 12px;
  color: #667085;

  code {
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    color: #475467;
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

.qr-editor__controls .panel__tip {
  margin-top: 0;
}

.field-row {
  display: flex;
  flex-direction: column;
  gap: 14px;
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

.el-switch {
  display: inline-flex;
  align-self: flex-start;
  padding: 3px;
  gap: 2px;
  border-radius: 9px;
  background: #f2f4f7;

  button {
    padding: 5px 14px;
    border: none;
    border-radius: 7px;
    background: transparent;
    color: #667085;
    font-size: 12px;
    font-weight: 500;
    white-space: nowrap;
    cursor: pointer;
    transition: all 0.15s ease;

    &:hover {
      color: #344054;
    }

    &.active {
      background: #ffffff;
      color: #101828;
      font-weight: 600;
      box-shadow: 0 1px 3px rgba(16, 24, 40, 0.12);
    }
  }
}

.bg-presets {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
}

.bg-swatch {
  width: 22px;
  height: 22px;
  padding: 0;
  border: 1px solid #e4e7ec;
  border-radius: 6px;
  cursor: pointer;
  transition: transform 0.12s ease, box-shadow 0.12s ease;

  &:hover {
    transform: translateY(-1px);
  }

  &.is-on {
    box-shadow: 0 0 0 2px #ffffff, 0 0 0 3.5px #2f6fed;
  }

  &.is-transparent {
    background-image: linear-gradient(45deg, #cbd2dc 25%, transparent 25%),
      linear-gradient(-45deg, #cbd2dc 25%, transparent 25%),
      linear-gradient(45deg, transparent 75%, #cbd2dc 75%),
      linear-gradient(-45deg, transparent 75%, #cbd2dc 75%);
    background-size: 7px 7px;
    background-position: 0 0, 0 3.5px, 3.5px -3.5px, -3.5px 0;
    background-color: #ffffff;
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

/* 加粗等单行开关:标签与开关同一行 */
.field--inline {
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
}

.panel > .el-switch + .field,
.panel > .el-switch + .field-row,
.panel > .field + .field,
.panel > .field + .field-row,
.panel > .field-row + .field,
.panel > .field-row + .field-row {
  margin-top: 16px;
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

  .qr-editor__preview,
  .qr-editor__controls {
    grid-column: auto;
    grid-row: auto;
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
