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
