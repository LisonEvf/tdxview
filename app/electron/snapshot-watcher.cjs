'use strict';

/**
 * Background snapshot watcher.  Polls the local worker's health (read-only),
 * persists the last seen asOf, and notifies once when a newer snapshot lands.
 * It never runs a research round or consumes holdout.
 */
function createSnapshotWatcher({ request, notify, readState, writeState, logger = () => {}, now = () => new Date(), dueEnabled = true }) {
  let state = readState() || {};
  let busy = false;
  async function tick() {
    if (busy) return null;
    busy = true;
    try {
      const health = await request('health', {});
      const asOf = health && health.asOf ? String(health.asOf) : '';
      if (!asOf) return null;
      let changed = false;
      let previous = null;
      if (!state.lastAsOf) {
        state = { ...state, lastAsOf: asOf };
        writeState(state);
      } else if (asOf > String(state.lastAsOf)) {
        previous = String(state.lastAsOf);
        state = { ...state, lastAsOf: asOf };
        writeState(state);
        changed = true;
        notify({
          title: 'TDXView 新数据快照',
          body: `数据快照 ${previous} → ${asOf}。请打开自动研究重新做严格预筛与冻结；旧留出不能复用。`,
        });
      }
      let dueCount = 0;
      try {
        const brief = await request('factor_research_p2_brief', {});
        dueCount = Number(brief && brief.dueHypothesisCount) || 0;
        const dayKey = now().toISOString().slice(0, 10);
        if (dueEnabled && dueCount > 0 && state.lastDueNoticeDay !== dayKey) {
          state = { ...state, lastDueNoticeDay: dayKey };
          writeState(state);
          notify({
            title: 'TDXView 假设卡到期',
            body: `${dueCount} 张人工假设卡到期待复核。请打开自动研究查看 dueWorkup；到期不等于证伪，也不等于可交易。`,
          });
        }
      } catch (error) {
        logger(error && error.message ? error.message : String(error));
      }
      return { changed, previous, asOf, dueCount };
    } catch (error) {
      logger(error && error.message ? error.message : String(error));
      return null;
    } finally {
      busy = false;
    }
  }
  return { tick, getState: () => state };
}

function startSnapshotWatcher(options) {
  const watcher = createSnapshotWatcher(options);
  const intervalMs = Math.max(1000, Number(options.intervalMs) || 5 * 60 * 1000);
  const initialDelayMs = Math.max(0, Number(options.initialDelayMs ?? 15000));
  let timer = null;
  const run = () => { watcher.tick().catch(() => {}); };
  timer = setTimeout(() => {
    run();
    timer = setInterval(run, intervalMs);
    if (timer.unref) timer.unref();
  }, initialDelayMs);
  if (timer.unref) timer.unref();
  watcher.stop = () => {
    if (timer) clearTimeout(timer);
    if (timer) clearInterval(timer);
    timer = null;
  };
  return watcher;
}

module.exports = { createSnapshotWatcher, startSnapshotWatcher };
