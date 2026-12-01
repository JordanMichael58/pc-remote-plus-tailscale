"""Phase 3 of the upgrade plan: frames that wait for a change, crops (zoom), window watch, windows, direct touch."""
import http.client
import tempfile
import threading
import unittest
from pathlib import Path

from pcremote.agents import Agents
from pcremote.api import LONG_POLL_S, Api, ApiError
from pcremote.auth import Pairing
from pcremote.network import Tailscale
from pcremote.server import make_server
from tests.fakewin import FRAME, FakeWin

ROOT = Path(__file__).resolve().parents[1]


class ViewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = [0.0]
        self.win = FakeWin()
        self.api = Api(win=self.win, network=Tailscale(self.win), pairing=Pairing(Path(self.tmp.name) / "p.json"),
                       actions_path=Path(self.tmp.name) / "a.json", port=4970, clock=lambda: self.t[0],
                       agents_hub=Agents(push=lambda *a: None))
        self.looks = 0

        def wait(seconds):  # time passes while the request waits; tests change the screen in here
            self.looks += 1
            self.t[0] += seconds
            if self.on_wait:
                self.on_wait()

        self.on_wait = None
        self.api.wait = wait

    def tearDown(self):
        self.tmp.cleanup()

    def frame(self, **q):
        return self.api.frame({k: [str(v)] for k, v in q.items()})

    def test_headers_say_what_the_picture_shows(self):
        jpeg, h = self.frame(m=1, w=800, cursor=0)
        self.assertEqual((jpeg, h), (FRAME, {"ETag": "1", "X-Region": "1920,0,2560,1440", "X-Cursor": "100,100"}))
        self.assertEqual(self.win.calls[-1], ("grab_rect", (1920, 0, 2560, 1440), 800, 60, False))

    def test_an_unchanged_screen_waits_then_answers_without_a_picture(self):
        jpeg, h = self.frame(after=1, cur="100,100")
        self.assertIsNone(jpeg)
        self.assertGreaterEqual(self.t[0], LONG_POLL_S)  # it waited the whole time, looking every 0.2 s
        self.assertIn(self.looks, (50, 51))  # 10 s of 0.2 s looks (float sums may need one more)

    def test_a_change_answers_at_once(self):
        def change():
            if self.looks == 3:
                self.win.version = 2

        self.on_wait = change
        jpeg, h = self.frame(after=1, cur="100,100")
        self.assertEqual((jpeg, h["ETag"], self.looks), (FRAME, "2", 3))

    def test_a_moved_pointer_answers_without_a_picture(self):
        def move():
            self.win.cursor = (300, 200)

        self.on_wait = move
        jpeg, h = self.frame(after=1, cur="100,100")
        self.assertEqual((jpeg, h["X-Cursor"], self.looks), (None, "300,200", 1))

    def test_zoom_crops_are_clamped_to_the_source(self):
        self.assertEqual(self.frame(x=100, y=50, cw=640, ch=360)[1]["X-Region"], "100,50,640,360")
        self.assertEqual(self.frame(m=1, x=2500, y=1400, cw=999, ch=999)[1]["X-Region"], "4420,1400,60,40")
        self.assertEqual(self.frame(x=5, y=5, cw=1)[1]["X-Region"], "5,5,16,1075")  # at least 16 px

    def test_watching_a_window_follows_it(self):
        self.assertEqual(self.frame(win=101)[1]["X-Region"], "100,50,800,600")
        self.win.rects[101] = (300, 60, 800, 600)  # moved
        self.assertEqual(self.frame(win=101, x=10, y=10, cw=100, ch=100)[1]["X-Region"], "310,70,100,100")
        for gone in (202, 999):  # minimized, or closed
            with self.assertRaises(ApiError) as cm:
                self.frame(win=gone)
            self.assertEqual(cm.exception.status, 404)

    def test_window_list_and_actions(self):
        self.assertEqual([w["hwnd"] for w in self.api.windows()["windows"]], [101, 202])
        self.api.window({"hwnd": 101, "action": "focus"})
        self.api.window({"hwnd": 202, "action": "restore"})
        self.assertEqual(self.win.calls[-2:], [("window_action", 101, "focus"), ("window_action", 202, "restore")])
        for bad, status in (({"hwnd": 999, "action": "close"}, 404), ({"hwnd": 101, "action": "explode"}, 400),
                            ({"hwnd": "101", "action": "close"}, 400), ({"hwnd": True, "action": "close"}, 400)):
            with self.assertRaises(ApiError) as cm:
                self.api.window(bad)
            self.assertEqual(cm.exception.status, status, bad)

    def test_direct_touch_moves_stay_on_the_monitors(self):
        self.api.mouse({"to": [500, 300], "click": "left"})
        self.api.mouse({"to": [-50, 99999]})
        self.assertEqual(self.win.calls, [("mouse_to", 500, 300), ("mouse_click", "left"), ("mouse_to", 0, 1439)])
        for bad in ({"to": [1]}, {"to": "500,300"}, {"to": [1, "x"]}):
            with self.assertRaises(ApiError):
                self.api.mouse(bad)


class FrameRouteTest(unittest.TestCase):
    def test_204_carries_the_pointer_and_no_body(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = FakeWin()
        api = Api(win=win, network=Tailscale(win), pairing=Pairing(Path(tmp.name) / "p.json"),
                  actions_path=Path(tmp.name) / "a.json", port=4970, agents_hub=Agents(push=lambda *a: None))
        api.wait = lambda s: setattr(win, "cursor", (7, 8))
        srv = make_server(api, root=ROOT, port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
        try:
            conn.request("GET", "/api/frame?after=1&cur=100,100&cursor=0")
            r = conn.getresponse()
            self.assertEqual((r.status, r.read(), r.getheader("X-Cursor"), r.getheader("ETag")), (204, b"", "7,8", "1"))
            conn.request("GET", "/api/frame?cursor=0")  # the same kept-alive connection still works after a 204
            r = conn.getresponse()
            self.assertEqual((r.status, r.read()), (200, FRAME))
            conn.request("GET", "/api/windows")
            r = conn.getresponse()
            self.assertIn(b'"hwnd": 101', r.read())
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
