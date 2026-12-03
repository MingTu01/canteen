#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
终端性能埋点解析器(启动期 [Perf] + 运行期 [Perf-RT])

用途:
  解析 canteen-terminal 的 terminal.log,按埋点类型输出两类报告。

  A. 启动期埋点([Perf],默认模式)
     按启动轮次汇总,支持多个日志文件(V1 旧版 / V2 新版)横向对比。

     埋点含义(按启动顺序):
       process_start     进程启动(基准 0ms)
       config_ready      配置加载完成
       server_listening  本地 HTTP 服务开始监听  <- V2 的内存缓存预加载在这里
       window_created    主窗口创建完成
       page_loaded       首屏加载完成            <- 用户真正看到界面的时刻

     关键指标:冷启动到首屏 = page_loaded 的 total。

  B. 运行期埋点([Perf-RT],--runtime)
     前端 utils/runtimePerf.ts 每 60 秒上报一行,由 bridge.py 打进同一份日志。
     用途是回答启动报告**答不了**的问题:终端开机跑了几小时/几天之后,
     堆内存有没有一直涨、DOM 节点有没有一直涨、定时器有没有越挂越多、
     滚动/切页/刷卡到底慢在哪。低配目标机上这几项才是真正的现场体感。

     字段:
       uptime   开机运行了多久(秒)
       route    采样时所在页面
       heap     JS 堆占用(MB)—— 单调上涨即泄漏嫌疑
       dom      DOM 节点总数    —— 单调上涨即列表/缓存无限累积
       iv       存活 setInterval 个数;iv_detail 是周期分布(如 1000x2,5000x1)
       longtask 本窗口内 >50ms 的主线程长任务个数;lt_worst/lt_sum 为其峰值与合计
       nav_*    路由切换耗时(n=样本数, p50/p95/max);nav_top 为最慢路由
       swipe_*  刷卡耗时(次数/均值/峰值/失败数)
       frame_*  逐帧采样(默认关闭,需 localStorage.perf_frame_probe='1')

用法:
  python perf_report.py v1.log                    # 单文件:看每轮启动明细
  python perf_report.py v1.log v2.log             # 两文件:启动对比
  python perf_report.py v1.log v2.log --csv out.csv
  python perf_report.py v1.log v2.log --last 3    # 只取最后 3 轮(推荐,首轮含冷 IO)
  python perf_report.py terminal.log --runtime    # 运行期报告(7x24 长稳)
  python perf_report.py a.log b.log --runtime     # 运行期:多个日志并排看趋势

注意:
  日志文件默认在 %LOCALAPPDATA%\\CanteenTerminal\\terminal.log
  运行期报告必须在**目标机(低配机)**上采集才有意义;
  开发机(SSD + 高配 CPU)的数字无法代表现场。
"""
import argparse
import csv
import re
import statistics
import sys
from collections import OrderedDict

# [Perf]     1234ms (+ 567ms)  page_loaded
# 数值允许负号:正常情况下不会出现(时间单调),但日志被截断或时钟异常时
# 至少能解析出来,而不是整行被静默丢弃。
PERF_RE = re.compile(
    r'\[Perf\]\s+(-?\d+)ms\s+\(\+?\s*(-?\d+)ms\)\s+(\S+)',
    re.IGNORECASE,
)

# [Perf-RT] uptime=60s route=/order/select heap=42.1MB dom=19320 iv=11 ...
RT_RE = re.compile(r'\[Perf-RT\]\s+(.+)$', re.IGNORECASE)

# 埋点显示顺序
ORDER = ['process_start', 'config_ready', 'server_listening',
         'window_created', 'page_loaded']

# 运行期表格列(顺序即显示顺序)
RT_COLUMNS = [
    ('uptime', '运行'),
    ('route', '页面'),
    ('heap', 'JS堆'),
    ('dom', 'DOM节点'),
    ('iv', '定时器'),
    ('longtask', '长任务'),
    ('lt_worst', '长任务峰'),
    ('nav_p95', '切页P95'),
    ('nav_max', '切页峰'),
    ('swipe_avg', '刷卡均'),
    ('swipe_max', '刷卡峰'),
    ('js_err', 'JS错'),
]

# 判定"长稳是否退化"时关注的指标(单调增长即有问题)
RT_TREND_KEYS = ['heap', 'dom', 'iv']



def parse_file(path):
    """解析单个日志文件,返回轮次列表。

    每轮是一个 OrderedDict: {埋点名: (total_ms, delta_ms)}
    以 process_start 作为新一轮的开始。
    """
    rounds = []
    cur = None
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            lines = f.readlines()
    except IOError as e:
        print('无法读取 %s: %s' % (path, e), file=sys.stderr)
        return rounds

    for ln in lines:
        m = PERF_RE.search(ln)
        if not m:
            continue
        total, delta, name = int(m.group(1)), int(m.group(2)), m.group(3)
        if name == 'process_start':
            if cur:
                rounds.append(cur)
            cur = OrderedDict()
        if cur is None:          # 日志被截断,第一个埋点不是 process_start
            cur = OrderedDict()
        cur[name] = (total, delta)
    if cur:
        rounds.append(cur)
    return rounds


def parse_rt_file(path):
    """解析运行期 [Perf-RT] 埋点,返回样本列表;每个样本是 {key: '值字符串'}。"""
    samples = []
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            for ln in f:
                m = RT_RE.search(ln)
                if not m:
                    continue
                kv = {}
                for tok in m.group(1).split():
                    if '=' in tok:
                        k, v = tok.split('=', 1)
                        kv[k] = v
                if kv:
                    samples.append(kv)
    except IOError as e:
        print('无法读取 %s: %s' % (path, e), file=sys.stderr)
    return samples


def _num(v):
    """把 '42.1MB' / '1240ms' / '11' 统一取成 float;取不到返回 None。"""
    if v is None:
        return None
    m = re.match(r'^-?\d+(?:\.\d+)?', v)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def runtime_report(data, last=None):
    """打印运行期报告。返回 True 表示至少有一个文件有数据。"""
    has_any = False
    for p, samples in data.items():
        if last:
            samples = samples[-last:]
        if not samples:
            print('\n%s:未找到 [Perf-RT] 运行期埋点' % _short(p), file=sys.stderr)
            print('  (需要 V3.0.0 及以上终端:前端 utils/runtimePerf.ts 每 60 秒上报一行)',
                  file=sys.stderr)
            continue
        has_any = True
        print('\n' + '=' * 104)
        print('运行期采样: %s   (共 %d 个样本)' % (p, len(samples)))
        print('=' * 104)

        def w(key):
            """列宽:route 最长(如 /order/select),其余 12。"""
            return 20 if key == 'route' else 12

        head = '%-9s' % RT_COLUMNS[0][1]
        for key, label in RT_COLUMNS[1:]:
            head += ('%-' + str(w(key)) + 's') % label
        print(head)
        print('-' * 104)
        for s in samples:
            row = '%-9s' % s.get('uptime', '-')
            for key, _label in RT_COLUMNS[1:]:
                row += ('%-' + str(w(key)) + 's') % s.get(key, '-')
            print(row)

        print('-' * 104)
        print('长稳趋势(首样本 -> 末样本),这三项单调上涨即泄漏/无限累积嫌疑:')
        for key in RT_TREND_KEYS:
            label = dict(RT_COLUMNS).get(key, key)
            first, lastv = _num(samples[0].get(key)), _num(samples[-1].get(key))
            if first is None or lastv is None:
                print('  %-10s -' % label)
                continue
            delta = lastv - first
            pct = (delta / first * 100) if first else 0.0
            flag = ''
            if first > 0 and pct > 20:
                flag = '   <== 明显增长,需排查'
            print('  %-10s %10.1f -> %-10.1f  (%+.1f%%)%s'
                  % (label, first, lastv, pct, flag))

        print('全程峰值:')
        for key in ['longtask', 'lt_worst', 'nav_p95', 'nav_max',
                    'swipe_avg', 'swipe_max', 'js_err']:
            label = dict(RT_COLUMNS).get(key, key)
            vals = [v for v in (_num(s.get(key)) for s in samples) if v is not None]
            print('  %-10s %s' % (label, ('%g' % max(vals)) if vals else '-'))
    return has_any


def summary(rounds, last=None):
    """对多轮取每个埋点 total 的中位数,返回 {name: median_ms}。"""
    if last:
        rounds = rounds[-last:]
    out = OrderedDict()
    for name in ORDER:
        vals = [r[name][0] for r in rounds if name in r]
        if vals:
            # 偶数个样本时 median 会取平均产生 .5,毫秒级取整更干净
            out[name] = int(round(statistics.median(vals)))
    return out


def fmt_ms(v):
    return '%8d ms' % v


def main():
    ap = argparse.ArgumentParser(
        description='终端性能埋点解析(启动期 [Perf] 对比 / 运行期 [Perf-RT] 长稳)')
    ap.add_argument('logs', nargs='+', help='terminal.log 路径(可多个,按从旧到新排列)')
    ap.add_argument('--csv', help='导出 CSV(仅启动期模式)')
    ap.add_argument('--last', type=int, help='只统计最后 N 个样本(启动轮次 / 运行期分钟数)')
    ap.add_argument('--detail', action='store_true', help='打印每一轮的明细(仅启动期模式)')
    ap.add_argument('--runtime', action='store_true',
                    help='运行期模式:解析 [Perf-RT],输出长稳趋势与切页/刷卡耗时')
    args = ap.parse_args()

    # ---- 运行期模式:与启动期是两套完全不同的口径,直接分流 ----
    if args.runtime:
        rt_data = OrderedDict()
        for p in args.logs:
            rt_data[p] = parse_rt_file(p)
        ok = runtime_report(rt_data, args.last)
        return 0 if ok else 1

    data = OrderedDict()
    for p in args.logs:
        rounds = parse_file(p)
        if not rounds:
            print('警告: %s 中没有找到 [Perf] 埋点' % p, file=sys.stderr)
        data[p] = rounds

    if args.detail:
        for p, rounds in data.items():
            print('\n' + '=' * 68)
            print('文件: %s  (共 %d 轮启动)' % (p, len(rounds)))
            print('=' * 68)
            for i, r in enumerate(rounds, 1):
                print('\n  第 %d 轮:' % i)
                for name in ORDER:
                    if name in r:
                        t, d = r[name]
                        print('    %-18s 累计 %s   本段 %s'
                              % (name, fmt_ms(t), fmt_ms(d)))

    # ---- 汇总对比 ----
    names = set()
    sums = OrderedDict()
    for p, rounds in data.items():
        s = summary(rounds, args.last)
        sums[p] = s
        names.update(s.keys())
    cols = [n for n in ORDER if n in names]

    if not cols:
        print('\n没有可汇总的数据。', file=sys.stderr)
        return 1

    print('\n' + '=' * 72)
    print('启动耗时对比(中位数, 单位 ms)')
    if args.last:
        print('统计范围: 每个文件最后 %d 轮启动' % args.last)
    print('=' * 72)

    head = '%-20s' % '埋点'
    for p in sums:
        head += '%16s' % _short(p)
    print(head)
    print('-' * 72)

    for name in cols:
        row = '%-20s' % name
        for p, s in sums.items():
            row += '%16s' % (fmt_ms(s[name]) if name in s else '—')
        print(row)

    # ---- 提升幅度 ----
    if len(sums) >= 2:
        base_p = list(sums.keys())[0]
        last_p = list(sums.keys())[-1]
        base, last = sums[base_p], sums[last_p]
        print('-' * 72)
        print('提升幅度 (%s -> %s):' % (_short(base_p), _short(last_p)))
        for name in cols:
            # process_start 是计时基准点(理论恒为 0),不参与对比
            if name == 'process_start':
                continue
            if name in base and name in last and base[name] > 0:
                old, new = base[name], last[name]
                pct = (old - new) / old * 100
                tag = '快 %.1f%%' % pct if pct >= 0 else '慢 %.1f%%' % -pct
                print('  %-18s %8d -> %-8d  %s' % (name, old, new, tag))

        if 'page_loaded' in base and 'page_loaded' in last and base['page_loaded'] > 0:
            old, new = base['page_loaded'], last['page_loaded']
            print('\n  >> 冷启动到首屏: %.2fs -> %.2fs (节省 %.2fs, 提升 %.1f%%)'
                  % (old / 1000, new / 1000, (old - new) / 1000,
                     (old - new) / old * 100))

    # ---- CSV ----
    if args.csv:
        with open(args.csv, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(['file'] + cols)
            for p, s in sums.items():
                w.writerow([p] + [s.get(c, '') for c in cols])
        print('\nCSV 已导出: %s' % args.csv)

    return 0


def _short(p):
    """把路径缩短成文件名,便于表格显示。"""
    return p.replace('\\', '/').split('/')[-1][:15]


if __name__ == '__main__':
    sys.exit(main())
