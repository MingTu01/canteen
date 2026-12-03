# -*- coding: utf-8 -*-
"""在线升级服务(状态机 + 后台线程)。

设计动机(2026-09-26 改版):
  旧流程是「启动时弹原生 QMessageBox → 用户点『下载更新』→ 模态进度条 →
  下完直接启动安装包并退出」。三个问题:
    1. 弹窗是模态的,挡在全屏终端前面,而且不点就一直挂着(无人值守现场
       没人点,升级永远不发生);
    2. 只在启动时检测一次 —— 终端 7×24 常驻,跑几天都不会再检查;
    3. 下完立刻退出安装,用户完全没有"什么时候升级"的决定权(白天营业中
       突然重启是致命的)。

  新流程(订餐端 / 取餐端共用):
    后台静默检测(GitHub Releases + 加速器) → 有新版**自动下载** →
    下载完成后前端左下角出现"升级"按钮 → 用户点击 + 弹窗确认 →
    写退出标记 → 静默运行安装包 → 自动退出 → 自动安装 → 自动启动。

  全程不弹系统窗口、不打断收银/取餐,升级时机由现场决定。

★★ 2026-09-26 第二版修复(现场事故:左下角按钮永不出现 + 全程黑盒):

  事故现象:终端装的是 3.0.0,远端已发布 3.0.1,包也确实下好了(日志里
  `[Updater] 发现上一轮已下载好的新版本 3.0.1,直接进入"可升级"状态`),
  但前端**永远不显示按钮**,而且现场无法判断"到底走到哪一步了"。

  两个根因:
    ①  [server.py] HTTP 层的 READ_ONLY_METHODS 白名单漏了 'update_status'
        ⇒ 前端 GET 轮询被 405 拒掉 ⇒ 前端状态永远停在初始值 'unsupported'。
        (Python 侧一切正常,故障完全静默 —— 已在该文件加注释防回归)
    ②  本模块/前端把"检测失败"与"没有新版本"都归为"什么都不显示"
        ⇒ 网络不通、加速器全挂、release 未发布…… 现场全都看不出来。

  本版改动:
    - **区分"已是最新"与"检测失败"**:检测失败进入 STATE_ERROR 并按
      指数退避**主动重试**(5min→10min→20min→30min),而不是傻等 6 小时;
    - 状态里补齐可观测字段(phase/remote/checked_at/probe/update_dir 等),
      前端"升级状态"面板直接展示,现场一眼能看出卡在哪;
    - 新增 check_now():前端「立即检查」按钮手动触发,不必等到下一轮;
    - 等待过程可被提前打断(_wake 事件),不再是用一次 _stop.wait(6h) 睡死。

线程与线程安全:
  - 检测/下载跑在**普通 Python 线程**(不碰 Qt 对象),通过锁保护的 dict
    暴露状态,由 bridge 的 /__api__/update_status 轮询读取;
  - "开始安装"必须回到主线程执行(要动 QApplication),故用 pyqtSignal 转发
    (emit 在 HTTP 服务线程,槽函数自动排队到主线程)。
"""
import os
import threading
import time

from PyQt5.QtCore import QObject, pyqtSignal

from config import read_full_config
import updater

# 状态机取值(前端按此渲染):
#   idle        检测完成且已是最新         —— 前端显示低调的状态角标
#   checking    正在检测
#   downloading 正在下载(带 progress)
#   ready       ★ 下载完成,等待用户点击升级 —— 前端显示左下角升级按钮
#   installing  用户已确认,正在退出并安装 —— 前端显示"正在升级"
#   error       检测/下载失败(前端显示提示角标,点开可看原因并手动重试)
STATE_IDLE = 'idle'
STATE_CHECKING = 'checking'
STATE_DOWNLOADING = 'downloading'
STATE_READY = 'ready'
STATE_INSTALLING = 'installing'
STATE_ERROR = 'error'


class UpdateService(QObject):
    """在线升级状态机(后台线程 + 线程安全状态)。

    信号:
        install_requested(str): 请求执行安装(参数=安装包完整路径)。
            必须在主线程处理(要写退出标记、启动安装程序、退出 QApplication)。
    """
    install_requested = pyqtSignal(str)

    # 失败重试退避:5 分钟起步,逐次翻倍,30 分钟封顶。
    # 为什么不直接等 check_interval(6h):现场网络抖动/加速器临时挂掉很常见,
    # 等 6 小时等于"今天别想升级了";而每次都 5 分钟重试又会持续占带宽。
    RETRY_BASE = 300.0
    RETRY_MAX = 1800.0

    def __init__(self, first_delay=8.0, check_interval=6 * 3600, parent=None):
        """
        Args:
            first_delay: 启动后首次检测的延迟(秒)。避开开机时与菜单/品牌图
                拉取的网络争抢,也避免拖慢启动。
            check_interval: **检测成功且无新版本**时的轮询周期(秒),默认 6 小时。
                检测/下载失败时改用 RETRY_BASE 起的指数退避,不按此值。
            parent: Qt 父对象(一般为主窗口,用于保持生命周期)。
        """
        super().__init__(parent)
        self.first_delay = float(first_delay)
        self.check_interval = float(check_interval)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        # check_now() 用它打断"等待下一轮"的睡眠,让检测立刻开始
        self._wake = threading.Event()
        self._thread = None
        self._fail_count = 0
        # ★ 2026-10-01 加:当前"就绪"状态是**认领来的**(True)还是**本轮自己
        #   下载好的**(False)。认领来的必须在首次检测时与远端核对一次 ——
        #   否则本地只要躺着一个旧包,检测就永久停摆(详见 _check_and_download)。
        self._adopted = False
        self._state = {
            'state': STATE_IDLE,
            'current': updater.get_current_version(),
            # 远端 release 的版本号(检测成功即写入,无论是否高于本地)——
            # 面板靠它显示"远端最新 3.0.1",这是判断"到底有没有新版"的直接依据
            'remote': '',
            # 待升级版本(仅在发现新版后写入)
            'latest': '',
            'progress': 0,
            'downloaded': 0,
            'size': 0,
            'notes': '',
            'error': '',
            'path': '',
            # 人话版当前阶段,前端直接显示,避免现场看不懂 state 枚举
            'phase': '等待首次检测',
            'checked_at': '',
            'fail_count': 0,
            # 逐节点探测详情(见 updater.fetch_latest_release 的 probe_out):
            # {'ok_url': 命中的地址, 'attempts': [{'url','ok','error'}], 'error': 最后错误}
            'probe': {},
            # 更新包目录 —— 现场排查时可以直接去这里看有没有下好的包
            'update_dir': updater.get_update_dir(),
            'asset_name': '',
        }
        # 启动时先认领上一轮已经下好的包:终端常驻现场,下完包后可能先经历
        # 断电/维护重启,再开机应当直接恢复"升级就绪",而不是重下一遍 78MB。
        self._adopt_existing_download()

    # ---------- 对外接口(HTTP 线程调用) ----------

    def status(self):
        """返回当前升级状态(线程安全,前端轮询用)。"""
        with self._lock:
            data = dict(self._state)
            data['fail_count'] = self._fail_count
            data['check_interval'] = int(self.check_interval)
            data['retry_base'] = int(self.RETRY_BASE)
        # probe 是嵌套 dict,浅拷贝后仍与后台线程共享引用;
        # 这里深拷一层 attempts,避免序列化期间被后台线程改写。
        probe = data.get('probe') or {}
        if isinstance(probe, dict):
            data['probe'] = {
                'ok_url': probe.get('ok_url', ''),
                'error': probe.get('error', ''),
                'attempts': [dict(a) for a in (probe.get('attempts') or [])],
            }
        return {'ok': True, 'update': data}

    def install(self):
        """执行升级(前端用户点击确认后调用)。

        Returns:
            {'ok': True} / {'ok': False, 'error': '...'}
        """
        with self._lock:
            state = self._state.get('state')
            path = self._state.get('path') or ''
            if state == STATE_INSTALLING:
                return {'ok': True, 'already': True}
            if state != STATE_READY:
                return {'ok': False, 'error': '升级包尚未就绪'}
            if not path or not os.path.exists(path):
                self._state['state'] = STATE_ERROR
                self._state['error'] = '升级包已丢失,请点击"立即检查"重新下载'
                self._state['phase'] = '升级包已丢失'
                return {'ok': False, 'error': '升级包已丢失,请点击"立即检查"重新下载'}
            self._state['state'] = STATE_INSTALLING
            self._state['phase'] = '正在退出并安装新版本…'
        print('[Updater] 用户确认升级,启动安装程序: %s' % path)
        # 交给主线程执行(见模块 docstring 的线程说明)
        self.install_requested.emit(path)
        return {'ok': True}

    def check_now(self):
        """请求立刻检测一次(前端「立即检查」按钮 / 出错后重试)。

        不阻塞:只置位事件让后台线程提前醒来,前端照旧轮询 update_status 看进度。

        Returns:
            {'ok': True} / {'ok': True, 'already': True}(已就绪或正在升级,无需重复)
        """
        with self._lock:
            state = self._state.get('state')
            if state == STATE_INSTALLING:
                return {'ok': False, 'error': '正在升级中,无法重新检测'}
            # ★ 2026-10-01:"认领来的"就绪态允许强制核对一次 ——
            #   否则用户点「立即检查」永远回 already,等于没有这个按钮。
            if state == STATE_READY and not self._adopted:
                return {'ok': True, 'already': True}
            # 手动重试时清零退避,让失败计数重新计
            self._fail_count = 0
            self._state['error'] = ''
            self._state['phase'] = '已收到手动检查请求…'
        self._wake.set()
        print('[Updater] 收到手动检查请求')
        return {'ok': True}

    # ---------- 生命周期 ----------

    def start(self):
        """启动后台检测线程(幂等)。"""
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name='update-service')
        self._thread.daemon = True
        self._thread.start()
        print('[Updater] 升级服务已启动:当前版本 %s,首次检测 %.0fs 后,周期 %.1fh'
              % (self._state['current'], self.first_delay, self.check_interval / 3600.0))

    def stop(self):
        """请求停止后台线程(退出时调用,daemon 线程不阻塞进程退出)。"""
        self._stop.set()
        self._wake.set()  # 打断当前的等待,让线程尽快退出

    # ---------- 后台线程 ----------

    def _run(self):
        self._wait(self.first_delay)
        while not self._stop.is_set():
            try:
                delay = self._check_and_download()
            except Exception as e:
                print('[Updater] 检测/下载异常: %s' % e)
                self._fail('内部异常:%s' % e)
                delay = self._next_retry_delay()
            self._wait(delay)

    def _wait(self, seconds):
        """可被 stop() / check_now() 提前打断的等待。

        旧实现用一次 `self._stop.wait(6 * 3600)` 睡死 —— 手动触发无法生效,
        且实测发现它一旦返回就 `return` 退出整个循环,导致下一轮检测再也不跑。
        """
        deadline = time.time() + max(0.0, float(seconds))
        while not self._stop.is_set():
            remain = deadline - time.time()
            if remain <= 0:
                return
            # 分片等待(0.5s),这样 check_now 能在半秒内生效
            if self._wake.wait(min(remain, 0.5)):
                self._wake.clear()
                return

    def _check_and_download(self):
        """执行一轮"检测 → (必要时)下载"。返回**本轮结束后应等待的秒数**。"""
        with self._lock:
            state = self._state['state']
            ready_version = self._state.get('latest') or ''
            adopted = self._adopted
        # 正在升级中:本轮什么都不做
        if state == STATE_INSTALLING:
            return self.check_interval
        # ★★ 2026-10-01 修(现场反馈"装 3.0.6 只能搜到 3.0.7,非得升两次"):
        #   原实现对 READY 态**一律短路**"已经有下好的包在等用户点,不重复检测",
        #   而 _adopt_existing_download 会把本地遗留的旧包直接认领成 READY
        #   ⇒ 只要本地躺着一个旧包,检测就**永久停摆**,远端后来发的更高版本
        #   再也看不见;连前端「立即检查」也被 check_now 的同款短路挡掉,
        #   用户完全无路可走。
        #   现在只有"本轮自己刚下好的包"(_adopted=False,下载前已与远端核对过版本)
        #   才允许短路;认领来的必须再与服务器核对一次。
        if state == STATE_READY and not adopted:
            return self.check_interval

        cfg = read_full_config()
        self._set(state=STATE_CHECKING, error='',
                  phase='正在连接升级服务器…',
                  checked_at=time.strftime('%Y-%m-%d %H:%M:%S'))
        print('[Updater] 开始检测新版本(当前 %s)...' % self._state['current'])

        probe = {}
        release = None
        try:
            release = updater.fetch_latest_release(
                cfg.get('update_check_url', '') or '',
                probe_out=probe,
            )
        except Exception as e:
            probe['error'] = str(e)
        finally:
            self._set(probe=probe)

        # ★ 关键区分:检测**成功**的标志是"有某个地址通了"(ok_url 非空),
        #   而不是"有没有新版本"。混为一谈会让"加速器全挂"伪装成"已是最新",
        #   现场完全看不出问题(这正是本次事故的表现)。
        if not probe.get('ok_url'):
            err = '升级服务器不可达:%s' % (probe.get('error') or '所有加速器均失败')
            if state == STATE_READY:
                # 手上已经有一个下好的包,只是这轮没连上服务器:
                # **不能**把"包已就绪"降级成"错误"—— 那会让用户手里那个包白白失效。
                self._set(probe=probe, error='',
                          phase='v%s 已下载完成,等待升级(本轮核对未连上服务器)'
                                % ready_version)
                print('[Updater] %s;保留已就绪的 v%s,下一轮再核对'
                      % (err, ready_version))
                return self._next_retry_delay()
            self._fail(err)
            return self._next_retry_delay()

        remote = (release or {}).get('version', '') or ''
        current = self._state['current']
        self._reset_backoff()

        # ★ 认领来的就绪包:远端并不比它更新 ⇒ 确认下来,保持就绪,不重复下载。
        #   (remote 为空 = 远端没给出版本号,同样保持手上这个包更稳妥。)
        if adopted and ready_version and (
                not remote
                or updater._version_key(remote) <= updater._version_key(ready_version)):
            self._adopted = False
            self._set(state=STATE_READY, remote=remote or ready_version, error='',
                      phase='v%s 已下载完成,等待升级' % ready_version)
            print('[Updater] 已就绪的 v%s 与远端(%s)核对通过,保持就绪'
                  % (ready_version, remote or '无版本号'))
            return self.check_interval

        # 远端没有可比较的版本(理论上不会发生,防御性处理)
        ignored = cfg.get('ignored_version', '') or ''
        if not remote:
            self._set(state=STATE_IDLE, latest='', remote='',
                      phase='已是最新版本(远端未提供版本号)')
            print('[Updater] 检测完成:远端未提供版本号')
            return self.check_interval
        if updater._version_key(remote) <= updater._version_key(current):
            self._set(state=STATE_IDLE, latest='', remote=remote, error='',
                      phase='已是最新版本(v%s)' % current)
            print('[Updater] 未发现新版本:远端 %s,当前 %s' % (remote, current))
            return self.check_interval
        if ignored and updater._version_key(remote) == updater._version_key(ignored):
            self._set(state=STATE_IDLE, latest='', remote=remote, error='',
                      phase='该版本 v%s 已被忽略' % remote)
            return self.check_interval

        url = release.get('asset_url', '')
        if not url:
            self._fail('release 未提供安装包资产(v%s)' % remote)
            return self._next_retry_delay()

        name = release.get('asset_name') or ('CanteenTerminal-Setup-%s.exe' % remote)
        dest = os.path.join(updater.get_update_dir(), name)
        # 去掉同名以外的历史包(用户可能连续跳过好几个版本,别把磁盘堆满)
        self._purge_other_packages(name)

        total = int(release.get('asset_size') or 0)
        self._set(state=STATE_DOWNLOADING, latest=remote, remote=remote,
                  progress=0, downloaded=0, notes=(release.get('notes') or '')[:800],
                  path=dest, size=total, error='', asset_name=name,
                  phase='正在后台下载 v%s…' % remote)
        print('[Updater] 发现新版本 %s,开始后台下载: %s' % (remote, dest))
        try:
            updater.download_installer(
                url, dest,
                progress_cb=self._on_progress,
                expected_sha256=release.get('asset_sha256', ''),
                expected_size=total,
            )
        except Exception as e:
            print('[Updater] 下载失败: %s' % e)
            self._fail('下载 v%s 失败:%s' % (remote, e))
            return self._next_retry_delay()

        size = os.path.getsize(dest) if os.path.exists(dest) else 0
        self._set(state=STATE_READY, progress=100, path=dest, size=size,
                  downloaded=size, error='',
                  phase='v%s 已下载完成,等待升级' % remote)
        print('[Updater] 新版本 %s 已下载完成(%.1fMB),等待用户确认升级'
              % (remote, size / 1024.0 / 1024.0))
        return self.check_interval

    def _on_progress(self, done, total):
        """下载进度回调(1% 粒度刷新,避免高频抢锁)。"""
        if total <= 0:
            return
        pct = int(done * 100 / total)
        with self._lock:
            if self._state['state'] != STATE_DOWNLOADING:
                return
            if pct < 100 and pct - int(self._state['progress']) < 1:
                return
            self._state['progress'] = pct
            self._state['downloaded'] = done
            self._state['size'] = total

    # ---------- 内部工具 ----------

    def _set(self, **kwargs):
        with self._lock:
            self._state.update(kwargs)

    def _fail(self, message):
        """记录一次失败(前端显示提示角标,点开可见原因)。"""
        self._set(state=STATE_ERROR, error=message, phase=message)
        print('[Updater] %s' % message)

    def _reset_backoff(self):
        with self._lock:
            self._fail_count = 0

    def _next_retry_delay(self):
        """连续失败时的指数退避:5min → 10min → 20min → 30min(封顶)。"""
        with self._lock:
            self._fail_count += 1
            n = self._fail_count
        delay = min(self.RETRY_MAX, self.RETRY_BASE * (2 ** (n - 1)))
        print('[Updater] 第 %d 次失败,%.0f 秒后重试' % (n, delay))
        return delay

    def _adopt_existing_download(self):
        """认领更新目录里已下好的、版本高于当前的安装包。

        终端常驻现场,包下好后用户可能过几天才点升级,期间断电/维护重启很常见。
        重启后直接恢复"就绪"状态,不重下一遍 78MB。
        """
        try:
            path = updater.find_downloaded_installer()
        except Exception:
            return
        if not path:
            return
        version = updater.version_of_installer(path)
        current = self._state['current']
        if not version or updater._version_key(version) <= updater._version_key(current):
            return
        size = os.path.getsize(path)
        # ★ 标记为"认领来的":它只代表"本地有个包",还没跟服务器核对过是不是
        #   最新版。首轮检测必须再核对一次,否则会出现
        #   「本地有 3.0.7 的包 → 永远只提示升级到 3.0.7,看不到 3.0.8」
        #   (2026-10-01 现场反馈的确切现象)。
        self._adopted = True
        self._state.update({
            'state': STATE_READY,
            'latest': version,
            'remote': version,
            'progress': 100,
            'downloaded': size,
            'size': size,
            'path': path,
            'asset_name': os.path.basename(path),
            'phase': 'v%s 已下载完成,等待升级' % version,
        })
        print('[Updater] 发现上一轮已下载好的新版本 %s,直接进入"可升级"状态: %s'
              '(待首轮检测与服务器核对是否仍为最新)' % (version, path))

    @staticmethod
    def _purge_other_packages(keep_name):
        """清理更新目录里的历史安装包,**保留版本号最高的 3 个**。

        ★ 2026-10-01 改:原实现在这里**又写了一份**"只留一个包"的逻辑,
          与 updater._prune_old_installers 重复 —— 两处一旦漂移就会互相打脸,
          而且当时两处都是"只留一个",导致 3.0.8 装出问题时本地连一个可回滚的
          旧包都没有。现在统一委托给 updater,**保留策略只此一份**。
        """
        folder = updater.get_update_dir()
        keep_path = os.path.join(folder, keep_name) if keep_name else ''
        for name in updater._prune_old_installers(keep_path):
            print('[Updater] 清理历史安装包: %s' % name)
