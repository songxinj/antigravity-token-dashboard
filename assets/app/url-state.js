/* Antigravity Token Dashboard - URL Query Serialization & Parsing */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  var VALID_PRESETS = ['today', '24h', 'yesterday', '3d', '7d', '30d', '90d', 'all', 'custom'];
  var VALID_TABS = { conv: true, model: true, tool: true };
  var VALID_HM_SCOPES = { all: true, '30d': true, '7d': true, follow: true };
  var VALID_HM_METRICS = { tokens: true, requests: true };
  var VALID_TOOLS_METRICS = { calls: true, tokens: true, dur: true };
  var DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
  var MAX_URL_QUERY_LEN = 1000;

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
    if (!d || !d.convId) return null;
    return { id: String(d.convId), rollup: d.rollup !== false };
  }

  // 最小集合编码：选中超过总数一半时改用反选参数（xmodel / xws），防止“全选取消少数项”导致 URL 暴涨
  function encodeModelSelection(params) {
    var allModels = state.sortedModels || [];
    if (!allModels.length || state.selectedModels.size === allModels.length) return;
    if (state.selectedModels.size === 0) {
      params.set('model', '__none__');
      return;
    }
    var invert = state.selectedModels.size > allModels.length / 2;
    var key = invert ? 'xmodel' : 'model';
    for (var i = 0; i < allModels.length; i++) {
      var has = state.selectedModels.has(allModels[i].idx);
      if (invert ? !has : has) params.append(key, allModels[i].name);
    }
  }

  function encodeWorkspaceSelection(params) {
    var allWs = state.workspaces || [];
    if (!allWs.length || state.selectedWorkspaces.size === allWs.length) return;
    if (state.selectedWorkspaces.size === 0) {
      params.set('ws', '__none__');
      return;
    }
    var invert = state.selectedWorkspaces.size > allWs.length / 2;
    var key = invert ? 'xws' : 'ws';
    for (var i = 0; i < allWs.length; i++) {
      var has = state.selectedWorkspaces.has(allWs[i].name);
      if (invert ? !has : has) params.append(key, allWs[i].name);
    }
  }

  // 长度硬上限保护：极端多选场景下按低优先级丢弃超长筛选列表，确保 URL 查询串不超过 1KB
  function trimUrlParamsToCap(params) {
    var qs = params.toString();
    if (qs.length <= MAX_URL_QUERY_LEN) return qs;
    var trimKeys = ['ws', 'xws', 'model', 'xmodel', 'q'];
    for (var i = 0; i < trimKeys.length && qs.length > MAX_URL_QUERY_LEN; i++) {
      if (params.has(trimKeys[i])) {
        params.delete(trimKeys[i]);
        qs = params.toString();
      }
    }
    return qs;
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

    encodeModelSelection(params);
    encodeWorkspaceSelection(params);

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
    return trimUrlParamsToCap(params);
  }

  function parseDateAndCollectionParams(params, parsed) {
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
    return hasAny;
  }

  function parseViewAndDrawerParams(params, parsed) {
    var hasAny = false;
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
    return hasAny;
  }

  function parseUrlStateFromSearch(searchStr) {
    if (!searchStr || typeof searchStr !== 'string') return null;
    var raw = searchStr.charAt(0) === '?' ? searchStr.slice(1) : searchStr;
    if (!raw) return null;
    var params = new URLSearchParams(raw);
    var parsed = {};
    var hasLeft = parseDateAndCollectionParams(params, parsed);
    var hasRight = parseViewAndDrawerParams(params, parsed);
    return (hasLeft || hasRight) ? parsed : null;
  }

  App.VALID_URL_PRESETS = VALID_PRESETS;
  App.validateIsoDate = validateIsoDate;
  App.canUseHistoryApi = canUseHistoryApi;
  App.getActiveSearchQuery = getActiveSearchQuery;
  App.getActiveDrawerTarget = getActiveDrawerTarget;
  App.serializeStateToQuery = serializeStateToQuery;
  App.parseUrlStateFromSearch = parseUrlStateFromSearch;
})(typeof window !== 'undefined' ? window : globalThis);
