/* Antigravity Token Dashboard - Server API Query & Endpoint URL Builders */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  var SORT_KEY_TO_API = {
    title: 'title',
    workspace: 'workspace',
    mainModel: 'main_model',
    requests: 'requests',
    input: 'input',
    cache_read: 'cache_read',
    output: 'output',
    total: 'total',
    avgSpeed: 'speed',
    last_ts: 'last_ts'
  };
  var MIN_QUERY_EPOCH = 0;
  var MAX_QUERY_EPOCH = 4102444800;

  function mapSortKeyToApi(sortKey) {
    return SORT_KEY_TO_API[sortKey] || 'total';
  }

  function getLocalTimeZone() {
    try {
      if (typeof Intl !== 'undefined' && typeof Intl.DateTimeFormat === 'function') {
        var tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
        if (tz && typeof tz === 'string') return tz.trim();
      }
    } catch (e) {}
    return '';
  }

  function quantizeMinuteFloor(tsSec) {
    return Math.floor(tsSec / 60) * 60;
  }

  function quantizeMinuteCeil(tsSec) {
    return Math.ceil(tsSec / 60) * 60;
  }

  function encodeQueryPairs(pairs) {
    var parts = [];
    for (var i = 0; i < pairs.length; i++) {
      var k = pairs[i][0];
      var v = pairs[i][1];
      if (v === undefined || v === null) continue;
      parts.push(encodeURIComponent(String(k)) + '=' + encodeURIComponent(String(v)));
    }
    return parts.join('&');
  }

  function appendTimeQueryPairs(pairs, o, preset, rawNowTs, includeNowTs) {
    if (preset === '24h') {
      var rawRollingEnd = (typeof o.rollingEndSec === 'number' && o.rollingEndSec > 0)
        ? Math.floor(o.rollingEndSec)
        : (state.rolling24hEndSec > 0 ? Math.floor(state.rolling24hEndSec) : rawNowTs);
      // 量化至 60s 边界且不截断最近一分钟内的新记录；窗口严格 86400s：[rollingEnd - 86399, rollingEnd + 1)
      var rollingEnd = quantizeMinuteCeil(rawRollingEnd);
      pairs.push(['start', rollingEnd - 86399]);
      pairs.push(['end', rollingEnd + 1]);
      if (includeNowTs) pairs.push(['now_ts', rollingEnd]);
      return;
    }
    if (preset === 'all') return;

    var s = o.startDate !== undefined ? o.startDate : state.startDate;
    var e = o.endDate !== undefined ? o.endDate : state.endDate;
    if (s && e && s > e) {
      var tmp = s;
      s = e;
      e = tmp;
    }
    var startEpoch = s ? App.parseLocalDayStartEpoch(s) : NaN;
    var endEpoch = e ? App.parseLocalNextDayStartEpoch(e) : NaN;
    if (isFinite(startEpoch)) startEpoch = Math.max(MIN_QUERY_EPOCH, Math.min(MAX_QUERY_EPOCH, startEpoch));
    if (isFinite(endEpoch)) endEpoch = Math.max(MIN_QUERY_EPOCH, Math.min(MAX_QUERY_EPOCH, endEpoch));
    if (isFinite(startEpoch) && isFinite(endEpoch) && endEpoch <= startEpoch) {
      endEpoch = Math.min(MAX_QUERY_EPOCH, startEpoch + 86400);
      if (endEpoch <= startEpoch) startEpoch = Math.max(MIN_QUERY_EPOCH, endEpoch - 86400);
    }
    if (isFinite(startEpoch)) pairs.push(['start', startEpoch]);
    if (isFinite(endEpoch)) pairs.push(['end', endEpoch]);

    if (includeNowTs && preset !== 'yesterday') {
      var todayStr = App.toLocalDateStr(new Date(rawNowTs * 1000));
      if (preset === 'today' || !e || e === todayStr) {
        pairs.push(['now_ts', quantizeMinuteFloor(rawNowTs)]);
      }
    }
  }

  function appendModelQueryPairs(pairs, o) {
    var totalModels = Array.isArray(state.sortedModels) ? state.sortedModels.length : 0;
    var selModels = o.selectedModels !== undefined ? o.selectedModels : state.selectedModels;
    if (!totalModels || !selModels || selModels.size === totalModels) return;
    if (selModels.size === 0) {
      pairs.push(['models', 'none']);
      return;
    }
    var mArr = Array.from(selModels)
      .map(function (v) { return Number(v); })
      .filter(function (v) { return isFinite(v) && v >= 0; })
      .sort(function (a, b) { return a - b; });
    pairs.push(['models', mArr.length ? mArr.join(',') : 'none']);
  }

  function appendWorkspaceQueryPairs(pairs, o) {
    var totalWs = Array.isArray(state.workspaces) ? state.workspaces.length : 0;
    var selWs = o.selectedWorkspaces !== undefined ? o.selectedWorkspaces : state.selectedWorkspaces;
    if (!totalWs || !selWs || selWs.size === totalWs) return;
    if (selWs.size === 0) {
      pairs.push(['workspaces_none', '1']);
      return;
    }
    if (totalWs > 4 && selWs.size > totalWs / 2) {
      var exclArr = [];
      for (var xi = 0; xi < totalWs; xi++) {
        var wsName = String(state.workspaces[xi].name);
        if (!selWs.has(wsName)) exclArr.push(wsName);
      }
      exclArr.sort();
      for (var xj = 0; xj < exclArr.length; xj++) pairs.push(['exclude_workspace', exclArr[xj]]);
      return;
    }
    var wArr = Array.from(selWs).map(String).sort();
    if (!wArr.length) {
      pairs.push(['workspaces_none', '1']);
      return;
    }
    for (var wi = 0; wi < wArr.length; wi++) pairs.push(['workspace', wArr[wi]]);
  }

  function buildFilterQueryPairs(opts) {
    var o = opts || {};
    var includeNowTs = Boolean(o.includeNowTs);
    var preset = o.preset !== undefined ? o.preset : (state.preset || 'today');
    var tzOffset = (typeof o.tzOffset === 'number' && isFinite(o.tzOffset))
      ? Math.round(o.tzOffset)
      : new Date().getTimezoneOffset();
    var tzName = o.tz !== undefined ? String(o.tz || '').trim() : getLocalTimeZone();
    var rawNowTs = (typeof o.nowTs === 'number' && isFinite(o.nowTs) && o.nowTs > 0)
      ? Math.floor(o.nowTs)
      : Math.floor(Date.now() / 1000);

    var pairs = [['preset', preset], ['tz_offset', tzOffset]];
    if (tzName) pairs.push(['tz', tzName]);

    appendTimeQueryPairs(pairs, o, preset, rawNowTs, includeNowTs);
    appendModelQueryPairs(pairs, o);
    appendWorkspaceQueryPairs(pairs, o);
    return pairs;
  }

  function ensureHeatmapNowTsPair(pairs, o) {
    for (var i = 0; i < pairs.length; i++) {
      if (pairs[i][0] === 'now_ts') return;
    }
    var rawNow = (typeof o.nowTs === 'number' && isFinite(o.nowTs) && o.nowTs > 0)
      ? Math.floor(o.nowTs)
      : Math.floor(Date.now() / 1000);
    pairs.push(['now_ts', quantizeMinuteFloor(rawNow)]);
  }

  function buildOverviewUrl(opts) {
    var o = Object.assign({ includeNowTs: true }, opts || {});
    var pairs = buildFilterQueryPairs(o);
    var hmScope = o.heatmapScope !== undefined ? o.heatmapScope : (state.heatmapScope || 'all');
    if (hmScope && hmScope !== 'follow') {
      pairs.push(['heatmap_scope', hmScope]);
      if ((hmScope === '7d' || hmScope === '30d') && o.includeNowTs !== false) {
        ensureHeatmapNowTsPair(pairs, o);
      }
    }
    var qs = encodeQueryPairs(pairs);
    return '/api/overview' + (qs ? ('?' + qs) : '');
  }

  function buildConversationsUrl(opts) {
    var o = Object.assign({}, opts || {}, { includeNowTs: false });
    var pairs = buildFilterQueryPairs(o);
    var search = (o.search !== undefined ? o.search : (state.search || '')).trim();
    if (search) pairs.push(['search', search]);
    var sortKey = o.sortKey !== undefined ? o.sortKey : state.sortKey;
    var sortDir = (o.sortDir !== undefined ? o.sortDir : state.sortDir) === 'asc' ? 'asc' : 'desc';
    var page = Math.max(1, Math.floor(Number(o.page !== undefined ? o.page : state.page) || 1));
    var defaultPs = state.pageSize || App.PAGE_SIZE || 10;
    var rawPs = o.pageSize !== undefined ? o.pageSize : defaultPs;
    var pageSize = Math.max(1, Math.min(100, Math.floor(Number(rawPs) || defaultPs)));
    pairs.push(['sort', mapSortKeyToApi(sortKey)]);
    pairs.push(['dir', sortDir]);
    pairs.push(['page', page]);
    pairs.push(['page_size', pageSize]);
    return '/api/conversations?' + encodeQueryPairs(pairs);
  }

  function buildConversationDetailUrl(convId, rollup, opts) {
    var o = Object.assign({}, opts || {}, { includeNowTs: false });
    var pairs = buildFilterQueryPairs(o);
    pairs.push(['rollup', rollup ? '1' : '0']);
    return '/api/conversations/' + encodeURIComponent(String(convId || '')) + '?' + encodeQueryPairs(pairs);
  }

  function buildExportConversationsCsvUrl(opts) {
    var o = Object.assign({}, opts || {}, { includeNowTs: false });
    var pairs = buildFilterQueryPairs(o);
    var search = (o.search !== undefined ? o.search : (state.search || '')).trim();
    if (search) pairs.push(['search', search]);
    var sortKey = o.sortKey !== undefined ? o.sortKey : state.sortKey;
    var sortDir = (o.sortDir !== undefined ? o.sortDir : state.sortDir) === 'asc' ? 'asc' : 'desc';
    pairs.push(['sort', mapSortKeyToApi(sortKey)]);
    pairs.push(['dir', sortDir]);
    return '/api/export/conversations.csv?' + encodeQueryPairs(pairs);
  }

  App.ApiUrlBuilder = {
    SORT_KEY_TO_API: SORT_KEY_TO_API,
    mapSortKeyToApi: mapSortKeyToApi,
    getLocalTimeZone: getLocalTimeZone,
    encodeQueryPairs: encodeQueryPairs,
    buildFilterQueryPairs: buildFilterQueryPairs,
    buildOverviewUrl: buildOverviewUrl,
    buildConversationsUrl: buildConversationsUrl,
    buildConversationDetailUrl: buildConversationDetailUrl,
    buildExportConversationsCsvUrl: buildExportConversationsCsvUrl
  };
})(typeof window !== 'undefined' ? window : globalThis);
