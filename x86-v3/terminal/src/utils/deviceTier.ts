/**
 * 设备能力分级(V2 低配优化)
 *
 * ============================================================================
 * 为什么需要
 * ============================================================================
 * 食堂终端的硬件跨度极大:从 i5 + 8GB + SSD 到 J1900/Atom 双核 + 2GB + 机械盘。
 * V1 对所有机型一视同仁,装饰性动画、无限循环、模糊效果全部开着,
 * 低配机上这些"锦上添花"的效果会持续占用合成器与 CPU,
 * 让本就紧张的算力在真正关键的路径(刷卡 → 下单)上被挤占。
 *
 * 分级的目的不是"砍功能",而是**把装饰性开销让位给交互响应**。
 *
 * ============================================================================
 * 分级来源(优先级从高到低)
 * ============================================================================
 * 1. window.__deviceTier —— Python shell 在 DocumentCreation 阶段注入。
 *    shell 侧用 GlobalMemoryStatusEx 拿真实物理内存、os.cpu_count() 拿核数,
 *    比浏览器暴露的 navigator.hardwareConcurrency 可靠得多
 *    (后者在部分环境下被虚拟化层谎报,且 Windows 上不反映内存)。
 * 2. navigator.hardwareConcurrency / deviceMemory —— 浏览器(非 shell)运行时的
 *    保守估计。独立调试(vite dev)时走这条路径。
 * 3. 探测全失败 → 'low'。宁可降级也别在弱机上开满特效。
 *
 * ============================================================================
 * 使用方式
 * ============================================================================
 * 必须在 createApp 之前调用 applyDeviceTier():
 *   - 它给 <html> 打上 data-tier="low|mid|high"
 *   - CSS 用 html[data-tier='low'] 直接关掉昂贵效果,首帧即生效,
 *     不存在"先渲染一帧带动画的、再关掉"的闪烁
 */

export type DeviceTier = 'low' | 'mid' | 'high'

declare global {
  interface Window {
    /** Python shell 注入的设备分级(见 src-python/main.py marker_script) */
    __deviceTier?: string
  }
}

/** 从浏览器 API 保守推断(仅在没有 shell 注入时使用) */
function detectFromBrowser(): DeviceTier {
  try {
    const cores = navigator.hardwareConcurrency || 0
    // deviceMemory 非标准,Chrome 系才有;单位是 GB,且做了隐私取整(只给 0.25/0.5/1/2/4/8)
    const mem = (navigator as Navigator & { deviceMemory?: number }).deviceMemory || 0

    if (cores === 0 && mem === 0) return 'low' // 探测失败,保守降级
    if ((mem > 0 && mem <= 4) || (cores > 0 && cores <= 2)) return 'low'
    if ((mem > 0 && mem <= 8) || (cores > 0 && cores <= 4)) return 'mid'
    return 'high'
  } catch {
    return 'low'
  }
}

function resolveTier(): DeviceTier {
  const fromShell = window.__deviceTier
  if (fromShell === 'low' || fromShell === 'mid' || fromShell === 'high') {
    return fromShell
  }
  return detectFromBrowser()
}

/** 当前设备分级(模块加载时即确定,运行期不变) */
export const deviceTier: DeviceTier = resolveTier()

/** 是否低端设备(需要关掉所有非必要视觉开销) */
export const isLowEnd = deviceTier === 'low'

/**
 * 把分级写入 <html data-tier="...">。
 * 必须在 createApp 之前调用,确保首帧 CSS 就拿到正确分支。
 */
export function applyDeviceTier(): void {
  try {
    document.documentElement.dataset.tier = deviceTier
  } catch {
    /* DOM 不可用(极端异常)时静默跳过,不影响启动 */
  }
}
