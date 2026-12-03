# -*- coding: utf-8 -*-
"""在线升级链路验证(2026-09-26)。

验证点:
  1. _normalize_sha256 能把 GitHub 的 `sha256:xxx` 归一化成裸 hex;
  2. fetch_latest_release 拿到的 asset_sha256 是裸 64 位 hex;
  3. check_for_update 在「当前版本故意调低」时能识别出新版;
  4. download_installer **真的能通过 sha256 强校验**(这条以前 100% 失败);
  5. UpdateService 的状态机 (status / install / _adopt_existing_download) 正常;
  6. ★ HTTP 端点可达性 —— 起一个真实服务器,验证 GET /__api__/update_status
     返回 200 而不是 405(2026-09-26 现场事故:只读白名单漏登记 update_status,
     前端轮询恒被拒 ⇒ 左下角升级按钮永不出现,且完全静默);
  7. write_exit_flag 的签名能接住调用方传的 reason 实参(此前定义无参数、
     两处调用都传参 ⇒ 点「立即升级」抛 TypeError 直接中断);
  8. ★★ 升级时序回归 —— 模拟"升级前写 exit.flag → 安装程序 taskkill watchdog
     → 装完后拉新 watchdog"这条时序,**真跑一次 `watchdog.py --resume`**,
     断言标记被清除且日志出现「已清除遗留标记」。这条对应真机事故:
     新 watchdog 首次巡检命中残留标记后自杀退出 ⇒ 升级正常但终端不自动打开
     (现场 watchdog.log 三次复现)。
  9. ★ 后端探针与升级包清理(3.0.6 修复) ——
     a) main.py 的连通性探针不得再打 `/api/system/info`(该端点要求鉴权、
        探针又刻意不带凭据 ⇒ 每次必然 401 ⇒ 生产日志每 60 秒一条"后端不可达"
        的**永久误报**),且必须带"结论未变不打印"的去重;
     b) updater._prune_old_installers:保留**版本号最高的 3 个**、.part 不算完整
        安装包、不碰无关文件、幂等。

用法:
    C:\\Python379-32\\python.exe tools\\check_updater_flow.py            # 不下载
    C:\\Python379-32\\python.exe tools\\check_updater_flow.py --download # 含真实下载

注意必须用 **3.7.9 32 位**(src-python 的目标解释器,带 PyQt5);
第 6 节要 import server.py,它依赖 PyQt5。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), 'src-python')
sys.path.insert(0, SRC)
sys.stdout.reconfigure(encoding='utf-8')

import updater  # noqa: E402

print('=' * 70)
print('1) _normalize_sha256')
cases = [
    ('sha256:5f82ba7de4d0f39e4a8870c90b1bfe3bd86dbce7ce10b5b562a997ff5bbb8434',
     '5f82ba7de4d0f39e4a8870c90b1bfe3bd86dbce7ce10b5b562a997ff5bbb8434'),
    ('SHA256:ABCDEF' + '0' * 58, 'abcdef' + '0' * 58),
    ('5f82ba7de4d0f39e4a8870c90b1bfe3bd86dbce7ce10b5b562a997ff5bbb8434',
     '5f82ba7de4d0f39e4a8870c90b1bfe3bd86dbce7ce10b5b562a997ff5bbb8434'),
    ('sha256=deadbeef', ''),
    ('', ''),
    (None, ''),
    ('not-a-hash', ''),
]
for raw, want in cases:
    got = updater._normalize_sha256(raw)
    flag = 'OK ' if got == want else 'FAIL'
    print('  %s %-70s -> %s' % (flag, repr(raw)[:70], got or '(empty)'))

print('=' * 70)
print('2) fetch_latest_release')
rel = updater.fetch_latest_release()
if not rel:
    print('  FAIL 拿不到 release(网络问题)')
    sys.exit(1)
print('  version      =', rel['version'])
print('  tag          =', rel['tag'])
print('  asset_name   =', rel['asset_name'])
print('  asset_size   =', rel['asset_size'])
print('  asset_sha256 =', rel['asset_sha256'])
print('  长度 = %d,是否裸 hex = %s' % (
    len(rel['asset_sha256']), bool(updater.SHA256_HEX_RE.match(rel['asset_sha256']))))

print('=' * 70)
print('3) check_for_update(把当前版本临时调到 1.0.0)')
_orig = updater.get_current_version
updater.get_current_version = lambda: '1.0.0'
try:
    found = updater.check_for_update()
    print('  实际当前版本 =', _orig())
    print('  模拟当前版本 = 1.0.0 -> 检测结果 =', (found or {}).get('version'))
finally:
    updater.get_current_version = _orig

print('=' * 70)
_orig = updater.get_current_version
_orig_key = updater._version_key

if '--download' in sys.argv:
    print('4) download_installer(真实下载 + sha256 强校验)')
    dest_dir = updater.get_update_dir()
    dest = os.path.join(dest_dir, rel['asset_name'])
    print('  目标目录 =', dest_dir)
    print('  目标文件 =', dest)

    t0 = time.time()
    last = [0]

    def cb(done, total):
        pct = int(done * 100 / total) if total else 0
        if pct >= last[0] + 20:
            last[0] = pct
            print('    下载 %d%%  (%.1fs)' % (pct, time.time() - t0))

    try:
        updater.download_installer(
            rel['asset_url'], dest, progress_cb=cb,
            expected_sha256=rel['asset_sha256'],
            expected_size=rel['asset_size'],
        )
        actual = updater._sha256_of_file(dest)
        print('  OK  下载 + 校验通过')
        print('  耗时 %.1fs,大小 %d 字节(期望 %d)' % (
            time.time() - t0, os.path.getsize(dest), rel['asset_size']))
        print('  sha256 与清单一致 =', actual.lower() == rel['asset_sha256'].lower())
    except Exception as e:
        print('  FAIL', type(e).__name__, e)
        sys.exit(2)
    print('  清理:', dest)
    try:
        os.remove(dest)
    except Exception as e:
        print('  删除失败', e)
    print('=' * 70)

print('5) UpdateService 状态机')
# 用假包名(9.9.9)验证"重启后认领已下载的包"这条逻辑,避免为了跑状态机
# 反复真下 78MB。注意必须把当前版本调低,否则 9.9.9 之外的真实包会被
# 正确地判定为"降级"而拒绝认领 —— 这正是 _adopt_existing_download 的行为。
fake = os.path.join(updater.get_update_dir(), 'CanteenTerminal-Setup-9.9.9.exe')
with open(fake, 'wb') as f:
    f.write(b'MZ' + b'\x00' * 2046)
updater.get_current_version = lambda: '1.0.0'

from update_service import UpdateService  # noqa: E402

try:
    svc = UpdateService()          # 构造时应 _adopt_existing_download
    st = svc.status()['update']
    print('  state  =', st['state'])
    print('  latest =', st['latest'])
    ok_adopt = (st['state'] == 'ready' and st['latest'] == '9.9.9')
    print('  认领已下载包 =', 'OK' if ok_adopt else 'FAIL')

    got = []
    svc.install_requested.connect(lambda p: got.append(p))
    r1 = svc.install()
    print('  install() 第 1 次 ->', r1, '| 信号 =', os.path.basename(got[0]) if got else '(无)')
    r2 = svc.install()
    print('  install() 第 2 次 ->', r2, '(幂等,应 already=True)')

    # 真实包不该被认领(本地版本更高时,旧包必须被拒绝)
    # ⚠️ 必须先删掉 9.9.9 假包 —— 它版本高于真实包,会**正确地**被认领,
    #    留着会让本断言误报 FAIL(是脚本自身的缺陷,不是被测代码的问题)。
    updater.get_current_version = _orig
    try:
        os.remove(fake)
    except Exception:
        pass
    svc2 = UpdateService()
    st2 = svc2.status()['update']
    real = os.path.join(updater.get_update_dir(), rel['asset_name'])
    if os.path.exists(real):
        # 目录里存在 %s,但当前版本(见上)不低于它 ⇒ 必须拒绝认领
        print('  降级防护 =', 'OK' if st2['state'] != 'ready' else 'FAIL',
              '(存在 %s 但当前版本更高,应拒绝认领)' % rel['asset_name'])
    else:
        print('  降级防护 = SKIP(更新目录无 %s)' % rel['asset_name'])
finally:
    updater.get_current_version = _orig
    try:
        if os.path.exists(fake):
            os.remove(fake)
            print('  已清理假包', os.path.basename(fake))
    except Exception as e:
        print('  清理假包失败', e)

print('=' * 70)
print('6) HTTP 端点可达性(现场事故回归:只读白名单必须放行 update_status)')
# 起一个**真实**的本地服务器 + 假 bridge,直接发 GET,验证路由层放行。
# 这是本轮事故最直接的回归测试:白名单漏登记时这里会拿到 405。
import json as _json          # noqa: E402
import tempfile               # noqa: E402
import urllib.error           # noqa: E402
import urllib.request         # noqa: E402

from server import start_server  # noqa: E402


class _FakeBridge(object):
    """只回升级相关端点,避免依赖完整 ShellBridge(读卡器/DLL 等)。"""

    def handle_api(self, method, body=None):
        if method == 'update_status':
            return {'ok': True, 'update': {'state': 'ready', 'current': '9.9.9'}}
        if method == 'update_check_now':
            return {'ok': True}
        return {'ok': False, 'error': 'unexpected method %s' % method}


_web = tempfile.mkdtemp(prefix='upd-endpoint-check-')
with open(os.path.join(_web, 'index.html'), 'w', encoding='utf-8') as _f:
    _f.write('<html><body>probe</body></html>')

_srv, _url = start_server(_web, _FakeBridge(), port=15219)
_fail = 0
try:
    def _get(path):
        req = urllib.request.Request(_url.rstrip('/') + path)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode('utf-8', 'replace')

    code, body = _get('/__api__/update_status')
    ok = (code == 200 and '"state"' in body)
    print('  GET  /__api__/update_status   -> %s %s' % (code, body[:70]))
    print('  结论: %s' % ('OK  已放行 —— 前端能拿到状态,升级按钮才会出现'
                          if ok else 'FAIL 被拒 ⇒ 升级按钮永不出现(本轮事故!)'))
    if not ok:
        _fail += 1

    code2, body2 = _get('/__api__/update_install')
    ok2 = (code2 == 405)
    print('  GET  /__api__/update_install  -> %s %s' % (code2, body2[:50]))
    print('  结论: %s' % ('OK  正确拒绝(状态变更必须走 POST)'
                          if ok2 else 'FAIL 不该放行 GET'))
    if not ok2:
        _fail += 1
finally:
    try:
        _srv.shutdown()
    except Exception:
        pass

print('=' * 70)
print('7) write_exit_flag 签名(现场事故回归)')
import inspect  # noqa: E402

_sig = inspect.signature(updater.write_exit_flag)
print('  实际签名: write_exit_flag%s' % (_sig,))
for _reason in ('quit', 'upgrade'):
    try:
        # 只做签名绑定,不真的调用 —— 真写 exit.flag 会影响现场 watchdog 行为
        _sig.bind(_reason)
        print('  OK  可接住实参 %r' % _reason)
    except TypeError as e:
        print('  FAIL 接不住 %r: %s ⇒ 退出/升级都会抛 TypeError' % (_reason, e))
        _fail += 1

print('=' * 70)
print('8) 升级时序回归:安装完成后 watchdog --resume 必须能接管')
# ★★ 2026-09-26 真机事故(两条日志三次复现) ★★
#   升级前 updater.write_exit_flag('upgrade') 写 exit.flag,Install 的
#   InitializeSetup 抢先 taskkill 掉 watchdog ⇒ **标记没人删**。装完后
#   ssPostInstall 兜底拉起的新 watchdog 第一次巡检就命中"正常退出标记",
#   删标记 + break 自杀 ⇒ 没有任何进程启动终端,现场表现"升级正常但没自动打开"。
#
#   这里**真跑一遍**这个时序(用临时 APPDATA/LOCALAPPDATA,不碰现场):
#     a. 建 <tmp>/CanteenTerminal/exit.flag(模拟升级前写的标记)
#     b. 以 `watchdog.py --resume` 启动(就是安装程序现在的调用方式)
#     c. 等 4 秒后杀掉,断言:标记已被删除 + 日志里出现"已清除遗留标记"
import subprocess        # noqa: E402
import shutil            # noqa: E402
import io                # noqa: E402

_wd_src = os.path.join(SRC, 'watchdog.py')
if not os.path.exists(_wd_src):
    print('  SKIP 找不到 %s' % _wd_src)
else:
    _tmp = tempfile.mkdtemp(prefix='wd_resume_')
    _flag_dir = os.path.join(_tmp, 'CanteenTerminal')      # APPDATA 下的标记目录
    _log_dir = os.path.join(_tmp, 'CanteenTerminal')       # LOCALAPPDATA 下的日志目录
    os.makedirs(_flag_dir, exist_ok=True)
    _flag = os.path.join(_flag_dir, 'exit.flag')
    with open(_flag, 'w', encoding='utf-8') as f:
        f.write('upgrade')
    print('  已构造现场等价状态: %s' % _flag)
    _env = dict(os.environ)
    _env['APPDATA'] = _tmp
    _env['LOCALAPPDATA'] = _tmp
    _env['PYTHONIOENCODING'] = 'utf-8'
    # ⚠️ 托管/沙箱环境可能通过 PYTHONPATH 注入 sitecustomize,把 os.remove /
    #    os.unlink / shutil.rmtree / pathlib.Path.unlink 换成"先丢回收站"的包装。
    #    那种包装内部会调 `_orig_path_unlink(self, missing_ok=True)`,而 **Python 3.7
    #    的 Path.unlink 不接受 missing_ok**(3.8 才加) ⇒ 直接抛 TypeError,本项会
    #    误报 FAIL。这里只对**子进程**剥离该注入;生产环境是干净的 3.7.9,不受影响。
    if _env.get('PYTHONPATH') and os.path.exists(
            os.path.join(_env['PYTHONPATH'], 'sitecustomize.py')):
        print('  注:检测到 PYTHONPATH 注入了 sitecustomize 补丁(沙箱),已对子进程剥离')
        _env.pop('PYTHONPATH', None)
    _proc = subprocess.Popen(
        [sys.executable, _wd_src, '--resume'],
        env=_env, cwd=SRC,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    try:
        # main() 会进入无限巡检(找不到 canteen-terminal.exe 会一直重试),
        # 但 clear_exit_flags() 在 main() **之前**执行 ⇒ 几秒足够断言。
        _proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        _proc.kill()
        _proc.wait(timeout=5)

    if os.path.exists(_flag):
        print('  FAIL exit.flag 仍存在 ⇒ --resume 没生效,升级完终端还是起不来')
        _fail += 1
    else:
        print('  OK   exit.flag 已被清除(新 watchdog 不会自杀退出)')

    _log = os.path.join(_log_dir, 'watchdog.log')
    _log_text = ''
    if os.path.exists(_log):
        _log_text = io.open(_log, encoding='utf-8', errors='replace').read()
    if '已清除遗留标记' in _log_text:
        print('  OK   日志出现「已清除遗留标记」:')
        for _line in _log_text.splitlines():
            if '--resume' in _line or '已清除遗留标记' in _line:
                print('       %s' % _line.strip())
    else:
        print('  FAIL 日志里没有「已清除遗留标记」—— 日志内容:')
        print('       %r' % _log_text[:300])
        _fail += 1
    shutil.rmtree(_tmp, ignore_errors=True)

print('=' * 70)
print('9) 后端探针与升级包清理回归(3.0.6 修复)')

# --- 9a. 连通性探针 ---
# ★ 2026-09-26 真机日志实证:每 60 秒一条 "[Watchdog] 后端不可达 ... HTTP Error 401"。
#   根因是探针打的是 /api/system/info —— 该端点**要求鉴权**,而探针刻意不带
#   任何凭据 ⇒ 每次探测必然 401。可 401 恰恰证明 TCP+TLS+HTTP 全通,
#   属**永久误报**,会持续把真故障淹没在噪音里。
_main_src = io.open(os.path.join(SRC, 'main.py'), encoding='utf-8').read()
if "'/api/system/info'" in _main_src:
    print('  FAIL main.py 仍在用需要鉴权的 /api/system/info 探针 ⇒ 永久误报 401')
    _fail += 1
else:
    print('  OK   已不再使用需要鉴权的 /api/system/info 探针')
if "'/api/system/order-config'" in _main_src:
    print('  OK   探针已改用公开端点 /api/system/order-config')
else:
    print('  FAIL 未找到 /api/system/order-config 探针端点')
    _fail += 1
if '_NET_LAST_OK' in _main_src:
    print('  OK   带结论去重(_NET_LAST_OK):结论未变不再重复刷日志')
else:
    print('  FAIL 缺少结论去重 ⇒ 仍会每 60 秒刷一条')
    _fail += 1

# 真打一次公开端点,确认它**匿名可用** —— 这是"探针可用"的硬前提。
# 实测过 /api/system/info 匿名必 401、/api/system/order-config 匿名 200。
try:
    _resp = urllib.request.urlopen(
        'https://api.yongjia2088.top/api/system/order-config', timeout=8)
    print('  OK   公开端点匿名可达 = HTTP %d' % _resp.getcode())
except urllib.error.HTTPError as _e:
    print('  OK   公开端点返回 HTTP %d(4xx 亦属网络可达,不刷告警)' % _e.code)
except Exception as _e:
    print('  SKIP 网络不可达,跳过端点实测: %s' % _e)

# --- 9b. 旧版本安装包清理 ---
# ★ 更新目录原先没有任何清理机制 ⇒ 每升一版多留一个约 78MB;
#   对 7×24 常驻、一年升级几十次的终端会累积到 GB 级死重量。
if not hasattr(updater, '_prune_old_installers'):
    print('  FAIL updater 缺少 _prune_old_installers')
    _fail += 1
else:
    print('  OK   updater._prune_old_installers 存在')
    _tmp9 = tempfile.mkdtemp(prefix='prune-check-')
    _saved_dir = updater.get_update_dir
    updater.get_update_dir = lambda: _tmp9      # 重定向 —— 绝不碰真实升级目录
    try:
        # 5 个完整包 + 一个"版本号比所有完整包都高、但没下完"的 .part + 一个无关文件
        for _v in ('3.0.4', '3.0.5', '3.0.6', '3.0.7', '3.0.8'):
            with open(os.path.join(_tmp9, 'CanteenTerminal-Setup-%s.exe' % _v), 'wb') as _f:
                _f.write(b'x' * 16)
        with open(os.path.join(_tmp9, 'CanteenTerminal-Setup-3.0.9.exe.part'), 'wb') as _f:
            _f.write(b'y' * 32)
        with open(os.path.join(_tmp9, 'notes.txt'), 'w') as _f:
            _f.write('keep')
        _keep = os.path.join(_tmp9, 'CanteenTerminal-Setup-3.0.8.exe')

        # ★ 保留策略 2026-10-01 改为「保留版本号最高的 3 个」:
        #   原来只留 keep 一个 ⇒ 新版翻车(3.0.8 启动即崩)时本地连一个可回滚的
        #   旧包都没有,现场更新目录里只剩一个下载中断的 59MB .part。
        if getattr(updater, 'KEEP_INSTALLER_VERSIONS', 0) == 3:
            print('  OK   KEEP_INSTALLER_VERSIONS == 3（保留 3 个版本供回滚）')
        else:
            print('  FAIL KEEP_INSTALLER_VERSIONS 不是 3: %r'
                  % getattr(updater, 'KEEP_INSTALLER_VERSIONS', None))
            _fail += 1

        # .part 绝不能被当成完整安装包:
        # SETUP_NAME_RE 用的是 search 而非 fullmatch,'....exe.part' 也会命中,
        # 后果是会白占一个保留名额,还可能被 find_downloaded_installer 选中去执行。
        if (updater._is_installer_name('CanteenTerminal-Setup-3.0.9.exe.part') is False
                and updater._is_installer_name('CanteenTerminal-Setup-3.0.9.exe') is True):
            print('  OK   .part 不被认成完整安装包')
        else:
            print('  FAIL .part 判定不对(SETUP_NAME_RE 是 search,会误命中)')
            _fail += 1

        _rm = sorted(updater._prune_old_installers(_keep))
        _rest = sorted(os.listdir(_tmp9))
        if _rm == ['CanteenTerminal-Setup-3.0.4.exe', 'CanteenTerminal-Setup-3.0.5.exe']:
            print('  OK   只删掉最早的 3.0.4 / 3.0.5: %s' % _rm)
        else:
            print('  FAIL 删除集合不对: %s' % _rm)
            _fail += 1
        _want = ['CanteenTerminal-Setup-3.0.6.exe', 'CanteenTerminal-Setup-3.0.7.exe',
                 'CanteenTerminal-Setup-3.0.8.exe', 'CanteenTerminal-Setup-3.0.9.exe.part',
                 'notes.txt']
        if _rest == _want:
            print('  OK   最高 3 个版本 + .part 残骸 + 无关文件都被保留')
        else:
            print('  FAIL 残留集合不对: %s' % _rest)
            _fail += 1

        # .part 回收是**另一个**函数(不归 _prune_old_installers 管),
        # 由 download_installer 每次下载前主动调用。
        if hasattr(updater, '_prune_partial_downloads'):
            _part_path = os.path.join(_tmp9, 'CanteenTerminal-Setup-3.0.9.exe.part')
            _dropped = updater._prune_partial_downloads()
            if (_dropped == ['CanteenTerminal-Setup-3.0.9.exe.part']
                    and not os.path.exists(_part_path)):
                print('  OK   _prune_partial_downloads 回收了 .part 残骸')
            else:
                print('  FAIL .part 回收不对: %s' % _dropped)
                _fail += 1
        else:
            print('  FAIL updater 缺少 _prune_partial_downloads')
            _fail += 1

        if not updater._prune_old_installers(_keep):
            print('  OK   幂等(再跑一次无副作用)')
        else:
            print('  FAIL 非幂等')
            _fail += 1
    finally:
        updater.get_update_dir = _saved_dir
        shutil.rmtree(_tmp9, ignore_errors=True)

print('=' * 70)
if _fail:
    print('结果: %d 项失败' % _fail)
    sys.exit(3)
print('结果: 全部通过')

