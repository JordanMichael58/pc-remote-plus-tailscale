// The phone: pairing by the QR ticket, the live screen (View only by default, Take control on request), the screen as
// a touchpad, sticky modifiers, key pages, live typing and prompt paste, mouse extras, per-app pages and quick actions.
// In View only nothing is sent to the PC but the frame and stats asks.
import { classifyTap, createSender } from './pad.js';
import { cropOf, fromDesktop, fullView, panBy, parseRegion, pointIn, toDesktop, zoomAt } from './view.js';
import {
  KEY_PAGES, MODS, afterUse, chordWith, formatButtons, nextModState, pageFor, parseButtons, pushRecent, slug, timeAgo,
  unseenNeeds, wheelFor,
} from './controls.js';

const $ = id => document.getElementById(id);
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);
const sleep = ms => new Promise(r => setTimeout(r, ms));
// Android only (iPhone gets the press flash instead), and only after a real tap, which Chrome requires anyway.
const buzz = () => navigator.userActivation?.hasBeenActive !== false && navigator.vibrate?.(10);
const UNPAIRED = 'Scan the QR code on the PC to pair this phone.';
const store = { // per-phone conveniences; private mode or cleared storage just means defaults
  get(key, fallback) { try { const v = localStorage.getItem(`pcr.${key}`); return v === null ? fallback : JSON.parse(v); } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem(`pcr.${key}`, JSON.stringify(value)); } catch { /* not kept */ } },
};
let state = null, monitor = 0, control = false, live = false, toastTimer, poller;
let mods = Object.fromEntries(MODS.map(m => [m, 'off']));

function toast(text) {
  const t = $('toast');
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 3000);
}

async function post(path, body = {}) {
  let r;
  try {
    r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  } catch {
    throw Object.assign(new Error('No contact with the PC'), { status: 0 });
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.error || `Error ${r.status}`), { status: r.status });
  return data;
}

// Everything that acts on the PC goes through here, and only in Take control.
// 401: this phone isn't paired (any more). 403: refused from this network (not unpaired: it may be a Wi-Fi blip).
async function send(path, body) {
  if (!control) return null;
  try {
    return await post(path, body);
  } catch (e) {
    if (e.status === 401) showPair(UNPAIRED);
    else if (e.status === 403) toast('This network may not reach the PC right now');
    else toast(e.message); // 409: locked, a UAC prompt or focus changed; 0: no contact
    return null;
  }
}

// Let go of every held key and mouse button on the PC (leaving control, leaving the page, a vanished phone).
function release() {
  fetch('/api/release', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: '{}' })
    .catch(() => {});
  dragLock(false, false);
}

// --- sticky modifiers: tap once for the next key, twice to lock, a third time to let go ---
function renderMods() {
  document.querySelectorAll('[data-mod]').forEach(b => {
    b.dataset.state = mods[b.dataset.mod];
    b.setAttribute('aria-pressed', String(mods[b.dataset.mod] !== 'off'));
  });
}
function used() { mods = afterUse(mods); renderMods(); }
const activeMods = () => MODS.filter(m => mods[m] !== 'off');

function press(keys) { // a button's keys with the active modifiers, as one chord
  buzz();
  send('/api/key', { keys: chordWith(mods, keys) });
  used();
}

// --- pairing ---
function showPair(msg) {
  live = false;
  clearInterval(poller);
  $('app').hidden = true;
  $('pair').hidden = false;
  $('pair-msg').textContent = msg;
}

async function start() {
  const ticket = new URLSearchParams(location.hash.slice(1)).get('t');
  let err = '';
  if (ticket) { // the QR code carries a single-use ticket: out of the address bar and history first
    history.replaceState(null, '', location.pathname);
    try { await post('/api/pair', { ticket }); } catch (e) { err = e.message; }
  }
  if (!await refresh()) return showPair(err || UNPAIRED);
  $('pair').hidden = true;
  $('app').hidden = false;
  live = true;
  frames();
  poller = setInterval(refresh, 3000);
}

// --- state: stats, monitors, front app, pages, quick actions ---
function setStatus(up, text) {
  $('status').className = `status ${up ? 'ok' : 'bad'}`;
  $('status').textContent = text || (up ? 'Live' : 'Reconnecting …');
}

async function refresh() {
  let r;
  try {
    r = await fetch('/api/state', { cache: 'no-store' });
  } catch {
    setStatus(false);
    return true; // the tunnel blinked: keep trying
  }
  if (r.status === 401) {
    if (live) showPair(UNPAIRED);
    return false;
  }
  if (r.status === 403) { setStatus(false, 'No access from this network'); return true; }
  if (!r.ok) { setStatus(false); return true; }
  state = await r.json();
  setStatus(true);
  render();
  return true;
}

function setHtml(el, html) { if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; } }

function render() {
  $('cpu').textContent = `CPU ${state.stats.cpu}%`;
  $('ram').textContent = `RAM ${state.stats.ram}%`;
  $('warn').hidden = !state.foreground?.elevated; // Windows drops our input to admin windows without an error
  if (monitor >= state.monitors.length) monitor = 0;
  const mons = state.monitors.length > 1 ? state.monitors.map((m, i) => `<button data-mon="${i}" class="${i === monitor ? 'on' : ''}">`
    + `${i + 1}${m.primary ? ' ★' : ''} · ${m.w}×${m.h}</button>`).join('') : '';
  $('monitors').hidden = !mons;
  setHtml($('monitors'), mons);
  setHtml($('actions'), state.actions.length
    ? state.actions.map(a => `<button class="pill" data-action="${esc(a.id)}">${a.kind === 'open' ? '↗ ' : '● '}${esc(a.label)}</button>`).join('')
    : '<p class="empty">No quick actions yet: add them to actions.json on the PC.</p>');
  renderPage();
  renderAgents();
}

// --- agent awareness: a timeline from the agents' own hooks, a banner, a sound and a badge when one needs you ---
const ICON = { needs_you: '🔔', done: '✅', info: 'ℹ️' };
let seen = store.get('seen', { boot: null, id: 0 }), alerted = null, alertsOn = store.get('alerts', true);
let audio = null, badged = 0, favicon = null;

document.addEventListener('pointerdown', () => { // browsers only allow sound after a tap
  if (!audio && window.AudioContext) audio = new AudioContext();
  else audio?.resume?.();
}, { passive: true });

function chime(kind) {
  if (!alertsOn) return;
  if (audio) {
    (kind === 'needs_you' ? [880, 660] : [660]).forEach((freq, i) => {
      const osc = audio.createOscillator(), gain = audio.createGain();
      osc.frequency.value = freq;
      gain.gain.value = 0.08;
      osc.connect(gain).connect(audio.destination);
      const at = audio.currentTime + i * 0.18;
      osc.start(at);
      osc.stop(at + 0.12);
    });
  }
  if (kind === 'needs_you' && navigator.userActivation?.hasBeenActive) navigator.vibrate?.([150, 80, 150]);
}

function badge(n) { // the unseen count in the tab title and as a red dot on the icon
  document.title = n ? `(${n}) PC Remote Plus` : 'PC Remote Plus';
  if (n === badged) return;
  badged = n;
  const link = document.querySelector('link[rel=icon]');
  if (!n) { link.href = '/web/icon.png'; return; }
  favicon = favicon || Object.assign(new Image(), { src: '/web/icon.png' });
  if (!favicon.complete) { favicon.addEventListener('load', () => { badged = 0; badge(n); }, { once: true }); return; }
  const c = Object.assign(document.createElement('canvas'), { width: 64, height: 64 }), g = c.getContext('2d');
  g.drawImage(favicon, 0, 0, 64, 64);
  g.fillStyle = '#ff5a4f';
  g.beginPath();
  g.arc(48, 16, 15, 0, 2 * Math.PI);
  g.fill();
  link.href = c.toDataURL('image/png');
}

function renderAgents() {
  const events = state.events || [], top = events[0]?.id || 0;
  if (seen.boot !== state.boot) seen = { boot: state.boot, id: 0 }; // the server restarted: ids start over
  if (!alerted || alerted.boot !== state.boot) alerted = { boot: state.boot, id: alerted ? 0 : top }; // history is quiet
  const fresh = events.filter(e => e.id > alerted.id);
  if (fresh.length) chime(fresh.some(e => e.kind === 'needs_you') ? 'needs_you' : 'done');
  alerted.id = Math.max(alerted.id, top);

  const waiting = unseenNeeds(events, seen.id);
  $('alert').hidden = !waiting.length;
  if (waiting.length) {
    const e = waiting[0];
    $('alert-text').textContent = `${ICON.needs_you} ${e.title || e.source} needs you · ${e.message}`;
  }
  badge(waiting.length);
  $('watch-btn').setAttribute('aria-pressed', String(!!state.watch));
  $('awake-btn').setAttribute('aria-pressed', String(!!state.awake?.on));
  $('awake-btn').title = state.awake?.now ? 'The PC is kept awake' : 'Keep the PC awake';
  $('alerts-btn').setAttribute('aria-pressed', String(alertsOn));
  const now = Date.now() / 1000;
  if (events.length) {
    setHtml($('events'), events.slice(0, 8).map(e => `<div class="event ${e.kind}${e.id > seen.id ? ' new' : ''}">`
      + `<span class="ev-icon">${ICON[e.kind] || ICON.info}</span><div class="ev-body"><div class="ev-head"><b>${esc(e.title || e.source)}</b>`
      + `<span class="ev-time">${timeAgo(e.at, now)}</span></div><p>${esc(e.message.length > 140 ? `${e.message.slice(0, 140)}…` : e.message)}</p></div></div>`).join(''));
  }
}

function markSeen() {
  seen = { boot: state?.boot ?? null, id: state?.events?.[0]?.id || 0 };
  store.set('seen', seen);
  if (state) renderAgents();
}
$('alert-ok').addEventListener('click', markSeen);
$('events').addEventListener('click', markSeen);
$('alerts-btn').addEventListener('click', () => { alertsOn = !alertsOn; store.set('alerts', alertsOn); renderAgents(); });

async function act(path, body) { // switches that work in View only too: watching is the point
  try {
    await post(path, body);
    await refresh();
  } catch (e) {
    if (e.status === 401) showPair(UNPAIRED);
    else toast(e.message);
  }
}
$('awake-btn').addEventListener('click', () => act('/api/awake', { on: !state?.awake?.on }));
$('watch-btn').addEventListener('click', () => act('/api/watch', { on: !state?.watch, monitor }));

// --- per-app pages: the page for the app in front, unless pinned ---
let pageId = store.get('page', null), pinned = store.get('pinned', false);
function renderPage() {
  const pages = state?.pages || [];
  const auto = pinned ? null : pageFor(pages, state?.foreground?.exe);
  const page = auto || pages.find(p => p.id === pageId) || pages[0];
  $('page-tab').textContent = page ? page.label : 'Page';
  $('page-tab').hidden = !page;
  if (!page) return;
  pageId = page.id;
  $('page-pin').setAttribute('aria-pressed', String(pinned));
  setHtml($('page-list'), pages.map(p => `<button data-page="${esc(p.id)}" class="${p.id === page.id ? 'on' : ''}">${esc(p.label)}</button>`).join(''));
  setHtml($('page-buttons'), page.buttons.map((label, i) => `<button class="key" data-macro="${i}">${esc(label)}</button>`).join(''));
}

// --- key pages ---
let keyPage = store.get('keypage', 'common');
function renderKeys() {
  const page = KEY_PAGES.find(p => p.id === keyPage) || KEY_PAGES[0];
  setHtml($('keypages'), KEY_PAGES.map(p => `<button data-keypage="${p.id}" class="${p.id === page.id ? 'on' : ''}">${p.label}</button>`).join(''));
  setHtml($('keygrid'), page.keys.map(k => `<button class="key" data-keys="${esc(k.keys)}"${k.repeat ? ' data-repeat' : ''}>${esc(k.label)}</button>`).join(''));
}

// --- the live screen: one request at a time; the PC answers when the picture changes (or with only the pointer) ---
// source: the whole monitor, or one window being watched. view: the zoom and the visible part of the source.
let source = { kind: 'monitor' }, view = fullView(), sourceSize = null;
let region = null, picture = null, etag = '', cursorAt = '', aborter = null;

function sizeOfSource() { // the whole source in PC pixels (a window's comes from its last full frame)
  if (source.kind === 'window') return sourceSize;
  const m = state?.monitors?.[monitor];
  return m ? { w: m.w, h: m.h } : null;
}

function viewChanged() { // ask again at once, for the new part
  etag = '';
  aborter?.abort();
  $('zoom-reset').hidden = view.zoom <= 1;
  $('zoom-reset').textContent = `${Math.round(view.zoom * 10) / 10}× → 1×`;
  updateTouch();
}

function setSource(next) {
  source = next;
  view = fullView();
  sourceSize = null;
  $('watching').hidden = source.kind !== 'window';
  if (source.kind === 'window') $('watching').textContent = `🪟 ${source.title.slice(0, 24)} ✕`;
  viewChanged();
}

function paintCursor(g) { // the PC's pointer, drawn here: moving it costs no new picture
  const [x, y] = cursorAt.split(',').map(Number);
  const p = region && Number.isFinite(x) && fromDesktop(region, x, y);
  if (!p) return;
  const c = $('screen'), k = Math.max(0.6, c.width / Math.max(1, c.clientWidth));
  g.save();
  g.translate(p.fx * c.width, p.fy * c.height);
  g.scale(k, k);
  g.beginPath();
  g.moveTo(0, 0); // the tip, exactly at the pointer's position
  for (const [a, b] of [[0, 17], [4.5, 13], [7.5, 20], [10, 19], [7, 12], [12.5, 12]]) g.lineTo(a, b);
  g.closePath();
  g.fillStyle = '#fff';
  g.strokeStyle = '#000';
  g.lineWidth = 1.2;
  g.fill();
  g.stroke();
  g.restore();
}

function paint() {
  if (!picture) return;
  const c = $('screen'), g = c.getContext('2d');
  g.drawImage(picture, 0, 0);
  paintCursor(g);
}

async function draw(blob, reg) { // decoded off the main thread where the phone can; kept for pointer-only repaints
  let next;
  if (window.createImageBitmap) {
    next = await createImageBitmap(blob);
  } else {
    const url = URL.createObjectURL(blob);
    next = new Image();
    next.src = url;
    try { await next.decode(); } finally { URL.revokeObjectURL(url); }
  }
  picture?.close?.();
  picture = next;
  region = reg;
  const c = $('screen');
  if (c.width !== picture.width || c.height !== picture.height) {
    c.width = picture.width;
    c.height = picture.height;
  }
  c.style.transform = ''; // a pinch or pan preview ends with the real picture
  paint();
}

function note(text) { // a line over the picture when it can't be live
  $('screen-note').hidden = !text;
  $('screen-note').textContent = text || '';
  $('screen-box').classList.toggle('stale', !!text);
}

async function frames() {
  const canvas = $('screen');
  while (live) {
    if (document.hidden) { await sleep(500); continue; } // no frames while the phone is in a pocket
    const w = Math.min(1920, Math.max(320, Math.round(((canvas.clientWidth || 360) * devicePixelRatio) / 64) * 64));
    const size = sizeOfSource(), crop = size && cropOf(view, size.w, size.h);
    let q = `${source.kind === 'window' ? `win=${source.hwnd}` : `m=${monitor}`}&w=${w}&cursor=0&q=${crop ? 70 : 60}`;
    if (crop) q += `&x=${crop.x}&y=${crop.y}&cw=${crop.cw}&ch=${crop.ch}`;
    if (etag) q += `&after=${etag}&cur=${cursorAt}`;
    aborter = new AbortController();
    try {
      const r = await fetch(`/api/frame?${q}`, { cache: 'no-store', signal: aborter.signal });
      if (r.status === 401) return showPair(UNPAIRED);
      if (r.status === 503) { note('The PC is locked or a UAC prompt is open'); etag = ''; await sleep(2000); continue; }
      if (r.status === 403) { note('No access from this network'); await sleep(2000); continue; }
      if (r.status === 404 && source.kind === 'window') { toast('That window is gone or minimized'); setSource({ kind: 'monitor' }); continue; }
      if (!r.ok) throw new Error(r.status);
      cursorAt = r.headers.get('X-Cursor') || '';
      if (r.status === 200) {
        const reg = parseRegion(r.headers.get('X-Region'));
        etag = r.headers.get('ETag') || '';
        if (!crop && reg) sourceSize = { w: reg.w, h: reg.h };
        await draw(await r.blob(), reg);
        await sleep(40); // a busy screen: at most ~20 pictures a second
      } else {
        paint(); // 204: the same picture; maybe the pointer moved
      }
      note('');
    } catch (e) {
      if (e.name === 'AbortError') continue; // the view changed: ask for the new part at once
      note('Reconnecting …');
      etag = '';
      await sleep(1000);
    }
  }
}

// --- view only / take control ---
function setControl(on) {
  if (control && !on) release(); // nothing stays held when the phone stops controlling
  control = on;
  document.body.classList.toggle('control', on);
  $('controls').disabled = !on;
  $('full-mode').textContent = on ? '✋ Control' : '👁 View only';
  updateTouch();
  document.querySelectorAll('[data-mode]').forEach(b => {
    const mine = (b.dataset.mode === 'control') === on;
    b.classList.toggle('on', mine);
    b.setAttribute('aria-checked', String(mine));
  });
}

function setTab(tab) {
  document.querySelectorAll('[data-tab]').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
  document.querySelectorAll('[data-panel]').forEach(p => { p.hidden = p.dataset.panel !== tab; });
  store.set('tab', tab);
  if (live && tab === 'pc') loadVolume();
}

document.addEventListener('click', e => {
  const t = e.target;
  const mode = t.closest('[data-mode]')?.dataset.mode;
  if (mode) { buzz(); return setControl(mode === 'control'); }
  const mon = t.closest('[data-mon]')?.dataset.mon;
  if (mon !== undefined) { monitor = Number(mon); setSource({ kind: 'monitor' }); return render(); }
  const tab = t.closest('[data-tab]')?.dataset.tab;
  if (tab) return setTab(tab);
  const kp = t.closest('[data-keypage]')?.dataset.keypage;
  if (kp) { keyPage = kp; store.set('keypage', kp); return renderKeys(); }
  const mod = t.closest('[data-mod]')?.dataset.mod;
  if (mod) { buzz(); mods[mod] = nextModState(mods[mod]); return renderMods(); }
  const keyBtn = t.closest('[data-keys]');
  if (keyBtn && !keyBtn.hasAttribute('data-repeat')) return press(keyBtn.dataset.keys);
  const click = t.closest('[data-click]')?.dataset.click;
  if (click) { buzz(); send('/api/mouse', { click, mods: activeMods() }); return used(); }
  const page = t.closest('[data-page]')?.dataset.page;
  if (page) { pageId = page; pinned = true; store.set('page', page); store.set('pinned', true); return renderPage(); }
  const macro = t.closest('[data-macro]')?.dataset.macro;
  if (macro !== undefined) { buzz(); return send('/api/macro', { page: pageId, button: Number(macro) }); }
  const sheet = t.closest('[data-sheet]')?.dataset.sheet;
  if (sheet) { buzz(); return openSheet(sheet); }
  const act = t.closest('[data-action]')?.dataset.action;
  if (act) { buzz(); send('/api/action', { id: act }).then(r => { if (r) toast(r.message); }); }
});

$('page-pin').addEventListener('click', () => { pinned = !pinned; store.set('pinned', pinned); renderPage(); });

// Hold to repeat (arrows, Backspace, Delete, PgUp/PgDn): once at once, then every 70 ms after 400 ms, at most 10 s.
let repeat = null;
function stopRepeat() { if (repeat) { clearTimeout(repeat.wait); clearInterval(repeat.every); repeat = null; } }
document.addEventListener('pointerdown', e => {
  const b = e.target.closest('[data-repeat]');
  if (!b || !control) return;
  e.preventDefault();
  stopRepeat();
  const keys = b.dataset.keys, started = performance.now();
  press(keys);
  repeat = { wait: setTimeout(() => {
    repeat.every = setInterval(() => (performance.now() - started > 10000 ? stopRepeat() : press(keys)), 70);
  }, 400) };
});
['pointerup', 'pointercancel', 'pointerleave'].forEach(ev => document.addEventListener(ev, stopRepeat, true));

// --- full screen: the PC's screen fills the phone; the mode toggle and ✕ float on top ---
function setFull(on) {
  document.body.classList.toggle('full', on);
  $('full').textContent = on ? '✕' : '⛶';
  $('full').setAttribute('aria-label', on ? 'Leave full screen' : 'Full screen');
  const page = document.documentElement;
  if (on && page.requestFullscreen) { // hides the browser's bars and turns sideways where the phone allows it (not iPhone)
    page.requestFullscreen().then(() => screen.orientation?.lock?.('landscape')).catch(() => {});
  } else if (!on && document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
  }
}
$('full').addEventListener('click', () => { buzz(); setFull(!document.body.classList.contains('full')); });
$('full-mode').addEventListener('click', () => { buzz(); setControl(!control); });
document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement) setFull(false); }); // back gesture

// --- one-handed: the controls stay within thumb reach at the bottom ---
function setOneHand(on) {
  document.body.classList.toggle('one-hand', on);
  $('one-hand').setAttribute('aria-pressed', String(on));
  store.set('onehand', on);
}
$('one-hand').addEventListener('click', () => setOneHand(!document.body.classList.contains('one-hand')));

// --- mouse: speed, drag-lock ---
let userSpeed = store.get('speed', 1), locked = false;
$('speed').value = userSpeed;
$('speed-out').textContent = `${userSpeed}×`;
$('speed').addEventListener('input', e => {
  userSpeed = Number(e.target.value);
  $('speed-out').textContent = `${userSpeed}×`;
  store.set('speed', userSpeed);
});
function dragLock(on, tell = true) { // holds the left button so touchpad moves drag (drop with a second tap)
  if (locked === on) return;
  locked = on;
  $('drag-lock').setAttribute('aria-pressed', String(on));
  $('drag-lock').textContent = on ? '✊ Dragging: tap to drop' : '✊ Drag-lock: hold the left button';
  if (tell) send('/api/mouse', { button: 'left', down: on });
}
$('drag-lock').addEventListener('click', () => { buzz(); dragLock(!locked); });

// --- touch on the picture: a trackpad (Take control, trackpad mode), or direct: tap where you want to click, pinch to
// zoom (the zoomed part comes at full resolution), drag to pan when zoomed. In View only the same pinch and pan work.
let touchMode = store.get('touchmode', 'trackpad');
const trackpad = () => control && touchMode === 'trackpad';
const pad = $('screen-box');
const HINTS = {
  trackpad: 'Drag: mouse · Tap: click · Double-tap and hold: drag · Two fingers: scroll, tap: right-click',
  direct: 'Tap: click there · Hold: right-click · Drag: drag (pans when zoomed) · Pinch: zoom',
  view: 'Pinch to zoom · drag to pan when zoomed · double-tap: zoom in or out',
};
function updateTouch() { // who owns the gestures on the picture
  pad.style.touchAction = trackpad() || control || view.zoom > 1 ? 'none' : 'pan-y';
  $('screen-hint').textContent = HINTS[control ? touchMode : 'view'];
  document.querySelectorAll('[data-touch]').forEach(b => b.classList.toggle('on', b.dataset.touch === touchMode));
}
function setTouchMode(mode) {
  touchMode = mode === 'direct' ? 'direct' : 'trackpad';
  store.set('touchmode', touchMode);
  updateTouch();
}
document.addEventListener('click', e => {
  const mode = e.target.closest('[data-touch]')?.dataset.touch;
  if (mode) { buzz(); setTouchMode(mode); }
});

// --- trackpad ---
const speed = () => { // drag across the picture ≈ across what it shows, times the user's speed
  const w = $('screen').clientWidth, across = region?.w || state?.monitors[monitor]?.w;
  return (across && w ? Math.min(4, Math.max(0.5, across / w)) : 2) * userSpeed;
};
const mover = createSender((dx, dy) => send('/api/mouse', { dx, dy }));
const scroller = createSender((h, v) => send('/api/mouse', { hwheel: Math.round(h), wheel: Math.round(v) }));
const pts = new Map();
let gesture = null, lastTap = 0, dragging = false;

function padDown(e) {
  pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (!gesture) {
    gesture = { t: performance.now(), moved: 0, max: 0 };
    if (performance.now() - lastTap < 300 && !locked) { // tap, then touch again and hold: drag
      dragging = true;
      send('/api/mouse', { button: 'left', down: true });
    }
  }
  gesture.max = Math.max(gesture.max, pts.size);
}
function padMove(e) {
  const p = pts.get(e.pointerId);
  if (!p || !gesture) return;
  const dx = e.clientX - p.x, dy = e.clientY - p.y;
  pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
  gesture.moved += Math.hypot(dx, dy);
  if (pts.size === 1) return mover.move(dx * speed(), dy * speed());
  const w = wheelFor(dx / pts.size, dy / pts.size); // two fingers: smooth scroll both ways
  scroller.move(w.hwheel, w.wheel);
}
function padUp(e) {
  pts.delete(e.pointerId);
  if (pts.size || !gesture) return;
  const tap = classifyTap({ ms: performance.now() - gesture.t, moved: gesture.moved, pointers: gesture.max });
  gesture = null;
  if (dragging) { dragging = false; send('/api/mouse', { button: 'left', down: false }); return; }
  if (tap && control) {
    buzz();
    if (locked) return dragLock(false); // a tap drops a locked drag
    send('/api/mouse', { click: tap === 'right' ? 'right' : 'left', mods: activeMods() });
    used();
    if (tap === 'click') lastTap = performance.now();
  }
}

// --- direct touch, zoom and pan ---
const vpts = new Map();
let vg = null, lastViewTap = 0, latestTo = null, sendingTo = false;
const where = (x, y) => { const c = $('screen'); return pointIn(c.getBoundingClientRect(), c.width, c.height, x, y); };
const desktopAt = p => (region && p ? toDesktop(region, p.fx, p.fy) : null);

function moveTo(to) { // absolute moves while dragging: only the newest one matters, one request at a time
  latestTo = to;
  if (sendingTo) return;
  sendingTo = true;
  const next = latestTo;
  latestTo = null;
  send('/api/mouse', { to: next }).finally(() => { sendingTo = false; if (latestTo) moveTo(latestTo); });
}

function clickAt(p, button) {
  const to = desktopAt(p);
  if (!to) return;
  buzz();
  send('/api/mouse', { to, click: button, mods: activeMods() });
  used();
}

function viewDown(e) {
  vpts.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (!vg) {
    vg = { t: performance.now(), moved: 0, max: 0, x0: e.clientX, y0: e.clientY, at: where(e.clientX, e.clientY) };
    if (control) {
      vg.hold = setTimeout(() => { // a long press is a right click where the finger is
        if (vg && vg.moved < 8 && vpts.size === 1 && !vg.dragging) { clickAt(vg.at, 'right'); vg.done = true; }
      }, 500);
    }
  }
  vg.max = Math.max(vg.max, vpts.size);
  if (vpts.size === 2) { // pinch: preview with a CSS scale, ask the PC for the new part when the fingers lift
    clearTimeout(vg.hold);
    const [a, b] = [...vpts.values()], box = $('screen').getBoundingClientRect();
    vg.pinch = { d0: Math.hypot(a.x - b.x, a.y - b.y) || 1, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2, scale: 1 };
    $('screen').style.transformOrigin = `${vg.pinch.mx - box.left}px ${vg.pinch.my - box.top}px`;
  }
}

function viewMove(e) {
  const p = vpts.get(e.pointerId);
  if (!p || !vg) return;
  vg.moved += Math.hypot(e.clientX - p.x, e.clientY - p.y);
  vpts.set(e.pointerId, { x: e.clientX, y: e.clientY });
  const c = $('screen');
  if (vg.pinch && vpts.size >= 2) {
    const [a, b] = [...vpts.values()];
    vg.pinch.scale = Math.hypot(a.x - b.x, a.y - b.y) / vg.pinch.d0;
    c.style.transform = `scale(${vg.pinch.scale})`;
    return;
  }
  if (vg.pinch || vpts.size !== 1 || vg.moved < 8) return;
  if (view.zoom > 1) { // pan the zoomed picture
    vg.pan = true;
    c.style.transform = `translate(${e.clientX - vg.x0}px, ${e.clientY - vg.y0}px)`;
  } else if (control && touchMode === 'direct' && !vg.done) { // drag on the PC, from where the finger went down
    const to = desktopAt(where(e.clientX, e.clientY));
    if (!vg.dragging && desktopAt(vg.at)) {
      vg.dragging = true;
      clearTimeout(vg.hold);
      send('/api/mouse', { to: desktopAt(vg.at), button: 'left', down: true });
    }
    if (vg.dragging && to) moveTo(to);
  }
}

function viewUp(e) {
  vpts.delete(e.pointerId);
  if (vpts.size || !vg) return;
  const g = vg, c = $('screen'), box = c.getBoundingClientRect();
  vg = null;
  clearTimeout(g.hold);
  if (g.pinch) {
    const focus = where(g.pinch.mx, g.pinch.my) || { fx: 0.5, fy: 0.5 };
    view = zoomAt(view, g.pinch.scale, focus.fx, focus.fy);
    return viewChanged();
  }
  if (g.pan) {
    view = panBy(view, (e.clientX - g.x0) / box.width, (e.clientY - g.y0) / box.height);
    return viewChanged();
  }
  if (g.dragging) {
    const to = desktopAt(where(e.clientX, e.clientY)) || desktopAt(g.at);
    send('/api/mouse', { to, button: 'left', down: false });
    return;
  }
  if (g.done || !classifyTap({ ms: performance.now() - g.t, moved: g.moved, pointers: g.max })) return;
  if (control && touchMode === 'direct') return clickAt(g.at, g.max >= 2 ? 'right' : 'left'); // a double tap is a double-click
  if (control) return; // trackpad mode handles its own taps
  if (performance.now() - lastViewTap < 300) { // View only: double-tap zooms in there, or back out
    lastViewTap = 0;
    view = view.zoom > 1 ? fullView() : zoomAt(view, 2.5, g.at?.fx ?? 0.5, g.at?.fy ?? 0.5);
    return viewChanged();
  }
  lastViewTap = performance.now();
}

function viewCancel(e) {
  vpts.delete(e.pointerId);
  if (vpts.size || !vg) return;
  if (vg.dragging) send('/api/mouse', { to: desktopAt(vg.at), button: 'left', down: false });
  clearTimeout(vg.hold);
  vg = null;
  $('screen').style.transform = '';
}

pad.addEventListener('pointerdown', e => {
  if (e.target.closest('.screen-tools')) return; // the buttons on the screen are not the touchpad
  try { pad.setPointerCapture(e.pointerId); } catch { /* a pointer that is already gone: nothing to follow */ }
  (trackpad() ? padDown : viewDown)(e);
});
pad.addEventListener('pointermove', e => (trackpad() ? padMove : viewMove)(e));
pad.addEventListener('pointerup', e => (trackpad() ? padUp : viewUp)(e));
pad.addEventListener('pointercancel', e => {
  if (trackpad()) {
    pts.delete(e.pointerId);
    if (!pts.size) {
      gesture = null;
      if (dragging) { dragging = false; send('/api/mouse', { button: 'left', down: false }); }
    }
  } else {
    viewCancel(e);
  }
});
$('zoom-reset').addEventListener('click', () => { buzz(); view = fullView(); viewChanged(); });
$('watching').addEventListener('click', () => { buzz(); setSource({ kind: 'monitor' }); });

// --- windows: watch one (its own picture, at its own size) or, in Take control, switch, minimize, maximize, close ---
let winTimer = null;
async function loadWindows() {
  try {
    const r = await fetch('/api/windows', { cache: 'no-store' });
    if (r.status === 401) return showPair(UNPAIRED);
    const list = (await r.json()).windows || [];
    setHtml($('win-list'), list.length ? list.map(w => `<div class="event win-row"><div class="ev-body">`
      + `<div class="ev-head"><b>${esc(w.title)}</b><span class="ev-time">${esc(w.exe || '')}${w.minimized ? ' · minimized' : ''}</span></div>`
      + `<div class="win-actions"><button class="chip-btn" data-watch="${w.hwnd}" data-title="${esc(w.title)}"${w.minimized ? ' disabled' : ''}>👁 Watch</button>`
      + `<button class="chip-btn" data-winact="focus" data-hwnd="${w.hwnd}">⤴ Front</button>`
      + `<button class="chip-btn" data-winact="minimize" data-hwnd="${w.hwnd}" aria-label="Minimize">▁</button>`
      + `<button class="chip-btn" data-winact="maximize" data-hwnd="${w.hwnd}" aria-label="Maximize">▢</button>`
      + `<button class="chip-btn" data-winact="close" data-hwnd="${w.hwnd}" data-title="${esc(w.title)}" aria-label="Close">✕</button>`
      + `</div></div></div>`).join('') : '<p class="empty">No windows open.</p>');
  } catch { /* the next refresh tries again */ }
}
function showWindows(on) {
  $('windows').hidden = !on;
  $('win-btn').setAttribute('aria-pressed', String(on));
  clearInterval(winTimer);
  if (on) { loadWindows(); winTimer = setInterval(loadWindows, 5000); }
}
$('win-btn').addEventListener('click', () => { buzz(); showWindows($('windows').hidden); });
$('win-hide').addEventListener('click', () => showWindows(false));
$('win-list').addEventListener('click', async e => {
  const watch = e.target.closest('[data-watch]');
  if (watch) {
    buzz();
    setSource({ kind: 'window', hwnd: Number(watch.dataset.watch), title: watch.dataset.title });
    return showWindows(false);
  }
  const act = e.target.closest('[data-winact]');
  if (!act) return;
  if (!control) return toast('Switch to Take control first');
  if (act.dataset.winact === 'close' && !confirm(`Close "${act.dataset.title}" on the PC?`)) return;
  buzz();
  await send('/api/window', { hwnd: Number(act.dataset.hwnd), action: act.dataset.winact });
  setTimeout(loadWindows, 400);
});

// --- live typing: words go to the PC as text; with a modifier active, letters become shortcuts (Ctrl + s) ---
const kbd = $('kbd');
function typed(text) {
  const active = activeMods();
  if (!active.length) return send('/api/text', { text });
  for (const c of text.toLowerCase()) {
    if (/[a-z0-9]/.test(c)) send('/api/key', { keys: chordWith(mods, c) });
    else send('/api/text', { text: c });
  }
  used();
}
const flush = () => {
  const text = kbd.value;
  kbd.value = '';
  if (text) typed(text);
};
kbd.addEventListener('input', e => { if (!e.isComposing) flush(); }); // Android keyboards finish a word first
kbd.addEventListener('compositionend', flush);
kbd.addEventListener('beforeinput', e => {
  if (e.inputType === 'deleteContentBackward' && !kbd.value) { e.preventDefault(); press('backspace'); }
  if (e.inputType === 'insertLineBreak') { e.preventDefault(); flush(); press('enter'); }
});
kbd.addEventListener('keydown', e => {
  if (e.key === 'Enter') { e.preventDefault(); flush(); press('enter'); }
});

// --- prompt: written or dictated on the phone, pasted in one go (only into the app that was in front) ---
let recent = store.get('recent', []);
function renderRecent() {
  setHtml($('recent'), recent.map((p, i) => `<button class="recent-item" data-recent="${i}">${esc(p.length > 80 ? `${p.slice(0, 80)}…` : p)}</button>`).join(''));
}
$('recent').addEventListener('click', e => {
  const i = e.target.closest('[data-recent]')?.dataset.recent;
  if (i !== undefined) { $('prompt').value = recent[Number(i)]; $('prompt').focus(); }
});
$('prompt-send').addEventListener('click', async () => {
  const text = $('prompt').value;
  if (!text.trim()) return toast('Write or dictate a prompt first');
  buzz();
  const r = await send('/api/paste', { text, enter: $('prompt-enter').checked, exe: state?.foreground?.exe || undefined });
  if (!r) return;
  toast('Pasted on the PC ✓');
  recent = pushRecent(recent, text);
  store.set('recent', recent);
  renderRecent();
  $('prompt').value = '';
});

// --- PC tools: the master volume, a presenter page, the Start menu's apps, and editing the button pages ---
async function getJson(path) {
  const r = await fetch(path, { cache: 'no-store' });
  if (r.status === 401) { showPair(UNPAIRED); throw new Error(UNPAIRED); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Error ${r.status}`);
  return data;
}
function onPc(path, body) { // a sheet's button acts on the PC: only in Take control, like every button
  if (!control) { toast('Take control first'); return Promise.resolve(null); }
  return send(path, body);
}

let volTimer;
function showVolume(v) {
  const none = v.level === null;
  $('vol').disabled = none;
  $('vol').value = v.level ?? 0;
  $('vol-out').textContent = none ? 'no sound device' : `${v.level}%`;
  $('vol-mute').setAttribute('aria-pressed', String(!!v.mute));
  $('vol-mute').textContent = v.mute ? '🔈' : '🔇';
}
async function loadVolume() { try { showVolume(await getJson('/api/volume')); } catch { /* stays as it was */ } }
$('vol').addEventListener('input', () => {
  $('vol-out').textContent = `${$('vol').value}%`;
  clearTimeout(volTimer);
  volTimer = setTimeout(async () => { const v = await send('/api/volume', { level: Number($('vol').value) }); if (v) showVolume(v); }, 150);
});
$('vol-mute').addEventListener('click', async () => {
  buzz();
  const v = await send('/api/volume', { mute: $('vol-mute').getAttribute('aria-pressed') !== 'true' });
  if (v) showVolume(v);
});

// The sheet: one bigger view at a time under the screen
let sheetKind = null, sheetTimer = null, presentStart = 0, editPages = [], editCustom = false;
function closeSheet() {
  clearInterval(sheetTimer);
  sheetTimer = null;
  sheetKind = null;
  $('sheet').hidden = true;
  $('sheet-body').innerHTML = '';
}
function openSheet(kind) {
  closeSheet();
  sheetKind = kind;
  $('sheet').hidden = false;
  $('sheet-title').textContent = SHEETS[kind].title;
  SHEETS[kind].open($('sheet-body'));
  $('sheet').scrollIntoView({ block: 'start', behavior: 'smooth' });
}
const fail = (body, e) => { body.innerHTML = `<p class="empty">${esc(e.message)}</p>`; };

const SHEETS = {
  apps: { title: 'Apps', open(body) {
    body.innerHTML = '<input id="app-q" class="kbd" placeholder="Search the Start menu" autocomplete="off" aria-label="Search apps">'
      + '<div id="app-list" class="events"></div>';
    const load = async () => {
      let d;
      try { d = await getJson(`/api/apps?q=${encodeURIComponent($('app-q').value)}`); } catch (e) { return fail($('app-list'), e); }
      $('app-list').innerHTML = d.apps.map(a => `<button class="event app-row" data-app="${esc(a.id)}"><span>🚀</span>`
        + `<span class="ev-body"><b>${esc(a.name)}</b></span></button>`).join('') || '<p class="empty">No app by that name.</p>';
    };
    let t;
    $('app-q').addEventListener('input', () => { clearTimeout(t); t = setTimeout(load, 200); });
    load();
  } },
  present: { title: 'Present', open(body) {
    body.innerHTML = '<div class="present"><button class="pill big" data-pkey="left" aria-label="Previous slide">◀</button>'
      + '<button class="pill big" data-pkey="right" aria-label="Next slide">▶</button></div><div class="row five">'
      + '<button class="pill" data-pkey="f5">▶ Start</button><button class="pill" data-pkey="shift f5">From here</button>'
      + '<button class="pill" data-pkey="b">⬛ Black</button><button class="pill" data-pkey="w">⬜ White</button>'
      + '<button class="pill" data-pkey="esc">⏹ End</button></div><div class="present-clock"><span id="p-clock">0:00</span>'
      + '<button class="chip-btn" data-pclock>Restart the clock</button></div>';
    presentStart = Date.now();
    sheetTimer = setInterval(() => {
      const s = Math.floor((Date.now() - presentStart) / 1000);
      $('p-clock').textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
    }, 1000);
  } },
  editor: { title: 'Edit the button pages', async open(body) {
    let d;
    try { d = await getJson('/api/layouts'); } catch (e) { return fail(body, e); }
    editCustom = d.custom;
    editPages = d.pages.map(p => ({ id: p.id, label: p.label, apps: (p.apps || []).join(', '), text: formatButtons(p.buttons || []) }));
    renderEditor();
  } },
};

function renderEditor() {
  $('sheet-body').innerHTML = '<p class="empty">One button per line: <code>Label = text …; key enter; chord ctrl+c; wait 300</code>. '
    + `${editCustom ? 'These are your own pages.' : 'These are the defaults: saving makes them yours (kept on the PC).'}</p>`
    + editPages.map((p, i) => `<div class="ed-page" data-i="${i}"><div class="ed-row"><input class="kbd" data-f="label" maxlength="16" `
      + `value="${esc(p.label)}" aria-label="Page name"><button class="chip-btn" data-ed="del" data-i="${i}" aria-label="Delete page">✕</button></div>`
      + `<input class="kbd" data-f="apps" value="${esc(p.apps)}" placeholder="Shown when these apps are in front: Code.exe, chrome.exe" aria-label="Apps">`
      + `<textarea class="kbd prompt" data-f="text" rows="6" aria-label="Buttons">${esc(p.text)}</textarea></div>`).join('')
    + '<div class="ed-row"><button class="chip-btn" data-ed="add">＋ Page</button><button class="pill accent" data-ed="save">Save</button>'
    + '<button class="chip-btn" data-ed="reset">Back to the defaults</button></div>';
}

function syncEditor() { // what is typed in the editor, back into editPages
  document.querySelectorAll('.ed-page').forEach(el => {
    const p = editPages[Number(el.dataset.i)];
    el.querySelectorAll('[data-f]').forEach(f => { p[f.dataset.f] = f.value; });
  });
}

async function editorAction(what, el) {
  syncEditor();
  if (what === 'add') { editPages.push({ id: '', label: 'New page', apps: '', text: 'Enter = key enter' }); return renderEditor(); }
  if (what === 'del') { editPages.splice(Number(el.dataset.i), 1); return renderEditor(); }
  if (what === 'reset') {
    if (!confirm('Back to the default pages? Yours are kept on the PC as layouts.json.bak.')) return;
    if (await onPc('/api/layouts/reset', {})) { toast('Default pages back'); refresh(); openSheet('editor'); }
    return;
  }
  const taken = new Set(editPages.map(p => p.id).filter(Boolean)), pages = [];
  for (const p of editPages) {
    let buttons;
    try { buttons = parseButtons(p.text); } catch (e) { return toast(`${p.label}: ${e.message}`); }
    const id = p.id || slug(p.label, taken);
    taken.add(id);
    pages.push({ id, label: p.label.trim(), apps: p.apps.split(',').map(a => a.trim()).filter(Boolean), buttons });
  }
  if (await onPc('/api/layouts', { pages })) { toast('Pages saved on the PC ✓'); refresh(); openSheet('editor'); }
}

$('sheet-close').addEventListener('click', closeSheet);
$('sheet-body').addEventListener('click', async e => {
  const t = e.target;
  const app = t.closest('[data-app]')?.dataset.app;
  if (app) { buzz(); const r = await onPc('/api/launch', { id: app }); if (r) toast(`${r.name} is starting on the PC`); return; }
  const pk = t.closest('[data-pkey]')?.dataset.pkey;
  if (pk) { buzz(); onPc('/api/key', { keys: pk.split(' ') }); return; }
  if (t.closest('[data-pclock]')) { presentStart = Date.now(); return; }
  const ed = t.closest('[data-ed]')?.dataset.ed;
  if (ed) editorAction(ed, t.closest('[data-ed]'));
});

// Leaving the page or putting the phone away while in control: let go of everything on the PC.
document.addEventListener('visibilitychange', () => { if (document.hidden && control) release(); });
window.addEventListener('pagehide', () => { if (control) release(); });
document.addEventListener('touchstart', () => {}, { passive: true }); // lets iOS show :active press feedback

renderMods();
renderKeys();
setTouchMode(touchMode);
renderRecent();
setTab(store.get('tab', 'keys'));
setOneHand(store.get('onehand', false));
setControl(false);
start();
