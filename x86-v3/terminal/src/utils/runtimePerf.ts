/**
 * 运行期性能度量(V3 新增)
 *
 * ============================================================
 * 为什么要有这个文件
 * ============================================================
 * V2 及以前只有 5 个**启动**埋点(process_start / config_ready /
 * server_listening / window_created / page_loaded),而终端是 7×24 常驻的:
 * 真正被用户抱怨的卡顿(滚动、切页、刷卡、空闲期越来越钝)全部发生在
 * page_loaded **之后**,占设备生命周期的 99.99%,却**一个数据点都没有**。
 * 没有数据就只能靠猜,而猜错的代价是改错地方、引入新问题。
 *
 * 本模块补齐这一段:把"运行期到底卡在哪、卡多久、多久发生一次"变成可读数字。
 *
 * ============================================================
 * 设计原则:常驻采集必须近乎零成本
 * ============================================================
 * 终端一开机就是几周不关,任何"每秒做点事"的采集器本身就会变成垃圾动作。
 * 因此这里严格区分两类:
 *
 *  A. 事件驱动(默认开启,空闲时成本 = 0)
 *     - 长任务观测(PerformanceObserver 'longtask'):只在主线程真的被
 *       阻塞 >50ms 时回调一次,没卡就没有任何开销;
 *     - 路由切换耗时:只在发生导航时记录;
 *     - 刷卡耗时:只在刷卡时记录;
 *     - JS 错误 / 未处理 Promise 拒绝计数;
 *     - 定时器存活统计:包装 setInterval 计数(见下),调用本身极稀疏。
 *
 *  B. 逐帧采样(默认**关闭**,需显式开启)
 *     requestAnimationFrame 常驻循环虽然单帧只要几微秒,但它会让渲染进程
 *     永远拿不到空闲帧,**在被测量的低配机上本身就是一笔持续开销**,
 *     会污染测量结果。所以默认不开,只在需要定位"掉帧"时才通过
 *     localStorage.perf_frame_probe = '1' 或 URL 加 ?frameProbe=1 打开。
 *
 * ============================================================
 * 输出去向
 * ============================================================
 * 每 60 秒把一行紧凑摘要 POST 到 Python 侧 /__api__/perf_report,
 * 由 bridge.py 打成 `[Perf-RT] ...` 落到 terminal.log,
 * 再用 tools/perf_report.py --runtime 汇总。
 * 浏览器(非 Python Shell)环境下不发送,数据留在内存里,
 * 可用控制台 window.__perfDump() 查看。
 */

/** 汇总上报周期 */
const REPORT_INTERVAL = 60 * 1000

/** 接口路径(Python 侧 shell bridge) */
const REPORT_ENDPOINT = '/__api__/perf_report'

/* ------------------------------------------------------------------ *
 * 内部状态
 * ------------------------------------------------------------------ */

let installed = false

/** 启动时刻(用于输出"运行了多久" */
const bootAt = Date.now()

/* --- 长任务 --- */
let longTaskCount = 0
let longTaskWorst = 0
let longTaskSum = 0

/* --- 路由切换 --- */
interface NavSample {
  path: string
  ms: number
}
let navStartAt = 0
let navFromPath = ''
let navPendingPath = ''
const navSamples: NavSample[] = []
const navAgg = new Map<string, { count: number; worst: number; sum: number }>()

/* --- 刷卡 --- */
let swipeCount = 0
let swipeWorst = 0
let swipeSum = 0

/* --- 错误 --- */
let jsErrorCount = 0
let rejectionCount = 0

/* --- 逐帧采样(可选) --- */
let frameProbeOn = false
let rafId = 0
let frameLast = 0
let frameSamples = 0
let frameSum = 0
let frameWorst = 0
let frameJank = 0

/* --- 定时器存活统计 --- */
/** 活跃 interval:id -> 周期(ms),用于输出"有几个定时器、周期各是多少" */
const liveIntervals = new Map<number, number>()

/* ------------------------------------------------------------------ *
 * 工具
 * ------------------------------------------------------------------ */

function isPythonShell(): boolean {
  try {
    return (window as unknown as { __pythonShell?: boolean }).__pythonShell === true
  } catch {
    return false
  }
}

function mb(bytes: number): string {
  return (bytes / 1024 / 1024).toFixed(1)
}

/** 当前是否应开启逐帧采样 */
function shouldProbeFrames(): boolean {
  try {
    if (localStorage.getItem('perf_frame_probe') === '1') return true
    return window.location.search.indexOf('frameProbe=1') >= 0
  } catch {
    return false
  }
}

/* ------------------------------------------------------------------ *
 * 采集器安装
 * ------------------------------------------------------------------ */

/**
 * 包装 window.setInterval / clearInterval 统计"还有多少个定时器活着"。
 *
 * 为什么值得做:终端空闲时唯一持续发生的事就是各类定时器回调。
 * "空闲期有没有在做无意义的重复动作"这个疑问,最直接的证据就是
 * 「活跃 interval 的数量与周期分布」—— 例如排查是否存在多个 1 秒级
 * 定时器在同时驱动重渲染。只包装 interval(不碰 setTimeout):
 * setTimeout 是一次性的,高频得多,包装它收益低而扰动大。
 */
function instrumentIntervals(): void {
  const w = window as unknown as Record<string, unknown>
  if (w.__perfIntervalWrapped) return
  w.__perfIntervalWrapped = true
  try {
    const origSet = window.setInterval.bind(window) as (
      handler: TimerHandler,
      timeout?: number,
      ...args: unknown[]
    ) => number
    const origClear = window.clearInterval.bind(window) as (id?: number) => void

    window.setInterval = ((handler: TimerHandler, timeout?: number, ...args: unknown[]) => {
      const id = origSet(handler, timeout, ...args)
      liveIntervals.set(id, Number(timeout) || 0)
      return id
    }) as typeof window.setInterval

    window.clearInterval = ((id?: number) => {
      if (typeof id === 'number') liveIntervals.delete(id)
      origClear(id)
    }) as typeof window.clearInterval
  } catch {
    /* 包装失败不影响功能,只是拿不到定时器统计 */
  }
}

/**
 * 长任务观测。'longtask' 在 Chromium 74+ 可用(QtWebEngine 对应版本满足);
 * 不支持时静默跳过,不抛错。
 */
function installLongTaskObserver(): void {
  try {
    if (typeof PerformanceObserver === 'undefined') return
    const types = (PerformanceObserver as unknown as { supportedEntryTypes?: string[] })
      .supportedEntryTypes
    if (types && types.indexOf('longtask') < 0) return
    const po = new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        const d = entry.duration
        longTaskCount++
        longTaskSum += d
        if (d > longTaskWorst) longTaskWorst = d
      }
    })
    po.observe({ entryTypes: ['longtask'] })
  } catch {
    /* 观测不可用则放弃,不影响业务 */
  }
}

/** JS 错误 / 未处理 Promise 拒绝计数(7×24 长稳排查用) */
function installErrorCounters(): void {
  try {
    window.addEventListener('error', () => {
      jsErrorCount++
    })
    window.addEventListener('unhandledrejection', () => {
      rejectionCount++
    })
  } catch {
    /* 静默 */
  }
}

/** 逐帧采样(仅显式开启时) */
function startFrameProbe(): void {
  if (frameProbeOn) return
  frameProbeOn = true
  frameLast = performance.now()
  const loop = (): void => {
    const now = performance.now()
    const gap = now - frameLast
    frameLast = now
    frameSamples++
    frameSum += gap
    if (gap > frameWorst) frameWorst = gap
    // 帧间隔 > 100ms 视为明显掉帧(60fps 下一帧 16.7ms)
    if (gap > 100) frameJank++
    rafId = window.requestAnimationFrame(loop)
  }
  rafId = window.requestAnimationFrame(loop)
}

/* ------------------------------------------------------------------ *
 * 采样接口(供 router / 业务调用)
 * ------------------------------------------------------------------ */

/** 路由切换开始(router.beforeEach 调用) */
export function perfNavStart(toPath: string, fromPath: string): void {
  navStartAt = performance.now()
  navPendingPath = toPath
  navFromPath = fromPath
}

/**
 * 路由切换结束(目标页面挂载并**至少绘制一帧**后调用)。
 * 之所以等到 rAF 而不是 nextTick:nextTick 只保证 DOM 已更新,
 * 用户真正感知的"切过去卡了一下"包含样式计算与首次绘制,
 * 只有跨过一帧才是用户看到的时间。
 */
export function perfNavEnd(): void {
  if (!navStartAt || !navPendingPath) return
  const ms = Math.round(performance.now() - navStartAt)
  navSamples.push({ path: navPendingPath, ms })
  if (navSamples.length > 30) navSamples.shift()
  const agg = navAgg.get(navPendingPath) || { count: 0, worst: 0, sum: 0 }
  agg.count++
  agg.sum += ms
  if (ms > agg.worst) agg.worst = ms
  navAgg.set(navPendingPath, agg)
  navStartAt = 0
  navPendingPath = ''
  void navFromPath
}

/** 刷卡耗时(读卡器拿到卡号 → 识别完成并完成跳转决策) */
export function perfSwipe(ms: number, ok: boolean): void {
  swipeCount++
  swipeSum += ms
  if (ms > swipeWorst) swipeWorst = ms
  if (!ok) swipeFailCount++
}
let swipeFailCount = 0

/* ------------------------------------------------------------------ *
 * 汇总与上报
 * ------------------------------------------------------------------ */

/** 生成一行紧凑摘要(同时供上报与控制台查看) */
export function perfSummaryLine(): string {
  const uptimeS = Math.round((Date.now() - bootAt) / 1000)
  const parts: string[] = []
  parts.push(`uptime=${uptimeS}s`)

  // 当前所在页面(hash 路由),用于把指标按页面归因
  try {
    const h = window.location.hash || ''
    const route = h.startsWith('#') ? h.slice(1) : h
    parts.push(`route=${route || '/'}`)
  } catch {
    /* 忽略 */
  }

  // 内存 / DOM / 定时器
  try {
    const mem = (performance as unknown as { memory?: { usedJSHeapSize: number } }).memory
    if (mem) parts.push(`heap=${mb(mem.usedJSHeapSize)}MB`)
  } catch {
    /* 忽略 */
  }
  try {
    parts.push(`dom=${document.getElementsByTagName('*').length}`)
  } catch {
    /* 忽略 */
  }
  parts.push(`iv=${liveIntervals.size}`)
  if (liveIntervals.size > 0) {
    // 周期分布,例如 iv_detail=1000x2,5000x1
    const hist = new Map<number, number>()
    for (const ms of liveIntervals.values()) hist.set(ms, (hist.get(ms) || 0) + 1)
    const detail = Array.from(hist.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 6)
      .map(([ms, n]) => `${ms}x${n}`)
      .join(',')
    parts.push(`iv_detail=${detail}`)
  }

  // 长任务
  parts.push(`longtask=${longTaskCount}`)
  if (longTaskCount > 0) {
    parts.push(`lt_worst=${Math.round(longTaskWorst)}ms`)
    parts.push(`lt_sum=${Math.round(longTaskSum)}ms`)
  }

  // 路由切换(本轮窗口内样本)
  if (navSamples.length > 0) {
    const arr = navSamples.map((s) => s.ms).sort((a, b) => a - b)
    const p50 = arr[Math.floor(arr.length * 0.5)]
    const p95 = arr[Math.min(arr.length - 1, Math.floor(arr.length * 0.95))]
    parts.push(`nav_n=${navSamples.length}`)
    parts.push(`nav_p50=${p50}ms`)
    parts.push(`nav_p95=${p95}ms`)
    parts.push(`nav_max=${arr[arr.length - 1]}ms`)
    // 最慢的三个路由(累计口径)
    // 注意:值里不能出现空格,否则解析方(perf_report.py)按空格切分会断词,
    // 故这里用逗号连接而不是空格。
    const top = Array.from(navAgg.entries())
      .sort((a, b) => b[1].worst - a[1].worst)
      .slice(0, 3)
      .map(([p, a]) => `${p}:${a.worst}ms/${a.count}`)
      .join(',')
    if (top) parts.push(`nav_top=${top}`)
  }

  // 刷卡
  if (swipeCount > 0) {
    parts.push(`swipe_n=${swipeCount}`)
    parts.push(`swipe_avg=${Math.round(swipeSum / swipeCount)}ms`)
    parts.push(`swipe_max=${Math.round(swipeWorst)}ms`)
    if (swipeFailCount > 0) parts.push(`swipe_fail=${swipeFailCount}`)
  }

  // 错误
  if (jsErrorCount > 0 || rejectionCount > 0) {
    parts.push(`js_err=${jsErrorCount}`)
    parts.push(`promise_rej=${rejectionCount}`)
  }

  // 逐帧(仅开启时)
  if (frameProbeOn && frameSamples > 0) {
    parts.push(`frame_n=${frameSamples}`)
    parts.push(`frame_avg=${(frameSum / frameSamples).toFixed(1)}ms`)
    parts.push(`frame_max=${Math.round(frameWorst)}ms`)
    parts.push(`frame_jank=${frameJank}`)
  }

  return `[Perf-RT] ${parts.join(' ')}`
}

/** 把摘要发给 Python 侧(浏览器环境不发) */
async function flushReport(): Promise<void> {
  const line = perfSummaryLine()
  // 窗口内数据清零:输出的是"这一分钟"的增量,便于按时间切片看趋势。
  // 存活型指标(heap/dom/iv)不清,它们是瞬时值。
  longTaskCount = 0
  longTaskSum = 0
  longTaskWorst = 0
  navSamples.length = 0
  swipeCount = 0
  swipeSum = 0
  swipeWorst = 0
  swipeFailCount = 0
  jsErrorCount = 0
  rejectionCount = 0
  if (frameProbeOn) {
    frameSamples = 0
    frameSum = 0
    frameWorst = 0
    frameJank = 0
  }

  // 日志留档:即使不发网络,控制台也能看到
  try {
    // eslint-disable-next-line no-console
    console.log(line)
  } catch {
    /* 忽略 */
  }

  if (!isPythonShell()) return
  try {
    await fetch(REPORT_ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ line }),
      keepalive: true,
    })
  } catch {
    /* 上报失败不能影响业务,静默 */
  }
}

/* ------------------------------------------------------------------ *
 * 安装入口
 * ------------------------------------------------------------------ */

/**
 * 安装运行期度量。必须在 createApp 之前调用(要赶在业务代码注册定时器前
 * 完成 interval 包装),幂等。
 */
export function installRuntimePerf(): void {
  if (installed) return
  installed = true
  instrumentIntervals()
  installLongTaskObserver()
  installErrorCounters()
  if (shouldProbeFrames()) startFrameProbe()
  // 定时上报:常驻进程内的固定节奏,不随页面切换卸载(终端只有这一个 SPA)
  window.setInterval(() => {
    void flushReport()
  }, REPORT_INTERVAL)

  // 手动排查入口:控制台 window.__perfDump() 立刻打一行快照
  try {
    const w = window as unknown as Record<string, unknown>
    w.__perfDump = () => perfSummaryLine()
    w.__perfFrameProbe = (on: boolean) => {
      if (on) startFrameProbe()
      else if (rafId) {
        window.cancelAnimationFrame(rafId)
        rafId = 0
        frameProbeOn = false
      }
    }
    w.__perfNavAgg = () => Array.from(navAgg.entries())
    w.__perfTimerDump = () => Array.from(liveIntervals.entries())
  } catch {
    /* 忽略 */
  }
}
