/* Antigravity Token Dashboard - SQLite Server Lifecycle & Dashboard Refresh */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  // 代际令牌：保证后发起的局部热力图切换绝不会被较慢返回的旧 overview 响应覆盖
  var filterGen = 0;
  var overviewReqGen = 0;
  var heatmapReqGen = 0;
  var latestHeatmapPatch = null;
  var overviewInFlight = false;
  var lastRefreshPromise = Promise.resolve();

  function isServerOverviewLoading() { return overviewInFlight; }
  function resetServerOverviewLoading() { overviewInFlight = false; }
  function getLastServerRefreshPromise() { return lastRefreshPromise; }

  var MAX_MODEL_IDX = 100000;

  function buildServerModelsArray(modelsMeta) {
    var maxIdx = -1;
    for (var i = 0; i < modelsMeta.length; i++) {
      var item = modelsMeta[i];
      if (!item || typeof item !== 'object') continue;
      var mi = Number(item.idx);
      if (Number.isInteger(mi) && mi >= 0 && mi < MAX_MODEL_IDX && mi > maxIdx) maxIdx = mi;
    }
    var modelsArr = new Array(maxIdx + 1);
    for (var j = 0; j < modelsArr.length; j++) modelsArr[j] = 'unknown';
    for (var k = 0; k < modelsMeta.length; k++) {
      var itemK = modelsMeta[k];
      if (!itemK || typeof itemK !== 'object') continue;
      var mIdx = Number(itemK.idx);
      if (Number.isInteger(mIdx) && mIdx >= 0 && mIdx <= maxIdx) {
        modelsArr[mIdx] = String(itemK.name || 'unknown');
      }
    }
    return modelsArr;
  }

  function restoreServerFiltersAndDrawer(preserveFilter) {
    if (preserveFilter) {
      App.applyPreservedFilter(preserveFilter);
    } else {
      if (state.drawer && typeof App.closeDrawer === 'function') App.closeDrawer();
      App.resetFiltersToDefault(false);
      if (typeof App.applyInitialUrlState === 'function') App.applyInitialUrlState();
    }
    if (!state.drawer || !preserveFilter || (!preserveFilter.drawerConvId && !preserveFilter.drawerViewId)) return;
    var targetId = preserveFilter.drawerConvId || preserveFilter.drawerViewId;
    var isRollup = preserveFilter.drawerRollup !== undefined
      ? Boolean(preserveFilter.drawerRollup)
      : (targetId === (preserveFilter.drawerRootId || targetId));
    var rootId = preserveFilter.drawerRootId || (isRollup ? targetId : '');
    state.drawer = {
      convId: targetId, rootId: rootId, rollup: isRollup,
      convIdx: -1, rootIdx: -1, detail: state.drawer.detail || null, loading: true, error: ''
    };
  }

  function applyServerMetaRawAndIndices(meta, modelsArr) {
    var toLocalDateStr = App.toLocalDateStr;
    var compareText = App.compareText;
    state.raw = {
      generated_at: meta.generated_at || '', root: meta.root || '',
      models: modelsArr, conversations: [], records: [], __serverMeta: meta
    };
    state.ccModelIdx = modelsArr.indexOf('Context Compaction');

    var minTs = Number(meta.min_ts);
    var maxTs = Number(meta.max_ts);
    state.globalMinDate = (isFinite(minTs) && minTs > 0) ? toLocalDateStr(new Date(minTs * 1000)) : '';
    state.globalMaxDate = (isFinite(maxTs) && maxTs > 0) ? toLocalDateStr(new Date(maxTs * 1000)) : '';

    state.sortedModels = meta.models
      .filter(function (m) {
        return m && typeof m === 'object' && Number.isInteger(Number(m.idx)) && Number(m.idx) >= 0 && Number(m.idx) < MAX_MODEL_IDX;
      })
      .map(function (m) { return { idx: Number(m.idx), name: String(m.name || 'unknown'), total: Number(m.total) || 0 }; })
      .sort(function (a, b) { return b.total - a.total || compareText(a.name, b.name); });
    App.rebuildModelColorMap();

    state.workspaces = meta.workspaces
      .filter(function (w) { return w && typeof w === 'object'; })
      .map(function (w) {
        return {
          name: String(w.name || App.NO_WS), total: Number(w.total) || 0,
          convCount: Number(w.main_convs) || 0, path: w.path ? String(w.path) : ''
        };
      })
      .sort(function (a, b) { return b.total - a.total || compareText(a.name, b.name); });
  }

  function syncServerFilterControlsOnMeta() {
    // 未展开的筛选下拉列表会在 openPopover 时实时重绘，此处跳过隐藏 DOM 重建仅同步摘要标签
    if (state.activePopover === 'workspace' && typeof App.renderWorkspaceOptions === 'function') App.renderWorkspaceOptions();
    if (typeof App.syncWorkspaceTriggerLabel === 'function') App.syncWorkspaceTriggerLabel();
    if (state.activePopover === 'model' && typeof App.renderModelOptions === 'function') App.renderModelOptions();
    if (typeof App.syncModelTriggerLabel === 'function') App.syncModelTriggerLabel();
  }

  function loadServerMeta(meta, preserveFilter, opts) {
    if (!meta || meta.ok !== true || !Array.isArray(meta.models) || !Array.isArray(meta.workspaces)) return false;
    var modelsArr = buildServerModelsArray(meta.models);
    var prevVersion = String(state.dataVersion || '');
    var nextVersion = String(meta.data_version || '');
    state.dataMode = 'server';
    state.serverMeta = meta;
    state.dataVersion = nextVersion;
    if (!(opts && opts.keepVersionGuard) && nextVersion !== prevVersion && typeof App.resetVersionDriftGuard === 'function') {
      App.resetVersionDriftGuard();
    }
    state.serverConvPage = null;

    var metaSyncMs = App.extractLastSyncMs ? App.extractLastSyncMs(meta) : null;
    if (metaSyncMs !== null) state.lastSyncMs = metaSyncMs;
    else if (!preserveFilter) state.lastSyncMs = null;

    applyServerMetaRawAndIndices(meta, modelsArr);
    restoreServerFiltersAndDrawer(preserveFilter);
    syncServerFilterControlsOnMeta();
    App.syncDateControlsUI();
    App.syncTableTabUI();
    App.updateHeaderMeta('');

    if (dom.emptyState) dom.emptyState.hidden = true;
    if (dom.dashboardContent) dom.dashboardContent.hidden = false;
    App.syncQuickNavVisibility();
    refreshServerDashboard();
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    App.updateQuickNavScrollSpy();
    return true;
  }

  function applyHeatmapPatchToAgg(agg, patch) {
    if (!agg || !patch) return;
    agg.heat = patch.heat;
    agg.heatmap = patch.heatmap;
    if (agg.derived) {
      agg.derived.heatInsights = patch.heatInsights || null;
      agg.derived.heatInsightsReqs = null;
    }
  }

  function renderAdaptedServerOverview(nextAgg) {
    state.agg = nextAgg;
    var widths = App.measureDashboardChartWidths();
    App.renderKpis(state.agg);
    App.renderCostSummary(state.agg);
    App.renderSparklines(state.agg, widths);
    App.renderSpeedSection(state.agg, widths);
    App.renderCharts(state.agg, widths);
    if (typeof App.renderToolsSection === 'function') App.renderToolsSection(state.agg);
    if (state.tableTab === 'model' && typeof App.applyModelTableFilterSortAndRender === 'function') {
      App.applyModelTableFilterSortAndRender({ reuseCost: true });
    } else if (state.tableTab === 'tool' && typeof App.applyToolTableFilterSortAndRender === 'function') {
      App.applyToolTableFilterSortAndRender();
    }
    if (App.syncTableTabMeta) App.syncTableTabMeta();
    if (state.drawer && state.drawer.detail && !state.drawer.loading && typeof App.renderDrawerContent === 'function') {
      App.renderDrawerContent();
    }
    if (state.pricingModalOpen && typeof App.renderPricingModalTable === 'function') App.renderPricingModalTable();
  }

  function resolveServerConvsRefreshPromise(sharedOpts) {
    if (state.tableTab === 'model' || state.tableTab === 'tool') {
      state.convPageDirty = true;
      state.serverConvPage = null;
      if (typeof App.setConvTableLoading === 'function') App.setConvTableLoading(false);
      else state.convLoading = false;
      App.ApiClient.abortChannel('conversations');
      return Promise.resolve();
    }
    state.convPageDirty = false;
    return typeof App.refreshServerConversations === 'function' ? App.refreshServerConversations(sharedOpts) : Promise.resolve();
  }

  function refreshServerDashboard(opts) {
    if (!state.raw || !App.ApiClient) return Promise.resolve();
    var nowClock = new Date();
    var todayStr = App.toLocalDateStr(nowClock);
    var hh = App.pad2(nowClock.getHours());
    state.lastRenderHourKey = todayStr + ':' + hh;
    state.lastRenderMinuteKey = todayStr + ':' + hh + ':' + App.pad2(nowClock.getMinutes());

    var overviewOnly = Boolean(opts && opts.overviewOnly);
    var sharedOpts = Object.assign({ nowTs: Math.floor(nowClock.getTime() / 1000) }, opts || {});
    var myFilterGen = ++filterGen;
    var myOvGen = ++overviewReqGen;
    heatmapReqGen += 1;
    latestHeatmapPatch = null;
    overviewInFlight = true;

    App.ApiClient.abortChannel('heatmap');
    var overviewP = App.ApiClient.fetchOverview(sharedOpts).then(function (ov) {
      if (myOvGen === overviewReqGen) overviewInFlight = false;
      if (myFilterGen !== filterGen || myOvGen !== overviewReqGen) return;
      if (App.checkServerDataVersion && App.checkServerDataVersion(ov)) return;
      var nextAgg = App.adaptServerOverviewToAgg(ov);
      // 若用户在 overview 尚未返回期间切换了热力图范围且新热力图已先抵达，保留新范围矩阵不被旧 overview 覆盖
      if (latestHeatmapPatch && latestHeatmapPatch.filterGen === myFilterGen && latestHeatmapPatch.scope === (state.heatmapScope || 'all')) {
        applyHeatmapPatchToAgg(nextAgg, latestHeatmapPatch);
      }
      renderAdaptedServerOverview(nextAgg);
    }, function (err) {
      if (myOvGen === overviewReqGen) overviewInFlight = false;
      if (myFilterGen === filterGen && state.agg && latestHeatmapPatch &&
          latestHeatmapPatch.filterGen === myFilterGen &&
          latestHeatmapPatch.scope === (state.heatmapScope || 'all')) {
        applyHeatmapPatchToAgg(state.agg, latestHeatmapPatch);
        if (typeof App.renderHeatmapCard === 'function') App.renderHeatmapCard(state.agg);
      }
      if (App.isAbortError && App.isAbortError(err)) return;
      App.showToast('加载概览数据失败：' + ((err && err.message) || '网络错误'), true);
    });

    var convsP = overviewOnly ? Promise.resolve() : resolveServerConvsRefreshPromise(sharedOpts);
    var drawerP = (!overviewOnly && state.drawer && state.drawer.convId && typeof App.refreshServerDrawer === 'function')
      ? App.refreshServerDrawer(sharedOpts)
      : Promise.resolve();
    lastRefreshPromise = Promise.all([overviewP, convsP, drawerP]);
    return lastRefreshPromise;
  }

  function refreshServerHeatmap() {
    if (!state.raw || !App.ApiClient) return Promise.resolve();
    var reqScope = state.heatmapScope || 'all';
    var myFilterGen = filterGen;
    var myHmGen = ++heatmapReqGen;
    var fetcher = typeof App.ApiClient.fetchHeatmap === 'function' ? App.ApiClient.fetchHeatmap : App.ApiClient.fetchOverview;

    return fetcher({ nowTs: Math.floor(Date.now() / 1000), heatmapScope: reqScope }).then(function (resp) {
      if (myFilterGen !== filterGen || myHmGen !== heatmapReqGen) return;
      if ((state.heatmapScope || 'all') !== reqScope) return;
      if (App.checkServerDataVersion && App.checkServerDataVersion(resp)) return;
      var hmAdapted = typeof App.adaptServerHeatmapResponse === 'function'
        ? App.adaptServerHeatmapResponse(resp)
        : (function () {
          var full = App.adaptServerOverviewToAgg(resp);
          return { heat: full.heat, heatmap: full.heatmap, heatInsights: full.derived ? full.derived.heatInsights : null };
        })();
      var patch = {
        filterGen: myFilterGen, scope: reqScope, heat: hmAdapted.heat, heatmap: hmAdapted.heatmap,
        heatInsights: hmAdapted.heatInsights
      };
      latestHeatmapPatch = patch;
      if (state.agg && !overviewInFlight) {
        applyHeatmapPatchToAgg(state.agg, patch);
        if (typeof App.renderHeatmapCard === 'function') App.renderHeatmapCard(state.agg);
      }
    }, function (err) {
      if (App.isAbortError && App.isAbortError(err)) return;
      App.showToast('加载热力图数据失败：' + ((err && err.message) || '网络错误'), true);
    });
  }

  App.isServerOverviewLoading = isServerOverviewLoading;
  App.resetServerOverviewLoading = resetServerOverviewLoading;
  App.getLastServerRefreshPromise = getLastServerRefreshPromise;
  App.loadServerMeta = loadServerMeta;
  App.refreshServerDashboard = refreshServerDashboard;
  App.refreshServerHeatmap = refreshServerHeatmap;
})(typeof window !== 'undefined' ? window : globalThis);
