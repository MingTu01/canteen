# -*- coding: utf-8 -*-
"""上传终端安装包到 GitHub Releases(在线升级的「服务端」)。

用法:
    Windows:  set GITHUB_TOKEN=<你的 PAT>
    Linux:    export GITHUB_TOKEN=<你的 PAT>
    python upload_release.py [--version 3.0.1] [--dry-run]

版本号默认从仓库根 **VERSIONS.json** 的 `terminal.version` 读取,不再硬编码。
发布说明也自动取 `terminal.changelog` 里对应版本那一条。

★ 为什么改掉硬编码(2026-09-26):
    原脚本把 VERSION 写死为 '1.0.5'、release body 也写死 —— 一旦忘了同步,
    就会出现「安装包是 3.0.1、release 却按 1.0.5 发」的版本错位,而终端侧
    updater 是拿 release 的 tag/asset 名去比版本的,错位会导致**升级检测直接失效**。

⚠️ 发布时必须保证(updater 的硬性匹配规则):
    1. 资产名 = `CanteenTerminal-Setup-<版本>.exe`(正则 `CanteenTerminal-Setup-([\\d.]+)\\.exe`)
    2. 该 release 是**最新的**(不是 draft / 不是 prerelease)—— updater 取的是 /releases/latest
    3. 若同一 tag 已存在,本脚本会先删掉旧的 release 与 tag 再重建
"""
import os
import re
import sys
import json
import hashlib
import urllib.request
import urllib.error

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

TOKEN = os.environ.get('GITHUB_TOKEN', '')
REPO = 'MingTu01/canteen'

HERE = os.path.dirname(os.path.abspath(__file__))
VERSIONS_FILE = os.path.join(HERE, '..', 'VERSIONS.json')
DEFAULT_VERSION = '3.0.3'          # 仅当 VERSIONS.json 读不到时兜底


def _load_versions():
    try:
        with open(VERSIONS_FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print('[警告] 读取 VERSIONS.json 失败(%s),将使用兜底版本号' % e)
        return {}


def resolve_version(versions):
    """命令行 --version 优先,其次 VERSIONS.json 的 terminal.version。"""
    if '--version' in sys.argv:
        i = sys.argv.index('--version')
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1].lstrip('vV')
    return (versions.get('terminal') or {}).get('version') or DEFAULT_VERSION


def _extract_changelog_entry(changelog, version):
    """从 changelog 里取出某版本那一条(到下一个版本条目为止)。

    ★ 2026-09-26 修:原实现只按 `|||` 分段再 `startswith('V<ver>:')`,
    而 changelog 实际是用**换行**分隔各版本的 ⇒ 只有第 0 段(最新那一条)能被匹配,
    发旧版本(如 3.0.2)时永远取不到说明,release 正文退化成一句"详见 VERSIONS.json"。
    现改为把 `|||` 也当分隔符、逐行扫描并在遇到下一个 `V<数字>…:` 时停止。
    """
    text = (changelog or '').replace('|||', '\n')
    pattern = re.compile(r'^V%s\s*:' % re.escape(version))
    out = []
    capturing = False
    for line in text.split('\n'):
        stripped = line.strip()
        if pattern.match(stripped):
            capturing = True
            out.append(stripped.split(':', 1)[1].strip() if ':' in stripped else '')
            continue
        if capturing:
            # 撞到下一个版本条目就收工(`V3.0.2:` / `V1.0.5:` 之类)
            if re.match(r'^V\d+\.\d+', stripped):
                break
            out.append(stripped)
    return '\n'.join(x for x in out if x).strip()


def build_release_body(version, versions):
    """取 changelog 里该版本那一条,把 ①②③ 拆成 Markdown 列表。"""
    changelog = (versions.get('terminal') or {}).get('changelog', '') or ''
    entry = _extract_changelog_entry(changelog, version)
    title = '## X86 取餐终端 V%s' % version
    if not entry:
        return '%s\n\n详见仓库根 VERSIONS.json 的 terminal.changelog。' % title
    text = re.sub(r'(?=[\u2460-\u2469])', '\n- ', entry).strip()
    return '%s\n\n%s\n' % (title, text)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def api_request(url, method='GET', data=None, headers=None, content_type='application/json'):
    """发送 GitHub API 请求"""
    h = {
        'Authorization': f'token {TOKEN}',
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'CanteenTerminal-Uploader',
    }
    if headers:
        h.update(headers)
    if data is not None and isinstance(data, (dict, list)) and content_type == 'application/json':
        data = json.dumps(data).encode('utf-8')
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req) as resp:
            body = resp.read().decode('utf-8')
            return resp.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8')
        try:
            return e.code, json.loads(body)
        except json.JSONDecodeError:
            return e.code, {'error': body}


def check_existing_release(tag):
    """检查是否已有同名 release"""
    status, data = api_request(f'https://api.github.com/repos/{REPO}/releases/tags/{tag}')
    return data if status == 200 else None


def delete_release(release, tag):
    """删除已有 release(连同 asset 与 tag 一起删)"""
    rid = release.get('id')
    if rid:
        api_request(f'https://api.github.com/repos/{REPO}/releases/{rid}', method='DELETE')
    api_request(f'https://api.github.com/repos/{REPO}/git/refs/tags/{tag}', method='DELETE')


def create_release(tag, version, body):
    """创建新 release"""
    payload = {
        'tag_name': tag,
        'name': f'X86 取餐终端 V{version}',
        'body': body,
        'draft': False,
        'prerelease': False,
    }
    status, data = api_request(f'https://api.github.com/repos/{REPO}/releases',
                               method='POST', data=payload)
    if status != 201:
        print(f'创建 release 失败: {status} {data}')
        sys.exit(1)
    return data


def upload_asset(upload_url, exe_path):
    """上传 asset 到 release"""
    base_url = upload_url.split('{')[0]
    filename = os.path.basename(exe_path)
    with open(exe_path, 'rb') as f:
        file_data = f.read()
    status, data = api_request(
        f'{base_url}?name={filename}',
        method='POST',
        data=file_data,
        headers={'Content-Type': 'application/octet-stream'},
        content_type=None,
    )
    if status != 201:
        print(f'上传 asset 失败: {status} {data}')
        sys.exit(1)
    return data


def main():
    dry = '--dry-run' in sys.argv
    versions = _load_versions()
    version = resolve_version(versions)
    tag = f'v{version}'
    exe_path = os.path.join(HERE, 'output', f'CanteenTerminal-Setup-{version}.exe')

    print('=' * 64)
    print('终端安装包发布到 GitHub Releases')
    print('=' * 64)
    print('  仓库    : %s' % REPO)
    print('  版本    : %s   (来源: %s)' % (version, VERSIONS_FILE if versions else '兜底常量'))
    print('  tag     : %s' % tag)
    print('  安装包  : %s' % exe_path)

    if not os.path.exists(exe_path):
        print('\n[失败] 安装包不存在 —— 请先完成打包(build_installer.py)')
        sys.exit(1)

    size_mb = os.path.getsize(exe_path) / 1024 / 1024
    digest = sha256_of(exe_path)
    print('  体积    : %.2f MB' % size_mb)
    print('  sha256  : %s' % digest)
    print('  说明预览:')
    for line in build_release_body(version, versions).splitlines()[:6]:
        print('      %s' % line)

    if dry:
        print('\n[预演] --dry-run,未向 GitHub 发出任何请求。')
        return
    if not TOKEN:
        print('\n[失败] 未设置 GITHUB_TOKEN 环境变量。')
        print('       Windows: set GITHUB_TOKEN=ghp_xxx   然后重跑')
        sys.exit(1)

    existing = check_existing_release(tag)
    if existing:
        print(f'\n发现已有 release {tag},正在删除(连同 tag)...')
        delete_release(existing, tag)
        print('已删除旧 release')

    print(f'正在创建 release {tag}...')
    release = create_release(tag, version, build_release_body(version, versions))
    print(f'Release 创建成功: {release["html_url"]}')

    print('正在上传安装包(约 %.0f MB,视网络需 1~5 分钟)...' % size_mb)
    asset = upload_asset(release['upload_url'], exe_path)
    print(f'上传成功: {asset["browser_download_url"]}')
    print(f'\nRelease 地址: {release["html_url"]}')
    print('★ 在线更新现在可以检测到此版本 —— 终端下次轮询(最长 6 小时,或重启终端)即可看到升级按钮。')


if __name__ == '__main__':
    main()
