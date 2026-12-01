// The view's pure geometry (tested with node --test): what part of the source (a monitor or a window) the phone shows,
// the crop to ask the PC for, and how a touch on the picture maps to an exact PC pixel and back.

export const MAX_ZOOM = 8;

// view = { zoom: 1–8, cx, cy }: the visible part's center as 0–1 of the source.
export const fullView = () => ({ zoom: 1, cx: 0.5, cy: 0.5 });

export function clampView(v) {
  const zoom = Math.min(MAX_ZOOM, Math.max(1, v.zoom)), half = 0.5 / zoom;
  return { zoom, cx: Math.min(1 - half, Math.max(half, v.cx)), cy: Math.min(1 - half, Math.max(half, v.cy)) };
}

// Zoom by `factor`, keeping the source point under (fx, fy) (0–1 of the visible part) under the fingers.
export function zoomAt(v, factor, fx, fy) {
  const sx = v.cx + (fx - 0.5) / v.zoom, sy = v.cy + (fy - 0.5) / v.zoom;
  const zoom = Math.min(MAX_ZOOM, Math.max(1, v.zoom * factor));
  return clampView({ zoom, cx: sx - (fx - 0.5) / zoom, cy: sy - (fy - 0.5) / zoom });
}

// Pan by a drag of (dx, dy), as fractions of the visible part: the picture follows the finger.
export function panBy(v, dx, dy) {
  return clampView({ ...v, cx: v.cx - dx / v.zoom, cy: v.cy - dy / v.zoom });
}

// The crop to ask the PC for, in pixels within a source of w × h; null for the whole source.
export function cropOf(v, w, h) {
  if (v.zoom <= 1 || !w || !h) return null;
  const cw = Math.max(16, Math.round(w / v.zoom)), ch = Math.max(16, Math.round(h / v.zoom));
  const x = Math.min(w - cw, Math.max(0, Math.round(v.cx * w - cw / 2)));
  const y = Math.min(h - ch, Math.max(0, Math.round(v.cy * h - ch / 2)));
  return { x, y, cw, ch };
}

// Where a touch lands in the drawn picture, as 0–1 of it, or null outside it. The element's box may letterbox the
// picture (object-fit: contain in full screen).
export function pointIn(box, picW, picH, px, py) {
  if (!picW || !picH || !box.width || !box.height) return null;
  const scale = Math.min(box.width / picW, box.height / picH), w = picW * scale, h = picH * scale;
  const fx = (px - box.left - (box.width - w) / 2) / w, fy = (py - box.top - (box.height - h) / 2) / h;
  return fx < 0 || fy < 0 || fx > 1 || fy > 1 ? null : { fx, fy };
}

// 0–1 of the shown region → the virtual-desktop pixel under it.
export function toDesktop(region, fx, fy) {
  return [Math.round(region.x + fx * (region.w - 1)), Math.round(region.y + fy * (region.h - 1))];
}

// A virtual-desktop pixel → 0–1 of the shown region, or null when it's outside the region.
export function fromDesktop(region, x, y) {
  const fx = (x - region.x) / region.w, fy = (y - region.y) / region.h;
  return fx < 0 || fy < 0 || fx > 1 || fy > 1 ? null : { fx, fy };
}

// "x,y,w,h" (the X-Region header) → { x, y, w, h }, or null.
export function parseRegion(text) {
  const n = String(text || '').split(',').map(Number);
  return n.length === 4 && n.every(Number.isFinite) && n[2] > 0 && n[3] > 0 ? { x: n[0], y: n[1], w: n[2], h: n[3] } : null;
}
