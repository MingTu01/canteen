# -*- coding: utf-8 -*-
"""在线更新模块(GitHub Releases + 加速器)。

流程(2026-09-26 改版,订餐端与取餐端共用同一套):
  1. 后台检测 GitHub Releases 最新版本(逐个叠加加速器前缀,不阻塞 UI);
  2. 发现新版后**自动**下载安装包(同样走加速器,白名单 + sha256 强校验);
  3. 下载完成后不打扰用户 —— 前端在左下角显示一个"升级"按钮
     (状态由 bridge 的 /__api__/update_status 提供);
  4. 用户点击 → 弹窗确认 → 写退出标记 → 静默运行安装包 → 自动退出;
  5. 安装程序接管:静默覆盖安装 → 装完自动启动 watchdog + 主程序。

本模块只负责"能下载、能校验、能启动安装程序";状态机与线程调度在
update_service.py,前端接口在 bridge.py。

配置项(见 config.json):
  update_check_url : 远程版本检测地址(留空则用默认 GitHub Releases + 加速器)
  ignored_version  : 用户"忽略此版本"后记录的最新版本号(保留兼容,新流程未用到)

说明:
  GitHub Releases 资产命名约定为 CanteenTerminal-Setup-<版本号>.exe。
  检测通过读取 release 的 tag(如 v1.0.4)或资产文件名中的版本号完成。
"""
import json
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import urllib.error

# 默认 GitHub 仓库与发行版信息
DEFAULT_REPO = 'MingTu01/canteen'
#
# ★★ 2026-10-01 改:`/releases/latest` → `/releases`(列表)。
#   原因(线上实测,不是推测):GitHub 的 `/releases/latest` 是按 **created_at
#   创建时间**挑的,不是按版本号大小。而线上 v3.0.7 与 v3.0.8 这两个 release 的
#   created_at **完全相同**(都是 2026-10-01T01:36:20Z)⇒ 两者打平,接口返回哪个
#   **不确定**(取决于 GitHub 内部排序,同一时刻可能给 3.0.8、换个时刻给 3.0.7)。
#   现场后果:装 3.0.6 的终端检测到的是 3.0.7 而不是 3.0.8,必须"升两次"才能到
#   最新版 —— 用户明确反馈过这个现象。
#   现在改为自己拉列表、按**版本号数值**取最大(`_best_terminal_release`),
#   与发布时间彻底解耦,发布顺序再乱也不会挑错。
DEFAULT_RELEASE_LIST_API = f'https://api.github.com/repos/{DEFAULT_REPO}/releases?per_page=30'
# 兼容旧名(自定义检测地址仍可能指向 /releases/latest,响应是单个对象,已兼容)
DEFAULT_RELEASE_API = DEFAULT_RELEASE_LIST_API

# 本地最多保留几个历史版本的安装包(供新版出问题时回滚)。
#
# ★ 2026-10-01 加:此前"只保留一个包",结果 3.0.8 装出问题(起不来)时,
#   本地 3.0.7 的包早已被清掉(现场更新目录里**一个完整包都没有**,只剩一个
#   下载中断的 59MB .part)⇒ **没有任何回滚余地**,只能干等新包。
#   保留 3 个:约 230MB 峰值,对 7×24 终端的磁盘完全可接受,
#   换来"新版翻车能立刻退回上一版"。
KEEP_INSTALLER_VERSIONS = 3

# 加速器前缀列表(按序尝试,提高国内网络可达性)
# 加速器格式:在 GitHub 原始地址前拼接前缀
#
# ★ 2026-09-26 逐节点实测(结论直接决定顺序与取舍):
#   gh-proxy.com          ✅ API 通 / release 文件通(206)
#   ghpxy.hwinzniej.top   ✅ API 通 / HTML 通
#   ghp.keleyaa.com       ⚠️ 只代理 github.com(API 返回 403)/ 文件通(302)
#   g.blfrp.cn            ⚠️ 只代理 github.com(API 返回 403)/ 文件通(206)
#   gh.llkk.cc            ❌ 已失效(TLS 握手超时)—— 已移除,别再放回来:
#                            它只会让每次检测白等一个超时。
#   直连                  ⚠️ 本机可达 API,但 terminal 现场常不可达,放最后兜底。
ACCELERATOR_PREFIXES = [
    'https://gh-proxy.com/',
    'https://ghpxy.hwinzniej.top/',
    'https://ghp.keleyaa.com/',
    'https://g.blfrp.cn/',
    '',  # 最后一个为空 = 直连
]

# 下载地址域名白名单:仅允许 https 且 host 精确命中(或为其子域名)。
# 覆盖 _accelerate 实际产生的加速域名 + GitHub 原始/重定向域名,
# 防止 release 元数据被篡改后重定向到任意主机下发恶意安装包。
ALLOWED_DOWNLOAD_HOSTS = frozenset({
    'github.com',
    'objects.githubusercontent.com',
    'gh-proxy.com',
    'ghpxy.hwinzniej.top',
    'ghp.keleyaa.com',
    'g.blfrp.cn',
})

# 安装包文件名模式(用于从资产名提取版本号)
SETUP_NAME_RE = re.compile(r'CanteenTerminal-Setup-([\d.]+)\.exe', re.IGNORECASE)

# sha256 合法形态:64 位十六进制(不带任何算法前缀)
SHA256_HEX_RE = re.compile(r'^[0-9a-f]{64}$')

# 更新包存放目录名(位于 %LOCALAPPDATA% 下,见 get_update_dir)
UPDATE_DIR_NAME = 'CanteenTerminalUpdates'

# 当前终端版本兜底常量(与仓库根 VERSIONS.json 的 terminal.version 保持一致,以文件为准)
CURRENT_VERSION = '1.0.46'

USER_AGENT = 'CanteenTerminal-Updater/1.0'


def resolve_current_version():
    """解析当前终端版本号。

    优先读取 EXE 同目录(及 _internal 子目录,PyInstaller onedir datas 落点)
    下 VERSIONS.json 的 terminal.version 字段(去掉 v 前缀);
    文件缺失/解析失败时回退内置常量 CURRENT_VERSION。
    """
    try:
        from config import get_exe_dir
        exe_dir = get_exe_dir()
    except Exception:
        exe_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(exe_dir, 'VERSIONS.json'),
        os.path.join(exe_dir, '_internal', 'VERSIONS.json'),
    ]
    if not getattr(sys, 'frozen', False):
        # 开发模式(未打包):读仓库根目录的 VERSIONS.json
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'VERSIONS.json'))
    for path in candidates:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            ver = str((data.get('terminal') or {}).get('version', '')).strip()
            if ver:
                return ver.lstrip('vV')
        except Exception:
            continue
    return CURRENT_VERSION


def get_current_version():
    """返回当前终端版本号(优先 VERSIONS.json,见 resolve_current_version)。"""
    return resolve_current_version()


def _version_key(version_text):
    """将版本号字符串转为可比较的元组(ex: '1.0.4' -> (1,0,4))。"""
    parts = re.findall(r'\d+', version_text)
    return tuple(int(p) for p in parts) or (0,)


def _normalize_sha256(value):
    """归一化版本清单里的 sha256 值,返回裸 64 位小写 hex;非法返回空串。

    ★★ 2026-09-26 实测修复(在线升级 100% 失败的真凶):

    GitHub 的 release API 现在会返回 `digest` 字段,值是**带算法前缀**的:

        "digest": "sha256:5f82ba7de4d0f39e4a8870c90b1bfe3b..."

    原实现是 `asset.get('sha256') or asset.get('digest')` 取来直接用,于是
    `expected_sha256` 变成了 `'sha256:5f82...'`,而 `_sha256_of_file()` 算出的
    是裸 hex `'5f82...'` —— 两者**永远不相等**,下载在最后一步必抛

        RuntimeError: sha256 校验失败:期望 sha256:5f82...,实际 5f82...

    并且校验失败分支会先 `os.remove()` 删掉刚下好的 78MB 安装包,所以现场表现是
    "每次都下载完就报校验失败、升级永远走不通"(还会白耗流量)。

    这里统一剥离 `sha256:` / `sha256=` 前缀;非 64 位 hex 一律视为"未提供"
    (返回空串 ⇒ 调用方只打 warning 并继续),避免再出现"看起来有校验值、
    实际永远比不过"的死结。
    """
    if not value:
        return ''
    text = str(value).strip().lower()
    for prefix in ('sha256:', 'sha256='):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    text = text.strip()
    return text if SHA256_HEX_RE.match(text) else ''


def get_update_dir():
    """更新包存放目录:%LOCALAPPDATA%\\CanteenTerminalUpdates(存在则确保创建)。

    ⚠️ 刻意**不**放在 %LOCALAPPDATA%\\CanteenTerminal 下:

    在线升级时,新版安装程序会先静默跑一遍**旧版卸载程序**;旧版卸载程序的
    `CleanAllUsersData()` 会 `DelTree` 掉 `%LOCALAPPDATA%\\CanteenTerminal`。
    更新包若放在那个目录里,等于"安装程序在执行过程中删掉自己所在的目录",
    轻则清理报错中断,重则升级链路被打断。放同级兄弟目录即可彻底绕开。
    """
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~\\AppData\\Local')
    path = os.path.join(base, UPDATE_DIR_NAME)
    try:
        os.makedirs(path, exist_ok=True)
    except Exception:
        pass
    return path


def find_downloaded_installer(min_version=''):
    """在更新目录里找已下载好的安装包(返回路径,没有则空串)。

    用途:终端在"下载完成但用户还没点升级"时被重启(断电/维护),重新启动后
    应当直接恢复"升级就绪"状态,而不是再下一遍 78MB。

    min_version 非空时,只接受文件名里的版本号 **不低于** 该值的包。
    """
    folder = get_update_dir()
    best = ''
    best_key = ()
    try:
        names = os.listdir(folder)
    except Exception:
        return ''
    for name in names:
        # ⚠️ 必须走 _is_installer_name:SETUP_NAME_RE 的 search 会把
        #    `....exe.part` 也算成安装包,选中的话就等于把一个**没下完的
        #    exe** 交给安装程序去执行。
        if not _is_installer_name(name):
            continue
        path = os.path.join(folder, name)
        if not os.path.isfile(path) or os.path.getsize(path) <= 0:
            continue
        ver = _extract_version(name)
        key = _version_key(ver)
        if min_version and key < _version_key(min_version):
            continue
        if key > best_key:
            best, best_key = path, key
    return best


def _is_installer_name(name):
    """是否是**完整**安装包的文件名(显式排除 `.part` 半成品)。

    ★ 2026-10-01 加(实测踩到):`SETUP_NAME_RE` 用的是 `search` 而不是
      `fullmatch`,所以 `CanteenTerminal-Setup-3.0.7.exe.part` **也会命中**。
      后果有两个,都很隐蔽:
        1) `_prune_old_installers` 把它当成"3.0.7 版本"计入,**白占一个保留
           名额**,把真正该留的旧版本挤出去(实测:配 3 个却只留下 2 个);
        2) `find_downloaded_installer` 可能把它当成"已下好的包"返回,
           交给安装程序去执行一个**没下完的 exe**。
      ⇒ 凡是要判断"这是不是一个完整安装包"的地方,一律走本函数。
    """
    if not name:
        return False
    if name.lower().endswith('.part'):
        return False
    return bool(SETUP_NAME_RE.search(name))


def _extract_version(text):
    """从 release tag 或资产名中提取版本号字符串,失败返回空串。"""
    m = SETUP_NAME_RE.search(text)
    if m:
        return m.group(1)
    m = re.search(r'v?(\d+\.\d+\.\d+[.\w]*)', text, re.IGNORECASE)
    if m:
        return m.group(1)
    return ''


def version_of_installer(path):
    """从安装包文件名解析出版本号(解析失败返回空串)。"""
    return _extract_version(os.path.basename(path or ''))


def _prune_old_installers(keep_path):
    """清理更新目录里的历史安装包,**保留版本号最高的 KEEP_INSTALLER_VERSIONS 个**。

    ★ 2026-09-26 起因:升级包刻意放在 %LOCALAPPDATA%\\CanteenTerminalUpdates
    (不能放进 CanteenTerminal —— 旧版卸载程序会 DelTree 掉那个目录,
    等于安装程序执行到一半删掉自己脚下),但该目录**原本没有任何清理机制**
    ⇒ 每升一版就多留一个约 78MB 的 exe,几个月能累积到 GB 级。

    ★★ 2026-10-01 修正保留策略:上一版实现是"只留 keep_path 这一份",
      结果 3.0.8 装出问题(启动即崩)时,**本地 3.0.7 的包已被删掉**,
      更新目录里连一个完整包都没有(现场只剩一个下载中断的 .part)
      ⇒ 新版翻车时**没有任何回滚余地**。现改为保留 3 个版本。

    keep_path 指定的包**一定保留**(它通常就是版本最高的那个;万一不是,
    也绝不删掉正在使用/即将执行的那一个)。

    返回被删掉的文件名列表(供日志观察与自测断言)。
    """
    folder = get_update_dir()
    keep = os.path.basename(keep_path or '')
    removed = []
    try:
        names = os.listdir(folder)
    except Exception:
        return removed
    # 1. 收集所有**完整**安装包(排除 .part 半成品 —— 否则它会白占一个保留名额)
    entries = []          # [(version_key, name)]
    for name in names:
        if not _is_installer_name(name):
            continue
        if not os.path.isfile(os.path.join(folder, name)):
            continue
        entries.append((_version_key(_extract_version(name)), name))
    # 2. 按版本号降序,保留前 KEEP_INSTALLER_VERSIONS 个
    entries.sort(key=lambda item: item[0], reverse=True)
    keep_names = set(n for _, n in entries[:KEEP_INSTALLER_VERSIONS])
    if keep:
        keep_names.add(keep)
    # 3. 其余删掉
    for _, name in entries:
        if name in keep_names:
            continue
        path = os.path.join(folder, name)
        try:
            os.remove(path)
            removed.append(name)
        except Exception:
            pass
    return removed


def _prune_partial_downloads(keep_name=''):
    """清掉下载中断留下的 `<包名>.exe.part` 残骸,返回被删文件名列表。

    ★ 2026-10-01 补:此前**没有任何机制回收它**。
      `_download` 先写 `dest_path + '.part'`,成功才 os.replace 成正式名;
      一旦中途断流/超时(现场就躺着一份 59MB 的
      `CanteenTerminal-Setup-3.0.7.exe.part`),该文件永久残留。
      而 `_prune_old_installers` 的 SETUP_NAME_RE 要求 `.exe` 结尾,
      **根本扫不到它** ⇒ 每断流一次白占几十 MB,且永远不自愈。
      (本函数不负责"续传":_download 每次都从零重写,半成品没有复用价值。)

    keep_name 用于当前正在下载的那个 .part,避免自己删掉自己的临时文件。
    """
    folder = get_update_dir()
    removed = []
    try:
        names = os.listdir(folder)
    except Exception:
        return removed
    for name in names:
        if not name.lower().endswith('.part'):
            continue
        if keep_name and name == keep_name:
            continue
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        try:
            os.remove(path)
            removed.append(name)
        except Exception:
            pass
    return removed


def _build_check_url(config_update_check_url):
    """根据配置构造远程版本检测地址。

    若用户在 config.json 显式配置了 update_check_url 则直接使用(可含加速器);
    否则使用默认 Releases API,并依次尝试各加速器前缀。
    """
    if config_update_check_url:
        return [config_update_check_url]
    return [p + DEFAULT_RELEASE_API for p in ACCELERATOR_PREFIXES]


def _http_get_text(url, timeout=10):
    """GET 请求并返回文本内容。失败抛异常。"""
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode('utf-8', errors='replace')


def _release_candidates(data):
    """把 API 响应统一成 release 列表。

    兼容两种响应形态:
      - list:Github `/releases` 列表接口(当前默认走这条)
      - dict:单个 release 对象(`/releases/latest`,自定义 update_check_url
        可能仍指向它;也可能是 `releases/tags/xxx`)
    """
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        if 'tag_name' in data or 'assets' in data:
            return [data]
    return []


def _best_terminal_release(releases):
    """从 release 列表里挑出**终端版本号最大**的那一个。

    ★★ 为什么不能用 `/releases/latest`(2026-10-01 线上实测):
      GitHub 的 `/releases/latest` 按 **created_at** 挑,不是按版本号。
      线上 v3.0.7 与 v3.0.8 的 created_at 完全相同
      (都是 2026-10-01T01:36:20Z)⇒ 打平后返回哪个**不确定**。
      现场表现:装 3.0.6 的终端检测到的是 3.0.7,升完还得再升一次才到 3.0.8。
      这里改成自己排序,拿**版本号数值最大**的,与发布时间彻底无关。

    ⚠️ 过滤条件必须"紧":
      1. 跳过 draft / prerelease;
      2. **资产名必须匹配 `CanteenTerminal-Setup-<版本>.exe`** ——
         同一仓库还托管着另一个产品(资产名 `CanteenCardHelper-Setup-x.y.z.exe`),
         若退化成"从 tag 或宽松正则提版本号",card-helper 一发新版
         就会把终端的"最新版"顶成错误的值。
      没有匹配资产的 release 一律忽略。

    Returns:
        (release_dict, asset_dict, version_str) 或 None
    """
    best = None
    best_key = ()
    for rel in releases:
        if not isinstance(rel, dict):
            continue
        if rel.get('draft') or rel.get('prerelease'):
            continue
        asset = None
        for a in (rel.get('assets') or []):
            if SETUP_NAME_RE.search(a.get('name') or ''):
                asset = a
                break
        if not asset:
            continue
        version = _extract_version(asset.get('name') or '')
        if not version:
            continue
        key = _version_key(version)
        if best is None or key > best_key:
            best_key = key
            best = (rel, asset, version)
    return best


def fetch_latest_release(config_update_check_url='', probe_out=None):
    """获取远端最新版本信息。

    Args:
        config_update_check_url: config.json 里的自定义检测地址(空则走默认 + 加速器)
        probe_out: 可选 dict。传入时,函数会把**逐节点探测过程**写进去,供前端
            "升级状态"面板展示(解决"不知道它到底走到哪一步了"):
              {
                'attempts': [{'url':..., 'ok':True/False, 'error':...}, ...],
                'ok_url': '命中的检测地址',
                'error': '全部失败时的最后一条错误',
              }
            2026-09-26 加:此前检测失败**完全静默**(只 print 到日志),现场没控制台
            时无从判断是"没有新版本"还是"网络/加速器全挂了"。

    Returns:
        dict 或 None:
        {
          'version': '1.0.5',      # 远端最新版本号
          'tag': 'v1.0.5',         # release tag
          'asset_name': 'CanteenTerminal-Setup-1.0.5.exe',
          'asset_url': 'https://...',   # 已叠加可用加速器的下载地址
          'asset_size': 68786560,
          'notes': '更新说明...',
        }
        网络失败或未找到安装包资产时返回 None。
    """
    attempts = []
    if probe_out is not None:
        probe_out['attempts'] = attempts
        probe_out['ok_url'] = ''
        probe_out['error'] = ''
    last_error = ''
    for url in _build_check_url(config_update_check_url):
        try:
            text = _http_get_text(url)
            data = json.loads(text)
            releases = _release_candidates(data)
            if not releases:
                attempts.append({'url': url, 'ok': False, 'error': '响应不是 release 对象/列表'})
                continue
            picked = _best_terminal_release(releases)
            if picked is None:
                # 列表里没有任何"带终端安装包资产"的 release。
                # 这里**不做**"退化成用 tag 提版本号"的兜底:同一仓库还有
                # card-helper 的 release,退化成 tag 会让它把我们顶到错误版本;
                # 而且没有资产就下载不了,提示升级也点不动。
                attempts.append({'url': url, 'ok': False,
                                 'error': '未找到含 CanteenTerminal-Setup-*.exe 资产的 release'})
                continue
            rel, asset, version = picked
            tag = rel.get('tag_name', '') or ''
            attempts.append({'url': url, 'ok': True, 'error': ''})
            if probe_out is not None:
                probe_out['ok_url'] = url
                probe_out['picked'] = {
                    'version': version,
                    'tag': tag,
                    'asset_name': asset.get('name', ''),
                    'candidates': len(releases),
                }
            print('[Updater] 检测到最新版本 v%s —— 在 %d 个 release 中按**版本号**取最大'
                  '(资产 %s);注意此处不看发布时间,避免 created_at 打平导致挑错版本'
                  % (version, len(releases), asset.get('name', '')))
            return {
                'version': version,
                'tag': tag,
                'asset_name': asset.get('name', ''),
                'asset_url': asset.get('browser_download_url', ''),
                'asset_size': asset.get('size', 0),
                # 版本清单(GitHub release 资产)若提供 sha256 则下载后强制校验。
                # GitHub 现在返回的是带算法前缀的 digest(`sha256:xxx`),
                # 必须经 _normalize_sha256 剥离前缀 —— 详见该函数注释(这里曾导致
                # 在线升级 100% 失败)。
                'asset_sha256': _normalize_sha256(asset.get('sha256') or asset.get('digest')),
                'notes': rel.get('body', '') or '',
            }
        except Exception as e:
            last_error = '%s' % e
            attempts.append({'url': url, 'ok': False, 'error': last_error})
            print(f'[Updater] 检测失败({url}): {e}')
            continue
    if probe_out is not None:
        probe_out['error'] = last_error
    return None


def check_for_update(config_update_check_url='', ignored_version='', probe_out=None):
    """检查是否有需要提示的新版本。

    规则:
      - 远端版本号大于当前版本才提示;
      - 若远端版本号等于用户已忽略的版本号,则不提示(直到出现更新的版本)。

    Args:
        probe_out: 透传给 fetch_latest_release 的探测详情 dict(见其注释)。

    Returns:
        与 fetch_latest_release 相同的 dict,或 None(无新版本)。
    """
    release = fetch_latest_release(config_update_check_url, probe_out=probe_out)
    if not release:
        return None
    remote_ver = release['version']
    if _version_key(remote_ver) <= _version_key(get_current_version()):
        return None
    if ignored_version and _version_key(remote_ver) == _version_key(ignored_version):
        return None
    return release


def _accelerate(url):
    """为下载地址叠加加速器前缀(返回可尝试的多个地址)。"""
    if not url:
        return []
    candidates = []
    for prefix in ACCELERATOR_PREFIXES:
        candidates.append(prefix + url)
    # 去重(直连为空前缀时与 url 相同)
    seen = set()
    uniq = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def _is_allowed_download_url(url):
    """校验下载地址是否在域名白名单内(必须 https,host 为白名单域名或其子域名)。

    防止 release 元数据/配置被篡改后从任意主机下载并执行安装包。
    """
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False
    if parsed.scheme != 'https':
        return False
    host = (parsed.hostname or '').lower()
    if not host:
        return False
    for allowed in ALLOWED_DOWNLOAD_HOSTS:
        # 精确命中或子域名(如 v5.github.com / release-assets 情况由白名单本身覆盖)
        if host == allowed or host.endswith('.' + allowed):
            return True
    return False


def _sha256_of_file(path):
    """计算文件的 sha256 十六进制摘要(小写)。"""
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def download_installer(url, dest_path, progress_cb=None, expected_sha256='',
                       expected_size=0):
    """下载安装包到 dest_path。依次尝试各加速器。

    安全策略:
      1. 域名白名单:每个候选地址(含 _accelerate 叠加的加速器)必须
         https 且 host 在 ALLOWED_DOWNLOAD_HOSTS 内,否则拒绝该地址;
      2. sha256 校验:版本清单提供 sha256 时下载后强制比对,不匹配拒绝
         (抛异常,不执行安装);未提供则记录 warning 后继续(兼容现有发布流程)。

    Args:
        url: 原始下载地址(GitHub browser_download_url)
        dest_path: 保存路径
        progress_cb: 可选回调 progress_cb(downloaded_bytes, total_bytes)
        expected_sha256: 版本清单提供的 sha256(**裸 hex**,调用方先用
            _normalize_sha256 归一化;空串表示未提供)
        expected_size: 版本清单提供的字节数(>0 时用于"已有完整包则复用"判定)

    Returns:
        dest_path 成功保存的路径。
    """
    # 0. 先回收下载中断留下的 .part 残骸(保留自己即将写的这一个),
    #    避免它跟着历史版本一起永远赖在更新目录里。
    stale = _prune_partial_downloads(keep_name=os.path.basename(dest_path) + '.part')
    if stale:
        print(f'[Updater] 已清理下载残骸 {len(stale)} 个: {stale}')

    # 断点复用:目录里已有一份**大小完全对得上**(且 sha 对得上)的包,
    #    直接返回 —— 终端常驻现场,下载完成后用户可能过几天才点升级,
    #    期间断电/维护重启很常见,不该为此再下一遍 78MB。
    if os.path.exists(dest_path) and expected_size and os.path.getsize(dest_path) == expected_size:
        if not expected_sha256 or _sha256_of_file(dest_path).lower() == expected_sha256.lower():
            print(f'[Updater] 复用已下载的完整安装包: {dest_path}')
            if progress_cb:
                progress_cb(expected_size, expected_size)
            dropped = _prune_old_installers(dest_path)
            if dropped:
                print(f'[Updater] 已顺带清理旧版本安装包 {len(dropped)} 个: {dropped}')
            return dest_path
        print('[Updater] 本地安装包校验不通过,删除后重新下载')
        try:
            os.remove(dest_path)
        except Exception:
            pass

    last_err = None
    for candidate in _accelerate(url):
        if not _is_allowed_download_url(candidate):
            print(f'[Updater] 拒绝非白名单下载地址: {candidate}')
            last_err = RuntimeError(f'下载地址不在域名白名单内: {candidate}')
            continue
        try:
            _download(candidate, dest_path, progress_cb)
        except Exception as e:
            last_err = e
            print(f'[Updater] 下载失败({candidate}): {e}')
            continue
        if os.path.exists(dest_path) and os.path.getsize(dest_path) > 0:
            # sha256 强制校验:清单提供则必须匹配,否则拒绝执行
            # (不匹配直接抛出且不重试其他地址——同一资产的校验值与下载地址无关)
            if expected_sha256:
                actual = _sha256_of_file(dest_path)
                if actual.lower() != expected_sha256.lower():
                    # 文件被篡改或下载损坏,删除残留文件后整体失败
                    try:
                        os.remove(dest_path)
                    except Exception:
                        pass
                    raise RuntimeError(
                        f'sha256 校验失败:期望 {expected_sha256.lower()},实际 {actual}'
                    )
                print('[Updater] sha256 校验通过')
            else:
                print('[Updater] 警告:版本清单未提供 sha256,跳过完整性校验')
            # 只留当前目标版本的包,顺手清掉上一版遗留的 78MB
            dropped = _prune_old_installers(dest_path)
            if dropped:
                print(f'[Updater] 已清理旧版本安装包 {len(dropped)} 个: {dropped}')
            return dest_path
    if last_err:
        raise last_err
    raise RuntimeError('下载失败:未找到可用下载地址')


def _download(url, dest_path, progress_cb=None):
    """单地址下载实现。

    ⚠️ 失败(断流/超时/磁盘满)时必须清掉 `<dest>.part` 半成品:
      否则它会永久留在更新目录里白占几十 MB —— `_prune_old_installers` 的
      SETUP_NAME_RE 要求 `.exe` 结尾,扫不到 `.part`(现场就有一份 59MB 的
      CanteenTerminal-Setup-3.0.7.exe.part 躺了两天没人回收)。
    """
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    tmp = dest_path + '.part'
    try:
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, 'wb') as f:
            total = int(resp.headers.get('Content-Length') or 0)
            downloaded = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if progress_cb:
                    progress_cb(downloaded, total)
        os.replace(tmp, dest_path)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        raise


def write_exit_flag(reason='quit'):
    """写入"正常退出"标记(%APPDATA%\\CanteenTerminal\\exit.flag),返回是否成功。

    watchdog 每 15 秒巡检一次,发现主进程不在就拉起。**升级前必须先写这个标记**,
    否则终端退出后 15 秒内会被 watchdog 重新拉起,跟安装程序抢文件
    (安装程序 InitializeSetup 里虽然也会 taskkill watchdog,但存在时间窗)。

    两条退出路径都要写:用户主动退出(/__api__/quit)与"确认升级"。

    Args:
        reason: 退出原因('quit' 用户主动退出 / 'upgrade' 确认升级)。
            仅作为文件内容写入,便于事后排查是谁触发的;watchdog 只判断
            文件**是否存在**,不解析内容,所以多写少写不影响语义。

    ⚠️ 2026-09-26 修复:本函数此前**无参数**,而 bridge.py(quit)与 main.py(upgrade)
    两处调用都传了原因字符串 ⇒ 每次退出/升级都抛
    `TypeError: write_exit_flag() takes 0 positional arguments but 1 was given`。
    main.py 的调用点还在 try 之外,于是"点确认升级"直接异常中断、界面毫无反应;
    用户主动退出同样受影响。签名与调用方必须保持一致。
    """
    try:
        from config import get_appdata_dir
        flag_dir = get_appdata_dir()
        os.makedirs(flag_dir, exist_ok=True)
        with open(os.path.join(flag_dir, 'exit.flag'), 'w', encoding='utf-8') as f:
            f.write(reason or 'quit')
        print('[Updater] 已写入退出标记 exit.flag (reason=%s)' % (reason or 'quit'))
        return True
    except Exception as e:
        print(f'[Updater] 写入退出标记失败: {e}')
        return False


def run_installer(installer_path):
    """静默运行新版本安装包(升级安装,保留配置)。

    Inno Setup 静默参数:
      /VERYSILENT 全程静默(无进度窗口)
      /SUPPRESSMSGBOXES 抑制所有消息框,使用默认应答
      /NORESTART 不自动重启

    升级安装时 Inno 会静默运行旧版卸载程序以替换旧文件。为避免旧版卸载程序
    清理用户配置,**安装包的 [Code] 会在 InitializeSetup 阶段先把整个
    %APPDATA%\\CanteenTerminal 目录(含 config.json 与 token.bin 设备绑定)
    备份到临时目录**,安装完成后(ssPostInstall)再恢复。

    进程关系:用 DETACHED_PROCESS 启动 —— 本进程马上就会退出(把现场让给
    安装程序),子进程必须脱离父进程的控制台与进程组,否则会被一起带走。
    """
    if not os.path.exists(installer_path):
        raise FileNotFoundError(f'安装包不存在: {installer_path}')
    flags = 0
    for name in ('DETACHED_PROCESS', 'CREATE_NEW_PROCESS_GROUP'):
        flags |= getattr(subprocess, name, 0)
    # 直接启动安装包(manifest 里 requireAdministrator,由系统弹 UAC 提权)
    subprocess.Popen(
        [installer_path, '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'],
        shell=False,
        close_fds=True,
        creationflags=flags,
    )
    print(f'[Updater] 已启动安装程序(静默升级): {installer_path}')