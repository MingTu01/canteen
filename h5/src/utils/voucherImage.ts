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
  qrDarkColor?: string
  qrLightColor?: string
  qrLogoUrl?: string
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
  const W = img.naturalWidth || 750
  const H = img.naturalHeight || 1200
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('画布初始化失败')
  ctx.drawImage(img, 0, 0, W, H)

  const qrPx = Math.max(40, Math.round(opts.qrSize * W))
  const qrCanvas = await renderQr(opts, qrPx)
  ctx.drawImage(qrCanvas, Math.round(opts.qrX * W), Math.round(opts.qrY * H), qrPx, qrPx)
  return canvas.toDataURL('image/png')
}

async function renderQr(opts: ComposeOptions, size: number): Promise<HTMLCanvasElement> {
  const dark = opts.qrDarkColor || '#1F2329'
  const light = opts.qrLightColor || '#FFFFFF'
  const style = opts.qrStyle || 'rounded'
  const logo = opts.qrLogoUrl || ''
  try {
    const qr = new QRCodeStyling({
      width: size,
      height: size,
      type: 'canvas',
      data: opts.payload,
      margin: 0,
      qrOptions: { errorCorrectionLevel: logo ? 'H' : 'M' },
      dotsOptions: { color: dark, type: style as never },
      cornersSquareOptions: {
        color: dark,
        type: (style === 'square' ? 'square' : style === 'dots' ? 'dot' : 'extra-rounded') as never,
      },
      cornersDotOptions: { color: dark, type: (style === 'dots' ? 'dot' : 'square') as never },
      backgroundOptions: { color: light },
      image: logo || undefined,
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
    // 降级:纯色方点二维码
    const c = document.createElement('canvas')
    await QRCode.toCanvas(c, opts.payload, {
      width: size,
      margin: 1,
      errorCorrectionLevel: 'M',
      color: { dark, light },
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
