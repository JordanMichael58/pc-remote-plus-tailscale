import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { formatButtons, parseButtons, parseStep, slug } from '../../web/controls.js';

test('buttons round-trip through the editor text', () => {
  const buttons = [
    { label: 'continue ⏎', steps: [{ text: 'continue' }, { key: 'enter' }] },
    { label: 'Ctrl+C', steps: [{ chord: ['ctrl', 'c'] }] },
    { label: 'Tricky', steps: [{ text: 'a; "b"' }, { wait: 300 }, { text: ' padded ' }] },
    { label: 'Zoom +', steps: [{ chord: ['ctrl', 'num+'] }, { chord: ['ctrl', 'num-'] }] }, // keys with + and - in them
  ];
  const text = formatButtons(buttons);
  assert.equal(text.split('\n')[0], 'continue ⏎ = text continue; key enter');
  assert.equal(text.split('\n')[2], 'Tricky = text "a; \\"b\\""; wait 300; text " padded "');
  assert.deepEqual(parseButtons(text), buttons);
});

test('every default page survives the editor unchanged', () => {
  const { pages } = JSON.parse(readFileSync(new URL('../../layouts.json', import.meta.url), 'utf8'));
  for (const p of pages) assert.deepEqual(parseButtons(formatButtons(p.buttons)), p.buttons, p.id);
});

test('the editor says which line is wrong', () => {
  assert.throws(() => parseButtons('ok = key enter\nno equals here'), /Line 2: write it as Label = steps/);
  assert.throws(() => parseButtons('x = run rm -rf'), /Line 1: "run rm -rf" isn't a step/);
  assert.throws(() => parseButtons('x = wait soon'), /Line 1: wait takes milliseconds/);
  assert.throws(() => parseButtons('x = text "open'), /Line 1: the quotes/);
  assert.throws(() => parseButtons('x = '), /Line 1: no steps/);
  assert.deepEqual(parseButtons('# a comment\n\nA = chord Ctrl + Shift + P'), [{ label: 'A', steps: [{ chord: ['ctrl', 'shift', 'p'] }] }]);
  assert.deepEqual(parseStep('text a = b'), { text: 'a = b' });
});

test('new pages get unique ids', () => {
  assert.equal(slug('My Build!', new Set()), 'my-build');
  assert.equal(slug('Agent', new Set(['agent', 'agent-2'])), 'agent-3');
  assert.equal(slug('åäö', new Set()), 'page');
});
