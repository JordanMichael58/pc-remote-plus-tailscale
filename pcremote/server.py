"""The HTTP server: the dashboard on 127.0.0.1, the phone remote through the VPN only, the API and the screen frames."""
import json
import logging
import socketserver
import sys
import threading
from functools import partial
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import auth
from .api import BAD, ApiError

log = logging.getLogger(__name__)

MAX_BODY = 262144  # an agent's final message rides in its Stop hook
DRAIN = 1 << 20  # read (and drop) a too-big body up to this size, so the client sees 413 instead of a reset
REQUEST_TIMEOUT = 15  # seconds a connection may sit silent (also ends idle keep-alive connections)
MAX_CONNECTIONS, MAX_PER_IP = 64, 16  # at once; one more is closed at the door rather than given a thread
DENIED, MISSING, UNPAIRED = "No access", "Not found", "Pair this phone: scan the QR code on the PC"
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
COOKIE_ATTRS = "Path=/; HttpOnly; SameSite=Strict"
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon", ".svg": "image/svg+xml",
         ".txt": "text/plain; charset=utf-8"}
QUIET = ("/api/frame", "/api/state", "/api/pairing", "/api/mouse")  # polled or streamed all the time: no log line each

# path → (who, call). who: "private" = this PC or any phone through the VPN, "local" = this PC,
# "token" = this PC or a paired phone. Nothing else gets past the gate in do_GET/do_POST.
POSTS = {
    "/api/key": ("token", lambda a, b: a.key(b)),
    "/api/mouse": ("token", lambda a, b: a.mouse(b)),
    "/api/text": ("token", lambda a, b: a.text(b)),
    "/api/action": ("token", lambda a, b: a.action(b)),
    "/api/release": ("token", lambda a, b: a.release()),
    "/api/paste": ("token", lambda a, b: a.paste(b)),
    "/api/macro": ("token", lambda a, b: a.macro(b)),
    "/api/awake": ("token", lambda a, b: a.set_awake(b)),
    "/api/window": ("token", lambda a, b: a.window(b)),
    "/api/watch": ("token", lambda a, b: a.set_watch(b)),
    "/api/forget": ("local", lambda a, b: a.forget()),
    "/agent/event": ("local", lambda a, b: a.agent_event(b)),  # agents' hooks on this PC
    "/api/volume": ("token", lambda a, b: a.set_volume(b)),
    "/api/launch": ("token", lambda a, b: a.launch(b)),
    "/api/layouts": ("token", lambda a, b: a.layouts_save(b)),
    "/api/layouts/reset": ("token", lambda a, b: a.layouts_reset()),
}


def printable(s: str) -> str:
    """For the log: no terminal escape codes or other control characters from what a client sent."""
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in s)


def safe_join(root: Path, rel: str) -> Path | None:
    base = Path(root).resolve()
    rel = unquote(rel)
    if "\x00" in rel:
        return None
    p = (base / rel.lstrip("/\\")).resolve()
    return p if base in p.parents else None


class Handler(BaseHTTPRequestHandler):
    server_version = "PCRemote"
    sys_version = ""
    protocol_version = "HTTP/1.1"  # keep-alive: a frame or a mouse move no longer pays a new TCP connection
    disable_nagle_algorithm = True
    timeout = REQUEST_TIMEOUT

    def client_ip(self) -> str:
        return self.client_address[0]

    def log_message(self, fmt, *args):
        path = getattr(self, "path", "")  # unset when the request line itself was garbage (a TLS hello, say)
        if not path.startswith(QUIET):
            log.info("%s %s", self.client_ip(), printable(fmt % args))

    # --- who ---
    def _token(self):
        jar = cookies.SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except cookies.CookieError:
            return None
        m = jar.get(auth.COOKIE)
        return m.value if m else None

    def _allowed(self, who: str) -> bool:
        if who == "private" or auth.is_local(self.client_ip()):
            return True
        return who == "token" and self.server.api.pairing.valid(self._token())

    def _refuse(self, who: str) -> None:
        """401 = this phone isn't paired (the phone shows the pairing screen); 403 = never from here (it doesn't)."""
        if who == "token":
            return self._error(401, UNPAIRED)
        self._error(403, DENIED)

    # --- answers ---
    def _send(self, status: int, body: bytes, ctype: str, headers=()) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")  # no other site may embed a frame of the screen
        self.send_header("Referrer-Policy", "no-referrer")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data, headers=()) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", [("Cache-Control", "no-store"), *headers])

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": message})

    def _file(self, path: Path | None) -> None:
        if path is None or not path.is_file():
            return self._error(404, MISSING)
        ctype = TYPES.get(path.suffix.lower(), "application/octet-stream")
        self._send(200, path.read_bytes(), ctype, [("Cache-Control", "no-cache")])

    def _frame(self, jpeg: bytes | None, headers: dict) -> None:
        """200 with the picture, or 204 when it didn't change (the headers still carry the pointer)."""
        self._send(200 if jpeg is not None else 204, jpeg or b"", "image/jpeg",
                   [("Cache-Control", "no-store"), *headers.items()])

    def _guarded(self, fn) -> None:
        try:
            fn()
        except ConnectionError:  # the phone hung up mid-answer (a frame it no longer wants)
            self.close_connection = True
        except ApiError as e:
            self._error(e.status, e.message)
        except Exception:
            log.exception("request %s failed", self.path)
            self._error(500, "Something went wrong")

    # --- requests ---
    def _gate(self) -> bool:
        """The source-IP gate on every request: this PC (the dashboard) or a phone through Tailscale, else 403. Then
        pairing decides what a phone may do."""
        ip = self.client_ip()
        if (auth.is_local(ip) or self.server.api.network.allows(ip)) and auth.host_ok(self.headers.get("Host")):
            return True
        self._error(403, DENIED)
        return False

    def do_GET(self):
        if self.headers.get("Content-Length", "0") != "0":
            self.close_connection = True  # a GET body would be read as the next request on a kept-alive connection
        if not self._gate():
            return
        url = urlsplit(self.path)
        path, query, api, web = url.path, parse_qs(url.query), self.server.api, self.server.root / "web"
        routes = {
            "/": ("local", lambda: self._file(web / "dashboard.html")),
            "/remote": ("private", lambda: self._file(web / "remote.html")),
            "/health": ("private", lambda: self._send(200, b"ok", TYPES[".txt"])),
            "/api/pairing": ("local", lambda: self._json(200, api.pairing_info())),
            "/api/state": ("token", lambda: self._json(200, api.state())),
            "/api/frame": ("token", lambda: self._frame(*api.frame(query))),
            "/api/windows": ("token", lambda: self._json(200, api.windows())),
            "/api/volume": ("token", lambda: self._json(200, api.volume())),
            "/api/apps": ("token", lambda: self._json(200, api.apps(query))),
            "/api/layouts": ("token", lambda: self._json(200, api.layouts_get())),
        }
        if path in routes:
            who, fn = routes[path]
        elif path.startswith("/web/"):
            who, fn = "private", partial(self._file, safe_join(web, path[len("/web/"):]))
        else:
            return self._error(404, MISSING)
        if not self._allowed(who):
            return self._refuse(who)
        self._guarded(fn)

    def do_POST(self):
        # The body is read before any refusal (the gate too): Windows resets a socket closed with unread data, and
        # the client would see a broken connection instead of the 403.
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:
            self.close_connection = True
            return self._error(400, BAD)
        if n > MAX_BODY:
            if n <= DRAIN:
                self.rfile.read(n)
            self.close_connection = True
            return self._error(413, "Request too large")
        raw = self.rfile.read(n)
        if not self._gate():
            return
        path = urlsplit(self.path).path
        if path != "/api/pair" and path not in POSTS:
            return self._error(404, MISSING)
        origin = self.headers.get("Origin")
        # A hook script sends no Origin; a web page always does, and JSON from another site needs a CORS preflight
        # this server never grants, so a site in the browser can't post events.
        if not (origin is None and path == "/agent/event") and not auth.origin_ok(origin, self.headers.get("Host")):
            return self._error(403, DENIED)
        who = "private" if path == "/api/pair" else POSTS[path][0]
        if not self._allowed(who):
            return self._refuse(who)
        if self.headers.get_content_type() != "application/json":
            return self._error(415, "Send JSON")
        try:
            body = json.loads(raw)
        except ValueError:
            return self._error(400, BAD)
        self._guarded(partial(self._post, path, body))

    def _post(self, path: str, body) -> None:
        api = self.server.api
        if path == "/api/pair":
            token = api.pair(body)
            cookie = f"{auth.COOKIE}={token}; Max-Age={api.pairing.cookie_age}; {COOKIE_ATTRS}"
            return self._json(200, {"ok": True}, [("Set-Cookie", cookie)])
        out = POSTS[path][1](api, body)
        self._json(200, out if out is not None else {"ok": True})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"  # on Windows it would let a second copy share the port

    def __init__(self, *args, **kwargs):
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.per_ip: dict[str, int] = {}
        self.per_ip_lock = threading.Lock()
        super().__init__(*args, **kwargs)

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)  # skips HTTPServer's getfqdn(), which can stall on Windows
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        """A dropped connection (a phone switching apps or Wi-Fi) is normal, not a traceback on the console."""
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        log.exception("request from %s failed", client_address[0])

    def verify_request(self, request, client_address) -> bool:
        """The source-IP gate at the door, before any thread or read: a host from anywhere else is just closed."""
        ip = client_address[0]
        return auth.is_local(ip) or self.api.network.allows(ip)

    def process_request(self, request, client_address):
        ip = client_address[0]
        with self.per_ip_lock:
            ok = self.per_ip.get(ip, 0) < MAX_PER_IP and self.slots.acquire(blocking=False)
            if ok:
                self.per_ip[ip] = self.per_ip.get(ip, 0) + 1
        if not ok:  # full: closed at the door, so idle connections can't pile up threads
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except Exception:
            self._done(ip)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._done(client_address[0])

    def _done(self, ip: str) -> None:
        with self.per_ip_lock:
            self.per_ip[ip] -= 1
            if not self.per_ip[ip]:
                del self.per_ip[ip]
        self.slots.release()


def make_server(api, *, root: Path, host: str = "127.0.0.1", port: int = 4970, handler=Handler) -> Server:
    srv = Server((host, port), handler)
    srv.api, srv.root = api, Path(root)
    return srv


class VpnListener:
    """Serves the phones on this PC's Tailscale address (100.x), the same port and state as the 127.0.0.1 server,
    only while the tunnel is up. check() opens it when the address
    appears, closes it when it goes and moves it when it changes. Never 0.0.0.0, never the LAN address."""

    def __init__(self, main: Server, vpn_ip, *, every: float = 5.0, handler=Handler):
        self.main, self.vpn_ip, self.every, self.handler = main, vpn_ip, every, handler
        self.ip: str | None = None
        self.srv: Server | None = None
        self.stopped = threading.Event()

    def check(self) -> None:
        ip = self.vpn_ip()
        if ip == self.ip:
            return
        self.close()
        if not ip:
            return
        try:
            srv = Server((ip, self.main.server_address[1]), self.handler)
        except OSError as e:  # the adapter is not ready yet: the next check tries again
            log.warning("cannot listen on the phones' address %s: %s", ip, e)
            return
        srv.api, srv.root = self.main.api, self.main.root
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.ip, self.srv = ip, srv
        log.info("phones can reach PC Remote on http://%s:%s/remote", ip, srv.server_address[1])

    def close(self) -> None:
        if self.srv:
            self.srv.shutdown()
            self.srv.server_close()
            log.info("phone listener on %s closed", self.ip)
        self.ip, self.srv = None, None

    def run(self) -> None:
        while not self.stopped.is_set():
            try:
                self.check()
            except Exception:  # a bad check must not end the watcher: the phones would be locked out until a restart
                log.exception("network check failed")
            self.stopped.wait(self.every)
        self.close()
