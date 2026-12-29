/* Antigravity Token Dashboard - URL State Hydration, History Sync & Global Shortcuts */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  var CYCLE_PRESETS = ['today', '24h', 'yesterday', '3d', '7d', '30d', '90d', 'all'];
  var URL_SYNC_DEBOUNCE_MS = 120;

  var urlSyncTimer = null;
  var initialUrlApplied = false;

  // 即使两端日期均为空（?preset=custom）或仅传 start/end 未带 preset，也按 custom 保留而非静默退回 today
  function applyDatePresetFromUrl(parsed, now) {
    if (parsed.preset === 'custom' || (!parsed.preset && (parsed.start || parsed.end))) {
      state.preset = 'custom';
      if (parsed.start && parsed.end) {
        state.startDate = parsed.start <= parsed.end ? parsed.start : parsed.end;
        state.endDate = parsed.start <= parsed.end ? parsed.end : parsed.start;
      } else {
        state.startDate = parsed.start || '';
        state.endDate = parsed.end || '';
      }
      state.rolling24hEndSec = 0;
      return;
    }
    if (parsed.preset) {
      var range = App.computePresetRange(parsed.preset, now);
      state.preset = parsed.preset;
      state.startDate = range.startDate;
      state.endDate = range.endDate;
      state.rolling24hEndSec = range.rollingEndSec || 0;
    }
  }

  function applyModelSelectionFromUrl(parsed) {
    if (parsed.models) {
      if (parsed.models.length === 1 && parsed.models[0] === '__none__') {
        state.selectedModels = new Set();
        return;
      }
      var nameToIdx = new Map();
      for (var i = 0; i < state.sortedModels.length; i++) {
        nameToIdx.set(state.sortedModels[i].name, state.sortedModels[i].idx);
      }
      var nextM = new Set();
      for (var j = 0; j < parsed.models.length; j++) {
        if (nameToIdx.has(parsed.models[j])) nextM.add(nameToIdx.get(parsed.models[j]));
      }
      if (nextM.size > 0) state.selectedModels = nextM;
      return;
    }
    if (!parsed.excludeModels || !state.sortedModels.length) return;
    var exclM = new Set(parsed.excludeModels);
    var keptM = new Set();
    for (var em = 0; em < state.sortedModels.length; em++) {
      if (!exclM.has(state.sortedModels[em].name)) keptM.add(state.sortedModels[em].idx);
    }
    if (keptM.size < state.sortedModels.length) state.selectedModels = keptM;
  }

  function applyWorkspaceSelectionFromUrl(parsed) {
    if (parsed.workspaces) {
      if (parsed.workspaces.length === 1 && parsed.workspaces[0] === '__none__') {
        state.selectedWorkspaces = new Set();
        return;
      }
      var wsSet = new Set();
      for (var w = 0; w < state.workspaces.length; w++) wsSet.add(state.workspaces[w].name);
      var nextW = new Set();
      for (var k = 0; k < parsed.workspaces.length; k++) {
        if (wsSet.has(parsed.workspaces[k])) nextW.add(parsed.workspaces[k]);
      }
      if (nextW.size > 0) state.selectedWorkspaces = nextW;
      return;
    }
    if (!parsed.excludeWorkspaces || !state.workspaces.length) return;
    var exclW = new Set(parsed.excludeWorkspaces);
    var keptW = new Set();
    for (var ew = 0; ew < state.workspaces.length; ew++) {
      if (!exclW.has(state.workspaces[ew].name)) keptW.add(state.workspaces[ew].name);
    }
    if (keptW.size < state.workspaces.length) state.selectedWorkspaces = keptW;
  }

  // 子智能体深链接（?conv=<subId>&rollup=0）未拉取详情前未知真实 rootId，置空待详情响应回填以防表格高亮错位
  function applyDrawerFromUrl(parsed) {
    if (!parsed.conv) return;
    var isRollup = parsed.rollup !== false;
    state.drawerLastSubId = isRollup ? null : parsed.conv;
    state.drawer = {
      convId: parsed.conv,
      rootId: isRollup ? parsed.conv : '',
      rollup: isRollup,
      convIdx: -1,
      rootIdx: -1,
      titleHint: '正在加载会话详情…',
      detail: null,
      loading: true,
      error: ''
    };
    if (state.drawer && dom.detailDrawer && dom.drawerBackdrop) {
      dom.detailDrawer.removeAttribute('inert');
      dom.detailDrawer.setAttribute('aria-hidden', 'false');
      dom.drawerBackdrop.hidden = false;
      dom.drawerBackdrop.classList.add('visible');
      dom.detailDrawer.classList.add('open');
      if (typeof App.renderDrawerContent === 'function') App.renderDrawerContent();
    }
  }

  function applyParsedUrlState(parsed) {
    if (!parsed || !state.raw) return false;
    applyDatePresetFromUrl(parsed, new Date());
    applyModelSelectionFromUrl(parsed);
    applyWorkspaceSelectionFromUrl(parsed);

    if (parsed.tab) state.tableTab = parsed.tab;
    if (parsed.q) {
      if (state.tableTab === 'model') state.modelTableSearch = parsed.q;
      else if (state.tableTab === 'tool') state.toolTableSearch = parsed.q;
      else state.search = parsed.q;
    }
    if (parsed.trend) state.trendMode = parsed.trend;
    if (parsed.hmScope) state.heatmapScope = parsed.hmScope;
    if (parsed.hmMetric) state.heatmapMetric = parsed.hmMetric;
    if (parsed.toolsMetric) state.toolsMetricMode = parsed.toolsMetric;

    applyDrawerFromUrl(parsed);
    return true;
  }

  function applyInitialUrlState() {
    if (initialUrlApplied) return false;
    initialUrlApplied = true;
    var search = '';
    try {
      search = (typeof location !== 'undefined' && location.search) ? location.search : '';
    } catch (e) {}
    var parsed = App.parseUrlStateFromSearch(search);
    if (!parsed) return false;
    return applyParsedUrlState(parsed);
  }

  function syncUrlStateNow() {
    if (!state.raw || !App.canUseHistoryApi()) return;
    try {
      var qs = App.serializeStateToQuery();
      var nextUrl = location.pathname + (qs ? ('?' + qs) : '') + (location.hash || '');
      var curUrl = location.pathname + (location.search || '') + (location.hash || '');
      if (nextUrl !== curUrl) history.replaceState(null, '', nextUrl);
    } catch (e) {}
  }

  function scheduleUrlStateSync() {
    if (!state.raw || !App.canUseHistoryApi()) return;
    if (urlSyncTimer) clearTimeout(urlSyncTimer);
    urlSyncTimer = setTimeout(function () {
      urlSyncTimer = null;
      syncUrlStateNow();
    }, URL_SYNC_DEBOUNCE_MS);
  }

  function isEditableTarget(el) {
    if (!el || typeof el !== 'object') return false;
    var tag = String(el.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
    return Boolean(el.isContentEditable);
  }

  function cycleDatePreset(step) {
    if (!state.raw || typeof App.applyDatePreset !== 'function') return;
    var curIdx = CYCLE_PRESETS.indexOf(state.preset);
    var nextIdx = curIdx < 0
      ? 0
      : ((curIdx + step + CYCLE_PRESETS.length) % CYCLE_PRESETS.length);
    App.applyDatePreset(CYCLE_PRESETS[nextIdx]);
  }

  function handleGlobalShortcutKeydown(e) {
    if (!e || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
    if (state.pricingModalOpen || state.syncGuideOpen) return;
    if (isEditableTarget(e.target)) return;

    if (e.key === '/' && !state.drawer) {
      if (dom.convSearchInput && !dom.dashboardContent.hidden) {
        e.preventDefault();
        if (typeof dom.convSearchInput.scrollIntoView === 'function') {
          dom.convSearchInput.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
        dom.convSearchInput.focus();
        if (typeof dom.convSearchInput.select === 'function') dom.convSearchInput.select();
      }
      return;
    }

    if ((e.key === 'r' || e.key === 'R') && !state.drawer && state.syncAvailable && !state.isSyncing) {
      e.preventDefault();
      if (typeof App.performSync === 'function') App.performSync('incremental');
      return;
    }

    if ((e.key === '[' || e.key === ']') && !state.drawer && state.raw) {
      e.preventDefault();
      cycleDatePreset(e.key === ']' ? 1 : -1);
    }
  }

  function bindGlobalShortcuts() {
    if (typeof document === 'undefined' || typeof document.addEventListener !== 'function') return;
    document.addEventListener('keydown', handleGlobalShortcutKeydown);
  }

  App.applyParsedUrlState = applyParsedUrlState;
  App.applyInitialUrlState = applyInitialUrlState;
  App.scheduleUrlStateSync = scheduleUrlStateSync;
  App.handleGlobalShortcutKeydown = handleGlobalShortcutKeydown;
  App.bindGlobalShortcuts = bindGlobalShortcuts;
})(typeof window !== 'undefined' ? window : globalThis);
