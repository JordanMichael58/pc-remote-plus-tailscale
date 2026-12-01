// The controller's pure parts (tested with node --test): sticky modifiers, chords, key pages, per-app pages, recents.

export const MODS = ['ctrl', 'alt', 'shift', 'win'];

// A modifier tap cycles: off → once (for the next key only) → locked → off.
export function nextModState(state) {
  return { off: 'once', once: 'locked', locked: 'off' }[state] || 'off';
}

// The active modifiers plus a button's keys, each once: ["ctrl"] + "shift p" → ["ctrl", "shift", "p"].
export function chordWith(mods, keys) {
  const all = [...MODS.filter(m => mods[m] && mods[m] !== 'off'), ...keys.split(' ').filter(Boolean)];
  return [...new Set(all)];
}

// After a key or click, one-shot modifiers drop back to off; locked ones stay.
export function afterUse(mods) {
  return Object.fromEntries(MODS.map(m => [m, mods[m] === 'locked' ? 'locked' : 'off']));
}

// The page for the app in front (matched by exe name, any case), or null.
export function pageFor(pages, exe) {
  const name = (exe || '').toLowerCase();
  return (name && pages.find(p => p.apps.includes(name))) || null;
}

// Recent prompts: newest first, no duplicates, at most `max`.
export function pushRecent(list, text, max = 8) {
  const t = text.trim();
  return t ? [t, ...list.filter(x => x !== t)].slice(0, max) : list;
}

// Natural two-finger scrolling: the page follows the fingers. 30 px of finger travel is one wheel notch (120 units).
export function wheelFor(dx, dy) {
  return { hwheel: -dx * 4, wheel: dy * 4 };
}

const k = (label, keys, repeat = false) => ({ label, keys, repeat });
const fkeys = from => Array.from({ length: 12 }, (_, i) => k(`F${from + i}`, `f${from + i}`));

export const KEY_PAGES = [
  { id: 'common', label: 'Common', keys: [
    k('Esc', 'esc'), k('Tab', 'tab'), k('Enter', 'enter'), k('⌫', 'backspace', true), k('Del', 'del', true),
    k('Space', 'space'), k('↑', 'up', true), k('↓', 'down', true), k('←', 'left', true), k('→', 'right', true),
    k('Home', 'home'), k('End', 'end'), k('PgUp', 'pgup', true), k('PgDn', 'pgdn', true), k('Ctrl+Z', 'ctrl z'),
    k('Ctrl+Y', 'ctrl y'), k('Ctrl+A', 'ctrl a'), k('Ctrl+S', 'ctrl s'), k('Ctrl+X', 'ctrl x'), k('Ctrl+V', 'ctrl v'),
  ] },
  { id: 'fkeys', label: 'F-keys', keys: [...fkeys(1), ...fkeys(13)] },
  { id: 'nav', label: 'Nav', keys: [
    k('Ins', 'ins'), k('Del', 'del', true), k('Home', 'home'), k('End', 'end'), k('PgUp', 'pgup', true),
    k('PgDn', 'pgdn', true), k('↑', 'up', true), k('↓', 'down', true), k('←', 'left', true), k('→', 'right', true),
    k('PrtSc', 'prtsc'), k('Menu', 'menu'), k('Caps', 'capslock'), k('Pause', 'pause'), k('ScrLk', 'scrolllock'),
    k('NumLk', 'numlock'),
  ] },
  { id: 'num', label: 'Num', keys: [
    k('7', 'num7'), k('8', 'num8'), k('9', 'num9'), k('/', 'num/'), k('4', 'num4'), k('5', 'num5'), k('6', 'num6'),
    k('*', 'num*'), k('1', 'num1'), k('2', 'num2'), k('3', 'num3'), k('−', 'num-'), k('0', 'num0'), k('.', 'num.'),
    k('Enter', 'enter'), k('+', 'num+'),
  ] },
  { id: 'win', label: 'Windows', keys: [
    k('Win', 'win'), k('Desktop', 'win d'), k('Files', 'win e'), k('Run', 'win r'), k('Clipboard', 'win v'),
    k('Snip', 'win shift s'), k('Task view', 'win tab'), k('Settings', 'win i'), k('Task Mgr', 'ctrl shift esc'),
    k('◀ Desktop', 'ctrl win left'), k('Desktop ▶', 'ctrl win right'), k('Alt+F4', 'alt f4'), k('Lock PC', 'win l'),
  ] },
];

// Agent events not yet seen that need the user, newest first (the server sends newest first).
export function unseenNeeds(events, seenId) {
  return events.filter(e => e.kind === 'needs_you' && e.id > seenId);
}

// "now", "4 min", "2 h", "3 d": how long ago, from epoch seconds.
export function timeAgo(at, now) {
  const s = Math.max(0, now - at);
  if (s < 45) return 'now';
  if (s < 3600) return `${Math.round(s / 60)} min`;
  if (s < 86400) return `${Math.round(s / 3600)} h`;
  return `${Math.round(s / 86400)} d`;
}

// --- the page editor: one button per line, "Label = step; step", steps "text …", "key …", "chord a+b", "wait ms" ---
// A text with ; or " in it, or spaces at its ends, is written as a JSON string: text "a; b".
export function formatStep(s) {
  if ('text' in s) return /[;"]|^\s|\s$/.test(s.text) ? `text ${JSON.stringify(s.text)}` : `text ${s.text}`;
  if ('key' in s) return `key ${s.key}`;
  if ('chord' in s) return `chord ${s.chord.join('+')}`;
  return `wait ${s.wait}`;
}

export function formatButtons(buttons) {
  return buttons.map(b => `${b.label} = ${b.steps.map(formatStep).join('; ')}`).join('\n');
}

function splitSteps(src) { // on ; outside "…"
  const out = [];
  let cur = '', quoted = false, escaped = false;
  for (const ch of src) {
    if (quoted) {
      cur += ch;
      if (escaped) escaped = false;
      else if (ch === '\\') escaped = true;
      else if (ch === '"') quoted = false;
    } else if (ch === '"') { quoted = true; cur += ch; } else if (ch === ';') { out.push(cur); cur = ''; } else cur += ch;
  }
  out.push(cur);
  return out.map(s => s.trim()).filter(Boolean);
}

export function parseStep(src) {
  const m = /^(text|key|chord|wait)\s+([\s\S]+)$/.exec(src.trim());
  if (!m) throw new Error(`"${src}" isn't a step: text, key, chord or wait`);
  const [, kind, arg] = m;
  if (kind === 'text') {
    if (!arg.startsWith('"')) return { text: arg };
    try { return { text: JSON.parse(arg) }; } catch { throw new Error(`the quotes in ${arg} don't close`); }
  }
  if (kind === 'key') return { key: arg.trim().toLowerCase() };
  if (kind === 'chord') return { chord: arg.trim().toLowerCase().match(/num\+|[^+\s]+/g) || [] }; // "num+" is one key
  const ms = Number(arg.trim());
  if (!Number.isInteger(ms) || ms <= 0) throw new Error(`wait takes milliseconds, like wait 300`);
  return { wait: ms };
}

export function parseButtons(text) {
  return text.split('\n').map((line, i) => [line.trim(), i + 1]).filter(([l]) => l && !l.startsWith('#')).map(([line, n]) => {
    const eq = line.indexOf('=');
    if (eq < 1) throw new Error(`Line ${n}: write it as Label = steps`);
    const label = line.slice(0, eq).trim(), steps = splitSteps(line.slice(eq + 1));
    if (!steps.length) throw new Error(`Line ${n}: no steps after =`);
    try {
      return { label, steps: steps.map(parseStep) };
    } catch (e) {
      throw new Error(`Line ${n}: ${e.message}`);
    }
  });
}

export function slug(label, taken) { // a new page's id
  const base = label.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 20) || 'page';
  let id = base, n = 2;
  while (taken.has(id)) id = `${base}-${n++}`;
  return id;
}
