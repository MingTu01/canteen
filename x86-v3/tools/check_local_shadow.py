# -*- coding: utf-8 -*-
"""静态检查:函数内「局部名字被引用得比绑定更早」—— 即运行期必抛
`UnboundLocalError: local variable 'X' referenced before assignment` 的写法。

★ 为什么需要这个工具(2026-10-01 血案):
    V3.0.8 发布后终端**启动即崩**,现场 terminal.log:
        [FATAL] UnboundLocalError: local variable 'QApplication' referenced before assignment
        File "main.py", line 555, in _init_ui
    根因:`_init_ui` 函数体**末尾**(第 600 行)有一句多余的
    `from PyQt5.QtWidgets import QApplication`。Python 的规则是 ——
    函数内只要**任何位置**对该名字有绑定(赋值/import/for 目标/with as/except as),
    它在**整个函数体**内就都是局部变量。于是函数里**更早**的
    `QApplication.instance()` 直接炸。
    ⚠️ `python -m py_compile` **查不出来**(它能过编译,只在运行期炸),
       `import` 也查不出来(要真的执行到那一行),所以这次是**发布后才由用户发现**的。
    本工具把它变成构建期就能拦住的静态错误。

用法:
    python tools/check_local_shadow.py src-python/main.py src-python/updater.py ...
    # 有问题 -> 打印清单并 exit 1;没问题 -> exit 0

⚠️ 已知的"故意不报"(宁可漏报也不误报,否则会拦死正常代码):
    - 条件赋值导致的运行期未绑定(if 分支里才赋值),那是逻辑问题不是本次要抓的形态;
    - 推导式/生成器内部是独立作用域,整体跳过;
    - 嵌套函数、lambda、类体内部单独成域,不参与外层判断;
    - 模块级作用域不产生 UnboundLocalError,不检查。
"""
import ast
import os
import sys

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')


class _FunctionScope(ast.NodeVisitor):
    """收集**单个函数**体内的绑定与引用(不进入任何嵌套作用域)。"""

    def __init__(self, fn):
        self.bind = {}      # name -> 最早绑定行号
        self.load = {}      # name -> 最早引用行号
        self.declared_outer = set()   # global / nonlocal 声明的名字
        self.fn = fn
        # 形参在函数入口就已绑定,用函数定义行作为其绑定行(必然早于函数体)
        a = fn.args
        for arg in list(a.args) + list(a.kwonlyargs):
            self._add_bind(arg.arg, fn.lineno)
        if a.vararg:
            self._add_bind(a.vararg.arg, fn.lineno)
        if a.kwarg:
            self._add_bind(a.kwarg.arg, fn.lineno)

    def _add_bind(self, name, lineno):
        if name not in self.bind or lineno < self.bind[name]:
            self.bind[name] = lineno

    def _add_load(self, name, lineno):
        if name not in self.load or lineno < self.load[name]:
            self.load[name] = lineno

    # ---- 不进入的嵌套作用域 ----
    def visit_FunctionDef(self, node):
        pass

    def visit_AsyncFunctionDef(self, node):
        pass

    def visit_Lambda(self, node):
        pass

    def visit_ClassDef(self, node):
        pass

    def visit_ListComp(self, node):
        pass

    def visit_SetComp(self, node):
        pass

    def visit_DictComp(self, node):
        pass

    def visit_GeneratorExp(self, node):
        pass

    # ---- 绑定 ----
    def visit_Global(self, node):
        self.declared_outer.update(node.names)

    def visit_Nonlocal(self, node):
        self.declared_outer.update(node.names)

    def visit_Import(self, node):
        for alias in node.names:
            name = (alias.asname or alias.name).split('.')[0]
            self._add_bind(name, node.lineno)
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        for alias in node.names:
            if alias.name == '*':
                continue
            self._add_bind(alias.asname or alias.name, node.lineno)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node):
        if node.name:
            self._add_bind(node.name, node.lineno)
        self.generic_visit(node)

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Store):
            self._add_bind(node.id, node.lineno)
        elif isinstance(node.ctx, ast.Load):
            self._add_load(node.id, node.lineno)
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        # `x += 1` 既读又写:ast 里 target 是 Store ctx,不会走 Load 分支,
        # 但它确实**先读**x —— 手工补一条 load,避免漏报。
        if isinstance(node.target, ast.Name):
            self._add_load(node.target.id, node.lineno)
        self.generic_visit(node)

    # ---- 结果 ----
    def problems(self):
        out = []
        for name, bind_line in self.bind.items():
            if name in self.declared_outer:
                continue          # global/nonlocal:不是本函数的局部变量
            load_line = self.load.get(name)
            if load_line is not None and load_line < bind_line:
                out.append((name, load_line, bind_line))
        out.sort(key=lambda x: x[1])
        return out


def check_source(src, filename='<string>'):
    """返回 [(行号, 函数名, 变量名, 引用行, 绑定行, 函数起始行), ...]"""
    try:
        tree = ast.parse(src, filename=filename)
    except SyntaxError as e:
        return [('SYNTAX', str(e), '', 0, 0, 0)]
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scope = _FunctionScope(node)
            for stmt in node.body:
                scope.visit(stmt)
            for name, load_line, bind_line in scope.problems():
                found.append((load_line, node.name, name, load_line, bind_line,
                              node.lineno))
    found.sort(key=lambda x: x[0])
    return found


def check_file(path):
    with open(path, encoding='utf-8') as f:
        return check_source(f.read(), path)


def main(argv):
    targets = []
    for a in argv:
        if os.path.isdir(a):
            for root, _dirs, files in os.walk(a):
                for fn in files:
                    if fn.endswith('.py'):
                        targets.append(os.path.join(root, fn))
        else:
            targets.append(a)
    if not targets:
        print('用法: python tools/check_local_shadow.py <文件或目录> [...]')
        return 2

    bad = 0
    for path in sorted(targets):
        try:
            problems = check_file(path)
        except Exception as e:
            print('[跳过] %s 读取失败: %s' % (path, e))
            continue
        for item in problems:
            if item[0] == 'SYNTAX':
                print('[语法错误] %s: %s' % (path, item[1]))
                bad += 1
                continue
            load_line, fn_name, name, _l, bind_line, fn_line = item
            print('[名字先引用后绑定] %s' % path)
            print('    函数 %s()  起始第 %d 行' % (fn_name, fn_line))
            print('    第 %d 行 引用了局部变量 %r,但它直到第 %d 行才被绑定'
                  % (load_line, name, bind_line))
            print('    => 运行必抛 UnboundLocalError: local variable %r '
                  'referenced before assignment' % name)
            bad += 1

    print('-' * 64)
    if bad:
        print('检查 %d 个文件,发现 %d 处「先引用后绑定」—— 必须修掉再发布'
              % (len(targets), bad))
        return 1
    print('检查 %d 个文件,未发现「先引用后绑定」' % len(targets))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
