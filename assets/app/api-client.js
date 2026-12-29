/* Antigravity Token Dashboard - Server SQLite API Client with Per-Channel AbortController */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;
  var UrlB = App.ApiUrlBuilder;

  var channels = {
    meta: null,
    overview: null,
    heatmap: null,
    conversations: null,
    drawer: null,
    quota: null
  };
  var DATA_CHANNELS = ['meta', 'overview', 'heatmap', 'conversations', 'drawer'];

  function isAbortError(err) {
    return Boolean(err && err.isAborted === true);
  }

  function makeSupersedeError() {
    var err = new Error('REQUEST_SUPERSEDED');
    err.isAborted = true;
    return err;
  }

  function clearSlotTimer(slot) {
    if (slot && slot.timer) {
      clearTimeout(slot.timer);
      slot.timer = null;
    }
  }

  function abortChannel(name) {
    var slot = channels[name];
    if (!slot) return;
    slot.abortedBySupersede = true;
    clearSlotTimer(slot);
    if (slot.controller) {
      try {
        slot.controller.abort();
      } catch (e) {}
    }
    channels[name] = null;
  }

  function abortAllApiChannels() {
    for (var i = 0; i < DATA_CHANNELS.length; i++) abortChannel(DATA_CHANNELS[i]);
  }

  function parseApiResponse(res, slot) {
    if (slot.abortedBySupersede) throw makeSupersedeError();
    if (res.ok) return res.json();
    return res.json().catch(function (parseErr) {
      if (slot.abortedBySupersede || slot.abortedByTimeout || (parseErr && parseErr.name === 'AbortError')) {
        throw parseErr;
      }
      return {};
    }).then(function (body) {
      if (slot.abortedBySupersede) throw makeSupersedeError();
      var httpErr = new Error((body && body.error) || ('HTTP ' + res.status));
      httpErr.status = res.status;
      throw httpErr;
    });
  }

  function validateApiBody(channel, slot, body) {
    clearSlotTimer(slot);
    if (slot.abortedBySupersede) throw makeSupersedeError();
    if (channels[channel] === slot) channels[channel] = null;

    // 统一检测服务端 data_version 漂移：避免外部重建 SQLite 后模型下标错位导致错误计价（quota 通道与 SQLite 版本无关）
    if (
      channel !== 'meta' &&
      channel !== 'quota' &&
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
  }

  function normalizeApiFetchError(channel, slot, limit, err) {
    clearSlotTimer(slot);
    if (channels[channel] === slot) channels[channel] = null;
    if (err && err.isAborted === true) throw err;
    if (slot.abortedBySupersede) throw makeSupersedeError();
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
  }

  function openChannelSlot(channel, timeoutMs) {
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
    return { slot: slot, limit: limit, controller: controller };
  }

  function apiFetchJson(channel, url, timeoutMs, fetchOverride) {
    if (typeof fetch !== 'function') {
      var noFetch = new Error('当前环境不支持网络请求');
      noFetch.isNetwork = true;
      return Promise.reject(noFetch);
    }

    var opened = openChannelSlot(channel, timeoutMs);
    var fetchOpts = Object.assign({ method: 'GET', cache: 'no-cache' }, fetchOverride || {});
    if (opened.controller) fetchOpts.signal = opened.controller.signal;

    return fetch(url, fetchOpts)
      .then(function (res) { return parseApiResponse(res, opened.slot); })
      .then(function (body) { return validateApiBody(channel, opened.slot, body); })
      .catch(function (err) { return normalizeApiFetchError(channel, opened.slot, opened.limit, err); });
  }

  function fetchMeta(timeoutMs) {
    return apiFetchJson('meta', '/api/meta', timeoutMs || 15000);
  }

  function fetchOverview(opts) {
    return apiFetchJson('overview', UrlB.buildOverviewUrl(opts), App.DATA_TIMEOUT_MS);
  }

  function fetchHeatmap(opts) {
    return apiFetchJson('heatmap', UrlB.buildHeatmapUrl(opts), App.DATA_TIMEOUT_MS);
  }

  function fetchConversations(opts) {
    return apiFetchJson('conversations', UrlB.buildConversationsUrl(opts), App.DATA_TIMEOUT_MS);
  }

  function fetchConversationDetail(convId, rollup, opts) {
    return apiFetchJson('drawer', UrlB.buildConversationDetailUrl(convId, rollup, opts), App.DATA_TIMEOUT_MS);
  }

  function fetchQuota(timeoutMs) {
    return apiFetchJson('quota', '/api/quota', timeoutMs || 15000, { cache: 'no-store' });
  }

  function requestQuotaRefresh(opts) {
    var o = opts || {};
    var body = JSON.stringify({
      async: o.async !== false,
      force: Boolean(o.force)
    });
    return apiFetchJson('quota', '/api/quota/refresh', o.timeoutMs || 25000, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: body,
      cache: 'no-store'
    });
  }

  App.ApiClient = {
    SORT_KEY_TO_API: UrlB.SORT_KEY_TO_API,
    mapSortKeyToApi: UrlB.mapSortKeyToApi,
    isAbortError: isAbortError,
    getLocalTimeZone: UrlB.getLocalTimeZone,
    abortChannel: abortChannel,
    abortAll: abortAllApiChannels,
    encodeQueryPairs: UrlB.encodeQueryPairs,
    buildFilterQueryPairs: UrlB.buildFilterQueryPairs,
    buildOverviewUrl: UrlB.buildOverviewUrl,
    buildHeatmapUrl: UrlB.buildHeatmapUrl,
    buildConversationsUrl: UrlB.buildConversationsUrl,
    buildConversationDetailUrl: UrlB.buildConversationDetailUrl,
    fetchMeta: fetchMeta,
    fetchOverview: fetchOverview,
    fetchHeatmap: fetchHeatmap,
    fetchConversations: fetchConversations,
    fetchConversationDetail: fetchConversationDetail,
    fetchQuota: fetchQuota,
    requestQuotaRefresh: requestQuotaRefresh
  };
  App.isAbortError = isAbortError;
  App.abortAllApiChannels = abortAllApiChannels;
})(typeof window !== 'undefined' ? window : globalThis);
