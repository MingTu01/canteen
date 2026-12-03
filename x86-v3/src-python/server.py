"""
本地 HTTP 服务器(V2 高性能版)。

双重功能:
1. serve Vue 前端的 dist 目录(静态文件)
2. 处理 /__api__/xxx 端点(前端 → Python 的 API 调用)

绑定到 127.0.0.1 的固定端口(15118),保证 origin 稳定。

=============================================================================
V2 架构级优化(针对低配设备:双核 CPU / 2-4GB 内存 / 机械硬盘)
=============================================================================
V1 的三大性能问题及本版解法:

问题1  每请求一 TCP 连接(HTTP/1.0)
        SimpleHTTPRequestHandler 默认 protocol_version='HTTP/1.0',
        前端 237 个资源 = 237 次三次握手 + 237 次 close + 237 次线程创建。
解法    protocol_version='HTTP/1.1' + 显式 Content-Length ⇒ 长连接复用,
        237 个请求压缩到 Chromium 默认的 6 条连接上。

问题2  每请求一次磁盘 IO(机械盘随机寻道 ~10ms)
        _serve_file 还会触发 super().do_GET() 的二次 stat/open,双重 IO。
解法    启动时一次性把 dist 全量顺序读入内存(StaticFileCache),
        之后所有静态请求命中内存,磁盘 IO 归零。
        顺序读比随机读快 1-2 个数量级,这是机械盘上最大的单项收益。

问题3  无缓存协商 + 每请求一线程
        没有 ETag/Cache-Control,Chromium 每次都要重新验证和传输。
解法    ETag + If-None-Match ⇒ 304;带 hash 的 assets 发 immutable;
        固定大小线程池替代无限创建线程,避免 237 线程抢占 GIL。

综合预期:冷启动 15-40s → 3-8s(机械盘),热启动 → 1-3s。
=============================================================================
"""
import http.server
import socketserver
import os
import threading
import json
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

# ---------------------------------------------------------------------------
# 0. 缓存策略常量
# ---------------------------------------------------------------------------

#: 内存缓存总量上限(字节)。超出则整体退化为磁盘读取,防止低配机内存吃紧。
#: dist 通常 5-20MB,64MB 上限留足余量。
MAX_CACHE_TOTAL = 64 * 1024 * 1024

#: 单文件缓存上限。超过此值的大文件不进内存,直接流式读盘。
MAX_CACHE_FILE = 4 * 1024 * 1024

#: 需要 gzip 预压缩的文本类型(若同级存在 .gz 则优先发送)
COMPRESSIBLE_EXTS = frozenset({
    '.html', '.js', '.css', '.json', '.svg', '.xml', '.txt', '.map',
})

#: Vite 带内容 hash 的产物目录,可安全设为 immutable
IMMUTABLE_DIRS = ('assets/',)


def find_web_dist():
    """查找 Vue 前端 dist 目录。

    优先级:
    1. PyInstaller 临时目录(web 目录打包进 EXE)
    2. EXE 同目录的 web 目录
    3. 开发模式:terminal/dist
    """
    from config import get_meipass, get_exe_dir

    candidates = [
        os.path.join(get_meipass(), 'web'),
        os.path.join(get_exe_dir(), 'web'),
        os.path.join(get_exe_dir(), '..', 'terminal', 'dist'),
    ]

    for path in candidates:
        abs_path = os.path.abspath(path)
        if os.path.isdir(abs_path) and os.path.exists(os.path.join(abs_path, 'index.html')):
            return abs_path
    return None


# ---------------------------------------------------------------------------
# 1. 静态文件内存缓存
# ---------------------------------------------------------------------------

class StaticFileCache:
    """把 dist 目录全量预读到内存,消灭运行期的磁盘随机 IO。

    设计要点:
    - 启动时**顺序**扫描一遍目录(机械盘顺序读 ~80MB/s,随机读仅 ~1MB/s)
    - 条目含 etag(mtime+size),支持 If-None-Match ⇒ 304
    - 总量/单文件双上限保护,超限自动关闭缓存,低配机不会因此 OOM
    - 线程安全:构建期写、运行期只读,无需加锁
    """

    def __init__(self, web_dir, max_total=MAX_CACHE_TOTAL, max_file=MAX_CACHE_FILE):
        self.web_dir = os.path.abspath(web_dir)
        self.enabled = False
        self.entries = {}   # rel_path(unix风格) -> dict
        self.total_bytes = 0
        self.skipped = 0
        self._build(max_total, max_file)

    # -- 构建 ---------------------------------------------------------------

    def _build(self, max_total, max_file):
        t0 = time.perf_counter()
        dirs = ['']
        while dirs:
            rel = dirs.pop()
            abs_dir = os.path.join(self.web_dir, rel) if rel else self.web_dir
            try:
                names = os.listdir(abs_dir)
            except OSError:
                continue
            for name in names:
                rel_path = (rel + '/' + name) if rel else name
                abs_path = os.path.join(abs_dir, name)
                if os.path.isdir(abs_path):
                    dirs.append(rel_path)
                    continue
                if not os.path.isfile(abs_path):
                    continue

                try:
                    st = os.stat(abs_path)
                except OSError:
                    continue

                # 超上限的单文件不缓存(但仍登记,走磁盘读取)
                if st.st_size > max_file:
                    self.skipped += 1
                    continue
                if self.total_bytes + st.st_size > max_total:
                    self.skipped += 1
                    continue

                try:
                    with open(abs_path, 'rb') as f:
                        data = f.read()
                except OSError:
                    continue

                etag = '"%x-%x"' % (int(st.st_mtime), st.st_size)
                entry = {
                    'data': data,
                    'etag': etag,
                    'mtime': st.st_mtime,
                    'size': st.st_size,
                    'gzip': None,
                }

                # 可选的 gzip 预压缩产物
                if os.path.splitext(abs_path)[1].lower() in COMPRESSIBLE_EXTS:
                    gz_path = abs_path + '.gz'
                    try:
                        if os.path.isfile(gz_path):
                            with open(gz_path, 'rb') as gf:
                                entry['gzip'] = gf.read()
                    except OSError:
                        pass

                self.entries[rel_path] = entry
                self.total_bytes += st.st_size

        self.enabled = True
        cost_ms = (time.perf_counter() - t0) * 1000
        print(f'[Server] 静态资源已预载入内存: {len(self.entries)} 个文件, '
              f'{self.total_bytes / 1024 / 1024:.1f} MB, 耗时 {cost_ms:.0f} ms'
              + (f'(跳过 {self.skipped} 个)' if self.skipped else ''), flush=True)

    # -- 查询 ---------------------------------------------------------------

    def get(self, rel_path):
        """取缓存条目,未命中返回 None。"""
        if not self.enabled:
            return None
        return self.entries.get(rel_path.replace('\\', '/'))

    @staticmethod
    def cache_control(rel_path):
        """按路径决定 Cache-Control 策略。

        - index.html:no-cache(每次验证,靠 ETag 拿 304,保证发版即时生效)
        - assets/*(Vite 带 hash):immutable,一年
        - 其他:5 分钟
        """
        p = rel_path.replace('\\', '/')
        if p == 'index.html' or p.endswith('/index.html'):
            return 'no-cache'
        for d in IMMUTABLE_DIRS:
            if p.startswith(d):
                return 'public, max-age=31536000, immutable'
        return 'public, max-age=300'


# ---------------------------------------------------------------------------
# 2. HTTP Handler
# ---------------------------------------------------------------------------

class ApiAwareHandler(http.server.SimpleHTTPRequestHandler):
    """处理静态文件 + API 请求的 HTTP handler(V2:HTTP/1.1 + 内存缓存)。"""

    # ===== V2 关键改动:启用 HTTP/1.1 长连接 =====
    # 必须保证所有响应都带 Content-Length(或 chunked),否则客户端无法判定边界。
    # 本文件所有响应路径(_send_json / _serve_bytes / _send_304)均显式设置。
    protocol_version = 'HTTP/1.1'

    # 由 start_server 注入
    web_dir = '.'
    bridge = None
    static_cache = None

    # 只读端点(允许 GET)
    #
    # ★★ 2026-09-26 现场事故(在线升级按钮永不出现):
    #   前端 useUpdater 用 **GET** /__api__/update_status 轮询升级状态,
    #   但本白名单漏了 'update_status' —— 于是每次轮询都被 do_GET 以 405
    #   "GET 不支持此端点" 拒绝,前端 refresh() 拿到失败后静默 return,
    #   state 永远停在初始值 'unsupported',左下角按钮**永不出现**。
    #   而 Python 侧 update_service 一切正常(日志显示已下载完成、state=ready),
    #   故障完全静默 —— 排查成本极高。
    #
    #   教训:**新增 API 端点时,凡是"查询类、无副作用"的都要在这里登记**,
    #   否则 bridge.handle_api 里写了分支也永远收不到请求。
    #   (对照:update_install 是状态变更,故意不在此列,走 POST。)
    READ_ONLY_METHODS = frozenset({
        'server_url', 'config', 'token_load',
        # 在线升级状态查询(前端 5s/30s 轮询,只读)
        'update_status',
    })

    def log_message(self, format, *args):
        pass  # 静默,不打印访问日志

    # -- 安全 ---------------------------------------------------------------

    def _check_origin(self, method):
        """校验请求来源,防止本地 API 被恶意网页 CSRF。

        以请求头 Host 为准构造唯一允许的 origin(http://{host},
        如 http://127.0.0.1:15118),规则:
        1. Origin 存在时必须精确等于 http://{host}
        2. Referer 存在时必须等于 http://{host} 或以 http://{host}/ 开头
        3. 状态变更类方法(不在 READ_ONLY_METHODS,如 set_config/quit/
           restart_card_reader)要求 Origin/Referer 至少提供其一,
           两者都缺失直接拒绝(防跨站裸 POST/表单提交);
           GET 只读方法(server_url/config)两者都缺失时放行,
           但只要提供了就必须精确匹配
        """
        host = self.headers.get('Host', '')
        if not host:
            return False
        allowed_origin = 'http://' + host
        origin = self.headers.get('Origin', '')
        referer = self.headers.get('Referer', '')
        if origin and origin != allowed_origin:
            return False
        if referer and referer != allowed_origin and not referer.startswith(allowed_origin + '/'):
            return False
        if method not in self.READ_ONLY_METHODS and not origin and not referer:
            return False
        return True

    def _safe_join(self, rel_path):
        """把 URL 路径安全映射到磁盘路径,防目录穿越。

        返回 (abs_path, rel_path_for_cache);不合法返回 (None, None)。
        """
        rel = rel_path
        if rel.startswith('/'):
            rel = rel[1:]
        rel = urllib.parse.unquote(rel)
        if rel == '':
            rel = 'index.html'

        file_path = os.path.normpath(os.path.join(self.web_dir, rel))
        web_dir_abs = os.path.abspath(self.web_dir)
        try:
            if os.path.commonpath([file_path, web_dir_abs]) != web_dir_abs:
                return None, None
        except ValueError:
            # Windows 跨盘符时 commonpath 会抛 ValueError
            return None, None
        return file_path, rel.replace('\\', '/')

    # -- 路由 ---------------------------------------------------------------

    def do_GET(self):
        """处理 GET 请求:只读 API 端点或静态文件。"""
        parsed = urllib.parse.urlparse(self.path)

        # API 端点:GET 仅允许只读方法
        if parsed.path.startswith('/__api__/'):
            method = parsed.path[len('/__api__/'):]
            if method not in self.READ_ONLY_METHODS:
                self._send_json(405, {'ok': False, 'error': 'GET 不支持此端点,请使用 POST'})
                return
            if not self._check_origin(method):
                self._send_json(403, {'ok': False, 'error': '跨站请求被拒绝'})
                return
            self._handle_api(method)
            return

        # 静态文件:Vue SPA 路由回退到 index.html
        self._serve_static(parsed.path)

    def do_HEAD(self):
        """HEAD 请求:仅返回头(HTTP/1.1 下客户端可能用它探测)。"""
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith('/__api__/'):
            self._send_json(405, {'ok': False, 'error': 'HEAD 不支持 API 端点'})
            return
        self._serve_static(parsed.path, body_only=False)

    def do_POST(self):
        """处理 POST 请求:API 端点(状态变更操作)。"""
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path.startswith('/__api__/'):
            method = parsed.path[len('/__api__/'):]
            if not self._check_origin(method):
                self._send_json(403, {'ok': False, 'error': '跨站请求被拒绝'})
                return
            self._handle_api(method)
        else:
            self._send_json(404, {'ok': False, 'error': 'Not Found'})

    # -- API ----------------------------------------------------------------

    def _handle_api(self, method):
        """调用 bridge 处理 API 请求。"""
        if not self.bridge:
            self._send_json(500, {'ok': False, 'error': 'Bridge 未初始化'})
            return

        # 读取请求体(POST 可能有 body)
        body = None
        content_length = int(self.headers.get('Content-Length', 0))
        if content_length > 0:
            try:
                raw = self.rfile.read(content_length)
                body = json.loads(raw)
            except Exception:
                body = None

        try:
            result = self.bridge.handle_api(method, body)
            self._send_json(200, result)
        except Exception as e:
            self._send_json(500, {'ok': False, 'error': str(e)})

    def _send_json(self, code, data):
        """发送 JSON 响应。"""
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        # 不设置 Access-Control-Allow-Origin,仅同源可访问(防止跨站 CSRF)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    # -- 静态文件 -------------------------------------------------------------

    def _serve_static(self, path, body_only=True):
        """serve 静态文件,SPA 路由回退到 index.html。

        V2:优先命中内存缓存,ETag 命中则回 304(体为空,极省)。
        """
        file_path, rel = self._safe_join(path)
        if file_path is None:
            self.send_error(403)
            return

        cache = self.static_cache
        entry = cache.get(rel) if cache else None

        # 缓存未命中 → 回退磁盘,并做 SPA 回退
        if entry is None:
            if os.path.isfile(file_path):
                self._serve_disk(file_path, rel, body_only=body_only)
                return
            index_path = os.path.join(self.web_dir, 'index.html')
            if os.path.isfile(index_path):
                idx_entry = cache.get('index.html') if cache else None
                if idx_entry is not None:
                    self._send_entry(idx_entry, 'index.html', body_only=body_only)
                else:
                    self._serve_disk(index_path, 'index.html', body_only=body_only)
                return
            self.send_error(404)
            return

        self._send_entry(entry, rel, body_only=body_only)

    def _send_entry(self, entry, rel, body_only=True):
        """从内存缓存条目发送响应(含 gzip / 304 协商)。"""
        # ETag 协商
        inm = self.headers.get('If-None-Match', '')
        if inm and inm == entry['etag']:
            self._send_304(entry, rel)
            return

        data = entry['data']
        encoding = None
        if entry['gzip'] and 'gzip' in self.headers.get('Accept-Encoding', ''):
            data = entry['gzip']
            encoding = 'gzip'

        self._send_bytes(200, data, rel, encoding, entry['etag'], body_only=body_only)

    def _serve_disk(self, file_path, rel, body_only=True):
        """磁盘读取回退路径(大文件或缓存被禁用时)。"""
        try:
            st = os.stat(file_path)
            etag = '"%x-%x"' % (int(st.st_mtime), st.st_size)
            inm = self.headers.get('If-None-Match', '')
            if inm and inm == etag:
                self._send_304({'etag': etag}, rel)
                return

            with open(file_path, 'rb') as f:
                content = f.read()

            # 有预压缩产物且客户端支持则发 gzip
            encoding = None
            if os.path.splitext(file_path)[1].lower() in COMPRESSIBLE_EXTS:
                gz_path = file_path + '.gz'
                if os.path.isfile(gz_path) and 'gzip' in self.headers.get('Accept-Encoding', ''):
                    try:
                        with open(gz_path, 'rb') as gf:
                            content = gf.read()
                        encoding = 'gzip'
                    except OSError:
                        pass

            self._send_bytes(200, content, rel, encoding, etag, body_only=body_only)
        except OSError:
            self.send_error(404)

    def _send_bytes(self, code, content, rel, encoding, etag, body_only=True):
        """统一的响应发送:显式 Content-Length,保证 HTTP/1.1 长连接可用。"""
        self.send_response(code)
        self.send_header('Content-Type', _guess_type(rel))
        self.send_header('Content-Length', str(len(content)))
        self.send_header('ETag', etag)
        self.send_header('Cache-Control', StaticFileCache.cache_control(rel))
        if encoding:
            self.send_header('Content-Encoding', encoding)
            self.send_header('Vary', 'Accept-Encoding')
        self.end_headers()
        if body_only and self.command != 'HEAD':
            self.wfile.write(content)

    def _send_304(self, entry, rel):
        """304 Not Modified:无响应体,Chromium 直接用缓存。"""
        self.send_response(304)
        self.send_header('ETag', entry['etag'])
        self.send_header('Cache-Control', StaticFileCache.cache_control(rel))
        self.send_header('Content-Length', '0')
        self.end_headers()

    # -- 兼容 SimpleHTTPRequestHandler 的路径转换 ------------------------------

    def translate_path(self, path):
        """重写 SimpleHTTPRequestHandler 的路径转换,使用 web_dir。"""
        if path.startswith('/'):
            path = path[1:]
        return os.path.join(self.web_dir, urllib.parse.unquote(path))


def _guess_type(rel_path):
    """根据扩展名返回 Content-Type。"""
    ext = os.path.splitext(rel_path)[1].lower()
    types = {
        '.html': 'text/html; charset=utf-8',
        '.js': 'application/javascript; charset=utf-8',
        '.mjs': 'application/javascript; charset=utf-8',
        '.css': 'text/css; charset=utf-8',
        '.json': 'application/json; charset=utf-8',
        '.png': 'image/png',
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.gif': 'image/gif',
        '.svg': 'image/svg+xml',
        '.ico': 'image/x-icon',
        '.woff': 'font/woff',
        '.woff2': 'font/woff2',
        '.ttf': 'font/ttf',
        '.map': 'application/json; charset=utf-8',
    }
    return types.get(ext, 'application/octet-stream')


# ---------------------------------------------------------------------------
# 3. 服务器:固定线程池(替代每请求一线程)
# ---------------------------------------------------------------------------

class PooledHTTPServer(socketserver.ThreadingTCPServer):
    """使用固定大小线程池的 HTTP 服务器。

    V1 用 ThreadingTCPServer,每个请求创建一个新线程。启动时 237 个并发请求
    = 237 次线程创建(~0.1-0.5ms/个)+ 237 个线程争抢 GIL,在双核低频 CPU 上
    是可观的额外开销。

    V2 改为固定 8 个工作线程:配合 HTTP/1.1 长连接,6 条连接复用 8 个线程即可
    跑完 237 个请求,线程数恒定,无创建/销毁抖动。
    """

    allow_reuse_address = True
    daemon_threads = True
    max_workers = 8

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pool = ThreadPoolExecutor(
            max_workers=self.max_workers, thread_name_prefix='http'
        )
        self._shutdown = False

    def process_request(self, request, client_address):
        """把请求提交到线程池,而不是新建线程。"""
        if self._shutdown:
            return
        try:
            self._pool.submit(self._safe_process, request, client_address)
        except RuntimeError:
            # 服务器已关闭,线程池不可提交
            self.close_request(request)

    def _safe_process(self, request, client_address):
        """包装 process_request_thread,吞掉异常避免工作线程被打断。"""
        try:
            self.process_request_thread(request, client_address)
        except Exception:
            self.handle_error(request, client_address)
            self.close_request(request)

    def server_close(self):
        """关闭时同时回收线程池。"""
        self._shutdown = True
        try:
            self._pool.shutdown(wait=False)
        except Exception:
            pass
        super().server_close()


def start_server(directory, bridge, port=0):
    """启动本地 HTTP 服务器。

    Args:
        directory: Vue dist 目录
        bridge: ShellBridge 实例
        port: 端口号,0 表示使用固定默认端口 15118

    Returns:
        (server, url): 服务器实例和访问 URL
    """
    # 1) 预载入静态资源到内存(消灭运行期磁盘 IO)
    try:
        static_cache = StaticFileCache(directory)
    except Exception as e:
        print(f'[Server] 静态资源预载入失败,回退磁盘读取: {e}', flush=True)
        static_cache = None

    # 2) 创建 handler 类,注入 web_dir / bridge / 缓存
    class Handler(ApiAwareHandler):
        pass
    Handler.web_dir = directory
    Handler.bridge = bridge
    Handler.static_cache = static_cache

    # 3) 固定端口 15118:保证 origin(http://127.0.0.1:15118)绝对稳定,
    #    否则 localStorage/IndexedDB 会因端口变化而丢失(绑定配置、菜品/头像缓存全部失效)。
    #    15118 选址依据:避开 Windows 动态端口保留段(常见 1024-50000 内随机段,
    #    Docker Desktop/WSL2/Hyper-V 会动态保留大段端口),选择 49152+ 高位冷门端口;
    #    单实例 Mutex 已保证不会有两个终端进程,15118 不应该被占;
    #    若被占(异常残留),直接报错让用户处理,不换端口(换端口会导致缓存全丢)。
    candidates = [port] if port != 0 else [15118]

    server = None
    actual_port = None
    last_error = None
    for p in candidates:
        try:
            server = PooledHTTPServer(('127.0.0.1', p), Handler)
            actual_port = p
            break
        except OSError as e:
            last_error = e
            continue

    if server is None:
        raise RuntimeError(
            f'无法绑定本地端口 {candidates}(可能已有终端实例在运行,'
            f'请通过任务管理器结束 canteen-terminal.exe 后重试):{last_error}'
        )

    url = f'http://127.0.0.1:{actual_port}'

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    print(f'[Server] 本地 HTTP 服务器已启动: {url} -> {directory} '
          f'(端口:{actual_port}, HTTP/1.1 keep-alive, 线程池:{PooledHTTPServer.max_workers})',
          flush=True)
    return server, url
