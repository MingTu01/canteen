# -*- coding: utf-8 -*-
"""检测 CSS 规则里「flex 容器 + gap」的无效组合。

运行期内核 = QtWebEngine 5.15.2 / Chrome 83，flex gap 自 Chrome 84 才支持，
因此 `display: flex` 与 `gap:` 写在同一规则块内 = 间距静默失效（实测间距 0）。

用法：python check-flex-gap.py [待扫描目录...]
默认扫描 terminal/src。

注意：.vue 只扫描 <style> 块，避免把模板里的 `{` 误判成 CSS 规则。
"""
import os
import re
import sys

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

STYLE_RE = re.compile(r'<style[^>]*>(.*?)</style>', re.S)
RULE_RE = re.compile(r'([^{}]+)\{([^{}]*)\}', re.S)

# 已知的存量白名单（selector 子串 -> 理由）。
# 这些是改成 Grid 成本高/收益低的旧代码，登记后不再重复报。
KNOWN = {}


def strip_comments(css):
    return re.sub(r'/\*.*?\*/', '', css, flags=re.S)


def css_blocks(path, text):
    """返回 [(起始行号, css 文本)]；.vue 取 <style>，其余整体当 CSS。"""
    if not path.endswith('.vue'):
        return [(1, text)]
    blocks = []
    for m in STYLE_RE.finditer(text):
        line = text[:m.start(1)].count('\n') + 1
        blocks.append((line, m.group(1)))
    return blocks


def scan_file(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return []

    hits = []
    for base_line, css in css_blocks(path, text):
        clean = strip_comments(css)
        for m in RULE_RE.finditer(clean):
            selector = ' '.join(m.group(1).split()).rstrip()
            body = m.group(2)
            if not selector or selector.startswith('@'):
                continue
            is_flex = re.search(r'display\s*:\s*(inline-)?flex\b', body)
            has_gap = re.search(r'(?<![\w-])gap\s*:', body) or \
                re.search(r'(row-gap|column-gap)\s*:', body)
            if is_flex and has_gap:
                line = base_line + clean[:m.start(1)].count('\n')
                if any(k in selector for k in KNOWN):
                    continue
                hits.append((line, selector))
    return hits


def main():
    roots = sys.argv[1:] or ['terminal/src']
    exts = ('.vue', '.css', '.scss', '.less')
    total = 0
    by_file = {}
    for root in roots:
        if os.path.isfile(root):
            files = [root]
        else:
            files = []
            for dirpath, _dirnames, filenames in os.walk(root):
                if 'node_modules' in dirpath or 'dist' in dirpath.split(os.sep):
                    continue
                for fn in filenames:
                    if fn.endswith(exts):
                        files.append(os.path.join(dirpath, fn))
        for fp in sorted(files):
            hits = scan_file(fp)
            if hits:
                by_file[os.path.relpath(fp)] = hits
                total += len(hits)

    for rel in sorted(by_file):
        print('%s  (%d 处)' % (rel, len(by_file[rel])))
        for line, sel in by_file[rel]:
            print('    L%-5d %s' % (line, sel[:100]))
    print('---')
    print('flex+gap 无效组合: %d 处 / %d 个文件' % (total, len(by_file)))


if __name__ == '__main__':
    main()
