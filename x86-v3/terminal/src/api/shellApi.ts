/**
 * Shell API 统一封装 - 支持 Python Shell / 浏览器两种环境。
 *
 * 检测顺序:
 * 1. Python Shell:window.__pythonShell === true(Python 启动时注入)
 * 2. 浏览器:开发模式
 *
 * 前端 → Python 的调用通过 fetch /__api__/xxx(本地 HTTP 服务器端点)。
 * Python → 前端的卡号推送通过 window.__onCardRead(由 useCardReader.ts 监听)。
 */

type ShellType = 'python' | 'browser'

/** 终端运行配置(Python config.json) */
export interface TerminalRuntimeConfig {
  /** 服务器地址 */
  server_url: string
  /** 窗口模式:fullscreen=全屏 / windowed=窗口 */
  window_mode: 'fullscreen' | 'windowed'
  /** 读卡防抖间隔(秒) */
  card_interval: number
  /** 无操作自动返回待机页时间(秒,0=永不) */
  idle_timeout: number
  /** 渲染模式:auto=启动时探测显卡,可用则硬件加速 / software=强制软件渲染(最稳) */
  gpu_mode?: 'auto' | 'software'
  /** 屏幕键盘:auto=触屏点击输入框自动唤起 / off=关闭 */
  osk_mode?: 'auto' | 'off'
}

/** 检测当前 shell 环境 */
export function detectShell(): ShellType {
  if (typeof window !== 'undefined') {
    const w = window as any
    if (w.__pythonShell === true) return 'python'
  }
  return 'browser'
}

/**
 * 获取预设服务器地址(从 config.json 读取)。
 * 终端绑定页面会调用此函数预填服务器地址,方便批量部署。
 */
export async function getServerUrl(): Promise<string> {
  const shell = detectShell()
  if (shell === 'python') {
    try {
      const res = await fetch('/__api__/server_url')
      const data = await res.json()
      return data.server_url || ''
    } catch {
      return ''
    }
  }
  return ''
}

/**
 * 获取终端运行配置(window_mode/card_interval/idle_timeout)。
 * 浏览器环境返回 null(不支持)。
 */
export async function getRuntimeConfig(): Promise<TerminalRuntimeConfig | null> {
  const shell = detectShell()
  if (shell !== 'python') return null
  try {
    const res = await fetch('/__api__/config')
    const data = await res.json()
    if (data.ok && data.config) return data.config as TerminalRuntimeConfig
    return null
  } catch {
    return null
  }
}

/**
 * 更新终端运行配置(部分字段,写入 config.json)。
 * card_interval 立即生效;window_mode 在 Python Shell 模式下立即生效;idle_timeout 前端自行读取生效。
 * @returns 是否成功
 */
export async function setRuntimeConfig(updates: Partial<TerminalRuntimeConfig>): Promise<boolean> {
  const shell = detectShell()
  if (shell !== 'python') return false
  try {
    const res = await fetch('/__api__/set_config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updates),
    })
    const data = await res.json()
    return !!data.ok
  } catch {
    return false
  }
}

/**
 * 唤起 Windows 屏幕键盘(osk.exe)。
 * 触屏设备点击输入框时由 v-osk 指令调用;仅 Python Shell 环境有效。
 */
export async function showOsk(): Promise<boolean> {
  if (detectShell() !== 'python') return false
  try {
    const res = await fetch('/__api__/osk', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'show' }),
    })
    const data = await res.json()
    return !!data.ok
  } catch {
    return false
  }
}

/**
 * 关闭屏幕键盘(未运行时为无害空操作)。
 */
export async function hideOsk(): Promise<void> {
  if (detectShell() !== 'python') return
  try {
    await fetch('/__api__/osk', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'hide' }),
    })
  } catch {
    /* 静默失败 */
  }
}

/** 单次网络探测结果 */
export interface NetProbeStep {
  ok: boolean
  status?: number
  error?: string
  error_type?: string
  elapsed_ms?: number
  ip?: string
}

/** 网络诊断结果(Python /__api__/net_diagnose) */
export interface NetDiagnosis {
  ok: boolean
  url: string
  steps: {
    dns?: NetProbeStep
    strict?: NetProbeStep
    direct?: NetProbeStep
    relaxed?: NetProbeStep
  }
  diagnosis?: {
    type: 'dns_fail' | 'net_ok' | 'proxy_issue' | 'cert_fail' | 'tls_rejected' | 'unreachable'
    message: string
  }
  error?: string
}

/**
 * 网络诊断(仅 Python Shell):DNS → 直连(禁代理) → 忽略证书 逐步探测,
 * 定位"浏览器能访问但终端连不上"(后端无日志 = 请求未到达后端)。
 * 用于绑定失败时自动展示具体原因。
 */
export async function netDiagnose(url: string): Promise<NetDiagnosis | null> {
  const shell = detectShell()
  if (shell !== 'python') return null
  try {
    const res = await fetch('/__api__/net_diagnose', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
    })
    return (await res.json()) as NetDiagnosis
  } catch {
    return null
  }
}

/**
 * 切换到配置模式(取消全屏,显示标题栏)。
 * 管理员入口验证密码后调用。
 */
export async function switchToConfigMode(): Promise<void> {
  const shell = detectShell()
  if (shell === 'python') {
    try {
      await fetch('/__api__/switch_to_config', { method: 'POST' })
    } catch (e) {
      console.error('[shellApi] switchToConfigMode 失败:', e)
    }
  }
}

/**
 * 通用 Shell 调用(Python 环境):POST /__api__/{method}
 * 用于 switch_to_fullscreen 等无需返回值的端点。
 */
export async function callShell(method: string): Promise<void> {
  const shell = detectShell()
  if (shell !== 'python') return
  try {
    await fetch(`/__api__/${method}`, { method: 'POST' })
  } catch (e) {
    console.error(`[shellApi] callShell(${method}) 失败:`, e)
  }
}

/**
 * 退出应用。
 * 管理理入口的"退出"按钮调用。
 */
export async function quitApp(): Promise<void> {
  const shell = detectShell()
  if (shell === 'python') {
    try {
      await fetch('/__api__/quit', { method: 'POST' })
    } catch (e) {
      console.error('[shellApi] quitApp 失败:', e)
    }
  } else {
    // 浏览器环境:尝试关闭窗口
    window.close()
  }
}

/**
 * 重启读卡器(设置页可调用)。
 * @returns 读卡器是否成功启动
 */
export async function restartCardReader(): Promise<boolean> {
  const shell = detectShell()
  if (shell === 'python') {
    try {
      const res = await fetch('/__api__/restart_card_reader', { method: 'POST' })
      const data = await res.json()
      return data.running || false
    } catch {
      return false
    }
  }
  return false
}

/** 读卡器设备状态(Python Shell 环境) */
export interface CardReaderStatus {
  /** 读卡线程是否运行 */
  running: boolean
  /** DLL 是否加载成功 */
  dll_loaded: boolean
  /** 设备是否已连接(基于 idr_read 返回码判断,反映真实硬件状态) */
  connected: boolean
  /** 驱动是否正常 */
  driver_ok: boolean
  /** 设备描述 */
  description: string
  /** 读卡器模式 */
  mode: string
  /** 防抖间隔(秒) */
  interval: number
  /** 最近一次 idr_read 返回码(0=成功 8=无卡 22/23/24=设备异常) */
  last_ret: number | null
  /** 返回码描述 */
  last_ret_desc: string
}

/** 设备状态检测结果 */
export interface DeviceStatus {
  /** 读卡器状态(null = 不支持/未检测) */
  cardReader: CardReaderStatus | null
}

/**
 * 获取设备连接状态(读卡器)。
 * 摄像头/扫码枪状态由前端 navigator.mediaDevices 直接检测。
 * 浏览器环境返回 null。
 */
export async function getDeviceStatus(): Promise<DeviceStatus | null> {
  const shell = detectShell()
  if (shell !== 'python') return null
  try {
    const res = await fetch('/__api__/device_status', { method: 'POST' })
    const data = await res.json()
    if (data.ok && data.card_reader) {
      return { cardReader: data.card_reader as CardReaderStatus }
    }
    return { cardReader: null }
  } catch {
    return { cardReader: null }
  }
}

/* ============ 在线升级 ============ */

/**
 * 在线升级状态(Python update_service.py 的状态机快照)。
 *
 * state 取值:
 *   idle        无新版 / 尚未开始   —— 不显示任何东西
 *   checking    正在检测
 *   downloading 正在后台下载(progress 0-100)
 *   ready       ★ 下载完成,等待用户点击升级 —— 显示左下角升级按钮
 *   installing  已确认升级,终端即将退出安装
 *   error       检测/下载失败(静默,下一轮自动重试)
 *   unsupported 非 Shell 环境(浏览器开发态)
 */
export interface UpdateStatus {
  state: 'idle' | 'checking' | 'downloading' | 'ready' | 'installing' | 'error' | 'unsupported'
  /** 终端当前版本 */
  current: string
  /** 远端 release 的版本号(检测成功即写入,无论是否高于本地) */
  remote: string
  /** 待升级版本(仅在发现新版后写入) */
  latest: string
  /** 下载进度 0-100 */
  progress: number
  /** 已下载字节数 */
  downloaded: number
  /** 安装包总字节数 */
  size: number
  /** 版本说明(GitHub release body 截断) */
  notes: string
  /** 失败原因(面板展示,便于现场判断卡在哪) */
  error: string
  /** 已下载安装包的完整路径 */
  path: string
  /** 安装包文件名 */
  asset_name: string
  /** 最近一次检测完成时间 */
  checked_at: string
  /** 人话版当前阶段(面板直接显示) */
  phase: string
  /** 连续失败次数(驱动指数退避) */
  fail_count: number
  /** 检测成功时的轮询周期(秒) */
  check_interval: number
  /** 失败退避基准(秒) */
  retry_base: number
  /** 更新包存放目录(现场排查用) */
  update_dir: string
  /**
   * 逐节点探测详情 —— 现场判断"加速器通不通"的直接依据。
   * 2026-09-26 加:此前检测失败完全静默,分不清"没有新版本"与"网络挂了"。
   */
  probe: {
    /** 命中的检测地址(为空 = 所有加速器都失败) */
    ok_url: string
    /** 全部失败时的最后一条错误 */
    error: string
    /** 每个尝试过的地址及其结果 */
    attempts: { url: string; ok: boolean; error: string }[]
  }
}

/**
 * 查询在线升级状态。
 *
 * 后台由 Python 静默完成"检测 + 下载",前端只负责轮询状态并驱动左下角升级按钮。
 * 浏览器开发环境返回 null(不显示升级入口)。
 *
 * ⚠️ 这是 **GET** 端点,必须同时在 server.py 的 READ_ONLY_METHODS 白名单里 ——
 *    漏登记会被 HTTP 层 405 拒掉,前端静默拿不到状态(2026-09-26 踩过)。
 */
export async function getUpdateStatus(): Promise<UpdateStatus | null> {
  if (detectShell() !== 'python') return null
  try {
    const res = await fetch('/__api__/update_status')
    const data = await res.json()
    if (data.ok && data.update) return data.update as UpdateStatus
    return null
  } catch {
    return null
  }
}

/**
 * 请求立刻重新检测一次(「立即检查」按钮 / 出错后重试)。
 *
 * 不阻塞:Python 侧只是唤醒后台线程,前端继续轮询 update_status 看进展。
 */
export async function checkUpdateNow(): Promise<{ ok: boolean; error?: string }> {
  if (detectShell() !== 'python') return { ok: false, error: '当前环境不支持在线升级' }
  try {
    const res = await fetch('/__api__/update_check_now', { method: 'POST' })
    return (await res.json()) as { ok: boolean; error?: string }
  } catch (e: any) {
    return { ok: false, error: e?.message || '请求失败' }
  }
}

/**
 * 执行在线升级(用户二次确认后调用)。
 *
 * Python 侧收到后:写退出标记(让 watchdog 不再拉起)→ 静默运行安装程序
 * → 延时退出终端。安装完成后由安装程序自动重新启动终端,因此**本调用成功后
 * 前端不需要做任何后续处理**(进程马上就会消失)。
 */
export async function installUpdate(): Promise<{ ok: boolean; error?: string }> {
  if (detectShell() !== 'python') return { ok: false, error: '当前环境不支持在线升级' }
  try {
    const res = await fetch('/__api__/update_install', { method: 'POST' })
    return (await res.json()) as { ok: boolean; error?: string }
  } catch (e: any) {
    return { ok: false, error: e?.message || '升级请求失败' }
  }
}
