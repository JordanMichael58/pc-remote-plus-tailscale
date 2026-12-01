import test from 'node:test';
import assert from 'node:assert/strict';
import { MAX_ZOOM, clampView, cropOf, fromDesktop, fullView, panBy, parseRegion, pointIn, toDesktop, zoomAt } from '../../web/view.js';

const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} ≈ ${b}`);

test('zoom keeps the point under the fingers where it was', () => {
  const v = zoomAt(fullView(), 2, 0.25, 0.25); // pinch out on the top-left quarter
  assert.equal(v.zoom, 2);
  near(v.cx + (0.25 - 0.5) / v.zoom, 0.25); // the same source point is still under the fingers
  near(v.cy + (0.25 - 0.5) / v.zoom, 0.25);
  assert.equal(zoomAt(v, 100, 0.5, 0.5).zoom, MAX_ZOOM);
  assert.deepEqual(zoomAt(v, 0.01, 0.5, 0.5), fullView()); // never below the whole picture
});

test('the view never leaves the source', () => {
  assert.deepEqual(clampView({ zoom: 2, cx: 0, cy: 1 }), { zoom: 2, cx: 0.25, cy: 0.75 });
  const v = panBy({ zoom: 4, cx: 0.5, cy: 0.5 }, 1, 0); // dragged right by a whole visible width
  near(v.cx, 0.25);
  assert.deepEqual(panBy(fullView(), 0.3, 0.3), fullView()); // nothing to pan at 1×
});

test('the crop asks for the visible part at native resolution', () => {
  assert.equal(cropOf(fullView(), 1920, 1080), null);
  assert.deepEqual(cropOf({ zoom: 2, cx: 0.25, cy: 0.25 }, 1920, 1080), { x: 0, y: 0, cw: 960, ch: 540 });
  assert.deepEqual(cropOf({ zoom: 4, cx: 0.5, cy: 0.5 }, 1920, 1080), { x: 720, y: 405, cw: 480, ch: 270 });
});

test('a touch maps through the letterbox to the exact PC pixel', () => {
  const box = { left: 0, top: 0, width: 400, height: 400 }; // a 16:9 picture letterboxed in a square
  assert.equal(pointIn(box, 1600, 900, 200, 10), null); // in the black bar above it
  const p = pointIn(box, 1600, 900, 200, 200);
  near(p.fx, 0.5);
  near(p.fy, 0.5);
  const region = { x: 1920, y: 0, w: 2560, h: 1440 }; // the second monitor
  assert.deepEqual(toDesktop(region, 0, 0), [1920, 0]);
  assert.deepEqual(toDesktop(region, 1, 1), [4479, 1439]);
  assert.deepEqual(fromDesktop(region, 3200, 720), { fx: 0.5, fy: 0.5 });
  assert.equal(fromDesktop(region, 100, 100), null); // the pointer is on the other monitor
});

test('X-Region parses or is refused', () => {
  assert.deepEqual(parseRegion('100,50,800,600'), { x: 100, y: 50, w: 800, h: 600 });
  for (const bad of [null, '', '1,2,3', '1,2,0,4', 'a,b,c,d']) assert.equal(parseRegion(bad), null, String(bad));
});
