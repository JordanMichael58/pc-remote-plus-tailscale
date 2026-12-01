"""A pretend Windows PC for the tests: it records input instead of sending it, and has two monitors."""

FRAME = b"\xff\xd8fake-jpeg\xff\xd9"


class FakeWin:
    def __init__(self):
        self.calls: list[tuple] = []
        self.vpn: str | None = "100.64.0.1"
        self.state: str | None = "Running"
        self.lan: str | None = "192.168.1.21"
        self.category: str | None = "Private"
        self.locked = False  # True: the screen can't be read and input is refused, like a locked PC or a UAC prompt
        self.clipboard: str | None = "what was copied before"
        self.pixels = bytes(64 * 36 * 4)  # what thumbnail() shows: change it to make the screen "busy"
        self.version = 1  # the picture's hash in grab_rect(): bump it to make the screen change
        self.cursor = (100, 100)
        self.wins = [{"hwnd": 101, "title": "Terminal", "exe": "WindowsTerminal.exe", "minimized": False},
                     {"hwnd": 202, "title": "Docs", "exe": "chrome.exe", "minimized": True}]
        self.rects = {101: (100, 50, 800, 600)}  # minimized windows have none
        self.front = {"exe": "WindowsTerminal.exe", "title": "agent", "elevated": False}
        self.screens = [{"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True},
                        {"x": 1920, "y": 0, "w": 2560, "h": 1440, "primary": False}]

    def _input(self, *call):
        if self.locked:
            raise OSError("SendInput delivered 0 of 1 events")
        self.calls.append(call)

    def send_chords(self, chords):
        self._input("send_chords", [list(c) for c in chords])

    def type_text(self, text):
        self._input("type_text", text)

    def mouse_move(self, dx, dy):
        self._input("mouse_move", dx, dy)

    def mouse_click(self, button, mods=()):
        self._input("mouse_click", button, *([list(mods)] if mods else []))

    def mouse_button(self, button, down):
        self._input("mouse_button", button, down)

    def mouse_wheel(self, delta, horizontal=False):
        self._input("mouse_wheel", delta, horizontal)

    def mouse_scroll(self, dy):
        self._input("mouse_scroll", dy)

    def get_clipboard_text(self):
        return self.clipboard

    def set_clipboard_text(self, text):
        self._input("set_clipboard_text", text)
        self.clipboard = text

    vol = {"level": 40, "mute": False}
    apps_list = [{"name": "Notepad", "path": r"C:\Start\Notepad.lnk"}, {"name": "Visual Studio Code", "path": r"C:\Start\Code.lnk"}]

    def volume(self):
        return dict(self.vol)

    def set_volume(self, level=None, mute=None):
        self._input("set_volume", level, mute)
        self.vol = {"level": self.vol["level"] if level is None else level, "mute": self.vol["mute"] if mute is None else mute}

    def start_apps(self):
        return [dict(a) for a in self.apps_list]

    def launch(self, path):
        self._input("launch", path)

    def release_all(self):
        self._input("release_all")

    def foreground(self):
        return dict(self.front)

    def monitors(self):
        return list(self.screens)

    def grab(self, index, *, max_w=1280, quality=60):
        if self.locked:
            raise OSError("no screen to capture")
        self.calls.append(("grab", index, max_w, quality))
        return FRAME

    def grab_rect(self, rect, *, max_w=1280, quality=60, cursor=False, unless=None):
        if self.locked:
            raise OSError("no screen to capture")
        self.calls.append(("grab_rect", tuple(rect), max_w, quality, cursor))
        return (None if self.version == unless else FRAME), self.version

    def cursor_pos(self):
        return self.cursor

    def mouse_to(self, x, y):
        self._input("mouse_to", x, y)

    def windows(self):
        return [dict(w) for w in self.wins]

    def window_rect(self, hwnd):
        return self.rects.get(hwnd)

    def window_action(self, hwnd, action):
        self._input("window_action", hwnd, action)

    def stats(self):
        return {"cpu": 12, "ram": 40, "ram_total_gb": 16.0}

    def tailscale(self):
        return self.vpn, self.state

    def vpn_ip(self):
        return self.vpn

    def lan_ip(self):
        return self.lan

    def thumbnail(self, index, width=64):
        if self.locked:
            raise OSError("no screen to capture")
        return self.pixels

    def keep_awake(self, on):
        self.calls.append(("keep_awake", on))

    def network_category(self, ip):
        self.calls.append(("network_category", ip))
        return self.category
