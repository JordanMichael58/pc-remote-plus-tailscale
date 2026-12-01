"""More of the real Windows PC: the master volume (Core Audio) and the Start menu's apps. ctypes only, like win.py.
Win (win.py) inherits these; the tests use a stand-in."""
import ctypes
import os
import uuid
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path

from .win import GUID, _P, _check, _com, _guid, _sig, ole32

CLSID_MMDEVICEENUMERATOR = uuid.UUID("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDEVICEENUMERATOR = uuid.UUID("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAUDIOENDPOINTVOLUME = uuid.UUID("5CDF2C82-841E-4546-9722-0CF74078229A")
CLSCTX_ALL, ERENDER, EMULTIMEDIA = 0x17, 0, 1
SKIP_APPS = ("uninstall", "readme", "help", "manual", "license", "website", "documentation", "release notes")

CoInitializeEx = _sig(ole32, "CoInitializeEx", ctypes.c_long, ctypes.c_void_p, wintypes.DWORD)
CoUninitialize = _sig(ole32, "CoUninitialize", None)
CoCreateInstance = _sig(ole32, "CoCreateInstance", ctypes.c_long, _P(GUID), ctypes.c_void_p, wintypes.DWORD, _P(GUID),
                        _P(ctypes.c_void_p))


@contextmanager
def _master_volume():
    """The default speakers' IAudioEndpointVolume, on this thread's COM."""
    hr = CoInitializeEx(None, 0)  # COINIT_MULTITHREADED; S_FALSE when this thread already had it
    enum, dev, vol = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        _check(CoCreateInstance(ctypes.byref(_guid(CLSID_MMDEVICEENUMERATOR)), None, CLSCTX_ALL,
                                ctypes.byref(_guid(IID_IMMDEVICEENUMERATOR)), ctypes.byref(enum)), "MMDeviceEnumerator")
        _check(_com(enum, 4, ctypes.c_long, ctypes.c_int, ctypes.c_int, _P(ctypes.c_void_p))(
            enum, ERENDER, EMULTIMEDIA, ctypes.byref(dev)), "GetDefaultAudioEndpoint")
        _check(_com(dev, 3, ctypes.c_long, _P(GUID), wintypes.DWORD, ctypes.c_void_p, _P(ctypes.c_void_p))(
            dev, ctypes.byref(_guid(IID_IAUDIOENDPOINTVOLUME)), CLSCTX_ALL, None, ctypes.byref(vol)), "Activate")
        yield vol
    finally:
        for obj in (vol, dev, enum):
            if obj.value:
                _com(obj, 2, wintypes.ULONG)(obj)  # Release
        if hr in (0, 1):
            CoUninitialize()


class Tools:
    @staticmethod
    def volume() -> dict:
        level, mute = ctypes.c_float(), wintypes.BOOL()
        with _master_volume() as vol:
            _check(_com(vol, 9, ctypes.c_long, _P(ctypes.c_float))(vol, ctypes.byref(level)), "GetMasterVolumeLevelScalar")
            _check(_com(vol, 15, ctypes.c_long, _P(wintypes.BOOL))(vol, ctypes.byref(mute)), "GetMute")
        return {"level": round(level.value * 100), "mute": bool(mute.value)}

    @staticmethod
    def set_volume(level: int | None = None, mute: bool | None = None) -> None:
        with _master_volume() as vol:
            if level is not None:
                _check(_com(vol, 7, ctypes.c_long, ctypes.c_float, ctypes.c_void_p)(vol, level / 100, None),
                       "SetMasterVolumeLevelScalar")
            if mute is not None:
                _check(_com(vol, 14, ctypes.c_long, wintypes.BOOL, ctypes.c_void_p)(vol, mute, None), "SetMute")

    @staticmethod
    def start_apps() -> list[dict]:
        """The Start menu's shortcuts (this user's and everyone's), without uninstallers and read-mes."""
        roots = [Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
                 Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs"]
        found: dict[str, dict] = {}
        for root in roots:
            try:
                links = sorted(root.rglob("*.lnk"))[:1000]
            except OSError:
                continue
            for p in links:
                low = p.stem.lower()
                if not any(word in low for word in SKIP_APPS):
                    found.setdefault(low, {"name": p.stem, "path": str(p)})
        return sorted(found.values(), key=lambda a: a["name"].lower())

    @staticmethod
    def launch(path: str) -> None:
        os.startfile(path)  # noqa: S606 - a Start menu shortcut from start_apps(), never a path from the phone
