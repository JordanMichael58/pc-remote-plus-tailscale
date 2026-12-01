"""Everything the dashboard and the phone can ask for, validated before anything reaches Windows."""
import hashlib
import json
import logging
import math
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import VERSION, actions, agents, layouts
from .keys import KEYS, MODIFIERS, chord

log = logging.getLogger(__name__)

BAD = "Bad request"
WRONG_TICKET = "This QR code has expired: scan the one on the PC again"
NO_SCREEN = "The PC's screen can't be read right now (locked, or a UAC prompt is open)"
NO_INPUT = "The PC didn't take that (locked, or a UAC prompt is open)"
FOCUS_CHANGED = "Another window came to the front: nothing was pasted"
BUTTONS = ("left", "right", "middle", "back", "forward")
MOUSE_FIELDS = {"dx", "dy", "scroll", "wheel", "hwheel", "click", "mods", "button", "down", "to"}
WINDOW_ACTIONS = ("focus", "minimize", "maximize", "restore", "close")
LONG_POLL_S, POLL_EVERY_S = 10.0, 0.2  # a frame request waits this long for a change, looking this often
MAX_PASTE = 20000  # characters in one prompt
RESTORE_S = 1.5  # the clipboard gets its old text back after the target app has pasted
HOLD_S = 30  # a button held by a phone that went quiet this long is let go
AUTO_AWAKE_S = 600  # the PC stays awake this long after a phone's last input


@contextmanager
def _delivered():
    """SendInput that Windows refused becomes a clear 409 for the phone, not a 500 and a traceback."""
    try:
        yield
    except OSError:
        raise ApiError(409, NO_INPUT) from None


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _body(body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, BAD)
    return body


def _num(v, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ApiError(400, BAD)
    return max(low, min(high, round(v)))


def _query_int(query: dict, name: str, default: int, low: int, high: int) -> int:
    raw = query.get(name, [str(default)])[0]
    try:
        return max(low, min(high, int(raw)))
    except ValueError:
        raise ApiError(400, BAD) from None


def _later(delay: float, fn) -> None:
    t = threading.Timer(delay, fn)
    t.daemon = True
    t.start()


class Api:
    def __init__(self, *, win, network, pairing, actions_path: Path, port: int, layouts_path: Path | None = None,
                 clock=time.monotonic, agents_hub: "agents.Agents | None" = None,
                 user_layouts_path: Path | None = None):
        self.win, self.network, self.pairing, self.actions_path, self.port = win, network, pairing, Path(actions_path), port
        self.layouts_path = Path(layouts_path) if layouts_path else None
        self.run_action = actions.run  # tests put a stand-in here: no browser opens, no request leaves
        self.sleep, self.later, self.clock = time.sleep, _later, clock  # tests replace these too
        self.wait = time.sleep  # between looks while a frame request waits for a change
        self.held: set[str] = set()  # mouse buttons a phone holds down (drag, drag-lock)
        self.last_input = clock() - AUTO_AWAKE_S  # nobody has controlled the PC yet
        self.agents = agents_hub or agents.Agents()
        self.awake_on, self._awake = False, False  # the phone's keep-awake switch; what Windows was last told
        self.watch: dict | None = None  # {"monitor": m} while the screen-quiet detector runs
        self.quiet = agents.QuietWatch()
        self.user_layouts = Path(user_layouts_path) if user_layouts_path else None  # pages edited on the phone
        self._apps: tuple[float, list] = (-1e9, [])  # the Start menu's shortcuts, looked up at most once a minute

    # --- the dashboard (this PC only) ---
    def pairing_info(self) -> dict:
        """Tailscale's state, and a fresh single-use ticket in a QR address on this PC's Tailscale address, or no QR
        at all while the tunnel is down."""
        ip, state = self.network.address()
        info = {"mode": self.network.mode, "online": bool(ip), "state": state, "phones": self.pairing.phones,
                "pairings": self.pairing.pairings}
        if ip:  # the ticket rides in the #fragment: the phone's browser never sends it, so it is in no log or history
            info.update(ip=ip, url=f"http://{ip}:{self.port}/remote#t={self.pairing.new_ticket()}",
                        seconds=self.pairing.ticket_s)
        return info

    def forget(self) -> dict:
        self.pairing.forget_all()
        return {"phones": 0}

    # --- the phone ---
    def pair(self, body) -> str:
        token = self.pairing.pair(_body(body).get("ticket"))
        if not token:
            raise ApiError(403, WRONG_TICKET)
        return token

    def _layout_file(self) -> Path | None:
        """The owner's own pages (edited on the phone, in the data folder) when there are any, else the defaults."""
        if self.user_layouts and self.user_layouts.is_file():
            return self.user_layouts
        return self.layouts_path

    def pages(self) -> list[dict]:
        path = self._layout_file()
        return layouts.load(path) if path else []

    # --- PC tools: the master volume, the Start menu's apps, the page editor ---
    def volume(self) -> dict:
        try:
            return self.win.volume()
        except OSError:
            return {"level": None, "mute": None}  # no speakers, or Windows audio is off

    def set_volume(self, body) -> dict:
        body = _body(body)
        level, mute = body.get("level"), body.get("mute")
        if level is not None:
            level = _num(level, 0, 100)
        if mute is not None and not isinstance(mute, bool) or level is None and mute is None:
            raise ApiError(400, BAD)
        try:
            self.win.set_volume(level, mute)
        except OSError:
            raise ApiError(409, "The PC has no sound device to set") from None
        self._touch()
        return self.volume()

    def apps(self, query: dict) -> dict:
        """The Start menu's apps, by id (a hash of the shortcut's path): the phone never sends a path."""
        now = self.clock()
        if now - self._apps[0] > 60:
            self._apps = (now, [{**a, "id": hashlib.sha1(a["path"].encode()).hexdigest()[:12]} for a in self.win.start_apps()])
        q = query.get("q", [""])[0].lower()[:40]
        found = [{"id": a["id"], "name": a["name"]} for a in self._apps[1] if q in a["name"].lower()]
        return {"apps": found[:200], "total": len(found)}

    def launch(self, body) -> dict:
        app_id = _body(body).get("id")
        if not self._apps[1]:
            self.apps({})
        app = next((a for a in self._apps[1] if a["id"] == app_id), None) if isinstance(app_id, str) else None
        if not app:
            raise ApiError(404, "That app isn't in the Start menu any more")
        try:
            self.win.launch(app["path"])
        except OSError:
            raise ApiError(409, f"{app['name']} didn't start") from None
        self._touch()
        return {"ok": True, "name": app["name"]}

    def layouts_get(self) -> dict:
        path = self._layout_file()
        try:
            raw = json.loads(path.read_text(encoding="utf-8")).get("pages", []) if path else []
        except (OSError, ValueError, AttributeError):
            raw = []
        return {"pages": raw, "custom": bool(self.user_layouts and path == self.user_layouts)}

    def layouts_save(self, body) -> dict:
        pages = _body(body).get("pages")
        problem = layouts.check(pages)
        if problem:
            raise ApiError(400, problem)
        if not self.user_layouts:
            raise ApiError(404, "Nowhere to save pages")
        self.user_layouts.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.user_layouts.with_name(self.user_layouts.name + ".tmp")
        tmp.write_text(json.dumps({"pages": layouts.clean(pages)}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.user_layouts)
        return {"ok": True, "pages": len(pages)}

    def layouts_reset(self) -> dict:
        """Back to the defaults; your own pages are kept as layouts.json.bak, never deleted."""
        if self.user_layouts and self.user_layouts.is_file():
            os.replace(self.user_layouts, self.user_layouts.with_name("layouts.json.bak"))
        return {"ok": True}

    def state(self) -> dict:
        return {"monitors": self.win.monitors(), "stats": self.win.stats(), "version": VERSION,
                "foreground": self.win.foreground(),  # its app, and whether it is an admin window input can't reach
                "actions": [{k: a[k] for k in ("id", "label", "kind")} for a in actions.load(self.actions_path)],
                "pages": [{"id": p["id"], "label": p["label"], "apps": p["apps"],
                           "buttons": [b["label"] for b in p["buttons"]]} for p in self.pages()],
                "events": self.agents.recent(20), "boot": self.agents.boot,
                "awake": {"on": self.awake_on, "now": self._awake}, "watch": self.watch}

    def _region(self, query: dict) -> tuple[int, int, int, int]:
        """What a frame shows, in virtual-desktop pixels: a monitor (?m=) or a window (?win=hwnd), optionally cropped
        to ?x=&y=&cw=&ch= (pixels within it: the phone's zoom)."""
        if "win" in query:
            base = self.win.window_rect(_query_int(query, "win", 0, 1, 2 ** 63))
            if not base:
                raise ApiError(404, "That window is gone or minimized")
        else:
            mons = self.win.monitors()
            m = _query_int(query, "m", 0, 0, 99)
            if m >= len(mons):
                raise ApiError(404, "No such monitor")
            base = (mons[m]["x"], mons[m]["y"], mons[m]["w"], mons[m]["h"])
        bx, by, bw, bh = base
        if not {"x", "y", "cw", "ch"} & set(query):
            return base
        x, y = _query_int(query, "x", 0, 0, bw - 1), _query_int(query, "y", 0, 0, bh - 1)
        cw, ch = _query_int(query, "cw", bw, 16, bw - x), _query_int(query, "ch", bh, 16, bh - y)
        return bx + x, by + y, max(1, cw), max(1, ch)

    def frame(self, query: dict) -> tuple[bytes | None, dict]:
        """(JPEG, headers) of what _region shows, at most w wide. With ?after=<hash> (the ETag of the phone's last
        frame) it waits up to LONG_POLL_S for the picture to change; when only the pointer moved, or nothing did, the
        JPEG is None (a 204). ?cursor=0: no pointer drawn in (the phone draws it from X-Cursor). Headers: ETag,
        X-Region (what the picture shows, virtual-desktop pixels), X-Cursor (where the pointer is)."""
        max_w, quality = _query_int(query, "w", 1280, 320, 1920), _query_int(query, "q", 60, 20, 75)
        drawn = query.get("cursor", ["1"])[0] != "0"
        after = _query_int(query, "after", 0, 0, 2 ** 32) if "after" in query else None
        known_cursor = query.get("cur", [""])[0]
        deadline = self.clock() + (LONG_POLL_S if after is not None else 0)
        while True:
            rect = self._region(query)  # again on every look: a watched window may move
            try:
                jpeg, crc = self.win.grab_rect(rect, max_w=max_w, quality=quality, cursor=drawn, unless=after)
            except OSError:  # the secure desktop (lock screen, UAC) can't be captured: say so, no traceback per frame
                raise ApiError(503, NO_SCREEN) from None
            cx, cy = self.win.cursor_pos()
            headers = {"ETag": str(crc), "X-Region": ",".join(map(str, rect)), "X-Cursor": f"{cx},{cy}"}
            if jpeg is not None or f"{cx},{cy}" != known_cursor or self.clock() >= deadline:
                return jpeg, headers
            self.wait(POLL_EVERY_S)

    def windows(self) -> dict:
        return {"windows": self.win.windows()}

    def window(self, body) -> None:
        """Bring to front, minimize, maximize, restore or close one of the listed windows."""
        body = _body(body)
        hwnd, action = body.get("hwnd"), body.get("action")
        if isinstance(hwnd, bool) or not isinstance(hwnd, int) or action not in WINDOW_ACTIONS:
            raise ApiError(400, BAD)
        if hwnd not in {w["hwnd"] for w in self.win.windows()}:  # only an app window the list shows
            raise ApiError(404, "That window is gone")
        self._touch()
        with _delivered():
            self.win.window_action(hwnd, action)

    # --- input ---
    def _touch(self) -> None:
        self.last_input = self.clock()

    def release(self) -> None:
        """Let go of every held modifier and mouse button: a phone that vanished mid-chord must not leave Ctrl down."""
        with _delivered():
            self.win.release_all()
        self.held.clear()

    def tick(self) -> None:
        """Every 2 s, always from the same thread (keep-awake is per thread): let go of a button held by a phone that
        went quiet, keep the PC awake while wanted, and feed the screen-quiet detector."""
        now = self.clock()
        if self.held and now - self.last_input > HOLD_S:
            try:
                self.win.release_all()
                log.info("released %s: the phone went quiet", ", ".join(sorted(self.held)))
                self.held.clear()
            except OSError:
                pass  # locked right now: the next tick tries again
        wanted = self.awake_on or now - self.last_input < AUTO_AWAKE_S
        if wanted != self._awake:
            self.win.keep_awake(wanted)
            self._awake = wanted
        if self.watch:
            try:
                pixels = self.win.thumbnail(self.watch["monitor"])
            except (OSError, IndexError):
                return  # locked or the monitor went away: nothing to compare this time
            if self.quiet.feed(pixels, now):
                self.agents.add(agents._event("screen", "needs_you", "Screen", "The screen went quiet: maybe waiting for you"))

    # --- agent awareness ---
    def agent_event(self, body) -> dict:
        """From an agent's hook on this PC (127.0.0.1 only)."""
        event = agents.from_hook(body)
        if not event:
            raise ApiError(400, BAD)
        return {"ok": True, "id": self.agents.add(event)["id"]}

    def set_awake(self, body) -> dict:
        on = _body(body).get("on")
        if not isinstance(on, bool):
            raise ApiError(400, BAD)
        self.awake_on = on
        return {"on": on}

    def set_watch(self, body) -> dict:
        body = _body(body)
        on, m = body.get("on"), body.get("monitor", 0)
        if not isinstance(on, bool) or isinstance(m, bool) or not isinstance(m, int) or not 0 <= m < len(self.win.monitors()):
            raise ApiError(400, BAD)
        self.watch = {"monitor": m} if on else None
        self.quiet = agents.QuietWatch()
        return {"watch": self.watch}

    def key(self, body) -> None:
        """{"keys": ["ctrl", "shift", "p"]} (any chord from the vocabulary) or {"key": name} (a single key or a 1.0
        shortcut name)."""
        body = _body(body)
        if "keys" in body:
            vks = chord(body["keys"])
            if not vks:
                raise ApiError(400, BAD)
            chords = [vks]
        else:
            name = body.get("key")
            if not isinstance(name, str) or name not in KEYS:
                raise ApiError(400, BAD)
            chords = KEYS[name]
        self._touch()
        with _delivered():
            self.win.send_chords(chords)

    def mouse(self, body) -> None:
        body = _body(body)
        if not body or not set(body) <= MOUSE_FIELDS:
            raise ApiError(400, BAD)
        move = "dx" in body or "dy" in body
        click, button, mods = body.get("click"), body.get("button"), body.get("mods", [])
        if "click" in body and click not in BUTTONS:
            raise ApiError(400, BAD)
        if "button" in body and (button not in BUTTONS or not isinstance(body.get("down"), bool)):
            raise ApiError(400, BAD)
        if not (isinstance(mods, list) and all(m in MODIFIERS for m in mods) and len(set(mods)) == len(mods)):
            raise ApiError(400, BAD)
        if not (move or click or button or {"scroll", "wheel", "hwheel", "to"} & set(body)):
            raise ApiError(400, BAD)
        dx, dy = (_num(body.get("dx", 0), -500, 500), _num(body.get("dy", 0), -500, 500)) if move else (0, 0)
        scroll = _num(body["scroll"], -20, 20) if "scroll" in body else 0
        wheel = _num(body["wheel"], -2400, 2400) if "wheel" in body else 0  # raw units: 120 = one notch
        hwheel = _num(body["hwheel"], -2400, 2400) if "hwheel" in body else 0
        to = body.get("to")
        if "to" in body:  # direct touch: an exact virtual-desktop pixel, kept on the monitors
            if not (isinstance(to, list) and len(to) == 2):
                raise ApiError(400, BAD)
            mons = self.win.monitors()
            to = (_num(to[0], min(m["x"] for m in mons), max(m["x"] + m["w"] for m in mons) - 1),
                  _num(to[1], min(m["y"] for m in mons), max(m["y"] + m["h"] for m in mons) - 1))
        self._touch()
        with _delivered():
            if to:
                self.win.mouse_to(*to)
            if move:
                self.win.mouse_move(dx, dy)
            if scroll:
                self.win.mouse_scroll(scroll)
            if wheel:
                self.win.mouse_wheel(wheel)
            if hwheel:
                self.win.mouse_wheel(hwheel, horizontal=True)
            if button:
                self.win.mouse_button(button, body["down"])
                (self.held.add if body["down"] else self.held.discard)(button)
            if click:
                self.win.mouse_click(click, tuple(MODIFIERS[m] for m in mods))

    def text(self, body) -> None:
        text = _body(body).get("text")
        if not isinstance(text, str) or not 1 <= len(text) <= 500:
            raise ApiError(400, BAD)
        self._touch()
        with _delivered():
            self.win.type_text(text)

    def paste(self, body) -> dict:
        """A whole prompt at once: onto the clipboard, Ctrl+V, Enter if asked, and the old clipboard text back after.
        With "exe", nothing happens unless that app is still in front (the phone saw it when the user started typing)."""
        body = _body(body)
        text, enter, exe = body.get("text"), body.get("enter", False), body.get("exe")
        if not isinstance(text, str) or not 1 <= len(text) <= MAX_PASTE or not isinstance(enter, bool):
            raise ApiError(400, BAD)
        if exe is not None and not isinstance(exe, str):
            raise ApiError(400, BAD)
        self._touch()
        with _delivered():
            if exe and (self.win.foreground().get("exe") or "").lower() != exe.lower():
                raise ApiError(409, FOCUS_CHANGED)
            before = self.win.get_clipboard_text()
            self.win.set_clipboard_text(text)
            self.win.send_chords([chord(["ctrl", "v"])])
            if enter:
                self.win.send_chords([chord(["enter"])])
        if before is not None:
            self.later(RESTORE_S, lambda: self._restore(before))
        return {"ok": True}

    def _restore(self, text: str) -> None:
        try:
            self.win.set_clipboard_text(text)
        except OSError:
            log.warning("could not put the old clipboard text back")

    def macro(self, body) -> dict:
        """A button from layouts.json, by page id and index: its checked steps run in order."""
        body = _body(body)
        page, index = body.get("page"), body.get("button")
        found = next((p for p in self.pages() if p["id"] == page), None)
        if not found or isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(found["buttons"]):
            raise ApiError(404, "No such button")
        self._touch()
        with _delivered():
            layouts.run(found["buttons"][index]["steps"], self.win, self.sleep)
        return {"ok": True}

    def action(self, body) -> dict:
        wanted = _body(body).get("id")
        found = next((a for a in actions.load(self.actions_path) if a["id"] == wanted), None)
        if not found:
            raise ApiError(404, "No such quick action")
        return self.run_action(found)
