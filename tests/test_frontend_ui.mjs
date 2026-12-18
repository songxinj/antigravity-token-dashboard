// Zero-dependency Node UI/drawer/chart/CSS regression tests
// Run: node --test tests/test_frontend_ui.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');

function createMockElement(tag = 'div', attrs = {}) {
  const classes = new Set();
  const attrMap = new Map(Object.entries(attrs));
  const listeners = new Map();
  const children = [];
  let _innerHTML = '';
  let _textContent = '';
  let _styleWrites = 0;

  const styleTarget = {};
  const style = new Proxy(styleTarget, {
    set(obj, prop, val) {
      _styleWrites += 1;
      obj[prop] = val;
      return true;
    }
  });

  const el = {
    tagName: String(tag).toUpperCase(),
    parentNode: null,
    get isConnected() {
      return el.tagName === 'BODY' || el.tagName === 'HTML' || Boolean(el.parentNode && el.parentNode.isConnected);
    },
    children,
    childNodes: children,
    hidden: false,
    value: '',
    title: '',
    scrollTop: 0,
    clientWidth: 640,
    clientHeight: 240,
    offsetWidth: 200,
    offsetHeight: 80,
    style,
    get __styleWrites() { return _styleWrites; },
    resetStyleWrites() { _styleWrites = 0; },
    get className() { return Array.from(classes).join(' '); },
    set className(val) {
      classes.clear();
      String(val || '').trim().split(/\s+/).filter(Boolean).forEach((c) => classes.add(c));
    },
    classList: {
      add(...cs) { cs.forEach((c) => classes.add(c)); },
      remove(...cs) { cs.forEach((c) => classes.delete(c)); },
      toggle(c, force) {
        const on = force === undefined ? !classes.has(c) : Boolean(force);
        if (on) classes.add(c); else classes.delete(c);
        return on;
      },
      contains(c) { return classes.has(c); }
    },
    get innerHTML() { return _innerHTML; },
    set innerHTML(v) {
      _innerHTML = String(v);
      children.length = 0;
    },
    get textContent() { return _textContent; },
    set textContent(v) {
      _textContent = String(v);
      if (v === '') children.length = 0;
    },
    setAttribute(k, v) { attrMap.set(k, String(v)); },
    getAttribute(k) { return attrMap.has(k) ? attrMap.get(k) : null; },
    removeAttribute(k) { attrMap.delete(k); },
    appendChild(child) {
      if (!child) return child;
      if (child.tagName === 'FRAGMENT') {
        child.children.slice().forEach((c) => el.appendChild(c));
        child.children.length = 0;
        return child;
      }
      if (child.parentNode && Array.isArray(child.parentNode.children)) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx >= 0) child.parentNode.children.splice(idx, 1);
      }
      child.parentNode = el;
      children.push(child);
      return child;
    },
    removeChild(child) {
      const idx = children.indexOf(child);
      if (idx >= 0) children.splice(idx, 1);
      if (child) child.parentNode = null;
      return child;
    },
    contains(other) {
      if (!other) return false;
      if (other === el) return true;
      for (const c of children) {
        if (c.contains && c.contains(other)) return true;
      }
      return false;
    },
    addEventListener(type, fn, opts) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push({ fn, opts });
    },
    dispatch(type, evt = {}) {
      const list = listeners.get(type) || [];
      for (const item of list) item.fn(evt);
    },
    getListeners(type) { return listeners.get(type) || []; },
    querySelectorAll(sel) {
      const out = [];
      const walk = (node) => {
        for (const c of node.children || []) {
          if (matchesSimpleSelector(c, sel)) out.push(c);
          walk(c);
        }
      };
      walk(el);
      return out;
    },
    querySelector(sel) {
      return el.querySelectorAll(sel)[0] || null;
    },
    focus() { el._focused = true; },
    scrollIntoView() {},
    getBoundingClientRect() {
      return el._rect || { left: 0, top: 0, right: 600, bottom: 220, width: 600, height: 220 };
    }
  };
  return el;
}

function matchesSimpleSelector(el, sel) {
  if (!sel || !el) return false;
  const s = String(sel).trim();
  if (s.startsWith('.')) return el.classList && el.classList.contains(s.slice(1));
  const attrMatch = /^([a-z0-9_-]*)\[([^\]=]+)(?:="([^"]*)")?\]$/i.exec(s);
  if (attrMatch) {
    const [, tag, attr, val] = attrMatch;
    if (tag && el.tagName !== tag.toUpperCase()) return false;
    const got = el.getAttribute(attr);
    return val === undefined ? got !== null : got === val;
  }
  return el.tagName === s.toUpperCase();
}

const DEFAULT_SCRIPTS = [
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
  'assets/app/url-state.js',
  'assets/app/server-overview-adapter.js',
  'assets/app/server-adapter.js',
  'assets/app/render-kpi-cost.js',
  'assets/app/render-speed.js',
  'assets/app/overview-data.js',
  'assets/app/render-overview.js',
  'assets/app/render-table-drawer.js',
  'assets/app/table-controls.js',
  'assets/app/render-model-table.js',
  'assets/app/drawer-view-model.js',
  'assets/app/render-drawer-server.js',
  'assets/app/render-drawer.js',
  'assets/app/render-drawer-charts.js'
];

function createUISandbox({ scripts = DEFAULT_SCRIPTS, nowRef = { value: 1000 }, includeCSS = false } = {}) {
  const storage = new Map();
  const winListeners = new Map();
  const docListeners = new Map();
  const elementsById = new Map();

  const body = createMockElement('body');
  const docEl = createMockElement('html');
  docEl.getAttribute = (k) => (k === 'data-theme' ? 'dark' : null);

  function getEl(id) {
    if (!elementsById.has(id)) {
      const e = createMockElement('div', { id });
      elementsById.set(id, e);
    }
    return elementsById.get(id);
  }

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
    WeakMap,
    Float64Array,
    Int32Array,
    Uint32Array,
    JSON,
    Promise,
    parseInt,
    parseFloat,
    isFinite,
    isNaN,
    encodeURIComponent,
    decodeURIComponent,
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
    location: { protocol: 'file:' },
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

  for (const rel of scripts) {
    const code = fs.readFileSync(path.join(ROOT, rel), 'utf8');
    vm.runInContext(code, ctx, { filename: rel });
  }

  const App = ctx.AgyApp;
  // Populate App.dom with all IDs referenced by drawer / overview / speed / table renderers
  const domIds = [
    'detailDrawer', 'drawerBackdrop', 'drawerBody', 'drawerBackBtn', 'drawerBackText',
    'drawerBadges', 'drawerTitle', 'drawerConvId', 'drawerCopyIdBtn', 'drawerCloseBtn',
    'drawerMetaGrid', 'drawerStatsGrid', 'drawerCostBar', 'drawerCtxGrid',
    'drawerSplitSection', 'drawerSplitSub', 'drawerSplit',
    'drawerSubSection', 'drawerSubCount', 'drawerSubList',
    'drawerModelSub', 'drawerModelBreakdown',
    'drawerChartCount', 'drawerRequestChart', 'drawerSpeedCount', 'drawerSpeedChart',
    'convTableBody', 'tableEmptyMsg', 'paginationInfo', 'paginationControls',
    'tableCountBadge', 'tabConvCount', 'tabModelCount',
    'sparkTotal', 'sparkRequests', 'sparkConversations', 'sparkCacheRate',
    'sparkInput', 'sparkCache', 'sparkOutput', 'sparkAvg',
    'chartSpeedTrend', 'chartSpeedHist', 'chartSpeedModels', 'chartSpeedModels2',
    'speedTrendTitle', 'speedTrendSub', 'speedModelsSub',
    'chartHeatmap', 'heatmapLayout', 'heatmapLegend', 'heatmapInsights',
    'chartModels', 'modelsSub'
  ];
  for (const id of domIds) App.dom[id] = getEl(id);
  App.dom.sortHeaders = [];
  App.dom.modelSortHeaders = [];
  const speedModelsGrid = createMockElement('div');
  speedModelsGrid.clientWidth = 1000;
  speedModelsGrid.appendChild(App.dom.chartSpeedModels);
  speedModelsGrid.appendChild(App.dom.chartSpeedModels2);
  App.dom.chartSpeedModels.clientWidth = 480;
  App.dom.chartSpeedModels2.clientWidth = 480;
  App.dom.heatmapLayout.clientWidth = 1040;
  App.dom.chartHeatmap.clientWidth = 680;
  App.dom.drawerRequestChart.clientWidth = 520;
  App.dom.drawerSpeedChart.clientWidth = 520;

  return { ctx, App, Charts: ctx.Charts, getEl, createMockElement };
}

function initClientDataset(App, raw) {
  const state = App.state;
  state.dataMode = 'client';
  state.raw = raw;
  const convs = raw.conversations || [];
  const recs = raw.records || [];
  const tree = App.buildConversationTree(convs);
  state.convParent = tree.parent;
  state.convRoot = tree.root;
  state.convDepth = tree.depth;
  state.convOrphanSub = tree.orphan;
  state.rootDescendants = tree.descendants;
  state.convWs = convs.map((_, i) => {
    const rc = convs[tree.root[i]];
    return (rc && rc.workspace) ? String(rc.workspace) : App.NO_WS;
  });
  state.recTs = new Float64Array(recs.length);
  state.recKind = new Uint8Array(recs.length);
  state.recDayKeys = new Array(recs.length);
  state.recWeekdays = new Uint8Array(recs.length);
  state.recHours = new Uint8Array(recs.length);
  state.convRecIdx = Array.from({ length: convs.length }, () => []);
  for (let i = 0; i < recs.length; i++) {
    const r = recs[i];
    const ts = Number(r[0]);
    state.recTs[i] = ts;
    state.recKind[i] = r.length >= 8 ? Number(r[7]) : 0;
    const dt = new Date(ts * 1000);
    state.recDayKeys[i] = App.toLocalDateStr(dt);
    state.recWeekdays[i] = (dt.getDay() + 6) % 7;
    state.recHours[i] = dt.getHours();
    state.convRecIdx[r[1]].push(i);
  }
  state.selectedModels = new Set(raw.models.map((_, i) => i));
  state.selectedWorkspaces = new Set(state.convWs);
  state.datePreset = 'all';
  state.modelColorMap = raw.models.map((_, i) => (i % 2 === 0 ? '#818cf8' : '#38bdf8'));
  state.agg = App.aggregateRecords();
  return state.agg;
}

// ============================================================================
// 1. Unified DrawerViewModel: static vs server parity & zero circular dep
// ============================================================================
test('Drawer modules load cleanly in reversed order (no circular dependency)', () => {
  const reversed = DEFAULT_SCRIPTS.slice(0, -4).concat([
    'assets/app/render-drawer-charts.js',
    'assets/app/render-drawer.js',
    'assets/app/render-drawer-server.js',
    'assets/app/drawer-view-model.js'
  ]);
  const { App } = createUISandbox({ scripts: reversed });
  assert.equal(typeof App.buildClientDrawerViewModel, 'function');
  assert.equal(typeof App.buildServerDrawerViewModel, 'function');
  assert.equal(typeof App.renderDrawerViewModel, 'function');
  assert.equal(typeof App.renderDrawerContent, 'function');
  assert.equal(typeof App.renderDrawerCharts, 'function');
});

test('Unified DrawerViewModel: static and server modes have 100% parity on subagent peak/pct warning & capsule tooltips', () => {
  const { App } = createUISandbox();
  const nowSec = 1764200000;

  // Build synthetic raw data where main ctx_pct = 35% (peak 210K on 1M limit),
  // while subagent has ctx_pct = 92% (184K on 200K limit -> peak <= main peak, but pct > main pct!)
  const raw = {
    models: ['gemini-2.5-pro', 'claude-sonnet-4'],
    conversations: [
      {
        id: 'root-conv-1',
        title: '主会话测试',
        workspace: 'demo-ws',
        workspace_path: 'd:/demo',
        user_msgs: 4,
        parent: '',
        is_subagent: false,
        agent: '',
        ctx_limit: 1000000,
        compactions: 0
      },
      {
        id: 'sub-conv-1',
        title: '高占用子代理',
        workspace: 'demo-ws',
        workspace_path: 'd:/demo',
        user_msgs: 1,
        parent: 'root-conv-1',
        is_subagent: true,
        agent: 'explorer',
        ctx_limit: 200000,
        compactions: 2
      },
      {
        id: 'sub-conv-idle',
        title: '无记录子代理',
        workspace: 'demo-ws',
        workspace_path: 'd:/demo',
        user_msgs: 0,
        parent: 'root-conv-1',
        is_subagent: true,
        agent: 'helper'
      }
    ],
    // Format: [ts, conv_idx, model_idx, input, cache_read, output, dur_s, kind]
    // kind: 0=regular, 1=compaction
    records: [
      [nowSec - 120, 0, 0, 350000, 0, 1000, 2.0, 0],
      [nowSec - 90, 1, 1, 10000, 5000, 0, 0.5, 1], // compaction step (15K)
      [nowSec - 60, 1, 1, 184000, 0, 800, 1.6, 0]  // regular step (184K / 200K = 92%)
    ]
  };

  initClientDataset(App, raw);

  // Render STATIC mode drawer for root
  App.state.drawer = { viewIdx: 0, rootIdx: 0 };
  App.renderDrawerContent();
  const staticCtxHtml = App.dom.drawerCtxGrid.innerHTML;
  const staticSubHtml = App.dom.drawerSubList.innerHTML;

  assert.match(staticCtxHtml, /子代理最高占用 92%/, 'static mode should render subagent max ctx % warning');
  assert.match(staticSubHtml, /峰值 184,000/, 'static mode subagent capsule should include peak token detail');
  assert.match(staticSubHtml, /压缩消耗 15,000 Token/, 'static mode subagent capsule should include compaction token detail');
  assert.ok(App.dom.drawerSubSection.querySelector('.drawer-note'), 'root view should display inactive subagent note');

  // Navigating into subagent must cleanly remove stale .drawer-note
  App.state.drawer = { viewIdx: 1, rootIdx: 0 };
  App.renderDrawerContent();
  assert.equal(App.dom.drawerSubSection.querySelector('.drawer-note'), null, 'subagent view must clear stale .drawer-note');

  // Render SERVER mode drawer with equivalent /api/conversations/<id> payload
  App.state.dataMode = 'server';
  App.state.drawer = {
    convId: 'root-conv-1',
    rootId: 'root-conv-1',
    rollup: true,
    loading: false,
    detail: {
      rollup: true,
      conv: {
        id: 'root-conv-1',
        root_id: 'root-conv-1',
        title: '主会话测试',
        workspace: 'demo-ws',
        workspace_path: 'd:/demo',
        user_msgs: 4,
        is_subagent: false,
        descendant_count: 2
      },
      stats: {
        requests: 3, main_requests: 1, sub_requests: 2,
        input: 544000, cache_read: 5000, output: 1800, total: 550800,
        main_total: 351000, sub_total: 199800,
        first_ts: nowSec - 120, last_ts: nowSec - 30,
        weighted_speed: 500, p50_speed: 500, speed_samples: 2
      },
      context: {
        just_compacted: false,
        cur_ctx: 350000,
        peak_ctx: 350000,
        all_peak_ctx: 350000,
        ctx_limit: 1000000,
        has_regular: true,
        ctx_pct: 35.0,
        sub_max_peak_ctx: 190000,
        sub_max_ctx_pct: 92.0,
        main_compactions: 0,
        sub_compactions: 2,
        total_compactions: 2,
        compaction_tokens: 15000
      },
      subagents: [
        {
          id: 'sub-conv-1',
          conv_idx: 1,
          title: '高占用子代理',
          agent: 'explorer',
          depth: 1,
          main_model: 'claude-sonnet-4',
          main_model_idx: 1,
          requests: 2,
          total: 199800,
          cur_ctx: 184000,
          peak_ctx: 184000,
          all_peak_ctx: 190000,
          ctx_limit: 200000,
          ctx_pct: 92.0,
          has_regular: true,
          just_compacted: false,
          compactions: 2,
          compaction_tokens: 15000
        }
      ],
      models: [
        { model_idx: 0, name: 'gemini-2.5-pro', requests: 1, input: 350000, cache_read: 0, output: 1000, total: 351000 },
        { model_idx: 1, name: 'claude-sonnet-4', requests: 2, input: 194000, cache_read: 5000, output: 800, total: 199800 }
      ],
      timeline: { labels: ['#1', '#2', '#3'], tokens: [351000, 184800, 15000], speeds: [500, 500, 0], durations: [2.0, 1.6, 0.5], count: 3 }
    }
  };
  App.renderDrawerContent();
  const serverCtxHtml = App.dom.drawerCtxGrid.innerHTML;
  const serverSubHtml = App.dom.drawerSubList.innerHTML;

  assert.match(serverCtxHtml, /子代理最高占用 92%/, 'server mode MUST match static mode subagent max ctx % warning');
  assert.match(serverSubHtml, /峰值 184,000/, 'server mode subagent capsule MUST include peak token detail');
  assert.match(serverSubHtml, /压缩消耗 15,000 Token/, 'server mode subagent capsule MUST include compaction token detail');
});

// ============================================================================
// 2. cssEscape selector safety across all 3 querySelector sites
// ============================================================================
test('cssEscape safely escapes quotes/backslashes with and without CSS.escape, and guards all 3 querySelector sites', async () => {
  const { App: AppFallback } = createUISandbox({ includeCSS: false });
  const { App: AppNative } = createUISandbox({ includeCSS: true });
  const trickyId = 'conv"evil\\id]1';

  const escFallback = AppFallback.cssEscape(trickyId);
  const escNative = AppNative.cssEscape(trickyId);
  assert.ok(!/(^|[^\\])"/.test(escFallback), 'fallback cssEscape must escape raw double quotes');
  assert.ok(escFallback.includes('\\\\'), 'fallback cssEscape must escape backslashes');
  assert.ok(escNative.includes('\\"') && escNative.includes('\\\\'), 'native CSS.escape path must escape quotes & backslashes');

  // Verify all 3 querySelector call sites pass escaped attribute selectors
  const seenSelectors = [];
  const spyQuerySelector = (sel) => {
    seenSelectors.push(sel);
    // Validate there is no unescaped double quote inside [attr="..."]
    const inner = /="([\s\S]*)"\]$/.exec(sel);
    assert.ok(inner, `expected attribute selector, got: ${sel}`);
    assert.equal(/(^|[^\\])"/.test(inner[1]), false, `unescaped quote in selector: ${sel}`);
    return null;
  };

  // Site 1: closeDrawer() in render-drawer-charts.js
  AppFallback.dom.convTableBody.querySelector = spyQuerySelector;
  AppFallback.state.drawer = { rootIdx: 0, rootId: trickyId };
  AppFallback.closeDrawer();

  // Site 2: renderTableUI() in render-table-drawer.js
  const sb = createUISandbox({ includeCSS: false });
  sb.ctx.document.activeElement = {
    parentNode: sb.App.dom.convTableBody,
    getAttribute: (k) => (k === 'data-conv-id' ? trickyId : null)
  };
  sb.App.dom.convTableBody.querySelector = spyQuerySelector;
  sb.App.state.dataMode = 'server';
  sb.App.state.raw = { conversations: [], models: [], workspaces: [] };
  sb.App.state.serverConvPage = { items: [], total: 0, page: 1, page_size: 20, total_pages: 1 };
  sb.App.renderTableUI();

  // Site 3: refreshServerDrawer() in render-drawer-server.js
  sb.App.dom.drawerSubList.querySelector = spyQuerySelector;
  sb.App.state.drawer = { convId: trickyId, rootId: trickyId, rollup: true };
  sb.App.state.drawerLastSubId = trickyId;
  sb.App.ApiClient = {
    fetchConversationDetail: () => Promise.resolve({
      rollup: true,
      conv: { id: trickyId, root_id: trickyId, title: 'T', workspace: 'W' },
      stats: { requests: 0, total: 0 },
      context: {},
      subagents: [],
      models: [],
      timeline: { labels: [], tokens: [], speeds: [], durations: [], count: 0 }
    })
  };
  await sb.App.refreshServerDrawer(null, 'sub');

  assert.equal(seenSelectors.length, 3, 'all 3 querySelector sites must have been exercised and validated');
});

// ============================================================================
// 3. Forced reflow elimination (4 sites) + model speed quantile caching
// ============================================================================
test('Zero write-then-read forced reflows across sparklines, speed charts, heatmap, and drawer charts', () => {
  const { App, Charts } = createUISandbox();

  // Helper that asserts NO layout read happens after ANY DOM write inside a render call
  function traceWriteBeforeRead(elements, runFn) {
    let hasWritten = false;
    const violations = [];
    for (const { name, el } of elements) {
      const origW = el.clientWidth;
      const origH = el.clientHeight;
      Object.defineProperty(el, 'clientWidth', {
        configurable: true,
        get() {
          if (hasWritten) violations.push(`${name}.clientWidth read after DOM write`);
          return origW;
        }
      });
      Object.defineProperty(el, 'clientHeight', {
        configurable: true,
        get() {
          if (hasWritten) violations.push(`${name}.clientHeight read after DOM write`);
          return origH;
        }
      });
      const origToggle = el.classList.toggle.bind(el.classList);
      el.classList.toggle = (...args) => { hasWritten = true; return origToggle(...args); };
      let hVal = el.hidden;
      Object.defineProperty(el, 'hidden', {
        configurable: true,
        get() { return hVal; },
        set(v) { hasWritten = true; hVal = v; }
      });
      const origInnerDesc = Object.getOwnPropertyDescriptor(el, 'innerHTML');
      Object.defineProperty(el, 'innerHTML', {
        configurable: true,
        get() { return origInnerDesc.get.call(el); },
        set(v) { hasWritten = true; origInnerDesc.set.call(el, v); }
      });
      const origTextDesc = Object.getOwnPropertyDescriptor(el, 'textContent');
      Object.defineProperty(el, 'textContent', {
        configurable: true,
        get() { return origTextDesc.get.call(el); },
        set(v) { hasWritten = true; origTextDesc.set.call(el, v); }
      });
    }
    runFn();
    return violations;
  }

  // Stub Charts.* so we measure ONLY the render-* layout reads/writes
  Charts.sparkline = () => {};
  Charts.line = () => {};
  Charts.bar = () => ({ bucketSize: 1, bucketCount: 3, totalCount: 3, bucketed: false, partialTailCount: 0, normalized: false, validSamples: 3 });
  Charts.hBar = () => {};
  Charts.heatmap = () => {};

  // Site 1: renderSparklines (render-kpi-cost.js) using real aggregateRecords() output
  const nowSec = 1764200000;
  const raw = {
    models: ['m1'],
    conversations: [{ id: 'c1', title: 'C1', workspace: 'w1', parent: '', is_subagent: false }],
    records: Array.from({ length: 20 }, (_, i) => [nowSec - (20 - i) * 3600, 0, 0, 200, 300, 50 + i * 5, 1.5, 0])
  };
  const agg = initClientDataset(App, raw);

  let v1 = traceWriteBeforeRead([
    { name: 'sparkTotal', el: App.dom.sparkTotal },
    { name: 'sparkInput', el: App.dom.sparkInput }
  ], () => App.renderSparklines(agg, { sparkTotal: 200, sparkInput: 200 }));
  assert.deepEqual(v1, [], 'renderSparklines must not read clientHeight/clientWidth after writes');

  // Site 2: renderSpeedCharts (render-speed.js)
  let v2 = traceWriteBeforeRead([
    { name: 'chartSpeedModels', el: App.dom.chartSpeedModels },
    { name: 'chartSpeedModels2', el: App.dom.chartSpeedModels2 },
    { name: 'speedModelsGrid', el: App.dom.chartSpeedModels.parentNode }
  ], () => App.renderSpeedCharts(agg, {
    chartSpeedTrend: 600, chartSpeedHist: 400,
    speedModelsGrid: 1000, chartSpeedModels: 480, chartSpeedModels2: 480
  }));
  assert.deepEqual(v2, [], 'renderSpeedCharts must not read widths after toggling is-single/hidden');

  // Site 3: renderHeatmapCard (render-overview.js)
  let v3 = traceWriteBeforeRead([
    { name: 'heatmapLayout', el: App.dom.heatmapLayout },
    { name: 'chartHeatmap', el: App.dom.chartHeatmap },
    { name: 'heatmapInsights', el: App.dom.heatmapInsights }
  ], () => App.renderHeatmapCard(agg, 680));
  assert.deepEqual(v3, [], 'renderHeatmapCard must not read widths after writing heatmap DOM');

  // Site 4: renderDrawerCharts (render-drawer-charts.js)
  let v4 = traceWriteBeforeRead([
    { name: 'drawerRequestChart', el: App.dom.drawerRequestChart },
    { name: 'drawerSpeedChart', el: App.dom.drawerSpeedChart },
    { name: 'drawerChartCount', el: App.dom.drawerChartCount },
    { name: 'drawerSpeedCount', el: App.dom.drawerSpeedCount }
  ], () => App.renderDrawerCharts({
    labels: ['#1', '#2', '#3'],
    values: [100, 200, 300],
    speeds: [20, 30, 40],
    durs: [1, 1, 1],
    validCount: 3,
    count: 3,
    hasSubs: false
  }));
  assert.deepEqual(v4, [], 'renderDrawerCharts must read both chart widths before writing DOM');
});

test('render-model-table caches per-model speed quantiles across repeated pricing edits', () => {
  const { App } = createUISandbox();
  App.state.raw = { models: ['claude-sonnet-4', 'gemini-2.5-pro'], workspaces: ['ws'], conversations: [] };
  App.state.modelColorMap = ['#818cf8', '#38bdf8'];

  let sortCalls = 0;
  const origSort = App.sortNumeric;
  App.sortNumeric = (arr) => {
    sortCalls += 1;
    return origSort(arr);
  };

  const agg = {
    totalTokens: 2000,
    modelTotals: [1000, 1000],
    modelReqs: [5, 5],
    modelInput: [500, 500],
    modelCache: [400, 400],
    modelOutput: [100, 100],
    modelSpeeds: [
      { speeds: [30, 50, 40, 60, 70], outSum: 100, durSum: 2 },
      { speeds: [80, 90, 75, 110, 95], outSum: 100, durSum: 2 }
    ],
    derived: {}
  };

  const rows1 = App.buildModelSummaryRows(agg);
  assert.equal(sortCalls, 2, 'first call should sort each model speedList once');
  assert.equal(rows1[0].speedP50, 50);
  assert.equal(rows1[1].speedP50, 90);

  // Mutate pricing overrides and re-run 3 times: sortNumeric must NOT be called again!
  App.state.pricing.overrides = { 'claude-sonnet-4': { in: 9, cache: 1, out: 30 } };
  App.buildModelSummaryRows(agg);
  App.state.pricing.currency = 'CNY';
  App.buildModelSummaryRows(agg);
  App.buildModelSummaryRows(agg);

  assert.equal(sortCalls, 2, 'subsequent pricing re-renders must reuse cached model speed quantiles');
});

// ============================================================================
// 4. charts-tooltip & charts-hover: passive listeners, onReset cleanup, style dedup, drawer transition rect refresh
// ============================================================================
test('charts-tooltip uses passive scroll/wheel, invokes onReset on hide, skips redundant style writes, and refreshes stale svgRect during transitions', () => {
  const nowRef = { value: 1000 };
  const { ctx, Charts, createMockElement } = createUISandbox({ nowRef });

  // Trigger global listener registration via bindHover / show
  const svg = createMockElement('svg');
  let rectLeft = 900;
  svg.getBoundingClientRect = () => ({ left: rectLeft, top: 100, right: rectLeft + 500, bottom: 300, width: 500, height: 200 });

  let lastHoverIdx = -1;
  Charts._.attachPlotHover(
    svg,
    500,
    200,
    (x) => (x >= 0 && x <= 500 ? Math.floor(x / 100) : -1),
    (idx) => { lastHoverIdx = idx; },
    (tip, idx) => { tip.textContent = 'bar-' + idx; },
    Charts._.getThemeTokens()
  );

  // 1) Scroll & wheel listeners must be passive
  const scrollLs = ctx.getWindowListeners('scroll');
  const wheelLs = ctx.getWindowListeners('wheel');
  assert.ok(scrollLs.length > 0 && scrollLs.every((l) => l.opts && l.opts.passive === true), 'scroll listener must use { passive: true }');
  assert.ok(wheelLs.length > 0 && wheelLs.every((l) => l.opts && l.opts.passive === true), 'wheel listener must use { passive: true }');

  // 2) Hovering during a simulated 240ms drawer slide (rect.left moving 900 -> 600 -> 400)
  svg.dispatch('pointerenter', { clientX: 950, clientY: 150 });
  assert.equal(lastHoverIdx, 0, 'initial enter at clientX=950 with rect.left=900 -> idx 0');

  // Advance 20ms and slide drawer left to 400 (hovering at clientX=650 should now map to svgX=250 -> idx 2, NOT stale 900!)
  nowRef.value += 20;
  rectLeft = 400;
  svg.dispatch('pointermove', { clientX: 650, clientY: 150 });
  assert.equal(lastHoverIdx, 2, 'attachPlotHover must refresh moving svgRect during drawer slide');

  // Stabilize rect over two frames (rectStable becomes true), then fire transitionend to verify epoch invalidation
  nowRef.value += 20;
  svg.dispatch('pointermove', { clientX: 650, clientY: 150 });
  rectLeft = 200; // simulate post-transition shift
  ctx.dispatchWindow('transitionend', { propertyName: 'transform' });
  nowRef.value += 5; // even within <16ms, rectEpoch mismatch forces immediate fresh read!
  svg.dispatch('pointermove', { clientX: 650, clientY: 150 });
  assert.equal(lastHoverIdx, 4, 'transitionend must invalidate cached svgRect immediately');

  // 3) Style write dedup on repeated identical pointermove & repeated hide
  const tipEl = ctx.document.body.children.find((c) => c.getAttribute && c.getAttribute('data-charts-tooltip') === '1');
  assert.ok(tipEl, 'tooltip DOM element should exist');
  tipEl.resetStyleWrites();
  svg.dispatch('pointermove', { clientX: 650, clientY: 150 });
  const writesSameCoord = tipEl.__styleWrites;
  assert.equal(writesSameCoord, 0, 'identical pointer coordinates must not perform redundant style writes');

  // 4) Charts.tooltip.hide() always invokes onReset (even when re-entrant!)
  let resetCount = 0;
  Charts.tooltip.show(
    { clientX: 100, clientY: 100 },
    { id: 'ws-tile-detached' },
    (t) => { t.textContent = 'ws'; },
    () => {
      resetCount += 1;
      Charts.tooltip.hide(); // verify re-entrancy safety
    }
  );
  Charts.tooltip.hide();
  assert.equal(resetCount, 1, 'Charts.tooltip.hide() must invoke onReset exactly once even with re-entrant hide()');

  tipEl.resetStyleWrites();
  Charts.tooltip.hide();
  assert.equal(tipEl.__styleWrites, 0, 'calling hide() when already hidden must skip redundant style writes');
});

// ============================================================================
// 5. stackedBar height accuracy (no Y-axis overshoot)
// ============================================================================
test('stackedBar fits segment gaps and min heights strictly within true Y-axis scale line (0 overshoot)', () => {
  const { Charts, createMockElement } = createUISandbox();
  const container = createMockElement('div');

  const labels = ['Normal', 'TinyFlanks', 'ThreeTiny'];
  const s0 = [10, 0.1, 0.1];
  const s1 = [35, 49.8, 0.1];
  const s2 = [5, 0.1, 0.1];

  Charts.stackedBar(container, {
    labels,
    width: 480,
    height: 220,
    series: [
      { name: '输入', values: s0, color: '#38bdf8' },
      { name: '缓存', values: s1, color: '#818cf8' },
      { name: '输出', values: s2, color: '#fb7185' }
    ]
  });

  const svg = container.children[0];
  assert.equal(svg.tagName, 'SVG');

  // Extract baseline y from bottom gridline (y1===y2, highest y) and top gridline (lowest y)
  const gridLines = svg.querySelectorAll('line').filter((l) => l.getAttribute('x1') !== l.getAttribute('x2'));
  const ys = gridLines.map((l) => Number(l.getAttribute('y1')));
  const yTop = Math.min(...ys);
  const yBase = Math.max(...ys);
  const plotH = yBase - yTop;
  assert.ok(plotH > 100);

  // Max value is 50 (niceMax for 50 is 50 -> exact top gridline yTop!)
  // Group painted segment paths/rects by column index
  const segNodes = svg.querySelectorAll('rect').concat(svg.querySelectorAll('path'))
    .filter((n) => n.getAttribute('fill') && ['#38bdf8', '#818cf8', '#fb7185'].includes(n.getAttribute('fill')));

  // Extract vertical top/bottom bounds for each segment node
  function getSegYBounds(node) {
    if (node.tagName === 'RECT') {
      const y = Number(node.getAttribute('y'));
      const h = Number(node.getAttribute('height'));
      return { top: y, bottom: y + h, x: Number(node.getAttribute('x')) };
    }
    const d = node.getAttribute('d') || '';
    const mMove = /^M([\d.-]+)\s+([\d.-]+)/.exec(d);
    const qMatch = /Q[\d.-]+\s+([\d.-]+)/.exec(d);
    const vMatch = /V([\d.-]+)/.exec(d);
    const x = Number(mMove[1]);
    const bottom = Number(mMove[2]);
    const top = qMatch ? Number(qMatch[1]) : Number(vMatch[1]);
    return { top, bottom, x };
  }

  // Group segments inside the plot area (exclude top legend swatches above yTop)
  const colMap = new Map();
  for (const node of segNodes) {
    const b = getSegYBounds(node);
    if (b.bottom < yTop - 1) continue;
    const key = Math.round(b.x);
    if (!colMap.has(key)) colMap.set(key, []);
    colMap.get(key).push(b);
  }
  const cols = Array.from(colMap.entries()).sort((a, b) => a[0] - b[0]).map((e) => e[1]);
  assert.equal(cols.length, 3, 'should render 3 stacked columns');

  // Exact Y-axis coordinate for total=50 on niceScale(50, 4)
  const scaleMax = Charts.niceScale(50, 4).max;
  const expectedTop50 = yBase - (50 / scaleMax) * plotH;

  // Column 0 (total=50) and Column 1 (total=50, with tiny 0.1 flanks!) must NOT overshoot expectedTop50!
  for (const colIdx of [0, 1]) {
    const minTop = Math.min(...cols[colIdx].map((b) => b.top));
    const maxBot = Math.max(...cols[colIdx].map((b) => b.bottom));
    assert.ok(minTop >= expectedTop50 - 0.05, `col ${colIdx} overshot true Y-axis line: top=${minTop} < expectedTop=${expectedTop50}`);
    assert.ok(Math.abs(minTop - expectedTop50) <= 0.15, `col ${colIdx} top=${minTop} should match expectedTop=${expectedTop50}`);
    assert.ok(Math.abs(maxBot - yBase) <= 0.15, `col ${colIdx} bottom=${maxBot} should align with yBase=${yBase}`);
  }
});

// ============================================================================
// 6. bar >170-step bucketing (no partial tail cliff) + dur>0, out===0 speed parity
// ============================================================================
test('bar >170-step sum bucketing normalizes partial tail bucket (no cliff) and annotates subtitle & tooltip', () => {
  const { App, Charts, createMockElement } = createUISandbox();
  const n = 171;
  const labels = Array.from({ length: n }, (_, i) => '#' + (i + 1));
  const values = new Array(n).fill(100000);
  const container = createMockElement('div');

  const meta = Charts.bar(container, {
    labels,
    values,
    color: '#818cf8',
    bucketMode: 'sum',
    unit: 'Token',
    metricLabel: 'Token',
    width: 480
  });

  assert.equal(meta.bucketed, true);
  assert.equal(meta.bucketSize, 2);
  assert.equal(meta.partialTailCount, 1);
  assert.equal(meta.normalized, true);

  const svg = container.children[0];
  const barRects = svg.querySelectorAll('rect').filter((r) => r.getAttribute('fill') === '#818cf8');
  assert.equal(barRects.length, 86, '171 steps / bucketSize 2 -> 86 buckets');

  const firstH = Number(barRects[0].getAttribute('height'));
  const tailRect = barRects[barRects.length - 1];
  const tailH = Number(tailRect.getAttribute('height'));
  assert.equal(tailRect.getAttribute('data-partial-bucket'), '1', 'tail bucket rect should carry data-partial-bucket="1"');
  assert.ok(Math.abs(tailH - firstH) <= 0.1, `partial tail bar height (${tailH}) must equal full bucket height (${firstH}), no 50% cliff!`);

  // Verify drawer subtitle reflects bucket aggregation
  App.renderDrawerCharts({
    labels,
    values,
    speeds: new Array(n).fill(null),
    durs: new Array(n).fill(0),
    validCount: 0,
    count: n,
    hasSubs: false
  });
  assert.match(App.dom.drawerChartCount.textContent, /按每 2 步均值聚合/);
});

test('speed chart handles dur>0, out===0 consistently between header sample count and rendered chart', () => {
  const { App } = createUISandbox();

  // Case A: dur > 0, out === 0 -> speed is 0 (a valid sample!)
  App.renderDrawerCharts({
    labels: ['#1', '#2', '#3'],
    values: [1000, 2000, 3000],
    speeds: [0, 0, 0],
    durs: [1.2, 1.5, 0.8],
    validCount: 3,
    count: 3,
    hasSubs: false
  });
  assert.match(App.dom.drawerSpeedCount.textContent, /有效样本 3 \/ 3/);
  const svgZero = App.dom.drawerSpeedChart.children[0];
  assert.equal(svgZero.tagName, 'SVG', 'dur>0 && out===0 must render SVG chart, NOT empty placeholder');
  const zeroMarkers = svgZero.querySelectorAll('rect[data-zero-sample="1"]');
  assert.equal(zeroMarkers.length, 3, 'all 3 zero-speed valid samples must render visible zero-sample markers');

  // Case B: no valid speed samples (all null)
  App.renderDrawerCharts({
    labels: ['#1', '#2', '#3'],
    values: [1000, 2000, 3000],
    speeds: [null, null, null],
    durs: [0, 0, 0],
    validCount: 0,
    count: 3,
    hasSubs: false
  });
  assert.match(App.dom.drawerSpeedCount.textContent, /有效样本 0 \/ 3/);
  const emptySvg = App.dom.drawerSpeedChart.children[0];
  assert.ok(emptySvg, 'empty state SVG should be rendered');
  assert.equal(emptySvg.querySelectorAll('rect').length, 0, 'all-null speeds must render zero bar/marker rects');
  const emptyText = emptySvg.querySelectorAll('text').map((t) => t.textContent).join(' ');
  assert.match(emptyText, /无有效速度样本/, 'all-null speeds must render empty state text');
});

// ============================================================================
// 7. HTML/CSS structural integrity & polish checks
// ============================================================================
test('HTML script/link integrity, CSS stacking context, sticky table header, dead CSS removal & tab polish', () => {
  const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');

  // All linked CSS and deferred JS files must exist on disk
  const linkHrefs = Array.from(html.matchAll(/<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"/g)).map((m) => m[1]);
  const scriptSrcs = Array.from(html.matchAll(/<script[^>]+src="([^"]+)"/g)).map((m) => m[1]);
  assert.ok(linkHrefs.length >= 14, 'all modular stylesheets should be wired in index.html');
  assert.ok(scriptSrcs.length >= 43, 'all modular scripts should be wired in index.html');
  for (const rel of [...linkHrefs, ...scriptSrcs]) {
    assert.equal(fs.existsSync(path.join(ROOT, rel)), true, `missing referenced asset in index.html: ${rel}`);
  }

  // Zero .seg-group left in index.html
  assert.equal(/\bseg-group\b/.test(html), false, 'index.html should use .segmented instead of .seg-group');

  // CSS assertions
  const styleCss = fs.readFileSync(path.join(ROOT, 'assets/style.css'), 'utf8');
  const headerCss = fs.readFileSync(path.join(ROOT, 'assets/styles/header.css'), 'utf8');
  const filtersCss = fs.readFileSync(path.join(ROOT, 'assets/styles/header-filters.css'), 'utf8');
  const tableCss = fs.readFileSync(path.join(ROOT, 'assets/styles/table-drawer.css'), 'utf8');
  const navCss = fs.readFileSync(path.join(ROOT, 'assets/styles/nav-responsive.css'), 'utf8');

  // .topbar z-index > 50 (.info-popover) and < 95 (.drawer-backdrop)
  const topbarZ = /\.topbar\s*\{[^}]*z-index:\s*(\d+)/.exec(headerCss);
  assert.ok(topbarZ, '.topbar z-index must be defined');
  const zVal = Number(topbarZ[1]);
  assert.ok(zVal > 50 && zVal < 95, `.topbar z-index (${zVal}) must sit between .info-popover (50) and .drawer-backdrop (95)`);

  // Sticky table header: desktop overflow-x: clip + mobile overflow: auto fallback
  assert.match(tableCss, /\.table-wrap\s*\{[^}]*overflow-x:\s*clip;/, 'desktop .table-wrap must use overflow-x: clip so sticky thead works');
  assert.match(tableCss, /\.conv-table\s+thead\s+th\s*\{[^}]*position:\s*sticky;[^}]*z-index:\s*2;/s);
  assert.match(navCss, /@media\s*\(max-width:\s*1200px\)\s*\{[\s\S]*?\.table-wrap\s*\{[^}]*overflow:\s*auto;/);

  // Segmented / tab focus polish: no mouse focus ring, subtle keyboard focus-visible
  assert.equal(/\.seg-btn:focus-visible/.test(styleCss), false, 'style.css must not apply harsh default outline to .seg-btn');
  assert.match(filtersCss, /\.seg-btn:focus\s*\{[^}]*outline:\s*none;/);
  assert.match(filtersCss, /\.seg-btn:focus-visible\s*\{[^}]*box-shadow:/);

  // Dead CSS removed across all stylesheets
  const cssDir = path.join(ROOT, 'assets/styles');
  const allCss = [styleCss].concat(
    fs.readdirSync(cssDir).filter((f) => f.endsWith('.css')).map((f) => fs.readFileSync(path.join(cssDir, f), 'utf8'))
  ).join('\n');
  assert.equal(/\.drawer-sub-chev\b/.test(allCss), false, 'dead .drawer-sub-chev CSS must be removed');
  assert.equal(/\.dropdown-check\b/.test(allCss), false, 'dead .dropdown-check CSS must be removed');
});

test('renderCostSummary renders scheme-A badges, breakdown legend, hover hint, and split avg unit', () => {
  const { App, ctx } = createUISandbox();
  const costIds = [
    'costStrip', 'costStripNote', 'costCurrencyGroup', 'openPricingBtn',
    'costDeltaTotal', 'costValTotal', 'costSubTotal',
    'costValSaved', 'costSavedBadge', 'costSubSaved',
    'costMixCell', 'costMixHint', 'costMixBar', 'costBarIn', 'costBarCache', 'costBarOut', 'costMixLegend',
    'costMixValIn', 'costMixPctIn', 'costMixValCache', 'costMixPctCache', 'costMixValOut', 'costMixPctOut',
    'costValAvg', 'costAvgUnit', 'costSubAvg'
  ];
  for (const id of costIds) {
    App.dom[id] = ctx.document.getElementById(id);
  }

  App.state.raw = { models: ['Claude Sonnet 4.6'] };
  App.state.pricing.currency = 'USD';
  App.state.pricing.rate = 6.7075;
  App.state.pricing.overrides = {};

  const agg = {
    modelInput: [1_000_000],
    modelCache: [5_000_000],
    modelOutput: [200_000],
    reqCount: 50,
    rootConvCount: 4,
    derived: {},
    prev: null
  };
  App.renderCostSummary(agg);

  assert.equal(App.dom.costSavedBadge.hidden, false, 'saved percentage pill should be visible when cache savings > 0');
  assert.match(App.dom.costSavedBadge.textContent, /^省 \d+\.\d%$/);
  assert.match(App.dom.costSubSaved.textContent, /^原价 \$/, 'saved subtitle should only keep gross price without repeating percentage');
  assert.equal(App.dom.costMixBar.classList.contains('is-empty'), false);
  assert.match(App.dom.costMixValIn.textContent, /^\$/);
  assert.match(App.dom.costMixPctCache.textContent, /%$/);
  assert.equal(App.dom.costMixHint.textContent, '按计费项占比');
  assert.equal(App.dom.costAvgUnit.hidden, false, 'unit "/ 次" should show separately when reqCount > 0');
  assert.equal(App.dom.costValAvg.textContent.includes('/ 次'), false, 'main avg value must not embed "/ 次"');

  // Hover linkage via delegated mouseover / mouseleave
  const fakeHit = { getAttribute: (k) => (k === 'data-mix-key' ? 'cache' : null) };
  App.dom.costMixCell.dispatch('mouseover', { target: { closest: () => fakeHit } });
  assert.equal(App.dom.costMixCell.getAttribute('data-active-mix'), 'cache');
  assert.match(App.dom.costMixHint.textContent, /^缓存 \$/);
  assert.equal(App.dom.costMixHint.getAttribute('data-mix-tone'), 'cache');

  App.dom.costMixCell.dispatch('mouseleave', {});
  assert.equal(App.dom.costMixCell.getAttribute('data-active-mix'), null);
  assert.equal(App.dom.costMixHint.textContent, '按计费项占比');

  // Zero-request empty state
  App.renderCostSummary({
    modelInput: [0],
    modelCache: [0],
    modelOutput: [0],
    reqCount: 0,
    rootConvCount: 0,
    derived: {},
    prev: null
  });
  assert.equal(App.dom.costSavedBadge.hidden, true);
  assert.equal(App.dom.costMixBar.classList.contains('is-empty'), true);
  assert.equal(App.dom.costBarIn.hidden, true);
  assert.equal(App.dom.costValAvg.textContent, '—');
  assert.equal(App.dom.costAvgUnit.hidden, true);
});

test('renderKpis populates top secondary output speed KPI card and hides delta when samples missing', () => {
  const { App, ctx } = createUISandbox();
  const kpiIds = [
    'kpiValTotal', 'kpiExactTotal', 'kpiSubTotal', 'kpiDeltaTotal',
    'kpiValInput', 'kpiExactInput', 'kpiSubInput', 'kpiDeltaInput',
    'kpiValCache', 'kpiExactCache', 'kpiSubCache', 'kpiDeltaCache',
    'kpiValOutput', 'kpiExactOutput', 'kpiSubOutput', 'kpiDeltaOutput',
    'kpiValRequests', 'kpiExactRequests', 'kpiSubRequests', 'kpiDeltaRequests',
    'kpiValConversations', 'kpiExactConversations', 'kpiSubConversations', 'kpiDeltaConversations',
    'kpiValCacheRate', 'kpiExactCacheRate', 'kpiSubCacheRate', 'kpiDeltaCacheRate',
    'kpiValAvg', 'kpiExactAvg', 'kpiSubAvg', 'kpiDeltaAvg',
    'kpiCardSpeed', 'kpiValSpeed', 'kpiExactSpeed', 'kpiSubSpeed', 'kpiDeltaSpeed'
  ];
  for (const id of kpiIds) {
    App.dom[id] = ctx.document.getElementById(id);
  }

  App.renderKpis({
    totalInput: 1000,
    totalCache: 9000,
    totalOutput: 500,
    totalTokens: 10500,
    reqCount: 10,
    rootConvCount: 2,
    includedSubCount: 0,
    activeDays: 1,
    activeHours: 2,
    cacheRate: 0.9,
    avgPerReq: 1050,
    speedSampleCount: 10,
    speedValidOutSum: 500,
    speedValidDurSum: 6.25,
    speedWeighted: 80,
    speedP50: 75.5,
    speedP90: 110,
    speedAvgDur: 0.625,
    speedCoverage: 100,
    prev: {
      label: '昨日',
      rangeText: '2026-12-16',
      totalInput: 800,
      totalCache: 7200,
      totalOutput: 400,
      totalTokens: 8400,
      reqCount: 8,
      mainConvs: 2,
      cacheRate: 0.9,
      avgPerReq: 1050,
      speedWeighted: 64
    }
  });

  assert.equal(App.dom.kpiValSpeed.innerHTML, '80.0<span class="kpi-unit">tok/s</span>');
  assert.equal(App.dom.kpiExactSpeed.textContent, '均耗时 0.6 s');
  assert.equal(App.dom.kpiExactSpeed.classList.contains('is-empty'), false);
  assert.equal(App.dom.kpiSubSpeed.textContent, 'P50 75.5 · P90 110');
  assert.equal(App.dom.kpiDeltaSpeed.hidden, false);
  assert.match(App.dom.kpiDeltaSpeed.innerHTML, /25\.0%/);

  // When no valid speed samples exist, show placeholder and hide delta
  App.renderKpis({
    totalInput: 0,
    totalCache: 0,
    totalOutput: 0,
    totalTokens: 0,
    reqCount: 0,
    rootConvCount: 0,
    includedSubCount: 0,
    activeDays: 0,
    activeHours: 0,
    cacheRate: 0,
    avgPerReq: 0,
    speedSampleCount: 0,
    speedValidOutSum: 0,
    speedValidDurSum: 0,
    speedWeighted: null,
    speedP50: null,
    speedP90: null,
    speedAvgDur: null,
    speedCoverage: 0,
    prev: { label: '昨日', rangeText: '2026-12-16', speedWeighted: 64 }
  });
  assert.equal(App.dom.kpiValSpeed.textContent, '—');
  assert.equal(App.dom.kpiExactSpeed.classList.contains('is-empty'), true);
  assert.equal(App.dom.kpiDeltaSpeed.hidden, true);
});
