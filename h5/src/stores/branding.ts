import { defineStore } from 'pinia'
import { ref } from 'vue'
import { getBranding } from '@/api/store'
import type { Branding } from '@/api/types'

/**
 * 食堂品牌信息 Store(H5 端)。
 *
 * 缓存策略(参考 terminal,零带宽优先):
 * - branding + etag 持久化到 localStorage,刷新页面秒开。
 * - fetchBranding 带 If-None-Match:后端数据未变返回 304(无 body,零带宽)。
 * - 数据有更新时自动刷新内存与缓存。
 *
 * localStorage key 按门店隔离:不同食堂品牌互不污染。
 */
const cacheKeyOf = (storeId: number) => `canteen_h5_branding_${storeId}`

interface BrandingCache {
  etag: string | null
  data: Branding | null
}

const readCache = (storeId: number): BrandingCache | null => {
  try {
    const raw = localStorage.getItem(cacheKeyOf(storeId))
    return raw ? (JSON.parse(raw) as BrandingCache) : null
  } catch {
    return null
  }
}

const writeCache = (storeId: number, etag: string | null, data: Branding | null): void => {
  try {
    localStorage.setItem(cacheKeyOf(storeId), JSON.stringify({ etag, data }))
  } catch {
    /* 忽略 quota 异常 */
  }
}

/** 图片签名剩余有效期不足 1 天时视为不可用 */
const SIGN_MIN_REMAIN_MS = 24 * 60 * 60 * 1000

/** 缓存里的图片 URL 是否仍可访问(签名未过期) */
function isImageUrlUsable(url?: string): boolean {
  if (!url || !url.includes('/uploads/')) return true
  const m = /[?&]exp=(\d+)/.exec(url)
  if (!m) return false
  return Number(m[1]) - Date.now() > SIGN_MIN_REMAIN_MS
}

function isCacheUsable(data: Branding | null): boolean {
  if (!data) return false
  return [data.logoUrl, data.imageUrl, data.terminalBackgroundUrl, data.h5BannerUrl].every(isImageUrlUsable)
}

export const useBrandingStore = defineStore('branding', () => {
  const branding = ref<Branding | null>(null)
  const etag = ref<string | null>(null)

  /**
   * 拉取指定食堂的品牌信息(带 ETag 304 缓存)。
   * - 有缓存则先用缓存秒开,后台异步校验。
   * - 304:数据未变,保留缓存。
   * - 200:更新内存与缓存。
   * - 网络/接口错误:回退到缓存(若有)。
   */
  const fetchBranding = async (storeId: number): Promise<void> => {
    if (!storeId) {
      branding.value = null
      etag.value = null
      return
    }

    const cache = readCache(storeId)
    const cacheUsable = isCacheUsable(cache?.data ?? null)
    // 缓存里的图片签名仍有效才秒开;临期/过期时不展示,避免出现 403 破图
    if (cache?.data && cacheUsable) {
      branding.value = cache.data
      etag.value = cache.etag
    }

    try {
      // 签名过期时不要带 If-None-Match,并加缓存穿透参数,强制服务端返回 200 + 新签名
      const res = await getBranding(storeId, cacheUsable ? cache?.etag : null, !cacheUsable)
      if (res.status === 304) {
        if (cacheUsable) {
          // 数据未变,保留缓存(如尚未展示则补上)
          if (!branding.value && cache?.data) {
            branding.value = cache.data
          }
          etag.value = cache?.etag || null
          return
        }
        // 兜底:未带 ETag 却返回 304 时,加缓存穿透参数强制再拉一次完整数据
        const fresh = await getBranding(storeId, null, true)
        const freshBody = fresh.data?.data
        if (freshBody) {
          branding.value = freshBody
          etag.value = (fresh.headers['etag'] as string | undefined) ?? null
          writeCache(storeId, etag.value, freshBody)
        }
        return
      }

      const body = res.data
      const newEtag = (res.headers['etag'] as string | undefined) ?? null
      if (body?.data) {
        branding.value = body.data
        etag.value = newEtag
        writeCache(storeId, newEtag, body.data)
      }
    } catch {
      // 网络错误时回退到缓存(若有,已在前面秒开)
    }
  }

  /** 清除品牌缓存(切换门店/登出时调用) */
  const clearBranding = (): void => {
    try {
      Object.keys(localStorage)
        .filter((k) => k.startsWith('canteen_h5_branding_'))
        .forEach((k) => localStorage.removeItem(k))
    } catch {
      /* 忽略 */
    }
    branding.value = null
    etag.value = null
  }

  return {
    // state
    branding,
    etag,
    // actions
    fetchBranding,
    clearBranding,
  }
})
