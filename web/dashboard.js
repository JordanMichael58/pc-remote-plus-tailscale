// The dashboard on this PC: Tailscale's state, the pairing QR code (a fresh single-use ticket every refresh) and the
// paired phones. Only 127.0.0.1 may open it.
const $ = id => document.getElementById(id);
const REFRESH_MS = 5000; // a dropped tunnel hides the QR within seconds; every answer carries a fresh 120 s ticket
let lastPairings = null, toastTimer;

function toast(text) {
  const t = $('toast');
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 3500);
}

function qrSvg(text) {
  if (typeof window.qrcode !== 'function') return '';
  const qr = window.qrcode(0, 'M');
  qr.addData(text);
  qr.make();
  return qr.createSvgTag({ cellSize: 8, margin: 3, scalable: true });
}

function setStatus(kind, text) {
  $('status').className = `status ${kind}`;
  $('status').textContent = text;
}

function tailscaleText(state) {
  if (state === null) return "Tailscale's command line isn't installed";
  return state ? `Tailscale: ${state}` : "Tailscale isn't answering";
}

const MODE = {
  title: 'PC Remote Plus',
  hint: "Scan the QR code with your phone's camera. Tailscale must be on in the phone. Each code pairs one phone, "
    + 'once, within two minutes; a new one appears every few seconds.',
  up: i => [i.state === null ? 'warn' : 'ok', `Tailscale connected · ${i.ip}${i.state === null ? ' (route check only)' : ''}`],
  down: i => [`VPN disconnected · ${tailscaleText(i.state)}`, 'VPN disconnected',
    'Start Tailscale on this PC. The QR code comes back by itself.'],
};

async function refresh() {
  let info;
  try {
    const r = await fetch('/api/pairing', { cache: 'no-store' });
    if (!r.ok) throw new Error();
    info = await r.json();
  } catch {
    return setStatus('bad', 'PC Remote is not answering');
  }
  const qr = $('qr'), mode = MODE;
  document.title = $('title').textContent = mode.title;
  $('hint').textContent = mode.hint;
  qr.classList.toggle('off', !info.online);
  if (info.online) {
    qr.innerHTML = qrSvg(info.url); // an SVG the QR library builds from our own URL
    setStatus(...mode.up(info));
    $('addr').textContent = `Phone address: ${info.url.split('#')[0]}`;
  } else {
    const [status, box, help] = mode.down(info);
    qr.textContent = box;
    setStatus('bad', status);
    $('addr').textContent = help;
  }
  $('phones').textContent = info.phones === 1 ? '1 paired phone' : `${info.phones} paired phones`;
  $('forget').disabled = info.phones === 0;
  if (lastPairings !== null && info.pairings > lastPairings) toast('Phone paired');
  lastPairings = info.pairings;
}

async function forget() {
  if (!confirm('Forget every paired phone? Each one has to scan a new QR code to get back in.')) return;
  const r = await fetch('/api/forget', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
  toast(r.ok ? 'All phones forgotten' : `Could not forget the phones (${r.status})`);
  refresh();
}

$('forget').addEventListener('click', forget);
refresh();
setInterval(refresh, REFRESH_MS);
