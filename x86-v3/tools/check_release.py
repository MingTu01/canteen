# -*- coding: utf-8 -*-
"""发布后终检 —— 确认刚发出去的安装包**真的能被终端发现并安全下载**。

用法（在 x86-v3 目录下）：
    python tools\\check_release.py                # 版本号取 ../VERSIONS.json
    python tools\\check_release.py --version 3.0.9
    python tools\\check_release.py --skip-download   # 跳过加速器可达性(离线/省流量)

四道检查（每道都是线上真实请求，不 mock）：
  1. **可发现性** —— 走 /releases 列表，按**版本号数值**取最大，确认就是本版；
     同时确认 card-helper 等非终端资产被正确排除。
  2. **生产代码自证** —— 直接 import src-python/updater 调 fetch_latest_release()，
     不复刻判据，避免"自己验自己"。
  3. **sha256 链路** —— 线上 asset.digest 带 `sha256:` 前缀，必须过 _normalize_sha256
     后与**本地包**逐字一致（这里历史上错过一次 ⇒ 升级 100% 失败）。
  4. **加速器可达** —— 对资产发 Range 请求，确认至少一个加速器返回 206/200。

退出码: 0=全过, 1=有 FAIL, 2=环境/参数问题。
"""
from __future__ import print_function

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
X86V3 = os.path.dirname(HERE)
SRC_PY = os.path.join(X86V3, 'src-python')
VERSIONS_FILE = os.path.join(X86V3, 'VERSIONS.json')
OUTPUT_DIR = os.path.join(SRC_PY, 'output')

DEFAULT_REPO = 'MingTu01/canteen'
SETUP_NAME_RE = re.compile(r'CanteenTerminal-Setup-(\d+(?:\.\d+)*)\.exe', re.I)

UA = {'User-Agent': 'CanteenTerminal-ReleaseCheck', 'Accept': 'application/vnd.github+json'}


# ---------------------------------------------------------------- helpers

def http_json(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def version_key(v):
    parts = []
    for p in (v or '').split('.'):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_installer_name(name):
    """与 updater._is_installer_name 同判据（独立复刻，不 import）。"""
    n = (name or '').strip()
    if n.lower().endswith('.part'):
        return False
    return bool(SETUP_NAME_RE.search(n))


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def expected_version():
    try:
        with open(VERSIONS_FILE, encoding='utf-8') as f:
            d = json.load(f)
        return ((d.get('terminal') or {}).get('version') or '').strip()
    except Exception:
        return ''


# ---------------------------------------------------------------- checks

def check_discoverable(repo, want):
    """① 按版本号取最大，是否就是 want。"""
    print('[1/4] 可发现性 —— /releases 列表按版本号取最大')
    releases = http_json('https://api.github.com/repos/%s/releases?per_page=30' % repo)
    if not isinstance(releases, list):
        print('      FAIL 响应不是列表: %r' % (releases,))
        return False

    best = None
    ignored = 0
    for rel in releases:
        if rel.get('draft') or rel.get('prerelease'):
            print('      跳过 draft/prerelease: %s' % rel.get('tag_name'))
            continue
        for a in rel.get('assets', []):
            name = a.get('name', '')
            if not is_installer_name(name):
                ignored += 1
                print('      忽略非终端资产: %-36s (%s)' % (name, rel.get('tag_name')))
                continue
            ver = SETUP_NAME_RE.search(name).group(1)
            print('      候选: %-36s version=%-7s size=%.1fMB' % (
                name, ver, (a.get('size') or 0) / 1048576.0))
            if best is None or version_key(ver) > version_key(best[0]):
                best = (ver, a, rel)

    if best is None:
        print('      FAIL 一个终端候选都没有（发布失败了？）')
        return False
    ver, asset, rel = best
    print('      最优 = %s (tag=%s, 忽略 %d 个非终端资产)' % (ver, rel.get('tag_name'), ignored))
    if rel.get('draft') or rel.get('prerelease'):
        print('      FAIL 该 release 是 draft/prerelease，终端会跳过')
        return False
    if want and ver != want:
        print('      FAIL 最优版本是 %s，期望 %s' % (ver, want))
        return False
    print('      OK')
    return True


def check_prod_updater(want):
    """② 生产 updater 自己认不认。"""
    print('[2/4] 生产代码自证 —— 直接 import updater 调 fetch_latest_release()')
    if not os.path.isdir(SRC_PY):
        print('      SKIP 找不到 %s' % SRC_PY)
        return True
    sys.path.insert(0, SRC_PY)
    try:
        import updater
    except Exception as e:
        print('      FAIL import updater 失败: %s' % e)
        return False
    try:
        rel = updater.fetch_latest_release()
    except Exception as e:
        print('      FAIL fetch_latest_release 抛异常: %s' % e)
        return False
    if not rel:
        print('      FAIL 返回 None（检测链路全挂）')
        return False
    ver = rel.get('version')
    print('      version=%s tag=%s asset=%s size=%s' % (
        ver, rel.get('tag'), rel.get('asset_name'), rel.get('asset_size')))
    if want and ver != want:
        print('      FAIL 生产 updater 拿到 %s，期望 %s' % (ver, want))
        return False
    print('      OK')
    return True


def check_sha256(want):
    """③ digest 归一化后与本地包一致。"""
    print('[3/4] sha256 强校验链路')
    exe = os.path.join(OUTPUT_DIR, 'CanteenTerminal-Setup-%s.exe' % want)
    if not os.path.isfile(exe):
        print('      SKIP 本地没有 %s（只发旧版时可忽略）' % os.path.basename(exe))
        return True
    local = sha256_of(exe)
    print('      本地包 sha256 = %s' % local)

    releases = http_json('https://api.github.com/repos/%s/releases?per_page=30' % DEFAULT_REPO)
    asset = None
    for rel in releases:
        for a in rel.get('assets', []):
            if a.get('name') == 'CanteenTerminal-Setup-%s.exe' % want:
                asset = a
                break
        if asset:
            break
    if asset is None:
        print('      FAIL 线上找不到该资产')
        return False
    digest = asset.get('sha256') or asset.get('digest')
    print('      线上 digest   = %r' % digest)

    sys.path.insert(0, SRC_PY)
    try:
        import updater
        norm = updater._normalize_sha256(digest)
    except Exception as e:
        print('      FAIL 无法调用 updater._normalize_sha256: %s' % e)
        return False
    print('      归一化后      = %r' % norm)
    if (norm or '').lower() != local.lower():
        print('      FAIL 校验值不一致 ⇒ 终端下载完会拒绝安装，升级 100% 失败')
        return False
    print('      OK')
    return True


def check_accelerator(want):
    """④ 至少一个加速器能拿到字节。"""
    print('[4/4] 加速器下载可达性（Range 取前 1KB，不真下 74MB）')
    url = 'https://github.com/%s/releases/download/v%s/CanteenTerminal-Setup-%s.exe' % (
        DEFAULT_REPO, want, want)
    sys.path.insert(0, SRC_PY)
    try:
        import updater
        cands = updater._accelerate(url)
    except Exception:
        cands = [url]
    for u in cands:
        try:
            req = urllib.request.Request(
                u, headers={'User-Agent': UA['User-Agent'], 'Range': 'bytes=0-1023'})
            with urllib.request.urlopen(req, timeout=25) as r:
                head = r.read(1024)
                cr = r.headers.get('Content-Range') or r.headers.get('Content-Length')
                if len(head) < 64:
                    print('      --  %s 只拿到 %dB，跳过' % (u[:70], len(head)))
                    continue
                print('      OK  HTTP=%s got=%dB %s' % (r.status, len(head), cr))
                print('          %s' % u)
                return True
        except Exception as e:
            print('      --  失败: %s (%s)' % (e, u[:70]))
    print('      FAIL 所有加速器与直连都拿不到字节')
    return False


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description='发布后终检')
    ap.add_argument('--version', default='', help='期望版本号，默认读 VERSIONS.json')
    ap.add_argument('--repo', default=DEFAULT_REPO)
    ap.add_argument('--skip-download', action='store_true', help='跳过第 4 项')
    args = ap.parse_args(argv)

    want = (args.version or expected_version()).lstrip('vV')
    if not want:
        print('无法确定版本号：请传 --version')
        return 2

    print('=' * 68)
    print('发布后终检   repo=%s   version=%s' % (args.repo, want))
    print('=' * 68)

    results = []
    for fn in (check_discoverable, check_prod_updater, check_sha256):
        try:
            results.append(fn(args.repo, want) if fn is check_discoverable else fn(want))
        except Exception as e:
            print('      FAIL 异常: %s' % e)
            results.append(False)
    if args.skip_download:
        print('[4/4] 加速器可达性 —— 已跳过（--skip-download）')
    else:
        try:
            results.append(check_accelerator(want))
        except Exception as e:
            print('      FAIL 异常: %s' % e)
            results.append(False)

    print('')
    print('-' * 68)
    print('结果: %d/%d 通过' % (sum(1 for x in results if x), len(results)))
    print('RESULT = %s' % ('PASS' if all(results) else 'FAIL'))
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
