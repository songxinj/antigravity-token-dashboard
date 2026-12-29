// Rich mock-DOM UI sandbox for drawer, chart layout, reflow, and CSS/HTML tests
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { ROOT, readShellDeferredScripts } from './sandbox.mjs';
import { createMockElement, matchesSimpleSelector } from './mock_dom.mjs';

export { ROOT, readShellDeferredScripts, createMockElement, matchesSimpleSelector };

export function createUISandbox({ scripts = null, nowRef = { value: 1000 }, includeCSS = false } = {}) {
  const activeScripts = scripts || readShellDeferredScripts({ includeAppEntry: false });
  const storage = new Map();
  const winListeners = new Map();
  const docListeners = new Map();
  const elementsById = new Map();

  const body = createMockElement('body');
  const docEl = createMockElement('html');
  docEl.getAttribute = (k) => (k === 'data-theme' ? 'dark' : null);

  function getEl(id) {
    if (!elementsById.has(id)) elementsById.set(id, createMockElement('div', { id }));
    return elementsById.get(id);
  }

  const ctx = {
    console, Math, Date, Number, String, Boolean, Array, Object, RegExp, Error,
    Map, Set, WeakMap, Float64Array, Int32Array, Uint32Array, Uint8Array,
    JSON, Intl, Promise, AbortController, URLSearchParams,
    parseInt, parseFloat, isFinite, isNaN, encodeURIComponent, decodeURIComponent,
    setTimeout: (fn) => { fn(); return 1; },
    clearTimeout: () => {},
    requestAnimationFrame: (fn) => { fn(); return 1; },
    cancelAnimationFrame: () => {},
    performance: { now: () => nowRef.value },
    localStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k)
    },
    innerWidth: 1400,
    innerHeight: 900,
    scrollY: 0,
    scrollTo: () => {},
    location: { protocol: 'http:', search: '', pathname: '/', hash: '' },
    history: { replaceState: () => {} },
    addEventListener(type, fn, opts) {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push({ fn, opts });
    },
    dispatchWindow(type, evt = {}) {
      for (const item of winListeners.get(type) || []) item.fn(evt);
    },
    getWindowListeners(type) { return winListeners.get(type) || []; },
    document: {
      documentElement: docEl,
      body,
      readyState: 'complete',
      hidden: false,
      activeElement: body,
      getElementById: (id) => getEl(id),
      createElement: (tag) => createMockElement(tag),
      createElementNS: (_ns, tag) => createMockElement(tag),
      createDocumentFragment: () => createMockElement('fragment'),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener(type, fn, opts) {
        if (!docListeners.has(type)) docListeners.set(type, []);
        docListeners.get(type).push({ fn, opts });
      },
      dispatch(type, evt = {}) {
        for (const item of docListeners.get(type) || []) item.fn(evt);
      }
    }
  };

  if (includeCSS) {
    ctx.CSS = {
      escape: (s) => String(s).replace(/([!"#$%&'()*+,./:;<=>?@[\\\]^`{|}~])/g, '\\$1')
    };
  }

  ctx.window = ctx;
  ctx.globalThis = ctx;
  vm.createContext(ctx);

  for (const rel of activeScripts) {
    const code = fs.readFileSync(path.join(ROOT, rel), 'utf8');
    vm.runInContext(code, ctx, { filename: rel });
  }

  const App = ctx.AgyApp;
  if (typeof App.cacheDom === 'function') App.cacheDom();
  const extraDomIds = [
    'detailDrawer', 'drawerBackdrop', 'drawerBody', 'drawerBackBtn', 'drawerBackText',
    'drawerBadges', 'drawerTitle', 'drawerConvId', 'drawerCopyIdBtn', 'drawerCloseBtn',
    'drawerMetaGrid', 'drawerStatsGrid', 'drawerCostBar', 'drawerCtxGrid',
    'drawerSplitSection', 'drawerSplitSub', 'drawerSplit',
    'drawerSubSection', 'drawerSubCount', 'drawerSubList',
    'drawerModelSub', 'drawerModelBreakdown',
    'drawerChartCount', 'drawerRequestChart', 'drawerSpeedCount', 'drawerSpeedChart',
    'drawerTtftSection', 'drawerTtftCount', 'drawerTtftChart',
    'convTableBody', 'tableEmptyMsg', 'paginationInfo', 'paginationControls',
    'tableCountBadge', 'tabConvCount', 'tabModelCount', 'tabToolCount',
    'sparkTotal', 'sparkRequests', 'sparkConversations', 'sparkCacheRate',
    'sparkInput', 'sparkCache', 'sparkOutput', 'sparkAvg',
    'chartSpeedTrend', 'chartSpeedHist', 'chartTtftTrend', 'chartTtftHist',
    'chartSpeedModels', 'chartSpeedModels2',
    'speedTrendTitle', 'speedTrendSub', 'ttftTrendTitle', 'ttftTrendSub',
    'speedModelsTitle', 'speedModelsSub', 'speedModelsModeGroup',
    'speedValTtftP50', 'speedSubTtftP50', 'speedValTtftP90', 'speedSubTtftP90',
    'speedValTtftAvg', 'speedSubTtftAvg',
    'chartHeatmap', 'heatmapLayout', 'heatmapLegend', 'heatmapInsights',
    'chartModels', 'modelsSub',
    'toolsSection', 'toolsBadge', 'toolsMetricSwitch', 'toolsStats',
    'toolsValCalls', 'toolsSubCalls', 'toolsValSuccess', 'toolsSubSuccess',
    'toolsValDur', 'toolsSubDur', 'toolsValTokens', 'toolsSubTokens',
    'toolsPanel', 'toolsMixSub', 'toolsCatClearBtn', 'toolsCatGrid',
    'toolsBoardTitle', 'toolsBoardSub', 'toolsBoard',
    'toolsBoardFoot', 'toolsMoreBtn', 'toolsMoreText', 'toolsOpenTableBtn',
    'toolsEmpty', 'toolsEmptyTitle', 'toolsEmptyDesc', 'toolsEmptyDims',
    'toolsEmptyActions', 'toolsEmptyAllTimeBtn', 'toolsEmptyResetScopeBtn',
    'quotaStrip', 'quotaStatusNote', 'quotaSummaryPills', 'quotaUpdatedAt',
    'quotaRefreshBtn', 'quotaCollapseBtn', 'quotaBody', 'quotaGroups'
  ];
  for (const id of extraDomIds) App.dom[id] = getEl(id);
  App.dom.sortHeaders = App.dom.sortHeaders || [];
  App.dom.modelSortHeaders = App.dom.modelSortHeaders || [];
  const speedModelsGrid = createMockElement('div');
  speedModelsGrid.clientWidth = 1000;
  speedModelsGrid.appendChild(App.dom.chartSpeedModels);
  speedModelsGrid.appendChild(App.dom.chartSpeedModels2);
  App.dom.chartSpeedModels.clientWidth = 480;
  App.dom.chartSpeedModels2.clientWidth = 480;
  App.dom.chartTtftTrend.clientWidth = 480;
  App.dom.chartTtftHist.clientWidth = 480;
  App.dom.heatmapLayout.clientWidth = 1040;
  App.dom.chartHeatmap.clientWidth = 680;
  App.dom.drawerRequestChart.clientWidth = 520;
  App.dom.drawerSpeedChart.clientWidth = 520;
  App.dom.drawerTtftChart.clientWidth = 520;

  return { ctx, App, Charts: ctx.Charts, getEl, createMockElement };
}

export function initServerAggDataset(App, { models = ['m1'], workspaces = ['ws'], overview = {} } = {}) {
  const state = App.state;
  state.dataMode = 'server';
  state.raw = { models, generated_at: '2026-11-27T12:00:00+08:00', root: '', conversations: [], records: [] };
  state.sortedModels = models.map((name, idx) => ({ idx, name, total: 1000 }));
  state.workspaces = workspaces.map((name) => ({ name, total: 1000, convCount: 1, path: '' }));
  state.selectedModels = new Set(models.map((_, i) => i));
  state.selectedWorkspaces = new Set(workspaces);
  state.preset = 'all';
  state.modelColorMap = models.map((_, i) => (i % 2 === 0 ? '#818cf8' : '#38bdf8'));
  state.agg = App.adaptServerOverviewToAgg(Object.assign({
    kpi: { total: 1000, input: 400, cache_read: 400, output: 200, requests: 5, main_convs: 1, merged_subagents: 0, active_buckets: 1, active_hours: 1 },
    sparklines: { labels: ['10:00', '11:00'], total: [500, 500], requests: [2, 3], convs: [1, 1], input: [200, 200], cache_read: [200, 200], output: [100, 100], cache_rate: [50, 50], avg_per_req: [250, 167] },
    trend: { mode: 'daily', labels: ['2026-11-26', '2026-11-27'], input: [200, 200], cache_read: [200, 200], output: [100, 100], cumulative: [500, 1000] },
    heatmap: { matrix: Array.from({ length: 7 }, () => new Array(24).fill(0)), total: 0, max_val: 0 },
    speed: { valid_samples: 3, total_requests: 5, histogram: [0, 1, 2, 0, 0, 0, 0, 0, 0], trend: { mode: 'daily', labels: ['2026-11-26', '2026-11-27'], p50: [30, 40], p90: [45, 55] } },
    models_summary: models.map((name, idx) => ({ model_idx: idx, name, requests: 5, input: 400, cache_read: 400, output: 200, total: 1000, speed_samples: 3, weighted_speed: 35, p50_speed: 35, p90_speed: 50 })),
    workspaces: workspaces.map((name) => ({ name, path: '', total: 1000, main_convs: 1, requests: 5 }))
  }, overview));
  return state.agg;
}
