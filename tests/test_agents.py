"""Phase 2 of the upgrade plan: agent awareness (hook events, ntfy, the quiet detector, keep-awake)."""
import http.client
import importlib.util
import json
import tempfile
import threading
import unittest
from pathlib import Path

from pcremote import agents
from pcremote.agents import Agents, QuietWatch, from_hook
from pcremote.api import AUTO_AWAKE_S, Api
from pcremote.auth import Pairing
from pcremote.network import Tailscale
from pcremote.server import make_server
from tests.fakewin import FakeWin
from tests.test_server import IpHandler

ROOT = Path(__file__).resolve().parents[1]


class HookTest(unittest.TestCase):
    def test_claude_code_hooks_become_events(self):
        self.assertEqual(from_hook({"hook_event_name": "Notification", "cwd": "C:\\Users\\me\\my-project",
                                    "message": "Claude needs your permission to use Bash",
                                    "notification_type": "permission_prompt"}),
                         {"source": "claude", "kind": "needs_you", "title": "my-project",
                          "message": "Claude needs your permission to use Bash"})
        done = from_hook({"hook_event_name": "Stop", "cwd": "/home/me/proj/", "last_assistant_message": "x" * 999})
        self.assertEqual((done["kind"], done["title"], len(done["message"])), ("done", "proj", 300))
        self.assertEqual(from_hook({"hook_event_name": "PermissionRequest", "tool_name": "Bash"})["message"],
                         "Permission: Bash")
        self.assertEqual(from_hook({"hook_event_name": "Notification", "notification_type": "agent_completed"})["kind"],
                         "done")

    def test_any_agent_can_use_the_simple_shape(self):
        self.assertEqual(from_hook({"source": "codex", "kind": "done", "title": "app", "message": "Turn complete"}),
                         {"source": "codex", "kind": "done", "title": "app", "message": "Turn complete"})
        self.assertEqual(from_hook({"kind": "weird"})["kind"], "info")
        for bad in (None, [], "x", {}, {"hook_event_name": "PreToolUse"}):
            self.assertIsNone(from_hook(bad), bad)


class HubTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.notify = Path(self.tmp.name) / "notify.json"
        self.pushed = []
        self.done = threading.Event()

        def push(*args):
            self.pushed.append(args)
            self.done.set()

        self.hub = Agents(notify_path=self.notify, clock=lambda: 1000.0, push=push)

    def tearDown(self):
        self.tmp.cleanup()

    def test_timeline_newest_first_and_capped(self):
        for i in range(55):
            self.hub.add({"source": "s", "kind": "info", "title": str(i), "message": ""})
        recent = self.hub.recent(3)
        self.assertEqual([e["title"] for e in recent], ["54", "53", "52"])
        self.assertEqual((recent[0]["id"], recent[0]["at"], len(self.hub.events)), (55, 1000.0, 50))

    def test_ntfy_is_off_unless_set_up_with_a_long_random_topic(self):
        event = {"source": "claude", "kind": "needs_you", "title": "my-project", "message": "rm -rf C:\\secret"}
        self.hub.add(event)
        for cfg in ({"ntfy": {"topic": "short"}}, {"ntfy": {"topic": "x" * 20, "server": "http://plain.example"}},
                    {"ntfy": {"topic": "x" * 20, "enabled": False}}, {"other": 1}):
            self.notify.write_text(json.dumps(cfg), encoding="utf-8")
            self.hub.add(event)
        self.assertFalse(self.done.wait(0.3))
        self.notify.write_text(json.dumps({"ntfy": {"topic": "pcremote-" + "a" * 20}}), encoding="utf-8")
        self.hub.add(event)
        self.assertTrue(self.done.wait(2))
        (server, topic, title, priority, tag), = self.pushed
        self.assertEqual((server, topic, title, priority, tag),
                         ("https://ntfy.sh", "pcremote-" + "a" * 20, "my-project needs you", "high", "bell"))
        self.assertNotIn("rm", title)  # the agent's text never leaves the PC


class QuietTest(unittest.TestCase):
    still, busy = bytes(256), bytes(range(256))

    def run_frames(self, frames):
        q = QuietWatch()
        return [t for t, px in frames if q.feed(px, t)]

    def test_busy_then_still_fires_once(self):
        frames = [(t, self.busy if t % 4 else self.still) for t in range(0, 9, 2)]  # changing for 8 s
        frames += [(t, frames[-1][1]) for t in range(10, 40, 2)]  # then still
        self.assertEqual(self.run_frames(frames), [20])  # busy from 2 s, still from 10 s, quiet for 10 s

    def test_a_single_blip_or_a_blinking_caret_does_not_fire(self):
        caret = bytearray(self.still)
        caret[0] = 200  # a few pixels: under the threshold
        frames = [(0, self.still), (2, self.busy), (4, self.busy)] + [(t, self.busy) for t in range(6, 40, 2)]
        self.assertEqual(self.run_frames(frames), [])
        blink = [(t, bytes(caret) if (t // 2) % 2 else self.still) for t in range(0, 40, 2)]
        self.assertEqual(self.run_frames(blink), [])
        self.assertEqual(QuietWatch.difference(b"ab", b"abc"), 255.0)


class ApiAgentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = [10_000.0]
        self.win = FakeWin()
        self.api = Api(win=self.win, network=Tailscale(self.win), pairing=Pairing(Path(self.tmp.name) / "p.json"),
                       actions_path=Path(self.tmp.name) / "a.json", port=4970, clock=lambda: self.t[0],
                       agents_hub=Agents(push=lambda *a: None))

    def tearDown(self):
        self.tmp.cleanup()

    def test_keep_awake_follows_the_switch_and_recent_control(self):
        self.api.tick()
        self.assertNotIn(("keep_awake", True), self.win.calls)  # nobody controls: the PC may sleep
        self.api.key({"key": "esc"})
        self.api.tick()
        self.assertEqual(self.win.calls[-1], ("keep_awake", True))
        self.t[0] += AUTO_AWAKE_S + 1
        self.api.tick()
        self.assertEqual(self.win.calls[-1], ("keep_awake", False))
        self.api.set_awake({"on": True})
        self.api.tick()
        self.assertEqual((self.win.calls[-1], self.api.state()["awake"]), (("keep_awake", True), {"on": True, "now": True}))

    def test_the_quiet_watch_turns_into_an_event(self):
        self.api.set_watch({"on": True, "monitor": 1})
        for i in range(6):  # busy for 10 s
            self.win.pixels = bytes([i * 40]) * len(self.win.pixels)
            self.api.tick()
            self.t[0] += 2
        for _ in range(7):  # then still
            self.api.tick()
            self.t[0] += 2
        events = self.api.state()["events"]
        self.assertEqual([(e["source"], e["kind"]) for e in events], [("screen", "needs_you")])
        self.win.locked = True
        self.api.tick()  # a locked screen is skipped, not an error
        self.assertEqual(self.api.set_watch({"on": False}), {"watch": None})


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        win = FakeWin()
        self.api = Api(win=win, network=Tailscale(win), pairing=Pairing(Path(self.tmp.name) / "p.json"),
                       actions_path=Path(self.tmp.name) / "a.json", port=4970, agents_hub=Agents(push=lambda *a: None))
        self.srv = make_server(self.api, root=ROOT, port=0, handler=IpHandler)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        IpHandler.ip = "127.0.0.1"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def post(self, body, headers=None, ip="127.0.0.1"):
        IpHandler.ip = ip
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("POST", "/agent/event", json.dumps(body), {"Content-Type": "application/json", **(headers or {})})
            return conn.getresponse().status
        finally:
            conn.close()

    def test_only_this_pc_posts_events_and_no_web_page_can(self):
        hook = {"hook_event_name": "Stop", "cwd": "C:\\p\\my-project", "last_assistant_message": "done"}
        self.assertEqual(self.post(hook), 200)  # a hook script: no Origin
        self.assertEqual(self.post(hook, ip="100.101.102.103"), 403)  # a phone, even through Tailscale
        self.assertEqual(self.post(hook, {"Origin": "http://evil.example"}), 403)  # a web page in the PC's browser
        self.assertEqual(self.post({"nonsense": 1}), 400)
        self.assertEqual([e["title"] for e in self.api.agents.recent()], ["my-project"])

    def test_the_hook_script_posts_here(self):
        spec = importlib.util.spec_from_file_location("agent_notify", ROOT / "tools" / "agent_notify.py")
        notify = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(notify)
        notify.PORTS = [str(self.port)]  # this test server, never a running PC Remote
        self.assertEqual(notify.event('{"type": "agent-turn-complete", "turn-id": "1"}')["source"], "codex")
        self.assertIsNone(notify.event("not json"))
        notify.post(notify.event('{"hook_event_name": "Notification", "message": "waiting", "cwd": "D:\\\\work\\\\site"}'))
        self.assertEqual([(e["title"], e["kind"]) for e in self.api.agents.recent()], [("site", "needs_you")])


if __name__ == "__main__":
    unittest.main()
