# PC Remote Plus (Tailscale)

Watch and control your Windows PC from your phone's browser, **only through [Tailscale](https://tailscale.com)**.
Made for keeping an eye on an AI agent while it works (View only), and taking over when it needs you (Take control).

- Live screen of any monitor, a full-screen mode, and **pinch or double-tap zoom** that sends the zoomed part at full
  resolution, so small terminal text stays sharp. The PC's pointer is drawn on the phone; the picture only travels
  when the screen changes.
- **View only** by default: nothing you touch reaches the PC.
- **Take control**: a touchpad or **direct touch** (tap where you want to click), sticky Ctrl/Alt/Shift/Win,
  **keyboard pages** (F1–F24, navigation, numpad, Windows shortcuts) with hold-to-repeat, live typing and a **prompt
  box** that pastes a whole prompt in one go, mouse extras (middle, back/forward, drag-lock, speed, smooth and sideways
  scrolling), media keys, and **button pages** that follow the app in front (an Agent page for AI coding tools, Browser,
  Media, Slides) and that you can edit on the phone.
- **PC tools**: master volume and mute, a **presenter page** (big next/previous, black screen, a clock), an **app
  launcher** for the Start menu, and a **window switcher** (watch just one window, bring to front, minimize, close).
- **Agent alerts**: AI agents (Claude Code, Codex, anything that can POST) tell the phone when they need you or are
  done: a banner, a chime, a badge and a timeline. Or let it watch the screen and say when it went quiet.
- **Keep the PC awake** from the phone, CPU and RAM at a glance, one-hand mode, a side-by-side layout when sideways.
- Pair a phone by scanning a QR code: no passwords, no accounts, no typing.
- Python standard library only: nothing to `pip install`.

> The full-featured edition of [pc-remote-tailscale](https://github.com/JordanMichael58/pc-remote-tailscale): the same
> Tailscale-only connection and setup, with a lot more inside the remote. For your home Wi-Fi without Tailscale, see
> [pc-remote-plus-lan](https://github.com/JordanMichael58/pc-remote-plus-lan). Plus uses the same port (4970) as
> pc-remote-tailscale: run one of them at a time.

## Setup guide

### 1. What you need

- Windows 10 (version 2004 or newer) or Windows 11.
- Python 3.10 or newer. Get it from [python.org](https://www.python.org/downloads/windows/) or run
  `winget install Python.Python.3.13`.
- A free [Tailscale](https://tailscale.com) account, with Tailscale on the PC **and** on the phone.

### 2. Set up Tailscale

1. **On the PC:** install Tailscale from <https://tailscale.com/download/windows> and sign in.
   - Recommended: in the Tailscale icon by the clock, turn on **Preferences → Run unattended**, so it stays
     connected when you sign out of Windows.
   - Recommended: in the [admin console](https://login.tailscale.com/admin/machines), open the PC's **⋯** menu and
     choose **Disable key expiry**, so the PC doesn't drop off your tailnet after a few months.
2. **On the phone:** install the Tailscale app (App Store or Google Play) and sign in to the **same** Tailscale
   account. Keep the VPN on (Android: *Always-on VPN*; iPhone: *VPN On Demand* in the Tailscale app).
3. Check that both devices show up as connected: `tailscale status` on the PC, or the admin console.

### 3. Get PC Remote Plus

Either clone it:

```powershell
git clone https://github.com/JordanMichael58/pc-remote-plus-tailscale.git
```

or click **Code → Download ZIP** on GitHub and unpack it, for example into `Documents\pc-remote-plus-tailscale`.

### 4. Put the icon on your Desktop

In the folder, run once:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File make-shortcut.ps1
```

This puts **PC-Remote Plus** on your real Desktop (also when Windows names it in your language or OneDrive moved it).
`-ExecutionPolicy Bypass` only applies to that one run.

### 5. Let the phone in through Windows Firewall (Tailscale only)

Run this once in **PowerShell as administrator**. It opens port 4970 to Tailscale addresses only:

```powershell
New-NetFirewallRule -DisplayName "PC Remote (Tailscale)" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 4970 -RemoteAddress 100.64.0.0/10 -Profile Any
```

(If you skip this, Windows may ask about Python the first time PC Remote starts; allowing it there works too.)

### 6. Start it and pair your phone

1. Double-click **PC-Remote Plus** on the Desktop. A "PC Remote Plus" window runs the server, and the dashboard opens in your
   browser at <http://127.0.0.1:4970>, with a QR code and "Tailscale connected".
2. Scan the QR code with the phone's camera (Tailscale on). The remote opens straight away.
3. Optional: add the page to the phone's home screen (Safari: **Share → Add to Home Screen**; Chrome:
   **⋮ → Add to Home screen**).

Each QR code pairs **one** phone, **once**, within **two minutes**; the dashboard shows a new one every few seconds.
To pair another phone, just scan again.

### 7. Stop it

Press **Ctrl+C** in the "PC Remote Plus" window, or close it.

### Troubleshooting

| What you see | What to do |
|---|---|
| Dashboard says **VPN disconnected** | Tailscale isn't running or is signed out on the PC. Start it; the QR code comes back by itself. |
| "Route check only" next to the address | Tailscale's command line wasn't found, so PC Remote can't ask whether you're signed in. Reinstall Tailscale or add it to `PATH`. |
| The phone can't open the page | Turn Tailscale on in the phone, check that both devices are in the same tailnet, and add the firewall rule from step 5. |
| "This QR code has expired" | Scan the code that's on the dashboard now. |
| The phone shows the pairing screen again | It isn't paired (any more): scan the QR code. |
| "No access" on the phone | It isn't coming through Tailscale (for example it's on the home Wi-Fi with Tailscale off). |
| A second double-click does nothing new | PC Remote is already running; the dashboard tab just opens again. |

## On the phone

- **Live screen**: pick a monitor at the top when there are several. Frames only travel when the screen changes, and
  pause while the phone's screen is off. The PC's pointer is drawn on the phone, so a moving mouse costs no picture.
- **⛶ Full screen**: the PC's screen fills the phone (sideways and without browser bars where the phone allows it;
  iPhone keeps Safari's bars). View only / Control and ✕ float on top; the phone's back gesture leaves it too.
- **Zoom**: pinch (or double-tap in View only) up to 6×, drag to pan. The PC sends the zoomed part at its full
  resolution. *2.5× → 1×* goes back to the whole picture.
- **🪟 Windows**: the open windows, like Alt+Tab. *👁 Watch* follows one window only (cropped to its edges); in Take
  control also bring to front, minimize, maximize, close.
- **👁 View only** (the default each time): nothing you touch reaches the PC.
- **✋ Take control**, then:
  - In the **Mouse** tab, pick how touching the picture works: **☝ Trackpad** (drag to move, tap to click,
    double-tap and hold to drag, two fingers to scroll or tap to right-click) or **👆 Direct touch** (the pointer
    goes where you touch: tap to click, drag to drag, long-press to right-click). Also left, middle, right, back,
    forward, drag-lock, pointer speed and media keys.
  - **Sticky modifiers** Ctrl, Alt, Shift, Win: tap once for the next key, twice to lock, a third time to let go.
  - **Keys** tab: Common, F-keys (F1–F24), Nav, Num and Windows pages. Arrows, Backspace, Delete, PgUp/PgDn repeat
    while held.
  - **Type** tab: live typing, and a **prompt box**: write or dictate, then *Paste to the PC* sends it in one go
    through the clipboard (Enter after, if ticked), only if the same app is still in front, and puts your clipboard
    back afterwards. The last 8 prompts are one tap away.
  - **Page** tab: buttons for the app in front (Agent: 1, 2, 3, Enter, Esc, y, n, Ctrl+C, "continue", "/compact" …;
    Browser; Media; Slides). 📌 pins a page.
  - **Actions** tab: your quick actions (below).
  - **PC** tab: volume and mute, **🎤 Present** (big ◀ ▶, start, from here, black or white screen, end, a clock),
    **🚀 Apps** (search the Start menu and start one) and **✏️ Edit pages**.
- 👍 keeps the controls within thumb reach; ☕ keeps the PC awake; CPU and RAM sit in the header.

## Agent alerts

Under the live screen, **Agent activity** lists what your AI agents report, newest first. When one needs you, the
phone shows a banner, counts it in the tab title and on the icon, chimes (after one tap on the page) and vibrates on
Android. 🔔 turns sound and vibration off; ✓ marks everything seen.

**Claude Code** reports through its hooks. Add this to a project's `.claude/settings.json`, with your path:

```json
{
  "hooks": {
    "Notification": [{"hooks": [{"type": "command", "command": "py -3 \"C:/path/to/this/folder/tools/agent_notify.py\""}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "py -3 \"C:/path/to/this/folder/tools/agent_notify.py\""}]}]
  }
}
```

The script posts to PC Remote on 127.0.0.1 and always exits at once, so the agent never waits for it.
**Codex CLI**: in `~/.codex/config.toml`, `notify = ["py", "-3", "C:/path/to/this/folder/tools/agent_notify.py"]`.
**Anything else** can POST `{"source": "my-agent", "kind": "needs_you", "title": "project", "message": "…"}`
(`kind`: `needs_you`, `done` or `info`) to `/agent/event` on 127.0.0.1. Only this PC can post there.

**Agents without hooks:** 👀 *Watch screen* reports when the screen was busy and then stayed still for 10 s.

**Alerts with the page closed (optional, off by default):** install the [ntfy](https://ntfy.sh) app and create
`data/notify.json` with `{"ntfy": {"topic": "<a long random topic>"}}`. Each event then sends only "<project> needs
you" or "<project> is done": never the agent's text, commands or paths. Anyone who knows the topic can read it, so
make it long and random.

## Button pages

`layouts.json` holds the Page tab's buttons; each page follows the apps you list. A button is a list of steps:
`{"chord": ["ctrl", "shift", "p"]}`, `{"key": "f5"}`, `{"text": "continue"}` or `{"wait": 200}`. Never a command.

Or edit them on the phone (PC tab → ✏️ Edit pages): one button per line, written as `Label = text npm test; key
enter`. The phone says which line is wrong and the PC checks everything again. Your pages are saved in
`data/layouts.json` and win over the defaults; *Back to the defaults* keeps yours as `layouts.json.bak`.

## Quick actions

`actions.json` lists your own buttons. It's read again on every refresh, so edits show without a restart:

```json
[
  {"id": "app-status", "label": "App status", "kind": "check", "url": "http://127.0.0.1:8080/health"},
  {"id": "app-open", "label": "Open app", "kind": "open", "url": "http://127.0.0.1:8080/"}
]
```

- `check` asks the address and shows "up (200)" or "not answering". Only the status, never the page.
- `open` opens the address in the PC's default browser.

Only `http`/`https` addresses are accepted. The phone sends the button's id only, never a URL or a command, so a
paired phone can do only what this file on the PC lists.

## How it's protected

- The server listens on **127.0.0.1** (the dashboard) and on **the PC's Tailscale address** (`100.x.y.z`, for the
  phone), only while Tailscale says `Running`. It never listens on `0.0.0.0` or the LAN address. A watcher follows the
  address every 5 seconds.
- Any request that comes from neither this PC nor `100.64.0.0/10` gets **403**, even with a valid cookie: home
  Wi-Fi, other VPNs, the internet.
- The QR code carries a **single-use ticket, valid 120 seconds**, after the `#`, so it never reaches a server log or
  the browser history. The phone trades it once for an HttpOnly, SameSite=Strict cookie, and every pairing spends all
  shown tickets.
- Only the PC itself can create tickets or press **Forget all phones** on the dashboard.
- The Host header must be an IP address (no DNS rebinding), and every POST needs a matching Origin and a JSON body.
- Unpaired phones get **401** and see the pairing screen. At most 64 connections (16 per address), each closed after
  15 s of silence; the log (`data/pc-remote.log`, rotating) never holds typed text.
- Leaving Take control, or the page, lets go of any held key or mouse button on the PC. An admin window in front is
  flagged, because Windows drops input to it without an error.
- The Start menu launcher and the button pages run only what's on the PC: the phone sends an id, never a path or
  a command.
- Traffic is encrypted end to end by Tailscale's WireGuard tunnel.

## For developers

| Path | What it is |
|---|---|
| `pc_remote.py` | The entry point (`--port`, `--data`, `--no-browser`). |
| `pcremote/auth.py` | Address ranges, Host/Origin checks, QR tickets and paired phones. |
| `pcremote/network.py` | The Tailscale network: the PC's address on it and who belongs to it. |
| `pcremote/server.py` | The HTTP server and the listener that follows the Tailscale address. |
| `pcremote/api.py` | Everything the dashboard and the phone can ask for, validated. |
| `pcremote/win.py` | Windows via ctypes: SendInput, screen capture (GDI + GDI+ JPEG), CPU/RAM, Tailscale. |
| `pcremote/keys.py`, `layouts.py` | The key vocabulary, and the button pages (a closed step vocabulary, never a command). |
| `pcremote/agents.py`, `tools/agent_notify.py` | Agent alerts, the optional ntfy push, the screen-went-quiet watcher; the hook script. |
| `pcremote/wintools.py` | The master volume (Core Audio) and the Start menu's apps. |
| `web/controls.js`, `web/view.js` | The controller's pure logic and the zoom/touch math (tested with Node). |
| `web/` | The dashboard and the phone page (plain HTML, CSS and JavaScript). |
| `data/` | Paired phones (hashes of their tokens), the log, your edited pages, the optional ntfy topic (not in git). |
| `tools/make_icon.py` | Draws `pc-remote.ico` and `web/icon.png`. |

Tests (they never press a key or move the mouse; the Windows-only ones capture the screen and read stats):

```powershell
py -3 -m unittest discover -s tests -t .
```

```powershell
node --test "tests/js/*.test.mjs"
```

## License

[MIT](LICENSE). `web/qrcode.js` is qrcode-generator by Kazuhiko Arase, also MIT.
