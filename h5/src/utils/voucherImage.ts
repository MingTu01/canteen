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
  voucherNo?: string
  peopleCount?: number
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
  const qrTop = Math.round(opts.qrY * H)
  ctx.drawImage(qrCanvas, Math.round(opts.qrX * W), qrTop, qrPx, qrPx)

  // 在二维码下方(空间不足则上方)绘制券码,方便客户/核销员手动输入
  if (opts.voucherNo) {
    drawCodeBadge(ctx, W, H, qrTop, qrPx, opts.voucherNo, opts.peopleCount || 1)
  }
  return canvas.toDataURL('image/png')
}

function drawCodeBadge(
  ctx: CanvasRenderingContext2D,
  W: number,
  H: number,
  qrTop: number,
  qrPx: number,
  voucherNo: string,
  peopleCount: number,
): void {
  const fs = Math.max(14, Math.round(W * 0.032))
  const text = `${voucherNo} · ${peopleCount} 人`
  ctx.font = `600 ${fs}px -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif`
  const tw = ctx.measureText(text).width
  const padX = Math.round(fs * 0.8)
  const padY = Math.round(fs * 0.5)
  const boxW = Math.min(W - 24, tw + padX * 2)
  const boxH = fs + padY * 2
  const bx = Math.round((W - boxW) / 2)
  const gap = Math.round(fs * 0.6)
  let by = qrTop + qrPx + gap
  if (by + boxH > H - 12) by = qrTop - boxH - gap
  by = Math.max(12, Math.min(H - boxH - 12, by))

  ctx.save()
  ctx.shadowColor = 'rgba(0, 0, 0, 0.16)'
  ctx.shadowBlur = Math.round(fs * 0.5)
  ctx.shadowOffsetY = Math.round(fs * 0.12)
  ctx.fillStyle = 'rgba(255, 255, 255, 0.95)'
  roundRect(ctx, bx, by, boxW, boxH, boxH / 2)
  ctx.fill()
  ctx.restore()

  ctx.fillStyle = '#1F2329'
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillText(text, bx + boxW / 2, by + boxH / 2 + 1)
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
