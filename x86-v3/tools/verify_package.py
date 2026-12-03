# -*- coding: utf-8 -*-
"""打包产物核验（x86-v3 订餐流程改版）。

逐项检查 PyInstaller 产物 dist/canteen-terminal/web 与 terminal/dist 是否一致，
以及本轮新增/删除的前端代码是否真的进了包。

用法：python verify_package.py
"""
import hashlib
import json
import os
import sys

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
V3 = os.path.dirname(HERE)                      # x86-v3
SRC_PY = os.path.join(V3, 'src-python')
WEB_SRC = os.path.join(V3, 'terminal', 'dist')
WEB_PKG = os.path.join(SRC_PY, 'dist', 'canteen-terminal', 'web')
OUT_DIR = os.path.join(SRC_PY, 'output')

# 本轮期望「存在」的代码字面量 -> 说明
# ⚠️ 判据必须「抗压缩」：局部变量/函数名会被压缩器改写，只有
#    模块级 `__name`、字符串常量、浏览器 API 名、CSS 类名才留得下来。
MUST_HAVE = {
    '["OrderQuery"]': 'App.vue 的 KeepAlive include 白名单（压缩后为 n=["OrderQuery"]）',
    '__name:"App"': 'App.vue 组件名（KeepAlive 白名单匹配依赖 __name）',
    '__name:"OrderQuery"': 'OrderQuery 组件名（与白名单逐字匹配）',
    'Promise.allSettled': 'utils/orderSubmit.ts 的并发提交（原 21 次串行 await）',
    'select__cart-list': 'OrderSelect 右栏常驻购物车',
    'meal-section__grid': 'MealSection 的 4 列方形格',
    'grid-auto-flow:column': 'flex+gap -> grid 修法（Chrome 83 下 flex gap 无效）',
    # ---- 2026-09-26 第二轮（真机反馈 5 条）----
    'order-meal__grid': '订单页「餐别行 + 4 列方格」（替代原竖向菜品行）',
    'odish__name': '订单页菜品格（与选菜页 .dish 同构的另一套样式）',
    'query__meals': '订单页三餐方格容器（3 行等高，不再整页滚动）',
    'date-sidebar__meta': '日期栏「明天 + 星期」并排的次行（窄列不溢出）',
    'query__picker': '订单页日期栏头部的日历选取器包裹层',
    # ---- 2026-09-26 第三轮（弹窗确认 + 订单页右对齐 + 在线升级）----
    'order-meal__right': '订单页标题行右组（「N道·¥X」+ 取消按钮贴行尾）',
    'order-meal__meta': '订单页标题行左组（餐别胶囊 + 已用餐标签）',
    'update-chip--ready': '左下角升级小胶囊（下载完成后出现）',
    'update-overlay': '升级中全屏遮罩（终端即将自动退出安装）',
    '可升级': '升级小胶囊文案（已从「发现新版本」收敛为一行小字）',
    '正在升级': '升级遮罩文案',
    'update_status': '前端轮询升级状态的端点',
    'update_install': '前端触发升级的端点',
    '__name:"UpdateBadge"': 'UpdateBadge 组件名（挂在 App.vue 根上，全局可见）',
    # ---- 2026-09-26 第四轮（升级状态可见性 + GET 白名单事故修复）----
    'update-panel': '升级状态面板（点左下角展开完整诊断：版本/阶段/加速器通断）',
    '立即检查': '状态面板的手动重检按钮',
    '检测通道': '状态面板的加速器探测列表标题',
    'update_check_now': '手动触发检测的端点',
    # ---- 2026-09-26 第五轮（左下角形态收敛：去常驻圆点 + 小按钮 + 版本号）----
    'update-version': '常态左下角的小版本号文本（点开状态面板）',
    'update-version--warn': '读不到升级状态时版本号转琥珀色（故障仍可见）',
    'update-chip--error': '升级检测失败小胶囊（失败不再静默）',
    # ---- 2026-10-01 第六轮（取餐端订单查询底部固定统计条）----
    'oqm__stats': '取餐端订单查询弹窗底部固定统计条容器（不随列表滚动）',
    '已吃': '选定餐别后的统计口径「已吃 X 人」',
    '未吃': '选定餐别后的统计口径「未吃 X 人」',
    '统计获取失败': '统计取不到时的可见提示（绝不用 0 冒充「没有数据」）',
    'statusCounts': '统计取数来源：复用列表接口已返回的 statusCounts（无需新增后端接口）',
    # ---- 2026-10-01 第七轮（禁止双指捏合缩放）----
    'pan-x pan-y': '禁止捏合缩放：html,body 的 touch-action（Chrome 83 会忽略 viewport 的 user-scalable=no）',
}
# 本轮期望「不存在」的字面量
MUST_NOT_HAVE = ['OrderConfirm', 'OrderSuccess', 'DishCard',
                 'confirm__body', 'cart-modal__body',
                 # 第二轮：旧的「竖向菜品行」与「窄屏购物车抽屉」均已删除
                 'order-card__item', 'select__cart-toggle',
                 'select__cart-scrim', 'select__cart--open',
                 # 第三轮：原生弹窗式在线更新已删除（改为后台静默检测 + 左下角按钮）
                 # ⚠️ 这里**不要**列 '下载更新' —— 新前端的「正在后台下载更新 x%」
                 #    天然含这个子串，会造成误报。旧 Qt 按钮文案在 Python 侧，
                 #    在 web assets 里本来也搜不到（见下方 Python 侧核验段）。
                 'UpdateCheckWorker', 'UpdateDownloadWorker',
                 # 第五轮：常驻状态圆点与旧的大按钮类名均已删除（老大反馈"不需要圆点、
                 # 按钮太大"）。列在这里防它们随某次改动"复活"。
                 'update-dot', 'update-badge--ready', '发现新版本']
# 这几个是「死代码已删」的验证：content-visibility 只允许以 Tailwind v4
# transition-property 默认值列表成员的身份出现（`display,content-visibility,overlay`），
# 不允许作为真正的声明（`content-visibility:auto` / `content-visibility: hidden`）。
MUST_NOT_HAVE_DECL = [('content-visibility', r'content-visibility\s*:')]
FAIL = []


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def read_text(path):
    """读文本，按 BOM 嗅探编码。

    ⚠️ 构建日志的编码不统一：PowerShell 5.1 的 `>` 重定向默认写 **UTF-16LE**，
    而 build_installer.py 自己 print 出来的是控制台代码页（GBK）。按 UTF-8 硬读
    UTF-16 文件会得到「ASCII 字符之间夹 NUL」的乱码，导致所有子串匹配失败 ——
    曾据此误判「安装包没打进新文件」。
    """
    try:
        with open(path, 'rb') as f:
            raw = f.read()
    except OSError:
        return ''
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return raw.decode('utf-16', errors='replace')
    if raw[:3] == b'\xef\xbb\xbf':
        return raw.decode('utf-8-sig', errors='replace')
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        return raw.decode('gbk', errors='replace')


def collect(dirpath, exts):
    out = []
    if not os.path.isdir(dirpath):
        return out
    for name in sorted(os.listdir(dirpath)):
        if name.endswith(exts):
            out.append(os.path.join(dirpath, name))
    return out


def check(label, cond, detail=''):
    mark = 'PASS' if cond else 'FAIL'
    print('[%s] %s%s' % (mark, label, ('  -- ' + detail) if detail else ''))
    if not cond:
        FAIL.append(label)


def main():
    print('=' * 72)
    print('打包产物核验')
    print('=' * 72)

    # 1. 安装包存在
    exes = [os.path.join(OUT_DIR, n) for n in os.listdir(OUT_DIR)
            if n.startswith('CanteenTerminal-Setup') and n.endswith('.exe')] \
        if os.path.isdir(OUT_DIR) else []
    for e in exes:
        print('     %-58s %6.2f MB' % (os.path.basename(e), os.path.getsize(e) / 1048576))
    check('安装包已生成', bool(exes), '%d 个' % len(exes))

    # 2. index.html 逐字节一致
    a = os.path.join(WEB_SRC, 'index.html')
    b = os.path.join(WEB_PKG, 'index.html')
    if os.path.exists(a) and os.path.exists(b):
        ha, hb = sha256(a), sha256(b)
        check('index.html SHA256 一致', ha == hb, ha[:16] + ' vs ' + hb[:16])
    else:
        check('index.html SHA256 一致', False, 'src=%s pkg=%s' % (os.path.exists(a), os.path.exists(b)))

    # 3. assets 文件名集合一致（证明 web/ 就是 terminal/dist 的副本）
    sa = {os.path.basename(p) for p in collect(os.path.join(WEB_SRC, 'assets'), ('.js', '.css'))}
    sb = {os.path.basename(p) for p in collect(os.path.join(WEB_PKG, 'assets'), ('.js', '.css'))}
    check('assets 文件集合一致', sa == sb,
          'src=%d pkg=%d 仅src=%s 仅pkg=%s' % (len(sa), len(sb), sorted(sa - sb)[:3], sorted(sb - sa)[:3]))

    # 4. 期望存在的字面量
    blobs = {}
    for p in collect(os.path.join(WEB_PKG, 'assets'), ('.js', '.css')):
        blobs[os.path.basename(p)] = read_text(p)
    blobs['index.html'] = read_text(os.path.join(WEB_PKG, 'index.html'))
    all_text = '\n'.join(blobs.values())

    for lit, why in MUST_HAVE.items():
        hit_files = [n for n, t in blobs.items() if lit in t]
        ok = bool(hit_files)
        check('含 %r' % lit, ok, ('%s  <- %s' % (', '.join(hit_files[:2]), why)) if ok else ('未找到  <- ' + why))

    # 5. 期望不存在的字面量
    for lit in MUST_NOT_HAVE:
        hit_files = [n for n, t in blobs.items() if lit in t]
        check('不含 %r' % lit, not hit_files, ', '.join(hit_files[:3]))

    # 5b. 期望不存在的 CSS 声明（用正则，避免误伤 Tailwind 的 transition-property 默认值列表）
    import re as _re
    for name, pat in MUST_NOT_HAVE_DECL:
        rx = _re.compile(pat)
        hit_files = [n for n, t in blobs.items() if rx.search(t)]
        check('无 %r 声明' % name, not hit_files, ', '.join(hit_files[:3]))

    # 5c. Python 侧核验。
    #     旧 Qt 更新类、新旧服务名都**不落在 web assets 里**，只查前端等于没查，
    #     所以这里直接读源码与打包配置。
    py_names = ('main.py', 'bridge.py', 'updater.py', 'update_service.py')
    py_text = {}
    for n in py_names:
        p = os.path.join(SRC_PY, n)
        if os.path.exists(p):
            py_text[n] = read_text(p)
        else:
            py_text[n] = ''
    py_all = '\n'.join(py_text.values())
    for lit in ('UpdateCheckWorker', 'UpdateDownloadWorker', '_show_update_dialog'):
        check('Python 侧已删 %r' % lit, lit not in py_all, '')
    check('存在 update_service.py', bool(py_text['update_service.py']), '')
    check('main.py 已接线 UpdateService', 'UpdateService' in py_text['main.py'], '')
    check('bridge.py 暴露 update_status/update_install',
          'update_status' in py_text['bridge.py'] and 'update_install' in py_text['bridge.py'], '')

    # ★★ 2026-09-26 现场事故根因防回归(最高价值判据) ★★
    #    server.py 的 READ_ONLY_METHODS 白名单漏登记 update_status ⇒ 前端 GET 轮询
    #    恒被 405 拒绝 ⇒ 前端状态永远停在初始值 'unsupported' ⇒ **升级按钮永不出现**,
    #    而 Python 侧 update_service 一切正常(包都下好了、state=ready),故障完全静默,
    #    现场只能靠翻终端日志才定位到。凡是"只读 GET 端点",必须在这里登记。
    import re as _re
    server_text = read_text(os.path.join(SRC_PY, 'server.py'))
    _m = _re.search(r'READ_ONLY_METHODS = frozenset\(\{(.*?)\}\)', server_text, _re.S)
    _white = _m.group(1) if _m else ''
    check('server.py GET 白名单已放行 update_status',
          'update_status' in _white,
          '漏登记会让前端轮询恒被 405 拒绝 ⇒ 升级按钮永不出现（2026-09-26 事故）')

    # 退出/升级两条路径都调 write_exit_flag(reason),定义若无参数会抛 TypeError,
    # 且 main.py 的调用点在 try 之外 ⇒ 点「立即升级」直接异常中断、界面毫无反应。
    check('updater.write_exit_flag 定义可接住 reason 实参',
          bool(_re.search(r'def write_exit_flag\(\s*\w', py_text['updater.py'])),
          'bridge/main 两处都传了 reason,定义无参数会抛 TypeError')
    check('bridge.py 暴露 update_check_now（手动重检）',
          'update_check_now' in py_text['bridge.py'], '')
    check('updater.py 返回逐节点探测详情 probe_out',
          'probe_out' in py_text['updater.py'], '加速器通断不可见 ⇒ 又变成黑盒')

    check('updater.py 已归一化 sha256 前缀', '_normalize_sha256' in py_text['updater.py'], '')
    check('updater.py 含更新目录 CanteenTerminalUpdates',
          'CanteenTerminalUpdates' in py_text['updater.py'], '')

    # ★ 3.0.6:连通性探针打在**需要鉴权**的端点上 ⇒ 探针不带凭据 ⇒ 每次必然 401
    #   ⇒ 生产日志每 60 秒一条"后端不可达"。可 401 恰恰证明 TCP/TLS/HTTP 全通,
    #   这是**永久误报**(实测:info 匿名 401 / order-config 匿名 200)。
    check('main.py 探针不再使用需鉴权的 /api/system/info',
          "'/api/system/info'" not in py_text['main.py'],
          '该端点匿名必 401 ⇒ 每 60 秒刷一条假的"后端不可达"')
    check('main.py 探针改用公开端点 /api/system/order-config',
          "'/api/system/order-config'" in py_text['main.py'],
          '公开端点匿名 200 才是正确的连通性探针')
    check('main.py 探针带结论去重(_NET_LAST_OK)',
          '_NET_LAST_OK' in py_text['main.py'],
          '否则 7×24 终端每 60 秒刷一条同样的日志')
    # ★ 3.0.6:更新目录原先没有任何清理机制,每升一版多留一个约 78MB 的包。
    check('updater._prune_old_installers 存在(旧包清理)',
          '_prune_old_installers' in py_text['updater.py'],
          '否则升级包随版本数无限累积,一年可涨到 GB 级')

    # ★ 2026-10-01 第七轮:禁止双指捏合缩放(现场反馈「双指滑动能放大缩小界面」)。
    #   QtWebEngine 5.15 的 QWebEngineSettings **没有** PinchZoomEnabled 属性
    #   (实测 getattr 直接报 "has no member";PyQt5 的 QtWebEngineWidgets.pyi 里
    #   WebAttribute 枚举止于 PdfViewerEnabled)—— 这道门没有官方开关,只能三层
    #   各自留痕。缺任何一层都会留下一个漏网路径,而且**完全静默**
    #   (不会报错、不会告警,只是界面还能被缩放)。
    check('main.py 已传 --disable-pinch',
          '--disable-pinch' in py_text['main.py'],
          'Qt 侧无官方开关，Chromium 这层是最靠前的兜底')
    check('main.py 有 PinchGestureGuard',
          'PinchGestureGuard' in py_text['main.py'],
          '吞掉 WM_GESTURE 转来的原生缩放/旋转手势')
    check('PinchGestureGuard 白名单恰为 (Zoom, Rotate)',
          'in (Qt.ZoomNativeGesture, Qt.RotateNativeGesture)' in py_text['main.py'],
          '把「双指平移」那一类也吞掉会让触控板双指滚动直接失效')

    # ★★★ 2026-10-01 V3.0.8「装完打不开」事故根因防回归(最高价值判据) ★★★
    #
    #  现场 terminal.log:
    #    [FATAL] UnboundLocalError: local variable 'QApplication' referenced before assignment
    #    File "main.py", line 555, in _init_ui
    #  根因:_init_ui 函数体**末尾**有一句多余的
    #    `from PyQt5.QtWidgets import QApplication`
    #  —— 函数内只要任何位置对该名字有绑定,它在整个函数体内就都是局部变量,
    #  于是函数里**更早**的 `QApplication.instance()` 直接炸,终端启动即崩。
    #
    #  ⚠️ `python -m py_compile` **查不出来**(能过编译),`import` 也查不出来,
    #  所以它一路混进了安装包、由用户在真机上撞见。用 AST 静态扫描把它拦在构建期。
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    _shadow = None
    try:
        import check_local_shadow as _shadow
    except Exception as _e:
        check('静态检查工具 check_local_shadow 可导入', False, '%s' % _e)
    if _shadow is not None:
        _hits = []
        for _fn in sorted(os.listdir(SRC_PY)):
            if not _fn.endswith('.py'):
                continue
            try:
                for _h in _shadow.check_file(os.path.join(SRC_PY, _fn)):
                    if _h[0] == 'SYNTAX':
                        _hits.append('%s:语法错误' % _fn)
                    else:
                        _hits.append('%s:%d %s() 里的 %r'
                                     % (_fn, _h[0], _h[1], _h[2]))
            except Exception:
                pass
        check('全部 .py 无「局部名字先引用后绑定」(UnboundLocalError 隐患)',
              not _hits, ' , '.join(_hits[:3]))

    # 崩溃后必须**主动结束进程**:否则 PyInstaller 会弹一个模态的
    # 「Unhandled exception in script」对话框把进程**挂住不退**,而 watchdog 判断
    # 主进程存活靠的是 tasklist(只看进程在不在)⇒ 它以为一切正常、**永远不重启**
    # ⇒ 现场表现「升级完终端再也不回来 / 点掉弹窗后就彻底没了」。
    check('main.py _excepthook 主动结束进程(os._exit)',
          '_excepthook' in py_text['main.py'] and 'os._exit' in py_text['main.py'],
          '不退出则崩溃弹窗挂住进程 ⇒ watchdog 永不接管')

    # ★★ 2026-10-01「3.0.6 检测不到 3.0.8」根因防回归
    #   线上 v3.0.7 与 v3.0.8 的 created_at **完全相同**(2026-10-01T01:36:20Z),
    #   而 GitHub `/releases/latest` 是按 created_at 挑的 ⇒ 打平后返回哪个不确定,
    #   现场表现就是「装 3.0.6 只提示升到 3.0.7,必须升两次才到最新」。
    check('updater.py 用 /releases 列表接口(不再依赖 /releases/latest)',
          '/releases?per_page=' in py_text['updater.py'],
          'latest 按发布时间挑,created_at 打平即挑错版本')
    check('updater.py 有 _best_terminal_release(按版本号数值取最大)',
          '_best_terminal_release' in py_text['updater.py'],
          '必须与发布时间彻底解耦')
    check('updater.py 有 _is_installer_name(.part 不算完整包)',
          '_is_installer_name' in py_text['updater.py'],
          'SETUP_NAME_RE 是 search:会把 .part 当成安装包,既占保留名额'
          '又可能被选中去执行半成品')
    check('updater.py 保留 %d 个历史版本安装包' % 3,
          'KEEP_INSTALLER_VERSIONS = 3' in py_text['updater.py'],
          '只留 1 个 ⇒ 新版翻车时无包可回滚(2026-10-01 现场正是如此)')
    check('updater.py 回收 .part 半成品',
          '_prune_partial_downloads' in py_text['updater.py'],
          '断流残骸永不回收,白占几十 MB')
    check('update_service 委托 updater 清理(不再自带重复实现)',
          'updater._prune_old_installers' in py_text['update_service.py'],
          '两处"只留一个包"的实现重复会互相打脸')
    check('update_service 有 _adopted(认领来的旧包不阻塞检测)',
          '_adopted' in py_text['update_service.py'],
          '无它则本地只要躺着一个旧包,检测就永久停摆')

    # ★★ 2026-09-26 真机事故根因防回归:升级装完终端不自动打开 ★★
    #    升级前写 exit.flag(让 watchdog 别把终端拉回来抢文件),而 InitializeSetup
    #    抢先 taskkill 了 watchdog ⇒ 标记没人删。装完后兜底拉起的新 watchdog 第一次
    #    巡检就命中"正常退出标记",删标记 + 自杀退出 ⇒ 没有任何进程启动终端。
    #    现场 watchdog.log 原样两条:"守护进程启动" / "检测到正常退出标记,watchdog 退出"。
    #    ⇒ 安装程序必须用 `--resume` 拉起(watchdog 自己先清标记),且要有直启主程序的兜底。
    watchdog_text = read_text(os.path.join(SRC_PY, 'watchdog.py'))
    check('watchdog.py 支持 --resume（安装后接管时先清退出标记）',
          "'--resume'" in watchdog_text and 'clear_exit_flags' in watchdog_text,
          '缺它则新 watchdog 首次巡检即自杀 ⇒ 升级完终端不回来')
    iss_text = read_text(os.path.join(SRC_PY, 'installer.iss'))
    check('installer.iss 用 --resume 拉起 watchdog',
          '--resume' in iss_text,
          '裸启动 watchdog 会因残留 exit.flag 立即自杀（真机已复现两次）')
    check('installer.iss 有直启主程序的最终兜底',
          "ExpandConstant('{app}\\canteen-terminal.exe')" in iss_text,
          'watchdog 起不来时至少让终端回到用户面前')
    check('spec hiddenimports 含 update_service',
          'update_service' in read_text(os.path.join(SRC_PY, 'canteen-terminal.spec')), '')
    check('installer.iss 静默安装后自启 watchdog',
          'WizardSilent' in iss_text and 'ExecAsOriginalUser' in iss_text, '')
    check('installer.iss 备份 token.bin（升级不丢绑定）',
          'token.bin' in iss_text, '')

    # 5d. 版本一致性（2026-09-26 加）。
    #     updater 的「当前版本」读的是**包内** VERSIONS.json（spec datas 从仓库根拷入）。
    #     若只改了仓库根 VERSIONS.json 却用 --skip-py 复用旧 PyInstaller 产物，
    #     就会出现「装的是 3.0.1、包内却自报 3.0.0」⇒ 升级完仍一直提示有新版本。
    exe_versions = []
    if os.path.isdir(OUT_DIR):
        import re as _re2
        for n in os.listdir(OUT_DIR):
            m = _re2.match(r'CanteenTerminal-Setup-([\d.]+)\.exe$', n)
            if m:
                exe_versions.append(m.group(1))
    inner_ver = ''
    for cand in (os.path.join(SRC_PY, 'dist', 'canteen-terminal', 'VERSIONS.json'),
                 os.path.join(SRC_PY, 'dist', 'canteen-terminal', '_internal', 'VERSIONS.json')):
        if os.path.exists(cand):
            try:
                inner_ver = json.loads(read_text(cand)).get('terminal', {}).get('version', '')
            except Exception:
                inner_ver = ''
            if inner_ver:
                break
    root_ver = ''
    try:
        root_ver = json.loads(read_text(os.path.join(V3, 'VERSIONS.json'))) \
            .get('terminal', {}).get('version', '')
    except Exception:
        pass
    check('包内 VERSIONS.json 版本 = 安装包版本',
          bool(inner_ver) and inner_ver in exe_versions,
          '包内=%s 仓库根=%s 安装包=%s' % (inner_ver or '未找到', root_ver or '未读到',
                                          ','.join(exe_versions) or '无'))

    # 6. 可选：拿 Inno Setup 的构建日志交叉核对，确认打进安装包的正是这批文件
    #    用法：python verify_package.py <InnoSetup 构建日志路径>
    log_path = next((a for a in sys.argv[1:] if a.lower().endswith('.txt') and os.path.exists(a)), None)
    print('-' * 72)
    if log_path:
        log_text = read_text(log_path)
        print('  Inno 构建日志：%s' % log_path)
        missing = []
        for p in collect(os.path.join(WEB_PKG, 'assets'), ('.js', '.css')):
            n = os.path.basename(p)
            if n not in log_text:
                missing.append(n)
        check('Inno 日志覆盖全部 %d 个 assets' % len(sa), not missing, ('缺失 ' + ', '.join(missing[:4])) if missing else '')
        check('Inno 编译成功', 'Successful compile' in log_text, '')
    else:
        print('  （未提供 Inno 构建日志，跳过交叉核对）')

    print('  assets 关键 chunk（%s 侧）:' % os.path.basename(WEB_PKG))
    for p in collect(os.path.join(WEB_PKG, 'assets'), ('.js',)):
        n = os.path.basename(p)
        if n.split('-')[0] in ('index', 'OrderSelect', 'OrderQuery', 'MealSection', 'DateSidebar'):
            print('    %s' % n)

    print('=' * 72)
    if FAIL:
        print('核验未通过：%d 项  ->  %s' % (len(FAIL), '; '.join(FAIL)))
        sys.exit(1)
    print('全部核验通过')


if __name__ == '__main__':
    main()
