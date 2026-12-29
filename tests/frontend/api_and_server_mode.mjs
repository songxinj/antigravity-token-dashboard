// ApiClient query serialization, AbortController channels, body parse timeouts, and server mode bootstrap
import test from 'node:test';
import assert from 'node:assert/strict';
import { createSandbox } from './helpers/sandbox.mjs';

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

  AgyApp.state.selectedModels = new Set();
  AgyApp.state.selectedWorkspaces = new Set();
  const urlNone = Api.buildOverviewUrl({ tzOffset: -480, nowTs: 1795788000 });
  const qNone = new URLSearchParams(urlNone.split('?')[1]);
  assert.equal(qNone.get('models'), 'none');
  assert.equal(qNone.get('workspaces_none'), '1');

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
  assert.equal(Api.mapSortKeyToApi('avgTtft'), 'ttft');

  const detailUrl = Api.buildConversationDetailUrl('conv/123', false, { tzOffset: -480, nowTs: 1795788000 });
  assert.ok(detailUrl.startsWith('/api/conversations/conv%2F123?'));
  assert.equal(new URLSearchParams(detailUrl.split('?')[1]).get('rollup'), '0');
  assert.equal(Api.buildExportConversationsCsvUrl, undefined, 'CSV export URL builder must be removed');
  assert.equal(Api.fetchExportCsv, undefined, 'CSV export fetcher must be removed');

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
  const ctx = createSandbox();
  const { AgyApp } = ctx;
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

  assert.ok(calledUrls.some((u) => u.startsWith('/api/overview')));
  assert.ok(calledUrls.some((u) => u.startsWith('/api/conversations?')));
  assert.ok(!calledUrls.some((u) => u.includes('/api/data')));
  assert.equal(AgyApp.state.agg.totalTokens, 6000000);
  assert.equal(AgyApp.state.agg.prev.label, '较昨日同期');
  assert.equal(AgyApp.state.serverConvPage.items.length, 1);
  assert.ok(Math.abs(AgyApp.state.agg.derived.cost.total - 18.09) < 1e-6);

  AgyApp.openDrawer(0, 'conv-root-1', 'Root Conv');
  await new Promise((r) => setTimeout(r, 25));
  assert.ok(calledUrls.some((u) => u.includes('/api/conversations/conv-root-1?') && u.includes('rollup=1')));
  assert.ok(AgyApp.dom.drawerCtxGrid.innerHTML.includes('刚完成压缩'));
  assert.equal(AgyApp.state.drawerItems.durs.length, 2);
  AgyApp.closeDrawer();

  AgyApp.switchTableTab('model');
  calledUrls.length = 0;
  await AgyApp.refreshServerDashboard();
  assert.ok(calledUrls.some((u) => u.startsWith('/api/overview')));
  assert.ok(!calledUrls.some((u) => u.startsWith('/api/conversations')), 'must NOT fetch /api/conversations while on model tab');
  assert.equal(AgyApp.state.convPageDirty, true);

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

  AgyApp.state.preset = 'today';
  AgyApp.state.startDate = '2026-11-27';
  AgyApp.state.endDate = '2026-11-27';
  const qTz = new URLSearchParams(Api.buildOverviewUrl({ tz: 'America/New_York', tzOffset: 300, nowTs: 1795788037 }).split('?')[1]);
  assert.equal(qTz.get('tz'), 'America/New_York');
  assert.equal(qTz.get('tz_offset'), '300');
  assert.equal(qTz.get('now_ts'), '1795788000');

  const qNoTz = new URLSearchParams(Api.buildOverviewUrl({ tz: '', tzOffset: -480, nowTs: 1795788037 }).split('?')[1]);
  assert.equal(qNoTz.has('tz'), false);

  for (const url of [
    Api.buildConversationsUrl({ tz: 'Asia/Shanghai', tzOffset: -480, nowTs: 1795788037 }),
    Api.buildConversationDetailUrl('conv-1', true, { tz: 'Asia/Shanghai', tzOffset: -480, nowTs: 1795788037 })
  ]) {
    const q = new URLSearchParams(url.split('?')[1]);
    assert.equal(q.has('now_ts'), false, `expected no now_ts on ${url}`);
    assert.equal(q.get('tz'), 'Asia/Shanghai');
  }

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
  await new Promise((r) => setTimeout(r, 5));
  assert.ok(typeof rejectJson1 === 'function');
  const p2 = Api.fetchOverview({ preset: 'all' });

  let err1 = null;
  try { await p1; } catch (e) { err1 = e; }
  assert.equal(Api.isAbortError(err1), true, 'res.json() AbortError must be marked isAborted: true');
  const res2 = await p2;
  assert.equal(res2.seq, 2);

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

test('Audit contracts: lightweight /api/heatmap adapter, CSV export removal & clipboard helper preservation', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  const Api = AgyApp.ApiClient;

  AgyApp.state.sortedModels = [{ idx: 0, name: 'M0', total: 100 }];
  AgyApp.state.workspaces = [{ name: 'ws', total: 100, convCount: 1 }];
  AgyApp.state.selectedModels = new Set([0]);
  AgyApp.state.selectedWorkspaces = new Set(['ws']);

  const hmUrl = Api.buildHeatmapUrl({ preset: 'today', heatmapScope: '7d', tzOffset: -480, nowTs: 1795788000 });
  assert.ok(hmUrl.startsWith('/api/heatmap?'), 'buildHeatmapUrl must target /api/heatmap');
  assert.equal(new URLSearchParams(hmUrl.split('?')[1]).get('heatmap_scope'), '7d');

  // adaptServerHeatmapResponse handles minimal /api/heatmap payload without kpi/trend
  const mat = Array.from({ length: 7 }, () => new Array(24).fill(0));
  mat[3][15] = 420;
  const hmPatch = AgyApp.adaptServerHeatmapResponse({
    ok: true,
    data_version: 'v1',
    heatmap: { scope: '30d', matrix: mat, active_days: 12, total: 420, max_val: 420 }
  });
  assert.equal(hmPatch.heatmap.scope, '30d');
  assert.equal(hmPatch.heatmap.activeDays, 12);
  assert.equal(hmPatch.heat[3][15], 420);

  // CSV export APIs removed while clipboard helper copyText remains intact
  assert.equal(AgyApp.exportFilteredCsv, undefined);
  assert.equal(AgyApp.exportModelSummaryCsv, undefined);
  assert.equal(AgyApp.exportToolSummaryCsv, undefined);
  assert.equal(Object.prototype.hasOwnProperty.call(AgyApp.state, 'csvExporting'), false);
  assert.equal(typeof AgyApp.copyText, 'function');
  let copiedVal = '';
  ctx.navigator = { clipboard: { writeText: async (v) => { copiedVal = v; } } };
  const fakeCopyBtn = ctx.__noopEl('button');
  AgyApp.copyText('conv-copy-1', fakeCopyBtn);
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(copiedVal, 'conv-copy-1');
  assert.equal(fakeCopyBtn.textContent, '已复制 ✓');
});
