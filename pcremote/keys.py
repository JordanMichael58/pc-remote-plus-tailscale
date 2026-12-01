"""The keys a phone can press, by name → Windows virtual-key codes. A chord is a list of names held together and
released in reverse (["ctrl", "shift", "p"]). Nothing outside this vocabulary reaches SendInput."""
import string

VK_BACK, VK_TAB, VK_RETURN, VK_CONTROL, VK_MENU, VK_ESCAPE = 0x08, 0x09, 0x0D, 0x11, 0x12, 0x1B
VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_LWIN = 0x25, 0x26, 0x27, 0x28, 0x5B

MODIFIERS = {"ctrl": VK_CONTROL, "alt": VK_MENU, "shift": 0x10, "win": VK_LWIN}
VK = {
    **MODIFIERS,
    "esc": VK_ESCAPE, "enter": VK_RETURN, "tab": VK_TAB, "backspace": VK_BACK, "space": 0x20,
    "up": VK_UP, "down": VK_DOWN, "left": VK_LEFT, "right": VK_RIGHT,
    "home": 0x24, "end": 0x23, "pgup": 0x21, "pgdn": 0x22, "ins": 0x2D, "del": 0x2E, "prtsc": 0x2C, "menu": 0x5D,
    "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91, "pause": 0x13,
    "volup": 0xAF, "voldown": 0xAE, "mute": 0xAD, "playpause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2,
    "num*": 0x6A, "num+": 0x6B, "num-": 0x6D, "num.": 0x6E, "num/": 0x6F,
    **{f"f{n}": 0x6F + n for n in range(1, 25)},             # F1 0x70 … F24 0x87
    **{f"num{n}": 0x60 + n for n in range(10)},              # numpad 0–9
    **{c: ord(c.upper()) for c in string.ascii_lowercase},  # letters as keys, for chords like Ctrl+Shift+P
    **{c: ord(c) for c in string.digits},
}
# SendInput needs the extended flag for these (the cursor block, Win, the menu key, numpad divide).
EXTENDED = {VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_LWIN, 0x24, 0x23, 0x21, 0x22, 0x2D, 0x2E, 0x5D, 0x6F, 0x2C}
MAX_CHORD = 5

# The 1.0 shortcut names, still accepted as {"key": name}.
KEYS = {name: [(vk,)] for name, vk in VK.items() if name not in MODIFIERS}
KEYS.update({"ctrl+c": [(VK_CONTROL, 0x43)], "alt+tab": [(VK_MENU, VK_TAB)], "win+d": [(VK_LWIN, 0x44)]})


def chord(names) -> tuple[int, ...] | None:
    """["ctrl", "shift", "p"] → its key codes, modifiers first; None for anything outside the vocabulary."""
    if not isinstance(names, list) or not 1 <= len(names) <= MAX_CHORD:
        return None
    if not all(isinstance(n, str) and n in VK for n in names) or len(set(names)) != len(names):
        return None
    ordered = [n for n in MODIFIERS if n in names] + [n for n in names if n not in MODIFIERS]
    return tuple(VK[n] for n in ordered)
