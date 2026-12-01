"""Tell PC Remote what an agent is doing, from the agent's own hook. Standard library only.

Claude Code (command hook, the event JSON arrives on stdin):  py -3 <path>/tools/agent_notify.py
Codex CLI (notify = [...] in config.toml, the JSON is the last argument): the same command.
Anything else: pipe {"source": "my-agent", "kind": "needs_you" | "done" | "info", "title": "...", "message": "..."}.

It posts to 127.0.0.1 on PC Remote's ports (PC_REMOTE_PORTS, default "4970,4971") and always exits 0 quietly, so an
agent is never blocked or slowed when PC Remote isn't running."""
import json
import os
import sys
import urllib.request

PORTS = [p for p in os.environ.get("PC_REMOTE_PORTS", "4970,4971").split(",") if p.strip().isdigit()]


def event(raw: str) -> dict | None:
    try:
        body = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    if body.get("type") == "agent-turn-complete":  # Codex's notify payload
        return {"source": "codex", "kind": "done", "title": os.path.basename(os.getcwd()), "message": "Turn complete"}
    return body  # Claude Code's hook JSON, or PC Remote's own shape: the server reads both


def post(body: dict) -> None:
    data = json.dumps(body).encode("utf-8")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 127.0.0.1 never via a proxy
    for port in PORTS:
        req = urllib.request.Request(f"http://127.0.0.1:{port.strip()}/agent/event", data=data, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            opener.open(req, timeout=2).close()
        except OSError:
            pass  # that version isn't running


def main() -> int:
    raw = sys.argv[-1] if len(sys.argv) > 1 else sys.stdin.read()
    body = event(raw)
    if body:
        post(body)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # never fail an agent's hook
        sys.exit(0)
