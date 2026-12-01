"""Button pages from layouts.json: macro buttons grouped in pages, each page shown when its apps are in front.
A button is a list of steps from a closed vocabulary — {"chord": [...]}, {"key": "..."}, {"text": "..."}, {"wait": ms}
— checked when the file is read. Never a shell command. The phone names a button by page id and index only."""
import json
import re
import time
from pathlib import Path

from .keys import chord

MAX_STEPS, MAX_TEXT, MAX_WAIT_MS, MAX_ONE_WAIT_MS = 30, 500, 5000, 2000


def _step(raw):
    if not isinstance(raw, dict) or len(raw) != 1:
        return None
    (kind, value), = raw.items()
    if kind in ("chord", "key"):
        vks = chord(value if kind == "chord" else [value])
        return ("chord", vks) if vks else None
    if kind == "text" and isinstance(value, str) and 1 <= len(value) <= MAX_TEXT:
        return ("text", value)
    if kind == "wait" and isinstance(value, int) and not isinstance(value, bool) and 0 < value <= MAX_ONE_WAIT_MS:
        return ("wait", value)
    return None


def compile_steps(raw) -> list | None:
    """The checked steps, or None when any step is unknown or the waits add up to more than 5 s."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_STEPS:
        return None
    steps = [_step(s) for s in raw]
    if None in steps or sum(v for k, v in steps if k == "wait") > MAX_WAIT_MS:
        return None
    return steps


MAX_PAGES, MAX_BUTTONS, PAGE_ID = 12, 40, re.compile(r"^[a-z0-9-]{1,24}$")


def check(pages) -> str | None:
    """Why pages from the phone's editor can't be saved, or None. Unlike load(), nothing is skipped: every page and
    every button must be valid, so the editor never loses a button without saying so."""
    if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES:
        return f"Keep 1 to {MAX_PAGES} pages"
    ids = set()
    for n, page in enumerate(pages, 1):
        if not isinstance(page, dict):
            return f"Page {n} isn't a page"
        label, apps, buttons = page.get("label"), page.get("apps", []), page.get("buttons")
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 16:
            return f"Page {n}: give it a name of 1 to 16 characters"
        if not (isinstance(page.get("id"), str) and PAGE_ID.match(page["id"])) or page["id"] in ids:
            return f"{label}: its id must be unique (a-z, 0-9 and -)"
        ids.add(page["id"])
        if not isinstance(apps, list) or len(apps) > 20 or not all(isinstance(a, str) and 1 <= len(a) <= 60 for a in apps):
            return f"{label}: apps are program names such as Code.exe"
        if not isinstance(buttons, list) or not 1 <= len(buttons) <= MAX_BUTTONS:
            return f"{label}: keep 1 to {MAX_BUTTONS} buttons"
        for m, b in enumerate(buttons, 1):
            if not isinstance(b, dict) or not isinstance(b.get("label"), str) or not 1 <= len(b["label"].strip()) <= 24:
                return f"{label}, button {m}: give it a name of 1 to 24 characters"
            if compile_steps(b.get("steps")) is None:
                return f"{label}, {b['label']}: a step isn't valid (text, key, chord or wait; waits 5 s at most)"
    return None


def clean(pages: list) -> list[dict]:
    """Only the known fields of checked pages: what gets written to the file."""
    return [{"id": p["id"], "label": p["label"].strip(), "apps": list(p.get("apps", [])),
             "buttons": [{"label": b["label"].strip(), "steps": b["steps"]} for b in p["buttons"]]} for p in pages]


def load(path: Path) -> list[dict]:
    """The valid pages (re-read on every call, so edits show without a restart); bad buttons and pages are skipped."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8")).get("pages", [])
    except (OSError, ValueError, AttributeError):
        return []
    pages, seen = [], set()
    for page in raw if isinstance(raw, list) else []:
        if not (isinstance(page, dict) and isinstance(page.get("id"), str) and isinstance(page.get("label"), str)):
            continue
        if not page["id"] or page["id"] in seen:
            continue
        buttons = []
        for b in page.get("buttons", []) if isinstance(page.get("buttons"), list) else []:
            steps = compile_steps(b.get("steps")) if isinstance(b, dict) and isinstance(b.get("label"), str) else None
            if steps and b["label"]:
                buttons.append({"label": b["label"][:24], "steps": steps})
        apps = [a.lower() for a in page.get("apps", []) if isinstance(a, str)] if isinstance(page.get("apps"), list) else []
        if buttons:
            seen.add(page["id"])
            pages.append({"id": page["id"], "label": page["label"][:16], "apps": apps, "buttons": buttons})
    return pages


def run(steps: list, win, sleep=time.sleep) -> None:
    for kind, value in steps:
        if kind == "chord":
            win.send_chords([value])
        elif kind == "text":
            win.type_text(value)
        else:
            sleep(value / 1000)
