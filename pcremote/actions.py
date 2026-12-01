"""Quick-action buttons from actions.json. The phone names an action by id; it never sends a URL or a command, so a
paired phone can do nothing here that the file on this PC doesn't list. Kinds: "open" a web page in this PC's
browser, "check" whether a web address answers (only the status is reported, never the body)."""
import json
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

KINDS = ("check", "open")
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 127.0.0.1 must never go to a system proxy


def load(path: Path) -> list[dict]:
    """The valid actions in the file (re-read on every call, so an edit shows without a restart); bad ones are skipped."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out, seen = [], set()
    for a in raw if isinstance(raw, list) else []:
        if not (isinstance(a, dict) and all(isinstance(a.get(k), str) and a[k] for k in ("id", "label", "url"))):
            continue
        if a.get("kind") in KINDS and urlsplit(a["url"]).scheme in ("http", "https") and a["id"] not in seen:
            seen.add(a["id"])
            out.append({k: a[k] for k in ("id", "label", "kind", "url")})
    return out


def run(action: dict, *, opener=webbrowser.open, fetch=_NO_PROXY.open) -> dict:
    label = action["label"]
    if action["kind"] == "open":
        opener(action["url"])
        return {"ok": True, "message": f"Opened {label} on the PC"}
    try:
        with fetch(action["url"], timeout=3) as r:
            return {"ok": True, "status": r.status, "message": f"{label}: up ({r.status})"}
    except urllib.error.HTTPError as e:
        e.close()  # it holds the answer's connection
        return {"ok": False, "status": e.code, "message": f"{label}: answered {e.code}"}
    except OSError:
        return {"ok": False, "message": f"{label}: not answering"}
