import QRCode from 'qrcode'

/**
 * 餐券图片合成:背景图 + 二维码 → PNG dataURL。
 *
 * 背景图通过 fetch 取为 blob 后转 objectURL 绘制,避免跨域污染 canvas 导致 toDataURL 失败。
 * 二维码坐标/大小均为相对背景图的比例(与后台配置一致)。
 */
export interface ComposeOptions {
  templateUrl: string
  payload: string
  qrX: number
  qrY: number
  qrSize: number
}

export async function composeVoucherImage(opts: ComposeOptions): Promise<string> {
  if (!opts.templateUrl) {
    throw new Error('未配置餐券背景图')
  }
  const resp = await fetch(opts.templateUrl, { credentials: 'include' })
  if (!resp.ok) {
    throw new Error('背景图加载失败')
  }
  const blob = await resp.blob()
  const objectUrl = URL.createObjectURL(blob)
  try {
    const img = await loadImage(objectUrl)
    const W = img.naturalWidth || 750
    const H = img.naturalHeight || 1200
    const canvas = document.createElement('canvas')
    canvas.width = W
    canvas.height = H
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('画布初始化失败')
    ctx.drawImage(img, 0, 0, W, H)

    const qrPx = Math.max(40, Math.round(opts.qrSize * W))
    const qrCanvas = document.createElement('canvas')
    await QRCode.toCanvas(qrCanvas, opts.payload, {
      width: qrPx,
      margin: 1,
      errorCorrectionLevel: 'M',
    })
    ctx.drawImage(
      qrCanvas,
      Math.round(opts.qrX * W),
      Math.round(opts.qrY * H),
      qrPx,
      qrPx,
    )
    return canvas.toDataURL('image/png')
  } finally {
    URL.revokeObjectURL(objectUrl)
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
