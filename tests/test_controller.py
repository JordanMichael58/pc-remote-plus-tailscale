"""Phase 1 of the upgrade plan: the controller's server side (chords, mouse extras, paste, macros, pages, watchdog)."""
import json
import tempfile
import unittest
from pathlib import Path

from pcremote import layouts
from pcremote.api import FOCUS_CHANGED, HOLD_S, RESTORE_S, Api, ApiError
from pcremote.auth import Pairing
from pcremote.keys import VK, chord
from pcremote.network import Tailscale
from tests.fakewin import FakeWin

ROOT = Path(__file__).resolve().parents[1]


class ControllerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = [0.0]
        self.win = FakeWin()
        self.api = Api(win=self.win, network=Tailscale(self.win), pairing=Pairing(Path(self.tmp.name) / "p.json"),
                       actions_path=Path(self.tmp.name) / "none.json", port=4970,
                       layouts_path=ROOT / "layouts.json", clock=lambda: self.t[0])
        self.waits, self.timers = [], []
        self.api.sleep = self.waits.append
        self.api.later = lambda delay, fn: self.timers.append((delay, fn))

    def tearDown(self):
        self.tmp.cleanup()

    def status(self, fn, body):
        with self.assertRaises(ApiError) as cm:
            fn(body)
        return cm.exception.status

    # --- keys ---
    def test_chords_put_modifiers_first_and_refuse_anything_unknown(self):
        self.assertEqual(chord(["p", "shift", "ctrl"]), (0x11, 0x10, 0x50))
        self.assertEqual(chord(["f12"]), (0x7B,))
        self.assertEqual(chord(["win", "shift", "s"]), (0x10, 0x5B, 0x53))  # modifiers in one fixed order
        for bad in ([], ["ctrl"] * 2, ["hyper"], ["ctrl", "alt", "shift", "win", "a", "b"], "ctrl", [1], None):
            self.assertIsNone(chord(bad), bad)
        self.assertEqual((VK["f1"], VK["f24"], VK["num0"], VK["num9"]), (0x70, 0x87, 0x60, 0x69))

    def test_key_accepts_a_chord_or_a_1_0_name(self):
        self.api.key({"keys": ["ctrl", "shift", "p"]})
        self.api.key({"key": "ctrl+c"})
        self.api.key({"key": "f5"})
        self.assertEqual(self.win.calls, [("send_chords", [[0x11, 0x10, 0x50]]), ("send_chords", [[0x11, 0x43]]),
                                          ("send_chords", [[0x74]])])
        for bad in ({"keys": ["ctrl", "nope"]}, {"keys": "ctrl+c"}, {"key": "ctrl"}, {"key": "alt+f4"}, {}):
            self.assertEqual(self.status(self.api.key, bad), 400, bad)

    # --- mouse ---
    def test_mouse_extras(self):
        self.api.mouse({"click": "middle"})
        self.api.mouse({"click": "left", "mods": ["ctrl", "shift"]})
        self.api.mouse({"click": "back"})
        self.api.mouse({"wheel": -40, "hwheel": 60})
        self.assertEqual(self.win.calls, [("mouse_click", "middle"), ("mouse_click", "left", [0x11, 0x10]),
                                          ("mouse_click", "back"), ("mouse_wheel", -40, False),
                                          ("mouse_wheel", 60, True)])
        for bad in ({"click": "left", "mods": ["p"]}, {"click": "left", "mods": ["ctrl", "ctrl"]},
                    {"button": "left"}, {"button": "left", "down": 1}, {"wheel": "x"}, {"dx": 1, "evil": 1}, {}):
            self.assertEqual(self.status(self.api.mouse, bad), 400, bad)

    def test_a_held_button_is_let_go_when_the_phone_goes_quiet(self):
        self.api.mouse({"button": "left", "down": True})
        self.assertEqual(self.api.held, {"left"})
        self.t[0] = HOLD_S - 1
        self.api.tick()
        self.assertNotIn(("release_all",), self.win.calls)
        self.t[0] = HOLD_S + 1
        self.api.tick()
        self.assertEqual((self.win.calls[-1], self.api.held), (("release_all",), set()))
        self.api.mouse({"button": "left", "down": True})
        self.api.mouse({"button": "left", "down": False})  # let go by the phone itself: nothing left to release
        self.t[0] += HOLD_S * 2
        self.api.tick()
        self.assertEqual(self.win.calls.count(("release_all",)), 1)

    # --- paste ---
    def test_paste_puts_the_prompt_on_the_clipboard_and_gives_the_old_text_back(self):
        self.assertEqual(self.api.paste({"text": "line one\nline two", "enter": True, "exe": "windowsterminal.exe"}),
                         {"ok": True})
        self.assertEqual(self.win.calls, [("set_clipboard_text", "line one\nline two"),
                                          ("send_chords", [[0x11, 0x56]]), ("send_chords", [[0x0D]])])
        (delay, restore), = self.timers
        self.assertEqual(delay, RESTORE_S)
        restore()
        self.assertEqual(self.win.clipboard, "what was copied before")

    def test_paste_refuses_when_another_window_came_to_the_front(self):
        with self.assertRaises(ApiError) as cm:
            self.api.paste({"text": "rm -rf", "exe": "Code.exe"})
        self.assertEqual((cm.exception.status, cm.exception.message), (409, FOCUS_CHANGED))
        self.assertEqual(self.win.calls, [])
        for bad in ({"text": ""}, {"text": "x" * 20001}, {"text": "x", "enter": "yes"}, {"text": "x", "exe": 3}):
            self.assertEqual(self.status(self.api.paste, bad), 400, bad)

    def test_paste_without_old_clipboard_text_restores_nothing(self):
        self.win.clipboard = None
        self.api.paste({"text": "hi"})
        self.assertEqual(self.timers, [])

    # --- macros and pages ---
    def test_the_shipped_layouts_load_and_run(self):
        pages = {p["id"]: p for p in self.api.pages()}
        self.assertEqual(list(pages), ["agent", "browser", "media", "slides"])
        self.assertIn("windowsterminal.exe", pages["agent"]["apps"])
        state = self.api.state()
        self.assertEqual(state["pages"][0]["buttons"][:4], ["1", "2", "3", "Enter"])
        agent = pages["agent"]["buttons"]
        self.api.macro({"page": "agent", "button": [b["label"] for b in agent].index("continue ⏎")})
        self.assertEqual(self.win.calls, [("type_text", "continue"), ("send_chords", [[0x0D]])])
        for bad in ({"page": "agent", "button": 99}, {"page": "nope", "button": 0}, {"page": "agent", "button": True},
                    {"page": "agent", "button": "0"}):
            self.assertEqual(self.status(self.api.macro, bad), 404, bad)

    def test_layouts_keep_only_checked_steps(self):
        path = Path(self.tmp.name) / "layouts.json"
        path.write_text(json.dumps({"pages": [
            {"id": "p", "label": "P", "apps": ["X.exe", 3], "buttons": [
                {"label": "ok", "steps": [{"chord": ["ctrl", "s"]}, {"wait": 200}, {"text": "hi"}]},
                {"label": "shell", "steps": [{"run": "cmd /c del *"}]},
                {"label": "too long a wait", "steps": [{"wait": 2000}, {"wait": 2000}, {"wait": 2000}]},
                {"label": "bad key", "steps": [{"key": "hyper"}]},
                {"label": "two kinds", "steps": [{"key": "a", "text": "b"}]},
                {"label": "", "steps": [{"key": "a"}]}]},
            {"id": "p", "label": "duplicate", "buttons": [{"label": "x", "steps": [{"key": "a"}]}]},
            {"id": "empty", "label": "E", "buttons": [{"label": "x", "steps": []}]}]}), encoding="utf-8")
        pages = layouts.load(path)
        self.assertEqual([(p["id"], p["apps"], [b["label"] for b in p["buttons"]]) for p in pages],
                         [("p", ["x.exe"], ["ok"])])
        layouts.run(pages[0]["buttons"][0]["steps"], self.win, self.waits.append)
        self.assertEqual((self.win.calls, self.waits), ([("send_chords", [[0x11, 0x53]]), ("type_text", "hi")], [0.2]))
        self.assertEqual(layouts.load(Path(self.tmp.name) / "missing.json"), [])


if __name__ == "__main__":
    unittest.main()
