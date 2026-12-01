import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from pcremote import actions


class Answer:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ActionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "actions.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def test_only_valid_web_actions_load(self):
        self.write([
            {"id": "ok", "label": "App", "kind": "check", "url": "http://127.0.0.1:8080/health"},
            {"id": "ok", "label": "Twice", "kind": "open", "url": "https://example.com"},  # same id: first one wins
            {"id": "run", "label": "Shell", "kind": "run", "url": "http://x"},           # no other kinds
            {"id": "file", "label": "File", "kind": "open", "url": "file:///C:/Windows/system32/cmd.exe"},
            {"id": "js", "label": "JS", "kind": "open", "url": "javascript:alert(1)"},
            {"id": "", "label": "No id", "kind": "open", "url": "https://example.com"},
            "not an object",
        ])
        self.assertEqual([a["id"] for a in actions.load(self.path)], ["ok"])

    def test_missing_or_broken_file_is_no_actions(self):
        self.assertEqual(actions.load(self.path), [])
        self.path.write_text("{oops", encoding="utf-8")
        self.assertEqual(actions.load(self.path), [])

    def test_the_shipped_file_is_valid(self):
        shipped = actions.load(Path(__file__).resolve().parents[1] / "actions.json")
        self.assertEqual([a["id"] for a in shipped], ["app-status", "app-open"])

    def test_open_uses_the_browser_on_this_pc(self):
        opened = []
        out = actions.run({"id": "a", "label": "App", "kind": "open", "url": "http://127.0.0.1:8080/"}, opener=opened.append)
        self.assertEqual((opened, out["ok"]), (["http://127.0.0.1:8080/"], True))

    def test_check_reports_only_the_status(self):
        a = {"id": "a", "label": "App", "kind": "check", "url": "http://127.0.0.1:8080/health"}
        self.assertEqual(actions.run(a, fetch=lambda url, timeout: Answer(200)),
                         {"ok": True, "status": 200, "message": "App: up (200)"})

        def refused(url, timeout):
            raise urllib.error.URLError("refused")

        def forbidden(url, timeout):
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)

        self.assertEqual(actions.run(a, fetch=refused), {"ok": False, "message": "App: not answering"})
        self.assertEqual(actions.run(a, fetch=forbidden)["status"], 403)


if __name__ == "__main__":
    unittest.main()
