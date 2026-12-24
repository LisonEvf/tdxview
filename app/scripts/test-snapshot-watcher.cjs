'use strict';
const assert = require('assert');
const { createSnapshotWatcher } = require('../electron/snapshot-watcher.cjs');

(async () => {
  let health = { asOf: '2026-12-18' };
  let dueCount = 0;
  let state = { lastAsOf: '2026-12-18', enabled: true };
  let today = '2026-12-22T01:00:00Z';
  const notifications = [];
  const watcher = createSnapshotWatcher({
    request: async (method) => {
      if (method === 'health') return health;
      if (method === 'factor_research_p2_brief') return { dueHypothesisCount: dueCount };
      throw new Error(`unexpected ${method}`);
    },
    notify: (payload) => notifications.push(payload),
    readState: () => state,
    writeState: (next) => { state = next; },
    now: () => new Date(today),
    logger: () => {},
  });
  let result = await watcher.tick();
  assert.equal(result.changed, false);
  assert.equal(result.dueCount, 0);
  assert.equal(state.lastAsOf, '2026-12-18');
  assert.equal(state.enabled, true);
  assert.equal(notifications.length, 0);

  health = { asOf: '2026-12-25' };
  result = await watcher.tick();
  assert.equal(result.changed, true);
  assert.equal(result.previous, '2026-12-18');
  assert.equal(notifications.length, 1);
  assert.match(notifications[0].body, /2026-12-18 → 2026-12-25/);
  assert.equal(state.lastAsOf, '2026-12-25');
  assert.equal(state.enabled, true);
  await watcher.tick();
  assert.equal(notifications.length, 1);

  dueCount = 2;
  result = await watcher.tick();
  assert.equal(result.dueCount, 2);
  assert.equal(notifications.length, 2);
  assert.equal(state.lastDueNoticeDay, '2026-12-22');
  assert.match(notifications[1].body, /2 张人工假设卡到期/);
  await watcher.tick();
  assert.equal(notifications.length, 2);
  today = '2026-12-23T01:00:00Z';
  await watcher.tick();
  assert.equal(notifications.length, 3);

  const beforeSuppressed = notifications.length;
  const suppressed = createSnapshotWatcher({
    request: async (method) => method === 'health' ? health : { dueHypothesisCount: 2 },
    notify: (payload) => notifications.push(payload),
    readState: () => ({ lastAsOf: '2026-12-25', enabled: true }),
    writeState: () => {},
    now: () => new Date(today),
    dueEnabled: false,
    logger: () => {},
  });
  const suppressedResult = await suppressed.tick();
  assert.equal(suppressedResult.dueCount, 2);
  assert.equal(notifications.length, beforeSuppressed);

  const failing = createSnapshotWatcher({
    request: async () => { throw new Error('worker unavailable'); },
    notify: () => { throw new Error('should not notify'); },
    readState: () => state,
    writeState: () => {},
    logger: () => {},
  });
  assert.equal(await failing.tick(), null);
  console.log('SNAPSHOT_WATCHER_TESTS_OK');
})().catch((error) => { console.error(error); process.exit(1); });
