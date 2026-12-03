"""
企业智慧食堂终端 - Python Shell 主入口。

使用 PyQt5 + QWebEngineView 加载 Vue 前端,ctypes 调用 OUR_IDR.dll 读卡器。
不依赖系统 WebView2,兼容 Win7/Win10/Win11(32/64 位)。

架构:
    ┌──────────────────────────────────────────┐
    │  QWebEngineView(加载 Vue 前端)           │
    │  ↑ runJavaScript(卡号推送)               │
    │  ↓ fetch /__api__/xxx(前端调用 Python)   │
    ├──────────────────────────────────────────┤
    │  本地 HTTP 服务器(静态文件 + API 端点)    │
    ├──────────────────────────────────────────┤
    │  CardReader(主:OUR_IDR.dll 直读;        │
    │            次:读卡助手 HID 在线检测)     │
    └──────────────────────────────────────────┘
"""
import os
import sys
import glob
import time
import traceback
from datetime import datetime

# ===== 日志重定向:同时输出到 CMD 窗口和日志文件 =====
# 日志文件放在用户目录(%LOCALAPPDATA%\CanteenTerminal\terminal.log),
# 方便排查安装版问题(用户看不到 CMD 窗口内容时可直接查日志文件)。
class TeeLogger:
    """同时写入 stdout 和日志文件。"""
    def __init__(self, *streams):
        self.streams = streams
    def write(self, data):
        for s in self.streams:
            try:
                s.write(data)
                s.flush()
            except Exception:
                pass
    def flush(self):
        for s in self.streams:
            try:
                s.flush()
            except Exception:
                pass

def _setup_logging():
    """配置日志:同时输出到控制台和文件。"""
    if sys.platform != 'win32':
        return
    # 日志文件路径:%LOCALAPPDATA%\CanteenTerminal\terminal.log
    local_appdata = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~\\AppData\\Local')
    log_dir = os.path.join(local_appdata, 'CanteenTerminal')
    try:
        os.makedirs(log_dir, exist_ok=True)
    except Exception:
        return
    log_path = os.path.join(log_dir, 'terminal.log')
    try:
        # 每次启动覆盖旧日志(避免文件无限增长)
        log_file = open(log_path, 'w', encoding='utf-8', buffering=1)
        # 写入启动分隔线
        log_file.write(f'===== 终端启动 {datetime.now().strftime("%Y-%m-%d %H:%M:%S")} =====\n')
        log_file.flush()
        # 同时输出到原 stdout 和日志文件
        sys.stdout = TeeLogger(sys.stdout, log_file)
        sys.stderr = TeeLogger(sys.stderr, log_file)
        print(f'[Log] 日志文件: {log_path}', flush=True)
    except Exception as e:
        # 日志初始化失败不影响程序运行
        print(f'[Log] 日志文件初始化失败: {e}')

_setup_logging()

# 全局异常钩子:未捕获的异常写入日志,然后**立即结束进程**。
#
# ★ 2026-10-01 补(现场实证):此前这里只 print、不退出,异常会继续向上逃逸到
#   PyInstaller 的 bootloader,弹出一个模态的「Unhandled exception in script」
#   对话框并**把进程挂住不退**(用户在窗口前必须手动点 Close)。
#   后果是致命的:watchdog.exe 判断主进程存活靠的是 `tasklist`(只看进程在不在),
#   进程挂着 = 它认为一切正常 ⇒ **永远不重启**。现场表现就是
#   「升级装完终端再也不回来了 / 点掉弹窗之后就彻底没了」。
#   (2026-10-01 现场双证:terminal.log 有 [FATAL] 记录,watchdog.log 里
#    12:30 拉起主进程后再无任何「未运行,10秒后重启」——它根本没醒。)
#
#   主动结束进程后,watchdog 最多 10 秒就会把终端拉回来。
#   用 os._exit 而不是 sys.exit:崩溃路径上必须跳过 atexit / 对象析构,
#   否则 Qt 对象析构或残留的非守护线程还能把进程继续拖住(那样的
#   "退出"等于没退,问题原样保留)。
def _excepthook(exc_type, exc_value, exc_tb):
    print(f'[FATAL] 未捕获异常: {exc_type.__name__}: {exc_value}', flush=True)
    traceback.print_exception(exc_type, exc_value, exc_tb)
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    print('[FATAL] 进程即将退出,交由 watchdog 在 10 秒内重新拉起', flush=True)
    os._exit(1)
sys.excepthook = _excepthook

# 确保能导入同目录模块
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ===== 修复 PyInstaller onedir 模式下 QtWebEngine 资源找不到的问题 =====
# 问题:QtWebEngine 内部使用 ANSI API 读取路径,无法处理含中文的路径
# (如 D:\文档\...),导致报 "resources not found" 和 "Couldn't mmap icu data file"。
# 解决:用 Windows 短路径名(GetShortPathName)转换路径,消除中文字符。
# 必须在导入 PyQt5.QtWebEngineWidgets 之前设置。
if getattr(sys, 'frozen', False) and sys.platform == 'win32':
    import ctypes
    from ctypes import wintypes

    def get_short_path(long_path):
        """将长路径转换为 Windows 短路径名(8.3 格式),消除中文/空格。"""
        buf = ctypes.create_unicode_buffer(260)
        kernel32 = ctypes.windll.kernel32
        kernel32.GetShortPathNameW.restype = wintypes.DWORD
        kernel32.GetShortPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        ret = kernel32.GetShortPathNameW(long_path, buf, 260)
        if ret > 0:
            return buf.value
        return long_path  # 转换失败则返回原路径

    def write_qt_conf(path, body, tag):
        """原子写入 qt.conf,绝不留下只有 "[Paths]" 的半截文件。

        历史故障(2026-09-24 实测复现):此前用 encoding='ascii' 逐行 f.write(),
        EXE 所在路径含中文时第二行(带路径的那行)就抛 UnicodeEncodeError,
        异常被 except Exception: pass 静默吞掉,磁盘上只留下 "[Paths]" 一行
        → Qt 读不到 Resources → QtWebEngineProcess.exe 报
        "Couldn't mmap icu data file" → network service 崩溃 → 页面白屏,
        且日志里没有任何线索(启动到 [Init] 已清理残留锁文件 就断掉)。

        :param str path: 目标文件
        :param str body: 完整内容(必须先拼好,不做增量写入)
        :param str tag: 日志里显示的标识
        :return: 是否写成功
        """
        tmp = path + '.tmp'
        last = None
        # utf-8 是 Qt5 QSettings 读 ini 的默认;mbcs 是 Windows ANSI,
        # 与 QtWebEngine 内部走 ANSI API 的行为一致。两者都试。
        for enc in ('utf-8', 'mbcs'):
            try:
                with open(tmp, 'w', encoding=enc, newline='\n') as f:
                    f.write(body)
                os.replace(tmp, path)
                return True
            except (UnicodeEncodeError, LookupError, OSError) as e:
                last = e
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except Exception:
                    pass
        try:
            print(f'[Init] 警告:写入 {tag} 失败({last});'
                  f'终端目录含非 ASCII 字符时可能触发 QtWebEngine 资源加载失败,'
                  f'建议安装到纯英文路径(当前: {_exe_dir})')
        except Exception:
            pass
        return False

    _exe_dir = os.path.dirname(sys.executable)
    _exe_dir_short = get_short_path(_exe_dir)
    # 兼容两种 PyInstaller onedir 布局:
    #   PyInstaller 6.x: 依赖位于 _internal\ 子目录
    #   PyInstaller 5.x(Python 3.7/Win7 兼容): 依赖平铺于 EXE 同目录
    _qt_root = None
    for _sub in ('_internal', '.'):
        _cand = os.path.join(_exe_dir_short, _sub, 'PyQt5', 'Qt5')
        if os.path.exists(os.path.join(_cand, 'bin', 'QtWebEngineProcess.exe')):
            _qt_root = _cand
            break
    if _qt_root:
        _qt_bin = os.path.join(_qt_root, 'bin')
        _qt_webengine_process = os.path.join(_qt_bin, 'QtWebEngineProcess.exe')
        if os.path.exists(_qt_webengine_process):
            os.environ['QTWEBENGINEPROCESS_PATH'] = _qt_webengine_process
        # Chromium 资源目录(含 icudtl.dat 和 .pak 文件)
        _qt_resources = os.path.join(_qt_root, 'resources')
        if os.path.exists(_qt_resources):
            os.environ['QTWEBENGINE_RESOURCES_PATH'] = _qt_resources
        # Chromium locales 目录
        _qt_locales = os.path.join(_qt_root, 'translations', 'qtwebengine_locales')
        if os.path.exists(_qt_locales):
            os.environ['QTWEBENGINE_LOCALES_PATH'] = _qt_locales
    # Chromium flags 说明:
    #   --no-sandbox: 完全禁用渲染器进程沙箱。
    #   必须使用 --no-sandbox!否则渲染器进程的文件系统沙箱会阻止 IndexedDB
    #   写入元数据(报 indexed_db_backing_store.cc SET_UP_METADATA 错误),
    #   导致菜品图片缓存、头像缓存全部失效。
    #
    #   之前在 onefile 模式下 --no-sandbox 会导致 network service 崩溃,
    #   但那是 onefile 解压临时目录权限不足导致的;onedir 模式下不存在此问题。
    #   若仍出现 network service 崩溃,可追加 --disable-features=NetworkService
    #   让网络服务在浏览器进程中运行。
    #
    #   --disable-gpu-sandbox: 禁用 GPU 沙箱(终端/虚拟机环境下 GPU 沙箱常因
    #   驱动问题导致渲染异常)。
    #
    #   Win7 黑屏根治:老 GPU 驱动下 ANGLE(D3D11→D3D9)硬件合成初始化失败,
    #   页面渲染全黑但进程不崩溃、无报错(Win8+/Win10/Win11 驱动正常无此问题)。
    #   终端页面为普通 Vue 界面(无 WebGL/3D/视频),纯软件渲染性能完全够用,
    #   故 Win7(NT 6.1)上追加 --disable-gpu --disable-gpu-compositing 强制
    #   软件合成,彻底规避驱动兼容性问题。
    #   注:无 manifest 的程序在 Win8+ 上 GetVersionEx 会被兼容性垫片谎报为
    #   6.2,但 Win7 本身如实上报 6.1,因此 "<= 6.1" 判定 Win7 是可靠的。
    #   --disable-pinch (2026-10-01 新增)
    #       关掉「合成器加速的触摸屏捏合手势」(Chromium 源码原文注释:
    #       "Disables compositor-accelerated touch-screen pinch gestures")。
    #       现场反馈:终端界面能被双指滑动放大缩小。终端是固定分辨率的收银/取餐
    #       一体机,界面一旦被缩放,按钮会错位甚至点不到,必须禁止。
    #       ⚠️ 这只是三层防线里的第一层,不能单独依赖 —— QtWebEngine 5.15 的
    #       QWebEngineSettings **没有** PinchZoomEnabled 属性(实测直接 getattr
    #       报 "has no member";PyQt5 的 QtWebEngineWidgets.pyi 里 WebAttribute
    #       枚举止于 PdfViewerEnabled),也就是说这道门**没有官方开关**。
    #       三层:① 本条;② 前端 style.css 的 html,body{touch-action:pan-x pan-y};
    #            ③ PinchGestureGuard 吞掉 WM_GESTURE 转来的原生缩放手势。
    _common_flags = ('--no-sandbox --disable-gpu-sandbox --enable-media-stream'
                     ' --use-fake-ui-for-media-stream --disable-pinch')

    # ===================================================================
    # V2 新增:设备能力分级(低配机自动降级)
    #
    # 背景:食堂终端的硬件跨度极大——从 i5 + 8GB + SSD 到 Atom/J1900
    # 双核 + 2GB + 机械盘。V1 对所有机型用同一套 Chromium 参数,
    # 低配机上大量"锦上添花但吃资源"的默认特性全部开着,
    # 白白吃掉本就紧张的内存和 CPU。
    #
    # 分级依据(两个最可靠的低成本指标):
    #   物理内存:决定渲染进程数量、缓存上限、能否开 GPU 进程
    #   CPU 核数:决定后台线程数、是否启用合成动画降级
    #
    # 结果写入 os.environ['CANTEEN_DEVICE_TIER'] 供其他模块读取,
    # 同时直接反映在 Chromium 启动参数上。
    # 判定失败(老系统 API 不可用)时保守取 'low',宁可降级不可崩溃。
    # ===================================================================
    def _detect_device_tier():
        """返回 'low' / 'mid' / 'high'。"""
        total_mb = 0
        cpu_count = 0
        try:
            import ctypes as _ct

            class _MEMORYSTATUSEX(_ct.Structure):
                _fields_ = [
                    ('dwLength', _ct.c_ulong),
                    ('dwMemoryLoad', _ct.c_ulong),
                    ('ullTotalPhys', _ct.c_ulonglong),
                    ('ullAvailPhys', _ct.c_ulonglong),
                    ('ullTotalPageFile', _ct.c_ulonglong),
                    ('ullAvailPageFile', _ct.c_ulonglong),
                    ('ullTotalVirtual', _ct.c_ulonglong),
                    ('ullAvailVirtual', _ct.c_ulonglong),
                    ('ullAvailExtendedVirtual', _ct.c_ulonglong),
                ]

            _stat = _MEMORYSTATUSEX()
            _stat.dwLength = _ct.sizeof(_MEMORYSTATUSEX)
            if _ct.windll.kernel32.GlobalMemoryStatusEx(_ct.byref(_stat)):
                total_mb = _stat.ullTotalPhys // (1024 * 1024)
        except Exception:
            total_mb = 0

        try:
            cpu_count = os.cpu_count() or 0
        except Exception:
            cpu_count = 0

        # 判定阈值:
        #   low : ≤4GB 内存 或 ≤2 核  —— 本方案的主要目标机型
        #   mid : ≤8GB 内存 或 ≤4 核
        #   high: 其余
        if total_mb == 0 and cpu_count == 0:
            tier = 'low'          # 探测完全失败,保守降级
        elif total_mb <= 4096 or cpu_count <= 2:
            tier = 'low'
        elif total_mb <= 8192 or cpu_count <= 4:
            tier = 'mid'
        else:
            tier = 'high'

        print(f'[Init] 设备分级: {tier} (物理内存≈{total_mb}MB, CPU {cpu_count} 核)')
        return tier

    # -------------------------------------------------------------------
    # V3 新增:环境变量强制指定分级(便于验证 low 档路径)
    #
    # 为什么需要:style.css 里"跳过视口外渲染"等降级规则只在
    # data-tier = low / mid 时生效,而开发机(i7 + 64GB)永远判成 high,
    # 于是最能救命的那条规则在开发机上**根本跑不到**,改动是否有效无从验证。
    # 有了这个开关就能在一台机器上把三档都跑一遍,不必为验证专门装虚拟机。
    # 只接受三个合法值;非法值忽略并回落到自动探测,避免手误造成行为不明。
    # -------------------------------------------------------------------
    _forced_tier = os.environ.get('CANTEEN_DEVICE_TIER', '').strip().lower()
    if _forced_tier in ('low', 'mid', 'high'):
        _device_tier = _forced_tier
        print(f'[Init] 设备分级: {_device_tier} (由环境变量 CANTEEN_DEVICE_TIER 强制指定)',
              flush=True)
    else:
        _device_tier = _detect_device_tier()
    os.environ['CANTEEN_DEVICE_TIER'] = _device_tier

    # 低配机专用 Chromium 参数(逐条说明收益):
    #   --renderer-process-limit=1
    #       限制渲染进程数量为 1。终端只有一个页面,却可能因跨域 iframe /
    #       进程隔离策略拉起多个渲染进程,每个都要独立映射 ~70MB 的核心库。
    #       注意:绝不能用 --single-process——那会让渲染进程崩溃直接带走
    #       整个应用,与 7×24 运行的诉求正面冲突。
    #   --disable-accelerated-2d-canvas
    #       集显上 Canvas 硬件加速经常反而更慢(驱动开销 > 收益),且是
    #       GPU 进程崩溃的常见来源。终端页面无 Canvas 绘制,直接关掉。
    #   --disable-background-networking / --disable-component-update 等
    #       关掉 Chromium 的组件更新、变体实验、域名预解析、使用统计上报。
    #       这些后台任务在终端场景下 100% 无用,却会在启动阶段抢占
    #       机械盘 IO 和 CPU,是"启动后头几秒特别卡"的典型成因。
    #   --disable-breakpad
    #       崩溃转储在终端上无人分析,关掉可减少磁盘写入。
    #   --disable-gpu-program-cache / --disable-gpu-shader-disk-cache
    #       着色器磁盘缓存对固定 UI 收益极小,却会在 %LOCALAPPDATA% 持续
    #       产生小文件写入(机械盘随机写很贵)。
    #   --disable-features=... 关掉一批用不到的 Web 平台特性
    #   --disable-smooth-scrolling
    #       关闭平滑滚动。低配机上平滑滚动动画会以 60fps 持续触发重绘,
    #       是列表滚动卡顿的直接来源之一;关掉后滚动变为直接跳变,
    #       主观反而更"跟手"。
    _lowend_flags = (
        ' --renderer-process-limit=1'
        ' --disable-accelerated-2d-canvas'
        ' --disable-background-networking'
        ' --disable-component-update'
        ' --disable-domain-reliability'
        ' --disable-sync'
        ' --disable-default-apps'
        ' --disable-client-side-phishing-detection'
        ' --disable-breakpad'
        ' --no-first-run'
        ' --no-default-browser-check'
        ' --disable-gpu-shader-disk-cache'
        ' --disable-smooth-scrolling'
        ' --disable-features=TranslateUI,OptimizationHints,MediaRouter,'
        'CalculateNativeWinOcclusion,InterestFeedContentSuggestions'
    )

    _is_win7 = False
    try:
        _win_ver = sys.getwindowsversion()
        _is_win7 = (_win_ver.major, _win_ver.minor) <= (6, 1)
        print(f'[Diag] Windows 版本: {_win_ver.major}.{_win_ver.minor} (build {_win_ver.build})')
    except Exception:
        pass
    # 用户配置的渲染模式(config.json gpu_mode):
    #   software = 强制软件渲染(Win7 自动生效;低端显卡/驱动异常的实体机
    #              在设置页手动切换,与 Win7 走同一条验证过的软件渲染链路)
    #   auto(默认) = 按系统自动(Win7 强制软件,其他保留 GPU 硬件加速)
    _gpu_mode = 'auto'
    try:
        from config import read_full_config as _read_gpu_cfg
        _gpu_mode = str(_read_gpu_cfg().get('gpu_mode', 'auto'))
    except Exception:
        pass
    _force_software = _is_win7 or _gpu_mode == 'software'

    # V2:低配机追加降级参数(软件渲染与硬件渲染两条分支都要加)
    _tier_flags = _lowend_flags if _device_tier == 'low' else (
        ' --renderer-process-limit=2' if _device_tier == 'mid' else '')

    if _force_software:
        os.environ['QTWEBENGINE_CHROMIUM_FLAGS'] = (
            _common_flags + _tier_flags + ' --disable-gpu --disable-gpu-compositing')
        # 渲染链路(1.0.42 实测教训):
        #   ✗ QT_QUICK_BACKEND=software —— 与 QWebEngineView 不兼容!WebEngine 的
        #     页面纹理必须经 GL 上下文上屏,光栅后端下连页面都加载不出来
        #     (1.0.43 实测:ok=False、DOM 空、截图 2KB)。
        #   ✓ QT_OPENGL=software —— Qt 强制加载随包 opengl32sw.dll(Mesa llvmpipe
        #     软件光栅化),无需显卡驱动;页面能加载(ok=True),但 1.0.42 在零驱动
        #     VM 上仍黑屏,需 GL 探针确认 llvmpipe 是否真的初始化成功。
        os.environ['QT_OPENGL'] = 'software'
        _why = 'Win7 系统' if _is_win7 else f'gpu_mode={_gpu_mode} 用户配置'
        print(f'[Init] 强制软件渲染( {_why} ):Chromium 禁用GPU + Qt 走软件OpenGL(opengl32sw/Mesa llvmpipe)')
    else:
        os.environ['QTWEBENGINE_CHROMIUM_FLAGS'] = (
            _common_flags + _tier_flags + ' --disable-software-rasterizer')
        print(f'[Init] 非 Win7 环境:保留 GPU 硬件加速(设备分级={_device_tier})')

    # 运维远程实验开关:config.json 的 chromium_flags_extra 追加到 Chromium 启动参数
    # (如 "--use-angle=swiftshader"),用于老系统渲染问题的远程排查,无需重新发版。
    # 该字段在 read_full_config 有默认值,首次运行 config.json 不存在也能读到。
    try:
        from config import read_full_config as _read_cfg
        _extra = _read_cfg().get('chromium_flags_extra', '')
        if isinstance(_extra, str) and _extra.strip():
            os.environ['QTWEBENGINE_CHROMIUM_FLAGS'] += ' ' + _extra.strip()
            print(f'[Init] 追加自定义 Chromium 参数: {_extra.strip()}')
    except Exception as _e:
        print(f'[Init] 读取 chromium_flags_extra 失败(忽略): {_e}')
    # 用短路径写 qt.conf(避免中文路径被 QtWebEngine 的 ANSI API 截断为 ??)
    # 关键:bin/qt.conf 的 Prefix 必须是 ".."(父目录),因为 QtWebEngineProcess.exe
    # 在 bin/ 下,而 resources/ 和 translations/ 在 bin/ 的父目录(Qt5/)下。
    # 之前写成 "Prefix = ." 导致 Qt 在 bin/resources/ 找 icudtl.dat,
    # 报 "Couldn't mmap icu data file" → network service 崩溃 → IndexedDB 无法工作。
    if _qt_root:
        _bin_qt_conf = os.path.join(_qt_bin, 'qt.conf')
        write_qt_conf(_bin_qt_conf, '[Paths]\nPrefix = ..\n', 'bin/qt.conf')
        # 放 EXE 同目录。注意 _qt_root 可能仍是中文长路径(卷上未启用 8.3 短名时
        # GetShortPathNameW 返回原路径),所以这里必须容忍非 ASCII —— 见 write_qt_conf。
        _exe_qt_conf = os.path.join(_exe_dir, 'qt.conf')
        write_qt_conf(
            _exe_qt_conf,
            '[Paths]\n'
            f'Prefix = {_qt_root}\n'
            f'Binaries = {_qt_bin}\n'
            f'Libraries = {_qt_bin}\n'
            f'Plugins = {os.path.join(_qt_root, "plugins")}\n'
            f'Translations = {os.path.join(_qt_root, "translations")}\n'
            f'Resources = {os.path.join(_qt_root, "resources")}\n',
            'qt.conf',
        )

# ===== 单实例限制(Windows 命名 Mutex)=====
# 防止多开 EXE 导致:
# 1. 本地 HTTP 端口(15118)被占用,第二个实例 fallback 到其他端口,
#    origin 变化导致 localStorage/IndexedDB 数据"丢失"
# 2. QtWebEngine 持久化目录(data/)的 SQLite/LevelDB 文件锁冲突,
#    导致 "database is locked" 错误,IndexedDB 写入失败
# 3. 读卡器 USB 设备被多个实例争抢
if sys.platform == 'win32':
    import ctypes
    from ctypes import wintypes

    # 命名 Mutex(全局唯一,跨会话)
    MUTEX_NAME = 'Global\\CanteenTerminal_SingleInstance_v1'
    kernel32 = ctypes.windll.kernel32
    # CreateMutex(lpMutexAttributes, bInitialOwner, lpName)
    # 返回句柄;若 Mutex 已存在,GetLastError 返回 ERROR_ALREADY_EXISTS (183)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = [wintypes.LPCVOID, wintypes.BOOL, wintypes.LPCWSTR]
    mutex_handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    last_error = kernel32.GetLastError()
    if last_error == 183:  # ERROR_ALREADY_EXISTS
        # 已有实例运行,提示并退出
        ctypes.windll.user32.MessageBoxW(
            0,
            '企业智慧食堂终端已在运行,请勿重复打开。\n\n'
            '如需重启,请先关闭已有窗口(或通过任务管理器结束 canteen-terminal.exe 进程)。',
            '提示',
            0x40,  # MB_ICONINFORMATION
        )
        sys.exit(0)
    # 保存 mutex_handle 到全局,防止被 GC 回收(Mutex 生命周期 = 进程生命周期)
    _single_instance_mutex = mutex_handle

from PyQt5.QtCore import Qt, QUrl, QTimer, QObject, QEvent
from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout
from PyQt5.QtWebEngineWidgets import QWebEngineView, QWebEnginePage, QWebEngineProfile, QWebEngineScript
from PyQt5.QtGui import QKeyEvent, QColor

from config import read_config, ensure_config_json, get_exe_dir, get_local_appdata_dir, read_full_config
from server import find_web_dist, start_server
from bridge import ShellBridge
from card_reader import CardReader
import updater
from update_service import UpdateService


class FullscreenWebPage(QWebEnginePage):
    """自定义 WebEnginePage,允许 JavaScript 控制台日志打印到 Python。"""

    def javaScriptConsoleMessage(self, level, message, line, source):
        # 前端 console.log 会打印到这里,方便调试
        prefix = {0: 'JS Log', 1: 'JS Warn', 2: 'JS Error', 3: 'JS Info'}.get(level, 'JS')
        # 显示来源文件和行号,便于定位前端报错
        src_name = source.split('/')[-1] if source else '?'
        print(f'[{prefix}] {src_name}:{line} {message}')

    def createWindow(self, _type):
        # 阻止 target=_blank 弹出新窗口
        return None


class PinchGestureGuard(QObject):
    """吞掉双指捏合/旋转手势,禁止终端界面被缩放(2026-10-01 新增)。

    为什么要在 Qt 层再加一道:
        QtWebEngine 5.15 的 QWebEngineSettings 里**没有** PinchZoomEnabled
        属性(实测 getattr 报 "has no member"),官方开关根本不存在。于是三层
        各自独立地拦,任何一层漏了都还有另外两层:
          ① Chromium 启动参数 --disable-pinch(见 _common_flags)
          ② 前端 style.css `html, body { touch-action: pan-x pan-y }`
             (合成器层丢弃 GesturePinchUpdate,主线程不参与,零开销)
          ③ 本类:Windows 触摸屏的双指捏合经 WM_GESTURE 变成
             QNativeGestureEvent 投递给窗口,这里直接吃掉,页面收不到指令。

    可观测性(这决定了出问题时能不能定位,而不是又变成黑盒):
        本类每拦截一次就打一行 [GestureGuard] 日志。
        - 日志出现                    → 手势到 Qt 层就被拦下,生效的是 ③;
        - 日志始终不出现但缩放照旧    → 缩放发生在渲染进程内部,归 ② 管。
        三层各自可证,不用猜。

    ⚠️ 白名单**只**包含 Zoom / Rotate 两类原生手势。绝对不要把「双指平移」
       那一类(枚举里的 Pan 型)也吞掉 —— 那是触控板的双指滚动,吃了滚动就废。
    """

    def __init__(self) -> None:
        super().__init__()
        self._hits = 0

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt 命名)
        et = event.type()
        if et == QEvent.NativeGesture:
            try:
                gt = event.gestureType()
            except Exception:
                return False
            if gt in (Qt.ZoomNativeGesture, Qt.RotateNativeGesture):
                self._hits += 1
                print(f'[GestureGuard] 已吞掉原生缩放手势(第 {self._hits} 次, '
                      f'type={gt}),页面不会缩放', flush=True)
                return True
        elif et == QEvent.Gesture:
            # 触摸屏若被系统识别成 QGesture 而非原生手势,会走这一支。
            # QtWebEngine 默认不 grabGesture(捏合),所以通常收不到;
            # 留着是为了"万一收到也不放过"。
            try:
                if event.gesture(Qt.PinchGesture) is not None:
                    self._hits += 1
                    print(f'[GestureGuard] 已吞掉 PinchGesture(第 {self._hits} 次)',
                          flush=True)
                    return True
            except Exception:
                return False
        return False


class TerminalWindow(QWidget):
    """终端主窗口:全屏无边框 + QWebEngineView。"""

    def __init__(self, url, fullscreen=True):
        """
        Args:
            url: 前端加载地址
            fullscreen: True=全屏无边框,False=窗口模式(1280x800 可调整)
        """
        super().__init__()
        self.url = url
        self._is_fullscreen = fullscreen
        self._init_ui()

    def _init_ui(self):
        """初始化 UI。"""
        if self._is_fullscreen:
            # 全屏无边框
            self.setWindowFlags(Qt.FramelessWindowHint)
            self.showFullScreen()
        else:
            # 窗口模式:有标题栏,1280x800,可调整大小
            self.setWindowFlags(Qt.Window)
            self.resize(1280, 800)
            self.showNormal()

        # QWebEngineView
        self.view = QWebEngineView(self)
        self.page = FullscreenWebPage(self.view)
        self.view.setPage(self.page)
        # 页面背景设为深色(与前端 .app-root #0e1115 一致):
        # 默认白色背景会在页面加载前短暂白闪,深色终端观感突兀
        self.page.setBackgroundColor(QColor('#0e1115'))

        # ★ 禁止双指捏合缩放(2026-10-01):过滤器装在 QApplication 上,这样
        #   手势无论落在 WebEngine 的渲染代理控件还是别的子控件上都会过一遍。
        #   过滤器内只有两次 int 比较,在终端的事件量级下开销可忽略。
        #   详见 PinchGestureGuard 文档字符串。
        self._pinch_guard = PinchGestureGuard()
        _app_inst = QApplication.instance()
        if _app_inst is not None:
            _app_inst.installEventFilter(self._pinch_guard)
            print('[Init] 防缩放三层防线已就位: --disable-pinch / '
                  'touch-action:pan-x pan-y / PinchGestureGuard')

        # V2:首屏加载标记(用于 perf_mark 只打一次)
        self._first_load_done = False

        # 诊断信号:加载进度 / 加载完成 / 渲染进程崩溃
        self.view.loadProgress.connect(
            lambda p: print(f'[WebEngine] 加载进度: {p}%'))
        self.view.loadFinished.connect(self._on_load_finished)
        # 加载完成 3 秒后探测 DOM(区分"页面加载了但黑屏=合成器问题"
        # vs "前端 JS 失败没挂载=前端问题"),对 Win7 黑屏远程排查至关重要
        self.view.loadFinished.connect(
            lambda ok: QTimer.singleShot(3000, self._probe_dom))
        # 加载完成 1.5 秒后执行 GL 环境探针(黑屏定位的决定性证据):
        # 直接问 GL 库"你的渲染器是谁"——llvmpipe=软件渲染就绪;
        # GDI Generic=微软 GL1.1 兜底(WebEngine 需要 2.0+,必黑屏);
        # 创建失败=零可用 GL 上下文(必黑屏)
        self.view.loadFinished.connect(
            lambda ok: QTimer.singleShot(1500, self._gl_probe))
        # 加载完成 6 秒后保存窗口截图(像素级证据):
        #   截图有内容但屏幕黑 → 显示驱动/合成层问题
        #   截图本身全黑       → 应用渲染层问题(配合 QT_QUICK_BACKEND 判断)
        self.view.loadFinished.connect(
            lambda ok: QTimer.singleShot(6000, self._save_screenshot))
        # 渲染进程崩溃(QtWebEngineProcess.exe 异常退出)会导致页面白屏/网络失效
        self.page.renderProcessTerminated.connect(
            self._on_render_crash)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)

        # window.__pythonShell 标记已通过 QWebEngineScript 在 DocumentCreation 阶段注入
        # (见 main() 函数中的 marker_script),无需在 loadFinished 中重复注入

        # 加载前端
        self.view.setUrl(QUrl(self.url))

        print(f'[Window] 窗口已创建(模式: {"全屏" if self._is_fullscreen else "窗口"}),加载: {self.url}')
        # 屏幕信息(排查小屏/缩放导致的窗口异常,如截图尺寸≠预期窗口尺寸)
        try:
            # ⚠️ 这里**不要**再写 `from PyQt5.QtWidgets import QApplication`:
            #    函数内任何位置出现对该名字的局部导入/赋值,都会让它在整个函数体
            #    内变成局部变量,导致函数内**更早**的 QApplication 引用直接抛
            #    UnboundLocalError(2026-10-01 实测崩过一次)。模块级已导入,直接用。
            scr = QApplication.primaryScreen()
            if scr is not None:
                print(f'[Window] 屏幕分辨率: {scr.size().width()}x{scr.size().height()} '
                      f'(可用 {scr.availableSize().width()}x{scr.availableSize().height()}, '
                      f'DPI {scr.logicalDotsPerInch():.0f})')
        except Exception:
            pass

    def _on_load_finished(self, ok):
        """首次加载完成打点(window_created → page_loaded 即"前端首屏"耗时)。

        只记首次:后续 reload / 崩溃恢复的加载不重复标记,避免日志里出现
        多个 page_loaded 导致运维误判。
        """
        print(f'[WebEngine] 加载完成: ok={ok}')
        if not self._first_load_done:
            self._first_load_done = True
            perf_mark('page_loaded')

    def _gl_probe(self):
        """GL 环境探针:确认 Qt 实际拿到的 OpenGL 上下文与渲染器(黑屏定位决定性证据)。"""
        try:
            import ctypes
            from PyQt5.QtGui import QOpenGLContext, QOffscreenSurface

            # 1) 试建离屏 GL 上下文(会触发 Qt 按 QT_OPENGL 策略加载对应 DLL)
            surf = QOffscreenSurface()
            surf.create()
            ctx = QOpenGLContext(self)
            created = ctx.create()
            gl_ver = gl_rend = ''
            made = False
            if created:
                made = ctx.makeCurrent(surf)
                if made:
                    try:
                        # glGetString 经 opengl32.dll 转发到真实实现(Mesa/显卡)
                        # 注意:32 位 Windows 的 GL 函数是 stdcall,必须用 WinDLL
                        # (CDLL 是 cdecl,会报 calling convention 错误)
                        gl = ctypes.WinDLL('opengl32.dll')
                        gl.glGetString.restype = ctypes.c_char_p
                        gl.glGetString.argtypes = [ctypes.c_uint]
                        gl_ver = (gl.glGetString(0x1F02) or b'').decode('latin1', 'replace')
                        gl_rend = (gl.glGetString(0x1F01) or b'').decode('latin1', 'replace')
                    except Exception as e:
                        gl_ver = f'glGetString异常:{e}'
                    ctx.doneCurrent()

            # 2) Mesa 软件 GL DLL 是否真的被加载(create 之后查才有意义)
            sw_loaded = bool(ctypes.windll.kernel32.GetModuleHandleW('opengl32sw.dll'))

            print(f'[Diag] GL 探针: 上下文创建={"成功" if created else "失败"}, '
                  f'表面绑定={"成功" if made else "失败"}, '
                  f'opengl32sw.dll已加载={sw_loaded}, '
                  f'GL_VERSION={gl_ver or "无"}, GL_RENDERER={gl_rend or "无"}')
            if (created or made) and ('llvmpipe' in gl_rend or sw_loaded):
                print('[Diag] GL 探针结论: Mesa llvmpipe 软件渲染就绪,无显卡也可正常渲染')
            elif created and 'GDI Generic' in gl_rend:
                print('[Diag] GL 探针结论: 仅微软 GDI 通用 GL1.1(WebEngine 需 2.0+,'
                      '必黑屏)——opengl32sw.dll 未被 Qt 使用,需换 Mesa 加载方式')
            elif not created:
                print('[Diag] GL 探针结论: 无法创建任何 GL 上下文,WebEngine 无法上屏,必黑屏')
        except Exception as e:
            print(f'[Diag] GL 探针异常: {e}')

    def _save_screenshot(self):
        """窗口截图诊断:把窗口当前像素保存为 PNG,黑屏排查的像素级证据。"""
        try:
            from config import get_local_appdata_dir
            pix = self.grab()
            path = os.path.join(get_local_appdata_dir(), 'screenshot.png')
            ok = pix.save(path, 'PNG')
            size = os.path.getsize(path) if ok and os.path.exists(path) else -1
            print(f'[Diag] 窗口截图: {path} ({pix.width()}x{pix.height()}, '
                  f'{size} 字节, {"已保存" if ok else "保存失败"})')
            print('[Diag] 提示: 截图全黑(几百字节~2KB)=应用渲染层问题; '
                  '截图正常(几十KB+)但屏幕黑=显示/合成层问题')
        except Exception as e:
            print(f'[Diag] 窗口截图失败: {e}')

    def _probe_dom(self):
        """DOM 探针:检查 Vue 应用是否真的挂载渲染。

        黑屏排查关键信号:
          app_children > 0  → 前端已挂载,若用户仍看到黑屏 = 合成器/显示层问题
          app_children == 0 → 前端 JS 失败(看上方 [JS Error] 日志)
          返回 None        → runJavaScript 无响应,渲染进程可能已死
        """
        js = ("(function(){var a=document.getElementById('app');"
              "return JSON.stringify({"
              "title:document.title,"
              "app_children:a?a.children.length:-1,"
              "body_len:document.body?document.body.innerHTML.length:0"
              "})})()")
        try:
            self.page.runJavaScript(js, lambda r: print(f'[Diag] DOM 探针: {r}'))
        except Exception as e:
            print(f'[Diag] DOM 探针失败: {e}')

    def _on_render_crash(self, termination_type, exit_code):
        """渲染进程崩溃诊断 + 自动恢复。

        渲染进程(QtWebEngineProcess.exe)崩溃会导致页面白屏/网络失效,
        终端需 7×24 运行,因此崩溃后自动 reload 页面而非仅打印日志。
        """
        type_map = {
            0: 'Normal(正常结束)',
            1: 'Abnormal(异常退出)',
            2: 'Crashed(崩溃)',
            3: 'Killed(被杀死)',
        }
        type_str = type_map.get(termination_type, f'未知({termination_type})')
        print(f'[WebEngine ERROR] 渲染进程崩溃! 类型={type_str} 退出码={exit_code}')
        print(f'[WebEngine ERROR] 可能原因: GPU 驱动问题 / 资源加载失败 / 沙箱冲突')
        print(f'[WebEngine ERROR] 3秒后自动恢复页面...')
        QTimer.singleShot(3000, self._recover_render)

    def _recover_render(self):
        """恢复渲染进程:重新加载当前页面。

        V2 改动:setUrl(url) → reload()
          setUrl() 会导航到一个"新"的 URL,QtWebEngine 判定为一次新的导航请求,
          倾向于销毁并重建渲染进程(重新初始化 Blink、重新建 GL 上下文、
          重新解析 237 个资源);在低配/机械盘上恢复耗时长达数秒。
          reload() 走的是 Chromium 的 Reload 路径,优先复用现有渲染进程,
          只重新走一遍资源加载(且 V2 已启用磁盘缓存,命中率极高),
          恢复速度快一个量级。
          localStorage / IndexedDB 两种路径下都不受影响。

        仅在 URL 为空(理论上不该发生)时兜底回退到 setUrl。
        恢复失败时延迟 5 秒重试,避免连续异常导致日志刷屏。
        """
        try:
            url = self.view.url()
            if url.isValid() and not url.isEmpty():
                self.view.reload()
            else:
                # 兜底:当前 URL 丢失(极端异常),重新导航到初始地址
                self.view.setUrl(QUrl(self.url))
            print('[WebEngine] 页面已自动恢复(reload 复用渲染进程)')
        except Exception as e:
            print(f'[WebEngine] 恢复失败: {e}, 5秒后重试')
            QTimer.singleShot(5000, self._recover_render)

    def keyPressEvent(self, event: QKeyEvent):
        """键盘事件:Alt+F4 / Ctrl+Shift+Q 退出。"""
        if event.key() == Qt.Key_F4 and (event.modifiers() & Qt.AltModifier):
            QApplication.quit()
        elif event.key() == Qt.Key_Q and (event.modifiers() & Qt.ControlModifier) and (event.modifiers() & Qt.ShiftModifier):
            QApplication.quit()
        else:
            super().keyPressEvent(event)

    def switch_to_config_mode(self):
        """切换到配置模式:取消全屏,显示标题栏,可调整大小。"""
        # 幂等:已是窗口模式则跳过(避免重复 setWindowFlags 导致窗口消失)
        if not self._is_fullscreen:
            return
        print('[Window] 切换到配置模式(窗口化)')
        self._is_fullscreen = False
        # Windows 上 setWindowFlags 对可见窗口会自动销毁并重建原生窗口,
        # 重建后窗口保持可见状态。不要手动 hide(),否则 showNormal() 可能无法恢复。
        self.setWindowFlags(Qt.Window)  # 恢复标题栏
        self.resize(1280, 800)
        self.move(100, 100)
        self.showNormal()
        self.activateWindow()
        self.raise_()
        print('[Window] 已切换到窗口模式')

    def switch_to_fullscreen_mode(self):
        """切换到全屏无边框模式(配置页选择全屏后动态生效)。"""
        # 幂等:已是全屏则跳过
        if self._is_fullscreen:
            return
        print('[Window] 切换到全屏无边框模式')
        self._is_fullscreen = True
        self.setWindowFlags(Qt.FramelessWindowHint)
        self.showFullScreen()
        self.activateWindow()
        self.raise_()
        print('[Window] 已切换到全屏模式')


def push_card_to_frontend(page, card_no):
    """通过 runJavaScript 把卡号推送给前端。

    前端在 useCardReader.ts 中定义 window.__onCardRead 全局函数。
    """
    # 转义卡号中的特殊字符(防止注入)
    safe_card = card_no.replace('\\', '\\\\').replace("'", "\\'").replace('"', '\\"')
    js = f"window.__onCardRead && window.__onCardRead('{safe_card}');"
    page.runJavaScript(js)


# ===== 在线升级(检测 → 自动下载 → 前端确认 → 静默安装) =====
# 2026-09-26 改版说明:
#   旧实现是「启动时弹原生 QMessageBox → 用户点『下载更新』→ 模态 QProgressDialog
#   → 下完立刻启动安装包并退出」。三个问题:① 模态系统弹窗挡在全屏终端前,
#   无人值守现场没人点 ⇒ 升级永远不发生;② 只在启动时检测一次,终端 7×24 常驻,
#   跑几天都不会再检查;③ 下完立刻重启,白天营业中被打断。
#   新实现把"检测 + 下载"全部放到后台静默进行,升级时机交给用户
#   (前端左下角升级按钮 + 二次确认),状态机见 update_service.py。
def start_update_service(parent=None):
    """创建并启动在线升级服务(返回 UpdateService 实例)。

    订餐端与取餐端是同一个终端程序的两种路由模式,因此共用这一套升级流程。
    """
    service = UpdateService(parent=parent)

    def on_install_requested(installer_path):
        """主线程槽:用户已确认升级 —— 退出终端,把现场让给安装程序。

        顺序不能调换:
          1. 先写退出标记 —— 否则 watchdog 会在 15 秒内把刚退出的终端拉回来,
             与安装程序抢占 Program Files 里的文件;
          2. 再启动静默安装程序(内部用 DETACHED_PROCESS,不随本进程退出而消亡);
          3. 最后延时退出 QApplication —— 本次 /__api__/update_install 的 HTTP
             响应还在回写,退得太早前端会拿到"请求失败"的假象并显示升级失败。
        """
        print('[Updater] 收到前端升级确认,准备退出并安装')
        updater.write_exit_flag('upgrade')
        try:
            updater.run_installer(installer_path)
        except Exception as e:
            print(f'[Updater] 启动安装程序失败: {e}')
            return
        QTimer.singleShot(800, QApplication.quit)

    service.install_requested.connect(on_install_requested)
    service.start()
    return service


# ===== 守护定时器回调:读卡器线程监控 / 网络连通性检测 =====
def check_card_reader(reader):
    """检查读卡器线程是否存活,异常退出则自动重启。

    CardReader 基于 threading.Thread(非 QThread),没有 is_running()/_stop 接口,
    这里依据内部状态判断:
      - 正常运行:reader._thread 不为 None 且 is_alive(),reader._running=True
      - 主动 stop():reader._running=False, reader._thread=None(如更新流程/退出)
      - 线程异常崩溃但未主动 stop:reader._running 仍为 True,但线程已死
    仅在"_running=True 但线程已死"时重启,避免在主动 stop 或未启动时误重启。
    """
    thread = reader._thread
    if reader._running and (thread is None or not thread.is_alive()):
        print('[Watchdog] 读卡器线程异常退出,尝试重启...')
        # 重置状态(与 stop() 一致),防止 start() 因 _running=True 提前返回
        reader._running = False
        reader._thread = None
        reader._dll = None
        try:
            reader.start()
        except Exception as e:
            print(f'[Watchdog] 读卡器重启失败: {e}')


# 后端连通性探针的"上一次结论"。终端是 7×24 常驻进程,每 60 秒探一次,
# 结论没变就不该重复刷同一条日志(原实现每 60 秒必打一条,把日志刷成噪音)。
_NET_LAST_OK = [None]


def check_network(window):
    """检测后端服务器连通性,异常时打印告警(纯诊断,不影响任何功能)。

    前端已有 SSE 重连机制(cache.ts),会自行显示离线提示并自动重连;
    此处仅作后端连通性诊断日志。urlopen 放到后台线程执行,避免 5 秒
    超时阻塞 Qt 主线程导致 UI 卡顿(终端为 7×24 触摸屏,主线程阻塞会
    影响刷卡响应)。

    ★ 2026-09-26 修两处(真机日志实证):
      ① 探针端点:原用 `/api/system/info` —— 该端点**要求鉴权**,而这里
         刻意不带任何凭据 ⇒ 每次探测都必然 401。生产日志里于是每 60 秒
         出现一条"后端不可达";可 401 恰恰证明 TCP+TLS+HTTP 全部走通,
         属于**永久误报**,会把真故障淹没在噪音里。改用公开的
         `/api/system/order-config`(H5 一直在用的公开 GET,无需凭据)。
      ② "可达"的判据:能拿到 HTTP 响应(哪怕 4xx)= 网络层正常,不等于
         不可达;只有连接失败/超时才叫不可达。并且**结论与上次相同就不再
         打印**,只在"好→坏 / 坏→好"时输出一行。
    """
    def _ping():
        import urllib.error
        import urllib.request

        cfg = read_full_config()
        server_url = cfg.get('server_url', '').rstrip('/')
        if not server_url:
            return

        ok, note = True, ''
        try:
            urllib.request.urlopen(server_url + '/api/system/order-config', timeout=5)
        except urllib.error.HTTPError as e:
            # 收到状态码 = 服务器在应答,网络本身是通的;只有 5xx 才算后端异常
            if e.code >= 500:
                ok, note = False, '后端应答 HTTP %d' % e.code
            else:
                note = 'HTTP %d(端点未授权/不存在,但网络正常)' % e.code
        except Exception as e:
            ok, note = False, str(e)

        if _NET_LAST_OK[0] == ok:
            return  # 结论未变:不重复刷屏
        _NET_LAST_OK[0] = ok
        if ok:
            print('[NetCheck] 后端连通正常' + (' (' + note + ')' if note else ''))
        else:
            print('[NetCheck] 后端不可达: ' + note)

    import threading
    threading.Thread(target=_ping, daemon=True).start()


# ===========================================================================
# V2 新增:启动性能埋点
#
# 没有测量就没有优化。终端启动慢是"感觉",但慢在哪一段必须靠数据说话。
# 这里用一个极轻量的毫秒计时器,在启动关键节点打点,输出形如:
#     [Perf]    0ms  process_start
#     [Perf]  812ms  config_ready
#     [Perf] 1234ms  server_listening
#     [Perf] 1567ms  window_created
#     [Perf] 3901ms  page_loaded        ← 前端首屏可交互
#
# 运维拿到日志就能立刻判断瓶颈在 Python 侧(前几项)还是前端加载
# (window_created → page_loaded 这一段),而不需要现场抓 Profile。
# ===========================================================================
_PERF_T0 = time.time()
_PERF_LAST = [_PERF_T0]
_PERF_ENABLED = os.environ.get('CANTEEN_PERF', '1') != '0'


def perf_mark(name):
    """在启动关键节点打点,输出距进程启动和距上一节点的耗时(毫秒)。"""
    if not _PERF_ENABLED:
        return
    now = time.time()
    total_ms = int((now - _PERF_T0) * 1000)
    delta_ms = int((now - _PERF_LAST[0]) * 1000)
    _PERF_LAST[0] = now
    print(f'[Perf] {total_ms:>7}ms (+{delta_ms:>5}ms)  {name}', flush=True)


perf_mark('process_start')


def main():
    """主入口。"""
    # 启用 stdout 无缓冲,确保 print 立即输出(PyInstaller onedir 模式下默认全缓冲)
    try:
        sys.stdout.reconfigure(line_buffering=True)
        sys.stderr.reconfigure(line_buffering=True)
    except Exception:
        pass
    print('=' * 60, flush=True)
    print('企业智慧食堂终端 (Python Shell) - 诊断模式', flush=True)
    print('=' * 60, flush=True)

    # 0. 环境诊断:打印关键路径和权限,帮助定位问题
    import ctypes
    from config import get_appdata_dir, get_local_appdata_dir, get_config_path
    print(f'[Diag] EXE 路径: {sys.executable}', flush=True)
    print(f'[Diag] EXE 目录: {get_exe_dir()}', flush=True)
    print(f'[Diag] 配置目录: {get_appdata_dir()}', flush=True)
    print(f'[Diag] 配置文件: {get_config_path()}', flush=True)
    print(f'[Diag] 数据目录: {get_local_appdata_dir()}', flush=True)
    print(f'[Diag] Python: {sys.version}', flush=True)
    print(f'[Diag] 用户: {os.environ.get("USERNAME", "?")}', flush=True)
    print(f'[Diag] 是否管理员: {bool(ctypes.windll.shell32.IsUserAnAdmin()) if sys.platform == "win32" else "?"}', flush=True)

    # 1. 确保配置文件存在
    ensure_config_json()

    # 1.1 读取完整配置(window_mode / card_interval / idle_timeout / server_url)
    cfg = read_full_config()
    print(f'[Init] 配置: server_url={cfg["server_url"]}, 窗口模式={cfg["window_mode"]}, '
          f'读卡间隔={cfg["card_interval"]}s, 待机超时={cfg["idle_timeout"]}s', flush=True)
    print(f'[Init] 配置文件实际路径: {get_config_path()}', flush=True)
    perf_mark('config_ready')

    # 2. 查找 Vue 前端 dist 目录
    web_dir = find_web_dist()
    if not web_dir:
        print('[Fatal] 未找到 Vue 前端 dist 目录!')
        print('  请确保 terminal/dist 已构建,或 web 目录存在。')
        input('按回车键退出...')
        sys.exit(1)
    print(f'[Init] Vue 前端目录: {web_dir}')

    # 3. 创建 QApplication(必须在创建任何 Qt 对象之前)
    app = QApplication(sys.argv)
    app.setApplicationName('企业智慧食堂终端')

    # 3.1 配置 QtWebEngine 持久化存储到 %LOCALAPPDATA%\CanteenTerminal\data,
    # 而非 EXE 同目录(安装版 EXE 在 Program Files 下只读,QtWebEngine 的
    # Network Service 子进程无法写入会导致 NetworkError)。
    # 必须在创建任何 QWebEngineView / QWebEngineProfile 使用方之前设置。
    #
    # 重要:必须禁用 HTTP 磁盘缓存(setHttpCacheType NoCache),
    # 否则重新打包 EXE 后,QtWebEngine 会加载旧缓存的 index.html,
    # 它引用旧哈希的 JS 文件(如 index-OldHash.js),但新包里只有
    # index-NewHash.js → 旧 JS 404 → 前端崩溃(localStorage 仍持久化)。
    data_dir = os.path.join(get_local_appdata_dir(), 'data')
    try:
        os.makedirs(data_dir, exist_ok=True)
    except Exception as e:
        print(f'[Init] data 目录创建失败: {e}')
    # 诊断:测试 data 目录是否真的可写(权限问题的最直接验证)
    try:
        test_file = os.path.join(data_dir, '.write_test')
        with open(test_file, 'w') as f:
            f.write('ok')
        os.remove(test_file)
        print(f'[Diag] data 目录可写测试: 通过 ({data_dir})', flush=True)
    except Exception as e:
        print(f'[Diag] data 目录可写测试: 失败! ({data_dir}) 错误: {e}', flush=True)

    # 清理上次崩溃/异常退出残留的 SQLite 锁文件和 journal 文件。
    # 残留的 -journal/-wal/-shm 文件会导致下次启动时 "database is locked" 死锁,
    # 进而导致 IndexedDB 无法写入(菜品图片缓存失效)。
    try:
        for lock_file in glob.glob(os.path.join(data_dir, '**', '*-journal'), recursive=True):
            os.remove(lock_file)
        for lock_file in glob.glob(os.path.join(data_dir, '**', '*-wal'), recursive=True):
            os.remove(lock_file)
        for lock_file in glob.glob(os.path.join(data_dir, '**', '*-shm'), recursive=True):
            os.remove(lock_file)
        for lock_file in glob.glob(os.path.join(data_dir, '**', 'LOCK'), recursive=True):
            os.remove(lock_file)
        print('[Init] 已清理 SQLite/LevelDB 残留锁文件')
    except Exception as e:
        print(f'[Init] 清理锁文件时出错(可忽略): {e}')

    profile = QWebEngineProfile.defaultProfile()
    profile.setPersistentStoragePath(data_dir)
    profile.setPersistentCookiesPolicy(QWebEngineProfile.AllowPersistentCookies)
    # ------------------------------------------------------------------
    # V2:启用磁盘 HTTP 缓存(替代 V1 的 NoCache)
    #
    # V1 的问题:
    #   NoCache 让 237 个前端资源每次启动都要重新走一遍完整 HTTP 事务,
    #   在机械盘 + 低主频 CPU 上这是启动缓慢的最大单一因素。
    #
    # V1 为什么不敢开缓存(必须解决才敢改):
    #   重新打包 EXE 后,QtWebEngine 会加载旧缓存的 index.html,
    #   它引用旧哈希的 JS(index-OldHash.js),但新包里只有 index-NewHash.js
    #   ⇒ 旧 JS 404 ⇒ 前端白屏。
    #
    # V2 的解法(双保险,缓存收益与发版正确性兼得):
    #   1) server.py 对 index.html 发 Cache-Control: no-cache ⇒ 每次必验证,
    #      内容变了拿 200(新 HTML),没变拿 304(只传约 200 字节头部)。
    #   2) 带内容哈希的 assets 发 immutable ⇒ 二次启动直接命中本地缓存,
    #      连 304 都不用发,237 个请求降到个位数。
    #   3) 缓存储存在 %LOCALAPPDATA%(非 EXE 目录),重新安装/升级不残留旧版本。
    #
    # 上限 64MB:dist 总体积约 30MB(含 186 个字体分片),留足余量;
    # 低配机上这点磁盘空间换来的是启动时间的大幅下降,代价极低。
    # ------------------------------------------------------------------
    profile.setHttpCacheType(QWebEngineProfile.DiskHttpCache)
    profile.setHttpCacheMaximumSize(64 * 1024 * 1024)  # 64MB
    print(f'[Init] QtWebEngine 持久化目录: {data_dir} (HTTP 缓存:磁盘,64MB,ETag 协商)')

    # 关键:用 QWebEngineScript 在 DocumentCreation 阶段注入 window.__pythonShell = true
    # 必须早于 Vue onMounted 执行,否则 detectShell() 会返回 'browser',
    # 导致 Settings 运行设置卡不显示、switchToConfigMode/quitApp 走 browser 分支失效。
    # (loadFinished 信号触发时 Vue 早已挂载,太晚了)
    # V2:把设备分级一并注入(与 __pythonShell 同一时机,早于 Vue 挂载)。
    # 前端据此在首帧前就决定要不要开装饰性动画/模糊等昂贵效果——
    # 若等到 Vue mounted 后再切换,用户已经看到一帧卡顿了。
    _tier = os.environ.get('CANTEEN_DEVICE_TIER', 'low')
    marker_script = QWebEngineScript()
    marker_script.setSourceCode(
        f'window.__pythonShell = true; window.__deviceTier = {_tier!r};'
    )
    marker_script.setInjectionPoint(QWebEngineScript.DocumentCreation)
    marker_script.setWorldId(QWebEngineScript.MainWorld)
    marker_script.setName('python-shell-marker')
    marker_script.setRunsOnSubFrames(False)
    profile.scripts().insert(marker_script)
    print('[Init] 已注册 QWebEngineScript(DocumentCreation 阶段注入 __pythonShell)')

    # 4. 创建读卡器(传入初始防抖间隔)
    card_reader = CardReader(card_interval=cfg['card_interval'])
    card_reader.status.connect(lambda msg: print(f'[CardReader] {msg}'))

    # 5. 创建 ShellBridge
    # 5.1 在线升级服务:必须先于 bridge 创建 —— bridge 的
    #     /__api__/update_status 与 /__api__/update_install 要引用它。
    #     此处 parent 先留空(窗口还没建),步骤 8.2 再 setParent(window)。
    update_service = None
    try:
        update_service = start_update_service()
    except Exception as e:
        print(f'[Init] 在线升级服务启动失败(可忽略): {e}')

    bridge = ShellBridge(card_reader, read_config, update_service=update_service)

    # 6. 启动 HTTP 服务器(serve Vue dist + API 端点)
    server, server_url = start_server(web_dir, bridge)
    print(f'[Init] HTTP 服务器: {server_url}', flush=True)

    # 诊断:测试本地服务器是否真的能访问(index.html 是否可加载)
    try:
        import urllib.request
        with urllib.request.urlopen(server_url + '/', timeout=2) as resp:
            html = resp.read(200)
            print(f'[Diag] 本地服务器连通测试: 通过 (HTTP {resp.status}, 前{len(html)}字节)', flush=True)
    except Exception as e:
        print(f'[Diag] 本地服务器连通测试: 失败! 错误: {e}', flush=True)
    perf_mark('server_listening')

    # 7. 创建主窗口(根据 window_mode 决定全屏/窗口)
    # 首次启动(终端未绑定,token.bin 不存在)强制窗口模式:
    #   配置/绑定页在 1280x800 窗口中显示,可拖动可缩放,操作方便;
    # 绑定完成后(token.bin 已由前端绑定成功时经 token_save 写入)按
    #   window_mode 启动(config.json 默认 fullscreen 即默认全屏);
    #   且绑定成功 → 前端 goRun → set_config(window_mode) → 动态切全屏。
    _token_path = os.path.join(get_appdata_dir(), 'token.bin')
    _terminal_bound = os.path.exists(_token_path) and os.path.getsize(_token_path) > 0
    is_fullscreen = (cfg['window_mode'] == 'fullscreen') and _terminal_bound
    if not _terminal_bound:
        print('[Init] 终端未绑定(首次启动):配置页以窗口模式显示,绑定完成后默认全屏')
    window = TerminalWindow(server_url, fullscreen=is_fullscreen)
    perf_mark('window_created')

    # 8. 连接 bridge 信号到窗口操作
    bridge.switch_to_config_requested.connect(window.switch_to_config_mode)
    bridge.switch_to_fullscreen_requested.connect(window.switch_to_fullscreen_mode)
    bridge.quit_requested.connect(QApplication.quit)

    # 8.1 配置更新信号:动态应用运行时参数(无需重启)
    def on_config_updated(updates):
        if 'card_interval' in updates:
            card_reader.set_interval(updates['card_interval'])
        # window_mode 变为 fullscreen 时动态切换全屏(无需重启)
        if updates.get('window_mode') == 'fullscreen':
            window.switch_to_fullscreen_mode()
        elif updates.get('window_mode') == 'windowed':
            window.switch_to_config_mode()

    bridge.config_updated.connect(on_config_updated)

    # 8.2 在线升级服务托付给窗口(防止无引用被 GC;窗口销毁时一并回收)
    if update_service is not None:
        update_service.setParent(window)

    # 9. 连接读卡器卡号信号 → 推送给前端
    card_reader.card_read.connect(
        lambda card_no: push_card_to_frontend(window.page, card_no)
    )

    # 9.1 在线升级服务已在步骤 5.1 启动(后台线程:首次检测延迟 8 秒,
    #     之后每 6 小时一次)。发现新版自动下载,下载完成由前端左下角
    #     升级按钮提示用户;前端通过 /__api__/update_status 轮询状态。

    # 10. 启动读卡器(页面加载后)
    # 延迟启动,确保前端已就绪
    from PyQt5.QtCore import QTimer
    QTimer.singleShot(2000, card_reader.start)

    # 10.1 守护定时器:读卡器心跳监控(每 30 秒检查一次,异常退出则自动重启)
    #     parent=window 防止 QTimer 被 GC 回收导致定时器停止
    card_watchdog = QTimer(window)
    card_watchdog.timeout.connect(lambda: check_card_reader(card_reader))
    card_watchdog.start(30000)
    print('[Init] 已启动读卡器守护定时器(30秒/次)')

    # 10.2 守护定时器:网络连通性检测(每 60 秒一次,**仅在结论变化时打印**)
    #     前端 SSE 会自行显示离线提示并重连,此处仅作诊断
    net_watchdog = QTimer(window)
    net_watchdog.timeout.connect(lambda: check_network(window))
    net_watchdog.start(60000)
    print('[Init] 已启动网络心跳定时器(60秒/次)')

    print('[Init] 初始化完成,进入事件循环')
    print('-' * 60)

    # 11. 运行事件循环
    exit_code = app.exec_()

    # 12. 清理
    print('[Cleanup] 正在停止读卡器...')
    card_reader.stop()
    if update_service is not None:
        print('[Cleanup] 正在停止在线升级服务...')
        update_service.stop()
    print('[Cleanup] 正在关闭服务器...')
    server.shutdown()
    print('[Cleanup] 完成,退出')
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
