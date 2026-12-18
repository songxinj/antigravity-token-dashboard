// Zero-dependency Node frontend unit tests (run: node --test tests/test_frontend.mjs)
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');

const UI_MODULES = [
  'assets/app/filters-date.js',
  'assets/app/filters-popovers.js',
  'assets/app/filters.js',
  'assets/app/render-kpi-cost.js',
  'assets/app/render-speed.js',
  'assets/app/overview-data.js',
  'assets/app/render-overview.js',
  'assets/app/tools-analytics.js',
  'assets/app/render-tools.js',
  'assets/app/table-export.js',
  'assets/app/render-table-drawer.js',
  'assets/app/table-controls.js',
  'assets/app/render-model-table.js',
  'assets/app/drawer-view-model.js',
  'assets/app/render-drawer-server.js',
  'assets/app/render-drawer.js',
  'assets/app/render-drawer-charts.js',
  'assets/app/sync-nav.js',
  'assets/app/sync-scheduler.js',
  'assets/app/sync.js'
];

// Optional split modules from frontend-ui that may still be mid-landing during parallel work
const OPTIONAL_SPLIT_MODULES = new Set([
  'assets/charts/axes.js',
  'assets/charts/hover.js',
  'assets/charts/sparkline.js',
  'assets/charts/line.js',
  'assets/charts/donut-legend.js',
  'assets/app/overview-data.js',
  'assets/app/table-controls.js',
  'assets/app/drawer-view-model.js'
]);

function createSandbox(extraFiles = []) {
  const storage = new Map();
  const toasts = [];
  const docEl = {
    getAttribute: () => 'dark',
    setAttribute: () => {},
    classList: { add: () => {}, remove: () => {}, toggle: () => {}, contains: () => false },
    clientWidth: 1400,
    scrollHeight: 2000
  };
  const noopEl = (tag = 'div') => ({
    tagName: String(tag).toUpperCase(),
    hidden: false,
    textContent: '',
    innerHTML: '',
    value: '',
    title: '',
    className: '',
    style: {},
    classList: { add: () => {}, remove: () => {}, toggle: () => {}, contains: () => false },
    setAttribute: () => {},
    removeAttribute: () => {},
    addEventListener: () => {},
    querySelectorAll: () => [],
    querySelector: () => null,
    appendChild: () => {},
    focus: () => {},
    contains: () => false,
    scrollIntoView: () => {},
    getBoundingClientRect: () => ({ left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 })
  });

  const ctx = {
    console,
    Math,
    Date,
    Number,
    String,
    Boolean,
    Array,
    Object,
    RegExp,
    Error,
    Map,
    Set,
    Float64Array,
    Int32Array,
    Uint32Array,
    Uint8Array,
    JSON,
    Intl,
    isFinite,
    isNaN,
    parseInt,
    parseFloat,
    encodeURIComponent,
    decodeURIComponent,
    AbortController,
    URLSearchParams,
    setTimeout: (fn, ms) => {
      const t = setTimeout(fn, ms);
      // Only unref long background timers (e.g. auto-sync); short test timers must keep the event loop alive on Node 22.
      if (t && typeof t.unref === 'function' && Number(ms) >= 500) t.unref();
      return t;
    },
    clearTimeout,
    requestAnimationFrame: (cb) => {
      const t = setTimeout(() => cb(Date.now()), 0);
      if (t && typeof t.unref === 'function') t.unref();
      return t;
    },
    cancelAnimationFrame: (id) => clearTimeout(id),
    performance: { now: () => Date.now() },
    localStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k)
    },
    document: {
      documentElement: docEl,
      body: noopEl(),
      readyState: 'loading',
      hidden: false,
      getElementById: () => noopEl('div'),
      createElement: (tag) => noopEl(tag),
      createElementNS: (_ns, tag) => noopEl(tag),
      createDocumentFragment: () => noopEl('fragment'),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {}
    },
    addEventListener: () => {},
    innerWidth: 1400,
    innerHeight: 900,
    scrollY: 0,
    scrollTo: () => {},
    location: { protocol: 'file:' },
    __toasts: toasts,
    __noopEl: noopEl
  };
  ctx.window = ctx;
  ctx.globalThis = ctx;
  vm.createContext(ctx);

  const loadFiles = [
    'assets/charts.js',
    'assets/charts/axes.js',
    'assets/charts/tooltip.js',
    'assets/charts/hover.js',
    'assets/charts/cartesian.js',
    'assets/charts/sparkline.js',
    'assets/charts/bar-line.js',
    'assets/charts/line.js',
    'assets/charts/donut-legend.js',
    'assets/charts/categorical.js',
    'assets/charts/heatmap.js',
    'assets/charts/hbar.js',
    'assets/app/state.js',
    'assets/app/formatters.js',
    'assets/app/ui-utils.js',
    'assets/app/pricing-catalog.js',
    'assets/app/pricing.js',
    'assets/app/pricing-sync-client.js',
    'assets/app/pricing-modal.js',
    'assets/app/api-client.js',
    'assets/app/timelines.js',
    'assets/app/client-aggregator.js',
    'assets/app/conv-tree.js',
    'assets/app/data-engine.js',
    'assets/app/server-overview-adapter.js',
    'assets/app/server-adapter.js',
    'assets/app/url-state.js',
    ...extraFiles
  ];
  for (const rel of loadFiles) {
    const fullPath = path.join(ROOT, rel);
    if (OPTIONAL_SPLIT_MODULES.has(rel) && !fs.existsSync(fullPath)) continue;
    const code = fs.readFileSync(fullPath, 'utf8');
    vm.runInContext(code, ctx, { filename: rel });
  }

  // Stub UI renderers not loaded in lightweight pure-engine sandboxes
  const App = ctx.AgyApp;
  const toastBox = noopEl();
  toastBox.appendChild = (el) => {
    toasts.push(String(el && el.textContent ? el.textContent : ''));
  };
  App.dom.toastBox = toastBox;
  App.dom.emptyState = noopEl();
  App.dom.dashboardContent = noopEl();
  App.dom.generatedAtBadge = noopEl();
  App.dom.dataSummaryBadge = noopEl();
  if (!App.populateFilterOptions) App.populateFilterOptions = () => {};
  if (!App.syncDateControlsUI) App.syncDateControlsUI = () => {};
  if (!App.syncTableTabUI) App.syncTableTabUI = () => {};
  if (!App.syncQuickNavVisibility) App.syncQuickNavVisibility = () => {};
  if (!App.updateQuickNavScrollSpy) App.updateQuickNavScrollSpy = () => {};
  if (!App.renderKpis) App.renderKpis = () => {};
  if (!App.renderCostSummary) App.renderCostSummary = () => {};
  if (!App.renderSparklines) App.renderSparklines = () => {};
  if (!App.renderSpeedSection) App.renderSpeedSection = () => {};
  if (!App.renderCharts) App.renderCharts = () => {};
  if (!App.applyTableFilterSortAndRender) App.applyTableFilterSortAndRender = () => {};
  if (!App.applyModelTableFilterSortAndRender) App.applyModelTableFilterSortAndRender = () => {};
  if (!App.renderDrawerContent) App.renderDrawerContent = () => {};
  if (!App.resetFiltersToDefault) {
    App.resetFiltersToDefault = () => {
      App.state.preset = 'all';
      App.state.startDate = App.state.globalMinDate;
      App.state.endDate = App.state.globalMaxDate;
      App.state.selectedModels = new Set(App.state.sortedModels.map((m) => m.idx));
      App.state.selectedWorkspaces = new Set(App.state.workspaces.map((w) => w.name));
    };
  }

  return ctx;
}

test('Charts: fmt, fmtFull, fmtDual, niceScale, and weighted bucketValues (B7)', () => {
  const { Charts } = createSandbox();
  assert.equal(Charts.fmt(0), '0');
  assert.equal(Charts.fmt(-0), '0');
  assert.equal(Charts.fmt(950), '950');
  assert.equal(Charts.fmt(1540), '1.54K');
  assert.equal(Charts.fmt(12500000), '12.5M');
  assert.equal(Charts.fmt(2550000000), '2.55B');
  assert.equal(Charts.fmt(1200000000000), '1.2T');
  assert.equal(Charts.fmtFull(1234567), '1,234,567');
  const d500 = JSON.parse(JSON.stringify(Charts.fmtDual(500)));
  assert.deepEqual(d500, { compact: '500', full: '500', same: true });
  const d1540 = JSON.parse(JSON.stringify(Charts.fmtDual(1540)));
  assert.deepEqual(d1540, { compact: '1.54K', full: '1,540', same: false });

  const scale = Charts.niceScale(730, 4, false);
  assert.ok(scale.max >= 730 && scale.ticks.length >= 2 && scale.ticks[0] === 0 && scale.ticks[scale.ticks.length - 1] === scale.max);

  // B7 weighted bucket avg: (100 tok in 1s -> 100 tok/s) + (90 tok in 9s -> 10 tok/s)
  // Unweighted avg = 55; exact weighted Σout / Σdur = 190 / 10 = 19 tok/s!
  const bks = Charts.bucketValues([100, 10, null, 40], 3, 'avg', [1, 9, 0, 2]);
  assert.equal(bks.length, 2);
  assert.equal(bks[0].valid, 2);
  assert.ok(Math.abs(bks[0].value - 19) < 1e-9, `expected 19, got ${bks[0].value}`);
  assert.equal(bks[1].value, 40);

  // Bucket with all nulls stays null
  const nullBks = Charts.bucketValues([null, null], 2, 'avg', [0, 0]);
  assert.equal(nullBks[0].value, null);
});

test('Pricing (D5 & #92 & #94): Tiered preserved, Browser Subagent & Context Compaction fallback, 6.7075 CNY rate', () => {
  const { AgyApp } = createSandbox();
  assert.equal(AgyApp.DEFAULT_USD_CNY_RATE, 6.7075);

  // Preserve Tiered as distinct pricing family while stripping effort tiers
  assert.equal(AgyApp.getPricingFamily('Gemini 4 Neon (XHigh)'), 'Gemini 4 Neon');
  assert.equal(AgyApp.getPricingFamily('Gemini 4 Hydrogen Tiered (High)'), 'Gemini 4 Hydrogen Tiered');
  assert.equal(AgyApp.getPricingFamily('Gemini 3.8 Flash (Tiered)'), 'Gemini 3.8 Flash (Tiered)');
  assert.equal(AgyApp.getPricingFamily('Orchestrator (Neon)'), 'Orchestrator (Neon)');
  assert.equal(AgyApp.getPricingFamily('Claude Opus 4.6 (Thinking)'), 'Claude Opus 4.6');

  // Official 2026-11-27 rates & fallback flags (incl. 1018 & 1050 models)
  const browserP = JSON.parse(JSON.stringify(AgyApp.getDefaultModelPrice('Gemini Browser Subagent')));
  assert.deepEqual(browserP, { input: 0.75, cache: 0.075, output: 3.75, isFallback: false });

  assert.equal(AgyApp.getPricingFamily('Gemini Flash (Compaction)'), 'Gemini Flash (Compaction)');
  const compP = JSON.parse(JSON.stringify(AgyApp.getDefaultModelPrice('Gemini Flash (Compaction)')));
  assert.deepEqual(compP, { input: 0.75, cache: 0.075, output: 3.75, isFallback: false });

  const ccP = AgyApp.getDefaultModelPrice('Context Compaction');
  assert.equal(ccP.isFallback, true);

  const neonP = JSON.parse(JSON.stringify(AgyApp.getDefaultModelPrice('Gemini 4 Neon (XHigh)')));
  assert.deepEqual(neonP, { input: 3.0, cache: 0.15, output: 15.0, isFallback: false });

  // Exact cost + cache savings calculation
  const models = ['Gemini 4 Neon (XHigh)', 'Gemini Browser Subagent'];
  const summary = AgyApp.computeCostFromModelArrays(
    models,
    new Float64Array([1_000_000, 1_000_000]),
    new Float64Array([10_000_000, 0]),
    new Float64Array([1_000_000, 1_000_000])
  );
  // Neon: 3 + 1.5 + 15 = 19.5; Browser: 0.75 + 0 + 3.75 = 4.5 -> total = 24.0
  // Saved: 10M * (3.0 - 0.15) / 1M = 28.5
  assert.ok(Math.abs(summary.total - 24.0) < 1e-9);
  assert.ok(Math.abs(summary.saved - 28.5) < 1e-9);
  assert.equal(AgyApp.fmtMoney(100, 'CNY'), '¥670.75');
});

test('Conversation Tree (D3-FE): 3-level nesting, cycle protection, orphans & human @[Quote] guard', () => {
  const { AgyApp } = createSandbox();
  const convs = [
    { id: 'root', title: 'Main', user_msgs: 5 },
    { id: 'sub1', title: 'Sub 1', parent: 'root', agent: 'code-auditor', user_msgs: 0 },
    { id: 'sub2', title: 'Sub 2', parent: 'sub1', user_msgs: 0 }, // 2nd-level subagent (0 user_msgs)
    { id: 'quote', title: 'Human Quote', parent: 'root', user_msgs: 3 }, // D3-FE: human @[Quote] MUST NOT merge!
    { id: 'orphan', title: 'Orphan Sub', parent: 'missing-id', agent: 'helper', user_msgs: 0 },
    { id: 'cycA', title: 'Cycle A', parent: 'cycB', agent: 'a', user_msgs: 0 },
    { id: 'cycB', title: 'Cycle B', parent: 'cycA', agent: 'b', user_msgs: 0 }
  ];
  const tree = AgyApp.buildConversationTree(convs);

  // 3-level rollup
  assert.equal(tree.root[0], 0);
  assert.equal(tree.root[1], 0);
  assert.equal(tree.depth[1], 1);
  assert.equal(tree.root[2], 0);
  assert.equal(tree.depth[2], 2);

  // Human @[Quote] stays its own root (NOT merged into root, NOT marked orphan)
  assert.equal(tree.parent[3], -1);
  assert.equal(tree.root[3], 3);
  assert.equal(tree.orphan[3], 0);

  // Missing parent subagent is flagged orphan and stays standalone root
  assert.equal(tree.root[4], 4);
  assert.equal(tree.orphan[4], 1);

  // Cycle breaks cleanly without infinite loop
  assert.ok(tree.root[5] === 5 || tree.root[6] === 6);
});

test('PoP Bounds (D4 & #108): elapsed-time alignment on today/7d, full-day on yesterday, complete-history guard on 90d', () => {
  const { AgyApp } = createSandbox();
  const now = new Date();
  const todayStr = AgyApp.toLocalDateStr(now);
  const yestStr = AgyApp.shiftDayStr(todayStr, -1);

  // Dataset has 94 days of history
  AgyApp.state.globalMinDate = AgyApp.shiftDayStr(todayStr, -93);
  AgyApp.state.globalMaxDate = todayStr;

  // 1. Today -> 较昨日同期 with elapsed-time end aligned to current clock time
  AgyApp.state.preset = 'today';
  AgyApp.state.startDate = todayStr;
  AgyApp.state.endDate = todayStr;
  const bToday = AgyApp.getPreviousTimeBounds({ isRolling24h: false });
  assert.ok(bToday !== null);
  assert.equal(bToday.label, '较昨日同期');
  assert.ok(bToday.endTsExcl <= AgyApp.parseLocalDayStartEpoch(todayStr));
  assert.ok(bToday.endTsExcl >= bToday.startTs);

  // 2. Yesterday -> 较前日 (full completed day)
  AgyApp.state.preset = 'yesterday';
  AgyApp.state.startDate = yestStr;
  AgyApp.state.endDate = yestStr;
  const bYest = AgyApp.getPreviousTimeBounds({ isRolling24h: false });
  assert.ok(bYest !== null);
  assert.equal(bYest.label, '较前日');
  assert.equal(bYest.endTsExcl, AgyApp.parseLocalDayStartEpoch(yestStr));

  // 3. 7d ending today -> 较前 7 天同期 (has complete history)
  AgyApp.state.preset = '7d';
  AgyApp.state.startDate = AgyApp.shiftDayStr(todayStr, -6);
  AgyApp.state.endDate = todayStr;
  const b7d = AgyApp.getPreviousTimeBounds({ isRolling24h: false });
  assert.ok(b7d !== null);
  assert.equal(b7d.label, '较前 7 天同期');

  // 4. 90d on 94-day history -> prevStart is ~179 days ago < globalMinDate -> MUST return null (#108)!
  AgyApp.state.preset = '90d';
  AgyApp.state.startDate = AgyApp.shiftDayStr(todayStr, -89);
  AgyApp.state.endDate = todayStr;
  const b90d = AgyApp.getPreviousTimeBounds({ isRolling24h: false });
  assert.equal(b90d, null);

  // 5. 30d on 94-day history -> prevStart is 59 days ago >= 93 days ago -> valid!
  AgyApp.state.preset = '30d';
  AgyApp.state.startDate = AgyApp.shiftDayStr(todayStr, -29);
  AgyApp.state.endDate = todayStr;
  const b30d = AgyApp.getPreviousTimeBounds({ isRolling24h: false });
  assert.ok(b30d !== null);
  assert.equal(b30d.label, '较前 30 天同期');
});

test('Rolling 24h Timeline (D6): 25 chronological clock-hour slots with zero slot-0 folding', () => {
  const { AgyApp } = createSandbox();
  // Local 2026-11-27 21:46:10
  const endSec = Math.floor(new Date(2026, 10, 27, 21, 46, 10).getTime() / 1000);
  const startSec = endSec - 86400; // 2026-11-26 21:46:10
  const hits = [
    { ts: startSec + 30, inp: 100, cache: 0, out: 10, tot: 110, root: 0, dur: 1, spd: 10 }, // 11-26 21:46:40 -> slot 0
    { ts: Math.floor(new Date(2026, 10, 26, 22, 15, 0).getTime() / 1000), inp: 200, cache: 0, out: 20, tot: 220, root: 0, dur: 1, spd: 20 }, // slot 1
    { ts: endSec - 10, inp: 300, cache: 0, out: 30, tot: 330, root: 0, dur: 1, spd: 30 } // 11-27 21:46:00 -> slot 24
  ];
  const tl = AgyApp.buildRolling24hTimeline(hits, endSec);
  assert.equal(tl.slots.length, 25);
  assert.equal(tl.slots[0].total, 110);
  assert.equal(tl.slots[1].total, 220);
  assert.equal(tl.slots[24].total, 330);
  assert.equal(tl.tooltipLabels[0], '11-26 21:46–21:59');
  assert.equal(tl.tooltipLabels[24], '11-27 21:00–21:46');

  // 23:59:10 rounds endSec up to next-day 00:00:00 -> endDate matches rollingEndSec date (no 1-day skew)
  const lateNight = new Date(2026, 10, 30, 23, 59, 10);
  const lateRange = AgyApp.computePresetRange('24h', lateNight);
  assert.equal(lateRange.rollingEndSec, Math.floor(new Date(2026, 11, 1, 0, 0, 0).getTime() / 1000));
  assert.equal(lateRange.endDate, '2026-12-01');

  // Exact hour boundary 11:00:00 (e.g. 10:59:10 ceil) drops empty future 11:00–11:00 tail slot, keeps active one
  const hourEnd = Math.floor(new Date(2026, 10, 27, 11, 0, 0).getTime() / 1000);
  const hit1059 = { ts: hourEnd - 50, inp: 100, cache: 0, out: 20, tot: 120, root: 0, dur: 1, spd: 20 };
  const tlNoTail = AgyApp.buildRolling24hTimeline([hit1059], hourEnd);
  assert.equal(tlNoTail.slots.length, 24);
  assert.equal(tlNoTail.labels[tlNoTail.labels.length - 1], '10:00');
  assert.equal(tlNoTail.slots[tlNoTail.slots.length - 1].total, 120);

  const hit1100 = { ts: hourEnd, inp: 50, cache: 0, out: 10, tot: 60, root: 0, dur: 1, spd: 10 };
  const tlWithTail = AgyApp.buildRolling24hTimeline([hit1059, hit1100], hourEnd);
  assert.equal(tlWithTail.slots.length, 25);
  assert.equal(tlWithTail.labels[tlWithTail.labels.length - 1], '11:00');
  assert.equal(tlWithTail.slots[tlWithTail.slots.length - 1].total, 60);
});

test('Context & Compaction Stats (D1/D2/D7) + Invalid-TS Consistency (B6) + 7-Tuple Fallback', () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  const baseTs = Math.floor(new Date(2026, 10, 27, 10, 0, 0).getTime() / 1000);

  // Test 8-tuple dataset:
  // conv 0: regular 400k -> browser_subagent (kind=2) 900k (MUST NOT pollute peak/current!) -> compaction (kind=1) on REAL model -> justCompacted=true!
  // conv 1: compaction (kind=1) -> regular 120k -> justCompacted=false, currentCtx=120k!
  // Plus 1 invalid-ts record (ts = 0) which B6 MUST drop cleanly with a warning toast!
  const sampleData = {
    models: ['Gemini 4 Neon (XHigh)', 'Gemini Browser Subagent', 'Context Compaction'],
    conversations: [
      { id: 'c0', title: 'Compacted Last', workspace: 'ws', user_msgs: 4, ctx_limit: 512000, compactions: 1 },
      { id: 'c1', title: 'Continued After Compact', workspace: 'ws', user_msgs: 2, ctx_limit: 512000, compactions: 1 }
    ],
    records: [
      [baseTs,      0, 0, 100000, 300000, 5000, 10, 0], // regular 400k ctx
      [baseTs + 10, 0, 1, 800000, 100000, 2000,  5, 2], // browser subagent 900k ctx (excluded from ctx!)
      [baseTs + 20, 0, 0,  50000, 410000, 3000,  4, 1], // DB compaction carrying real Neon model!
      [baseTs + 30, 1, 0,  20000, 380000, 2000,  3, 1], // compaction first
      [baseTs + 40, 1, 0,  20000, 100000, 1000,  2, 0], // regular turn after compaction -> 120k ctx
      [0,           1, 0, 999999,      0,    0,  0, 0]  // invalid ts=0 -> B6 drops!
    ]
  };

  assert.equal(AgyApp.loadData(sampleData, 'test.json'), true);
  assert.equal(AgyApp.state.raw.records.length, 5); // ts=0 record cleanly dropped
  assert.ok(ctx.__toasts.some((msg) => msg.includes('已跳过 1 条时间戳异常')));

  const c0 = AgyApp.getConvContextStats(0);
  assert.equal(c0.justCompacted, true);
  assert.equal(c0.currentCtx, 0);
  assert.equal(c0.ctxPct, null);
  assert.equal(c0.peakCtx, 400000);       // browser subagent 900k excluded!
  assert.equal(c0.allPeakCtx, 460000);    // compaction pre-peak 460k preserved!
  assert.equal(c0.compactionTokens, 463000); // summed via kind===1 even with real Neon model!

  const c1 = AgyApp.getConvContextStats(1);
  assert.equal(c1.justCompacted, false);
  assert.equal(c1.currentCtx, 120000);
  assert.ok(Math.abs(c1.ctxPct - (120000 / 512000) * 100) < 1e-6);
  assert.equal(c1.compactionTokens, 402000);

  // 7-tuple legacy fallback test (no rec[7]): Context Compaction model inferred as kind=1
  const legacyData = {
    models: ['Gemini 4 Neon (XHigh)', 'Context Compaction'],
    conversations: [{ id: 'leg', title: 'Legacy', workspace: 'ws', user_msgs: 1, ctx_limit: 512000 }],
    records: [
      [baseTs,      0, 0, 10000, 90000, 1000, 2],
      [baseTs + 10, 0, 1,  5000, 95000,  500, 1]
    ]
  };
  assert.equal(AgyApp.loadData(legacyData, 'legacy.json'), true);
  const legCtx = AgyApp.getConvContextStats(0);
  assert.equal(legCtx.justCompacted, true);
  assert.equal(legCtx.compactionTokens, 100500);
});

test('PoP Multiplier (#108), Speed Formatting (B7), Filter Snapshot (B1) & Full 30-Module Load (#110/#126)', () => {
  const ctx = createSandbox([...UI_MODULES, 'assets/app.js']);
  const { Charts, AgyApp } = ctx;

  // Verify every Charts API exported cleanly across all 3 chart files
  for (const fn of ['stackedBar', 'bar', 'line', 'sparkline', 'donut', 'hBar', 'heatmap', 'getHeatmapPalette']) {
    assert.equal(typeof Charts[fn], 'function', `Charts.${fn} must be a function`);
  }

  // B7 fmtSpeedNum: very small positive speeds format as '<0.1' instead of '0.0'
  assert.equal(AgyApp.fmtSpeedNum(0.03), '<0.1');
  assert.equal(AgyApp.fmtSpeedNum(42.6), '42.6');
  assert.equal(AgyApp.fmtSpeedNum(123.4), '123');

  // #108 large growth (>= 1000%) formats as clean multiplier (e.g. 12.4×) with exact % in title
  const badge = ctx.__noopEl();
  const prevMeta = { label: '较前 7 天同期', rangeText: '2026-11-14 ~ 2026-11-20' };
  AgyApp.setVolumeDeltaBadge(badge, 1240, 100, prevMeta);
  assert.ok(badge.innerHTML.includes('12.4×'), `expected 12.4×, got ${badge.innerHTML}`);
  assert.ok(badge.className.includes('is-up'));
  assert.ok(badge.title.includes('+1140.0%') && badge.title.includes('12.4 倍'));

  // Negative delta gets is-down (Chinese green down)
  AgyApp.setVolumeDeltaBadge(badge, 80, 100, prevMeta);
  assert.ok(badge.innerHTML.includes('20.0%'));
  assert.ok(badge.className.includes('is-down'));

  // B1: captureFilterSnapshot & applyPreservedFilter preserve tableTab, modelTableSearch, modelSortKey, modelSortDir
  AgyApp.state.sortedModels = [{ idx: 0, name: 'Gemini 4 Neon (XHigh)' }];
  AgyApp.state.workspaces = [{ name: 'ws' }];
  AgyApp.state.globalMinDate = '2026-11-01';
  AgyApp.state.globalMaxDate = '2026-11-27';
  AgyApp.state.selectedModels = new Set([0]);
  AgyApp.state.selectedWorkspaces = new Set(['ws']);
  AgyApp.state.preset = '7d';
  AgyApp.state.startDate = '2026-11-21';
  AgyApp.state.endDate = '2026-11-27';
  AgyApp.state.tableTab = 'model';
  AgyApp.state.modelTableSearch = 'neon';
  AgyApp.state.modelSortKey = 'cost';
  AgyApp.state.modelSortDir = 'asc';
  const snap = AgyApp.captureFilterSnapshot();

  // Mutate state and restore from snapshot
  AgyApp.state.tableTab = 'conv';
  AgyApp.state.modelTableSearch = '';
  AgyApp.state.modelSortKey = 'total';
  AgyApp.state.modelSortDir = 'desc';
  AgyApp.applyPreservedFilter(snap);

  assert.equal(AgyApp.state.tableTab, 'model');
  assert.equal(AgyApp.state.modelTableSearch, 'neon');
  assert.equal(AgyApp.state.modelSortKey, 'cost');
  assert.equal(AgyApp.state.modelSortDir, 'asc');
});

test('Sync Health (B3-FE), Unchanged Short-Circuit (P2-FE) & Single-Pass PoP Aggregation', async () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp } = ctx;
  AgyApp.cacheDom();
  const toastBox = ctx.__noopEl();
  toastBox.appendChild = (el) => {
    ctx.__toasts.push(String(el && el.textContent ? el.textContent : ''));
  };
  AgyApp.dom.toastBox = toastBox;
  ctx.location = { protocol: 'http:' };

  // B3-FE: reject unrelated server without matching app identifier
  ctx.fetch = async () => ({ ok: true, json: async () => ({ ok: true }) });
  assert.equal(await AgyApp.probeSyncHealth(), false);

  ctx.fetch = async () => ({ ok: true, json: async () => ({ ok: true, app: 'other-app' }) });
  assert.equal(await AgyApp.probeSyncHealth(), false);

  ctx.fetch = async () => ({ ok: true, json: async () => ({ ok: true, app: 'antigravity-token-dashboard' }) });
  assert.equal(await AgyApp.probeSyncHealth(), true);

  // Load dataset spanning yesterday + today to verify single-pass PoP aggregation
  const now = new Date();
  const todayStr = AgyApp.toLocalDateStr(now);
  const yestStr = AgyApp.shiftDayStr(todayStr, -1);
  const yestStart = AgyApp.parseLocalDayStartEpoch(yestStr);
  const todayStart = AgyApp.parseLocalDayStartEpoch(todayStr);

  assert.equal(AgyApp.loadData({
    models: ['Gemini 4 Neon (XHigh)'],
    conversations: [{ id: 'c0', title: 'Test', workspace: 'ws', user_msgs: 2 }],
    records: [
      [yestStart + 60,  0, 0, 1000, 2000, 500, 2, 0],
      [todayStart + 60, 0, 0, 2000, 4000, 1000, 4, 0]
    ]
  }, ''), true);

  AgyApp.state.preset = 'today';
  AgyApp.state.startDate = todayStr;
  AgyApp.state.endDate = todayStr;
  const agg = AgyApp.aggregateRecords();
  assert.equal(agg.totalTokens, 7000);
  assert.ok(agg.prev !== null);
  assert.equal(agg.prev.label, '较昨日同期');
  assert.equal(agg.prev.totalTokens, 3500);

  // P2-FE: unchanged: true short-circuits /api/data fetch
  const fetchedUrls = [];
  ctx.fetch = async (url) => {
    fetchedUrls.push(url);
    return {
      ok: true,
      status: 200,
      json: async () => ({ ok: true, unchanged: true, mode: 'incremental' })
    };
  };
  ctx.__toasts.length = 0;
  AgyApp.performSync({ full: false, silent: false });
  await new Promise((r) => setTimeout(r, 20));
  assert.deepEqual(fetchedUrls, ['/api/sync']); // /api/data NOT fetched!
  assert.ok(ctx.__toasts.some((m) => m.includes('已是最新数据')));
});

test('Unchanged sync advances the 24h window within the same hour and skips a repeat render', async () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp } = ctx;
  const { state } = AgyApp;
  const firstView = new Date(2026, 10, 30, 10, 5);
  const now = new Date(2026, 10, 30, 10, 50);
  ctx.Date = class extends Date {
    constructor(...args) {
      super(...(args.length ? args : [now.getTime()]));
    }
    static now() {
      return now.getTime();
    }
  };
  ctx.location.protocol = 'http:';
  state.dataMode = 'server';
  state.raw = { records: [] };
  state.serverMeta = { total_records: 1 };
  state.dataVersion = 'v1';
  state.syncAvailable = true;
  state.preset = '24h';
  state.rolling24hEndSec = firstView.getTime() / 1000;
  state.lastRenderHourKey = '2026-11-30:10';

  const fetched = [];
  ctx.fetch = async (url) => {
    fetched.push(url);
    return { ok: true, status: 200, json: async () => ({ ok: true, unchanged: true, data_version: 'v1' }) };
  };
  AgyApp.syncDateControlsUI = () => {};
  let renders = 0;
  AgyApp.recomputeAndRenderAll = () => { renders += 1; };

  AgyApp.performSync('incremental');
  await new Promise(setImmediate);
  assert.equal(AgyApp.getActiveTimeBounds().rollingEndSec, now.getTime() / 1000);
  assert.equal(renders, 1);

  AgyApp.performSync('incremental');
  await new Promise(setImmediate);
  assert.equal(renders, 1);
  assert.deepEqual(fetched, ['/api/sync', '/api/sync']);
});

test('ApiClient (#118): query serialization (tz_offset, models=none, repeated workspace, sort map) & AbortController cancellation', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  const Api = AgyApp.ApiClient;

  AgyApp.state.sortedModels = [
    { idx: 0, name: 'M0', total: 100 },
    { idx: 1, name: 'M1', total: 50 },
    { idx: 2, name: 'M2', total: 10 }
  ];
  AgyApp.state.workspaces = [
    { name: 'ws-b', total: 80, convCount: 2 },
    { name: 'ws-a', total: 50, convCount: 1 },
    { name: '(无工作区)', total: 10, convCount: 1 }
  ];

  // 1. All models & all workspaces selected -> omitted for clean URLs
  AgyApp.state.preset = 'today';
  AgyApp.state.startDate = '2026-11-27';
  AgyApp.state.endDate = '2026-11-27';
  AgyApp.state.selectedModels = new Set([0, 1, 2]);
  AgyApp.state.selectedWorkspaces = new Set(['ws-b', 'ws-a', '(无工作区)']);
  const urlAll = Api.buildOverviewUrl({ tzOffset: -480, nowTs: 1795788000 });
  const qAll = new URLSearchParams(urlAll.split('?')[1]);
  assert.equal(qAll.get('preset'), 'today');
  assert.equal(qAll.get('tz_offset'), '-480');
  assert.equal(qAll.get('now_ts'), '1795788000');
  assert.equal(qAll.has('models'), false);
  assert.equal(qAll.has('workspace'), false);
  assert.equal(qAll.has('workspaces_none'), false);

  // 2. Empty selections -> models=none & workspaces_none=1
  AgyApp.state.selectedModels = new Set();
  AgyApp.state.selectedWorkspaces = new Set();
  const urlNone = Api.buildOverviewUrl({ tzOffset: -480, nowTs: 1795788000 });
  const qNone = new URLSearchParams(urlNone.split('?')[1]);
  assert.equal(qNone.get('models'), 'none');
  assert.equal(qNone.get('workspaces_none'), '1');

  // 3. Subsets + repeated workspace + sort key mapping (mainModel -> main_model, avgSpeed -> speed)
  AgyApp.state.selectedModels = new Set([2, 0]);
  AgyApp.state.selectedWorkspaces = new Set(['ws-b', '(无工作区)']);
  AgyApp.state.search = 'Cloudflare';
  AgyApp.state.sortKey = 'avgSpeed';
  AgyApp.state.sortDir = 'asc';
  AgyApp.state.page = 2;
  const urlConvs = Api.buildConversationsUrl({ tzOffset: -480, nowTs: 1795788000 });
  const qConvs = new URLSearchParams(urlConvs.split('?')[1]);
  assert.equal(qConvs.get('models'), '0,2');
  assert.deepEqual(qConvs.getAll('workspace'), ['(无工作区)', 'ws-b']);
  assert.equal(qConvs.get('search'), 'Cloudflare');
  assert.equal(qConvs.get('sort'), 'speed');
  assert.equal(qConvs.get('dir'), 'asc');
  assert.equal(qConvs.get('page'), '2');
  assert.equal(qConvs.get('page_size'), '10');
  assert.equal(Api.mapSortKeyToApi('mainModel'), 'main_model');

  // 4. Detail URL & CSV URL
  const detailUrl = Api.buildConversationDetailUrl('conv/123', false, { tzOffset: -480, nowTs: 1795788000 });
  assert.ok(detailUrl.startsWith('/api/conversations/conv%2F123?'));
  assert.equal(new URLSearchParams(detailUrl.split('?')[1]).get('rollup'), '0');
  const csvUrl = Api.buildExportConversationsCsvUrl({ tzOffset: -480, nowTs: 1795788000 });
  assert.ok(csvUrl.startsWith('/api/export/conversations.csv?'));

  // 5. Per-channel AbortController cancels stale in-flight request on same channel only
  const signals = [];
  ctx.fetch = (url, opts) => new Promise((resolve, reject) => {
    signals.push({ url, signal: opts.signal });
    if (opts.signal) {
      opts.signal.addEventListener('abort', () => {
        const e = new Error('Aborted');
        e.name = 'AbortError';
        reject(e);
      });
    }
    if (url.includes('page=2')) {
      setTimeout(() => resolve({ ok: true, status: 200, json: async () => ({ ok: true, page: 2, items: [] }) }), 10);
    }
  });
  const p1 = Api.fetchConversations({ page: 1 });
  const p2 = Api.fetchConversations({ page: 2 });
  assert.equal(signals[0].signal.aborted, true, 'stale request #1 must be aborted');
  assert.equal(signals[1].signal.aborted, false, 'active request #2 must stay alive');
  let p1Err = null;
  try { await p1; } catch (err) { p1Err = err; }
  assert.equal(Api.isAbortError(p1Err), true);
  const res2 = await p2;
  assert.equal(res2.page, 2);
});

test('Server Mode (#118): loadServerMeta, adaptServerOverviewToAgg, 0ms cost/PoP & lazy drawer', async () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp } = ctx;
  AgyApp.cacheDom();
  const calledUrls = [];

  const mockMeta = {
    ok: true,
    api_version: 1,
    data_version: 'v-test-1',
    generated_at: '2026-11-27T22:00:00+08:00',
    root: 'C:\\mock',
    min_ts: 1787616000,
    max_ts: 1795788000,
    total_convs: 12,
    main_convs: 10,
    subagent_convs: 2,
    total_records: 150,
    models: [
      { idx: 0, name: 'Gemini 4 Neon (XHigh)', total: 5000000, requests: 100 },
      { idx: 1, name: 'Gemini Browser Subagent', total: 1000000, requests: 50 }
    ],
    workspaces: [
      { name: 'demo-workspace', path: 'd:\\demo-workspace', total: 6000000, main_convs: 10, requests: 150 }
    ]
  };
  const mockOverview = {
    ok: true,
    data_version: 'v-test-1',
    kpi: {
      total: 6000000, input: 1000000, cache_read: 4000000, output: 1000000,
      requests: 150, main_convs: 10, merged_subagents: 2, active_buckets: 5,
      avg_per_req: 40000, avg_output_per_req: 6667, cache_rate: 0.8, non_output: 5000000
    },
    prev_kpi: {
      label: '较昨日同期', period_desc: '2026-11-26 00:00–22:00',
      total: 3000000, input: 500000, cache_read: 2000000, output: 500000,
      requests: 75, main_convs: 5, cache_rate: 0.8, avg_per_req: 40000,
      by_model: [[0, 500000, 2000000, 500000]]
    },
    sparklines: {
      labels: ['09:00', '10:00'], tooltip_labels: ['09:00', '10:00'],
      total: [2000000, 4000000], requests: [50, 100], convs: [4, 6],
      input: [400000, 600000], cache_read: [1600000, 2400000], output: [400000, 600000],
      cache_rate: [80.0, 80.0], avg_per_req: [40000, 40000]
    },
    trend: {
      mode: 'today', step_min: 60, subtitle: '按本地小时堆叠展示',
      labels: ['09:00', '10:00'], tooltip_labels: ['09:00', '10:00'],
      input: [400000, 600000], cache_read: [1600000, 2400000], output: [400000, 600000],
      cumulative: [2000000, 6000000]
    },
    models_summary: [
      { model_idx: 0, name: 'Gemini 4 Neon (XHigh)', requests: 100, input: 800000, cache_read: 3200000, output: 1000000, total: 5000000, cache_rate: 80.0, avg_per_req: 50000, speed_samples: 80, weighted_speed: 55.2, p50_speed: 52.0, p90_speed: 90.0 },
      { model_idx: 1, name: 'Gemini Browser Subagent', requests: 50, input: 200000, cache_read: 800000, output: 0, total: 1000000, cache_rate: 80.0, avg_per_req: 20000, speed_samples: 0, weighted_speed: null, p50_speed: null, p90_speed: null }
    ],
    workspaces: [
      { name: 'demo-workspace', path: 'd:\\demo-workspace', total: 6000000, input: 1000000, cache_read: 4000000, output: 1000000, requests: 150, main_convs: 10, share: 100 }
    ],
    heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), max_val: 0, total: 0 },
    speed: {
      valid_samples: 80, total_requests: 150, coverage: 53.33, valid_output: 1000000, total_dur_s: 18115,
      weighted_speed: 55.2, p50_speed: 52.0, p90_speed: 90.0, avg_dur_s: 226.4,
      histogram: [0, 5, 25, 30, 15, 5, 0, 0, 0],
      trend: { mode: 'today', subtitle: '按小时', labels: ['09:00', '10:00'], tooltip_labels: ['09:00', '10:00'], p50: [50, 54], p90: [85, 95] }
    }
  };
  const mockConvs = {
    ok: true, data_version: 'v-test-1', page: 1, page_size: 20, total: 10, total_pages: 1, merged_subagents: 2,
    items: [
      { conv_idx: 0, id: 'conv-root-1', title: 'Root Conv', workspace: 'demo-workspace', workspace_path: 'd:\\demo-workspace', is_subagent: false, parent: '', agent: '', subagent_count: 1, active_subagent_count: 1, main_model_idx: 0, main_model: 'Gemini 4 Neon (XHigh)', requests: 10, input: 100000, cache_read: 400000, output: 10000, total: 510000, weighted_speed: 50, speed_samples: 10, first_ts: 1795780000, last_ts: 1795788000 }
    ]
  };
  const mockDetail = {
    ok: true, data_version: 'v-test-1', rollup: true,
    conv: { conv_idx: 0, id: 'conv-root-1', root_idx: 0, root_id: 'conv-root-1', title: 'Root Conv', workspace: 'demo-workspace', workspace_path: 'd:\\demo-workspace', is_subagent: false, descendant_count: 1, user_msgs: 3, first_ts: 1795780000, last_ts: 1795788000 },
    stats: { requests: 10, main_requests: 8, sub_requests: 2, input: 100000, cache_read: 400000, output: 10000, total: 510000, main_total: 400000, sub_total: 110000, cache_rate: 0.8, weighted_speed: 50, p50_speed: 48, speed_samples: 10 },
    context: { cur_ctx: 0, peak_ctx: 400000, all_peak_ctx: 450000, ctx_limit: 512000, ctx_pct: null, just_compacted: true, main_compactions: 1, sub_compactions: 0, total_compactions: 1, compaction_tokens: 460000, sub_max_peak_ctx: 100000 },
    models: [{ model_idx: 0, name: 'Gemini 4 Neon (XHigh)', requests: 10, input: 100000, cache_read: 400000, output: 10000, total: 510000 }],
    subagents: [{ conv_idx: 1, id: 'conv-sub-1', title: 'Sub Helper', agent: 'helper', depth: 1, main_model: 'Gemini 4 Neon (XHigh)', requests: 2, input: 20000, cache_read: 80000, output: 10000, total: 110000, share: 21.6, cur_ctx: 100000, ctx_limit: 512000, ctx_pct: 19.5, compactions: 0, just_compacted: false, last_ts: 1795787000 }],
    timeline: { count: 2, labels: ['#1 10:00', '#2 10:01'], tokens: [250000, 260000], speeds: [40, 60], durations: [2, 3], kinds: [0, 1] }
  };

  ctx.fetch = async (url) => {
    calledUrls.push(url);
    if (url.startsWith('/api/overview')) return { ok: true, status: 200, json: async () => mockOverview };
    if (url.startsWith('/api/conversations/')) return { ok: true, status: 200, json: async () => mockDetail };
    if (url.startsWith('/api/conversations')) return { ok: true, status: 200, json: async () => mockConvs };
    return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
  };

  assert.equal(AgyApp.loadServerMeta(mockMeta), true);
  assert.equal(AgyApp.state.dataMode, 'server');
  await new Promise((r) => setTimeout(r, 25));

  // Verify /api/overview & /api/conversations fired in parallel, NEVER /api/data
  assert.ok(calledUrls.some((u) => u.startsWith('/api/overview')));
  assert.ok(calledUrls.some((u) => u.startsWith('/api/conversations?')));
  assert.ok(!calledUrls.some((u) => u.includes('/api/data')));
  assert.equal(AgyApp.state.agg.totalTokens, 6000000);
  assert.equal(AgyApp.state.agg.prev.label, '较昨日同期');
  assert.equal(AgyApp.state.serverConvPage.items.length, 1);

  // Verify client-side 0ms cost calculation from overview.models_summary
  // Neon: 0.8M*3 + 3.2M*0.15 + 1.0M*15 = 2.4 + 0.48 + 15 = 17.88; Browser: 0.2M*0.75 + 0.8M*0.075 = 0.21 -> total = 18.09
  assert.ok(Math.abs(AgyApp.state.agg.derived.cost.total - 18.09) < 1e-6);

  // Verify lazy detail drawer fetches /api/conversations/conv-root-1?rollup=1&...
  AgyApp.openDrawer(0, 'conv-root-1', 'Root Conv');
  await new Promise((r) => setTimeout(r, 25));
  assert.ok(calledUrls.some((u) => u.includes('/api/conversations/conv-root-1?') && u.includes('rollup=1')));
  assert.ok(AgyApp.dom.drawerCtxGrid.innerHTML.includes('刚完成压缩'));
  assert.equal(AgyApp.state.drawerItems.durs.length, 2);
  AgyApp.closeDrawer();

  // Verify on-demand /api/conversations deferral when filtering on 'model' tab
  AgyApp.switchTableTab('model');
  calledUrls.length = 0;
  await AgyApp.refreshServerDashboard();
  assert.ok(calledUrls.some((u) => u.startsWith('/api/overview')));
  assert.ok(!calledUrls.some((u) => u.startsWith('/api/conversations')), 'must NOT fetch /api/conversations while on model tab');
  assert.equal(AgyApp.state.convPageDirty, true);

  // Switching back to 'conv' tab lazily fetches /api/conversations on demand
  calledUrls.length = 0;
  AgyApp.switchTableTab('conv');
  await new Promise((r) => setTimeout(r, 25));
  assert.ok(calledUrls.some((u) => u.startsWith('/api/conversations?')));
  assert.ok(!calledUrls.some((u) => u.startsWith('/api/overview')), 'switching tab must NOT refetch /api/overview');
  assert.equal(AgyApp.state.convPageDirty, false);
});


test('ApiClient (P0/P1): DST tz param, time-invariant now_ts omission, 60s quantization & exact 86400s 24h', () => {
  const { AgyApp } = createSandbox();
  const Api = AgyApp.ApiClient;

  AgyApp.state.sortedModels = [{ idx: 0, name: 'M0', total: 100 }];
  AgyApp.state.workspaces = [{ name: 'ws', total: 100, convCount: 1 }];
  AgyApp.state.selectedModels = new Set([0]);
  AgyApp.state.selectedWorkspaces = new Set(['ws']);

  // 1. IANA tz sent alongside tz_offset; omitted when empty
  AgyApp.state.preset = 'today';
  AgyApp.state.startDate = '2026-11-27';
  AgyApp.state.endDate = '2026-11-27';
  const qTz = new URLSearchParams(Api.buildOverviewUrl({ tz: 'America/New_York', tzOffset: 300, nowTs: 1795788037 }).split('?')[1]);
  assert.equal(qTz.get('tz'), 'America/New_York');
  assert.equal(qTz.get('tz_offset'), '300');
  // 1795788037 quantized down to 60s bucket -> 1795788000
  assert.equal(qTz.get('now_ts'), '1795788000');

  const qNoTz = new URLSearchParams(Api.buildOverviewUrl({ tz: '', tzOffset: -480, nowTs: 1795788037 }).split('?')[1]);
  assert.equal(qNoTz.has('tz'), false);

  // 2. Time-invariant routes NEVER emit now_ts (enabling LRU & HTTP 304 cache hits)
  for (const url of [
    Api.buildConversationsUrl({ tz: 'Asia/Shanghai', tzOffset: -480, nowTs: 1795788037 }),
    Api.buildConversationDetailUrl('conv-1', true, { tz: 'Asia/Shanghai', tzOffset: -480, nowTs: 1795788037 }),
    Api.buildExportConversationsCsvUrl({ tz: 'Asia/Shanghai', tzOffset: -480, nowTs: 1795788037 })
  ]) {
    const q = new URLSearchParams(url.split('?')[1]);
    assert.equal(q.has('now_ts'), false, `expected no now_ts on ${url}`);
    assert.equal(q.get('tz'), 'Asia/Shanghai');
  }

  // 3. /api/overview omits now_ts for preset=all, preset=yesterday, and historical custom (endDate != todayStr)
  AgyApp.state.preset = 'all';
  assert.equal(new URLSearchParams(Api.buildOverviewUrl({ nowTs: 1795788037 }).split('?')[1]).has('now_ts'), false);

  AgyApp.state.preset = 'yesterday';
  AgyApp.state.startDate = '2026-11-26';
  AgyApp.state.endDate = '2026-11-26';
  assert.equal(new URLSearchParams(Api.buildOverviewUrl({ nowTs: 1795788037 }).split('?')[1]).has('now_ts'), false);

  AgyApp.state.preset = 'custom';
  AgyApp.state.startDate = '2026-10-01';
  AgyApp.state.endDate = '2026-10-15';
  assert.equal(new URLSearchParams(Api.buildOverviewUrl({ nowTs: 1795788037 }).split('?')[1]).has('now_ts'), false);

  // 4. preset=24h quantizes rollingEnd to 60s ceiling and spans exact 86400s [rollingEnd - 86399, rollingEnd + 1)
  AgyApp.state.preset = '24h';
  AgyApp.state.rolling24hEndSec = 0;
  const q24 = new URLSearchParams(Api.buildOverviewUrl({ tz: 'UTC', tzOffset: 0, nowTs: 1795788037 }).split('?')[1]);
  const s24 = Number(q24.get('start'));
  const e24 = Number(q24.get('end'));
  const n24 = Number(q24.get('now_ts'));
  assert.equal(n24, 1795788060);
  assert.equal(e24 - s24, 86400);
  assert.equal(e24, n24 + 1);
  assert.equal(s24, n24 - 86399);
});

test('ApiClient (P0): .catch() captures res.json() AbortError and keeps timeout active during body parse', async () => {
  const ctx = createSandbox();
  const Api = ctx.AgyApp.ApiClient;

  // 1. Supersede while res.json() body parsing is in-flight -> MUST reject with isAborted: true
  let rejectJson1 = null;
  let callNum = 0;
  ctx.fetch = (_url, opts) => {
    callNum += 1;
    const myCall = callNum;
    if (myCall === 1) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => new Promise((_res, rej) => {
          rejectJson1 = rej;
          if (opts && opts.signal) {
            opts.signal.addEventListener('abort', () => {
              const e = new Error('Body aborted');
              e.name = 'AbortError';
              rej(e);
            });
          }
        })
      });
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({ ok: true, seq: 2 }) });
  };

  const p1 = Api.fetchOverview({ preset: 'all' });
  await new Promise((r) => setTimeout(r, 5)); // Let headers resolve so we are inside res.json()
  assert.ok(typeof rejectJson1 === 'function');
  const p2 = Api.fetchOverview({ preset: 'all' }); // Supersedes p1 while body is streaming!

  let err1 = null;
  try { await p1; } catch (e) { err1 = e; }
  assert.equal(Api.isAbortError(err1), true, 'res.json() AbortError must be marked isAborted: true');
  const res2 = await p2;
  assert.equal(res2.seq, 2);

  // 2. Body stream stall after headers -> slot.timer MUST stay active and time out!
  ctx.fetch = (_url, opts) => Promise.resolve({
    ok: true,
    status: 200,
    json: () => new Promise((_res, rej) => {
      if (opts && opts.signal) {
        opts.signal.addEventListener('abort', () => {
          const e = new Error('Timed out');
          e.name = 'AbortError';
          rej(e);
        });
      }
    })
  });
  let timeoutErr = null;
  try {
    await Api.fetchMeta(35);
  } catch (e) {
    timeoutErr = e;
  }
  assert.ok(timeoutErr && timeoutErr.isTimeout === true, 'stalled res.json() must trigger timeout');
});

test('Data Version Drift (P0) & Sync unchanged version check + Topbar lastSyncMs feature', async () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp } = ctx;
  AgyApp.cacheDom();
  ctx.location = { protocol: 'http:' };

  // Formatters for lastSyncMs
  assert.equal(AgyApp.formatSyncDurationMs(0), '0ms');
  assert.equal(AgyApp.formatSyncDurationMs(182), '182ms');
  assert.equal(AgyApp.formatSyncDurationMs(999.4), '999ms');
  assert.equal(AgyApp.formatSyncDurationMs(999.6), '1.00s');
  assert.equal(AgyApp.formatSyncDurationMs(1540), '1.54s');
  assert.equal(AgyApp.formatSyncDurationMs(null), '');
  assert.equal(AgyApp.formatSyncDurationMs(undefined), '');
  assert.equal(AgyApp.formatSyncDurationMs(NaN), '');
  assert.equal(AgyApp.formatSyncDurationMs(-5), '');

  const metaV1 = {
    ok: true, data_version: 'v1', generated_at: '2026-11-27T23:51:39+08:00', root: 'C:\\mock',
    min_ts: 1795700000, max_ts: 1795788000, total_convs: 1, main_convs: 1, subagent_convs: 0, total_records: 10,
    last_sync_ms: 182,
    models: [
      { idx: 0, name: 'Gemini 4 Neon (XHigh)', total: 1000, requests: 5 },
      { idx: 1, name: 'Gemini 3.8 Flash (High)', total: 500, requests: 5 }
    ],
    workspaces: [{ name: 'ws', path: '', total: 1500, main_convs: 1, requests: 10 }]
  };
  const metaV2 = Object.assign({}, metaV1, {
    data_version: 'v2',
    last_sync_ms: 1240,
    // Models swapped order after external DB rebuild!
    models: [
      { idx: 0, name: 'Gemini 3.8 Flash (High)', total: 2000, requests: 10 },
      { idx: 1, name: 'Gemini 4 Neon (XHigh)', total: 1000, requests: 5 }
    ]
  });

  let activeServerVer = 'v1';
  let metaFetches = 0;
  ctx.fetch = async (url) => {
    if (url === '/api/health') return { ok: true, status: 200, json: async () => ({ ok: true, app: 'antigravity-token-dashboard' }) };
    if (url === '/api/meta') {
      metaFetches += 1;
      return { ok: true, status: 200, json: async () => (activeServerVer === 'v1' ? metaV1 : metaV2) };
    }
    if (url.startsWith('/api/overview')) {
      return {
        ok: true, status: 200, json: async () => ({
          ok: true, data_version: activeServerVer,
          kpi: { total: 1000000, input: 1000000, cache_read: 0, output: 0, requests: 1, main_convs: 1, merged_subagents: 0, active_buckets: 1, active_hours: 1 },
          models_summary: [{ model_idx: 0, name: activeServerVer === 'v1' ? 'Gemini 4 Neon (XHigh)' : 'Gemini 3.8 Flash (High)', requests: 1, input: 1000000, cache_read: 0, output: 0, total: 1000000 }],
          workspaces: [], sparklines: {}, trend: { mode: 'today', labels: [], input: [], cache_read: [], output: [], cumulative: [] },
          heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), total: 0, max_val: 0 },
          speed: { valid_samples: 0, total_requests: 1, histogram: [0,0,0,0,0,0,0,0,0], trend: {} }
        })
      };
    }
    if (url.startsWith('/api/conversations')) {
      return { ok: true, status: 200, json: async () => ({ ok: true, data_version: activeServerVer, page: 1, page_size: 20, total: 0, total_pages: 1, merged_subagents: 0, items: [] }) };
    }
    if (url.startsWith('/api/sync')) {
      return { ok: true, status: 200, json: async () => ({ ok: true, unchanged: true, mode: 'incremental', data_version: activeServerVer, elapsed_ms: 67 }) };
    }
    return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
  };

  assert.equal(AgyApp.loadServerMeta(metaV1), true);
  assert.equal(AgyApp.state.lastSyncMs, 182);
  assert.ok(AgyApp.dom.generatedAtBadge.textContent.includes('上次同步耗时 182ms'));
  await new Promise((r) => setTimeout(r, 25));
  // V1: idx 0 = Neon ($3/1M)
  assert.ok(Math.abs(AgyApp.state.agg.derived.cost.total - 3.0) < 1e-6);

  // 1. unchanged: true with SAME data_version updates lastSyncMs & #generatedAtBadge without fetching /api/meta
  AgyApp.state.syncAvailable = true;
  metaFetches = 0;
  AgyApp.performSync({ full: false, silent: false });
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(metaFetches, 0, 'same-version unchanged must NOT fetch /api/meta');
  assert.equal(AgyApp.state.lastSyncMs, 67);
  assert.ok(AgyApp.dom.generatedAtBadge.textContent.includes('上次同步耗时 67ms'));

  // 2. External DB rebuild flips server to v2; clicking Sync gets unchanged: true with data_version: 'v2' -> MUST reload /api/meta!
  activeServerVer = 'v2';
  metaFetches = 0;
  AgyApp.performSync({ full: false, silent: false });
  await new Promise((r) => setTimeout(r, 35));
  assert.equal(metaFetches, 1, 'unchanged: true with drifted data_version MUST reload /api/meta');
  assert.equal(AgyApp.state.dataVersion, 'v2');
  assert.equal(AgyApp.state.raw.models[0], 'Gemini 3.8 Flash (High)');
  assert.ok(Math.abs(AgyApp.state.agg.derived.cost.total - 0.75) < 1e-6, 'cost must use v2 model_idx=0 Flash ($0.75), not stale Neon ($3.00)');

  // 3. Mid-session drift detected directly on /api/conversations response -> auto-triggers /api/meta reload!
  activeServerVer = 'v1'; // Flip back to v1 while client is at v2
  metaFetches = 0;
  let convDriftErr = null;
  try {
    await AgyApp.ApiClient.fetchConversations({ page: 1 });
  } catch (e) {
    convDriftErr = e;
  }
  assert.equal(AgyApp.ApiClient.isAbortError(convDriftErr), true);
  assert.equal(convDriftErr.isVersionDrift, true);
  await new Promise((r) => setTimeout(r, 35));
  assert.equal(metaFetches, 1, 'drifted /api/conversations must trigger deduped /api/meta refresh');
  assert.equal(AgyApp.state.dataVersion, 'v1');

  // 4. Offline data.json with collect_elapsed_ms vs legacy JSON without it
  const baseTs = Math.floor(new Date(2026, 10, 27, 10, 0, 0).getTime() / 1000);
  AgyApp.loadData({
    generated_at: '2026-11-27T23:51:39+08:00',
    summary: { collect_elapsed_ms: 2345 },
    models: ['M0'],
    conversations: [{ id: 'c0', title: 'T', workspace: 'ws' }],
    records: [[baseTs, 0, 0, 100, 0, 10, 1, 0]]
  }, 'offline.json');
  assert.equal(AgyApp.state.lastSyncMs, 2345);
  assert.ok(AgyApp.dom.generatedAtBadge.textContent.includes('上次同步耗时 2.35s'));

  AgyApp.loadData({
    generated_at: '2026-11-27T23:51:39+08:00',
    models: ['M0'],
    conversations: [{ id: 'c0', title: 'T', workspace: 'ws' }],
    records: [[baseTs, 0, 0, 100, 0, 10, 1, 0]]
  }, 'legacy.json');
  assert.equal(AgyApp.state.lastSyncMs, null);
  assert.ok(!AgyApp.dom.generatedAtBadge.textContent.includes('上次同步耗时'));
});

test('Sync Races (P0/P1): live filterSnapshot preserved, closed drawer NEVER resurrected, offline JSON pauses auto-sync', async () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp } = ctx;
  AgyApp.cacheDom();
  const toastBox = ctx.__noopEl();
  toastBox.appendChild = (el) => {
    ctx.__toasts.push(String(el && el.textContent ? el.textContent : ''));
  };
  AgyApp.dom.toastBox = toastBox;
  ctx.location = { protocol: 'http:' };

  const metaBase = {
    ok: true, data_version: 'v1', generated_at: '2026-11-27T22:00:00+08:00', root: 'C:\\mock',
    min_ts: 1795000000, max_ts: 1795788000, total_convs: 1, main_convs: 1, subagent_convs: 0, total_records: 5,
    models: [{ idx: 0, name: 'M0', total: 100, requests: 5 }],
    workspaces: [{ name: 'ws', path: '', total: 100, main_convs: 1, requests: 5 }]
  };

  let resolveSync = null;
  ctx.fetch = (url) => {
    if (url.startsWith('/api/sync')) {
      return new Promise((res) => {
        resolveSync = () => res({ ok: true, status: 200, json: async () => ({ ok: true, unchanged: false, data_version: 'v2', elapsed_ms: 120 }) });
      });
    }
    if (url === '/api/meta') {
      return Promise.resolve({ ok: true, status: 200, json: async () => Object.assign({}, metaBase, { data_version: 'v2', total_records: 6 }) });
    }
    if (url.startsWith('/api/overview')) {
      return Promise.resolve({
        ok: true, status: 200, json: async () => ({
          ok: true, data_version: AgyApp.state.dataVersion || 'v1',
          kpi: { total: 100, input: 50, cache_read: 40, output: 10, requests: 1, main_convs: 1, merged_subagents: 0, active_buckets: 1, active_hours: 1 },
          models_summary: [], workspaces: [], sparklines: {}, trend: {}, heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), total: 0, max_val: 0 },
          speed: { valid_samples: 0, total_requests: 1, histogram: [0,0,0,0,0,0,0,0,0], trend: {} }
        })
      });
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({ ok: true, data_version: AgyApp.state.dataVersion || 'v1', page: 1, page_size: 20, total: 0, total_pages: 1, items: [] }) });
  };

  AgyApp.loadServerMeta(metaBase);
  AgyApp.state.syncAvailable = true;
  AgyApp.state.preset = 'today';
  AgyApp.state.search = 'before-sync';
  AgyApp.state.drawer = { convId: 'conv-1', rootId: 'conv-1', rollup: true, detail: null, loading: false, error: '' };
  AgyApp.syncOverlayScrollLock();
  assert.equal(AgyApp.state.overlayLocked, true);

  // Start sync, then while sync is in-flight, user changes preset, search, and closes drawer!
  AgyApp.performSync('incremental');
  await new Promise((r) => setTimeout(r, 10));
  assert.ok(typeof resolveSync === 'function');

  AgyApp.state.preset = '7d';
  AgyApp.state.search = 'during-sync';
  AgyApp.state.drawer = null;
  AgyApp.syncOverlayScrollLock();
  assert.equal(AgyApp.state.overlayLocked, false);

  resolveSync();
  await new Promise((r) => setTimeout(r, 35));

  // Live changes MUST be preserved and closed drawer MUST NOT be resurrected!
  assert.equal(AgyApp.state.preset, '7d');
  assert.equal(AgyApp.state.search, 'during-sync');
  assert.equal(AgyApp.state.drawer, null);
  assert.equal(AgyApp.state.overlayLocked, false);

  // Manual offline JSON import pauses active auto-sync timer & updates UI
  AgyApp.state.autoSyncSec = 60;
  AgyApp.scheduleNextAutoSync(60000);
  assert.ok(AgyApp.state.autoSyncTimerId !== null);

  const baseTs = Math.floor(new Date(2026, 10, 27, 10, 0, 0).getTime() / 1000);
  ctx.FileReader = class {
    readAsText() {
      this.onload({
        target: {
          result: JSON.stringify({
            generated_at: '2026-11-27T10:00:00+08:00',
            models: ['M0'],
            conversations: [{ id: 'imp-1', title: 'Imported', workspace: 'ws' }],
            records: [[baseTs, 0, 0, 100, 0, 10, 1, 0]]
          })
        }
      });
    }
  };
  AgyApp.handleJsonFile({ name: 'backup.json' });
  assert.equal(AgyApp.state.autoSyncSec, 0);
  assert.equal(AgyApp.state.autoSyncTimerId, null);
  assert.equal(AgyApp.state.dataMode, 'client');
  assert.equal(AgyApp.state.sourceName, 'backup.json');
  assert.ok(ctx.__toasts.some((m) => m.includes('已暂停自动同步')));

  // Already-in-flight silent auto-sync completing AFTER a local JSON import MUST NOT overwrite the offline file!
  let resolveSilentSync = null;
  ctx.fetch = (url) => {
    if (url.startsWith('/api/sync')) {
      return new Promise((res) => {
        resolveSilentSync = () => res({ ok: true, status: 200, json: async () => ({ ok: true, unchanged: false, data_version: 'v3', elapsed_ms: 90 }) });
      });
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => Object.assign({}, metaBase, { data_version: 'v3' }) });
  };
  AgyApp.state.syncAvailable = true;
  AgyApp.performSync({ full: false, silent: true });
  await new Promise((r) => setTimeout(r, 10));
  assert.ok(typeof resolveSilentSync === 'function');
  AgyApp.handleJsonFile({ name: 'manual-override.json' });
  assert.equal(AgyApp.state.sourceName, 'manual-override.json');
  resolveSilentSync();
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(AgyApp.state.dataMode, 'client', 'in-flight silent sync must NOT overwrite imported offline JSON');
  assert.equal(AgyApp.state.sourceName, 'manual-override.json');
});

test('Server Adapter (P1): activeHours, 0.5% cache_rate (no 100x bug), server heatmap insights & drawer/overview race', async () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp } = ctx;
  AgyApp.cacheDom();

  const hmMatrix = Array.from({ length: 7 }, () => new Array(24).fill(0));
  hmMatrix[2][16] = 4000;
  hmMatrix[0][14] = 3000;
  hmMatrix[1][14] = 3000;
  const agg = AgyApp.adaptServerOverviewToAgg({
    kpi: { total: 10000, input: 9950, cache_read: 50, output: 0, requests: 5, main_convs: 1, merged_subagents: 0, active_buckets: 1, active_hours: 6 },
    sparklines: { labels: ['11-26', '11-27'], cache_rate: [0.5, 80.2] },
    trend: { mode: 'daily', labels: ['11-26', '11-27'], input: [5000, 4950], cache_read: [25, 25], output: [0, 0], cumulative: [5025, 10000] },
    heatmap: {
      matrix: hmMatrix, total: 10000, max_val: 4000,
      peak_day: 2, peak_day_label: '周三', peak_val: 4000,
      max_cell_day: 2, max_cell_hour: 16, max_cell_day_label: '周三',
      peak_hour: 14, peak_hour_total: 6000,
      busiest_day: 2, busiest_day_total: 4000, busiest_day_label: '周三',
      bands: [
        { name: '凌晨', range: '0–6时', total: 0, share: 0, is_dominant: false },
        { name: '上午', range: '6–12时', total: 0, share: 0, is_dominant: false },
        { name: '下午', range: '12–18时', total: 10000, share: 1.0, is_dominant: true },
        { name: '晚间', range: '18–24时', total: 0, share: 0, is_dominant: false }
      ]
    },
    speed: { valid_samples: 0, total_requests: 5, histogram: [0,0,0,0,0,0,0,0,0], trend: {} },
    models_summary: [],
    workspaces: []
  });

  // 1. activeHours populated from kpi.active_hours (not hardcoded 0!)
  assert.equal(agg.activeHours, 6);
  // 2. 0.5% cache_rate stays 0.5 (NOT multiplied by 100 to 50!)
  assert.deepEqual(Array.from(agg.derived.spark.rate), [0.5, 80.2]);
  // 3. Server heatmap insights preserved verbatim without client recomputation
  assert.ok(agg.derived.heatInsights);
  assert.equal(agg.derived.heatInsights.peakHr, '14:00');
  assert.equal(agg.derived.heatInsights.peakHrVal, 6000);
  assert.equal(agg.derived.heatInsights.maxCellWd, '周三');
  assert.equal(agg.derived.heatInsights.maxCellHr, '16:00');
  assert.equal(agg.derived.heatInsights.maxCellVal, 4000);
  assert.equal(agg.derived.heatInsights.domName, '下午');

  // 4. refreshServerDashboard race: drawer resolves BEFORE overview -> drawer re-renders once overview updates state.agg!
  AgyApp.state.dataMode = 'server';
  AgyApp.state.dataVersion = 'v1';
  AgyApp.state.tableTab = 'model';
  AgyApp.state.raw = { models: ['M0'], generated_at: '', root: '' };
  AgyApp.state.agg = { totalTokens: 10000000, derived: {} }; // Stale old total
  AgyApp.state.drawer = { convId: 'conv-1', rootId: 'conv-1', rollup: true, detail: null, loading: false, error: '' };

  const drawerRenderTotals = [];
  const origRenderDrawer = AgyApp.renderDrawerContent;
  AgyApp.renderDrawerContent = () => {
    drawerRenderTotals.push(AgyApp.state.agg ? AgyApp.state.agg.totalTokens : null);
  };
  AgyApp.refreshServerDrawer = async () => {
    await new Promise((r) => setTimeout(r, 5)); // Resolves FIRST while agg is still 10M!
    AgyApp.state.drawer.loading = false;
    AgyApp.state.drawer.detail = { ok: true, stats: { total: 500000 } };
    AgyApp.renderDrawerContent();
  };
  ctx.fetch = async (url) => {
    if (url.startsWith('/api/overview')) {
      await new Promise((r) => setTimeout(r, 25)); // Resolves AFTER drawer!
      return {
        ok: true, status: 200, json: async () => ({
          ok: true, data_version: 'v1',
          kpi: { total: 1000000, input: 1000000, cache_read: 0, output: 0, requests: 1, main_convs: 1, merged_subagents: 0, active_buckets: 1, active_hours: 1 },
          models_summary: [], workspaces: [], sparklines: {}, trend: {},
          heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), total: 0, max_val: 0 },
          speed: { valid_samples: 0, total_requests: 1, histogram: [0,0,0,0,0,0,0,0,0], trend: {} }
        })
      };
    }
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  };

  await AgyApp.refreshServerDashboard();
  AgyApp.renderDrawerContent = origRenderDrawer;
  assert.deepEqual(drawerRenderTotals, [10000000, 1000000], 'open drawer must re-render with updated totalTokens after overview resolves');
});

test('Pricing (P1): Gemini 3.7/3.8 Pro NOT matched as Flash & debounced modal updates skip occluded renders', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  // Gemini 3.7 / 3.8 Pro must NOT match Flash ($0.75 / $3.75) -> should fall back with isFallback: true
  const p37Pro = AgyApp.getDefaultModelPrice('Gemini 3.7 Pro (High)');
  const p38Pro = AgyApp.getDefaultModelPrice('Gemini 3.8 Pro');
  assert.equal(p37Pro.isFallback, true);
  assert.notEqual(p37Pro.input, 0.75);
  assert.equal(p38Pro.isFallback, true);
  assert.notEqual(p38Pro.input, 0.75);

  // Explicit Flash models still match Flash
  for (const name of ['Gemini 3.7 Flash (High)', 'Gemini 3.8 Flash (Tiered)', 'Gemini Flash Worker', 'Gemini Flash (Compaction)']) {
    const p = AgyApp.getDefaultModelPrice(name);
    assert.equal(p.input, 0.75, name);
    assert.equal(p.output, 3.75, name);
    assert.equal(p.isFallback, false, name);
  }

  // Debounced modal edits avoid redundant occluded Donut / hidden Model Table redraws until modal closes
  let donutCalls = 0;
  let costCalls = 0;
  let modelTableCalls = 0;
  AgyApp.renderDonutChart = () => { donutCalls += 1; };
  AgyApp.renderCostSummary = () => { costCalls += 1; };
  AgyApp.applyModelTableFilterSortAndRender = () => { modelTableCalls += 1; };

  AgyApp.state.raw = { models: ['Gemini 4 Neon (XHigh)'] };
  AgyApp.state.tableTab = 'conv';
  AgyApp.state.agg = {
    modelInput: new Float64Array([1000000]),
    modelCache: new Float64Array([0]),
    modelOutput: new Float64Array([0]),
    modelTotals: new Float64Array([1000000]),
    derived: {}
  };
  AgyApp.state.pricingFamilies = [{ family: 'Gemini 4 Neon', modelIndices: [0] }];
  AgyApp.state.pricingModalOpen = true;
  AgyApp.dom.pricingTableBody = ctx.__noopEl();
  AgyApp.dom.pricingFooterSummary = ctx.__noopEl();

  const fakeInput = ctx.__noopEl('input');
  fakeInput.getAttribute = (k) => (k === 'data-p-fidx' ? '0' : 'input');
  fakeInput.value = '4';
  AgyApp.commitPricingInput(fakeInput, true);
  fakeInput.value = '4.5';
  AgyApp.commitPricingInput(fakeInput, true);
  fakeInput.value = '5';
  AgyApp.commitPricingInput(fakeInput, true);

  // During active typing while modal is open: background dashboard NOT redrawn!
  assert.equal(donutCalls, 0);
  assert.equal(costCalls, 0);
  assert.equal(modelTableCalls, 0);

  // Closing modal flushes cleanly ONCE (and skips hidden model table since tableTab === 'conv')
  AgyApp.closePricingModal();
  assert.equal(costCalls, 1);
  assert.equal(donutCalls, 1);
  assert.equal(modelTableCalls, 0);
  assert.equal(AgyApp.state.pricing.overrides['Gemini 4 Neon'].input, 5);
});

test('Timelines (P0/P1): cross-midnight PoP guard, preset=all filtered span, & exact 86400s 24h parity', () => {
  const { AgyApp } = createSandbox();
  AgyApp.state.globalMinDate = '2026-01-01';
  AgyApp.state.globalMaxDate = '2026-11-27';

  // 1. Cross-midnight stale 'today' tab: preset='today', start/end still yesterday, clock is now 00:05 today
  AgyApp.state.preset = 'today';
  AgyApp.state.startDate = '2026-11-26';
  AgyApp.state.endDate = '2026-11-26';
  const afterMidnight = new Date(2026, 10, 27, 0, 5, 0);
  const prevStale = AgyApp.getPreviousTimeBounds({ isRolling24h: false }, afterMidnight);
  assert.ok(prevStale !== null);
  assert.equal(prevStale.label, '较前 1 日', 'stale cross-midnight today tab MUST NOT use truncated 较昨日同期');
  assert.equal(prevStale.endTsExcl, AgyApp.parseLocalDayStartEpoch('2026-11-26'));

  // 2. preset='all' ignores state.startDate/endDate and fits strictly [minHitDay, maxHitDay]
  AgyApp.state.preset = 'all';
  AgyApp.state.startDate = '2026-01-01';
  AgyApp.state.endDate = '2026-11-27';
  const dm = new Map([['2026-11-26', { total: 10 }], ['2026-11-27', { total: 20 }]]);
  const keys = AgyApp.buildDailyTimeline(dm, '2026-11-26', '2026-11-27');
  assert.deepEqual(keys, ['2026-11-26', '2026-11-27']);

  // 3. preset='24h' current & previous windows are exact contiguous 86400s
  AgyApp.state.preset = '24h';
  AgyApp.state.rolling24hEndSec = Math.floor(new Date(2026, 10, 27, 15, 30, 0).getTime() / 1000);
  const curr24 = AgyApp.getActiveTimeBounds();
  const prev24 = AgyApp.getPreviousTimeBounds(curr24);
  assert.equal(curr24.endTsExcl - curr24.startTs, 86400);
  assert.equal(prev24.endTsExcl - prev24.startTs, 86400);
  assert.equal(prev24.endTsExcl, curr24.startTs);
});

test('Filters, QuickNav Early-Exit, Theme Single Drawer Redraw & Dead Field Cleanup (P1/P2)', async () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp } = ctx;
  AgyApp.cacheDom();

  // 1. Dead fields/exports removed
  assert.equal(AgyApp.isServerMode, undefined);
  assert.equal(Object.prototype.hasOwnProperty.call(AgyApp.state, 'overviewLoading'), false);
  assert.equal(Object.prototype.hasOwnProperty.call(AgyApp.state, 'recTsValid'), false);

  // 2. Shared multiselect controller in filters.js (models & workspaces)
  let recomputeCalls = 0;
  AgyApp.scheduleRecompute = () => { recomputeCalls += 1; };
  AgyApp.state.raw = { models: ['Alpha', 'Beta'], conversations: [], records: [] };
  AgyApp.state.sortedModels = [
    { idx: 0, name: 'Alpha', total: 200 },
    { idx: 1, name: 'Beta', total: 100 }
  ];
  AgyApp.state.workspaces = [
    { name: 'ws-1', total: 200, convCount: 2, path: 'd:\\ws-1' },
    { name: 'ws-2', total: 100, convCount: 1, path: 'd:\\ws-2' }
  ];
  AgyApp.selectAllModels();
  AgyApp.selectAllWorkspaces();
  assert.equal(AgyApp.getModelFilterSummary(), '全部模型 (2)');
  assert.equal(AgyApp.getWorkspaceFilterSummary(), '全部工作区 (2)');

  AgyApp.toggleSoloModel(1);
  assert.deepEqual(Array.from(AgyApp.state.selectedModels), [1]);
  assert.equal(AgyApp.getModelFilterSummary(), 'Beta');
  AgyApp.toggleSoloModel(1);
  assert.equal(AgyApp.state.selectedModels.size, 2);

  AgyApp.toggleSoloWorkspace('ws-2');
  assert.deepEqual(Array.from(AgyApp.state.selectedWorkspaces), ['ws-2']);
  assert.equal(AgyApp.getWorkspaceFilterSummary(), 'ws-2');
  AgyApp.toggleSoloWorkspace('ws-2');
  assert.equal(AgyApp.state.selectedWorkspaces.size, 2);

  // 3. setActiveQuickNav early-exit avoids per-scroll-frame DOM reflows when active section is unchanged
  let attrWrites = 0;
  const btnA = ctx.__noopEl('button');
  btnA.getAttribute = () => 'kpiGrid';
  btnA.setAttribute = () => { attrWrites += 1; };
  AgyApp.dom.quickNavButtons = [btnA];
  AgyApp.state.qnavActiveId = 'kpiGrid';
  AgyApp.setActiveQuickNav('kpiGrid', false);
  assert.equal(attrWrites, 0, 'unchanged section with !instant must early-exit without DOM writes');
  AgyApp.setActiveQuickNav('trendSection', false);
  assert.equal(AgyApp.state.qnavActiveId, 'trendSection');

  // 4. applyTheme with open drawer redraws drawer charts ONCE per frame (not twice!)
  let drawerChartDraws = 0;
  AgyApp.renderDrawerCharts = () => { drawerChartDraws += 1; };
  AgyApp.renderDrawerContent = () => { AgyApp.renderDrawerCharts(AgyApp.state.drawerItems); };
  AgyApp.renderSparklines = () => {};
  AgyApp.renderSpeedCharts = () => {};
  AgyApp.renderCharts = () => {};
  AgyApp.renderTableUI = () => {};
  AgyApp.renderModelTableUI = () => {};
  AgyApp.state.agg = { derived: {} };
  AgyApp.state.drawer = { viewIdx: 0, rootIdx: 0 };
  AgyApp.state.drawerItems = { labels: [], values: [], speeds: [], durs: [] };

  AgyApp.applyTheme('light', true);
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(drawerChartDraws, 1, 'theme toggle must redraw drawer charts ONCE, not twice');
});

test('Pricing live sync: server sync, offline fallback, override overwrite & init auto-sync', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  AgyApp.state.raw = { models: ['Gemini 4 Neon (XHigh)', 'Gemini 3.8 Flash (High)', 'GPT-OSS 120B (Medium)'] };
  AgyApp.state.sortedModels = [
    { idx: 0, name: 'Gemini 4 Neon (XHigh)', total: 1000 },
    { idx: 1, name: 'Gemini 3.8 Flash (High)', total: 500 },
    { idx: 2, name: 'GPT-OSS 120B (Medium)', total: 200 }
  ];
  AgyApp.state.agg = {
    modelInput: new Float64Array([1000000, 1000000, 1000000]),
    modelCache: new Float64Array([0, 0, 0]),
    modelOutput: new Float64Array([0, 0, 0]),
    modelTotals: new Float64Array([1000000, 1000000, 1000000]),
    derived: {}
  };
  AgyApp.dom.pricingTableBody = ctx.__noopEl();
  AgyApp.dom.pricingFooterSummary = ctx.__noopEl();
  AgyApp.dom.pricingRateInput = ctx.__noopEl('input');
  AgyApp.dom.pricingModalSub = ctx.__noopEl('p');
  AgyApp.dom.pricingSyncBtn = ctx.__noopEl('button');

  // Matched models in sync overwrite old overrides; unmatched custom overrides stay preserved
  AgyApp.state.pricing.overrides = {
    'Gemini 4 Neon': { input: 9, cache: 0.5, output: 30 },
    'Claude Opus 5.5': { input: 12, cache: 1, output: 40 }
  };
  AgyApp.state.syncAvailable = true;

  let seenUrl = '';
  let seenBody = null;
  ctx.fetch = async (url, opts) => {
    seenUrl = url;
    seenBody = JSON.parse(opts.body);
    return {
      ok: true,
      status: 200,
      text: async () => JSON.stringify({
        ok: true,
        synced_at: '2026-11-29T18:00:00+08:00',
        rate: 6.675,
        rate_source: 'ExchangeRate-API',
        rate_date: '2026-11-29',
        price_source: 'OpenRouter',
        prices: {
          'Gemini 4 Neon': { input: 3.1, cache: 0.16, output: 15.5, remote_id: 'google/gemini-4-neon' },
          'Gemini 3.8 Flash': { input: 0.825, cache: 0.0825, output: 4.125, remote_id: 'google/gemini-3.8-flash' },
          'GPT-OSS 120B': { input: 0.05, cache: 0.05, output: 0.25, remote_id: 'openai/gpt-oss-120b' }
        },
        warnings: []
      })
    };
  };

  await AgyApp.syncLatestPricing();
  assert.equal(seenUrl, '/api/pricing/sync');
  assert.ok(seenBody.families.includes('Gemini 4 Neon'));
  assert.equal(AgyApp.state.pricing.rate, 6.675);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Neon (XHigh)').isCustom, false);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Neon (XHigh)').isLive, true);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Neon (XHigh)').input, 3.1);
  assert.equal(AgyApp.getEffectiveModelPrice('Claude Opus 5.5 (High)').isCustom, true);
  assert.equal(AgyApp.getEffectiveModelPrice('Claude Opus 5.5 (High)').input, 12);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 3.8 Flash (High)').input, 0.825);
  assert.equal(AgyApp.getEffectiveModelPrice('GPT-OSS 120B (Medium)').output, 0.25);

  // Persist & reload from localStorage preserves live pricing and rate
  AgyApp.loadPricingConfig();
  assert.equal(AgyApp.state.pricing.rate, 6.675);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 3.8 Flash (High)').isLive, true);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 3.8 Flash (High)').input, 0.825);

  // Offline / file:// direct fallback when server is unavailable
  AgyApp.state.pricing.live = null;
  AgyApp.state.pricing.overrides = {};
  AgyApp.state.pricing.rate = AgyApp.DEFAULT_USD_CNY_RATE;
  AgyApp.state.syncAvailable = false;
  ctx.fetch = async (url) => {
    if (url.includes('open.er-api.com')) {
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ rates: { CNY: 6.6666 }, time_last_update_utc: 'Sun, 29 Nov 2026' })
      };
    }
    if (url.includes('openrouter.ai')) {
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({
          data: [
            { id: 'google/gemini-3.8-flash', pricing: { prompt: '0.0000008', input_cache_read: '0.00000008', completion: '0.000004' } }
          ]
        })
      };
    }
    throw new Error('unexpected url: ' + url);
  };

  await AgyApp.syncLatestPricing();
  assert.equal(AgyApp.state.pricing.rate, 6.6666);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 3.8 Flash (High)').input, 0.8);

  // First-time init auto-sync: silent on success & failure, runs only once
  const initCtx = createSandbox();
  const initApp = initCtx.AgyApp;
  let toastCalls = 0;
  let fetchCalls = 0;
  initApp.showToast = () => { toastCalls += 1; };
  initApp.state.syncAvailable = true;
  initCtx.fetch = async () => {
    fetchCalls += 1;
    return {
      ok: true,
      status: 200,
      text: async () => JSON.stringify({
        ok: true,
        synced_at: '2026-11-29T18:20:00+08:00',
        rate: 6.655,
        rate_source: 'ExchangeRate-API',
        price_source: 'OpenRouter',
        prices: { 'Gemini 4 Neon': { input: 3.0, cache: 0.15, output: 15.0, remote_id: 'google/gemini-4-neon' } },
        warnings: []
      })
    };
  };
  await initApp.maybeInitLivePricing();
  assert.equal(fetchCalls, 1);
  assert.equal(toastCalls, 0);
  assert.equal(initApp.state.pricing.rate, 6.655);
  assert.equal(initApp.getEffectiveModelPrice('Gemini 4 Neon (XHigh)').isLive, true);
  await initApp.maybeInitLivePricing();
  assert.equal(fetchCalls, 1, 'second maybeInitLivePricing must not re-fetch');

  // Silent failure on first-time init never throws or shows error toast
  const failCtx = createSandbox();
  const failApp = failCtx.AgyApp;
  let failToasts = 0;
  failApp.showToast = () => { failToasts += 1; };
  failApp.state.syncAvailable = true;
  failCtx.fetch = async () => { throw new Error('offline'); };
  await failApp.maybeInitLivePricing();
  assert.equal(failToasts, 0);
  assert.equal(failApp.state.pricing.rate, failApp.DEFAULT_USD_CNY_RATE);
});

test('Tools analytics: client aggregation, category grouping, metric sorting, 3-tab table & drawer rollup parity', () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp } = ctx;
  AgyApp.cacheDom();

  const baseTs = Math.floor(new Date(2026, 10, 27, 10, 0, 0).getTime() / 1000);
  const data = {
    generated_at: '2026-11-27T12:00:00+08:00',
    models: ['Gemini 4 Neon (High)', 'Gemini 3.8 Flash (High)'],
    tools: ['run_command', 'read_file', 'view_file', 'edit_file'],
    conversations: [
      { id: 'root-1', title: 'Main Session', workspace: 'wsA', parent: '', agent: '', user_msgs: 2, first_ts: baseTs, last_ts: baseTs + 120 },
      { id: 'sub-1', title: 'Sub Session', workspace: 'wsA', parent: 'root-1', agent: 'worker', user_msgs: 0, first_ts: baseTs + 30, last_ts: baseTs + 90 },
      { id: 'root-2', title: 'Other Session', workspace: 'wsB', parent: '', agent: '', user_msgs: 1, first_ts: baseTs + 60, last_ts: baseTs + 180 }
    ],
    records: [
      [baseTs, 0, 0, 1000, 2000, 300, 2.0, 0],
      [baseTs + 30, 1, 1, 500, 500, 100, 1.0, 0],
      [baseTs + 60, 2, 0, 400, 600, 100, 1.0, 0]
    ],
    tool_calls: [
      [baseTs, 0, 0, 0, 3.5, 0, 600, 1200, 200],
      [baseTs + 5, 0, 0, 1, 0.2, 0, 400, 800, 100],
      [baseTs + 35, 1, 1, 2, 0.4, 1, 500, 500, 100],
      [baseTs + 65, 2, 0, 3, 1.2, 0, 400, 600, 100]
    ]
  };

  assert.equal(AgyApp.loadData(data, 'tools.json'), true);
  AgyApp.applyDatePreset('all');
  AgyApp.recomputeAndRenderAll();

  const t = AgyApp.state.agg.tools;
  assert.ok(t);
  assert.equal(t.totalCalls, 4);
  assert.equal(t.okCalls, 3);
  assert.equal(t.errorCalls, 1);
  assert.equal(t.successRate, 75);
  assert.equal(t.totalTokens, 2000 + 1300 + 1100 + 1100);
  assert.equal(t.activeTools, 4);

  // Category grouping merges read_file + view_file into '文件读取'
  const cats = AgyApp.groupToolItems(t, 'category');
  const readCat = cats.find((c) => c.key === 'read');
  assert.ok(readCat);
  assert.equal(readCat.calls, 2);
  assert.equal(readCat.toolCount, 2);
  assert.equal(readCat.okCalls, 1);
  assert.equal(readCat.errorCalls, 1);
  assert.equal(readCat.successRate, 50);

  // Metric sorting by duration puts run_command (3.5s) first
  const byDur = AgyApp.sortToolItemsByMetric(t.items, 'dur');
  assert.equal(byDur[0].name, 'run_command');

  // 3rd table tab 'tool' switches cleanly and preserves search
  AgyApp.switchTableTab('tool');
  assert.equal(AgyApp.state.tableTab, 'tool');
  assert.equal(AgyApp.state.filteredToolRows.length, 4);

  // Drawer client view-model rolls up main + subagent tools on root, and isolates subagent on drill-down
  const rootVm = AgyApp.buildClientDrawerViewModel({ viewIdx: 0, rootIdx: 0 });
  assert.equal(rootVm.tools.totalCalls, 3);
  assert.equal(rootVm.tools.mainCalls, 2);
  assert.equal(rootVm.tools.subCalls, 1);

  const subVm = AgyApp.buildClientDrawerViewModel({ viewIdx: 1, rootIdx: 0 });
  assert.equal(subVm.tools.totalCalls, 1);
  assert.equal(subVm.tools.items[0].name, 'view_file');
  assert.equal(subVm.tools.errorCalls, 1);
});

test('Heatmap scope decoupling (default all), metric switch, single-day adaptive 24h & configurable page size (default 10)', () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp, Charts } = ctx;
  AgyApp.cacheDom();
  const Api = AgyApp.ApiClient;

  // 1. Default pageSize is 10 and setPageSize persists & resets page to 1
  assert.equal(AgyApp.PAGE_SIZE, 10);
  assert.equal(AgyApp.state.pageSize, 10);
  AgyApp.state.page = 3;
  AgyApp.setPageSize(50);
  assert.equal(AgyApp.state.pageSize, 50);
  assert.equal(AgyApp.state.page, 1);
  assert.equal(AgyApp.readSavedPageSize(), 50);
  const q50 = new URLSearchParams(Api.buildConversationsUrl({ preset: 'all' }).split('?')[1]);
  assert.equal(q50.get('page_size'), '50');

  // 2. Heatmap defaults to scope='all' & metric='tokens', decoupled from preset='today'
  assert.equal(AgyApp.state.heatmapScope, 'all');
  assert.equal(AgyApp.state.heatmapMetric, 'tokens');

  const now = new Date();
  const todayEpoch = Math.floor(new Date(now.getFullYear(), now.getMonth(), now.getDate(), 21, 15, 0).getTime() / 1000);
  const oldEpoch = todayEpoch - 12 * 86400; // 12 days ago
  const dataset = {
    generated_at: now.toISOString(),
    models: ['Claude Sonnet 4.6'],
    conversations: [
      { id: 'c1', title: 'Today', workspace: 'ws-a', first_ts: todayEpoch, last_ts: todayEpoch },
      { id: 'c2', title: 'Old', workspace: 'ws-a', first_ts: oldEpoch, last_ts: oldEpoch }
    ],
    records: [
      [todayEpoch, 0, 0, 1000, 4000, 500, 2.0, 0],
      [oldEpoch, 1, 0, 2000, 8000, 1000, 3.0, 0]
    ]
  };
  AgyApp.loadData(dataset, 'test.json', false);
  // Global preset is 'today' (only 5500 tokens), while heatmap defaults to 'all' (16500 tokens, 2 active days, 2 reqs)
  assert.equal(AgyApp.state.preset, 'today');
  assert.equal(AgyApp.state.agg.totalTokens, 5500);
  assert.equal(AgyApp.state.agg.heatmap.scope, 'all');
  assert.equal(AgyApp.state.agg.heatmap.activeDays, 2);
  assert.equal(AgyApp.getHeatmapInsights(AgyApp.state.agg, 'tokens').total, 16500);
  assert.equal(AgyApp.getHeatmapInsights(AgyApp.state.agg, 'requests').total, 2);

  // 3. Switching heatmapScope to 'follow' on single day activates single-day 24h adaptive renderer
  let renderedSingleDay = false;
  let renderedMatrix = false;
  const origSingle = Charts.heatmapSingleDay;
  const origMat = Charts.heatmap;
  Charts.heatmapSingleDay = (el, opts) => {
    renderedSingleDay = true;
    assert.equal(opts.values.length, 24);
    assert.equal(opts.values[21], 5500);
    return origSingle(el, opts);
  };
  Charts.heatmap = (el, opts) => {
    renderedMatrix = true;
    return origMat(el, opts);
  };

  AgyApp.setHeatmapScope('follow');
  assert.equal(AgyApp.state.agg.heatmap.isSingleDay, true);
  assert.equal(renderedSingleDay, true, 'single-day follow mode must use heatmapSingleDay');
  assert.equal(renderedMatrix, false);

  // Switching metric to 'requests' re-renders with request counts
  renderedSingleDay = false;
  Charts.heatmapSingleDay = (el, opts) => {
    renderedSingleDay = true;
    assert.equal(opts.values[21], 1);
    assert.equal(opts.unit, '次');
    return origSingle(el, opts);
  };
  AgyApp.setHeatmapMetric('requests');
  assert.equal(renderedSingleDay, true);
  assert.equal(AgyApp.getHeatmapInsights(AgyApp.state.agg, 'requests').total, 1);
});

test('Pricing reset, server settings hydration, URL state sync & keyboard shortcuts', async () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp } = ctx;
  AgyApp.cacheDom();

  // 1. Default autoSync is false (no silent outbound pricing fetch by default)
  assert.equal(AgyApp.state.pricing.autoSync, false);
  assert.ok(AgyApp.PRICING_CATALOG && Array.isArray(AgyApp.PRICING_CATALOG.defaultSyncFamilies));

  // 2. Per-model reset and full resetPricingToDefault
  AgyApp.state.pricing.rate = 7.25;
  AgyApp.state.pricing.overrides = {
    'Gemini 4 Neon': { input: 9.9, cache: 0.9, output: 29.9 },
    'Claude Opus 5.5': { input: 8.8, cache: 0.8, output: 28.8 }
  };
  assert.equal(AgyApp.resetModelPriceOverride('Gemini 4 Neon (XHigh)'), true);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Neon (XHigh)').isCustom, false);
  assert.equal(AgyApp.getEffectiveModelPrice('Claude Opus 5.5 (High)').isCustom, true);

  AgyApp.resetPricingToDefault();
  assert.equal(AgyApp.state.pricing.rate, AgyApp.DEFAULT_USD_CNY_RATE);
  assert.equal(AgyApp.countCustomPriceOverrides(), 0);
  assert.equal(AgyApp.state.pricing.live, null);

  // 3. Hydrate settings from /api/settings overrides local defaults
  AgyApp.state.syncAvailable = true;
  ctx.fetch = async (url) => {
    if (url === '/api/settings') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ok: true,
          exists: true,
          settings: {
            pricing: {
              currency: 'CNY',
              rate: 7.05,
              autoSync: true,
              overrides: { 'Gemini 4 Neon': { input: 3.5, cache: 0.2, output: 16.0 } }
            }
          }
        })
      };
    }
    throw new Error('unexpected fetch: ' + url);
  };
  const hydrated = await AgyApp.hydrateSettingsFromServer();
  assert.equal(hydrated, true);
  assert.equal(AgyApp.state.pricing.currency, 'CNY');
  assert.equal(AgyApp.state.pricing.rate, 7.05);
  assert.equal(AgyApp.state.pricing.autoSync, true);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Neon (High)').input, 3.5);

  // 4. URL query serialization & round-trip restoration
  const nowTs = Math.floor(Date.now() / 1000);
  AgyApp.loadData({
    generated_at: new Date().toISOString(),
    models: ['Gemini 4 Neon (High)', 'Claude Opus 5.5 (High)'],
    conversations: [
      { id: 'conv-alpha', title: 'Alpha', workspace: 'projA', first_ts: nowTs - 100, last_ts: nowTs },
      { id: 'conv-beta', title: 'Beta', workspace: 'projB', first_ts: nowTs - 200, last_ts: nowTs - 50 }
    ],
    records: [
      [nowTs, 0, 0, 1000, 2000, 300, 1.5, 0],
      [nowTs - 50, 1, 1, 500, 500, 100, 1.0, 0]
    ]
  }, 'url-test.json');

  AgyApp.state.preset = '30d';
  AgyApp.state.selectedModels = new Set([0]);
  AgyApp.state.selectedWorkspaces = new Set(['projA']);
  AgyApp.state.tableTab = 'model';
  AgyApp.state.modelTableSearch = 'neon';
  AgyApp.state.trendMode = 'cumulative';
  AgyApp.state.heatmapScope = '7d';
  AgyApp.state.heatmapMetric = 'requests';
  AgyApp.state.drawer = { viewIdx: 0, rootIdx: 0 };

  const qs = AgyApp.serializeStateToQuery();
  const parsed = AgyApp.parseUrlStateFromSearch('?' + qs);
  assert.equal(parsed.preset, '30d');
  assert.deepEqual(parsed.models, ['Gemini 4 Neon (High)']);
  assert.deepEqual(parsed.workspaces, ['projA']);
  assert.equal(parsed.tab, 'model');
  assert.equal(parsed.q, 'neon');
  assert.equal(parsed.trend, 'cumulative');
  assert.equal(parsed.hmScope, '7d');
  assert.equal(parsed.hmMetric, 'requests');
  assert.equal(parsed.conv, 'conv-alpha');

  // Reset and re-apply parsed URL state
  AgyApp.resetFiltersToDefault(false);
  AgyApp.state.drawer = null;
  AgyApp.state.tableTab = 'conv';
  AgyApp.applyParsedUrlState(parsed);
  assert.equal(AgyApp.state.preset, '30d');
  assert.equal(AgyApp.state.selectedModels.has(0), true);
  assert.equal(AgyApp.state.selectedModels.has(1), false);
  assert.equal(AgyApp.state.selectedWorkspaces.has('projA'), true);
  assert.equal(AgyApp.state.tableTab, 'model');
  assert.equal(AgyApp.state.modelTableSearch, 'neon');
  assert.equal(AgyApp.state.drawer.viewIdx, 0);

  // 5. Global keyboard shortcuts ('/' focuses search; '[' / ']' cycles presets; ignores input targets)
  AgyApp.state.drawer = null;
  AgyApp.state.preset = 'today';
  let searchFocused = false;
  AgyApp.dom.convSearchInput.focus = () => { searchFocused = true; };
  AgyApp.dom.dashboardContent.hidden = false;

  AgyApp.handleGlobalShortcutKeydown({ key: '/', target: { tagName: 'BODY' }, preventDefault: () => {} });
  assert.equal(searchFocused, true);

  AgyApp.handleGlobalShortcutKeydown({ key: ']', target: { tagName: 'BODY' }, preventDefault: () => {} });
  assert.equal(AgyApp.state.preset, '24h');

  // Must ignore shortcuts while typing inside an <input>
  AgyApp.handleGlobalShortcutKeydown({ key: ']', target: { tagName: 'INPUT' }, preventDefault: () => {} });
  assert.equal(AgyApp.state.preset, '24h');

  // '/' shortcut must be ignored while detail drawer is open
  searchFocused = false;
  AgyApp.state.drawer = { viewIdx: 0, rootIdx: 0 };
  AgyApp.handleGlobalShortcutKeydown({ key: '/', target: { tagName: 'BODY' }, preventDefault: () => {} });
  assert.equal(searchFocused, false);
});

test('Audit regressions: ?conv= deep-link, heatmap abort channel, URL compactness, pricing & formatters', async () => {
  const ctx = createSandbox(UI_MODULES);
  const { AgyApp } = ctx;
  ctx.location.search = '?preset=all&conv=conv-deep';
  AgyApp.cacheDom();

  // 1. ?conv=<id> deep-link MUST stay open after initial loadData() (not immediately closed!)
  const nowSec = Math.floor(Date.now() / 1000) - 600;
  AgyApp.loadData({
    generated_at: new Date().toISOString(),
    models: ['Gemini 4 Neon (High)', 'Claude Opus 5.5 (High)'],
    tools: ['read_file'],
    conversations: [{ id: 'conv-deep', title: 'Deep Linked Conv', workspace: 'projA' }],
    records: [[nowSec, 0, 0, 1000, 200, 300, 2.0, 0]],
    tool_calls: [[nowSec, 0, 0, 0, 0, 0, 100, 0, 0]],
  }, 'deep.json');
  assert.ok(AgyApp.state.drawer, '?conv= deep-link drawer must remain open after loadData()');
  assert.equal(AgyApp.state.drawer.viewIdx, 0);

  // 2. Inverse URL encoding (xmodel / xws) & 1KB query length cap + open-ended custom & invalid date guard
  AgyApp.state.sortedModels = Array.from({ length: 12 }, (_, i) => ({ idx: i, name: 'Model-Very-Long-Name-' + i }));
  AgyApp.state.selectedModels = new Set(Array.from({ length: 11 }, (_, i) => i)); // only 1 excluded
  AgyApp.state.workspaces = Array.from({ length: 40 }, (_, i) => ({ name: '中文工作区项目名称_' + i, total: 100 - i, convCount: 1 }));
  AgyApp.state.selectedWorkspaces = new Set(AgyApp.state.workspaces.slice(0, 39).map((w) => w.name)); // only 1 excluded
  const qsCompact = AgyApp.serializeStateToQuery();
  assert.ok(qsCompact.length < 300, 'inverse encoding must keep query compact, got len=' + qsCompact.length);
  const parsedCompact = AgyApp.parseUrlStateFromSearch('?' + qsCompact);
  assert.deepEqual(parsedCompact.excludeModels, ['Model-Very-Long-Name-11']);
  assert.deepEqual(parsedCompact.excludeWorkspaces, ['中文工作区项目名称_39']);

  // Half-selected long names must still be capped <= 1000 chars
  AgyApp.state.selectedWorkspaces = new Set(AgyApp.state.workspaces.slice(0, 20).map((w) => w.name));
  const qsCapped = AgyApp.serializeStateToQuery();
  assert.ok(qsCapped.length <= 1000, 'URL query must stay within 1KB cap, got len=' + qsCapped.length);

  // Open-ended custom date & invalid date rejection
  const parsedBadDate = AgyApp.parseUrlStateFromSearch('?preset=custom&start=2026-02-31&end=2026-12-01');
  assert.equal(parsedBadDate.start, undefined);
  assert.equal(parsedBadDate.end, '2026-12-01');
  AgyApp.applyParsedUrlState(parsedBadDate);
  assert.equal(AgyApp.state.preset, 'custom');
  assert.equal(AgyApp.state.startDate, '');
  assert.equal(AgyApp.state.endDate, '2026-12-01');

  // 3. ApiClient uses exclude_workspace for >4 workspaces with >50% selected & clamps 1970-01-01
  AgyApp.state.selectedWorkspaces = new Set(AgyApp.state.workspaces.slice(0, 39).map((w) => w.name));
  AgyApp.state.startDate = '1970-01-01';
  AgyApp.state.endDate = '1970-01-01';
  const apiUrl = AgyApp.ApiClient.buildOverviewUrl({ tzOffset: -480, nowTs: 1795788000 });
  const apiQ = new URLSearchParams(apiUrl.split('?')[1]);
  assert.deepEqual(apiQ.getAll('exclude_workspace'), ['中文工作区项目名称_39']);
  assert.equal(apiQ.getAll('workspace').length, 0);
  assert.ok(Number(apiQ.get('start')) >= 0, 'start epoch must be clamped >= 0');

  // 4. Pricing rejects null/empty/boolean as $0, guards prototype keys, and ignores invalid live entries
  AgyApp.state.pricing.overrides = { 'Gemini 4 Neon': { input: 9.9, cache: 1.1, output: 19.9 } };
  const syncRes = AgyApp.applyLivePricingSync({
    prices: {
      'Gemini 4 Neon': { input: '', cache: null, output: false },
    },
  });
  assert.equal(syncRes.matchedCount, 0);
  assert.equal(AgyApp.state.pricing.overrides['Gemini 4 Neon'].input, 9.9);
  const protoPrice = AgyApp.getEffectiveModelPrice('constructor');
  assert.equal(protoPrice.isLive, false);
  assert.ok(protoPrice.input > 0);

  // 5. setConvTableLoading is exported; formatters handle 0 and rounding boundaries cleanly
  assert.equal(typeof AgyApp.setConvTableLoading, 'function');
  assert.equal(AgyApp.fmtToolDuration(0), '0 s');
  assert.equal(AgyApp.fmtToolDuration(0.005), '<0.01 s');
  assert.equal(AgyApp.fmtDuration(59.96), '1 分 0 秒');
  assert.equal(AgyApp.fmtDuration(3599.6), '1 小时 0 分');

  // 6. refreshServerHeatmap uses dedicated 'heatmap' channel and never aborts in-flight overview
  const fetchedUrls = [];
  ctx.fetch = (url) => {
    fetchedUrls.push(url);
    return Promise.resolve({
      ok: true,
      status: 200,
      json: () => Promise.resolve({
        ok: true,
        data_version: 'v1',
        kpi: { total: 10, input: 5, cache_read: 2, output: 3, requests: 1, main_convs: 1, merged_subagents: 0, active_buckets: 1, active_hours: 1, avg_per_req: 10, avg_output_per_req: 3, cache_rate: 0.28, non_output: 7 },
        models: [],
        workspaces: [],
        heatmap: { scope: '7d', total: 10, matrix: Array.from({ length: 7 }, () => Array(24).fill(0)), req_matrix: Array.from({ length: 7 }, () => Array(24).fill(0)), bands: [] },
        trend: { mode: 'daily', labels: [], slots: [], range_str: '' },
        speed: { bins: [], samples: 0 },
        tools: { total_calls: 0, items: [] },
      }),
    });
  };
  AgyApp.state.dataMode = 'server';
  AgyApp.state.dataVersion = 'v1';
  const ovP = AgyApp.ApiClient.fetchOverview({ preset: '30d', nowTs: 1795788000 });
  const hmP = AgyApp.ApiClient.fetchHeatmap({ heatmapScope: '7d', nowTs: 1795788000 });
  const [ovRes, hmRes] = await Promise.all([ovP, hmP]);
  assert.equal(ovRes.ok, true);
  assert.equal(hmRes.ok, true);
  assert.equal(fetchedUrls.length, 2);
});
