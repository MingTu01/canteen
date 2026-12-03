<script setup lang="ts">
/**
 * 在线升级入口 + 状态面板(全局,挂载于 App.vue)。
 *
 * ★ 2026-09-26 第三版(老大真机反馈后收敛形态):
 *   第二版为了解决"故障不可见",在常态放了一个**常驻状态圆点**。
 *   老大明确反馈:**不需要那个圆点**,并顺势要求「左下角做一个小小的版本号显示 VXXX」。
 *   于是常态合并成一条:只显示极小的版本号文本(点按仍可展开完整状态面板),
 *   可点击态也从 56px 大按钮收敛为 32px 小胶囊。
 *
 *   形态一览:
 *     ① ready       → 小胶囊「↑ v3.0.5 可升级」(主色,可点)
 *     ② downloading → 小胶囊「↓ 下载中 45%」(中性,可点)
 *     ③ error       → 小胶囊「升级检测异常」(琥珀,可点)
 *     ④ 其余        → **纯版本号文本 V3.0.4**(无底色,点开状态面板)
 *     ⑤ installing  → 全屏遮罩(终端即将自动退出安装)
 *
 * ★ 关于第 ④ 项为什么仍是按钮而不是死文本:
 *   第二版的事故是「HTTP 白名单漏登记 update_status ⇒ 轮询恒 405 ⇒ 界面什么都不显示」,
 *   故障完全不可见。保留"点开即见完整诊断"的能力,但不再额外占用用户视线。
 *   面板内容:当前版本/远端版本/当前阶段/上次检测时间/逐个加速器通断/更新包目录,
 *   并提供「立即检查」。
 *
 * 为什么放左下角:终端是触摸屏,右下角/中下容易被操作热区误碰;左上角被
 * TopBar 的返回键占用;左下角在待机页与各流程页都是空的。
 *
 * ⚠️ 订餐端与取餐端是同一个终端程序的两种路由模式,升级流程共用这一份组件
 *    (这也是它挂在 App.vue 而不是某个页面里的原因)。
 */
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { AlertTriangle, ArrowUpCircle, Download, RefreshCw, X } from 'lucide-vue-next'
import Modal from '@/components/Modal.vue'
import { useUpdater } from '@/composables/useUpdater'

const {
  state, current, remote, latest, progress, size, notes, error,
  phase, checkedAt, assetName, updateDir, probe,
  hasUpdate, downloading, checking, installing, hasError, unsupported, unreachable,
  start, stop, refresh, install, checkNow,
} = useUpdater()

/** 状态面板可见性 */
const showPanel = ref(false)
/** 二次确认弹窗 */
const showConfirm = ref(false)
/** 升级请求失败提示 */
const showError = ref(false)

/** 安装包体积(MB,保留 1 位) */
const sizeMb = computed(() => (size.value ? (size.value / 1024 / 1024).toFixed(1) : ''))

/** 状态面板里的"当前状态"文案(phase 缺失时兜底) */
const stateLabel = computed(() => {
  switch (state.value) {
    case 'idle': return '已是最新版本'
    case 'checking': return '正在检测…'
    case 'downloading': return '正在后台下载'
    case 'ready': return '可以升级'
    case 'installing': return '正在升级'
    case 'error': return '检测/下载异常'
    default: return '未知'
  }
})

/** 面板"当前状态"的颜色标记 */
const stateTone = computed(() => {
  if (unreachable.value || hasError.value) return 'is-warn'
  if (hasUpdate.value) return 'is-primary'
  if (checking.value || downloading.value) return 'is-busy'
  return 'is-ok'
})

/** 逐节点探测结果(面板展示"加速器通不通"的直接依据) */
const attempts = computed(() => probe.value?.attempts || [])

/** 从完整 URL 里取出主机名,便于一行放下(直连时是 api.github.com) */
function shortHost(url: string): string {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

/** 确认弹窗文案 */
const confirmLines = computed(() => {
  const lines = [
    `新版本 v${latest.value}(当前 v${current.value})`,
  ]
  if (sizeMb.value) lines.push(`安装包 ${sizeMb.value} MB,已下载完成`)
  if (notes.value) lines.push(`更新说明:${notes.value.slice(0, 120)}`)
  lines.push('升级过程中终端会自动关闭并重新打开,约需 1–2 分钟。请勿断电。')
  return lines
})

/** 打开状态面板(顺手刷新一次,保证看到的是最新状态) */
const openPanel = () => {
  showPanel.value = true
  void refresh()
}

/** 用户确认升级 */
const onConfirm = async () => {
  showConfirm.value = false
  const ok = await install()
  if (!ok) showError.value = true
}

/** 面板里的「立即升级」:收起面板,走同一套二次确认 */
const onUpgradeFromPanel = () => {
  showPanel.value = false
  showConfirm.value = true
}

/** 面板里的「立即检查」 */
const onCheckNow = async () => {
  await checkNow()
}

onMounted(start)
onUnmounted(stop)
</script>

<template>
  <!-- ① 下载完成:左下角小升级胶囊(唯一点击入口) -->
  <button
    v-if="hasUpdate"
    class="update-chip update-chip--ready btn-press"
    @click="openPanel"
  >
    <ArrowUpCircle :size="15" stroke-width="2.6" />
    <span class="update-chip__label">v{{ latest }} 可升级</span>
  </button>

  <!-- ② 后台下载中:同一位置的轻量提示(点按可看详情) -->
  <button v-else-if="downloading" class="update-chip update-chip--busy" @click="openPanel">
    <Download :size="13" stroke-width="2.4" />
    <span class="update-chip__label">下载中 {{ progress }}%</span>
  </button>

  <!-- ③ 检测/下载失败:不再静默(点按可见原因并重试) -->
  <button v-else-if="hasError" class="update-chip update-chip--error btn-press" @click="openPanel">
    <AlertTriangle :size="13" stroke-width="2.4" />
    <span class="update-chip__label">升级检测异常</span>
  </button>

  <!--
    ④ 常态:左下角**只留一个很小的版本号**,点按展开完整状态面板。

    ★ 历史(2026-09-26):这里曾经是一个常驻的小圆点 —— 老大明确说"不需要这个东西",
      于是改为版本号。选版本号而非纯图标的原因:
        - 它本来就要显示(老大要求"左下角做一个小小的版本号显示 VXXX");
        - 顺带保留了「点开即可看到升级走到了哪一步」的能力 —— 上次事故(HTTP 白名单
          漏登记导致轮询恒 405、界面什么都不显示)的教训是**故障必须可见**,
          但不能靠常驻图标去占用户的视线,把它挂在版本号上是零成本折中。
      颜色提示:读不到状态时(本地接口异常)转为琥珀色,和"已是最新"区分开。
  -->
  <button
    v-else-if="!unsupported"
    class="update-version btn-press"
    :class="{ 'update-version--warn': unreachable }"
    title="查看升级状态"
    @click="openPanel"
  >
    V{{ current || '—' }}
  </button>

  <!-- ============ 状态面板(点左下角版本号/胶囊打开) ============ -->
  <div v-if="showPanel" class="update-panel">
    <div class="update-panel__mask" @click="showPanel = false"></div>
    <div class="update-panel__card">
      <header class="update-panel__head">
        <h3 class="update-panel__title">升级状态</h3>
        <button class="update-panel__icon-btn" @click="showPanel = false">
          <X :size="22" stroke-width="2.2" />
        </button>
      </header>

      <div class="update-panel__body">
        <div class="update-panel__rows">
          <div class="update-panel__row">
            <span class="update-panel__k">当前版本</span>
            <span class="update-panel__v">v{{ current || '—' }}</span>
          </div>
          <div class="update-panel__row">
            <span class="update-panel__k">远端最新</span>
            <span class="update-panel__v">{{ remote ? 'v' + remote : '—(尚未取到)' }}</span>
          </div>
          <div class="update-panel__row">
            <span class="update-panel__k">当前状态</span>
            <span class="update-panel__v update-panel__v--tone" :class="stateTone">
              {{ phase || stateLabel }}
            </span>
          </div>
          <div class="update-panel__row">
            <span class="update-panel__k">上次检测</span>
            <span class="update-panel__v">{{ checkedAt || '尚未检测' }}</span>
          </div>
          <div v-if="size" class="update-panel__row">
            <span class="update-panel__k">安装包</span>
            <span class="update-panel__v">{{ assetName || latest }} · {{ sizeMb }} MB</span>
          </div>
          <div v-if="updateDir" class="update-panel__row">
            <span class="update-panel__k">更新目录</span>
            <span class="update-panel__v update-panel__v--path">{{ updateDir }}</span>
          </div>
        </div>

        <div v-if="attempts.length" class="update-panel__probe">
          <div class="update-panel__probe-title">检测通道</div>
          <div v-for="a in attempts" :key="a.url" class="update-panel__probe-item">
            <span class="update-panel__dot" :class="a.ok ? 'is-ok' : 'is-bad'"></span>
            <span class="update-panel__probe-host">{{ shortHost(a.url) }}</span>
            <span class="update-panel__probe-note">{{ a.ok ? '可用' : (a.error || '失败') }}</span>
          </div>
        </div>

        <p v-if="error" class="update-panel__error">{{ error }}</p>
        <p v-if="unreachable" class="update-panel__error">
          无法读取升级状态(本地接口无响应)。请把这个界面截图反馈。
        </p>
      </div>

      <footer class="update-panel__foot">
        <button class="update-panel__btn" :disabled="checking || installing" @click="onCheckNow">
          {{ checking ? '正在检查…' : '立即检查' }}
        </button>
        <button
          v-if="hasUpdate"
          class="update-panel__btn update-panel__btn--primary"
          @click="onUpgradeFromPanel"
        >
          立即升级
        </button>
      </footer>
    </div>
  </div>

  <!-- ③ 已确认升级:全屏遮罩,告知终端即将自动重启 -->
  <div v-if="installing" class="update-overlay">
    <div class="update-overlay__card">
      <RefreshCw class="update-overlay__spin" :size="44" stroke-width="2.2" />
      <h2 class="update-overlay__title">正在升级</h2>
      <p class="update-overlay__desc">
        终端将自动关闭并安装新版本 v{{ latest }},<br />
        完成后会自动重新打开,请勿断电。
      </p>
    </div>
  </div>

  <!-- 二次确认(替代旧版的"点一下就开始下载并重启") -->
  <Modal
    v-model="showConfirm"
    title="确认升级?"
    :message="confirmLines"
    variant="info"
    confirm-text="立即升级"
    cancel-text="稍后"
    @confirm="onConfirm"
  />

  <Modal
    v-model="showError"
    title="升级未启动"
    :message="'未能启动升级流程,请稍后重试。'"
    variant="warning"
    :cancel-text="''"
    confirm-text="知道了"
    @confirm="showError = false"
    @cancel="showError = false"
  />
</template>

<style scoped>
/*
 * 左下角固定位。
 * ⚠️ 不要给 body/html 加 transform / contain —— 会让 fixed 失去视口锚定。
 * z-index 60:高于页面内容,低于面板(250)/Modal(200)/升级遮罩(300)。
 *
 * ⚠️ 内核约束:QtWebEngine 5.15.2 = Chrome 83,**flex 的 gap 无效**,
 *    间距一律用 grid + gap;也不用 aspect-ratio / content-visibility。
 *
 * ★ 尺寸(2026-09-26 老大反馈"按钮太大了 小一点"):
 *   旧版是可点击态 min-height:56px + padding 0 20px + 两行文字的"大按钮",
 *   在全屏终端上过于抢眼。现统一为**单行小胶囊**(高 32px / 字号 13px),
 *   常态进一步收敛为**纯版本号文本**(无底色无边框,几乎不占视线)。
 */
.update-chip {
  position: fixed;
  left: 20px;
  bottom: 20px;
  z-index: 60;
  display: inline-grid;
  grid-auto-flow: column;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border: none;
  border-radius: 999px;
  font-family: inherit;
  font-size: 13px;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
}

/* 可点击态:主色小胶囊,够显眼但不占地 */
.update-chip--ready {
  background: var(--doubao-primary);
  color: var(--doubao-primary-foreground);
  font-weight: 700;
  box-shadow: 0 4px 14px rgba(0, 101, 253, 0.3);
}
.update-chip--ready:active {
  opacity: 0.88;
}

/* 下载中:中性小胶囊,刻意比可点击态更低调 */
.update-chip--busy {
  background: var(--doubao-card);
  border: 1px solid var(--doubao-border);
  color: var(--doubao-muted-foreground);
  font-weight: 600;
}

/* 出错:琥珀色小胶囊(异常态才出现,值得一点注意力) */
.update-chip--error {
  background: #FFF7ED;
  border: 1px solid #FDBA74;
  color: #B45309;
  font-weight: 600;
}

.update-chip__label {
  display: block;
}

/*
 * 常态:只有一个很小的版本号文本。
 * 刻意做得很淡(60% 不透明度的弱化色),不干扰收银/取餐视线;
 * 但它**始终可点**,点开就是完整升级状态面板。
 */
.update-version {
  position: fixed;
  left: 20px;
  bottom: 20px;
  z-index: 60;
  height: 24px;
  padding: 0 8px;
  display: grid;
  align-items: center;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--doubao-muted-foreground);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  line-height: 1;
  white-space: nowrap;
  opacity: 0.4;
  cursor: pointer;
}
.update-version:active {
  opacity: 1;
  background: var(--doubao-muted, rgba(0, 0, 0, 0.06));
}
/* 读不到升级状态(本地接口异常)时转为琥珀色,和"已是最新"区分开 */
.update-version--warn {
  color: #B45309;
  opacity: 0.9;
}

/* ============ 状态面板 ============ */
.update-panel {
  position: fixed;
  inset: 0;
  z-index: 250;
  display: grid;
  align-items: end;
  justify-items: start;
  padding: 20px;
}
.update-panel__mask {
  position: absolute;
  inset: 0;
  background: rgba(14, 17, 21, 0.3);
}
.update-panel__card {
  position: relative;
  width: 600px;
  max-width: calc(100vw - 40px);
  max-height: calc(100vh - 40px);
  display: grid;
  /* 头 / 可滚动内容 / 底 —— 中间必须 minmax(0,1fr) 才能正确产生滚动区 */
  grid-template-rows: auto minmax(0, 1fr) auto;
  border: 1px solid var(--doubao-border);
  border-radius: var(--doubao-radius);
  background: var(--doubao-card);
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.3);
  overflow: hidden;
}
.update-panel__head {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--doubao-border);
}
.update-panel__title {
  margin: 0;
  font-size: var(--fs-lg, var(--fs-base));
  font-weight: 700;
  color: var(--doubao-foreground);
}
.update-panel__icon-btn {
  width: 44px;
  height: 44px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 999px;
  background: transparent;
  color: var(--doubao-muted-foreground);
  cursor: pointer;
}
.update-panel__icon-btn:active {
  background: var(--doubao-muted, rgba(0, 0, 0, 0.06));
}
.update-panel__body {
  min-height: 0;
  overflow-y: auto;
  display: grid;
  align-content: start;
  gap: 16px;
  padding: 18px 20px;
}
.update-panel__rows {
  display: grid;
  gap: 12px;
}
.update-panel__row {
  display: grid;
  grid-template-columns: 84px minmax(0, 1fr);
  gap: 12px;
  align-items: baseline;
}
.update-panel__k {
  font-size: var(--fs-xs);
  color: var(--doubao-muted-foreground);
}
.update-panel__v {
  font-size: var(--fs-sm, var(--fs-base));
  font-weight: 600;
  color: var(--doubao-foreground);
  word-break: break-all;
}
.update-panel__v--tone.is-ok {
  color: #15803D;
}
.update-panel__v--tone.is-primary {
  color: var(--doubao-primary);
}
.update-panel__v--tone.is-warn {
  color: #B45309;
}
.update-panel__v--tone.is-busy {
  color: var(--doubao-secondary-foreground);
}
.update-panel__v--path {
  font-weight: 400;
  font-size: var(--fs-xs);
  color: var(--doubao-secondary-foreground);
}
.update-panel__probe {
  display: grid;
  gap: 8px;
  padding: 12px 14px;
  border: 1px solid var(--doubao-border);
  border-radius: 10px;
  background: var(--doubao-muted, rgba(0, 0, 0, 0.02));
}
.update-panel__probe-title {
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--doubao-secondary-foreground);
}
.update-panel__probe-item {
  display: grid;
  grid-template-columns: 10px 150px minmax(0, 1fr);
  align-items: center;
  gap: 10px;
}
.update-panel__dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
}
.update-panel__dot.is-ok {
  background: #16A34A;
}
.update-panel__dot.is-bad {
  background: #DC2626;
}
.update-panel__probe-host {
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--doubao-foreground);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.update-panel__probe-note {
  font-size: var(--fs-xs);
  color: var(--doubao-muted-foreground);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.update-panel__error {
  margin: 0;
  padding: 10px 14px;
  border-radius: 10px;
  background: #FFF7ED;
  border: 1px solid #FDBA74;
  color: #9A3412;
  font-size: var(--fs-xs);
  line-height: 1.6;
  word-break: break-all;
}
.update-panel__foot {
  display: grid;
  grid-auto-flow: column;
  justify-content: end;
  gap: 12px;
  padding: 14px 20px;
  border-top: 1px solid var(--doubao-border);
}
.update-panel__btn {
  min-height: var(--touch-md, 48px);
  padding: 0 22px;
  border: 1px solid var(--doubao-border);
  border-radius: 999px;
  background: var(--doubao-card);
  color: var(--doubao-foreground);
  font-family: inherit;
  font-size: var(--fs-base);
  font-weight: 600;
  cursor: pointer;
}
.update-panel__btn:active {
  opacity: 0.85;
}
.update-panel__btn:disabled {
  opacity: 0.5;
}
.update-panel__btn--primary {
  border-color: transparent;
  background: var(--doubao-primary);
  color: var(--doubao-primary-foreground);
}

/* ============ 升级中遮罩 ============ */
.update-overlay {
  position: fixed;
  inset: 0;
  z-index: 300;
  display: grid;
  place-items: center;
  background: rgba(14, 17, 21, 0.72);
}
.update-overlay__card {
  display: grid;
  justify-items: center;
  gap: 12px;
  padding: 40px 48px;
  border-radius: var(--doubao-radius);
  background: var(--doubao-card);
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.36);
  text-align: center;
}
.update-overlay__spin {
  color: var(--doubao-primary);
  animation: update-spin 0.9s linear infinite;
}
.update-overlay__title {
  margin: 0;
  font-size: var(--fs-xl);
  font-weight: 700;
  color: var(--doubao-foreground);
}
.update-overlay__desc {
  margin: 0;
  font-size: var(--fs-base);
  line-height: 1.7;
  color: var(--doubao-secondary-foreground);
}
@keyframes update-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
