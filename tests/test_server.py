import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from pcremote.api import Api
from pcremote.auth import Pairing
from pcremote.network import Tailscale
from pcremote.server import Handler, VpnListener, make_server, safe_join
from tests.fakewin import FRAME, FakeWin

ROOT = Path(__file__).resolve().parents[1]
# This PC, a phone through Tailscale, one on the home wifi, one on a router's OpenVPN, and the internet.
LOCAL, VPN, LAN, ROUTER_VPN, WAN = "127.0.0.1", "100.101.102.103", "192.168.2.20", "10.8.0.5", "8.8.8.8"
EXPIRED = {"error": "This QR code has expired: scan the one on the PC again"}


class IpHandler(Handler):
    ip = LOCAL

    def client_ip(self):
        return type(self).ip


class ServerBase(unittest.TestCase):
    NETWORK, PHONE = Tailscale, VPN

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        (data / "actions.json").write_text(json.dumps([
            {"id": "app", "label": "App status", "kind": "check", "url": "http://127.0.0.1:8080/health"}]),
            encoding="utf-8")
        self.t = [0.0]
        self.win = FakeWin()
        self.api = Api(win=self.win, network=self.NETWORK(self.win),
                       pairing=Pairing(data / "paired.json", clock=lambda: self.t[0]), actions_path=data / "actions.json",
                       port=4970)
        self.api.network.address()  # what the listener's first check does when the app starts
        self.ran = []
        self.api.run_action = lambda a: self.ran.append(a["id"]) or {"ok": True, "message": "App status: up (200)"}
        self.srv = make_server(self.api, root=ROOT, port=0, handler=IpHandler)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def req(self, method, path, body=None, headers=None, ip=LOCAL):
        IpHandler.ip = ip
        conn = http.client.HTTPConnection(LOCAL, self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, resp, resp.read()
        finally:
            conn.close()

    def post(self, path, data, ip=LOCAL, headers=None):
        h = {"Content-Type": "application/json", "Origin": f"http://{LOCAL}:{self.port}", **(headers or {})}
        return self.req("POST", path, json.dumps(data).encode(), h, ip)

    def paired(self):
        """A phone on the allowed network that scanned a fresh QR code: its cookie header."""
        status, resp, _ = self.post("/api/pair", {"ticket": self.api.pairing.new_ticket()}, ip=self.PHONE)
        self.assertEqual(status, 200)
        return {"Cookie": resp.getheader("Set-Cookie").split(";")[0]}


class ServerTest(ServerBase):
    """The Tailscale version."""

    # --- VPN only ---
    def test_lan_router_vpn_and_wan_get_403_everywhere(self):
        for ip in (LAN, ROUTER_VPN, WAN):
            for path in ("/", "/remote", "/health", "/web/app.css", "/api/state", "/api/frame", "/api/pairing"):
                self.assertEqual(self.req("GET", path, ip=ip)[0], 403, (ip, path))
            self.assertEqual(self.post("/api/pair", {"ticket": self.api.pairing.new_ticket()}, ip=ip)[0], 403, ip)
            self.assertEqual(self.post("/api/key", {"key": "esc"}, ip=ip)[0], 403, ip)
        self.assertEqual(self.win.calls, [])

    def test_a_cookie_is_worthless_outside_the_vpn(self):
        cookie = self.paired()
        for ip in (LAN, ROUTER_VPN, WAN):
            self.assertEqual(self.req("GET", "/api/frame", headers=cookie, ip=ip)[0], 403, ip)
            self.assertEqual(self.post("/api/key", {"key": "esc"}, ip=ip, headers=cookie)[0], 403, ip)
        self.assertEqual(self.win.calls, [])

    def test_the_dashboard_and_tickets_are_for_this_pc_only(self):
        status, resp, body = self.req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"PC Remote", body)
        self.assertIn("frame-ancestors 'none'", resp.getheader("Content-Security-Policy"))
        self.assertEqual(self.req("GET", "/", ip=VPN)[0], 403)
        self.assertEqual(self.req("GET", "/api/pairing", ip=VPN)[0], 403)
        self.assertEqual(self.post("/api/forget", {}, ip=VPN, headers=self.paired())[0], 403)
        info = json.loads(self.req("GET", "/api/pairing")[2])
        self.assertRegex(info["url"], r"^http://100\.64\.0\.1:4970/remote#t=[A-Za-z0-9_-]{43}$")
        self.assertEqual((info["mode"], info["online"], info["state"], info["seconds"], info["phones"]),
                         ("vpn", True, "Running", 120, 1))

    def test_no_qr_code_while_the_vpn_is_down(self):
        self.win.vpn, self.win.state = None, "NeedsLogin"
        self.assertEqual(json.loads(self.req("GET", "/api/pairing")[2]),
                         {"mode": "vpn", "online": False, "state": "NeedsLogin", "phones": 0, "pairings": 0})
        self.assertEqual(self.api.pairing.tickets, {})

    def test_the_phone_page_opens_through_the_vpn_without_a_cookie(self):
        self.assertEqual(self.req("GET", "/remote", ip=VPN)[0], 200)
        self.assertEqual(self.req("GET", "/web/remote.js", ip=VPN)[0], 200)
        self.assertEqual(self.req("GET", "/health", ip=VPN)[2], b"ok")
        for path in ("/api/state", "/api/frame"):
            self.assertEqual(self.req("GET", path, ip=VPN)[0], 401, path)

    # --- the QR ticket ---
    def test_ticket_trades_once_for_an_httponly_cookie(self):
        ticket = self.api.pairing.new_ticket()
        status, resp, body = self.post("/api/pair", {"ticket": ticket}, ip=VPN)
        self.assertEqual(status, 200)
        cookie = resp.getheader("Set-Cookie")
        for part in ("pcr=", "Path=/", "Max-Age=31536000", "HttpOnly", "SameSite=Strict"):
            self.assertIn(part, cookie)
        self.assertNotIn(cookie.split(";")[0][4:], body.decode())
        status, resp, body = self.post("/api/pair", {"ticket": ticket}, ip=VPN)  # the same QR code again
        self.assertEqual((status, json.loads(body), resp.getheader("Set-Cookie")), (403, EXPIRED, None))
        token = {"Cookie": cookie.split(";")[0]}
        self.assertEqual(self.req("GET", "/api/state", headers=token, ip=VPN)[0], 200)
        self.assertEqual(self.req("GET", "/api/state", headers={"Cookie": "pcr=nope"}, ip=VPN)[0], 401)

    def test_expired_or_wrong_ticket_is_403(self):
        self.assertEqual(json.loads(self.post("/api/pair", {"ticket": "nope"}, ip=VPN)[2]), EXPIRED)
        late = self.api.pairing.new_ticket()
        self.t[0] = 121
        self.assertEqual(self.post("/api/pair", {"ticket": late}, ip=VPN)[0], 403)

    def test_forget_locks_the_phones_out(self):
        cookie = self.paired()
        self.assertEqual(json.loads(self.post("/api/forget", {})[2]), {"phones": 0})
        self.assertEqual(self.req("GET", "/api/state", headers=cookie, ip=VPN)[0], 401)

    # --- commands from a paired phone ---
    def test_state_frame_and_commands(self):
        c = self.paired()
        state = json.loads(self.req("GET", "/api/state", headers=c, ip=VPN)[2])
        self.assertEqual(len(state["monitors"]), 2)
        self.assertEqual(state["stats"]["cpu"], 12)
        self.assertEqual(state["actions"], [{"id": "app", "label": "App status", "kind": "check"}])  # no URL out
        status, resp, body = self.req("GET", "/api/frame?m=1&w=800", headers=c, ip=VPN)
        self.assertEqual((status, body, resp.getheader("Content-Type")), (200, FRAME, "image/jpeg"))
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")
        self.assertEqual(resp.getheader("Cross-Origin-Resource-Policy"), "same-origin")
        self.assertEqual(self.win.calls[-1], ("grab_rect", (1920, 0, 2560, 1440), 800, 60, True))
        self.req("GET", "/api/frame?w=99999&q=5", headers=c, ip=VPN)
        self.assertEqual(self.win.calls[-1], ("grab_rect", (0, 0, 1920, 1080), 1920, 20, True))  # clamped
        self.assertEqual(self.req("GET", "/api/frame?m=2", headers=c, ip=VPN)[0], 404)
        self.assertEqual(self.req("GET", "/api/frame?m=x", headers=c, ip=VPN)[0], 400)

        for body in ({"key": "ctrl+c"}, {"key": "alt+tab"}, {"key": "win+d"}, {"key": "volup"}):
            self.assertEqual(self.post("/api/key", body, ip=VPN, headers=c)[0], 200, body)
        self.assertEqual(self.win.calls[-4:], [("send_chords", [[0x11, 0x43]]), ("send_chords", [[0x12, 0x09]]),
                                               ("send_chords", [[0x5B, 0x44]]), ("send_chords", [[0xAF]])])
        self.post("/api/mouse", {"dx": 9999, "dy": -3}, ip=VPN, headers=c)
        self.post("/api/mouse", {"scroll": -1}, ip=VPN, headers=c)
        self.post("/api/mouse", {"click": "right"}, ip=VPN, headers=c)
        self.post("/api/text", {"text": "hej åäö"}, ip=VPN, headers=c)
        self.assertEqual(self.win.calls[-4:], [("mouse_move", 500, -3), ("mouse_scroll", -1),
                                               ("mouse_click", "right"), ("type_text", "hej åäö")])
        status, _, body = self.post("/api/action", {"id": "app"}, ip=VPN, headers=c)
        self.assertEqual((status, json.loads(body)["message"], self.ran), (200, "App status: up (200)", ["app"]))

    def test_bad_commands_are_refused_before_windows(self):
        c = self.paired()
        before = list(self.win.calls)
        for path, body, want in [("/api/key", {"key": "alt+f4"}, 400), ("/api/key", {"key": ["esc"]}, 400),
                                 ("/api/mouse", {}, 400), ("/api/mouse", {"click": "sideways"}, 400),
                                 ("/api/mouse", {"dx": "1"}, 400), ("/api/mouse", {"dx": True}, 400),
                                 ("/api/text", {"text": ""}, 400), ("/api/text", {"text": "x" * 501}, 400),
                                 ("/api/action", {"id": "rm -rf"}, 404), ("/api/key", [1], 400)]:
            self.assertEqual(self.post(path, body, ip=VPN, headers=c)[0], want, (path, body))
        self.assertEqual((self.win.calls, self.ran), (before, []))

    def test_post_rules(self):
        c = self.paired()
        origin = f"http://{LOCAL}:{self.port}"
        self.assertEqual(self.post("/api/key", {"key": "esc"}, ip=VPN, headers={**c, "Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.req("POST", "/api/key", b'{"key":"esc"}', {"Content-Type": "application/json", **c}, VPN)[0], 403)
        self.assertEqual(self.req("POST", "/api/key", b'{"key":"esc"}', {"Content-Type": "text/plain", "Origin": origin, **c},
                                  VPN)[0], 415)
        self.assertEqual(self.req("POST", "/api/key", b"x" * 300000, {"Content-Type": "application/json", "Origin": origin},
                                  VPN)[0], 413)
        self.assertEqual(self.post("/api/nope", {}, ip=VPN, headers=c)[0], 404)

    def test_dns_rebinding_host_is_refused(self):
        evil = {"Host": f"evil.example:{self.port}"}
        self.assertEqual(self.req("GET", "/api/pairing", headers=evil)[0], 403)
        self.assertEqual(self.post("/api/key", {"key": "esc"}, headers={**evil, "Origin": f"http://evil.example:{self.port}"})[0],
                         403)

    def test_traversal_is_404(self):
        self.assertIsNone(safe_join(ROOT / "web", "../pcremote/auth.py"))
        for path in ("/web/../pcremote/auth.py", "/web/%2e%2e/pcremote/auth.py", "/web/..%5cpcremote%5cauth.py"):
            self.assertEqual(self.req("GET", path)[0], 404, path)


class VpnListenerTest(unittest.TestCase):
    """The watcher, on real sockets: 127.0.0.2 and .3 stand in for the tunnel address (Windows binds any 127.x)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        win = FakeWin()
        self.api = Api(win=win, network=Tailscale(win), pairing=Pairing(data / "paired.json"),
                       actions_path=data / "none.json", port=4970)
        self.srv = make_server(self.api, root=ROOT, port=0)
        self.port = self.srv.server_address[1]
        self.ips = ["127.0.0.2"]
        self.vpn = VpnListener(self.srv, lambda: self.ips[0])

    def tearDown(self):
        self.vpn.close()
        self.srv.server_close()
        self.tmp.cleanup()

    def health(self, ip):
        conn = http.client.HTTPConnection(ip, self.port, timeout=5)
        try:
            conn.request("GET", "/health")
            return conn.getresponse().read()
        finally:
            conn.close()

    def test_main_server_is_this_pc_only(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")  # make_server's default: never 0.0.0.0

    def test_follows_the_vpn_address(self):
        self.vpn.check()
        self.assertEqual(self.vpn.srv.server_address, ("127.0.0.2", self.port))  # same port as the dashboard
        self.assertIs(self.vpn.srv.api, self.api)
        self.assertEqual(self.health("127.0.0.2"), b"ok")
        self.vpn.check()  # same address: nothing moves
        self.assertEqual(self.vpn.ip, "127.0.0.2")

        self.ips[0] = None  # tunnel down: nobody listens for phones
        self.vpn.check()
        self.assertIsNone(self.vpn.srv)
        with self.assertRaises(OSError):
            self.health("127.0.0.2")

        self.ips[0] = "127.0.0.3"  # back, on a new address
        self.vpn.check()
        self.assertEqual(self.health("127.0.0.3"), b"ok")

    def test_an_address_it_cannot_bind_is_tried_again(self):
        self.ips[0] = "192.0.2.1"  # TEST-NET: not this PC's (the tunnel adapter not ready yet)
        with self.assertLogs("pcremote.server", "WARNING"):
            self.vpn.check()
        self.assertEqual((self.vpn.ip, self.vpn.srv), (None, None))
        self.ips[0] = "127.0.0.2"
        self.vpn.check()
        self.assertEqual(self.health("127.0.0.2"), b"ok")

    def test_run_survives_a_failing_check_and_stops(self):
        def boom():
            self.vpn.stopped.set()
            raise RuntimeError("tailscale went odd")

        self.vpn.vpn_ip = boom
        with self.assertLogs("pcremote.server", "ERROR"):
            self.vpn.run()
        self.assertIsNone(self.vpn.srv)


if __name__ == "__main__":
    unittest.main()
