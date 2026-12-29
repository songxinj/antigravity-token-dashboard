// Sync in-flight races, offline JSON auto-sync pause, and server overview adapter tests
import test from 'node:test';
import assert from 'node:assert/strict';
import { createSandbox } from './helpers/sandbox.mjs';

test('Sync Races (P0/P1): live filterSnapshot preserved, closed drawer NEVER resurrected, cross-tab broadcast syncs version', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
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
  await new Promise((r) => setTimeout(r, 15));
  AgyApp.state.syncAvailable = true;
  AgyApp.state.preset = 'today';
  AgyApp.state.search = 'before-sync';
  AgyApp.state.drawer = { convId: 'conv-1', rootId: 'conv-1', rollup: true, detail: null, loading: false, error: '' };
  AgyApp.syncOverlayScrollLock();
  assert.equal(AgyApp.state.overlayLocked, true);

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

  assert.equal(AgyApp.state.preset, '7d');
  assert.equal(AgyApp.state.search, 'during-sync');
  assert.equal(AgyApp.state.drawer, null);
  assert.equal(AgyApp.state.overlayLocked, false);

  const bcast = JSON.parse(ctx.localStorage.getItem(AgyApp.SYNC_BROADCAST_STORAGE_KEY) || '{}');
  assert.equal(bcast.ver, 'v2');
  assert.ok(bcast.at > 0);
});

test('Server Adapter (P1): activeHours, 0.5% cache_rate (no 100x bug), server heatmap insights & drawer/overview race', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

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

  assert.equal(agg.activeHours, 6);
  assert.deepEqual(Array.from(agg.derived.spark.rate), [0.5, 80.2]);
  assert.ok(agg.derived.heatInsights);
  assert.equal(agg.derived.heatInsights.peakHr, '14:00');
  assert.equal(agg.derived.heatInsights.peakHrVal, 6000);
  assert.equal(agg.derived.heatInsights.maxCellWd, '周三');
  assert.equal(agg.derived.heatInsights.maxCellHr, '16:00');
  assert.equal(agg.derived.heatInsights.maxCellVal, 4000);
  assert.equal(agg.derived.heatInsights.domName, '下午');

  AgyApp.state.dataMode = 'server';
  AgyApp.state.dataVersion = 'v1';
  AgyApp.state.tableTab = 'model';
  AgyApp.state.raw = { models: ['M0'], generated_at: '', root: '' };
  AgyApp.state.agg = { totalTokens: 10000000, derived: {} };
  AgyApp.state.drawer = { convId: 'conv-1', rootId: 'conv-1', rollup: true, detail: null, loading: false, error: '' };

  const drawerRenderTotals = [];
  const origRenderDrawer = AgyApp.renderDrawerContent;
  AgyApp.renderDrawerContent = () => {
    drawerRenderTotals.push(AgyApp.state.agg ? AgyApp.state.agg.totalTokens : null);
  };
  AgyApp.refreshServerDrawer = async () => {
    await new Promise((r) => setTimeout(r, 5));
    AgyApp.state.drawer.loading = false;
    AgyApp.state.drawer.detail = { ok: true, stats: { total: 500000 } };
    AgyApp.renderDrawerContent();
  };
  ctx.fetch = async (url) => {
    if (url.startsWith('/api/overview')) {
      await new Promise((r) => setTimeout(r, 25));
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

test('Audit P1/P2 fixes: version-guard loop break & loading reset, heatmap patch on overview error, multi-day unchanged skip, hidden-tab defer & malformed payload guards', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;
  ctx.location = { protocol: 'http:' };

  const baseMeta = {
    ok: true, data_version: 'v1', generated_at: '2026-11-30T10:00:00+08:00', root: '',
    min_ts: 1795700000, max_ts: 1795900000, total_convs: 1, main_convs: 1, subagent_convs: 0, total_records: 5,
    models: [null, { idx: 1.5, name: 'FloatIdx', total: 10 }, { idx: 0, name: 'M0', total: 100, requests: 5 }],
    workspaces: [null, { name: 'ws', path: '', total: 100, main_convs: 1, requests: 5 }]
  };

  // 1. Malformed meta/overview elements must not throw RangeError/TypeError
  let metaCalls = 0;
  let overviewCalls = 0;
  ctx.fetch = async (url) => {
    if (url === '/api/meta') {
      metaCalls += 1;
      return { ok: true, status: 200, json: async () => baseMeta };
    }
    if (url.startsWith('/api/overview')) {
      overviewCalls += 1;
      return {
        ok: true, status: 200, json: async () => ({
          ok: true, data_version: 'v2-stale-meta',
          kpi: { total: 100, input: 100, cache_read: 0, output: 0, requests: 1, main_convs: 1, merged_subagents: 0, active_buckets: 1 },
          models_summary: [null, { model_idx: 0, total: 100, requests: 1, input: 100, cache_read: 0, output: 0 }],
          workspaces: [null, { name: 'ws', total: 100, requests: 1, main_convs: 1 }],
          heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), bands: [null, { name: '上午', range: '6-12', total: 100, is_dominant: true }], peak_hour: 9 },
          tools: { total_calls: 1, items: [null, { name: 'read_file', calls: 1, ok_calls: 1, total_dur_s: 0.2, total_tokens: 10 }] },
          speed: { valid_samples: 0, total_requests: 1, weighted_speed: '', p50_speed: 'bad', p90_speed: null, avg_dur_s: '', histogram: [0,0,0,0,0,0,0,0,0], trend: {} },
          sparklines: {}, trend: {}
        })
      };
    }
    return { ok: true, status: 200, json: async () => ({ ok: true, data_version: 'v1', page: 1, page_size: 10, total: 0, total_pages: 1, items: [] }) };
  };

  assert.equal(AgyApp.loadServerMeta(baseMeta), true);
  assert.equal(AgyApp.state.raw.models.length, 1);
  assert.equal(AgyApp.state.sortedModels.length, 1);
  assert.equal(AgyApp.state.workspaces.length, 1);
  await new Promise((r) => setTimeout(r, 40));
  // P1-15: /api/meta returned unchanged v1 while /api/overview returned v2-stale-meta -> guard MUST break infinite loop after 1 meta fetch!
  assert.equal(metaCalls, 1, 'version drift guard must NOT reset when /api/meta still returns old version');
  assert.ok(overviewCalls <= 2, 'overview must not enter infinite reload storm');

  // P1-15b: failed meta ({ ok: false }) during drift must clear convLoading & drawerLoading
  AgyApp.resetVersionDriftGuard();
  AgyApp.state.convLoading = true;
  AgyApp.state.drawerLoading = true;
  ctx.fetch = async (url) => (url === '/api/meta' ? { ok: true, status: 200, json: async () => ({ ok: false }) } : { ok: true, status: 200, json: async () => ({ ok: true }) });
  const driftRes = await AgyApp.handleDataVersionDrift('v3');
  assert.equal(driftRes, false);
  assert.equal(AgyApp.state.convLoading, false);
  assert.equal(AgyApp.state.drawerLoading, false);

  // P2: overview reject must still apply newer same-gen latestHeatmapPatch
  AgyApp.state.dataVersion = 'v1';
  AgyApp.state.heatmapScope = 'all';
  AgyApp.state.agg = {
    heat: Array.from({ length: 7 }, () => new Array(24).fill(0)),
    heatmap: { scope: 'all', matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), reqMatrix: Array.from({ length: 7 }, () => new Array(24).fill(0)) },
    derived: {}
  };
  let hmRendered = 0;
  AgyApp.renderHeatmapCard = () => { hmRendered += 1; };
  ctx.fetch = (url) => new Promise((resolve) => {
    if (url.startsWith('/api/heatmap')) {
      const m = Array.from({ length: 7 }, () => new Array(24).fill(0));
      m[1][10] = 999;
      setTimeout(() => resolve({ ok: true, status: 200, json: async () => ({ ok: true, data_version: 'v1', heatmap: { scope: '7d', matrix: m, total: 999, max_val: 999 } }) }), 5);
      return;
    }
    if (url.startsWith('/api/overview')) {
      setTimeout(() => resolve({ ok: false, status: 500, json: async () => ({ error: 'boom' }) }), 25);
      return;
    }
    resolve({ ok: true, status: 200, json: async () => ({ ok: true, data_version: 'v1', page: 1, page_size: 10, total: 0, total_pages: 1, items: [] }) });
  });
  const pOvFail = AgyApp.refreshServerDashboard();
  AgyApp.state.heatmapScope = '7d';
  const pHmOk = AgyApp.refreshServerHeatmap();
  await Promise.all([pHmOk, pOvFail]);
  assert.equal(AgyApp.state.agg.heatmap.scope, '7d');
  assert.equal(AgyApp.state.agg.heat[1][10], 999);
  assert.equal(hmRendered, 1);

  // P2: unchanged sync on 7d preset skips same-day minuteAdvanced overview reload
  const now = new Date(2026, 10, 30, 10, 15);
  ctx.Date = class extends Date {
    constructor(...args) { super(...(args.length ? args : [now.getTime()])); }
    static now() { return now.getTime(); }
  };
  AgyApp.state.syncAvailable = true;
  AgyApp.state.preset = '7d';
  const r7 = AgyApp.computePresetRange('7d', now);
  AgyApp.state.startDate = r7.startDate;
  AgyApp.state.endDate = r7.endDate;
  AgyApp.state.lastRenderMinuteKey = '2026-11-30:10:14';
  let multiDayRenders = 0;
  AgyApp.recomputeAndRenderAll = () => { multiDayRenders += 1; };
  ctx.fetch = async () => ({ ok: true, status: 200, json: async () => ({ ok: true, unchanged: true, data_version: 'v1' }) });
  AgyApp.performSync('incremental');
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(multiDayRenders, 0, '7d unchanged sync must not refetch overview on same-day minute tick');

  // P2: hidden tab defers cross-tab storage broadcast version drift until visibilitychange
  let storageHandler = null;
  ctx.addEventListener = (evt, fn) => { if (evt === 'storage') storageHandler = fn; };
  AgyApp.bindCrossTabSyncListener();
  let deferredDrifts = [];
  AgyApp.handleDataVersionDrift = (v) => { deferredDrifts.push(v); return Promise.resolve(true); };
  ctx.document.hidden = true;
  AgyApp.state.dataVersion = 'v1';
  AgyApp.state.autoSyncSec = 0;
  storageHandler({ key: AgyApp.SYNC_BROADCAST_STORAGE_KEY, newValue: JSON.stringify({ at: Date.now(), ver: 'v9' }) });
  assert.deepEqual(deferredDrifts, [], 'hidden tab must not immediately reload on cross-tab broadcast');
  ctx.document.hidden = false;
  AgyApp.handleAutoSyncVisibilityChange();
  assert.deepEqual(deferredDrifts, ['v9'], 'deferred version drift must flush when tab becomes visible');

  // P2: autoSyncMutationSeq increments on user choice
  const seq0 = AgyApp.getAutoSyncMutationSeq();
  AgyApp.applyAutoSyncChoice(0);
  assert.equal(AgyApp.getAutoSyncMutationSeq(), seq0 + 1);
});

test('Quota Client (#37): independent channel, polling, countdown tick, expired auto-refresh, sync linkage & popover', async () => {
  const ctx = createSandbox(['assets/app/quota-client.js']);
  const { AgyApp } = ctx;
  const scheduled = [];
  const origSetTimeout = ctx.setTimeout;
  ctx.setTimeout = (fn, ms) => {
    if (ms === 600 || ms === 1000 || ms === 1500 || ms === 60000) {
      const id = scheduled.length + 1;
      scheduled.push({ id, fn, ms, cleared: false });
      return id;
    }
    return origSetTimeout(fn, ms);
  };
  const origClearTimeout = ctx.clearTimeout;
  ctx.clearTimeout = (id) => {
    const found = scheduled.find((s) => s.id === id);
    if (found) { found.cleared = true; return; }
    origClearTimeout(id);
  };

  // 1. Verify all 8 quota DOM IDs are cached on App.dom
  for (const id of ['quotaStrip', 'quotaStatusNote', 'quotaSummaryPills', 'quotaUpdatedAt', 'quotaCollapseBtn', 'quotaBody', 'quotaGroups']) {
    assert.ok(AgyApp.dom[id], `missing DOM cache for #${id}`);
  }

  // 2. Independent quota channel is NOT aborted by abortAll() and does NOT trigger data_version drift
  let quotaAborted = false;
  let driftCalls = 0;
  AgyApp.handleDataVersionDrift = () => { driftCalls += 1; };
  AgyApp.state.dataVersion = 'v1';
  let resolveSlowQuota = null;
  ctx.fetch = (url, opts) => {
    if (url === '/api/quota') {
      if (opts && opts.signal) opts.signal.addEventListener('abort', () => { quotaAborted = true; });
      return new Promise((res) => { resolveSlowQuota = res; });
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({ ok: true }) });
  };
  const qP = AgyApp.ApiClient.fetchQuota();
  AgyApp.ApiClient.abortAll();
  assert.equal(quotaAborted, false, 'abortAll() must NOT abort independent quota channel');
  resolveSlowQuota({ ok: true, status: 200, json: async () => ({ ok: true, data_version: 'v999', available: true, refreshing: false, groups: [] }) });
  await qP;
  assert.equal(driftCalls, 0, 'quota channel must not trigger SQLite data_version drift');

  // 3. initQuota polling when refreshing=true, pausing on document.hidden & resuming on visibilitychange
  let renderCount = 0;
  AgyApp.renderQuotaStrip = () => { renderCount += 1; };
  let quotaGetCount = 0;
  let refreshPosts = [];
  ctx.fetch = async (url, opts) => {
    if (url === '/api/quota') {
      quotaGetCount += 1;
      const stillRefreshing = quotaGetCount === 1;
      return {
        ok: true, status: 200,
        json: async () => ({
          ok: true, available: true, status: stillRefreshing ? 'loading' : 'ready',
          refreshing: stillRefreshing, stale: false, fetched_at: Math.floor(Date.now() / 1000),
          groups: [{
            name: 'Gemini Models',
            buckets: [{ id: 'g-5h', name: '5h', window: '5h', remaining_fraction: 0.5, reset_time: new Date(Date.now() + 3600000).toISOString() }]
          }]
        })
      };
    }
    if (url === '/api/quota/refresh') {
      refreshPosts.push(JSON.parse(opts.body));
      return {
        ok: true, status: 200,
        json: async () => ({
          ok: true, available: true, status: 'ready', refreshing: false, stale: false,
          fetched_at: Math.floor(Date.now() / 1000), groups: AgyApp.state.quota ? AgyApp.state.quota.groups : []
        })
      };
    }
    if (url.startsWith('/api/sync')) {
      return { ok: true, status: 200, json: async () => ({ ok: true, unchanged: true, mode: 'incremental', data_version: 'v1' }) };
    }
    if (url === '/api/settings' && (!opts || opts.method === 'GET')) {
      return { ok: true, status: 200, json: async () => ({ ok: true, exists: true, settings: { ui: { quotaCollapsed: true } } }) };
    }
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  };

  await AgyApp.initQuota();
  assert.equal(quotaGetCount, 1);
  assert.equal(AgyApp.state.quotaLoading, true);
  assert.ok(scheduled.some((s) => s.ms === 600 && !s.cleared), 'refreshing=true must schedule stepped 600ms initial poll');

  // Hide document -> pauses active poll; show -> resumes poll
  ctx.document.hidden = true;
  AgyApp.handleQuotaVisibilityChange();
  assert.equal(scheduled.filter((s) => s.ms === 600 && !s.cleared).length, 0, 'hidden document must pause polling');
  ctx.document.hidden = false;
  AgyApp.handleQuotaVisibilityChange();
  const resumedPoll = scheduled.find((s) => s.ms === 600 && !s.cleared);
  assert.ok(resumedPoll, 'becoming visible must resume paused polling');
  resumedPoll.fn();
  await new Promise((r) => origSetTimeout(r, 15));
  assert.equal(quotaGetCount, 2);
  assert.equal(AgyApp.state.quotaLoading, false);

  // 4. Countdown tick (future reset_time -> pure local re-render; expired >3s -> single silent refresh with dedupe)
  const rendersBeforeTick = renderCount;
  AgyApp.handleQuotaTick();
  assert.equal(renderCount, rendersBeforeTick + 1);
  assert.equal(refreshPosts.length, 0, 'non-expired reset_time must not call backend');

  AgyApp.state.quota.groups[0].buckets[0].reset_time = new Date(Date.now() - 5000).toISOString();
  ctx.document.hidden = true;
  AgyApp.handleQuotaTick();
  assert.equal(refreshPosts.length, 0, 'hidden tab must not auto-refresh expired bucket');

  ctx.document.hidden = false;
  AgyApp.handleQuotaTick();
  await new Promise((r) => origSetTimeout(r, 15));
  assert.equal(refreshPosts.length, 1);
  assert.deepEqual(refreshPosts[0], { async: true, force: false });

  AgyApp.handleQuotaTick();
  await new Promise((r) => origSetTimeout(r, 15));
  assert.equal(refreshPosts.length, 1, 'duplicate tick for same expired bucket within cooldown must be deduped');

  // 5. Follow-sync auto-refresh in sync.js (non-blocking)
  AgyApp.state.raw = { generated_at: new Date().toISOString(), root: '', models: ['M0'], conversations: [], records: [] };
  AgyApp.state.serverMeta = { total_records: 1, main_convs: 1, subagent_convs: 0 };
  AgyApp.state.syncAvailable = true;
  AgyApp.state.preset = 'today';
  const todayStr = AgyApp.toLocalDateStr(new Date());
  AgyApp.state.startDate = todayStr;
  AgyApp.state.endDate = todayStr;
  refreshPosts.length = 0;
  AgyApp.performSync({ full: false, silent: true });
  await new Promise((r) => origSetTimeout(r, 25));
  assert.equal(refreshPosts.length, 1, 'sync completion must trigger background quota refresh');
  assert.deepEqual(refreshPosts[0], { async: true, force: false });

  // 6. Legacy settings must not open the transient topbar popover.
  await AgyApp.hydrateSettingsFromServer();
  assert.equal(AgyApp.state.quotaPopoverOpen, false);
  AgyApp.toggleQuotaPopover();
  assert.equal(AgyApp.state.quotaPopoverOpen, true);
  AgyApp.setQuotaPopoverOpen(true);
  assert.equal(AgyApp.state.quotaPopoverOpen, true);
  AgyApp.toggleQuotaPopover();
  assert.equal(AgyApp.state.quotaPopoverOpen, false);

  AgyApp.stopQuotaTimers();
});

test('Quota audit fixes: forced refresh cancels poll timer, closeAllPopovers/Escape coordination & hidden tick skip', async () => {
  const ctx = createSandbox(['assets/app/quota-client.js']);
  const { AgyApp } = ctx;
  const scheduledTimers = new Map();
  let nextTimerId = 1;
  ctx.setTimeout = (fn, ms) => {
    const id = nextTimerId++;
    scheduledTimers.set(id, { fn, ms });
    return id;
  };
  ctx.clearTimeout = (id) => { scheduledTimers.delete(id); };

  const docListeners = new Map();
  const origDocAdd = ctx.document.addEventListener;
  ctx.document.addEventListener = (type, fn, opts) => {
    if (!docListeners.has(type)) docListeners.set(type, []);
    docListeners.get(type).push(fn);
    if (typeof origDocAdd === 'function') origDocAdd.call(ctx.document, type, fn, opts);
  };
  const dispatchDoc = (type, evt) => {
    for (const fn of docListeners.get(type) || []) fn(evt);
  };

  const renderCalls = [];
  AgyApp.renderQuotaStrip = (payload, opts) => { renderCalls.push({ payload, opts }); };

  let getCount = 0;
  let forceAborted = false;
  let resolveForcePost = null;
  ctx.fetch = async (url, opts) => {
    if (url === '/api/quota') {
      getCount += 1;
      return {
        ok: true, status: 200,
        json: async () => ({
          ok: true, available: true, status: 'ok', refreshing: true,
          fetched_at: Math.floor(Date.now() / 1000), groups: []
        })
      };
    }
    if (url === '/api/quota/refresh') {
      if (opts && opts.signal) opts.signal.addEventListener('abort', () => { forceAborted = true; });
      return new Promise((res) => { resolveForcePost = res; });
    }
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  };

  // 1. P1: initQuota schedules stepped 600ms poll timer; forced refresh must cancel it so poll cannot abort POST
  await AgyApp.initQuota();
  assert.equal(getCount, 1);
  const pollTimersBefore = [...scheduledTimers.values()].filter((t) => t.ms === 600);
  assert.equal(pollTimersBefore.length, 1, 'refreshing snapshot should arm stepped 600ms poll timer');

  const forcePromise = AgyApp.triggerQuotaRefresh({ force: true, silent: true });
  const pollTimersAfter = [...scheduledTimers.values()].filter((t) => t.ms === 600);
  assert.equal(pollTimersAfter.length, 0, 'forced refresh must clear pending pollTimer before dispatching POST');
  assert.equal(forceAborted, false);

  resolveForcePost({
    ok: true, status: 200,
    json: async () => ({
      ok: true, available: true, status: 'ok', refreshing: false,
      fetched_at: Math.floor(Date.now() / 1000), groups: []
    })
  });
  await forcePromise;
  assert.equal(forceAborted, false, 'forced POST /api/quota/refresh must complete without being aborted by poll');

  // 2. P2: closeAllPopovers closes quota popover, and Escape does not close quota or steal focus while modal/drawer is open
  AgyApp.setQuotaPopoverOpen(true);
  assert.equal(AgyApp.state.quotaPopoverOpen, true);
  AgyApp.closeAllPopovers('model');
  assert.equal(AgyApp.state.quotaPopoverOpen, false, 'closeAllPopovers(model) must close quota popover');

  let collapseFocused = false;
  AgyApp.dom.quotaCollapseBtn.focus = () => { collapseFocused = true; };
  AgyApp.setQuotaPopoverOpen(true);
  AgyApp.state.pricingModalOpen = true;
  dispatchDoc('keydown', { key: 'Escape', defaultPrevented: false });
  assert.equal(AgyApp.state.quotaPopoverOpen, true, 'Escape while modal open must not close quota popover');
  assert.equal(collapseFocused, false, 'Escape while modal open must not steal focus to quotaCollapseBtn');

  AgyApp.state.pricingModalOpen = false;
  dispatchDoc('keydown', { key: 'Escape', defaultPrevented: true });
  assert.equal(AgyApp.state.quotaPopoverOpen, true, 'already-handled Escape (defaultPrevented) must not double-close quota');

  dispatchDoc('keydown', { key: 'Escape', defaultPrevented: false });
  assert.equal(AgyApp.state.quotaPopoverOpen, false);
  assert.equal(collapseFocused, true);

  // 3. P3: handleQuotaTick skips DOM writes completely when document.hidden, and passes skipGroupsWhenClosed when visible
  renderCalls.length = 0;
  ctx.document.hidden = true;
  AgyApp.handleQuotaTick();
  assert.equal(renderCalls.length, 0, 'hidden tab tick must not rewrite quota DOM');

  ctx.document.hidden = false;
  AgyApp.handleQuotaTick();
  assert.equal(renderCalls.length, 1);
  assert.equal(renderCalls[0].opts && renderCalls[0].opts.skipGroupsWhenClosed, true);

  AgyApp.stopQuotaTimers();
});

test('Overlay Escape & Popover coordination (app.js + quota-client.js): drawer/modal never double-closes quota or steals focus', async () => {
  const bootCtx = createSandbox([]);
  const bootDocListeners = new Map();
  bootCtx.document.readyState = 'loading';
  bootCtx.document.addEventListener = (type, fn) => {
    if (!bootDocListeners.has(type)) bootDocListeners.set(type, []);
    bootDocListeners.get(type).push(fn);
  };
  bootCtx.fetch = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ ok: true, available: true, status: 'ok', refreshing: false, fetched_at: Math.floor(Date.now() / 1000), groups: [] })
  });
  bootCtx.AgyApp.tryBootstrapInitialData = () => {};
  bootCtx.AgyApp.probeSyncHealth = () => Promise.resolve(false);
  bootCtx.AgyApp.renderQuotaStrip = () => {};
  bootCtx.AgyApp.renderModelOptions = () => {};

  const fs = await import('node:fs');
  const path = await import('node:path');
  const vm = await import('node:vm');
  const { ROOT } = await import('./helpers/sandbox.mjs');
  vm.runInContext(fs.readFileSync(path.join(ROOT, 'assets/app.js'), 'utf8'), bootCtx, { filename: 'assets/app.js' });
  for (const fn of bootDocListeners.get('DOMContentLoaded') || []) fn();
  await new Promise((r) => setTimeout(r, 10));

  const App = bootCtx.AgyApp;
  const keyListeners = bootDocListeners.get('keydown') || [];
  assert.ok(keyListeners.length >= 2, 'both handleOverlayKeydown and handleQuotaKeydown must be registered');

  const sendEscape = () => {
    const evt = {
      key: 'Escape',
      defaultPrevented: false,
      preventDefault() { this.defaultPrevented = true; }
    };
    for (const fn of keyListeners) fn(evt);
    return evt;
  };

  let quotaFocusCount = 0;
  let pricingClosed = 0;
  let syncGuideClosed = 0;
  let drawerClosed = 0;
  App.dom.quotaCollapseBtn.focus = () => { quotaFocusCount += 1; };
  App.closePricingModal = () => { pricingClosed += 1; App.state.pricingModalOpen = false; };
  App.closeSyncGuideModal = () => { syncGuideClosed += 1; App.state.syncGuideOpen = false; };
  App.closeDrawer = () => { drawerClosed += 1; App.state.drawer = null; };

  // 1. Pricing modal + quota popover: Escape closes pricing modal only, leaves quota open and does not steal focus
  App.state.quotaPopoverOpen = true;
  App.state.pricingModalOpen = true;
  sendEscape();
  assert.equal(pricingClosed, 1);
  assert.equal(App.state.quotaPopoverOpen, true);
  assert.equal(quotaFocusCount, 0);

  // 2. Sync guide modal + quota popover: Escape closes sync guide only
  App.state.syncGuideOpen = true;
  sendEscape();
  assert.equal(syncGuideClosed, 1);
  assert.equal(App.state.quotaPopoverOpen, true);
  assert.equal(quotaFocusCount, 0);

  // 3. Detail drawer + quota popover: Escape closes drawer first, must NOT close quota or steal focus to topbar
  App.state.drawer = { convId: 'c1', rootId: 'c1' };
  sendEscape();
  assert.equal(drawerClosed, 1);
  assert.equal(App.state.quotaPopoverOpen, true);
  assert.equal(quotaFocusCount, 0);

  // 4. Quota popover alone: Escape closes it once and focuses quotaCollapseBtn exactly once
  sendEscape();
  assert.equal(App.state.quotaPopoverOpen, false);
  assert.equal(quotaFocusCount, 1);

  // 5. Mutual exclusion between filter popovers and quota popover
  App.setQuotaPopoverOpen(true);
  assert.equal(App.state.quotaPopoverOpen, true);
  App.openPopover('model');
  assert.equal(App.state.activePopover, 'model');
  assert.equal(App.state.quotaPopoverOpen, false, 'openPopover(model) must close quota popover');
  App.setQuotaPopoverOpen(true);
  assert.equal(App.state.quotaPopoverOpen, true);
  assert.equal(App.dom.modelFilterMenu.hidden, true, 'opening quota popover must close filter popover');

  App.stopQuotaTimers();
});

test('Quota latency wins (#20): parallel sync trigger, stepped 600/1000/1500ms poll cadence & stale-on-boot warmup', async () => {
  const ctx = createSandbox(['assets/app/quota-client.js']);
  const { AgyApp } = ctx;
  const scheduled = [];
  const origSetTimeout = ctx.setTimeout;
  ctx.setTimeout = (fn, ms) => {
    if (ms === 600 || ms === 1000 || ms === 1500 || ms === 60000) {
      const id = scheduled.length + 1;
      scheduled.push({ id, fn, ms, cleared: false });
      return id;
    }
    return origSetTimeout(fn, ms);
  };
  ctx.clearTimeout = (id) => {
    const f = scheduled.find((s) => s.id === id);
    if (f) f.cleared = true;
  };
  AgyApp.renderQuotaStrip = () => {};

  // 1. Stale cached quota on initQuota immediately triggers silent background warmup
  const refreshBodies = [];
  ctx.fetch = async (url, opts) => {
    if (url === '/api/quota') {
      return {
        ok: true, status: 200,
        json: async () => ({
          ok: true, available: true, status: 'ok', refreshing: false, stale: true,
          fetched_at: Math.floor(Date.now() / 1000) - 300, groups: []
        })
      };
    }
    if (url === '/api/quota/refresh') {
      refreshBodies.push(JSON.parse(opts.body));
      return {
        ok: true, status: 200,
        json: async () => ({
          ok: true, available: true, status: 'loading', refreshing: true, stale: true,
          fetched_at: Math.floor(Date.now() / 1000) - 300, groups: []
        })
      };
    }
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  };

  await AgyApp.initQuota();
  await new Promise((r) => origSetTimeout(r, 10));
  assert.equal(refreshBodies.length, 1, 'stale cached snapshot on boot must trigger silent warmup');
  assert.deepEqual(refreshBodies[0], { async: true, force: false });

  // 2. Stepped poll cadence: first 5 polls at 600ms, next 10 at 1000ms, then 1500ms
  ctx.fetch = async (url) => {
    if (url === '/api/quota') {
      return {
        ok: true, status: 200,
        json: async () => ({ ok: true, available: true, status: 'loading', refreshing: true, fetched_at: 0, groups: [] })
      };
    }
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  };
  const delaysSeen = [];
  for (let i = 0; i < 16; i++) {
    const active = scheduled.filter((s) => !s.cleared && s.ms < 60000);
    assert.equal(active.length, 1);
    delaysSeen.push(active[0].ms);
    active[0].cleared = true;
    active[0].fn();
    await new Promise((r) => origSetTimeout(r, 5));
  }
  assert.deepEqual(delaysSeen.slice(0, 5), [600, 600, 600, 600, 600]);
  assert.deepEqual(delaysSeen.slice(5, 15), new Array(10).fill(1000));
  assert.equal(delaysSeen[15], 1500);
  AgyApp.stopQuotaTimers();

  // 3. executeOnlineSync triggers quota refresh immediately in parallel BEFORE /api/sync resolves
  AgyApp.state.quotaLoading = false;
  AgyApp.state.syncAvailable = true;
  AgyApp.state.raw = { generated_at: new Date().toISOString(), root: '', models: ['M0'], conversations: [], records: [] };
  AgyApp.state.serverMeta = { total_records: 1, main_convs: 1, subagent_convs: 0 };
  let resolveSync = null;
  const parallelRefreshCalls = [];
  ctx.fetch = (url, opts) => {
    if (String(url).startsWith('/api/sync')) {
      return new Promise((res) => { resolveSync = res; });
    }
    if (url === '/api/quota/refresh') {
      parallelRefreshCalls.push(JSON.parse(opts.body));
      return Promise.resolve({
        ok: true, status: 200,
        json: async () => ({ ok: true, available: true, status: 'ok', refreshing: false, fetched_at: Math.floor(Date.now() / 1000), groups: [] })
      });
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({ ok: true }) });
  };
  AgyApp.performSync({ full: false, silent: false });
  assert.equal(parallelRefreshCalls.length, 1, 'quota refresh must fire in parallel when /api/sync starts');
  assert.deepEqual(parallelRefreshCalls[0], { async: true, force: true });
  resolveSync({ ok: true, status: 200, json: async () => ({ ok: true, unchanged: true, data_version: '' }) });
  await new Promise((r) => origSetTimeout(r, 15));
  assert.equal(parallelRefreshCalls.length, 1, 'must not duplicate quota refresh after sync completes');
  AgyApp.stopQuotaTimers();
});

test('Pricing sync (#61): loadServerMeta & performSync never auto-trigger /api/pricing/sync in parallel; manual sync still works', async () => {
  const ctx = createSandbox(['assets/app/quota-client.js']);
  const { AgyApp } = ctx;
  const pricingSyncCalls = [];
  const quotaRefreshCalls = [];
  ctx.fetch = async (url, opts) => {
    if (url === '/api/pricing/sync') {
      pricingSyncCalls.push(JSON.parse(opts.body));
      return {
        ok: true, status: 200,
        text: async () => JSON.stringify({
          ok: true, synced_at: new Date().toISOString(), rate: 6.8,
          prices: { 'BrandNew Unlisted Model': { input: 2.0, cache: 0.2, output: 10.0 } }
        })
      };
    }
    if (url === '/api/quota/refresh') {
      quotaRefreshCalls.push(JSON.parse(opts.body));
      return { ok: true, status: 200, json: async () => ({ ok: true, available: true, status: 'ok', refreshing: false, fetched_at: Math.floor(Date.now() / 1000), groups: [] }) };
    }
    if (String(url).startsWith('/api/sync')) {
      return { ok: true, status: 200, json: async () => ({ ok: true, unchanged: true, data_version: 'v-p61' }) };
    }
    return {
      ok: true, status: 200,
      json: async () => ({
        ok: true, data_version: 'v-p61', kpi: {}, models_summary: [], workspaces: [],
        sparklines: {}, trend: {}, heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), total: 0, max_val: 0 },
        speed: { valid_samples: 0, total_requests: 0, histogram: [0,0,0,0,0,0,0,0,0], trend: {} },
        page: 1, page_size: 10, total: 0, total_pages: 1, items: []
      })
    };
  };

  AgyApp.state.syncAvailable = true;
  AgyApp.state.quota = { ok: true, available: true, status: 'ok', refreshing: false, fetched_at: Math.floor(Date.now() / 1000), groups: [] };
  const ok = AgyApp.loadServerMeta({
    ok: true, data_version: 'v-p61', generated_at: new Date().toISOString(), root: '',
    min_ts: 1795700000, max_ts: 1795788000, total_convs: 1, main_convs: 1, subagent_convs: 0, total_records: 1,
    models: [{ idx: 0, name: 'BrandNew Unlisted Model (High)', total: 500, requests: 1 }],
    workspaces: [{ name: 'ws', path: '', total: 500, main_convs: 1, requests: 1 }]
  });
  assert.equal(ok, true);
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(pricingSyncCalls.length, 0, 'loadServerMeta must NOT trigger /api/pricing/sync in parallel');

  AgyApp.performSync({ full: false, silent: false });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(pricingSyncCalls.length, 0, 'performSync must NOT trigger /api/pricing/sync in parallel');
  assert.equal(quotaRefreshCalls.length, 1, 'quota parallel refresh must remain intact');

  // Manual trigger via pricing modal button still calls /api/pricing/sync cleanly
  await AgyApp.syncLatestPricing();
  assert.equal(pricingSyncCalls.length, 1, 'manual syncLatestPricing must still hit /api/pricing/sync');
  AgyApp.stopQuotaTimers();
});
