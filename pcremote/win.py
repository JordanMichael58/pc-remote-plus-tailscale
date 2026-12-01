"""The real Windows PC: SendInput, screen frames (GDI capture, GDI+ JPEG), monitors, CPU/RAM and the Tailscale
check. ctypes only, no packages (nothing for pip to fetch, no unsigned .pyd for Smart App Control to block)."""
import ctypes
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import uuid
import zlib
from ctypes import wintypes

from .auth import TAILNET
from .keys import EXTENDED, VK_MENU as VK_MENU_KEY, VK_RETURN

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32")
gdiplus = ctypes.WinDLL("gdiplus")
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
MOUSEEVENTF_MOVE, MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x1, 0x800, 0x1000
MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x8000, 0x4000
SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, WM_CLOSE = 3, 6, 9, 0x0010
GWL_EXSTYLE, WS_EX_TOOLWINDOW, GW_OWNER = -20, 0x00000080, 4
DWMWA_EXTENDED_FRAME_BOUNDS, DWMWA_CLOAKED = 9, 14
WINDOW_ACTIONS = ("focus", "minimize", "maximize", "restore", "close")
# name → (down flag, up flag, mouseData): the X buttons are "back" (XBUTTON1) and "forward" (XBUTTON2)
MOUSE_BUTTONS = {"left": (0x2, 0x4, 0), "right": (0x8, 0x10, 0), "middle": (0x20, 0x40, 0),
                 "back": (0x80, 0x100, 1), "forward": (0x80, 0x100, 2)}
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
SRCCOPY, CAPTUREBLT, HALFTONE = 0x00CC0020, 0x40000000, 4
CURSOR_SHOWING, DI_NORMAL, MONITORINFOF_PRIMARY = 0x1, 0x3, 0x1
STREAM_SEEK_CUR = 1
CREATE_NO_WINDOW = 0x08000000
PROCESS_QUERY_LIMITED_INFORMATION, TOKEN_QUERY, TOKEN_ELEVATION_CLASS = 0x1000, 0x0008, 20
# What release_all lets go of: L/R Shift, Ctrl, Alt, Win, and the left, right and middle mouse buttons.
HELD_KEYS = (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C)
HELD_EXTENDED = {0xA3, 0xA5, 0x5B, 0x5C}
HELD_BUTTONS = {0x01: 0x0004, 0x02: 0x0010, 0x04: 0x0040}  # VK → MOUSEEVENTF_*UP
ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x00000001, 0x00000002
DIB_RGB_COLORS = 0
ULONG_PTR = wintypes.WPARAM
TAILSCALE_PROBE = ("100.100.100.100", 1)  # Tailscale's own service address: only the tunnel routes it
JPEG_CLSID = uuid.UUID("557CF401-1A04-11D3-9A73-0000F81EF32E")
QUALITY_GUID = uuid.UUID("1D5BE4B5-FA4A-452D-9CDD-5DB35105E7EB")


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hCursor", wintypes.HANDLE),
                ("ptScreenPos", wintypes.POINT)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD)] + [
        (n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                          "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class EncoderParameter(ctypes.Structure):
    _fields_ = [("Guid", GUID), ("NumberOfValues", wintypes.ULONG), ("Type", wintypes.ULONG), ("Value", ctypes.c_void_p)]


class EncoderParameters(ctypes.Structure):
    _fields_ = [("Count", wintypes.UINT), ("Parameter", EncoderParameter * 1)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [("GdiplusVersion", ctypes.c_uint32), ("DebugEventCallback", ctypes.c_void_p),
                ("SuppressBackgroundThread", wintypes.BOOL), ("SuppressExternalCodecs", wintypes.BOOL)]


MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                     wintypes.LPARAM)


def _sig(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = restype, list(argtypes)
    return fn


_P = ctypes.POINTER
SendInput = _sig(user32, "SendInput", wintypes.UINT, wintypes.UINT, _P(INPUT), ctypes.c_int)
GetDC = _sig(user32, "GetDC", wintypes.HDC, wintypes.HWND)
ReleaseDC = _sig(user32, "ReleaseDC", ctypes.c_int, wintypes.HWND, wintypes.HDC)
EnumDisplayMonitors = _sig(user32, "EnumDisplayMonitors", wintypes.BOOL, wintypes.HDC, _P(wintypes.RECT),
                           MONITORENUMPROC, wintypes.LPARAM)
GetMonitorInfoW = _sig(user32, "GetMonitorInfoW", wintypes.BOOL, wintypes.HMONITOR, _P(MONITORINFO))
GetCursorInfo = _sig(user32, "GetCursorInfo", wintypes.BOOL, _P(CURSORINFO))
GetIconInfo = _sig(user32, "GetIconInfo", wintypes.BOOL, wintypes.HICON, _P(ICONINFO))
DrawIconEx = _sig(user32, "DrawIconEx", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HICON,
                  ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.HBRUSH, wintypes.UINT)
CreateCompatibleDC = _sig(gdi32, "CreateCompatibleDC", wintypes.HDC, wintypes.HDC)
CreateCompatibleBitmap = _sig(gdi32, "CreateCompatibleBitmap", wintypes.HBITMAP, wintypes.HDC, ctypes.c_int, ctypes.c_int)
SelectObject = _sig(gdi32, "SelectObject", wintypes.HGDIOBJ, wintypes.HDC, wintypes.HGDIOBJ)
SetStretchBltMode = _sig(gdi32, "SetStretchBltMode", ctypes.c_int, wintypes.HDC, ctypes.c_int)
SetBrushOrgEx = _sig(gdi32, "SetBrushOrgEx", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, _P(wintypes.POINT))
StretchBlt = _sig(gdi32, "StretchBlt", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                  ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.DWORD)
DeleteObject = _sig(gdi32, "DeleteObject", wintypes.BOOL, wintypes.HGDIOBJ)
DeleteDC = _sig(gdi32, "DeleteDC", wintypes.BOOL, wintypes.HDC)
GlobalMemoryStatusEx = _sig(kernel32, "GlobalMemoryStatusEx", wintypes.BOOL, _P(MEMORYSTATUSEX))
GetSystemTimes = _sig(kernel32, "GetSystemTimes", wintypes.BOOL, *[_P(ctypes.c_ulonglong)] * 3)
GlobalLock = _sig(kernel32, "GlobalLock", ctypes.c_void_p, wintypes.HGLOBAL)
GlobalUnlock = _sig(kernel32, "GlobalUnlock", wintypes.BOOL, wintypes.HGLOBAL)
GlobalAlloc = _sig(kernel32, "GlobalAlloc", wintypes.HGLOBAL, wintypes.UINT, ctypes.c_size_t)
GlobalFree = _sig(kernel32, "GlobalFree", wintypes.HGLOBAL, wintypes.HGLOBAL)
OpenClipboard = _sig(user32, "OpenClipboard", wintypes.BOOL, wintypes.HWND)
CloseClipboard = _sig(user32, "CloseClipboard", wintypes.BOOL)
EmptyClipboard = _sig(user32, "EmptyClipboard", wintypes.BOOL)
IsClipboardFormatAvailable = _sig(user32, "IsClipboardFormatAvailable", wintypes.BOOL, wintypes.UINT)
GetClipboardData = _sig(user32, "GetClipboardData", wintypes.HANDLE, wintypes.UINT)
SetClipboardData = _sig(user32, "SetClipboardData", wintypes.HANDLE, wintypes.UINT, wintypes.HANDLE)
CreateStreamOnHGlobal = _sig(ole32, "CreateStreamOnHGlobal", ctypes.c_long, wintypes.HGLOBAL, wintypes.BOOL,
                             _P(ctypes.c_void_p))
GetHGlobalFromStream = _sig(ole32, "GetHGlobalFromStream", ctypes.c_long, ctypes.c_void_p, _P(wintypes.HGLOBAL))
GdiplusStartup = _sig(gdiplus, "GdiplusStartup", ctypes.c_int, _P(ULONG_PTR), _P(GdiplusStartupInput), ctypes.c_void_p)
GdipCreateBitmapFromHBITMAP = _sig(gdiplus, "GdipCreateBitmapFromHBITMAP", ctypes.c_int, wintypes.HBITMAP,
                                   wintypes.HPALETTE, _P(ctypes.c_void_p))
GdipSaveImageToStream = _sig(gdiplus, "GdipSaveImageToStream", ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                             _P(GUID), _P(EncoderParameters))
GdipDisposeImage = _sig(gdiplus, "GdipDisposeImage", ctypes.c_int, ctypes.c_void_p)
GetDIBits = _sig(gdi32, "GetDIBits", ctypes.c_int, wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                 ctypes.c_void_p, _P(BITMAPINFOHEADER), wintypes.UINT)
SetThreadExecutionState = _sig(kernel32, "SetThreadExecutionState", wintypes.DWORD, wintypes.DWORD)
dwmapi = ctypes.WinDLL("dwmapi")
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
GetCursorPos = _sig(user32, "GetCursorPos", wintypes.BOOL, _P(wintypes.POINT))
EnumWindows = _sig(user32, "EnumWindows", wintypes.BOOL, WNDENUMPROC, wintypes.LPARAM)
IsWindow = _sig(user32, "IsWindow", wintypes.BOOL, wintypes.HWND)
IsWindowVisible = _sig(user32, "IsWindowVisible", wintypes.BOOL, wintypes.HWND)
IsIconic = _sig(user32, "IsIconic", wintypes.BOOL, wintypes.HWND)
GetWindow = _sig(user32, "GetWindow", wintypes.HWND, wintypes.HWND, wintypes.UINT)
GetWindowLongW = _sig(user32, "GetWindowLongW", wintypes.LONG, wintypes.HWND, ctypes.c_int)
ShowWindow = _sig(user32, "ShowWindow", wintypes.BOOL, wintypes.HWND, ctypes.c_int)
SetForegroundWindow = _sig(user32, "SetForegroundWindow", wintypes.BOOL, wintypes.HWND)
PostMessageW = _sig(user32, "PostMessageW", wintypes.BOOL, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                    wintypes.LPARAM)
DwmGetWindowAttribute = _sig(dwmapi, "DwmGetWindowAttribute", ctypes.c_long, wintypes.HWND, wintypes.DWORD,
                             ctypes.c_void_p, wintypes.DWORD)
GetAsyncKeyState = _sig(user32, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
GetForegroundWindow = _sig(user32, "GetForegroundWindow", wintypes.HWND)
GetWindowTextLengthW = _sig(user32, "GetWindowTextLengthW", ctypes.c_int, wintypes.HWND)
GetWindowTextW = _sig(user32, "GetWindowTextW", ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
GetWindowThreadProcessId = _sig(user32, "GetWindowThreadProcessId", wintypes.DWORD, wintypes.HWND, _P(wintypes.DWORD))
OpenProcess = _sig(kernel32, "OpenProcess", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
QueryFullProcessImageNameW = _sig(kernel32, "QueryFullProcessImageNameW", wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD,
                                  wintypes.LPWSTR, _P(wintypes.DWORD))
GetCurrentProcess = _sig(kernel32, "GetCurrentProcess", wintypes.HANDLE)
CloseHandle = _sig(kernel32, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
OpenProcessToken = _sig(advapi32, "OpenProcessToken", wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD, _P(wintypes.HANDLE))
GetTokenInformation = _sig(advapi32, "GetTokenInformation", wintypes.BOOL, wintypes.HANDLE, ctypes.c_int,
                           ctypes.c_void_p, wintypes.DWORD, _P(wintypes.DWORD))


def _guid(u: uuid.UUID) -> GUID:
    return GUID.from_buffer_copy(u.bytes_le)


def _check(status: int, what: str) -> None:
    if status:  # GDI+ Status and COM HRESULT: 0 is success
        raise OSError(f"{what} failed ({status & 0xFFFFFFFF:#x})")


def _com(obj: ctypes.c_void_p, index: int, restype, *argtypes):
    """Method number `index` of a COM object's vtable (IStream: 2 Release, 5 Seek)."""
    vtbl = ctypes.cast(obj, _P(_P(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


def _down(vk: int) -> INPUT:
    return _key(vk, flags=KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0)


def _up(vk: int) -> INPUT:
    return _key(vk, flags=KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0))


def _open_clipboard() -> None:
    for _ in range(25):  # another program may hold it for a moment
        if OpenClipboard(None):
            return
        time.sleep(0.02)
    raise OSError("the clipboard is busy")


def _key(vk=0, scan=0, flags=0) -> INPUT:
    return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags)))


def _mouse(dx=0, dy=0, data=0, flags=0) -> INPUT:
    return INPUT(type=INPUT_MOUSE,
                 u=_INPUTUNION(mi=MOUSEINPUT(dx=dx, dy=dy, mouseData=data & 0xFFFFFFFF, dwFlags=flags)))


def _route_ip(probe) -> str | None:
    """The local address a packet to `probe` would leave from. A UDP connect sends nothing; it only asks the routes."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(probe)
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def _send(inputs: list[INPUT]) -> None:
    if inputs:
        arr = (INPUT * len(inputs))(*inputs)
        sent = SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
        if sent != len(inputs):  # blocked (another desktop is active); UIPI blocks silently, see foreground()
            raise OSError(f"SendInput delivered {sent} of {len(inputs)} events")


def _process_of(hwnd) -> tuple[str | None, bool]:
    """(program file name, runs elevated) of a window's process. A process we may not even query runs above us."""
    pid = wintypes.DWORD()
    GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe, elevated = None, True
    process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if process:
        try:
            size, path = wintypes.DWORD(1024), ctypes.create_unicode_buffer(1024)
            if QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                exe = path.value.rsplit("\\", 1)[-1]
            elevated = _token_elevated(process)
        finally:
            CloseHandle(process)
    return exe, elevated


def _title(hwnd) -> str:
    n = GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _token_elevated(process) -> bool:
    """Whether a process runs elevated. A token we may not even open belongs to a higher integrity level."""
    token = wintypes.HANDLE()
    if not OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
        return True
    try:
        value, size = wintypes.DWORD(), wintypes.DWORD()
        ok = GetTokenInformation(token, TOKEN_ELEVATION_CLASS, ctypes.byref(value), 4, ctypes.byref(size))
        return bool(ok and value.value)
    finally:
        CloseHandle(token)


from .wintools import Tools  # noqa: E402 - it uses the helpers above


class Win(Tools):
    def __init__(self):
        try:  # per-monitor DPI awareness: monitor rects, the capture and the cursor are real pixels on a scaled screen
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            user32.SetProcessDPIAware()
        token = ULONG_PTR()
        _check(GdiplusStartup(ctypes.byref(token), ctypes.byref(GdiplusStartupInput(1, None, False, False)), None),
               "GdiplusStartup")
        self._lock = threading.Lock()
        self._cpu_last = self._cpu_times()
        self._self_elevated = _token_elevated(GetCurrentProcess())

    # --- input ---
    def send_chords(self, chords) -> None:
        for chord in chords:
            down = [_key(vk, flags=KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0) for vk in chord]
            up = [_key(vk, flags=KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0))
                  for vk in reversed(chord)]
            _send(down + up)

    def type_text(self, text: str) -> None:
        inputs = []
        for ch in text:
            if ch == "\n":
                inputs += [_key(VK_RETURN), _key(VK_RETURN, flags=KEYEVENTF_KEYUP)]
                continue
            data = ch.encode("utf-16-le")
            for i in range(0, len(data), 2):
                unit = int.from_bytes(data[i:i + 2], "little")
                inputs += [_key(scan=unit, flags=KEYEVENTF_UNICODE),
                           _key(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
        _send(inputs)

    def mouse_move(self, dx: int, dy: int) -> None:
        _send([_mouse(dx=dx, dy=dy, flags=MOUSEEVENTF_MOVE)])

    def mouse_click(self, button: str, mods=()) -> None:
        """One click, with modifiers (key codes) held around it: Ctrl+click, Shift+click."""
        down, up, data = MOUSE_BUTTONS[button]
        _send([_down(vk) for vk in mods] + [_mouse(data=data, flags=down), _mouse(data=data, flags=up)]
              + [_up(vk) for vk in reversed(mods)])

    def mouse_button(self, button: str, down: bool) -> None:
        """Press or release one button on its own (drag, drag-lock)."""
        pressed, released, data = MOUSE_BUTTONS[button]
        _send([_mouse(data=data, flags=pressed if down else released)])

    def mouse_wheel(self, delta: int, horizontal: bool = False) -> None:
        """Wheel in raw units (120 = one notch); smaller steps scroll smoothly where apps support it."""
        _send([_mouse(data=delta, flags=MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL)])

    # --- the clipboard (prompt paste) ---
    def get_clipboard_text(self) -> str | None:
        _open_clipboard()
        try:
            if not IsClipboardFormatAvailable(CF_UNICODETEXT):
                return None
            handle = GetClipboardData(CF_UNICODETEXT)
            p = GlobalLock(handle) if handle else None
            if not p:
                return None
            try:
                return ctypes.wstring_at(p)
            finally:
                GlobalUnlock(handle)
        finally:
            CloseClipboard()

    def set_clipboard_text(self, text: str) -> None:
        data = text.encode("utf-16-le") + b"\0\0"
        handle = GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            raise OSError("GlobalAlloc failed")
        owned = False  # once SetClipboardData takes it, the memory is the clipboard's
        try:
            p = GlobalLock(handle)
            if not p:
                raise OSError("GlobalLock failed")
            ctypes.memmove(p, data, len(data))
            GlobalUnlock(handle)
            _open_clipboard()
            try:
                EmptyClipboard()
                owned = bool(SetClipboardData(CF_UNICODETEXT, handle))
                if not owned:
                    raise OSError("SetClipboardData failed")
            finally:
                CloseClipboard()
        finally:
            if not owned:
                GlobalFree(handle)

    def mouse_scroll(self, dy: int) -> None:
        _send([_mouse(data=dy * 120, flags=MOUSEEVENTF_WHEEL)])

    def release_all(self) -> None:
        """Key-up for every modifier and mouse button that is down right now, and nothing else (a lone Win key-up
        could open the Start menu)."""
        ups = [_key(vk, flags=KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in HELD_EXTENDED else 0))
               for vk in HELD_KEYS if GetAsyncKeyState(vk) & 0x8000]
        ups += [_mouse(flags=up) for vk, up in HELD_BUTTONS.items() if GetAsyncKeyState(vk) & 0x8000]
        _send(ups)

    def foreground(self) -> dict:
        """The window in front: its program's file name, its title, and whether it runs elevated above PC Remote
        (Windows then drops our input without an error)."""
        hwnd = GetForegroundWindow()
        if not hwnd:
            return {"exe": None, "title": "", "elevated": False}
        n = GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(n + 1)
        GetWindowTextW(hwnd, title, n + 1)
        exe, elevated = _process_of(hwnd)
        return {"exe": exe, "title": title.value[:200], "elevated": elevated and not self._self_elevated}

    def network_category(self, ip: str) -> str | None:
        """Windows' profile for the network that owns this address: "Public", "Private" or "DomainAuthenticated"
        (None when unknown). ip is our own address from the routing table, never client input."""
        ipaddress.ip_address(ip)  # an address, nothing else, goes into the command
        cmd = f"(Get-NetConnectionProfile -InterfaceIndex (Get-NetIPAddress -IPAddress '{ip}').InterfaceIndex).NetworkCategory"
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True,
                               timeout=15, creationflags=CREATE_NO_WINDOW)
            return r.stdout.decode("utf-8", "replace").strip() or None
        except (OSError, subprocess.SubprocessError):
            return None

    # --- the screen ---
    def monitors(self) -> list[dict]:
        """Every monitor in real pixels, the primary one first."""
        found = []

        def visit(hmon, _hdc, _rect, _data):
            info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
            if GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcMonitor
                found.append({"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                              "primary": bool(info.dwFlags & MONITORINFOF_PRIMARY)})
            return True

        EnumDisplayMonitors(None, None, MONITORENUMPROC(visit), 0)
        return sorted(found, key=lambda m: (not m["primary"], m["x"], m["y"]))

    def grab(self, index: int, *, max_w: int = 1280, quality: int = 60) -> bytes:
        """One monitor as a JPEG, scaled down to max_w wide, with the mouse pointer drawn in."""
        mon = self.monitors()[index]
        return self.grab_rect((mon["x"], mon["y"], mon["w"], mon["h"]), max_w=max_w, quality=quality, cursor=True)[0]

    def grab_rect(self, rect, *, max_w: int = 1280, quality: int = 60, cursor: bool = False,
                  unless: int | None = None) -> tuple[bytes | None, int]:
        """(JPEG, hash) of a screen rectangle (virtual-desktop pixels) scaled to at most max_w wide. The hash covers
        the pixels without the cursor; when it equals `unless`, nothing is encoded and the JPEG is None."""
        x, y, w, h = rect
        scale = min(1.0, max_w / w)
        ow, oh = max(1, round(w * scale)), max(1, round(h * scale))
        screen = GetDC(None)
        mem = CreateCompatibleDC(screen)
        bmp = CreateCompatibleBitmap(screen, ow, oh)
        try:  # every handle is freed on every path: a failed grab (locked PC, UAC) used to leak the bitmap each time
            if not (screen and mem and bmp):
                raise OSError("no screen to capture")
            old = SelectObject(mem, bmp)
            try:
                SetStretchBltMode(mem, HALFTONE)
                SetBrushOrgEx(mem, 0, 0, None)
                if not StretchBlt(mem, 0, 0, ow, oh, screen, x, y, w, h, SRCCOPY | CAPTUREBLT):
                    raise ctypes.WinError(ctypes.get_last_error())
                info = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=ow, biHeight=-oh, biPlanes=1,
                                        biBitCount=32)
                pixels = ctypes.create_string_buffer(ow * oh * 4)
                if GetDIBits(mem, bmp, 0, oh, pixels, ctypes.byref(info), DIB_RGB_COLORS) != oh:
                    raise OSError("GetDIBits failed")
                crc = zlib.crc32(pixels.raw) ^ (ow << 16) ^ oh  # a changed size is a changed picture too
                if crc == unless:
                    return None, crc
                if cursor:
                    self._draw_cursor(mem, x, y, scale)
            finally:
                SelectObject(mem, old)  # GDI+ wants the bitmap out of every DC
            return self._jpeg(bmp, quality), crc
        finally:
            if bmp:
                DeleteObject(bmp)
            if mem:
                DeleteDC(mem)
            if screen:
                ReleaseDC(None, screen)

    def cursor_pos(self) -> tuple[int, int]:
        pt = wintypes.POINT()
        return (pt.x, pt.y) if GetCursorPos(ctypes.byref(pt)) else (-1, -1)

    def mouse_to(self, x: int, y: int) -> None:
        """Move the pointer to a virtual-desktop pixel (direct touch). SendInput wants 0–65535 over the virtual desktop."""
        mons = self.monitors()
        left, top = min(m["x"] for m in mons), min(m["y"] for m in mons)
        right, bottom = max(m["x"] + m["w"] for m in mons), max(m["y"] + m["h"] for m in mons)
        nx = round((x - left) * 65535 / max(1, right - left - 1))
        ny = round((y - top) * 65535 / max(1, bottom - top - 1))
        _send([_mouse(dx=nx, dy=ny, flags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)])

    @staticmethod
    def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
        """A window's visible bounds (DWM, without the invisible resize border), or None when it's gone or minimized."""
        if not IsWindow(hwnd) or IsIconic(hwnd):
            return None
        r = wintypes.RECT()
        if DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)):
            return None
        w, h = r.right - r.left, r.bottom - r.top
        return (r.left, r.top, w, h) if w > 0 and h > 0 else None

    def windows(self) -> list[dict]:
        """The app windows a person would see in Alt+Tab: visible, titled, not cloaked, not tool or owned windows."""
        found = []

        def visit(hwnd, _):
            if not IsWindowVisible(hwnd) or GetWindow(hwnd, GW_OWNER) or GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True
            cloaked = wintypes.DWORD()
            if not DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), 4) and cloaked.value:
                return True  # on another virtual desktop, or a hidden UWP shell window
            title = _title(hwnd)
            if title:
                exe, _ = _process_of(hwnd)
                found.append({"hwnd": hwnd, "title": title[:120], "exe": exe, "minimized": bool(IsIconic(hwnd))})
            return True

        EnumWindows(WNDENUMPROC(visit), 0)
        return found

    def window_action(self, hwnd: int, action: str) -> None:
        if action == "focus":
            if IsIconic(hwnd):
                ShowWindow(hwnd, SW_RESTORE)
            # Windows only lets the process that sent the last input take the foreground: Alt down around the switch
            _send([_key(VK_MENU_KEY)])
            try:
                SetForegroundWindow(hwnd)
            finally:
                _send([_key(VK_MENU_KEY, flags=KEYEVENTF_KEYUP)])
        elif action == "close":
            PostMessageW(hwnd, WM_CLOSE, 0, 0)
        else:
            ShowWindow(hwnd, {"minimize": SW_MINIMIZE, "maximize": SW_MAXIMIZE, "restore": SW_RESTORE}[action])

    def thumbnail(self, index: int, width: int = 64) -> bytes:
        """A tiny raw picture of one monitor (BGRA rows, no cursor) for the screen-quiet detector."""
        mon = self.monitors()[index]
        w, h = width, max(1, round(width * mon["h"] / mon["w"]))
        screen = GetDC(None)
        mem = CreateCompatibleDC(screen)
        bmp = CreateCompatibleBitmap(screen, w, h)
        try:
            if not (screen and mem and bmp):
                raise OSError("no screen to capture")
            old = SelectObject(mem, bmp)
            try:
                SetStretchBltMode(mem, HALFTONE)
                SetBrushOrgEx(mem, 0, 0, None)
                if not StretchBlt(mem, 0, 0, w, h, screen, mon["x"], mon["y"], mon["w"], mon["h"], SRCCOPY):
                    raise ctypes.WinError(ctypes.get_last_error())
            finally:
                SelectObject(mem, old)
            info = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1,
                                    biBitCount=32)
            buf = ctypes.create_string_buffer(w * h * 4)
            if GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(info), DIB_RGB_COLORS) != h:
                raise OSError("GetDIBits failed")
            return buf.raw
        finally:
            if bmp:
                DeleteObject(bmp)
            if mem:
                DeleteDC(mem)
            if screen:
                ReleaseDC(None, screen)

    @staticmethod
    def keep_awake(on: bool) -> None:
        """No sleep and no display-off while on. Per thread: always call it from the same thread (the tick)."""
        SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if on else 0))

    @staticmethod
    def _draw_cursor(dc, x: int, y: int, scale: float) -> None:
        ci = CURSORINFO(cbSize=ctypes.sizeof(CURSORINFO))
        if not GetCursorInfo(ctypes.byref(ci)) or not ci.flags & CURSOR_SHOWING:
            return
        ii = ICONINFO()
        if not GetIconInfo(ci.hCursor, ctypes.byref(ii)):
            return
        for b in (ii.hbmMask, ii.hbmColor):
            if b:
                DeleteObject(b)
        # shortcut: drawn at the standard 32 px (scaled, at least 16); a large accessibility pointer shows smaller
        size = max(16, round(32 * scale))
        k = size / 32
        DrawIconEx(dc, round((ci.ptScreenPos.x - x) * scale - ii.xHotspot * k),
                   round((ci.ptScreenPos.y - y) * scale - ii.yHotspot * k), ci.hCursor, size, size, 0, None, DI_NORMAL)

    @staticmethod
    def _jpeg(bmp, quality: int) -> bytes:
        img, stream = ctypes.c_void_p(), ctypes.c_void_p()
        _check(GdipCreateBitmapFromHBITMAP(bmp, None, ctypes.byref(img)), "GdipCreateBitmapFromHBITMAP")
        try:
            _check(CreateStreamOnHGlobal(None, True, ctypes.byref(stream)), "CreateStreamOnHGlobal")
            q = wintypes.ULONG(quality)
            params = EncoderParameters(Count=1)
            params.Parameter[0] = EncoderParameter(_guid(QUALITY_GUID), 1, 4, ctypes.cast(ctypes.pointer(q), ctypes.c_void_p))
            _check(GdipSaveImageToStream(img, stream, ctypes.byref(_guid(JPEG_CLSID)), ctypes.byref(params)), "JPEG")
            size = ctypes.c_ulonglong()  # Seek(0, CUR) right after the save = the bytes written
            seek = _com(stream, 5, ctypes.c_long, ctypes.c_longlong, wintypes.DWORD, _P(ctypes.c_ulonglong))
            _check(seek(stream, 0, STREAM_SEEK_CUR, ctypes.byref(size)), "IStream::Seek")
            hg = wintypes.HGLOBAL()
            _check(GetHGlobalFromStream(stream, ctypes.byref(hg)), "GetHGlobalFromStream")
            p = GlobalLock(hg)
            if not p:
                raise OSError("GlobalLock failed")
            try:
                return ctypes.string_at(p, size.value)
            finally:
                GlobalUnlock(hg)
        finally:
            if stream:
                _com(stream, 2, wintypes.ULONG)(stream)  # Release, which also frees the memory (fDeleteOnRelease)
            GdipDisposeImage(img)

    # --- CPU and memory ---
    @staticmethod
    def _cpu_times() -> tuple[int, int]:
        idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return idle.value, kernel.value + user.value  # kernel time includes idle time

    def stats(self) -> dict:
        """CPU % since the last call (the phone asks every few seconds), RAM % in use and the total."""
        now = self._cpu_times()
        with self._lock:
            last, self._cpu_last = self._cpu_last, now
        busy, total = (now[1] - last[1]) - (now[0] - last[0]), now[1] - last[1]
        mem = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
        GlobalMemoryStatusEx(ctypes.byref(mem))
        return {"cpu": max(0, min(100, round(100 * busy / total))) if total > 0 else 0,
                "ram": mem.dwMemoryLoad, "ram_total_gb": round(mem.ullTotalPhys / 2 ** 30, 1)}

    # --- the VPN ---
    def tailscale(self) -> tuple[str | None, str | None]:
        """(this PC's Tailscale IPv4 or None, BackendState). The address only counts while the route to Tailscale's
        service address leaves from it and `tailscale status --json` says Running (or no CLI is installed)."""
        state = self.tailscale_state()
        ip = self.tunnel_route_ip()
        up = ip is not None and ipaddress.ip_address(ip) in TAILNET and state in (None, "Running")
        return (ip if up else None), state

    def vpn_ip(self) -> str | None:
        return self.tailscale()[0]

    def tunnel_route_ip(self) -> str | None:
        """The address a packet to Tailscale's service address would leave from (a LAN address when the tunnel is down)."""
        return _route_ip(TAILSCALE_PROBE)

    def tailscale_state(self) -> str | None:
        """BackendState of `tailscale status --json` ("Running", "NeedsLogin", "Stopped" …), or None when the CLI is
        not installed: then the route check decides alone. A CLI that fails (service stopped, timeout) answers ""."""
        exe = shutil.which("tailscale") or self.installed_tailscale()
        if not exe:
            return None
        try:
            r = subprocess.run([exe, "status", "--json"], capture_output=True, timeout=5, creationflags=CREATE_NO_WINDOW)
            return str(json.loads(r.stdout.decode("utf-8", "replace")).get("BackendState") or "")
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            return ""

    @staticmethod
    def installed_tailscale() -> str | None:
        """The installer's own place, for a logon session whose PATH predates the Tailscale install."""
        path = os.path.join(os.environ.get("ProgramFiles") or r"C:\Program Files", "Tailscale", "tailscale.exe")
        return path if os.path.exists(path) else None
