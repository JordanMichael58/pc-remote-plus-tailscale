import test from 'node:test';
import assert from 'node:assert/strict';
import { KEY_PAGES, afterUse, chordWith, nextModState, pageFor, pushRecent, wheelFor } from '../../web/controls.js';

test('a modifier tap cycles off, once, locked', () => {
  assert.equal(nextModState('off'), 'once');
  assert.equal(nextModState('once'), 'locked');
  assert.equal(nextModState('locked'), 'off');
  assert.equal(nextModState(undefined), 'off');
});

test('chords merge active modifiers with the button keys, once each', () => {
  assert.deepEqual(chordWith({ ctrl: 'once', shift: 'off' }, 'p'), ['ctrl', 'p']);
  assert.deepEqual(chordWith({ ctrl: 'locked', shift: 'once' }, 'shift tab'), ['ctrl', 'shift', 'tab']);
  assert.deepEqual(chordWith({}, 'win shift s'), ['win', 'shift', 's']);
});

test('one-shot modifiers drop after use, locked ones stay', () => {
  assert.deepEqual(afterUse({ ctrl: 'once', alt: 'locked', shift: 'off' }),
    { ctrl: 'off', alt: 'locked', shift: 'off', win: 'off' });
});

test('the page follows the app in front, any case', () => {
  const pages = [{ id: 'agent', apps: ['windowsterminal.exe'] }, { id: 'web', apps: ['chrome.exe'] }];
  assert.equal(pageFor(pages, 'WindowsTerminal.exe').id, 'agent');
  assert.equal(pageFor(pages, 'notepad.exe'), null);
  assert.equal(pageFor(pages, null), null);
});

test('recent prompts: newest first, no duplicates, capped', () => {
  let list = [];
  for (const p of ['a', 'b', 'a ', 'c']) list = pushRecent(list, p, 2);
  assert.deepEqual(list, ['c', 'a']);
  assert.deepEqual(pushRecent(['x'], '   '), ['x']);
});

test('two-finger scrolling follows the fingers: 30 px is one notch', () => {
  assert.deepEqual(wheelFor(0, 30), { hwheel: -0, wheel: 120 });
  assert.deepEqual(wheelFor(-30, 0), { hwheel: 120, wheel: 0 });
});

test('every key page sends only names the server knows', () => {
  const known = /^(ctrl|alt|shift|win|esc|enter|tab|backspace|space|up|down|left|right|home|end|pgup|pgdn|ins|del|prtsc|menu|capslock|numlock|scrolllock|pause|volup|voldown|mute|playpause|next|prev|stop|num[0-9*+\-./]|f([1-9]|1[0-9]|2[0-4])|[a-z0-9])$/;
  for (const page of KEY_PAGES) {
    for (const key of page.keys) {
      for (const name of key.keys.split(' ')) assert.match(name, known, `${page.id}: ${key.label}`);
    }
  }
});

test('unseen "needs you" events only, newer than the last seen one', async () => {
  const { unseenNeeds } = await import('../../web/controls.js');
  const events = [{ id: 5, kind: 'done' }, { id: 4, kind: 'needs_you' }, { id: 2, kind: 'needs_you' }];
  assert.deepEqual(unseenNeeds(events, 3).map(e => e.id), [4]);
  assert.deepEqual(unseenNeeds(events, 0).map(e => e.id), [4, 2]);
});

test('time ago reads naturally', async () => {
  const { timeAgo } = await import('../../web/controls.js');
  assert.equal(timeAgo(1000, 1030), 'now');
  assert.equal(timeAgo(1000, 1000 + 240), '4 min');
  assert.equal(timeAgo(1000, 1000 + 7200), '2 h');
  assert.equal(timeAgo(1000, 1000 + 3 * 86400), '3 d');
  assert.equal(timeAgo(2000, 1000), 'now'); // a phone clock behind the PC's
});
