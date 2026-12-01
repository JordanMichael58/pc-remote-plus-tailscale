import test from 'node:test';
import assert from 'node:assert/strict';
import { classifyTap, createSender } from '../../web/pad.js';

test('createSender coalesces moves while a send is in flight', async () => {
  const sent = []; let release;
  const s = createSender((dx, dy) => { sent.push([dx, dy]); return new Promise(r => { release = r; }); });
  s.move(1, 1); s.move(2, 3); s.move(4, 5);
  assert.deepEqual(sent, [[1, 1]]);
  release(); await new Promise(r => setTimeout(r));
  assert.deepEqual(sent, [[1, 1], [6, 8]]);
});

test('createSender keeps going after a failed send', async () => {
  const sent = []; let fail;
  const s = createSender((dx, dy) => { sent.push([dx, dy]); return new Promise((_, no) => { fail = no; }); });
  s.move(1, 0); s.move(2, 0);
  fail(new Error('No contact')); await new Promise(r => setTimeout(r));
  assert.deepEqual(sent, [[1, 0], [2, 0]]);
});

test('tap classification', () => {
  assert.equal(classifyTap({ ms: 120, moved: 3, pointers: 1 }), 'click');
  assert.equal(classifyTap({ ms: 120, moved: 3, pointers: 2 }), 'right');
  assert.equal(classifyTap({ ms: 400, moved: 3, pointers: 1 }), null);
  assert.equal(classifyTap({ ms: 120, moved: 20, pointers: 1 }), null);
});
