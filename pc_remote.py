"""PC Remote (Tailscale): `python pc_remote.py` runs the server in this terminal and opens the dashboard (QR code,
Tailscale state) in a normal browser tab on http://127.0.0.1:4970. Ctrl+C, or closing the terminal, stops it.
Phones come through Tailscale only: from anywhere, never from the LAN or the internet."""
import argparse
import ctypes
import logging
import sys
import threading
import traceback
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

from pcremote.api import Api
from pcremote.auth import Pairing
from pcremote.agents import Agents
from pcremote.network import Tailscale
from pcremote.server import VpnListener, make_server

ROOT = Path(__file__).resolve().parent


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="pc_remote", description="Control this PC from your phone, only through Tailscale.")
    p.add_argument("--port", type=int, default=Tailscale.port)
    p.add_argument("--data", type=Path, default=ROOT / "data", help="where paired phones are kept (default ./data)")
    p.add_argument("--no-browser", action="store_true", help="do not open the dashboard tab")
    return p.parse_args(argv)


def build(args, win=None):
    """The 127.0.0.1 server (dashboard) and the watcher that serves phones on the Tailscale address only."""
    if win is None:
        from pcremote.win import Win  # Windows only; tests hand in a stand-in
        win = Win()
    network = Tailscale(win)
    api = Api(win=win, network=network, pairing=Pairing(args.data / "paired.json", max_age=network.max_age),
              actions_path=ROOT / "actions.json", layouts_path=ROOT / "layouts.json", port=args.port,
              agents_hub=Agents(notify_path=args.data / "notify.json"),
              user_layouts_path=args.data / "layouts.json")
    srv = make_server(api, root=ROOT, port=args.port)
    api.port = srv.server_address[1]  # the QR address carries the port really bound
    return srv, VpnListener(srv, lambda: network.address()[0])


def setup_logging(data: Path) -> None:
    """The console, plus a rotating file in the data folder (pc-remote.log, at most 3 x 1 MB)."""
    data.mkdir(parents=True, exist_ok=True)
    to_file = RotatingFileHandler(data / "pc-remote.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    to_file.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(to_file)
    root.addHandler(console)


def no_quick_edit() -> None:
    """A click in the console window (QuickEdit) pauses every thread that writes to it, the server included."""
    if sys.platform != "win32":
        return
    k = ctypes.WinDLL("kernel32")
    k.GetStdHandle.restype = ctypes.c_void_p
    handle, mode = k.GetStdHandle(-10), ctypes.c_uint32()  # STD_INPUT_HANDLE
    if k.GetConsoleMode(ctypes.c_void_p(handle), ctypes.byref(mode)):
        k.SetConsoleMode(ctypes.c_void_p(handle), (mode.value | 0x80) & ~0x40)  # EXTENDED_FLAGS on, QUICK_EDIT off


def tick(api, stopped: threading.Event) -> None:
    """Every 2 s: let go of a mouse button a phone held and then went quiet about (Api.tick)."""
    while not stopped.wait(2):
        api.tick()


def main(argv=None) -> int:
    args = parse_args(argv)
    url = f"http://127.0.0.1:{args.port}/"
    try:
        srv, vpn = build(args)
    except OSError as e:  # the port is taken: most likely PC Remote already runs, so show that one
        print(f"PC Remote could not use port {args.port} ({e}). It is probably running already: opening {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 1
    setup_logging(args.data)
    no_quick_edit()
    watcher = threading.Thread(target=vpn.run, daemon=True)
    watcher.start()
    threading.Thread(target=tick, args=(srv.api, vpn.stopped), daemon=True).start()
    print(f"PC Remote Plus is running. Dashboard: {url}\nScan the QR code there with your phone, with Tailscale on.\n"
          "Ctrl+C or closing this window stops it.\n", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("Stopping PC Remote ...")
    finally:
        vpn.stopped.set()
        watcher.join(timeout=5)  # run() closes the phone listener on its way out
        srv.server_close()
    print("Stopped.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # started by a double-click: keep the window open long enough to read why
        traceback.print_exc()
        if sys.stdin and sys.stdin.isatty():
            input("Press Enter to close.")
        sys.exit(1)
