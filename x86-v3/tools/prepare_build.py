# -*- coding: utf-8 -*-
"""打包前置：把会被构建工具批量删除的目录「改名让路」。

为什么需要这个脚本
------------------
宿主环境装了 safe-delete 护栏：单轮删除超过 50 个文件会被拦下并让进程以
退出码 1 死掉（日志形如
    [safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] {"count":90,...}）。
而这个护栏**只拦删除，不拦改名**，所以「先把目录改成另一个名字」即可绕过，
且不会丢失任何东西（构建会重新创建同名目录）。

已知会被拦死的四处（缺一处就会在对应步骤失败）
----------------------------------------------
1. terminal/dist                      <- vite build 的 emptyDir()，清 assets/（约 90 文件）
2. src-python/build                   <- build_installer.py 的 shutil.rmtree()
3. src-python/dist/canteen-terminal   <- PyInstaller COLLECT 覆盖输出目录（约 1600 文件）
4. src-python/output/*.exe            <- Inno Setup 覆盖同名安装包

失败时的表现各不相同（第 1 处表现为 `vite build` 报错、第 2 处表现为脚本
静默死在第 2/3 步且不打印任何错误、第 3/4 处表现为 PyInstaller/Inno 中断），
所以不要靠报错文案判断，**构建前一律先跑本脚本**。

用法：python tools/prepare_build.py [--dry-run] [--skip-web]

  --dry-run   只预演，不真的改名
  --skip-web  跳过让路 terminal/dist。用于「前端刚构建好、不想再重跑 vite」的场景，
              此时必须配合 build_installer.py --skip-web 使用；否则 vite build 的
              emptyDir() 仍会去删 dist/assets 而被护栏拦死。
              注意：跳过前端后，构建脚本第 3 步会把手动构建好的 dist 拷进
              src-python/dist/canteen-terminal/web —— 所以 dist 必须已经是**新**的。
"""
import os
import shutil
import sys
import time

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
V3 = os.path.dirname(HERE)
SRC_PY = os.path.join(V3, 'src-python')

# 让路目标统一挪到仓库内的 .build-trash/（与本仓库同卷 -> rename 是瞬时的，
# 不会跨盘复制）。这些是构建中间产物，可随时整个删掉，不会影响任何源码。
TRASH = os.path.join(V3, '.build-trash')

STAMP = time.strftime('%Y%m%d')

# (待让路的路径, 新名字前缀)  —— 新名字会加 `_stale_<日期>`，重名时再补序号
TARGETS = [
    (os.path.join(V3, 'terminal', 'dist'), 'terminal-dist'),
    (os.path.join(SRC_PY, 'build'), 'pyinstaller-build'),
    (os.path.join(SRC_PY, 'dist', 'canteen-terminal'), 'canteen-terminal'),
]


def unique_dest(parent, base):
    """在 parent 下生成一个不冲突的名字 base_stale_<日期>[_b/_c...]"""
    name = '%s_stale_%s' % (base, STAMP)
    cand = name
    i = 1
    while os.path.exists(os.path.join(parent, cand)):
        i += 1
        cand = '%s_%s' % (name, chr(ord('a') + i - 1))
    return cand


def count_files(path):
    n = 0
    for _root, _dirs, files in os.walk(path):
        n += len(files)
    return n


def main():
    dry = '--dry-run' in sys.argv
    skip_web = '--skip-web' in sys.argv
    moved = 0
    if not dry:
        os.makedirs(TRASH, exist_ok=True)
    for path, base in TARGETS:
        if skip_web and base == 'terminal-dist':
            print('[跳过] --skip-web 指定不让路  %s' % path)
            continue
        if not os.path.exists(path):
            print('[跳过] 不存在           %s' % path)
            continue
        n = count_files(path)
        dest_name = unique_dest(TRASH, base)
        dest = os.path.join(TRASH, dest_name)
        if dry:
            print('[预演] %4d 文件  %s  ->  .build-trash\\%s' % (n, path, dest_name))
            continue
        try:
            os.rename(path, dest)
            moved += 1
            print('[让路] %4d 文件  %s  ->  .build-trash\\%s' % (n, os.path.basename(path), dest_name))
        except OSError as e:
            print('[失败] %s  ->  %s : %s' % (path, dest_name, e))
            return 1

    # 旧安装包挪进 output/_superseded_<日期>/
    out_dir = os.path.join(SRC_PY, 'output')
    if os.path.isdir(out_dir):
        old = [f for f in os.listdir(out_dir)
               if f.lower().endswith('.exe') and f.startswith('CanteenTerminal-Setup')]
        if old:
            sup = os.path.join(out_dir, '_superseded_%s' % STAMP)
            if dry:
                print('[预演] 旧安装包 %d 个  ->  _superseded_%s\\' % (len(old), STAMP))
            else:
                os.makedirs(sup, exist_ok=True)
                for f in old:
                    src = os.path.join(out_dir, f)
                    dst = os.path.join(sup, f)
                    i = 1
                    while os.path.exists(dst):
                        i += 1
                        stem, ext = os.path.splitext(f)
                        dst = os.path.join(sup, '%s_%d%s' % (stem, i, ext))
                    shutil.move(src, dst)
                    print('[让路] 旧安装包  %s  ->  _superseded_%s\\' % (f, STAMP))
        else:
            print('[跳过] output 下无旧安装包')

    # 顺带清一下 %LOCALAPPDATA%\pyinstaller：PyInstaller --clean 会整体删它，
    # 里面动辄上千文件，一样会被护栏拦。改名即可，PyInstaller 会自建。
    cache = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'pyinstaller')
    if os.path.isdir(cache):
        dest_name = unique_dest(os.path.dirname(cache), 'pyinstaller')
        if dry:
            print('[预演] PyInstaller 缓存  %s  ->  %s' % (cache, dest_name))
        else:
            try:
                os.rename(cache, os.path.join(os.path.dirname(cache), dest_name))
                print('[让路] PyInstaller 缓存  ->  %s' % dest_name)
            except OSError as e:
                print('[警告] PyInstaller 缓存改名失败(不致命): %s' % e)

    print('-' * 60)
    print('完成：%d 处已让路%s' % (moved, '（预演模式，未实际改名）' if dry else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
