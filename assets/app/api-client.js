/* Antigravity Token Dashboard - Server SQLite API Client with Per-Channel AbortController */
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

  // Independent AbortController slots so rapid clicks/typing cancel stale in-flight responses cleanly
  var channels = {
    meta: null,
    overview: null,
    heatmap: null,
    conversations: null,
    drawer: null
  };
  var MIN_QUERY_EPOCH = 0;
  var MAX_QUERY_EPOCH = 4102444800;

  function mapSortKeyToApi(sortKey) {
    return SORT_KEY_TO_API[sortKey] || 'total';
  }

  function isAbortError(err) {
    return Boolean(err && err.isAborted === true);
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

  function abortChannel(name) {
    var slot = channels[name];
    if (!slot) return;
    slot.abortedBySupersede = true;
    if (slot.timer) {
      clearTimeout(slot.timer);
      slot.timer = null;
    }
    if (slot.controller) {
      try {
        slot.controller.abort();
      } catch (e) {}
    }
    channels[name] = null;
  }

  function abortAllApiChannels() {
    var keys = Object.keys(channels);
    for (var i = 0; i < keys.length; i++) {
      abortChannel(keys[i]);
    }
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

    var pairs = [
      ['preset', preset],
      ['tz_offset', tzOffset]
    ];
    if (tzName) {
      pairs.push(['tz', tzName]);
    }

    if (preset === '24h') {
      var rawRollingEnd = (typeof o.rollingEndSec === 'number' && o.rollingEndSec > 0)
        ? Math.floor(o.rollingEndSec)
        : (state.rolling24hEndSec > 0 ? Math.floor(state.rolling24hEndSec) : rawNowTs);
      // 量化至 60s 边界且不截断最近一分钟内的新记录；窗口严格 86400s：[rollingEnd - 86399, rollingEnd + 1)
      var rollingEnd = quantizeMinuteCeil(rawRollingEnd);
      pairs.push(['start', rollingEnd - 86399]);
      pairs.push(['end', rollingEnd + 1]);
      if (includeNowTs) {
        pairs.push(['now_ts', rollingEnd]);
      }
    } else if (preset === 'all') {
      // 全部区间不依赖 now_ts，省略以最大化命中服务端 LRU 与 HTTP 304
    } else {
      var s = o.startDate !== undefined ? o.startDate : state.startDate;
      var e = o.endDate !== undefined ? o.endDate : state.endDate;
      if (s && e && s > e) {
        var tmp = s;
        s = e;
        e = tmp;
      }
      var startEpoch = s ? App.parseLocalDayStartEpoch(s) : NaN;
      var endEpoch = e ? App.parseLocalNextDayStartEpoch(e) : NaN;
      if (isFinite(startEpoch)) {
        startEpoch = Math.max(MIN_QUERY_EPOCH, Math.min(MAX_QUERY_EPOCH, startEpoch));
      }
      if (isFinite(endEpoch)) {
        endEpoch = Math.max(MIN_QUERY_EPOCH, Math.min(MAX_QUERY_EPOCH, endEpoch));
      }
      if (isFinite(startEpoch) && isFinite(endEpoch) && endEpoch <= startEpoch) {
        endEpoch = Math.min(MAX_QUERY_EPOCH, startEpoch + 86400);
        if (endEpoch <= startEpoch) startEpoch = Math.max(MIN_QUERY_EPOCH, endEpoch - 86400);
      }
      if (isFinite(startEpoch)) pairs.push(['start', startEpoch]);
      if (isFinite(endEpoch)) pairs.push(['end', endEpoch]);

      if (includeNowTs && preset !== 'yesterday') {
        var todayStr = App.toLocalDateStr(new Date(rawNowTs * 1000));
        var touchesToday = preset === 'today' || !e || e === todayStr;
        if (touchesToday) {
          pairs.push(['now_ts', quantizeMinuteFloor(rawNowTs)]);
        }
      }
    }

    // Model filter: omit when all selected; send models=none when empty; sorted CSV otherwise
    var totalModels = Array.isArray(state.sortedModels) ? state.sortedModels.length : 0;
    var selModels = o.selectedModels !== undefined ? o.selectedModels : state.selectedModels;
    if (totalModels > 0 && selModels) {
      if (selModels.size === 0) {
        pairs.push(['models', 'none']);
      } else if (selModels.size < totalModels) {
        var mArr = Array.from(selModels)
          .map(function (v) { return Number(v); })
          .filter(function (v) { return isFinite(v) && v >= 0; })
          .sort(function (a, b) { return a - b; });
        pairs.push(['models', mArr.length ? mArr.join(',') : 'none']);
      }
    }

    // Workspace filter: omit when all selected; send workspaces_none=1 when empty;
    // when >4 workspaces exist and more than half are selected, send exclude_workspace=... to keep query URLs short.
    var totalWs = Array.isArray(state.workspaces) ? state.workspaces.length : 0;
    var selWs = o.selectedWorkspaces !== undefined ? o.selectedWorkspaces : state.selectedWorkspaces;
    if (totalWs > 0 && selWs) {
      if (selWs.size === 0) {
        pairs.push(['workspaces_none', '1']);
      } else if (selWs.size < totalWs) {
        if (totalWs > 4 && selWs.size > totalWs / 2) {
          var exclArr = [];
          for (var xi = 0; xi < totalWs; xi++) {
            var wsName = String(state.workspaces[xi].name);
            if (!selWs.has(wsName)) exclArr.push(wsName);
          }
          exclArr.sort();
          for (var xj = 0; xj < exclArr.length; xj++) {
            pairs.push(['exclude_workspace', exclArr[xj]]);
          }
        } else {
          var wArr = Array.from(selWs).map(String).sort();
          if (wArr.length === 0) {
            pairs.push(['workspaces_none', '1']);
          } else {
            for (var wi = 0; wi < wArr.length; wi++) {
              pairs.push(['workspace', wArr[wi]]);
            }
          }
        }
      }
    }

    return pairs;
  }

  function buildOverviewUrl(opts) {
    var o = Object.assign({ includeNowTs: true }, opts || {});
    var pairs = buildFilterQueryPairs(o);
    var hmScope = o.heatmapScope !== undefined ? o.heatmapScope : (state.heatmapScope || 'all');
    if (hmScope && hmScope !== 'follow') {
      pairs.push(['heatmap_scope', hmScope]);
      if ((hmScope === '7d' || hmScope === '30d') && o.includeNowTs !== false) {
        var hasNowTs = false;
        for (var i = 0; i < pairs.length; i++) {
          if (pairs[i][0] === 'now_ts') {
            hasNowTs = true;
            break;
          }
        }
        if (!hasNowTs) {
          var rawNow = (typeof o.nowTs === 'number' && isFinite(o.nowTs) && o.nowTs > 0)
            ? Math.floor(o.nowTs)
            : Math.floor(Date.now() / 1000);
          pairs.push(['now_ts', quantizeMinuteFloor(rawNow)]);
        }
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
    var pageSize = Math.max(1, Math.min(100, Math.floor(Number(o.pageSize !== undefined ? o.pageSize : defaultPs) || defaultPs)));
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

  function apiFetchJson(channel, url, timeoutMs) {
    if (typeof fetch !== 'function') {
      var noFetch = new Error('当前环境不支持网络请求');
      noFetch.isNetwork = true;
      return Promise.reject(noFetch);
    }

    abortChannel(channel);
    var controller = typeof AbortController === 'function' ? new AbortController() : null;
    var slot = {
      controller: controller,
      abortedBySupersede: false,
      abortedByTimeout: false,
      timer: null
    };
    channels[channel] = slot;

    var defaultTimeout = App.DATA_TIMEOUT_MS || 60000;
    var limit = typeof timeoutMs === 'number' && timeoutMs > 0 ? timeoutMs : defaultTimeout;
    if (controller) {
      slot.timer = setTimeout(function () {
        slot.abortedByTimeout = true;
        try {
          controller.abort();
        } catch (e) {}
      }, limit);
    }

    function clearSlotTimer() {
      if (slot.timer) {
        clearTimeout(slot.timer);
        slot.timer = null;
      }
    }

    var fetchOpts = { method: 'GET', cache: 'no-cache' };
    if (controller) fetchOpts.signal = controller.signal;

    // 使用 .then(...).then(...).catch(...) 确保响应体 res.json() 阶段的 AbortError 与超时同样受保护
    return fetch(url, fetchOpts)
      .then(function (res) {
        if (slot.abortedBySupersede) {
          var supErr = new Error('REQUEST_SUPERSEDED');
          supErr.isAborted = true;
          throw supErr;
        }
        if (!res.ok) {
          return res.json().catch(function (parseErr) {
            if (slot.abortedBySupersede || slot.abortedByTimeout || (parseErr && parseErr.name === 'AbortError')) {
              throw parseErr;
            }
            return {};
          }).then(function (body) {
            if (slot.abortedBySupersede) {
              var supErrHttp = new Error('REQUEST_SUPERSEDED');
              supErrHttp.isAborted = true;
              throw supErrHttp;
            }
            var httpErr = new Error((body && body.error) || ('HTTP ' + res.status));
            httpErr.status = res.status;
            throw httpErr;
          });
        }
        return res.json();
      })
      .then(function (body) {
        clearSlotTimer();
        if (slot.abortedBySupersede) {
          var supErr2 = new Error('REQUEST_SUPERSEDED');
          supErr2.isAborted = true;
          throw supErr2;
        }
        if (channels[channel] === slot) channels[channel] = null;

        // 统一检测服务端 data_version 漂移：避免外部重建 SQLite 后模型下标错位导致错误计价
        if (
          channel !== 'meta' &&
          state.dataMode === 'server' &&
          body &&
          body.data_version &&
          state.dataVersion &&
          String(body.data_version) !== String(state.dataVersion)
        ) {
          if (typeof App.handleDataVersionDrift === 'function') {
            App.handleDataVersionDrift(String(body.data_version));
          }
          var driftErr = new Error('DATA_VERSION_DRIFT');
          driftErr.isAborted = true;
          driftErr.isVersionDrift = true;
          throw driftErr;
        }
        return body;
      })
      .catch(function (err) {
        clearSlotTimer();
        if (channels[channel] === slot) channels[channel] = null;
        if (err && err.isAborted === true) throw err;
        if (slot.abortedBySupersede) {
          var supErr3 = new Error('REQUEST_SUPERSEDED');
          supErr3.isAborted = true;
          throw supErr3;
        }
        if (slot.abortedByTimeout) {
          var tErr = new Error('请求超时（' + Math.round(limit / 1000) + ' 秒）');
          tErr.isTimeout = true;
          throw tErr;
        }
        if (err && err.name === 'AbortError') {
          var aErr = new Error('REQUEST_ABORTED');
          aErr.isAborted = true;
          throw aErr;
        }
        if (err && typeof err.status === 'number') throw err;
        if (err && err.name === 'SyntaxError') {
          var pErr = new Error('响应数据解析失败');
          pErr.isParse = true;
          throw pErr;
        }
        var nErr = new Error('无法连接本地服务');
        nErr.isNetwork = true;
        throw nErr;
      });
  }

  function fetchMeta(timeoutMs) {
    return apiFetchJson('meta', '/api/meta', timeoutMs || 15000);
  }

  function fetchOverview(opts) {
    return apiFetchJson('overview', buildOverviewUrl(opts), App.DATA_TIMEOUT_MS);
  }

  function fetchHeatmap(opts) {
    return apiFetchJson('heatmap', buildOverviewUrl(opts), App.DATA_TIMEOUT_MS);
  }

  function fetchConversations(opts) {
    return apiFetchJson('conversations', buildConversationsUrl(opts), App.DATA_TIMEOUT_MS);
  }

  function fetchConversationDetail(convId, rollup, opts) {
    return apiFetchJson('drawer', buildConversationDetailUrl(convId, rollup, opts), App.DATA_TIMEOUT_MS);
  }

  App.ApiClient = {
    SORT_KEY_TO_API: SORT_KEY_TO_API,
    mapSortKeyToApi: mapSortKeyToApi,
    isAbortError: isAbortError,
    getLocalTimeZone: getLocalTimeZone,
    abortChannel: abortChannel,
    abortAll: abortAllApiChannels,
    encodeQueryPairs: encodeQueryPairs,
    buildFilterQueryPairs: buildFilterQueryPairs,
    buildOverviewUrl: buildOverviewUrl,
    buildConversationsUrl: buildConversationsUrl,
    buildConversationDetailUrl: buildConversationDetailUrl,
    buildExportConversationsCsvUrl: buildExportConversationsCsvUrl,
    fetchMeta: fetchMeta,
    fetchOverview: fetchOverview,
    fetchHeatmap: fetchHeatmap,
    fetchConversations: fetchConversations,
    fetchConversationDetail: fetchConversationDetail
  };
  App.isAbortError = isAbortError;
  App.abortAllApiChannels = abortAllApiChannels;
})(typeof window !== 'undefined' ? window : globalThis);
