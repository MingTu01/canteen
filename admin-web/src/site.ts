import { reactive } from 'vue'

/**
 * 站点品牌配置(全局)。
 *
 * 用 fetch 而不是 axios 实例,避免与 router -> api -> store 形成循环依赖;
 * 该配置在登录前就要用(登录页标题、备案号),因此走公开接口。
 */
export const site = reactive({
  name: '企业智慧食堂',
  icpEnabled: false,
  icpNumber: '粤ICP备00000000号-1',
  loaded: false,
})

const API_BASE = import.meta.env.VITE_API_BASE || '/api'

let loading: Promise<void> | null = null

/** 拉取站点配置(只拉一次,失败保持默认值) */
export function loadSiteConfig(): Promise<void> {
  if (site.loaded) return Promise.resolve()
  if (loading) return loading
  loading = fetch(`${API_BASE}/system/site`, { credentials: 'same-origin' })
    .then((r) => (r.ok ? r.json() : null))
    .then((body) => {
      const data = body?.data
      if (data) {
        if (data.name) site.name = data.name
        site.icpEnabled = !!data.icpEnabled
        if (data.icpNumber) site.icpNumber = data.icpNumber
      }
      site.loaded = true
    })
    .catch(() => {
      /* 使用默认值 */
    })
    .finally(() => {
      loading = null
    })
  return loading
}

/** 设置浏览器标签页标题,门店账号可传入门店名覆盖站点名 */
export function applyDocTitle(pageTitle?: string, overrideName?: string): void {
  const base = overrideName || site.name || '企业智慧食堂'
  document.title = pageTitle ? `${pageTitle} - ${base}` : base
}
