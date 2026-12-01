"""Phase 0 of the upgrade plan: the confirmed defects stay fixed."""
import ctypes
import http.client
import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from pcremote import server as server_mod
from pcremote.api import NO_INPUT, NO_SCREEN, Api
from pcremote.auth import Pairing
from pcremote.network import Tailscale
from pcremote.server import MAX_PER_IP, make_server, printable
from tests.fakewin import FakeWin

ROOT = Path(__file__).resolve().parents[1]
DAY = 86400


class LiveServer(unittest.TestCase):
    """A real server on 127.0.0.1 with the stand-in PC (this PC counts as paired, like the dashboard)."""
    NETWORK = Tailscale

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.win = FakeWin()
        self.api = Api(win=self.win, network=self.NETWORK(self.win), pairing=Pairing(Path(self.tmp.name) / "p.json"),
                       actions_path=Path(self.tmp.name) / "none.json", port=4970)
        self.srv = make_server(self.api, root=ROOT, port=0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def raw(self, data: bytes) -> bytes:
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:
            s.sendall(data)
            s.shutdown(socket.SHUT_WR)
            out = b""
            while chunk := s.recv(4096):
                out += chunk
            return out

    def post(self, conn, path, data):
        conn.request("POST", path, json.dumps(data), {"Content-Type": "application/json",
                                                      "Origin": f"http://127.0.0.1:{self.port}"})
        r = conn.getresponse()
        return r.status, json.loads(r.read())


class ServerHardeningTest(LiveServer):
    def test_garbage_request_line_gets_400_not_a_crash(self):
        for line in (b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03\r\n\r\n", b"GET\r\n\r\n", b"nonsense\r\n\r\n"):
            self.assertRegex(self.raw(line), rb"^HTTP/1\.\d 400 ", line)

    def test_log_lines_carry_no_terminal_escape_codes(self):
        self.assertEqual(printable("GET /\x1b[31mred\x07"), "GET /\\x1b[31mred\\x07")
        with self.assertLogs("pcremote.server", "INFO") as logs:
            self.raw(b"GET /\x1b[2Jhello HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        self.assertTrue(logs.output)
        self.assertFalse(any("\x1b" in line for line in logs.output))

    def test_keep_alive_serves_many_requests_on_one_connection(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            for _ in range(5):
                conn.request("GET", "/api/frame")
                r = conn.getresponse()
                self.assertEqual((r.status, r.version, r.getheader("Connection")), (200, 11, None))
                r.read()
            self.assertEqual(len([c for c in self.win.calls if c[0] == "grab_rect"]), 5)
        finally:
            conn.close()
        self.assertEqual(server_mod.Handler.timeout, server_mod.REQUEST_TIMEOUT)  # an idle connection doesn't stay

    def test_locked_screen_is_503_and_refused_input_is_409(self):
        self.win.locked = True
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/api/frame")
            r = conn.getresponse()
            self.assertEqual((r.status, json.loads(r.read())), (503, {"error": NO_SCREEN}))
            self.assertEqual(self.post(conn, "/api/key", {"key": "esc"}), (409, {"error": NO_INPUT}))
            self.win.locked = False
            self.assertEqual(self.post(conn, "/api/release", {})[0], 200)
            self.assertEqual(self.win.calls[-1], ("release_all",))
        finally:
            conn.close()

    def test_state_says_which_app_is_in_front_and_whether_input_reaches_it(self):
        self.win.front = {"exe": "mmc.exe", "title": "Services", "elevated": True}
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/api/state")
            self.assertEqual(json.loads(conn.getresponse().read())["foreground"],
                             {"exe": "mmc.exe", "title": "Services", "elevated": True})
        finally:
            conn.close()

    def test_strangers_are_closed_at_the_door(self):
        self.assertTrue(self.srv.verify_request(None, ("127.0.0.1", 1)))
        self.assertTrue(self.srv.verify_request(None, ("100.64.9.9", 1)))
        for ip in ("192.168.2.20", "10.8.0.5", "8.8.8.8"):
            self.assertFalse(self.srv.verify_request(None, (ip, 1)), ip)

    def test_one_address_cannot_take_every_thread(self):
        self.srv.per_ip["127.0.0.9"] = MAX_PER_IP
        free = self.srv.slots._value
        mine, theirs = socket.socketpair()
        try:
            self.srv.process_request(mine, ("127.0.0.9", 5))
            theirs.settimeout(2)
            self.assertEqual(theirs.recv(1), b"")  # closed, no answer, no thread
            self.assertEqual((self.srv.per_ip["127.0.0.9"], self.srv.slots._value), (MAX_PER_IP, free))
        finally:
            theirs.close()


class PairingFileTest(unittest.TestCase):
    def test_old_token_files_still_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            first = Pairing(path)
            token = first.pair(first.new_ticket())
            hashes = [h for h, _ in json.loads(path.read_text(encoding="utf-8"))["tokens"]]
            path.write_text(json.dumps({"tokens": hashes}), encoding="utf-8")  # the 1.0 format: bare hashes
            self.assertTrue(Pairing(path).valid(token))

    def test_a_failed_save_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Pairing(Path(tmp) / "p.json")
            ticket = p.new_ticket()
            with mock.patch.object(p, "_save", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    p.pair(ticket)
            self.assertEqual((p.tokens, p.phones), ([], 0))
            self.assertIsNotNone(p.pair(ticket))  # the ticket wasn't spent by the failed attempt


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class GdiLeakTest(unittest.TestCase):
    def test_failed_grabs_free_every_gdi_handle(self):
        from pcremote import win as win_mod
        w = win_mod.Win()
        count = ctypes.WinDLL("user32").GetGuiResources
        count.restype, count.argtypes = ctypes.c_uint32, [ctypes.c_void_p, ctypes.c_uint32]
        me = ctypes.c_void_p(win_mod.GetCurrentProcess())
        w.grab(0, max_w=320)  # warm up anything GDI creates once
        before = count(me, 0)  # GR_GDIOBJECTS
        with mock.patch.object(win_mod, "StretchBlt", return_value=0):
            for _ in range(30):
                with self.assertRaises(OSError):
                    w.grab(0, max_w=320)
        self.assertLessEqual(count(me, 0) - before, 2)  # it was +1 per failed grab


if __name__ == "__main__":
    unittest.main()
