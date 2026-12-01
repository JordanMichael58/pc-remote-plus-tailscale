"""PC tools: the master volume, the Start menu's apps (by id, never by path), and the page editor (saved in the data
folder, never over the repo's layouts.json). The stand-in PC is never really touched."""
import json
from pathlib import Path

from tests.test_server import ServerBase

ROOT = Path(__file__).resolve().parents[1]


class PcToolsTest(ServerBase):
    def setUp(self):
        super().setUp()
        self.c = self.paired()
        self.api.layouts_path = ROOT / "layouts.json"
        self.api.user_layouts = Path(self.tmp.name) / "data" / "layouts.json"

    def get(self, path):
        return self.req("GET", path, headers=self.c, ip=self.PHONE)

    def do(self, path, body):
        status, _, raw = self.post(path, body, ip=self.PHONE, headers=self.c)
        return status, json.loads(raw or b"{}")

    def test_volume(self):
        self.assertEqual(json.loads(self.get("/api/volume")[2]), {"level": 40, "mute": False})
        self.assertEqual(self.do("/api/volume", {"level": 150})[1], {"level": 100, "mute": False})  # clamped
        self.assertEqual(self.do("/api/volume", {"mute": True})[1], {"level": 100, "mute": True})
        self.assertEqual(self.do("/api/volume", {})[0], 400)
        self.assertEqual(self.req("GET", "/api/volume", ip=self.PHONE)[0], 401)  # a phone must be paired

    def test_apps_by_id_never_by_path(self):
        apps = json.loads(self.get("/api/apps?q=code")[2])["apps"]
        self.assertEqual([a["name"] for a in apps], ["Visual Studio Code"])
        self.assertNotIn("path", apps[0])
        self.assertEqual(self.do("/api/launch", {"id": apps[0]["id"]})[1], {"ok": True, "name": "Visual Studio Code"})
        self.assertEqual(self.win.calls[-1], ("launch", r"C:\Start\Code.lnk"))
        self.assertEqual(self.do("/api/launch", {"id": r"C:\Windows\System32\cmd.exe"})[0], 404)

    def test_edit_save_and_reset_never_touch_the_repo(self):
        repo_before = (ROOT / "layouts.json").read_bytes()
        got = json.loads(self.get("/api/layouts")[2])
        self.assertFalse(got["custom"])
        mine = [{"id": "build", "label": "Build", "apps": ["Code.exe"],
                 "buttons": [{"label": "Test", "steps": [{"text": "npm test"}, {"key": "enter"}]}]}]
        self.assertEqual(self.do("/api/layouts", {"pages": mine}), (200, {"ok": True, "pages": 1}))
        self.assertEqual([p["id"] for p in json.loads(self.get("/api/state")[2])["pages"]], ["build"])
        self.assertEqual(self.do("/api/layouts/reset", {})[0], 200)
        self.assertTrue(self.api.user_layouts.with_name("layouts.json.bak").is_file())  # kept, not deleted
        self.assertIn("agent", [p["id"] for p in json.loads(self.get("/api/state")[2])["pages"]])
        self.assertEqual((ROOT / "layouts.json").read_bytes(), repo_before)

    def test_nothing_invalid_is_saved_and_the_reason_is_said(self):
        bad = [{"id": "a", "label": "x", "buttons": [{"label": "rm", "steps": [{"shell": "rm -rf"}]}]}]
        status, out = self.do("/api/layouts", {"pages": bad})
        self.assertEqual(status, 400)
        self.assertIn("step", out["error"])
        self.assertFalse(self.api.user_layouts.exists())
