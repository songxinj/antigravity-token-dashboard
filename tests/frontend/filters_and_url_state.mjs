// Multi-select filters, QuickNav early-exit, theme redraw, settings hydration, URL state, and shortcuts
import test from 'node:test';
import assert from 'node:assert/strict';
import { createSandbox } from './helpers/sandbox.mjs';

test('Filters, QuickNav Early-Exit, Theme Single Drawer Redraw & Dead Field Cleanup (P1/P2)', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  assert.equal(AgyApp.isServerMode, undefined);
  assert.equal(Object.prototype.hasOwnProperty.call(AgyApp.state, 'overviewLoading'), false);
  assert.equal(Object.prototype.hasOwnProperty.call(AgyApp.state, 'recTsValid'), false);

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
  assert.ok(recomputeCalls >= 2);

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

test('Pricing reset, server settings hydration, URL state sync & keyboard shortcuts', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  assert.equal(AgyApp.state.pricing.autoSync, false);
  assert.ok(AgyApp.PRICING_CATALOG && Array.isArray(AgyApp.PRICING_CATALOG.defaultSyncFamilies));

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

  const hCtx = createSandbox();
  const hApp = hCtx.AgyApp;
  hApp.state.syncAvailable = true;
  hCtx.fetch = async (url) => {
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
  const hydrated = await hApp.hydrateSettingsFromServer();
  assert.equal(hydrated, true);
  assert.equal(hApp.state.pricing.currency, 'CNY');
  assert.equal(hApp.state.pricing.rate, 7.05);
  assert.equal(hApp.state.pricing.autoSync, true);
  assert.equal(hApp.getEffectiveModelPrice('Gemini 4 Neon (High)').input, 3.5);

  const nowTs = Math.floor(Date.now() / 1000);
  ctx.fetch = async () => ({ ok: true, status: 200, json: async () => ({ ok: true, data_version: 'v1', kpi: {}, models_summary: [], workspaces: [], sparklines: {}, trend: {}, heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), total: 0, max_val: 0 }, speed: { valid_samples: 0, total_requests: 0, histogram: [0,0,0,0,0,0,0,0,0], trend: {} }, page: 1, page_size: 10, total: 0, total_pages: 1, items: [] }) });
  AgyApp.loadServerMeta({
    ok: true, data_version: 'v1', generated_at: new Date().toISOString(), root: '',
    min_ts: nowTs - 200, max_ts: nowTs, total_convs: 2, main_convs: 2, subagent_convs: 0, total_records: 2,
    models: [
      { idx: 0, name: 'Gemini 4 Neon (High)', total: 3300, requests: 1 },
      { idx: 1, name: 'Claude Opus 5.5 (High)', total: 1100, requests: 1 }
    ],
    workspaces: [
      { name: 'projA', path: '', total: 3300, main_convs: 1, requests: 1 },
      { name: 'projB', path: '', total: 1100, main_convs: 1, requests: 1 }
    ]
  });

  AgyApp.state.preset = '30d';
  AgyApp.state.selectedModels = new Set([0]);
  AgyApp.state.selectedWorkspaces = new Set(['projA']);
  AgyApp.state.tableTab = 'model';
  AgyApp.state.modelTableSearch = 'neon';
  AgyApp.state.trendMode = 'cumulative';
  AgyApp.state.heatmapScope = '7d';
  AgyApp.state.heatmapMetric = 'requests';
  AgyApp.state.drawer = { convId: 'conv-alpha', rootId: 'conv-alpha', rollup: true };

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
  assert.equal(AgyApp.state.drawer.convId, 'conv-alpha');

  AgyApp.state.drawer = null;
  AgyApp.state.preset = 'today';
  let searchFocused = false;
  AgyApp.dom.convSearchInput.focus = () => { searchFocused = true; };
  AgyApp.dom.dashboardContent.hidden = false;

  AgyApp.handleGlobalShortcutKeydown({ key: '/', target: { tagName: 'BODY' }, preventDefault: () => {} });
  assert.equal(searchFocused, true);

  AgyApp.handleGlobalShortcutKeydown({ key: ']', target: { tagName: 'BODY' }, preventDefault: () => {} });
  assert.equal(AgyApp.state.preset, '24h');

  AgyApp.handleGlobalShortcutKeydown({ key: ']', target: { tagName: 'INPUT' }, preventDefault: () => {} });
  assert.equal(AgyApp.state.preset, '24h');

  searchFocused = false;
  AgyApp.state.drawer = { viewIdx: 0, rootIdx: 0 };
  AgyApp.handleGlobalShortcutKeydown({ key: '/', target: { tagName: 'BODY' }, preventDefault: () => {} });
  assert.equal(searchFocused, false);
});

test('Audit regressions: ?conv= deep-link, heatmap abort channel, URL compactness, pricing & formatters', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  ctx.location.search = '?preset=all&conv=conv-deep';

  const nowSec = Math.floor(Date.now() / 1000) - 600;
  ctx.fetch = async () => ({ ok: true, status: 200, json: async () => ({ ok: true, data_version: 'v1', kpi: {}, models_summary: [], workspaces: [], sparklines: {}, trend: {}, heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), total: 0, max_val: 0 }, speed: { valid_samples: 0, total_requests: 0, histogram: [0,0,0,0,0,0,0,0,0], trend: {} }, page: 1, page_size: 10, total: 0, total_pages: 1, items: [] }) });
  AgyApp.loadServerMeta({
    ok: true, data_version: 'v1', generated_at: new Date().toISOString(), root: '',
    min_ts: nowSec, max_ts: nowSec, total_convs: 1, main_convs: 1, subagent_convs: 0, total_records: 1,
    models: [
      { idx: 0, name: 'Gemini 4 Neon (High)', total: 1500, requests: 1 },
      { idx: 1, name: 'Claude Opus 5.5 (High)', total: 0, requests: 0 }
    ],
    workspaces: [{ name: 'projA', path: '', total: 1500, main_convs: 1, requests: 1 }]
  });
  assert.ok(AgyApp.state.drawer, '?conv= deep-link drawer must remain open after loadServerMeta()');
  assert.equal(AgyApp.state.drawer.convId, 'conv-deep');

  AgyApp.state.sortedModels = Array.from({ length: 12 }, (_, i) => ({ idx: i, name: 'Model-Very-Long-Name-' + i }));
  AgyApp.state.selectedModels = new Set(Array.from({ length: 11 }, (_, i) => i));
  AgyApp.state.workspaces = Array.from({ length: 40 }, (_, i) => ({ name: '中文工作区项目名称_' + i, total: 100 - i, convCount: 1 }));
  AgyApp.state.selectedWorkspaces = new Set(AgyApp.state.workspaces.slice(0, 39).map((w) => w.name));
  const qsCompact = AgyApp.serializeStateToQuery();
  assert.ok(qsCompact.length < 300, 'inverse encoding must keep query compact, got len=' + qsCompact.length);
  const parsedCompact = AgyApp.parseUrlStateFromSearch('?' + qsCompact);
  assert.deepEqual(parsedCompact.excludeModels, ['Model-Very-Long-Name-11']);
  assert.deepEqual(parsedCompact.excludeWorkspaces, ['中文工作区项目名称_39']);

  AgyApp.state.selectedWorkspaces = new Set(AgyApp.state.workspaces.slice(0, 20).map((w) => w.name));
  const qsCapped = AgyApp.serializeStateToQuery();
  assert.ok(qsCapped.length <= 1000, 'URL query must stay within 1KB cap, got len=' + qsCapped.length);

  const parsedBadDate = AgyApp.parseUrlStateFromSearch('?preset=custom&start=2026-02-31&end=2026-12-01');
  assert.equal(parsedBadDate.start, undefined);
  assert.equal(parsedBadDate.end, '2026-12-01');
  AgyApp.applyParsedUrlState(parsedBadDate);
  assert.equal(AgyApp.state.preset, 'custom');
  assert.equal(AgyApp.state.startDate, '');
  assert.equal(AgyApp.state.endDate, '2026-12-01');

  AgyApp.state.selectedWorkspaces = new Set(AgyApp.state.workspaces.slice(0, 39).map((w) => w.name));
  AgyApp.state.startDate = '1970-01-01';
  AgyApp.state.endDate = '1970-01-01';
  const apiUrl = AgyApp.ApiClient.buildOverviewUrl({ tzOffset: -480, nowTs: 1795788000 });
  const apiQ = new URLSearchParams(apiUrl.split('?')[1]);
  assert.deepEqual(apiQ.getAll('exclude_workspace'), ['中文工作区项目名称_39']);
  assert.equal(apiQ.getAll('workspace').length, 0);
  assert.ok(Number(apiQ.get('start')) >= 0, 'start epoch must be clamped >= 0');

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

  assert.equal(typeof AgyApp.setConvTableLoading, 'function');
  assert.equal(AgyApp.fmtToolDuration(0), '0 s');
  assert.equal(AgyApp.fmtToolDuration(0.005), '<0.01 s');
  assert.equal(AgyApp.fmtDuration(59.96), '1 分 0 秒');
  assert.equal(AgyApp.fmtDuration(3599.6), '1 小时 0 分');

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

test('Audit P1/P2 fixes: formatter type safety, bare start/end URL, deep-link drawer skeleton, calendar year bounds & resizeOnly redraw', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  // Formatters & speed adapter reject empty strings / booleans / negative durations safely
  assert.equal(AgyApp.toFiniteNumberOrNull(''), null);
  assert.equal(AgyApp.toFiniteNumberOrNull('  '), null);
  assert.equal(AgyApp.toFiniteNumberOrNull(false), null);
  assert.equal(AgyApp.toFiniteNumberOrNull('12.5'), 12.5);
  assert.equal(AgyApp.fmtDuration('12.5'), '12.5 s');
  assert.equal(AgyApp.fmtDuration(''), '—');
  assert.equal(AgyApp.fmtDuration(-5), '—');
  assert.equal(AgyApp.fmtSpeed(''), '—');
  assert.equal(AgyApp.fmtSpeedNum(''), '');

  const badSpdAgg = AgyApp.adaptServerOverviewToAgg({
    kpi: { total: 10, input: 10, cache_read: 0, output: 0, requests: 1 },
    speed: { valid_samples: 0, total_requests: 1, weighted_speed: '', p50_speed: 'abc', p90_speed: false, avg_dur_s: '' },
    prev_kpi: { weighted_speed: '' }
  });
  assert.equal(badSpdAgg.speedWeighted, null);
  assert.equal(badSpdAgg.speedP50, null);
  assert.equal(badSpdAgg.speedP90, null);
  assert.equal(badSpdAgg.speedAvgDur, null);
  assert.equal(badSpdAgg.prev.speedWeighted, null);

  // URL ?start=&end= without preset=custom applies as custom; ?conv= triggers immediate renderDrawerContent
  AgyApp.state.raw = { models: ['M0'] };
  const bareDateParsed = AgyApp.parseUrlStateFromSearch('?start=2026-01-10&end=2026-01-01');
  AgyApp.applyParsedUrlState(bareDateParsed);
  assert.equal(AgyApp.state.preset, 'custom');
  assert.equal(AgyApp.state.startDate, '2026-01-01');
  assert.equal(AgyApp.state.endDate, '2026-01-10');

  let drawerSkeletonCalls = 0;
  AgyApp.renderDrawerContent = () => { drawerSkeletonCalls += 1; };
  AgyApp.applyParsedUrlState(AgyApp.parseUrlStateFromSearch('?conv=conv-skeleton'));
  assert.equal(drawerSkeletonCalls, 1, 'deep-link drawer must render loading skeleton immediately');

  // Calendar year bounds clamped strictly within 1970..2100
  AgyApp.state.cal.mode = 'days';
  AgyApp.state.cal.viewYear = 1970;
  AgyApp.state.cal.viewMonth = 0;
  AgyApp.shiftCalendarView(-1);
  assert.equal(AgyApp.state.cal.viewYear, 1970);
  assert.equal(AgyApp.state.cal.viewMonth, 0);
  AgyApp.state.cal.kbdDate = '1970-01-01';
  AgyApp.moveCalendarKbdDate('start', -7);
  assert.equal(AgyApp.state.cal.kbdDate, '1970-01-01');
  AgyApp.state.cal.kbdDate = '2100-12-31';
  AgyApp.moveCalendarKbdDate('end', 7);
  assert.equal(AgyApp.state.cal.kbdDate, '2100-12-31');

  // redrawChartsOnly skips renderToolsSection and passes resizeOnly: true; applyTheme redraws active tab only
  let toolsCalls = 0;
  let lastRenderChartsOpts = null;
  let convCalls = 0, modelCalls = 0, toolCalls = 0;
  AgyApp.renderToolsSection = () => { toolsCalls += 1; };
  AgyApp.renderCharts = (_agg, opts) => { lastRenderChartsOpts = opts; };
  AgyApp.renderSparklines = () => {};
  AgyApp.renderSpeedCharts = () => {};
  AgyApp.renderTableUI = () => { convCalls += 1; };
  AgyApp.renderModelTableUI = () => { modelCalls += 1; };
  AgyApp.renderToolTableUI = () => { toolCalls += 1; };
  AgyApp.state.agg = { derived: {} };
  AgyApp.state.drawer = null;
  AgyApp.redrawChartsOnly();
  assert.equal(toolsCalls, 0, 'redrawChartsOnly must skip renderToolsSection');
  assert.equal(lastRenderChartsOpts && lastRenderChartsOpts.resizeOnly, true);

  AgyApp.state.tableTab = 'model';
  AgyApp.applyTheme('light', true);
  AgyApp.applyTheme('dark', true);
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(modelCalls, 1, 'rapid applyTheme must coalesce rAF and redraw active tab once');
  assert.equal(convCalls, 0);
  assert.equal(toolCalls, 0);
  assert.equal(toolsCalls, 1, 'applyTheme must still refresh tools colors');
});

test('Model filter family merging (Option A) & category grouping: list-only pills (no query), merged tiers & summaries', () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  let recomputeCalls = 0;
  AgyApp.scheduleRecompute = () => { recomputeCalls += 1; };

  assert.equal(AgyApp.getModelCategoryKey('Gemini 4 Neon'), 'gemini');
  assert.equal(AgyApp.getModelCategoryKey('Orchestrator (Argon)'), 'gemini');
  assert.equal(AgyApp.getModelCategoryKey('Claude Opus 5.5'), 'claude');
  assert.equal(AgyApp.getModelCategoryKey('GPT-OSS 120B'), 'other');

  assert.equal(AgyApp.getModelFilterFamily('Gemini 4 Neon (XHigh)'), 'Gemini 4 Neon');
  assert.equal(AgyApp.getModelFilterFamily('Gemini 4 Neon (Low)'), 'Gemini 4 Neon');
  assert.equal(AgyApp.getModelFilterFamily('Gemini 4 Hydrogen Tiered (High)'), 'Gemini 4 Hydrogen');
  assert.equal(AgyApp.getModelFilterFamily('Claude Opus 5.5 (High)'), 'Claude Opus 5.5');
  assert.equal(AgyApp.getModelFilterFamily('Claude Sonnet 4.6 (Thinking)'), 'Claude Sonnet 4.6');
  assert.equal(AgyApp.getModelFilterFamily('Orchestrator (Neon)'), 'Orchestrator (Neon)');

  // 7 raw models -> 4 merged families (Gemini 4 Neon [0,1], Orchestrator (Neon) [2], Claude Opus 5.5 [3,4], GPT-OSS 120B [5,6])
  const models = [
    'Gemini 4 Neon (XHigh)',
    'Gemini 4 Neon (High)',
    'Orchestrator (Neon)',
    'Claude Opus 5.5 (High)',
    'Claude Opus 5.5 (Medium)',
    'Claude Sonnet 5.5 (Low)',
    'GPT-OSS 120B (Medium)'
  ];
  AgyApp.state.raw = { models, conversations: [], records: [] };
  AgyApp.state.sortedModels = models.map((name, idx) => ({ idx, name, total: (7 - idx) * 1000 }));
  AgyApp.selectAllModels();
  assert.equal(AgyApp.state.selectedModels.size, 7, 'selectAllModels selects all raw model indices');
  assert.equal(AgyApp.getModelFilterSummary(), '全部模型 (5)');

  // Switching category pill ONLY filters dropdown list: zero recompute & selectedModels untouched
  AgyApp.setModelCategoryFilter('gemini');
  assert.equal(AgyApp.state.modelCategoryFilter, 'gemini');
  assert.equal(recomputeCalls, 0, 'category pill switch must NOT trigger query/recompute');
  assert.equal(AgyApp.state.selectedModels.size, 7);

  AgyApp.setModelCategoryFilter('claude');
  assert.equal(recomputeCalls, 0);
  AgyApp.setModelCategoryFilter('all');
  assert.equal(recomputeCalls, 0);

  // Selecting only all tiers of one merged family shows the family name
  AgyApp.state.selectedModels = new Set([0, 1]);
  assert.equal(AgyApp.getModelFilterSummary(), 'Gemini 4 Neon');

  // Selecting single raw tier (e.g. Donut chart solo) keeps exact raw name
  AgyApp.toggleSoloModel(0);
  assert.equal(AgyApp.getModelFilterSummary(), 'Gemini 4 Neon (XHigh)');

  // Toggling Claude group selects all Claude raw tiers -> summary shows 'Claude (2)' (2 families)
  AgyApp.state.selectedModels.clear();
  AgyApp.toggleModelCategory('claude');
  assert.deepEqual(Array.from(AgyApp.state.selectedModels).sort((a, b) => a - b), [3, 4, 5]);
  assert.equal(AgyApp.getModelFilterSummary(), 'Claude (2)');

  // Toggling Gemini group on top of Claude -> mixed selection shows '已选 4 / 5 个模型'
  AgyApp.toggleModelCategory('gemini');
  assert.deepEqual(Array.from(AgyApp.state.selectedModels).sort((a, b) => a - b), [0, 1, 2, 3, 4, 5]);
  assert.equal(AgyApp.getModelFilterSummary(), '已选 4 / 5 个模型');
});
