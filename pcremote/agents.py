"""Agent awareness: what the agents' own hooks say (Claude Code, Codex, anything that POSTs), plus a screen-quiet
detector for agents without hooks, kept as a short timeline for the phone and, if the owner set it up, pushed to ntfy.
Only 127.0.0.1 may post events. ntfy never gets commands, the agent's text, file paths or addresses."""
import collections
import json
import logging
import re
import secrets
import threading
import time
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

KINDS = ("needs_you", "done", "info")
MAX_EVENTS = 50
TOPIC = re.compile(r"^[A-Za-z0-9_-]{16,64}$")  # a long random topic: public ntfy topics are readable by anyone who guesses
PUSH_TEXT = {"needs_you": "needs you", "done": "is done", "info": "says something"}


def _project(cwd) -> str:
    """The last folder name of a path, as a short label ("my-project"), from either kind of slash."""
    return re.split(r"[\\/]", cwd.rstrip("\\/"))[-1][:60] if isinstance(cwd, str) and cwd.strip("\\/") else ""


def _event(source: str, kind: str, title: str, message) -> dict:
    return {"source": source, "kind": kind, "title": title, "message": str(message or "")[:300]}


def from_hook(body) -> dict | None:
    """A Claude Code hook payload (Notification, Stop, PermissionRequest) or PC Remote's own shape
    {"source", "kind", "title", "message"} → an event; None for anything else."""
    if not isinstance(body, dict):
        return None
    name, project = body.get("hook_event_name"), _project(body.get("cwd"))
    if name == "Notification":
        kind = "done" if body.get("notification_type") == "agent_completed" else "needs_you"
        return _event("claude", kind, project, body.get("message") or "Claude needs you")
    if name == "Stop":
        return _event("claude", "done", project, body.get("last_assistant_message") or "Finished")
    if name == "PermissionRequest":
        return _event("claude", "needs_you", project, f"Permission: {str(body.get('tool_name') or 'a tool')[:40]}")
    if "kind" in body:
        kind = body["kind"] if body["kind"] in KINDS else "info"
        return _event(str(body.get("source") or "agent")[:20], kind, str(body.get("title") or "")[:60],
                      body.get("message"))
    return None


def _post_ntfy(server: str, topic: str, title: str, priority: str, tag: str) -> None:
    req = urllib.request.Request(f"{server.rstrip('/')}/{topic}", data=title.encode("utf-8"), method="POST",
                                 headers={"Title": "PC Remote", "Priority": priority, "Tags": tag})
    try:
        urllib.request.urlopen(req, timeout=5).close()
    except OSError as e:
        log.warning("ntfy push failed: %s", e)


class Agents:
    def __init__(self, *, notify_path: Path | None = None, clock=time.time, push=_post_ntfy):
        self.notify_path, self.clock, self.push = notify_path, clock, push
        self.events: collections.deque = collections.deque(maxlen=MAX_EVENTS)
        self.seq, self.boot = 0, secrets.token_hex(4)  # boot: the phone forgets "seen" when the server restarted
        self.lock = threading.Lock()

    def add(self, event: dict) -> dict:
        with self.lock:
            self.seq += 1
            event = {**event, "id": self.seq, "at": self.clock()}
            self.events.append(event)
        self._notify(event)
        return event

    def recent(self, n: int = 20) -> list[dict]:
        with self.lock:
            return list(self.events)[-n:][::-1]

    def ntfy(self) -> dict | None:
        """data/notify.json {"ntfy": {"topic": "<16+ random characters>", "server": "https://ntfy.sh"}}; off when
        missing or invalid. Read on every event, so turning it on needs no restart."""
        if not self.notify_path:
            return None
        try:
            cfg = json.loads(Path(self.notify_path).read_text(encoding="utf-8")).get("ntfy") or {}
        except (OSError, ValueError, AttributeError):
            return None
        server, topic = cfg.get("server", "https://ntfy.sh"), cfg.get("topic")
        if cfg.get("enabled", True) is not True or not isinstance(topic, str) or not TOPIC.match(topic):
            return None
        if not isinstance(server, str) or not server.startswith("https://"):
            return None
        return {"server": server, "topic": topic}

    def _notify(self, event: dict) -> None:
        cfg = self.ntfy()
        if not cfg:
            return
        # Only "<project> needs you" / "is done": never the agent's text, which can hold code, paths or commands.
        title = f"{event['title'] or event['source']} {PUSH_TEXT[event['kind']]}"
        priority, tag = ("high", "bell") if event["kind"] == "needs_you" else ("default", "white_check_mark")
        threading.Thread(target=self.push, args=(cfg["server"], cfg["topic"], title, priority, tag), daemon=True).start()


class QuietWatch:
    """"Busy, then still": the screen kept changing for BUSY_S, then stopped for QUIET_S → it fires once (an agent that
    stopped to wait for you). Small changes such as a blinking caret stay under the threshold. Re-arms when busy."""
    BUSY_S, QUIET_S, THRESHOLD = 4.0, 10.0, 1.0

    def __init__(self):
        self.last: bytes | None = None
        self.busy_since: float | None = None
        self.still_since: float | None = None

    @staticmethod
    def difference(a: bytes, b: bytes) -> float:
        """Mean absolute difference per byte of two equally sized pictures (0–255)."""
        if len(a) != len(b) or not a:
            return 255.0
        return sum(abs(x - y) for x, y in zip(a, b)) / len(a)

    def feed(self, pixels: bytes, now: float) -> bool:
        last, self.last = self.last, pixels
        if last is None:
            return False
        if self.difference(last, pixels) > self.THRESHOLD:
            if self.busy_since is None:
                self.busy_since = now
            self.still_since = None
            return False
        if self.busy_since is None:
            return False
        if self.still_since is None:
            self.still_since = now
        if now - self.still_since < self.QUIET_S:
            return False
        fired = self.still_since - self.busy_since >= self.BUSY_S  # a single blip isn't "busy"
        self.busy_since = self.still_since = None
        return fired
