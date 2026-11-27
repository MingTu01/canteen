import { get } from '@/api'

/**
 * 微信公众号 JS-SDK 封装(用于核销「扫一扫」)。
 *
 * - 动态加载官方 jweixin-1.6.0.js
 * - 向后端 /api/wechat/js-config 获取签名
 * - 非微信环境 / 未配置公众号时抛错,由调用方降级为手动输入券码
 */

interface WxJsConfig {
  enabled: boolean
  appId?: string
  timestamp?: number
  nonceStr?: string
  signature?: string
  reason?: string
}

/** 是否在微信内置浏览器 */
export function isWechatBrowser(): boolean {
  return /MicroMessenger/i.test(navigator.userAgent)
}

let sdkLoading: Promise<void> | null = null

/** 动态加载 jweixin SDK */
export function loadWxSdk(): Promise<void> {
  const w = window as unknown as { wx?: unknown }
  if (w.wx) return Promise.resolve()
  if (sdkLoading) return sdkLoading
  sdkLoading = new Promise<void>((resolve, reject) => {
    const script = document.createElement('script')
    script.src = 'https://res.wx.qq.com/open/js/jweixin-1.6.0.js'
    script.async = true
    script.onload = () => resolve()
    script.onerror = () => {
      sdkLoading = null
      reject(new Error('微信 JS-SDK 加载失败'))
    }
    document.head.appendChild(script)
  })
  return sdkLoading
}

/** 调起微信扫一扫,返回扫码内容;用户取消抛错 */
export async function scanQrCode(): Promise<string> {
  if (!isWechatBrowser()) {
    throw new Error('请在微信中打开以使用扫一扫')
  }
  const url = window.location.href.split('#')[0]
  const cfg = await get<WxJsConfig>('/wechat/js-config', { params: { url } })
  if (!cfg || !cfg.enabled) {
    throw new Error(cfg?.reason || '微信扫码不可用')
  }
  await loadWxSdk()
  const wx = (window as unknown as { wx: any }).wx
  return new Promise<string>((resolve, reject) => {
    wx.config({
      debug: false,
      appId: cfg.appId,
      timestamp: cfg.timestamp,
      nonceStr: cfg.nonceStr,
      signature: cfg.signature,
      jsApiList: ['scanQRCode'],
    })
    wx.ready(() => {
      wx.scanQRCode({
        needResult: 1,
        scanType: ['qrCode', 'barCode'],
        success: (res: { resultStr?: string }) => resolve(res?.resultStr || ''),
        fail: () => reject(new Error('已取消扫码')),
        cancel: () => reject(new Error('已取消扫码')),
      })
    })
    wx.error((err: { errMsg?: string }) => {
      reject(new Error(err?.errMsg || '微信鉴权失败'))
    })
  })
}
