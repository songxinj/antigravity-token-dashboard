/* Antigravity Token Dashboard - SQLite Server Lifecycle, Version-Drift Guard & Dashboard Refresh */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  var versionRefreshPromise = null;
  var lastDriftAttemptVersion = '';

  function checkServerDataVersion(resp) {
    if (state.dataMode !== 'server' || !resp || !resp.data_version) return false;
    var nextVer = String(resp.data_version);
    if (!state.dataVersion || nextVer === String(state.dataVersion)) return false;
    handleDataVersionDrift(nextVer);
    return true;
  }

  function handleDataVersionDrift(nextVersion) {
    if (state.dataMode !== 'server' || !App.ApiClient || typeof App.ApiClient.fetchMeta !== 'function') {
      return Promise.resolve(false);
    }
    var targetVer = String(nextVersion || '');
    if (versionRefreshPromise) return versionRefreshPromise;
    if (targetVer && targetVer === lastDriftAttemptVersion && targetVer !== String(state.dataVersion)) {
      return Promise.resolve(false);
    }
    lastDriftAttemptVersion = targetVer;

    // 立即中止其余数据通道，防止基于旧 model_idx 表继续渲染错价数据
    App.ApiClient.abortChannel('overview');
    App.ApiClient.abortChannel('conversations');
    App.ApiClient.abortChannel('drawer');

    var prevVer = String(state.dataVersion || '');
    versionRefreshPromise = App.ApiClient.fetchMeta(App.DATA_TIMEOUT_MS).then(function (meta) {
      versionRefreshPromise = null;
      if (state.dataMode !== 'server') return false;
      if (meta && meta.ok === true) {
        if (String(meta.data_version || '') !== prevVer) {
          lastDriftAttemptVersion = '';
        }
        var liveSnapshot = typeof App.captureFilterSnapshot === 'function'
          ? App.captureFilterSnapshot()
          : null;
        return Boolean(loadServerMeta(meta, liveSnapshot));
      }
      return false;
    }).catch(function (err) {
      versionRefreshPromise = null;
      if (typeof App.setConvTableLoading === 'function') App.setConvTableLoading(false);
      else state.convLoading = false;
      if (typeof App.setDrawerLoadingUI === 'function') App.setDrawerLoadingUI(false);
      else state.drawerLoading = false;
      if (App.isAbortError && App.isAbortError(err)) return false;
      if (typeof App.showToast === 'function') {
        App.showToast('检测到数据版本更新，刷新元数据失败：' + ((err && err.message) || '网络错误'), true);
      }
      return false;
    });
    return versionRefreshPromise;
  }

  function loadServerMeta(meta, preserveFilter) {
    if (!meta || meta.ok !== true || !Array.isArray(meta.models) || !Array.isArray(meta.workspaces)) {
      return false;
    }
    var compareText = App.compareText;
    var NO_WS = App.NO_WS;
    var toLocalDateStr = App.toLocalDateStr;

    var maxIdx = -1;
    for (var i = 0; i < meta.models.length; i++) {
      var mi = Number(meta.models[i].idx);
      if (isFinite(mi) && mi > maxIdx) maxIdx = mi;
    }
    var modelsArr = new Array(maxIdx + 1);
    for (var j = 0; j < modelsArr.length; j++) modelsArr[j] = 'unknown';
    for (var k = 0; k < meta.models.length; k++) {
      var mm = meta.models[k];
      var mIdx = Number(mm.idx);
      if (isFinite(mIdx) && mIdx >= 0) {
        modelsArr[mIdx] = String(mm.name || 'unknown');
      }
    }

    state.dataMode = 'server';
    state.serverMeta = meta;
    state.dataVersion = String(meta.data_version || '');
    lastDriftAttemptVersion = '';
    state.sourceName = '';
    state.serverConvPage = null;

    var metaSyncMs = App.extractLastSyncMs ? App.extractLastSyncMs(meta) : null;
    if (metaSyncMs !== null) {
      state.lastSyncMs = metaSyncMs;
    } else if (!preserveFilter) {
      state.lastSyncMs = null;
    }

    state.raw = {
      generated_at: meta.generated_at || '',
      root: meta.root || '',
      models: modelsArr,
      conversations: [],
      records: [],
      __serverMeta: meta
    };
    state.ccModelIdx = modelsArr.indexOf('Context Compaction');
    state.convIdById = new Map();
    state.convParent = null;
    state.convRoot = null;
    state.convDepth = null;
    state.convOrphanSub = null;
    state.convWs = [];
    state.convRecIdx = [];
    state.convToolIdx = [];
    state.rootDescendants = [];
    state.rootSearchText = [];

    var minTs = Number(meta.min_ts);
    var maxTs = Number(meta.max_ts);
    state.globalMinDate = (isFinite(minTs) && minTs > 0) ? toLocalDateStr(new Date(minTs * 1000)) : '';
    state.globalMaxDate = (isFinite(maxTs) && maxTs > 0) ? toLocalDateStr(new Date(maxTs * 1000)) : '';

    state.sortedModels = meta.models
      .map(function (m) {
        return { idx: Number(m.idx), name: String(m.name || 'unknown'), total: Number(m.total) || 0 };
      })
      .sort(function (a, b) {
        return b.total - a.total || compareText(a.name, b.name);
      });
    App.rebuildModelColorMap();

    state.workspaces = meta.workspaces
      .map(function (w) {
        return {
          name: String(w.name || NO_WS),
          total: Number(w.total) || 0,
          convCount: Number(w.main_convs) || 0,
          path: w.path ? String(w.path) : ''
        };
      })
      .sort(function (a, b) {
        return b.total - a.total || compareText(a.name, b.name);
      });

    if (preserveFilter) {
      App.applyPreservedFilter(preserveFilter);
    } else {
      // 先关闭旧抽屉，再应用 URL 初始状态，防止 ?conv=<id> 深链抽屉被误关闭
      if (state.drawer && typeof App.closeDrawer === 'function') {
        App.closeDrawer();
      }
      App.resetFiltersToDefault(false);
      if (typeof App.applyInitialUrlState === 'function') App.applyInitialUrlState();
    }

    // 仅在抽屉当前仍处于打开状态时更新抽屉目标，绝不复活用户已关闭的抽屉
    if (state.drawer && preserveFilter && (preserveFilter.drawerConvId || preserveFilter.drawerViewId)) {
      var targetId = preserveFilter.drawerConvId || preserveFilter.drawerViewId;
      var rootId = preserveFilter.drawerRootId || targetId;
      state.drawer = {
        convId: targetId,
        rootId: rootId,
        rollup: preserveFilter.drawerRollup !== undefined ? Boolean(preserveFilter.drawerRollup) : (targetId === rootId),
        convIdx: -1,
        rootIdx: -1,
        detail: state.drawer.detail || null,
        loading: true,
        error: ''
      };
    }

    App.populateFilterOptions();
    App.syncDateControlsUI();
    App.syncTableTabUI();
    App.updateHeaderMeta('');

    dom.emptyState.hidden = true;
    dom.dashboardContent.hidden = false;
    App.syncQuickNavVisibility();

    refreshServerDashboard();
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    App.updateQuickNavScrollSpy();
    return true;
  }

  function refreshServerDashboard(opts) {
    if (state.dataMode !== 'server' || !state.raw || !App.ApiClient) return Promise.resolve();
    var nowClock = new Date();
    var todayStr = App.toLocalDateStr(nowClock);
    state.lastRenderHourKey = todayStr + ':' + App.pad2(nowClock.getHours());
    var nowTs = Math.floor(nowClock.getTime() / 1000);
    var sharedOpts = Object.assign({ nowTs: nowTs }, opts || {});

    // 取消任何在途的独立热力图请求，防止旧热力图响应覆写新筛选结果
    App.ApiClient.abortChannel('heatmap');
    var overviewP = App.ApiClient.fetchOverview(sharedOpts).then(function (ov) {
      if (state.dataMode !== 'server') return;
      if (checkServerDataVersion(ov)) return;
      state.agg = App.adaptServerOverviewToAgg(ov);
      var widths = App.measureDashboardChartWidths();
      App.renderKpis(state.agg);
      App.renderCostSummary(state.agg);
      App.renderSparklines(state.agg, widths);
      App.renderSpeedSection(state.agg, widths);
      App.renderCharts(state.agg, widths);
      if (typeof App.renderToolsSection === 'function') App.renderToolsSection(state.agg);
      App.applyModelTableFilterSortAndRender();
      if (typeof App.applyToolTableFilterSortAndRender === 'function') App.applyToolTableFilterSortAndRender();
      if (App.syncTableTabMeta) App.syncTableTabMeta();
      // 修复竞态：若抽屉详情先于 overview 返回，曾用旧 state.agg.totalTokens 计算占比，overview 落地后同步重绘抽屉
      if (state.drawer && state.drawer.detail && !state.drawer.loading && typeof App.renderDrawerContent === 'function') {
        App.renderDrawerContent();
      }
      if (state.pricingModalOpen && typeof App.renderPricingModalTable === 'function') {
        App.renderPricingModalTable();
      }
    }, function (err) {
      if (App.isAbortError && App.isAbortError(err)) return;
      App.showToast('加载概览数据失败：' + ((err && err.message) || '网络错误'), true);
    });

    var convsP;
    if (state.tableTab === 'model' || state.tableTab === 'tool') {
      // 按需获取：在“模型汇总 / 工具汇总”页签调整筛选时暂不拉取 /api/conversations，切回“会话排行”时再按需请求
      state.convPageDirty = true;
      state.serverConvPage = null;
      if (typeof App.setConvTableLoading === 'function') App.setConvTableLoading(false);
      else state.convLoading = false;
      if (App.ApiClient) App.ApiClient.abortChannel('conversations');
      convsP = Promise.resolve();
    } else {
      state.convPageDirty = false;
      convsP = typeof App.refreshServerConversations === 'function'
        ? App.refreshServerConversations(sharedOpts)
        : Promise.resolve();
    }

    var drawerP = (state.drawer && state.drawer.convId && typeof App.refreshServerDrawer === 'function')
      ? App.refreshServerDrawer(sharedOpts)
      : Promise.resolve();

    return Promise.all([overviewP, convsP, drawerP]);
  }

  function refreshServerHeatmap() {
    if (state.dataMode !== 'server' || !state.raw || !App.ApiClient) return Promise.resolve();
    var nowTs = Math.floor(Date.now() / 1000);
    var fetcher = typeof App.ApiClient.fetchHeatmap === 'function'
      ? App.ApiClient.fetchHeatmap
      : App.ApiClient.fetchOverview;
    return fetcher({ nowTs: nowTs, heatmapScope: state.heatmapScope }).then(function (ov) {
      if (state.dataMode !== 'server') return;
      if (checkServerDataVersion(ov)) return;
      var adapted = App.adaptServerOverviewToAgg(ov);
      if (state.agg) {
        state.agg.heat = adapted.heat;
        state.agg.heatmap = adapted.heatmap;
        if (state.agg.derived) {
          state.agg.derived.heatInsights = adapted.derived ? adapted.derived.heatInsights : null;
          state.agg.derived.heatInsightsReqs = null;
        }
        if (typeof App.renderHeatmapCard === 'function') {
          App.renderHeatmapCard(state.agg);
        }
      }
    }, function (err) {
      if (App.isAbortError && App.isAbortError(err)) return;
      App.showToast('加载热力图数据失败：' + ((err && err.message) || '网络错误'), true);
    });
  }

  App.checkServerDataVersion = checkServerDataVersion;
  App.handleDataVersionDrift = handleDataVersionDrift;
  App.loadServerMeta = loadServerMeta;
  App.refreshServerDashboard = refreshServerDashboard;
  App.refreshServerHeatmap = refreshServerHeatmap;
})(typeof window !== 'undefined' ? window : globalThis);
