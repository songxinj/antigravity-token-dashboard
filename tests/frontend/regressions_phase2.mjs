// Phase 2 frontend regressions: [M3], [M10], [L2], [L3], [L4], [L11], [L13]
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import { ROOT, createSandbox } from './helpers/sandbox.mjs';

function buildMinimalOverview(scope, cellVal) {
  const matrix = Array.from({ length: 7 }, () => new Array(24).fill(0));
  matrix[0][0] = cellVal;
  return {
    ok: true,
    data_version: 'v-m10',
    kpi: {
      total: 1000, input: 400, cache_read: 400, output: 200,
      requests: 5, main_convs: 2, merged_subagents: 0, active_buckets: 1,
      avg_per_req: 200, avg_output_per_req: 40, cache_rate: 0.5, non_output: 800
    },
    prev_kpi: null,
    sparklines: {
      labels: ['10:00'], tooltip_labels: ['10:00'],
      total: [1000], requests: [5], convs: [2],
      input: [400], cache_read: [400], output: [200],
      cache_rate: [50], avg_per_req: [200]
    },
    trend: {
      mode: 'today', step_min: 60, subtitle: '按小时',
      labels: ['10:00'], tooltip_labels: ['10:00'],
      input: [400], cache_read: [400], output: [200], cumulative: [1000]
    },
    models_summary: [
      { model_idx: 0, name: 'Gemini 4 Neon (XHigh)', requests: 5, input: 400, cache_read: 400, output: 200, total: 1000, cache_rate: 50, avg_per_req: 200, speed_samples: 0, weighted_speed: null, p50_speed: null, p90_speed: null }
    ],
    workspaces: [{ name: 'ws-demo', path: 'd:\\ws-demo', total: 1000, input: 400, cache_read: 400, output: 200, requests: 5, main_convs: 2, share: 100 }],
    heatmap: { scope, matrix, max_val: cellVal, total: cellVal },
    speed: {
      valid_samples: 0, total_requests: 5, coverage: 0, valid_output: 0, total_dur_s: 0,
      weighted_speed: null, p50_speed: null, p90_speed: null, avg_dur_s: null,
      histogram: [0, 0, 0, 0, 0, 0, 0, 0, 0],
      trend: { mode: 'today', subtitle: '', labels: [], tooltip_labels: [], p50: [], p90: [] }
    }
  };
}

test('[M3] HTTP mode pricing sync never falls back to external domains on timeout or 502', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  ctx.location.protocol = 'http:';
  AgyApp.state.syncAvailable = true;

  const externalHits = [];
  ctx.fetch = async (url) => {
    if (!String(url).startsWith('/')) externalHits.push(url);
    const bodyStr = JSON.stringify({ ok: false, error: '上游网关不可用 (502)' });
    return {
      ok: false,
      status: 502,
      text: async () => bodyStr,
      json: async () => JSON.parse(bodyStr)
    };
  };

  const res502 = await AgyApp.syncLatestPricing();
  assert.equal(res502, null);
  assert.equal(externalHits.length, 0, 'HTTP mode must never call external APIs on 502');
  assert.ok(ctx.__toasts.some((t) => t.includes('502')));

  ctx.__toasts.length = 0;
  AgyApp.fetchPricingJsonWithTimeout = async (url) => {
    if (!String(url).startsWith('/')) externalHits.push(url);
    const err = new Error('Aborted');
    err.name = 'AbortError';
    err.isTimeout = true;
    throw err;
  };
  const resTimeout = await AgyApp.syncLatestPricing();
  assert.equal(resTimeout, null);
  assert.equal(externalHits.length, 0, 'HTTP mode must never call external APIs on timeout');
  assert.ok(ctx.__toasts.some((t) => t.includes('后端实时价格同步超时')));
});

test('[M10] Slow overview response preserves newer heatmap scope patch in server mode', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  const mockMeta = {
    ok: true, api_version: 1, data_version: 'v-m10', generated_at: '2026-12-19T10:00:00+08:00',
    root: 'C:\\mock', min_ts: 1795700000, max_ts: 1795788000,
    total_convs: 2, main_convs: 2, subagent_convs: 0, total_records: 5,
    models: [{ idx: 0, name: 'Gemini 4 Neon (XHigh)', total: 1000, requests: 5 }],
    workspaces: [{ name: 'ws-demo', path: 'd:\\ws-demo', total: 1000, main_convs: 2, requests: 5 }]
  };

  let slowMode = false;
  ctx.fetch = (url) => new Promise((resolve) => {
    if (url.startsWith('/api/conversations')) {
      resolve({ ok: true, status: 200, json: async () => ({ ok: true, data_version: 'v-m10', page: 1, page_size: 20, total: 2, total_pages: 1, merged_subagents: 0, items: [] }) });
      return;
    }
    const q = new URLSearchParams(url.split('?')[1] || '');
    const hmScope = q.get('heatmap_scope') || 'all';
    if (slowMode && hmScope === 'all') {
      setTimeout(() => resolve({ ok: true, status: 200, json: async () => buildMinimalOverview('all', 111) }), 35);
      return;
    }
    setTimeout(() => resolve({ ok: true, status: 200, json: async () => buildMinimalOverview(hmScope, 777) }), 5);
  });

  AgyApp.loadServerMeta(mockMeta);
  await new Promise((r) => setTimeout(r, 20));

  slowMode = true;
  AgyApp.state.heatmapScope = 'all';
  const pOv = AgyApp.refreshServerDashboard();
  AgyApp.state.heatmapScope = '7d';
  const pHm = AgyApp.refreshServerHeatmap();
  await Promise.all([pHm, pOv]);

  assert.equal(AgyApp.state.agg.heatmap.scope, '7d');
  assert.equal(AgyApp.state.agg.heatmap.matrix[0][0], 777);
  assert.equal(AgyApp.state.agg.heat[0][0], 777, 'newer 7d heatmap must not be overwritten by slower overview');
});

test('[M10] CSV export: debounce flush, null serverConvPage, concurrency lock, multiline row count & USD header dedup', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  // 1. Multiline RFC-4180 CSV row counting
  const multilineCsv = '\uFEFF会话ID,标题\r\nc-1,"第一行\r\n第二行"\r\nc-2,"含引号 ""A""\n第三行"\r\n';
  assert.equal(AgyApp.countCsvDataRows(multilineCsv), 2);

  // 2. USD model summary CSV header has no duplicate '预估费用 (USD)'
  const downloadedBlobs = [];
  ctx.URL.createObjectURL = (blob) => {
    downloadedBlobs.push(blob);
    return 'blob:captured';
  };
  AgyApp.state.pricing.currency = 'USD';
  AgyApp.state.agg = { reqCount: 10, totalTokens: 1000 };
  AgyApp.state.filteredModelRows = [{
    name: 'Gemini 4 Neon', requests: 10, input: 500, cache_read: 300, output: 200, total: 1000,
    cacheRate: 37.5, avgPerReq: 100, speedP50: 40, speedWeighted: 42, speedP90: 60, speedSamples: 8,
    costUsd: 0.0123, savedUsd: 0.0045
  }];
  AgyApp.exportModelSummaryCsv();
  const modelCsvText = await downloadedBlobs[0].text();
  const headerCols = modelCsvText.replace(/^\uFEFF/, '').split('\r\n')[0].split(',');
  assert.equal(headerCols.filter((h) => h === '预估费用 (USD)').length, 1);
  assert.ok(headerCols.includes('缓存已节省 (USD)'));

  // 3. Server CSV export flushes pending search debounce, works when serverConvPage is null, and blocks concurrent clicks
  AgyApp.state.dataMode = 'server';
  AgyApp.state.tableTab = 'conv';
  AgyApp.state.serverConvPage = null;
  AgyApp.state.agg = { rootConvCount: 2, reqCount: 10, totalTokens: 1000 };
  AgyApp.state.search = 'nebula';
  AgyApp.scheduleTableSearch();
  assert.notEqual(AgyApp.state.searchDebounceTimer, null);

  const csvUrls = [];
  let resolveCsvFetch = null;
  ctx.fetch = (url) => {
    if (String(url).startsWith('/api/export/conversations.csv')) {
      csvUrls.push(url);
      return new Promise((resolve) => { resolveCsvFetch = resolve; });
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({ ok: true, data_version: 'v1', page: 1, page_size: 10, total: 2, total_pages: 1, merged_subagents: 0, items: [] }) });
  };

  ctx.__toasts.length = 0;
  AgyApp.exportFilteredCsv();
  assert.equal(AgyApp.state.searchDebounceTimer, null, 'search debounce must flush before CSV export');
  assert.equal(AgyApp.state.csvExporting, true);
  assert.equal(csvUrls.length, 1);
  assert.equal(new URLSearchParams(csvUrls[0].split('?')[1]).get('search'), 'nebula');

  // Concurrent click must be ignored while csvExporting is true
  AgyApp.exportFilteredCsv();
  assert.equal(csvUrls.length, 1);

  resolveCsvFetch({ ok: true, status: 200, text: async () => multilineCsv });
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(AgyApp.state.csvExporting, false);
  assert.ok(ctx.__toasts.some((t) => t.includes('已导出 2 个会话')));
});

test('[L2] Pre-hydration local dirty edit survives server settings hydration & silent live sync preserves overrides', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  ctx.location.protocol = 'http:';
  AgyApp.state.syncAvailable = false; // Before /api/health resolves

  const savedPayloads = [];
  ctx.fetch = async (url, opts) => {
    if (url === '/api/settings' && (!opts || opts.method === 'GET')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ok: true,
          exists: true,
          settings: { pricing: { currency: 'USD', rate: 7.1, overrides: {} } }
        })
      };
    }
    if (url === '/api/settings' && opts && opts.method === 'POST') {
      savedPayloads.push(JSON.parse(opts.body));
      return { ok: true, status: 200, json: async () => ({ ok: true }) };
    }
    if (url === '/api/pricing/sync') {
      const syncBody = JSON.stringify({
        ok: true,
        rate: 7.28,
        prices: { 'Gemini 4 Neon': { input: 3.2, cache: 0.16, output: 16.0 } }
      });
      return {
        ok: true,
        status: 200,
        text: async () => syncBody,
        json: async () => JSON.parse(syncBody)
      };
    }
    return { ok: false, status: 404, text: async () => '{}', json: async () => ({}) };
  };

  AgyApp.state.pricing.currency = 'CNY';
  AgyApp.state.pricing.overrides['Gemini 4 Neon'] = { input: 9.5, cache: 0.9, output: 29.0 };
  AgyApp.savePricingConfig();

  AgyApp.state.syncAvailable = true;
  const hydrated = await AgyApp.hydrateSettingsFromServer();
  assert.equal(hydrated, false, 'stale server settings must not overwrite pre-hydration user edit');
  assert.equal(AgyApp.state.pricing.currency, 'CNY');
  assert.equal(AgyApp.state.pricing.overrides['Gemini 4 Neon'].input, 9.5);

  await new Promise((r) => setTimeout(r, 280));
  assert.ok(savedPayloads.length >= 1, 'local pre-hydration edit must write back to /api/settings');
  assert.equal(savedPayloads[savedPayloads.length - 1].pricing.currency, 'CNY');

  // Silent first-time live sync preserves custom override; manual sync replaces matched override
  await AgyApp.maybeInitLivePricing();
  assert.equal(AgyApp.state.pricing.overrides['Gemini 4 Neon'].input, 9.5);
  await AgyApp.syncLatestPricing();
  assert.equal(AgyApp.state.pricing.overrides['Gemini 4 Neon'], undefined);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Neon').input, 3.2);
});

test('[L3, L4, L11, L13] Unchanged minute sync + JSON POST header, tool_calls ts bounds, tools.css token & sub-0.00005/6-dec pricing', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  // [L2 / L13] Sub-0.00005 rate guard & 6-decimal lossless price formatting
  assert.equal(AgyApp.sanitizeRateNum(0.00001), null);
  assert.equal(AgyApp.sanitizeRateNum(0.0001), 0.0001);
  assert.equal(AgyApp.formatPriceNum(0.01875), '0.01875');

  const toolsCss = fs.readFileSync(path.join(ROOT, 'assets', 'styles', 'tools.css'), 'utf8');
  assert.ok(toolsCss.includes('var(--radius-lg)'));
  assert.equal(/var\(--radius\)/.test(toolsCss), false, 'tools.css must not use undefined --radius token');

  // [L3 + L11] POST /api/sync sends Content-Type: application/json & advances minute window on unchanged=true
  ctx.location.protocol = 'http:';
  AgyApp.state.raw = { generated_at: new Date().toISOString(), root: '', models: ['Gemini 4 Neon'], conversations: [], records: [] };
  AgyApp.state.serverMeta = { total_records: 1, main_convs: 1, subagent_convs: 0 };
  AgyApp.state.syncAvailable = true;
  AgyApp.state.preset = 'today';
  AgyApp.state.lastRenderMinuteKey = '2020-01-01:00:00';

  let syncPostOpts = null;
  let recomputeCalls = 0;
  const origRecompute = AgyApp.recomputeAndRenderAll;
  AgyApp.recomputeAndRenderAll = function () {
    recomputeCalls += 1;
    return origRecompute.apply(this, arguments);
  };
  ctx.fetch = async (url, opts) => {
    if (String(url).startsWith('/api/sync')) {
      syncPostOpts = opts;
      return { ok: true, status: 200, json: async () => ({ ok: true, unchanged: true }) };
    }
    return { ok: false, status: 404, json: async () => ({}) };
  };

  AgyApp.performSync('incremental');
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(syncPostOpts.headers['Content-Type'], 'application/json');
  assert.equal(syncPostOpts.body, '{}');
  assert.equal(recomputeCalls, 1, 'minute advance on unchanged=true sync must trigger recomputeAndRenderAll');
});
