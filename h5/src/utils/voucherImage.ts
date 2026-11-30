import QRCode from 'qrcode'
import QRCodeStyling from 'qr-code-styling'

/**
 * 餐券图片合成:背景图(本地缓存) + 前端实时二维码 → PNG dataURL。
 *
 * 性能要点:
 * - 背景图按 URL 缓存解码后的 Image,二次生成不再走网络;
 * - 二维码完全在前端生成,后端只负责并发的券记录与签名载荷。
 */
export interface ComposeOptions {
  templateUrl: string
  payload: string
  qrX: number
  qrY: number
  qrSize: number
  qrStyle?: string
  qrEyeStyle?: string
  qrLevel?: string
  qrGradient?: string
  qrGradientColor?: string
  qrMargin?: number
  qrDarkColor?: string
  qrLightColor?: string
  qrLogoUrl?: string
  voucherNo?: string
  peopleCount?: number
  codeBgColor?: string
  codeTextColor?: string
  peopleX?: number
  peopleY?: number
  peopleFont?: number
  peopleFontFamily?: string
  peopleBold?: boolean
  peopleVisible?: boolean
  peopleColor?: string
  peopleBgColor?: string
  codeX?: number
  codeY?: number
  codeFont?: number
  codeFontFamily?: string
  codeBold?: boolean
  codeVisible?: boolean
}

/**
 * 可选字体(全部为 SIL OFL 1.1 协议,免费商用零版权风险)。
 * 字体文件已按"数字+字母+人用餐券码"做子集化,单个 woff2 仅 6~9KB。
 */
const FONT_STACKS: Record<string, string> = {
  default: '-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif',
  sans: '"Voucher Sans", "PingFang SC", sans-serif',
  sansMedium: '"Voucher Sans Medium", "PingFang SC", sans-serif',
  serif: '"Voucher Serif", "Songti SC", serif',
  serifBold: '"Voucher Serif Bold", "Songti SC", serif',
}

const fontReady = new Set<string>()

/** 画布绘制前先确保字体就绪,否则首张券会退回系统字体 */
async function ensureFont(family?: string): Promise<void> {
  const key = family || 'default'
  if (key === 'default' || fontReady.has(key)) return
  const stack = FONT_STACKS[key]
  if (!stack || typeof document === 'undefined' || !document.fonts) return
  const face = stack.split(',')[0].trim()
  try {
    await Promise.all([
      document.fonts.load(`400 48px ${face}`),
      document.fonts.load(`700 48px ${face}`),
    ])
    fontReady.add(key)
  } catch {
    /* 加载失败时退化为系统字体,不阻塞出券 */
  }
}

const imageCache = new Map<string, Promise<HTMLImageElement>>()

/** 预热背景图(页面挂载时调用),之后生成基本无等待 */
export function preloadVoucherTemplate(url: string): void {
  if (!url) return
  getTemplateImage(url).catch(() => {
    /* 预热失败忽略,真正生成时再提示 */
  })
}

function getTemplateImage(url: string): Promise<HTMLImageElement> {
  const hit = imageCache.get(url)
  if (hit) return hit
  const task = (async () => {
    const resp = await fetch(url, { credentials: 'include' })
    if (!resp.ok) throw new Error('背景图加载失败')
    const blob = await resp.blob()
    const objectUrl = URL.createObjectURL(blob)
    try {
      return await loadImage(objectUrl)
    } finally {
      URL.revokeObjectURL(objectUrl)
    }
  })()
  imageCache.set(url, task)
  task.catch(() => imageCache.delete(url))
  return task
}

export async function composeVoucherImage(opts: ComposeOptions): Promise<string> {
  if (!opts.templateUrl) {
    throw new Error('未配置餐券背景图')
  }
  const img = await getTemplateImage(opts.templateUrl)
  await Promise.all([ensureFont(opts.peopleFontFamily), ensureFont(opts.codeFontFamily)])
  const W = img.naturalWidth || 750
  const H = img.naturalHeight || 1200
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('画布初始化失败')
  ctx.drawImage(img, 0, 0, W, H)

  const qrLeft = Math.round(opts.qrX * W)
  const qrPx = Math.max(40, Math.round(opts.qrSize * W))
  const qrCanvas = await renderQr(opts, qrPx)
  const qrTop = Math.round(opts.qrY * H)
  ctx.drawImage(qrCanvas, qrLeft, qrTop, qrPx, qrPx)

  // 人数与券码各自独立定位、字号与颜色,可按门店配置隐藏
  if (opts.voucherNo) {
    if (opts.peopleVisible !== false) {
      drawTextBlock(ctx, {
        x: (opts.peopleX ?? 0.34) * W,
        y: (opts.peopleY ?? 0.75) * H,
        fontSize: Math.max(10, Math.round((opts.peopleFont ?? 0.055) * W)),
        text: `${opts.peopleCount || 1} 人用餐`,
        color: opts.peopleColor || '#1F2329',
        bg: opts.peopleBgColor || 'transparent',
        family: FONT_STACKS[opts.peopleFontFamily || 'default'] || FONT_STACKS.default,
        bold: opts.peopleBold !== false,
        canvasW: W,
        canvasH: H,
      })
    }
    if (opts.codeVisible !== false) {
      drawTextBlock(ctx, {
        x: (opts.codeX ?? 0.34) * W,
        y: (opts.codeY ?? 0.83) * H,
        fontSize: Math.max(9, Math.round((opts.codeFont ?? 0.038) * W)),
        text: `券码 ${opts.voucherNo}`,
        color: opts.codeTextColor || '#1F2329',
        bg: opts.codeBgColor || 'transparent',
        family: FONT_STACKS[opts.codeFontFamily || 'default'] || FONT_STACKS.default,
        bold: opts.codeBold === true,
        canvasW: W,
        canvasH: H,
      })
    }
  }
  return canvas.toDataURL('image/png')
}

interface TextBlockOptions {
  x: number
  y: number
  fontSize: number
  text: string
  color: string
  bg: string
  family: string
  bold: boolean
  canvasW: number
  canvasH: number
}

/** 绘制单个文字块(左上角定位,可选底色,超宽自动缩字号) */
function drawTextBlock(ctx: CanvasRenderingContext2D, o: TextBlockOptions): void {
  const font = (size: number) => `${o.bold ? 700 : 400} ${size}px ${o.family}`
  let fs = o.fontSize
  ctx.font = font(fs)
  const maxW = o.canvasW - 8
  if (ctx.measureText(o.text).width > maxW) {
    fs = Math.max(8, Math.floor(fs * (maxW / ctx.measureText(o.text).width)))
    ctx.font = font(fs)
  }
  const padX = Math.round(fs * 0.35)
  const padY = Math.round(fs * 0.22)
  const textW = ctx.measureText(o.text).width
  const boxW = textW + padX * 2
  const boxH = fs * 1.3 + padY * 2
  let x = o.x
  let y = o.y
  if (x + boxW > o.canvasW - 4) x = Math.max(4, o.canvasW - 4 - boxW)
  if (y + boxH > o.canvasH - 4) y = Math.max(4, o.canvasH - 4 - boxH)

  ctx.save()
  if (o.bg && o.bg !== 'transparent') {
    ctx.fillStyle = o.bg
    roundRect(ctx, x, y, boxW, boxH, Math.round(fs * 0.35))
    ctx.fill()
  }
  ctx.fillStyle = o.color
  ctx.font = font(fs)
  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  ctx.fillText(o.text, x + padX, y + boxH / 2)
  ctx.restore()
}

function roundRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
): void {
  const radius = Math.min(r, w / 2, h / 2)
  ctx.beginPath()
  ctx.moveTo(x + radius, y)
  ctx.arcTo(x + w, y, x + w, y + h, radius)
  ctx.arcTo(x + w, y + h, x, y + h, radius)
  ctx.arcTo(x, y + h, x, y, radius)
  ctx.arcTo(x, y, x + w, y, radius)
  ctx.closePath()
}

/** 把图片取成 dataURL,避免 canvas 绘制时受跨域/签名影响 */
async function fetchAsDataUrl(url: string): Promise<string | undefined> {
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

async function renderQr(opts: ComposeOptions, size: number): Promise<HTMLCanvasElement> {
  const dark = opts.qrDarkColor || '#1F2329'
  const light = opts.qrLightColor || '#FFFFFF'
  const style = opts.qrStyle || 'rounded'
  const eye = opts.qrEyeStyle || 'auto'
  const logo = opts.qrLogoUrl || ''
  const logoData = logo ? await fetchAsDataUrl(logo) : undefined
  // 有 LOGO 时强制 H 级,保证遮挡后仍可识别
  const level = (logo ? 'H' : (opts.qrLevel || 'M')) as 'L' | 'M' | 'Q' | 'H'
  // 码眼"跟随码点"时按码点样式推导,保持与旧配置视觉一致
  const eyeSquare = eye === 'auto'
    ? (style === 'square' ? 'square' : style === 'dots' ? 'dot' : 'extra-rounded')
    : (eye === 'rounded' ? 'extra-rounded' : eye)
  const eyeDot = eye === 'auto' ? (style === 'dots' ? 'dot' : 'square') : (eye === 'dot' ? 'dot' : 'square')
  const marginPx = Math.round(size * Math.max(0, Math.min(0.1, opts.qrMargin ?? 0)))
  const gradientMode = opts.qrGradient || 'none'
  const dotsOptions = gradientMode === 'none'
    ? { color: dark, type: style as never }
    : {
        type: style as never,
        gradient: {
          type: gradientMode as 'linear' | 'radial',
          rotation: Math.PI / 4,
          colorStops: [
            { offset: 0, color: dark },
            { offset: 1, color: opts.qrGradientColor || dark },
          ],
        },
      }
  try {
    const qr = new QRCodeStyling({
      width: size,
      height: size,
      type: 'canvas',
      data: opts.payload,
      margin: marginPx,
      qrOptions: { errorCorrectionLevel: level },
      dotsOptions,
      cornersSquareOptions: { color: dark, type: eyeSquare as never },
      cornersDotOptions: { color: dark, type: eyeDot as never },
      backgroundOptions: { color: light === 'transparent' ? 'rgba(0,0,0,0)' : light },
      image: logoData,
      imageOptions: { crossOrigin: 'anonymous', margin: 4, imageSize: 0.35, hideBackgroundDots: true },
    })
    const blob = (await qr.getRawData('png')) as Blob | null
    if (!blob) throw new Error('no blob')
    const bmp = await createImageBitmap(blob)
    const c = document.createElement('canvas')
    c.width = size
    c.height = size
    c.getContext('2d')!.drawImage(bmp, 0, 0, size, size)
    bmp.close()
    return c
  } catch {
    // 降级:纯色方点二维码(不支持透明底色,降级为白色)
    const c = document.createElement('canvas')
    await QRCode.toCanvas(c, opts.payload, {
      width: size,
      margin: 1,
      errorCorrectionLevel: level,
      color: { dark, light: light === 'transparent' ? '#FFFFFF' : light },
    })
    return c
  }
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error('背景图解析失败'))
    img.src = src
  })
}
