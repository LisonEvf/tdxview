'use strict';

/**
 * Renderer-side pure logic unit tests.
 *
 * The chart UI is TypeScript; this script bundles the few pure modules with
 * the esbuild copy that ships with Vite and runs assertions in plain Node.
 * It requires no Electron window and takes a couple of seconds.
 */

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { buildSync } = require('esbuild');

const appDir = path.resolve(__dirname, '..');
const outDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tdxview-unit-'));

function loadTs(relativePath) {
  const source = path.join(appDir, relativePath);
  const outfile = path.join(outDir, path.basename(source).replace(/\.ts$/, '.cjs'));
  buildSync({
    entryPoints: [source],
    bundle: true,
    platform: 'node',
    format: 'cjs',
    outfile,
    logLevel: 'silent',
  });
  return require(outfile);
}

const indicators = loadTs('src/lib/indicators.ts');
const alerts = loadTs('src/lib/alerts.ts');
const drawings = loadTs('src/lib/drawings.ts');
const navigation = loadTs('src/lib/navigation.ts');
const agentTeam = loadTs('src/lib/agentTeam.ts');
const agentTools = loadTs('src/lib/agentTools.ts');
const autoDecision = loadTs('src/lib/autoDecision.ts');
const ingest = loadTs('src/lib/ingest.ts');

let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed += 1;
    console.log(`ok ${passed} - ${name}`);
  } catch (err) {
    console.error(`FAIL - ${name}`);
    console.error(err);
    process.exitCode = 1;
  }
}

const closeEnough = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);

// ---------------------------------------------------------------- indicators
test('default indicator state has configs and five enabled indicators', () => {
  const state = indicators.createDefaultIndicatorState();
  assert.strictEqual(indicators.countActiveIndicators(state), 5);
  assert.strictEqual(state.ma5.enabled, true);
  assert.strictEqual(state.rsi.enabled, false);
  assert.strictEqual(state.rsi.params.period, 14);
  assert.strictEqual(state.macd.params.fast, 12);
  assert.strictEqual(indicators.indicatorLabel(indicators.INDICATOR_MAP.rsi, state.rsi), 'RSI (14)');
});

test('legacy boolean indicator storage migrates without losing toggles', () => {
  const migrated = indicators.sanitizeIndicatorState({ ma5: false, rsi: true, kdj: true, madeUpKey: true });
  assert.strictEqual(migrated.ma5.enabled, false);
  assert.strictEqual(migrated.rsi.enabled, true);
  assert.strictEqual(migrated.rsi.params.period, 14);
  assert.strictEqual(migrated.kdj.enabled, true);
  assert.strictEqual(migrated.ma10.enabled, true);
  assert.ok(!('madeUpKey' in migrated));
});

test('invalid and out-of-range indicator params are clamped to defaults/bounds', () => {
  const state = indicators.sanitizeIndicatorState({
    rsi: { enabled: true, params: { period: 999 } },
    macd: { enabled: false, params: { fast: 'oops', slow: 5, signal: 2 } },
    boll20: { enabled: true, params: { stdDev: 2.6 } },
  });
  assert.strictEqual(state.rsi.enabled, true);
  assert.strictEqual(state.rsi.params.period, 250);
  assert.strictEqual(state.macd.params.fast, 12);
  assert.strictEqual(state.macd.params.slow, 5);
  assert.strictEqual(state.boll20.params.stdDev, 2.5); // snapped to step 0.5
  const clamped = indicators.setIndicatorParam(state, 'rsi', 'period', 1);
  assert.strictEqual(clamped.rsi.params.period, 2);
  assert.strictEqual(state.rsi.params.period, 250, 'setIndicatorParam is immutable');
});

test('dynamic indicator labels follow edited params', () => {
  let state = indicators.createDefaultIndicatorState();
  state = { ...state, rsi: { enabled: true, params: { period: 6 } } };
  assert.strictEqual(indicators.indicatorLabel(indicators.INDICATOR_MAP.rsi, state.rsi), 'RSI (6)');
  state = { ...state, macd: { enabled: true, params: { fast: 6, slow: 13, signal: 5 } } };
  assert.strictEqual(indicators.indicatorLabel(indicators.INDICATOR_MAP.macd, state.macd), 'MACD (6, 13, 5)');
  state = { ...state, boll20: { enabled: true, params: { period: 10, stdDev: 2.5 } } };
  assert.strictEqual(indicators.indicatorLabel(indicators.INDICATOR_MAP.boll20, state.boll20), 'BOLL (10, 2.5)');
});

test('RSI and BOLL accept edited params and produce finite values', () => {
  const closes = Array.from({ length: 80 }, (_, i) => 10 + i * 0.1 + Math.sin(i / 2) * 3);
  const rsi6 = indicators.rsi(closes, 6);
  const rsi14 = indicators.rsi(closes, 14);
  assert.ok(rsi6[6] != null && Number.isFinite(rsi6[6]));
  assert.strictEqual(rsi6[5], null);
  assert.ok(rsi14[14] != null);
  assert.notStrictEqual(rsi6[20], rsi14[20]);
  const band = indicators.bollinger(closes, 10, 1.5);
  for (let i = 9; i < closes.length; i += 1) {
    assert.ok(band.middle[i] != null);
    closeEnough(band.upper[i] - band.middle[i], band.middle[i] - band.lower[i]);
  }
});

test('KDJ smoothing params default to the legacy 3/3 behaviour', () => {
  const highs = Array.from({ length: 40 }, (_, i) => 10 + i);
  const lows = highs.map((v) => v - 2);
  const closes = highs.map((v) => v - 0.5);
  const legacy = indicators.kdj(highs, lows, closes, 9);
  const explicit = indicators.kdj(highs, lows, closes, 9, 3, 3);
  assert.deepStrictEqual(legacy.k, explicit.k);
  assert.deepStrictEqual(legacy.d, explicit.d);
  const fast = indicators.kdj(highs, lows, closes, 9, 1, 1);
  assert.notDeepStrictEqual(fast.k, legacy.k);
});

test('builtin indicator templates are independent copies and round-trip sanitize', () => {
  const templates = indicators.builtinIndicatorTemplates();
  assert.ok(templates.length >= 4);
  const trend = templates.find((t) => t.id === 'trend');
  assert.ok(trend.state.ma20.enabled && trend.state.macd.enabled && trend.state.ema20.enabled);
  const copy = indicators.cloneIndicatorState(trend.state);
  copy.rsi.enabled = true;
  copy.rsi.params.period = 6;
  assert.strictEqual(trend.state.rsi.enabled, false);
  assert.strictEqual(trend.state.rsi.params.period, 14);
  const restored = indicators.sanitizeIndicatorState(JSON.parse(JSON.stringify(copy)));
  assert.strictEqual(restored.rsi.params.period, 6);
  const custom = indicators.sanitizeCustomTemplates([
    { id: 'a', name: '我的模板', state: copy },
    { name: '', state: copy },
    null,
  ]);
  assert.strictEqual(custom.length, 1);
  assert.strictEqual(custom[0].builtin, false);
  assert.strictEqual(custom[0].state.rsi.enabled, true);
});

// -------------------------------------------------------------------- alerts
const mkBars = (closes) => closes.map((close, i) => ({ time: `2026-01-${String(i + 1).padStart(2, '0')}`, open: close, high: close, low: close, close, volume: 1 }));

test('price / percent alert conditions and missing-data handling', () => {
  const rule = {
    id: '1', symbol: 'CN.SH.600519', name: '贵州茅台', kind: 'price_above', threshold: 100,
    interval: '1D', period: 14, enabled: true, createdAt: '', lastTriggeredAt: null, triggerCount: 0, lastState: null,
  };
  assert.strictEqual(alerts.evaluateAlert(rule, { price: 101, changePct: 1 }), true);
  assert.strictEqual(alerts.evaluateAlert(rule, { price: 100, changePct: 1 }), false);
  assert.strictEqual(alerts.evaluateAlert(rule, { price: null, changePct: 1 }), null);
  assert.strictEqual(alerts.evaluateAlert({ ...rule, kind: 'price_below' }, { price: 99, changePct: -1 }), true);
  assert.strictEqual(alerts.evaluateAlert({ ...rule, kind: 'pct_above', threshold: 5 }, { price: 1, changePct: 6 }), true);
  assert.strictEqual(alerts.evaluateAlert({ ...rule, kind: 'pct_below', threshold: -5 }, { price: 1, changePct: -6 }), true);
  assert.strictEqual(alerts.evaluateAlert({ ...rule, kind: 'pct_above', threshold: 5 }, { price: 1, changePct: null }), null);
});

test('indicator alerts evaluate RSI and MA conditions from bars', () => {
  const upBars = mkBars(Array.from({ length: 40 }, (_, i) => 10 + i));
  const downBars = mkBars(Array.from({ length: 40 }, (_, i) => 100 - i));
  const base = {
    id: '2', symbol: 'CN.SH.600519', name: 'x', threshold: 70, interval: '1D', period: 14,
    enabled: true, createdAt: '', lastTriggeredAt: null, triggerCount: 0, lastState: null,
  };
  assert.strictEqual(alerts.evaluateAlert({ ...base, kind: 'rsi_above' }, { price: 1, changePct: 0, bars: upBars }), true);
  assert.strictEqual(alerts.evaluateAlert({ ...base, kind: 'rsi_above' }, { price: 1, changePct: 0, bars: downBars }), false);
  assert.strictEqual(alerts.evaluateAlert({ ...base, kind: 'rsi_below', threshold: 30 }, { price: 1, changePct: 0, bars: downBars }), true);
  assert.strictEqual(alerts.evaluateAlert({ ...base, kind: 'rsi_above' }, { price: 1, changePct: 0, bars: upBars.slice(0, 10) }), null);
  assert.strictEqual(alerts.evaluateAlert({ ...base, kind: 'close_above_ma', threshold: 0, period: 5 }, { price: 1, changePct: 0, bars: upBars }), true);
  assert.strictEqual(alerts.evaluateAlert({ ...base, kind: 'close_below_ma', threshold: 0, period: 5 }, { price: 1, changePct: 0, bars: upBars }), false);
  assert.strictEqual(alerts.evaluateAlert({ ...base, kind: 'close_above_ma', threshold: 0, period: 5 }, { price: 1, changePct: 0, bars: null }), null);
});

test('alert descriptions include threshold, interval and indicator period', () => {
  const base = {
    id: '3', symbol: 'CN.SH.600519', name: 'x', kind: 'price_above', threshold: 100,
    interval: '1D', period: 14, enabled: true, createdAt: '', lastTriggeredAt: null, triggerCount: 0, lastState: null,
  };
  assert.strictEqual(alerts.describeAlert(base), '价格高于 100元');
  assert.strictEqual(alerts.describeAlert({ ...base, kind: 'rsi_above', threshold: 70 }), 'RSI(14) > 70 · 日线');
  assert.strictEqual(alerts.describeAlert({ ...base, kind: 'close_below_ma', period: 20, interval: '1h' }), '收盘价 < MA(20) · 1时');
});

test('alert sanitizer drops invalid rules and clamps values', () => {
  const rules = alerts.sanitizeAlertRules([
    { id: 'a', symbol: 'CN.SH.600519', kind: 'price_above', threshold: 10, interval: '1D', period: 14, enabled: true },
    { symbol: 'not-a-symbol', kind: 'price_above', threshold: 10 },
    { symbol: 'CN.SZ.000001', kind: 'made_up', threshold: 10 },
    { symbol: 'CN.SZ.000001', kind: 'rsi_below', threshold: 30, interval: 'bogus', period: 9999, lastState: true, triggerCount: -4 },
  ]);
  assert.strictEqual(rules.length, 2);
  assert.strictEqual(rules[0].lastState, null);
  assert.strictEqual(rules[1].interval, '1D');
  assert.strictEqual(rules[1].period, 250);
  assert.strictEqual(rules[1].triggerCount, 0);
  assert.strictEqual(rules[1].lastState, true);
  assert.strictEqual(alerts.sanitizeAlertRules(null).length, 0);
});

test('makeAlertRule builds an edge-trigger-ready rule', () => {
  const rule = alerts.makeAlertRule({
    symbol: 'CN.SH.600519', name: '贵州茅台', kind: 'rsi_above', threshold: 70, interval: '1D', period: 14,
  });
  assert.strictEqual(rule.enabled, true);
  assert.strictEqual(rule.lastState, null);
  assert.strictEqual(rule.triggerCount, 0);
  assert.strictEqual(rule.lastTriggeredAt, null);
  assert.ok(rule.id);
  assert.strictEqual(alerts.ALERT_KINDS.length, 8);
});

// ------------------------------------------------------------------ drawings
test('new drawing tools: text/fib/measure factories and fib levels', () => {
  const p1 = { logical: 10, price: 100 };
  const p2 = { logical: 30, price: 120 };
  const text = drawings.makeDrawing('text', [p1], '支撑位');
  assert.strictEqual(text.type, 'text');
  assert.strictEqual(text.text, '支撑位');
  assert.strictEqual(drawings.makeDrawing('text', [p1]).text, '文本');
  const fib = drawings.makeDrawing('fib', [p1, p2]);
  assert.strictEqual(fib.text, undefined);
  assert.strictEqual(drawings.FIB_LEVELS.length, 7);
  assert.ok(drawings.FIB_LEVELS.includes(0.618));
  assert.deepStrictEqual(drawings.DRAWING_TYPES.slice(-3), ['text', 'fib', 'measure']);
  assert.strictEqual(drawings.makeDrawing('measure', [p1, p2]).color, '#4c8dff');
  assert.strictEqual(drawings.DRAWING_COLORS.length, 7);
});

test('drawing store sanitizer keeps legacy drawings and drops malformed ones', () => {
  const legacy = {
    'CN.SH.600519:1D': [
      { id: 'a', type: 'trend', points: [{ logical: 1, price: 2 }, { logical: 3, price: 4 }], color: '#4c8dff' },
      { id: 'b', type: 'hline', points: [{ logical: 1, price: 2 }], color: 'bad-color' },
    ],
    'CN.SH.600519:5m': [
      { id: 'c', type: 'text', points: [{ logical: 1, price: 2 }], color: '#f5c84c', text: 'x'.repeat(200) },
      { id: 'd', type: 'fib', points: [{ logical: 1, price: 2 }] }, // needs two valid points
      { id: 'e', type: 'bogus', points: [{ logical: 1, price: 2 }] },
      { id: 'f', type: 'measure', points: [{ logical: 'x', price: 2 }, { logical: 2, price: 3 }] },
    ],
    badKey: [{ id: 'g', type: 'hline', points: [{ logical: 1, price: 2 }] }],
    'CN.SZ.000001:1D': 'not-an-array',
  };
  const store = drawings.sanitizeDrawingStore(legacy);
  assert.strictEqual(store['CN.SH.600519:1D'].length, 2);
  assert.strictEqual(store['CN.SH.600519:1D'][0].type, 'trend');
  assert.strictEqual(store['CN.SH.600519:1D'][1].color, '#f5c84c');
  assert.strictEqual(store['CN.SH.600519:5m'].length, 1);
  assert.strictEqual(store['CN.SH.600519:5m'][0].text.length, 80);
  assert.ok(!('badKey' in store));
  assert.deepStrictEqual(drawings.sanitizeDrawingStore(null), {});
  assert.deepStrictEqual(drawings.sanitizeDrawingStore([]), {});
});

test('old trend/rect/vline drawing entries remain intact after sanitize', () => {
  const points = [{ logical: 1.5, price: 10.25 }, { logical: 9, price: 12.5 }];
  for (const type of ['trend', 'rect', 'measure', 'fib']) {
    const made = drawings.makeDrawing(type, points);
    const restored = drawings.sanitizeDrawingStore({ 'CN.SH.600519:1D': [made] })['CN.SH.600519:1D'][0];
    assert.strictEqual(restored.type, type);
    assert.deepStrictEqual(restored.points, points);
    assert.strictEqual(restored.id, made.id);
  }
});

// ---------------------------------------------------------------- navigation
test('primary navigation has unique entries and leaves dock panels out of TopBar', () => {
  const items = navigation.PRIMARY_NAV;
  assert.deepStrictEqual(items.map((item) => item.key), ['chart', 'factor', 'rotation', 'research', 'agent']);
  assert.strictEqual(new Set(items.map((item) => item.label)).size, items.length);
  assert.strictEqual(new Set(items.map((item) => item.key)).size, items.length);
  assert.ok(!items.some((item) => item.key === 'strategy' || item.key === 'data'), 'dock tabs are not top-level destinations');
});

test('left panel registry covers all 8 list types exactly once', () => {
  const items = navigation.LEFT_PANEL_TABS;
  assert.deepStrictEqual(items.map((item) => item.key), [
    'watchlist', 'gainers', 'losers', 'speed', 'gain5m', 'hot', 'turnover', 'amplitude',
  ]);
  assert.strictEqual(new Set(items.map((item) => item.label)).size, 8);
});

test('dock registry covers all 3 bottom tabs exactly once', () => {
  const items = navigation.DOCK_TABS;
  assert.deepStrictEqual(items.map((item) => item.key), ['overview', 'strategy', 'data']);
  assert.strictEqual(new Set(items.map((item) => item.label)).size, 3);
});

test('navigation surfaces consume one shared registry and keep duplicates removed', () => {
  const read = (file) => fs.readFileSync(path.join(appDir, 'src', file), 'utf8');
  assert.ok(read('components/TopBar.tsx').includes('PRIMARY_NAV'));
  assert.ok(read('components/WatchlistPanel.tsx').includes('LEFT_PANEL_TABS'));
  assert.ok(read('components/BottomDock.tsx').includes('DOCK_TABS'));
  assert.ok(!fs.existsSync(path.join(appDir, 'src', 'components', 'IconRail.tsx')), 'legacy icon rail stays removed');
  assert.ok(!read('components/ChartToolbar.tsx').includes('tb-factor-shortcut'), 'no toolbar factor shortcut duplicate');
  assert.ok(!read('components/BottomDock.tsx').includes('overview-open-btn'), 'no generic factor-lab CTA duplicate');
  assert.ok(!read('components/RightSidebar.tsx').includes('rs-link'), 'no generic factor-lab header-link duplicate');
});

// ---------------------------------------------------------- LLM agent team
test('research team has four distinct roles with lead, scout, validator and red team', () => {
  assert.deepStrictEqual(agentTeam.TEAM_ROLES.map((role) => role.id), ['lead', 'scout', 'validator', 'redteam']);
  assert.strictEqual(new Set(agentTeam.TEAM_ROLES.map((role) => role.label)).size, 4);
  assert.strictEqual(agentTeam.roleLabel('redteam'), '反方审稿人');
});

test('team plan parser accepts fenced JSON and fills missing assignments', () => {
  const plan = agentTeam.parseTeamPlan('```json\n{"route":"team","objective":"找出动量候选","summary":"先找再验","assignments":[{"role":"scout","task":"查动量"}]}\n```');
  assert.strictEqual(plan.route, 'team');
  assert.strictEqual(plan.objective, '找出动量候选');
  assert.strictEqual(plan.assignments.length, 3);
  assert.strictEqual(plan.assignments[0].task, '查动量');
  assert.ok(plan.assignments[1].task.includes('IC/ICIR'));
  assert.ok(plan.assignments[2].task.includes('红队') || plan.assignments[2].task.includes('检查'));
});

test('team plan parser defaults to full team when JSON is malformed and keeps quick mode empty', () => {
  const fallback = agentTeam.parseTeamPlan('not json at all');
  assert.strictEqual(fallback.route, 'team');
  assert.strictEqual(fallback.assignments.length, 3);
  const quick = agentTeam.parseTeamPlan('{"route":"quick","summary":"概念解释"}');
  assert.strictEqual(quick.route, 'quick');
  assert.deepStrictEqual(quick.assignments, []);
  assert.deepStrictEqual(agentTeam.extractJsonObject('prefix {"a":1} suffix'), { a: 1 });
});

test('agent tool registry exposes read-only research state and custom-factor search metadata', () => {
  assert.strictEqual(agentTools.AGENT_TOOLS.length, 9);
  const state = agentTools.AGENT_TOOLS.find((tool) => tool.function.name === 'get_research_state');
  assert.ok(state);
  assert.ok(state.function.description.includes('只读'));
  const search = agentTools.AGENT_TOOLS.find((tool) => tool.function.name === 'search_factors');
  assert.ok(search.function.description.includes('OF_...@version'));
  assert.ok(agentTeam.summarizeToolResult('get_research_state', {
    roundCount: 2, trialCount: 44, rounds: [{ gatePassed: 1, evaluated: 10 }],
  }).includes('2 轮'));
});

test('agent system prompts describe strict P2 holdout flow and G0b tradability limits', () => {
  const source = fs.readFileSync(path.join(appDir, 'src', 'lib', 'agentTeam.ts'), 'utf8');
  assert.ok(!source.includes('P2 严格留出锁定尚未实现'), 'stale unimplemented P2 claim must stay removed');
  for (const phrase of ['严格研究 P2 已实现', 'screen 只用训练 + 验证', 'HOLDOUT_CONSUMED', 'latestBatchDetail', 'G0b 未 ready', '最高也只是 research_candidate']) {
    assert.ok(source.includes(phrase), `agent prompt should mention ${phrase}`);
  }
  assert.ok(source.includes('currentSnapshotBatchCount') || source.includes('strictP2.nextActions') || source.includes('strictP2'), 'agent prompts should reference strictP2 state');
});

test('one-trigger auto decision separates mining, direction eligibility and factor use', () => {
  const round = {
    counts: { evaluated: 12, gatePassed: 2 },
    candidates: [
      { id: 'single:ROC20:+1', name: 'ROC20', gate: { passed: true }, members: [{ factor: 'ROC20', direction: 1 }] },
      { id: 'single:KLEN:-1', name: 'KLEN', gate: { passed: true }, members: [{ factor: 'KLEN', direction: -1 }] },
      { id: 'single:VMA20:+1', name: 'VMA20', gate: { passed: false }, members: [{ factor: 'VMA20', direction: 1 }] },
    ],
  };
  assert.deepStrictEqual(autoDecision.eligibleRotationFactors(round), ['ROC20']);
  const rotation = {
    params: { rebalanceCount: 24, activeRebalanceCount: 20 },
    metrics: { totalReturn: 0.12, excessTotalReturn: 0.05, maxDrawdown: -0.08, sharpe: 1.2 },
    periods: [{ date: '2026-12-04', cutoffDate: '2026-12-02', selectedFactors: [{ factor: 'ROC20', rollingIcir: 0.31 }] }],
  };
  const use = autoDecision.buildAutoDecision(round, rotation);
  assert.strictEqual(use.action, 'use');
  assert.strictEqual(use.rotation.periodDate, '2026-12-04');
  assert.deepStrictEqual(use.rotation.selectedFactors.map((x) => x.factor), ['ROC20']);
  assert.ok(use.headline.includes('使用 1 个因子'));
  assert.ok(use.limits.includes('不是严格 G4'));

  const cashRotation = { ...rotation, periods: [{ date: '2026-12-04', cutoffDate: '2026-12-02', selectedFactors: [] }] };
  assert.strictEqual(autoDecision.buildAutoDecision(round, cashRotation).action, 'cash');
  const negativeOnly = { ...round, candidates: [round.candidates[1]] };
  assert.strictEqual(autoDecision.buildAutoDecision(negativeOnly, null).action, 'blocked');
  assert.strictEqual(autoDecision.buildAutoDecision({ counts: { evaluated: 4, gatePassed: 0 }, candidates: [] }, null).action, 'observe');
});

test('ingest status helpers describe running progress and terminal runs', () => {
  const running = {
    enabled: true,
    running: true,
    phase: 'daily',
    progress: { done: 120, total: 5583 },
    targetDate: '2026-12-24',
  };
  assert.strictEqual(ingest.ingestProgressText(running), '写入日线… 120/5583');
  assert.strictEqual(ingest.ingestPhaseLabel('minutes'), '写入分钟线…');
  assert.strictEqual(ingest.ingestIsRunning(running), true);
  assert.strictEqual(ingest.ingestIsRunning({ ...running, running: false }), false);
  const done = {
    ...running,
    running: false,
    phase: 'done',
    message: '已落库 2026-12-24',
    lastRun: {
      status: 'done',
      origin: 'auto',
      targetDate: '2026-12-24',
      finishedAt: '2026-12-24T16:05:00',
      counts: { daily: 5583, minuteRows: 1300000, quotes: 5587 },
    },
  };
  assert.strictEqual(ingest.ingestProgressText(done), '已落库 2026-12-24');
  assert.ok(ingest.summarizeIngestRun(done.lastRun).includes('2026-12-24 已落库：日线 5583'));
  assert.ok(ingest.summarizeIngestRun({ status: 'error', error: 'boom' }).includes('boom'));
  assert.strictEqual(ingest.ingestProgressText(null), '读取落库状态…');
});

test('backfill status helpers describe range progress and terminal runs', () => {
  const running = {
    running: true,
    phase: 'minute',
    progress: { done: 500, total: 2000, unit: 'symbol-date', currentDate: '2026-12-23' },
    job: { start: '2026-12-21', end: '2026-12-24', datasets: ['daily', 'minute'] },
  };
  assert.strictEqual(ingest.backfillProgressText(running), '回补分钟线… 500/2000 · 2026-12-23');
  assert.strictEqual(ingest.backfillPhaseLabel('cancelled'), '已停止');
  const done = {
    ...running,
    running: false,
    phase: 'done',
    message: '回补完成',
    lastRun: {
      status: 'done',
      start: '2026-12-21',
      end: '2026-12-24',
      datasets: ['daily'],
      finishedAt: '2026-12-24T17:10:00',
      counts: { dailyRows: 12, minuteRows: 0 },
    },
  };
  assert.strictEqual(ingest.backfillProgressText(done), '回补完成');
  assert.ok(ingest.summarizeBackfillRun(done.lastRun).includes('日线 12 行'));
  assert.ok(ingest.summarizeBackfillRun({ ...done.lastRun, status: 'error', error: 'boom' }).includes('boom'));
  assert.strictEqual(ingest.backfillProgressText(null), '读取回补状态…');
});

console.log(`\n${passed} passed${process.exitCode ? ' (with failures)' : ''}`);
try {
  fs.rmSync(outDir, { recursive: true, force: true });
} catch (_) {}
