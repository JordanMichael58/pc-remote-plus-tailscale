// Touchpad helpers (tested with node --test).

// One mouse request at a time: moves made while one is in flight add up and go in the next request,
// so a slow Wi-Fi never builds a queue of stale moves.
export function createSender(send) {
  let busy = false, dx = 0, dy = 0;
  const flush = () => {
    if (busy || (!dx && !dy)) return;
    const x = dx, y = dy;
    dx = dy = 0;
    busy = true;
    let sending;
    try { sending = Promise.resolve(send(x, y)); } catch { sending = Promise.resolve(); }
    sending.catch(() => {}).finally(() => { busy = false; flush(); });
  };
  return { move(x, y) { dx += x; dy += y; flush(); } };
}

// A short touch that barely moved is a tap: one finger clicks, two fingers right-click.
export function classifyTap({ ms, moved, pointers }) {
  if (ms > 250 || moved > 8) return null;
  return pointers >= 2 ? 'right' : 'click';
}
