/* Antigravity Token Dashboard - Live Sync Execution & Clock Advance */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;
  var TRANSIENT_META_RETRY_DELAYS = [250, 500];

  function handleSyncFailure(err, silent) {
    if (App.isAbortError && App.isAbortError(err)) return;
    if (silent) {
      if (err && (err.status === 409 || err.status === 503)) return;
      if (err && (err.isUnsupported || err.isNetwork)) {
        state.syncAvailable = false;
        App.pauseAutoSyncOnOffline('本地同步服务已断开，已暂停自动同步');
        return;
      }
      App.pauseAutoSyncOnOffline((err && err.message) ? ('自动同步失败，已暂停：' + err.message) : '自动同步失败，已暂停');
      return;
    }
    if (err && err.isUnsupported) {
      state.syncAvailable = false;
      App.pauseAutoSyncOnOffline('');
      App.openSyncGuideModal();
      return;
    }
    if (err && err.isNetwork) {
      state.syncAvailable = false;
      App.probeSyncHealth().then(function (ok) {
        if (ok) {
          App.showToast('同步失败：与本地服务的连接中断，请重试', true);
          if (state.autoSyncSec > 0) App.scheduleNextAutoSync();
          return;
        }
        App.pauseAutoSyncOnOffline('');
        App.showToast('本地同步服务已断开', true);
        App.openSyncGuideModal();
      });
      return;
    }
    App.showToast((err && err.message) ? ('同步失败：' + err.message) : '同步失败', true);
  }

  function classifyClockAdvance(p, nowDt, todayStr, minuteAdvanced, dayAdvanced) {
    if (p === '24h') {
      var rollingRange = App.computePresetRange('24h', nowDt);
      return rollingRange.rollingEndSec !== state.rolling24hEndSec ? { nextRange: rollingRange, overviewOnly: false } : null;
    }
    if (p === 'today' || p === '3d' || p === '7d' || p === '30d' || p === '90d') {
      var relRange = App.computePresetRange(p, nowDt);
      if (relRange.startDate !== state.startDate || relRange.endDate !== state.endDate) {
        return { nextRange: relRange, overviewOnly: false };
      }
      // 仅日内粒度（today）需随分钟推进刷新时序桶；多日自然日视图无新数据时跳过每分钟重拉
      return (p === 'today' && minuteAdvanced) ? { nextRange: null, overviewOnly: true } : null;
    }
    if (p === 'yesterday') {
      var yRange = App.computePresetRange('yesterday', nowDt);
      return (yRange.startDate !== state.startDate || yRange.endDate !== state.endDate) ? { nextRange: yRange, overviewOnly: false } : null;
    }
    if (p === 'custom' && (!state.endDate || state.endDate === todayStr)) {
      var isSingleToday = state.startDate === todayStr && state.endDate === todayStr;
      if (dayAdvanced) return { nextRange: null, overviewOnly: false };
      if (isSingleToday && minuteAdvanced) return { nextRange: null, overviewOnly: true };
      return null;
    }
    if (p === 'all' && (state.heatmapScope === '7d' || state.heatmapScope === '30d') && dayAdvanced) {
      return { nextRange: null, overviewOnly: true };
    }
    return null;
  }

  // 无变更快速路径：仅跨边界时全量刷新，同日分钟推进仅刷新 overview（跳过不依赖 now_ts 的会话列表与抽屉）
  function advanceUnchangedTimeWindow() {
    var nowDt = new Date();
    var todayStr = App.toLocalDateStr(nowDt);
    var nowHourKey = todayStr + ':' + App.pad2(nowDt.getHours());
    var nowMinuteKey = nowHourKey + ':' + App.pad2(nowDt.getMinutes());
    var prevKey = state.lastRenderMinuteKey || state.lastRenderHourKey || '';
    var minuteAdvanced = state.lastRenderMinuteKey
      ? (nowMinuteKey !== state.lastRenderMinuteKey)
      : (state.lastRenderHourKey ? (nowHourKey !== state.lastRenderHourKey) : false);
    var dayAdvanced = prevKey ? (prevKey.slice(0, 10) !== todayStr) : false;

    var plan = classifyClockAdvance(state.preset, nowDt, todayStr, minuteAdvanced, dayAdvanced);
    if (!plan) return;
    if (plan.nextRange) {
      state.startDate = plan.nextRange.startDate;
      state.endDate = plan.nextRange.endDate;
      state.rolling24hEndSec = plan.nextRange.rollingEndSec || 0;
      App.syncDateControlsUI();
    }
    state.lastRenderHourKey = nowHourKey;
    state.lastRenderMinuteKey = nowMinuteKey;
    if (plan.overviewOnly) App.recomputeAndRenderAll({ overviewOnly: true });
    else App.recomputeAndRenderAll();
  }

  function parseSyncHttpResponse(res) {
    if (res.status === 404 || res.status === 405 || res.status === 501) {
      var errUnsup = new Error('UNSUPPORTED_STATIC_SERVER');
      errUnsup.isUnsupported = true;
      throw errUnsup;
    }
    return res.json().catch(function () { return {}; }).then(function (body) {
      if (res.status === 409 || res.status === 503) {
        var errBusy = new Error(body.error || '已有同步任务正在进行，请稍后重试');
        errBusy.status = res.status;
        throw errBusy;
      }
      if (!res.ok || !body.ok) throw new Error(body.error || ('HTTP ' + res.status));
      return body;
    });
  }

  function emitSyncDoneToast(syncMeta, syncMode, prevCount, syncElapsedMs, totalCount, silent) {
    if (silent) return;
    var delta = totalCount - prevCount;
    var modeLabel = (syncMeta.mode || syncMode) === 'full' ? '全量重建' : '增量同步';
    var msg = modeLabel + '完成：' +
      (delta >= 0 ? '新增 ' + App.fmtFull(delta) : '减少 ' + App.fmtFull(-delta)) + ' 条记录（共 ' + App.fmtFull(totalCount) + ' 条）' +
      ' · 耗时 ' + (syncElapsedMs / 1000).toFixed(1) + ' s';
    if (typeof syncMeta.cache_hits === 'number' || typeof syncMeta.cache_misses === 'number') {
      msg += ' · 缓存命中 ' + App.fmtFull(syncMeta.cache_hits || 0) + ' / 重新解析 ' + App.fmtFull(syncMeta.cache_misses || 0);
    }
    App.showToast(msg);
  }

  function captureLiveSnapshot() {
    return state.raw && typeof App.captureFilterSnapshot === 'function' ? App.captureFilterSnapshot() : null;
  }

  function fetchMetaWithTransientRetry(delaysMs) {
    return App.ApiClient.fetchMeta(App.DATA_TIMEOUT_MS).catch(function (metaErr) {
      if (!metaErr || metaErr.status !== 503 || !delaysMs.length) throw metaErr;
      return new Promise(function (resolve) { setTimeout(resolve, delaysMs[0]); })
        .then(function () { return fetchMetaWithTransientRetry(delaysMs.slice(1)); });
    });
  }

  function triggerQuotaFollowSync(silent) {
    if (typeof App.triggerQuotaRefresh !== 'function') return;
    App.triggerQuotaRefresh({ silent: true, asyncMode: true, force: !silent, fromSync: true });
  }

  function applyLoadedMetaAfterSync(meta, syncMeta, syncMode, prevCount, syncElapsedMs, silent) {
    if (!meta || meta.ok !== true || !App.loadServerMeta(meta, captureLiveSnapshot())) {
      throw new Error('刷新元数据失败');
    }
    var refreshP = typeof App.getLastServerRefreshPromise === 'function' ? App.getLastServerRefreshPromise() : Promise.resolve();
    return Promise.resolve(refreshP).then(function () {
      var doneAt = Date.now();
      state.lastSyncDoneAt = doneAt;
      if (typeof App.broadcastSyncCompletion === 'function') {
        App.broadcastSyncCompletion(meta.data_version || syncMeta.data_version || '', doneAt);
      }
      emitSyncDoneToast(syncMeta, syncMode, prevCount, syncElapsedMs, Number(meta.total_records) || 0, silent);
    });
  }

  function reloadAfterChangedSync(syncMeta, syncMode, prevCount, syncElapsedMs, silent) {
    // 优先复用 /api/sync 内联的 meta 快照，省去一次 GET /api/meta 网络往返
    if (syncMeta && syncMeta.meta && syncMeta.meta.ok === true && typeof App.loadServerMeta === 'function') {
      return applyLoadedMetaAfterSync(syncMeta.meta, syncMeta, syncMode, prevCount, syncElapsedMs, silent);
    }
    if (!App.ApiClient || typeof App.loadServerMeta !== 'function') {
      return Promise.reject(new Error('本地查询引擎未就绪'));
    }
    return fetchMetaWithTransientRetry(TRANSIENT_META_RETRY_DELAYS).then(function (meta) {
      return applyLoadedMetaAfterSync(meta, syncMeta, syncMode, prevCount, syncElapsedMs, silent);
    });
  }

  function handleUnchangedSyncFastPath(syncMeta, silent) {
    var doneAt = Date.now();
    state.lastSyncDoneAt = doneAt;
    if (typeof App.broadcastSyncCompletion === 'function') {
      App.broadcastSyncCompletion((syncMeta && syncMeta.data_version) || state.dataVersion || '', doneAt);
    }
    advanceUnchangedTimeWindow();
    if (typeof App.updateHeaderMeta === 'function') App.updateHeaderMeta();
    if (dom.generatedAtBadge && state.raw) {
      var rootPart = state.raw.root ? ('数据来源根目录: ' + state.raw.root + ' · ') : '';
      dom.generatedAtBadge.title = rootPart + '上次同步检查：' + App.formatEpochLocal(Math.floor(doneAt / 1000), true) + '（无变化）';
    }
    if (!silent) App.showToast('已是最新数据（无变化）');
  }

  function executeOnlineSync(syncMode, silent) {
    App.stopAutoSyncTimer();
    var prevCount = state.serverMeta ? (Number(state.serverMeta.total_records) || 0) : 0;
    var startMs = Date.now();
    App.setSyncingUI(true, syncMode, silent);
    // 与 /api/sync 并行触发额度刷新，把 agy.exe 冷启动隐藏在 SQLite 同步与图表重绘期间
    if (state.syncAvailable) triggerQuotaFollowSync(silent);

    var syncUrl = syncMode === 'full' ? '/api/sync?full=1' : '/api/sync';
    return App.fetchWithTimeout(syncUrl, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', cache: 'no-store'
    }, App.SYNC_TIMEOUT_MS[syncMode])
      .then(parseSyncHttpResponse)
      .then(function (syncMeta) {
        var syncElapsedMs = App.extractLastSyncMs ? App.extractLastSyncMs(syncMeta) : null;
        state.lastSyncMs = syncElapsedMs !== null ? syncElapsedMs : Math.max(0, Date.now() - startMs);
        var versionDrifted = Boolean(
          syncMeta && syncMeta.data_version &&
          state.dataVersion && String(syncMeta.data_version) !== String(state.dataVersion)
        );
        if (syncMode !== 'full' && syncMeta && syncMeta.unchanged === true && !versionDrifted && state.raw) {
          handleUnchangedSyncFastPath(syncMeta, silent);
          return;
        }
        return reloadAfterChangedSync(syncMeta, syncMode, prevCount, state.lastSyncMs, silent);
      })
      .catch(function (err) { handleSyncFailure(err, silent); })
      .then(function () {
        App.setSyncingUI(false);
        if (state.autoSyncSec > 0 && state.syncAvailable) App.scheduleNextAutoSync();
      });
  }

  function performSync(modeOrOpts) {
    var silent = false;
    var syncMode = 'incremental';
    if (modeOrOpts && typeof modeOrOpts === 'object') {
      syncMode = (modeOrOpts.full === true || modeOrOpts.mode === 'full') ? 'full' : 'incremental';
      silent = Boolean(modeOrOpts.silent);
    } else if (modeOrOpts === 'full') {
      syncMode = 'full';
    }
    if (!silent) App.closeAllPopovers(null);
    if (state.isSyncing) return;
    if (state.syncAvailable) {
      executeOnlineSync(syncMode, silent);
      return;
    }
    App.probeSyncHealth().then(function (available) {
      if (!available) {
        if (silent) App.pauseAutoSyncOnOffline('本地同步服务已断开，已暂停自动同步');
        else App.openSyncGuideModal();
        return;
      }
      if (!state.isSyncing) executeOnlineSync(syncMode, silent);
    });
  }

  App.performSync = performSync;
})(typeof window !== 'undefined' ? window : globalThis);
