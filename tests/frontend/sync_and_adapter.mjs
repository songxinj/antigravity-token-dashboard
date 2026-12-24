// Sync health, unchanged fast-path, rolling 24h advancement, and data_version drift tests
import test from 'node:test';
import assert from 'node:assert/strict';
import { createSandbox } from './helpers/sandbox.mjs';

test('Sync Health (B3-FE), Unchanged Short-Circuit (P2-FE) & Inline Meta Zero-RTT Sync', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  ctx.location = { protocol: 'http:' };

  ctx.fetch = async () => ({ ok: true, json: async () => ({ ok: true }) });
  assert.equal(await AgyApp.probeSyncHealth(), false);

  ctx.fetch = async () => ({ ok: true, json: async () => ({ ok: true, app: 'other-app' }) });
  assert.equal(await AgyApp.probeSyncHealth(), false);

  ctx.fetch = async () => ({ ok: true, json: async () => ({ ok: true, app: 'antigravity-token-dashboard' }) });
  assert.equal(await AgyApp.probeSyncHealth(), true);

  const todayStr = AgyApp.toLocalDateStr(new Date());
  AgyApp.state.raw = { generated_at: '2026-11-27T10:00:00+08:00', root: '', models: ['M0'], conversations: [], records: [] };
  AgyApp.state.serverMeta = { total_records: 2, main_convs: 1, subagent_convs: 0 };
  AgyApp.state.dataVersion = 'v1';
  AgyApp.state.preset = 'today';
  AgyApp.state.startDate = todayStr;
  AgyApp.state.endDate = todayStr;

  const fetchedUrls = [];
  ctx.fetch = async (url) => {
    fetchedUrls.push(url);
    return {
      ok: true,
      status: 200,
      json: async () => ({ ok: true, unchanged: true, mode: 'incremental', data_version: 'v1' })
    };
  };
  ctx.__toasts.length = 0;
  AgyApp.performSync({ full: false, silent: false });
  await new Promise((r) => setTimeout(r, 20));
  assert.deepEqual(fetchedUrls, ['/api/sync']);
  assert.ok(ctx.__toasts.some((m) => m.includes('已是最新数据')));

  // Changed sync with inline `meta` must NOT issue a redundant GET /api/meta
  fetchedUrls.length = 0;
  ctx.__toasts.length = 0;
  ctx.fetch = async (url) => {
    fetchedUrls.push(url);
    if (url === '/api/sync') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ok: true,
          unchanged: false,
          mode: 'incremental',
          data_version: 'v2',
          elapsed_ms: 42,
          meta: {
            ok: true, data_version: 'v2', generated_at: '2026-11-27T11:00:00+08:00', root: '',
            min_ts: 1795700000, max_ts: 1795788000, total_convs: 1, main_convs: 1, subagent_convs: 0, total_records: 5,
            last_sync_ms: 42,
            models: [{ idx: 0, name: 'M0', total: 1000, requests: 5 }],
            workspaces: [{ name: 'ws', path: '', total: 1000, main_convs: 1, requests: 5 }]
          }
        })
      };
    }
    return { ok: true, status: 200, json: async () => ({ ok: true, data_version: 'v2', kpi: {}, models_summary: [], workspaces: [], sparklines: {}, trend: {}, heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), total: 0, max_val: 0 }, speed: { valid_samples: 0, total_requests: 0, histogram: [0,0,0,0,0,0,0,0,0], trend: {} }, page: 1, page_size: 10, total: 0, total_pages: 1, items: [] }) };
  };
  AgyApp.performSync({ full: false, silent: false });
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(fetchedUrls.includes('/api/meta'), false, 'inline meta in /api/sync must avoid extra GET /api/meta');
  assert.equal(AgyApp.state.dataVersion, 'v2');
  assert.ok(ctx.__toasts.some((m) => m.includes('新增 3 条记录')));
});

test('Unchanged sync advances the 24h window within the same hour and skips a repeat render', async () => {
  const ctx = createSandbox();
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
  assert.equal(state.rolling24hEndSec, now.getTime() / 1000);
  assert.equal(renders, 1);

  AgyApp.performSync('incremental');
  await new Promise(setImmediate);
  assert.equal(renders, 1);
  assert.deepEqual(fetched, ['/api/sync', '/api/sync']);
});

test('Data Version Drift (P0) & Sync unchanged version check + Topbar lastSyncMs feature', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  ctx.location = { protocol: 'http:' };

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
  assert.ok(Math.abs(AgyApp.state.agg.derived.cost.total - 3.0) < 1e-6);

  AgyApp.state.syncAvailable = true;
  metaFetches = 0;
  AgyApp.performSync({ full: false, silent: false });
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(metaFetches, 0, 'same-version unchanged must NOT fetch /api/meta');
  assert.equal(AgyApp.state.lastSyncMs, 67);
  assert.ok(AgyApp.dom.generatedAtBadge.textContent.includes('上次同步耗时 67ms'));

  activeServerVer = 'v2';
  metaFetches = 0;
  AgyApp.performSync({ full: false, silent: false });
  await new Promise((r) => setTimeout(r, 35));
  assert.equal(metaFetches, 1, 'unchanged: true with drifted data_version MUST reload /api/meta');
  assert.equal(AgyApp.state.dataVersion, 'v2');
  assert.equal(AgyApp.state.raw.models[0], 'Gemini 3.8 Flash (High)');
  assert.ok(Math.abs(AgyApp.state.agg.derived.cost.total - 0.75) < 1e-6);

  activeServerVer = 'v1';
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
  assert.equal(metaFetches, 1);
  assert.equal(AgyApp.state.dataVersion, 'v1');
});

test('Same-day minute advance uses overviewOnly, changed sync awaits refresh & retries 503, hidden tabs skipped', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  const { state } = AgyApp;
  const now = new Date(2026, 10, 30, 10, 15);
  ctx.Date = class extends Date {
    constructor(...args) { super(...(args.length ? args : [now.getTime()])); }
    static now() { return now.getTime(); }
  };
  ctx.location = { protocol: 'http:' };

  const meta = {
    ok: true, data_version: 'v1', generated_at: '2026-11-30T10:15:00+08:00', root: '', min_ts: 1795700000, max_ts: 1795900000,
    total_convs: 1, main_convs: 1, subagent_convs: 0, total_records: 5,
    models: [{ idx: 0, name: 'Gemini 4 Neon (XHigh)', total: 1000, requests: 5 }],
    workspaces: [{ name: 'ws', path: '', total: 1000, main_convs: 1, requests: 5 }]
  };
  const mkOv = (ver) => ({
    ok: true, data_version: ver, workspaces: [], sparklines: {},
    kpi: { total: 1000, input: 1000, cache_read: 0, output: 0, requests: 5, main_convs: 1, merged_subagents: 0, active_buckets: 1, active_hours: 1 },
    models_summary: [{ model_idx: 0, name: 'Gemini 4 Neon (XHigh)', requests: 5, input: 1000, cache_read: 0, output: 0, total: 1000 }],
    trend: { mode: 'today', labels: [], input: [], cache_read: [], output: [], cumulative: [] },
    heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), total: 0, max_val: 0 },
    speed: { valid_samples: 0, total_requests: 5, histogram: [0,0,0,0,0,0,0,0,0], trend: {} }
  });

  const calls = [];
  let releaseOverview = null;
  let metaAttempts = 0;
  let syncResp = { ok: true, unchanged: true, mode: 'incremental', data_version: 'v1', elapsed_ms: 10 };
  ctx.fetch = async (url) => {
    calls.push(url);
    if (url.startsWith('/api/sync')) return { ok: true, status: 200, json: async () => syncResp };
    if (url === '/api/meta') {
      metaAttempts += 1;
      if (metaAttempts === 1 && syncResp.data_version === 'v2') return { ok: false, status: 503, json: async () => ({ ok: false, error: 'locked' }) };
      return { ok: true, status: 200, json: async () => Object.assign({}, meta, { data_version: syncResp.data_version }) };
    }
    if (url.startsWith('/api/overview')) {
      if (releaseOverview) await new Promise((r) => { releaseOverview = r; });
      return { ok: true, status: 200, json: async () => mkOv(syncResp.data_version) };
    }
    if (url.startsWith('/api/conversations')) {
      return { ok: true, status: 200, json: async () => ({ ok: true, data_version: syncResp.data_version, page: 1, page_size: 20, total: 0, total_pages: 1, merged_subagents: 0, items: [] }) };
    }
    return { ok: false, status: 404, json: async () => ({}) };
  };

  let modelRenders = 0;
  const origModelRender = AgyApp.applyModelTableFilterSortAndRender;
  AgyApp.applyModelTableFilterSortAndRender = (opts) => { modelRenders += 1; return origModelRender(opts); };
  assert.equal(AgyApp.loadServerMeta(meta), true);
  await AgyApp.getLastServerRefreshPromise();
  assert.equal(modelRenders, 0);

  calls.length = 0;
  Object.assign(state, { syncAvailable: true, preset: 'today', startDate: '2026-11-30', endDate: '2026-11-30', lastRenderMinuteKey: '2026-11-30:10:14' });
  AgyApp.performSync('incremental');
  await new Promise((r) => setTimeout(r, 25));
  assert.ok(calls.some((u) => u.startsWith('/api/overview')));
  assert.equal(calls.some((u) => u.startsWith('/api/conversations')), false);

  calls.length = 0;
  ctx.__toasts.length = 0;
  metaAttempts = 0;
  syncResp = { ok: true, unchanged: false, mode: 'incremental', data_version: 'v2', elapsed_ms: 45 };
  releaseOverview = () => {};
  const origSetTimeout = ctx.setTimeout;
  ctx.setTimeout = (fn) => origSetTimeout(fn, 1);
  AgyApp.performSync('incremental');
  await new Promise((r) => origSetTimeout(r, 25));
  assert.equal(calls.includes('/api/data'), false);
  assert.equal(ctx.__toasts.length, 0);
  releaseOverview();
  releaseOverview = null;
  await new Promise((r) => origSetTimeout(r, 25));
  assert.ok(ctx.__toasts.some((m) => m.includes('增量同步完成')));

  let costCalls = 0;
  const origCost = AgyApp.computeCostFromModelArrays;
  AgyApp.computeCostFromModelArrays = (...args) => { costCalls += 1; return origCost(...args); };
  AgyApp.buildModelSummaryRows(state.agg, true);
  assert.equal(costCalls, 0);
  AgyApp.buildModelSummaryRows(state.agg);
  assert.equal(costCalls, 1);
});
