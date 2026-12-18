/* Antigravity Token Dashboard - URL Query State Persistence & Global Keyboard Shortcuts */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  var VALID_PRESETS = ['today', '24h', 'yesterday', '3d', '7d', '30d', '90d', 'all', 'custom'];
  var CYCLE_PRESETS = ['today', '24h', 'yesterday', '3d', '7d', '30d', '90d', 'all'];
  var VALID_TABS = { conv: true, model: true, tool: true };
  var VALID_HM_SCOPES = { all: true, '30d': true, '7d': true, follow: true };
  var VALID_HM_METRICS = { tokens: true, requests: true };
  var VALID_TOOLS_METRICS = { calls: true, tokens: true, dur: true };
  var DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
  var URL_SYNC_DEBOUNCE_MS = 120;
  var MAX_URL_QUERY_LEN = 1000;

  var urlSyncTimer = null;
  var initialUrlApplied = false;

  function validateIsoDate(str) {
    if (!str || typeof str !== 'string' || !DATE_RE.test(str)) return null;
    if (typeof App.parseUserDateInput === 'function') {
      var parsed = App.parseUserDateInput(str);
      return (parsed && parsed.valid && !parsed.empty && typeof parsed.value === 'string')
        ? parsed.value
        : null;
    }
    var parts = str.split('-');
    var y = Number(parts[0]);
    var m = Number(parts[1]);
    var d = Number(parts[2]);
    if (y < 1970 || y > 2100 || m < 1 || m > 12 || d < 1 || d > 31) return null;
    var dt = new Date(y, m - 1, d);
    if (dt.getFullYear() !== y || dt.getMonth() !== m - 1 || dt.getDate() !== d) return null;
    return str;
  }

  function canUseHistoryApi() {
    try {
      return typeof window !== 'undefined' &&
        typeof location !== 'undefined' &&
        (location.protocol === 'http:' || location.protocol === 'https:') &&
        typeof history !== 'undefined' &&
        typeof history.replaceState === 'function';
    } catch (e) {
      return false;
    }
  }

  function getActiveSearchQuery() {
    if (state.tableTab === 'model') return state.modelTableSearch || '';
    if (state.tableTab === 'tool') return state.toolTableSearch || '';
    return state.search || '';
  }

  function getActiveDrawerTarget() {
    var d = state.drawer;
    if (!d) return null;
    if (state.dataMode === 'server' && d.convId) {
      return { id: String(d.convId), rollup: d.rollup !== false };
    }
    if (typeof d.viewIdx === 'number' && state.raw && state.raw.conversations && state.raw.conversations[d.viewIdx]) {
      var conv = state.raw.conversations[d.viewIdx];
      if (conv && conv.id) {
        return { id: String(conv.id), rollup: d.viewIdx === d.rootIdx };
      }
    }
    return null;
  }

  function serializeStateToQuery() {
    var params = new URLSearchParams();
    // 保留调试参数 raw=1，避免刷新或同步 URL 时丢失
    try {
      if (typeof location !== 'undefined' && location.search) {
        var existing = new URLSearchParams(location.search);
        if (existing.get('raw') === '1') params.set('raw', '1');
      }
    } catch (e) {}

    if (state.preset && state.preset !== 'today' && VALID_PRESETS.indexOf(state.preset) !== -1) {
      params.set('preset', state.preset);
    }
    if (state.preset === 'custom') {
      var validStart = validateIsoDate(state.startDate || '');
      var validEnd = validateIsoDate(state.endDate || '');
      if (validStart) params.set('start', validStart);
      if (validEnd) params.set('end', validEnd);
    }

    // 最小集合编码：选中超过总数一半时改用反选参数（xmodel / xws），防止“全选取消少数项”导致 URL 暴涨
    var allModels = state.sortedModels || [];
    if (allModels.length > 0 && state.selectedModels.size !== allModels.length) {
      if (state.selectedModels.size === 0) {
        params.set('model', '__none__');
      } else if (state.selectedModels.size > allModels.length / 2) {
        for (var xmi = 0; xmi < allModels.length; xmi++) {
          if (!state.selectedModels.has(allModels[xmi].idx)) {
            params.append('xmodel', allModels[xmi].name);
          }
        }
      } else {
        for (var mi = 0; mi < allModels.length; mi++) {
          if (state.selectedModels.has(allModels[mi].idx)) {
            params.append('model', allModels[mi].name);
          }
        }
      }
    }

    var allWs = state.workspaces || [];
    if (allWs.length > 0 && state.selectedWorkspaces.size !== allWs.length) {
      if (state.selectedWorkspaces.size === 0) {
        params.set('ws', '__none__');
      } else if (state.selectedWorkspaces.size > allWs.length / 2) {
        for (var xwi = 0; xwi < allWs.length; xwi++) {
          if (!state.selectedWorkspaces.has(allWs[xwi].name)) {
            params.append('xws', allWs[xwi].name);
          }
        }
      } else {
        for (var wi = 0; wi < allWs.length; wi++) {
          if (state.selectedWorkspaces.has(allWs[wi].name)) {
            params.append('ws', allWs[wi].name);
          }
        }
      }
    }

    if (state.tableTab && state.tableTab !== 'conv' && VALID_TABS[state.tableTab]) {
      params.set('tab', state.tableTab);
    }
    var q = getActiveSearchQuery().trim();
    if (q) params.set('q', q);

    if (state.trendMode === 'cumulative') params.set('trend', 'cumulative');
    if (state.heatmapScope && state.heatmapScope !== 'all' && VALID_HM_SCOPES[state.heatmapScope]) {
      params.set('hm_scope', state.heatmapScope);
    }
    if (state.heatmapMetric === 'requests') params.set('hm_metric', 'requests');
    if (state.toolsMetricMode && state.toolsMetricMode !== 'calls' && VALID_TOOLS_METRICS[state.toolsMetricMode]) {
      params.set('tools_metric', state.toolsMetricMode);
    }

    var drawerTarget = getActiveDrawerTarget();
    if (drawerTarget && drawerTarget.id) {
      params.set('conv', drawerTarget.id);
      if (!drawerTarget.rollup) params.set('rollup', '0');
    }

    // 长度硬上限保护：极端多选场景下按低优先级丢弃超长筛选列表，确保 URL 查询串不超过 1KB
    var qs = params.toString();
    if (qs.length > MAX_URL_QUERY_LEN) {
      var trimKeys = ['ws', 'xws', 'model', 'xmodel', 'q'];
      for (var ti = 0; ti < trimKeys.length && qs.length > MAX_URL_QUERY_LEN; ti++) {
        if (params.has(trimKeys[ti])) {
          params.delete(trimKeys[ti]);
          qs = params.toString();
        }
      }
    }
    return qs;
  }

  function parseUrlStateFromSearch(searchStr) {
    if (!searchStr || typeof searchStr !== 'string') return null;
    var raw = searchStr.charAt(0) === '?' ? searchStr.slice(1) : searchStr;
    if (!raw) return null;
    var params = new URLSearchParams(raw);
    var parsed = {};
    var hasAny = false;

    var preset = params.get('preset');
    if (preset && VALID_PRESETS.indexOf(preset) !== -1) {
      parsed.preset = preset;
      hasAny = true;
    }
    var start = validateIsoDate(params.get('start'));
    var end = validateIsoDate(params.get('end'));
    if (start) { parsed.start = start; hasAny = true; }
    if (end) { parsed.end = end; hasAny = true; }

    var models = params.getAll('model');
    if (models.length > 0) { parsed.models = models; hasAny = true; }
    var xmodels = params.getAll('xmodel');
    if (xmodels.length > 0 && !parsed.models) { parsed.excludeModels = xmodels; hasAny = true; }
    var wss = params.getAll('ws');
    if (wss.length > 0) { parsed.workspaces = wss; hasAny = true; }
    var xwss = params.getAll('xws');
    if (xwss.length > 0 && !parsed.workspaces) { parsed.excludeWorkspaces = xwss; hasAny = true; }

    var tab = params.get('tab');
    if (tab && VALID_TABS[tab]) { parsed.tab = tab; hasAny = true; }
    var q = params.get('q');
    if (q !== null && q.trim()) { parsed.q = q.trim(); hasAny = true; }

    var trend = params.get('trend');
    if (trend === 'split' || trend === 'cumulative') { parsed.trend = trend; hasAny = true; }
    var hmScope = params.get('hm_scope');
    if (hmScope && VALID_HM_SCOPES[hmScope]) { parsed.hmScope = hmScope; hasAny = true; }
    var hmMetric = params.get('hm_metric');
    if (hmMetric && VALID_HM_METRICS[hmMetric]) { parsed.hmMetric = hmMetric; hasAny = true; }
    var toolsMetric = params.get('tools_metric');
    if (toolsMetric && VALID_TOOLS_METRICS[toolsMetric]) { parsed.toolsMetric = toolsMetric; hasAny = true; }

    var conv = params.get('conv');
    if (conv && conv.trim()) {
      parsed.conv = conv.trim();
      parsed.rollup = params.get('rollup') !== '0';
      hasAny = true;
    }

    return hasAny ? parsed : null;
  }

  function applyParsedUrlState(parsed) {
    if (!parsed || !state.raw) return false;
    var now = new Date();
    if (parsed.preset === 'custom' && (parsed.start || parsed.end)) {
      state.preset = 'custom';
      if (parsed.start && parsed.end) {
        state.startDate = parsed.start <= parsed.end ? parsed.start : parsed.end;
        state.endDate = parsed.start <= parsed.end ? parsed.end : parsed.start;
      } else {
        state.startDate = parsed.start || '';
        state.endDate = parsed.end || '';
      }
      state.rolling24hEndSec = 0;
    } else if (parsed.preset && parsed.preset !== 'custom') {
      var range = App.computePresetRange(parsed.preset, now);
      state.preset = parsed.preset;
      state.startDate = range.startDate;
      state.endDate = range.endDate;
      state.rolling24hEndSec = range.rollingEndSec || 0;
    }

    if (parsed.models) {
      if (parsed.models.length === 1 && parsed.models[0] === '__none__') {
        state.selectedModels = new Set();
      } else {
        var nameToIdx = new Map();
        for (var i = 0; i < state.sortedModels.length; i++) {
          nameToIdx.set(state.sortedModels[i].name, state.sortedModels[i].idx);
        }
        var nextM = new Set();
        for (var j = 0; j < parsed.models.length; j++) {
          if (nameToIdx.has(parsed.models[j])) nextM.add(nameToIdx.get(parsed.models[j]));
        }
        if (nextM.size > 0) state.selectedModels = nextM;
      }
    } else if (parsed.excludeModels && state.sortedModels.length > 0) {
      var exclM = new Set(parsed.excludeModels);
      var keptM = new Set();
      for (var em = 0; em < state.sortedModels.length; em++) {
        if (!exclM.has(state.sortedModels[em].name)) keptM.add(state.sortedModels[em].idx);
      }
      if (keptM.size < state.sortedModels.length) state.selectedModels = keptM;
    }

    if (parsed.workspaces) {
      if (parsed.workspaces.length === 1 && parsed.workspaces[0] === '__none__') {
        state.selectedWorkspaces = new Set();
      } else {
        var wsSet = new Set(state.workspaces.map(function (w) { return w.name; }));
        var nextW = new Set();
        for (var k = 0; k < parsed.workspaces.length; k++) {
          if (wsSet.has(parsed.workspaces[k])) nextW.add(parsed.workspaces[k]);
        }
        if (nextW.size > 0) state.selectedWorkspaces = nextW;
      }
    } else if (parsed.excludeWorkspaces && state.workspaces.length > 0) {
      var exclW = new Set(parsed.excludeWorkspaces);
      var keptW = new Set();
      for (var ew = 0; ew < state.workspaces.length; ew++) {
        if (!exclW.has(state.workspaces[ew].name)) keptW.add(state.workspaces[ew].name);
      }
      if (keptW.size < state.workspaces.length) state.selectedWorkspaces = keptW;
    }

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

    if (parsed.conv) {
      if (state.dataMode === 'server') {
        state.drawer = {
          convId: parsed.conv,
          rootId: parsed.conv,
          rollup: parsed.rollup !== false,
          convIdx: -1,
          rootIdx: -1,
          titleHint: '正在加载会话详情…',
          detail: null,
          loading: true,
          error: ''
        };
      } else if (state.convIdById && state.convIdById.has(parsed.conv)) {
        var idx = state.convIdById.get(parsed.conv);
        state.drawer = { viewIdx: idx, rootIdx: state.convRoot[idx] };
      }
      if (state.drawer && dom.detailDrawer && dom.drawerBackdrop) {
        dom.detailDrawer.removeAttribute('inert');
        dom.detailDrawer.setAttribute('aria-hidden', 'false');
        dom.drawerBackdrop.hidden = false;
        dom.drawerBackdrop.classList.add('visible');
        dom.detailDrawer.classList.add('open');
      }
    }
    return true;
  }

  function applyInitialUrlState() {
    if (initialUrlApplied) return false;
    initialUrlApplied = true;
    var search = '';
    try {
      search = (typeof location !== 'undefined' && location.search) ? location.search : '';
    } catch (e) {}
    var parsed = parseUrlStateFromSearch(search);
    if (!parsed) return false;
    return applyParsedUrlState(parsed);
  }

  function syncUrlStateNow() {
    if (!state.raw || !canUseHistoryApi()) return;
    try {
      var qs = serializeStateToQuery();
      var nextUrl = location.pathname + (qs ? ('?' + qs) : '') + (location.hash || '');
      var curUrl = location.pathname + (location.search || '') + (location.hash || '');
      if (nextUrl !== curUrl) {
        history.replaceState(null, '', nextUrl);
      }
    } catch (e) {}
  }

  function scheduleUrlStateSync() {
    if (!state.raw || !canUseHistoryApi()) return;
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

  App.serializeStateToQuery = serializeStateToQuery;
  App.parseUrlStateFromSearch = parseUrlStateFromSearch;
  App.applyParsedUrlState = applyParsedUrlState;
  App.applyInitialUrlState = applyInitialUrlState;
  App.syncUrlStateNow = syncUrlStateNow;
  App.scheduleUrlStateSync = scheduleUrlStateSync;
  App.handleGlobalShortcutKeydown = handleGlobalShortcutKeydown;
  App.bindGlobalShortcuts = bindGlobalShortcuts;
})(typeof window !== 'undefined' ? window : globalThis);
