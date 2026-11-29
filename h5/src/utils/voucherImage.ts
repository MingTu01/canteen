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
  codeBgColor?: string
  codeTextColor?: string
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

  const qrLeft = Math.round(opts.qrX * W)
  const qrPx = Math.max(40, Math.round(opts.qrSize * W))
  const qrCanvas = await renderQr(opts, qrPx)
  const qrTop = Math.round(opts.qrY * H)
  ctx.drawImage(qrCanvas, qrLeft, qrTop, qrPx, qrPx)

  // 券码文字与后台预览保持一致:与二维码同宽、紧贴二维码下方(空间不足则上方)
  if (opts.voucherNo) {
    drawCodeBadge(
      ctx,
      H,
      qrLeft,
      qrTop,
      qrPx,
      opts.voucherNo,
      opts.peopleCount || 1,
      opts.codeBgColor || 'transparent',
      opts.codeTextColor || '#1F2329',
    )
  }
  return canvas.toDataURL('image/png')
}

function drawCodeBadge(
  ctx: CanvasRenderingContext2D,
  H: number,
  qrLeft: number,
  qrTop: number,
  qrPx: number,
  voucherNo: string,
  peopleCount: number,
  bgColor: string,
  textColor: string,
): void {
  const fs = Math.max(10, Math.round(qrPx * 0.085))
  const fs2 = Math.round(fs * 0.82)
  const padX = Math.round(fs * 0.45)
  const padY = Math.round(fs * 0.35)
  const gapLine = Math.round(fs * 0.15)
  const line1H = Math.round(fs * 1.25)
  const line2H = Math.round(fs2 * 1.25)
  const blockH = padY * 2 + line1H + gapLine + line2H
  const gapQr = Math.round(qrPx * 0.06)

  let top = qrTop + qrPx + gapQr
  if (top + blockH > H - 4) top = qrTop - gapQr - blockH
  top = Math.max(4, Math.min(H - blockH - 4, top))

  const boxW = qrPx
  const cx = qrLeft + boxW / 2

  ctx.save()
  if (bgColor && bgColor !== 'transparent') {
    ctx.fillStyle = bgColor
    roundRect(ctx, qrLeft, top, boxW, blockH, Math.min(12, Math.round(fs * 0.5)))
    ctx.fill()
  }
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillStyle = textColor
  ctx.font = `700 ${fs}px -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif`
  ctx.fillText(`${peopleCount} 人用餐`, cx, top + padY + line1H / 2)
  ctx.globalAlpha = 0.7
  ctx.font = `500 ${fs2}px -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif`
  const codeLabel = `券码 ${voucherNo}`
  // 文字过长时按可用宽度收缩,避免溢出背景图
  const maxW = boxW - padX * 2
  if (maxW > 0 && ctx.measureText(codeLabel).width > maxW) {
    ctx.font = `500 ${Math.max(8, Math.floor(fs2 * (maxW / ctx.measureText(codeLabel).width)))}px -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif`
  }
  ctx.fillText(codeLabel, cx, top + padY + line1H + gapLine + line2H / 2)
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
  const logo = opts.qrLogoUrl || ''
  const logoData = logo ? await fetchAsDataUrl(logo) : undefined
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
      errorCorrectionLevel: 'M',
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
