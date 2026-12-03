/**
 * 在线升级状态(全局单例)。
 *
 * 分工:Python 侧(update_service.py)负责"检测 → 自动下载"的全部后台工作,
 * 前端只做两件事:
 *   1. 轮询 /__api__/update_status 拿状态;
 *   2. state === 'ready' 时在左下角显示升级按钮,用户确认后调 update_install。
 *
 * 为什么用单例 + 模块级状态:
 *   升级状态与页面无关(订餐端、取餐端、待机页都要看到同一个按钮),
 *   挂在某个页面组件里会因为路由切换反复起停定时器。
 *   UpdateBadge 在 App.vue 中全局挂载,整个进程只跑一份。
 *
 * 为什么用 setTimeout 链而非 setInterval:
 *   下载中要 5 秒一刷,而单次请求偶尔会慢;setInterval 会堆积重叠请求,
 *   setTimeout 链保证"上一轮回来才排下一轮"。
 *
 * ★ 2026-09-26 第二版(现场事故后):
 *   第一版把状态藏在组件内部、且"拿不到状态"与"没有新版本"都表现为
 *   **界面什么都不显示**,现场无法判断升级到底走到哪一步(事故:GET 白名单
 *   漏登记导致轮询恒 405,但界面看起来只是"没更新")。
 *   现改为:把**全部**可诊断字段暴露出来,由 UpdateBadge 的状态面板统一展示,
 *   且轮询本身失败也会被记录(polling=false),不再静默吞掉。
 */
import { computed, ref } from 'vue'
import { checkUpdateNow, detectShell, getUpdateStatus, installUpdate } from '@/api/shellApi'
import type { UpdateStatus } from '@/api/shellApi'

/** 下载中/检测中:快轮询(有进度类信息要看) */
const POLL_FAST = 5000
/** 其余状态:慢轮询(发现新版会有 8 秒~6 小时的延迟,30 秒足够) */
const POLL_SLOW = 30000

/** 状态机快照(Python update_service.UpdateService.status().update) */
const state = ref<UpdateStatus['state']>('unsupported')
const current = ref('')
/** 远端 release 版本号(检测成功即写入,无论是否高于本地) */
const remote = ref('')
/** 待升级版本 */
const latest = ref('')
const progress = ref(0)
const downloaded = ref(0)
const size = ref(0)
const notes = ref('')
const error = ref('')
/** 人话版当前阶段 */
const phase = ref('')
const checkedAt = ref('')
const assetName = ref('')
const updateDir = ref('')
const failCount = ref(0)
const probe = ref<UpdateStatus['probe']>({ ok_url: '', error: '', attempts: [] })

/** 前端是否**成功**读到过状态 —— 为 false 说明本地 API 都没通(而不是"没更新") */
const polling = ref(false)
/** 组件是否已经开始轮询(避免面板在 not started 时误报"未知") */
const started = ref(false)

/** 定时器句柄 */
let timer = 0

/** 拉取一次状态 */
async function refresh() {
  const data = await getUpdateStatus()
  if (!data) {
    // ★ 关键:拿不到状态**不等于**没有更新版本。第一版在这里直接 return,
    //   于是 HTTP 层 405 的故障完全不可见。现在标记出来让面板能提示。
    polling.value = false
    return
  }
  polling.value = true
  state.value = data.state
  current.value = data.current || ''
  remote.value = data.remote || ''
  latest.value = data.latest || ''
  progress.value = Number(data.progress) || 0
  downloaded.value = Number(data.downloaded) || 0
  size.value = Number(data.size) || 0
  notes.value = data.notes || ''
  error.value = data.error || ''
  phase.value = data.phase || ''
  checkedAt.value = data.checked_at || ''
  assetName.value = data.asset_name || ''
  updateDir.value = data.update_dir || ''
  failCount.value = Number(data.fail_count) || 0
  probe.value = data.probe || { ok_url: '', error: '', attempts: [] }
}

/** 排下一轮轮询(间隔按当前状态决定) */
function schedule() {
  if (timer) clearTimeout(timer)
  const fast = state.value === 'downloading' || state.value === 'checking'
  timer = window.setTimeout(async () => {
    await refresh()
    schedule()
  }, fast ? POLL_FAST : POLL_SLOW)
}

/** 启动轮询(幂等) */
function start() {
  if (started.value) return
  started.value = true
  if (detectShell() !== 'python') {
    state.value = 'unsupported'
    return
  }
  // 立即拉一次(可能上一轮已下好包,一进来就该显示按钮)
  void refresh().then(schedule)
}

/** 停止轮询(仅用于组件卸载;终端常驻场景几乎不会走到) */
function stop() {
  started.value = false
  if (timer) {
    clearTimeout(timer)
    timer = 0
  }
}

/** 用户确认升级:通知 Python 退出并静默安装 */
async function install(): Promise<boolean> {
  const r = await installUpdate()
  if (r.ok) {
    // Python 会先写退出标记再启动安装程序,随后本进程退出。
    // 这里主动置为 installing,让界面立刻切到"正在升级"遮罩,
    // 避免用户在这几百毫秒里重复点击。
    state.value = 'installing'
    phase.value = '正在退出并安装新版本…'
    return true
  }
  error.value = r.error || '升级请求失败'
  state.value = 'error'
  phase.value = error.value
  return false
}

/** 请求立刻重新检测(面板「立即检查」按钮) */
async function checkNow(): Promise<void> {
  await checkUpdateNow()
  // 立刻刷一次,让面板马上从"出错/已是最新"变成"正在连接升级服务器"
  await refresh()
  schedule()
}

export function useUpdater() {
  return {
    /** 状态机快照(只读引用) */
    state,
    current,
    remote,
    latest,
    progress,
    downloaded,
    size,
    notes,
    error,
    phase,
    checkedAt,
    assetName,
    updateDir,
    failCount,
    probe,
    polling,
    started,

    /** 下载完成、等待用户点击升级 —— 决定是否显示醒目的左下角升级按钮 */
    hasUpdate: computed(() => state.value === 'ready'),
    /** 正在后台下载 —— 左下角显示轻量进度提示 */
    downloading: computed(() => state.value === 'downloading'),
    /** 正在检测 */
    checking: computed(() => state.value === 'checking'),
    /** 正在升级 —— 显示全屏遮罩,告知终端即将自动重启 */
    installing: computed(() => state.value === 'installing'),
    /** 检测/下载出错 —— 显示提示角标(可点开看原因并重试) */
    hasError: computed(() => state.value === 'error'),
    /** 检测完成且已是最新 */
    upToDate: computed(() => state.value === 'idle'),
    /** 非 Shell 环境(浏览器开发态),不显示任何升级入口 */
    unsupported: computed(() => state.value === 'unsupported'),
    /** 后端状态读不到(本地 API 异常)—— 与"没有新版本"必须区分开 */
    unreachable: computed(() => started.value && !polling.value && state.value !== 'unsupported'),

    start,
    stop,
    refresh,
    install,
    checkNow,
  }
}
