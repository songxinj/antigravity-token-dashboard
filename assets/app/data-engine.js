/* Antigravity Token Dashboard - Empty State, Header Meta & Refresh Orchestrator */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function showEmptyState() {
    if (App.abortAllApiChannels) App.abortAllApiChannels();
    if (typeof App.setConvTableLoading === 'function') App.setConvTableLoading(false);
    else state.convLoading = false;
    if (typeof App.setDrawerLoadingUI === 'function') App.setDrawerLoadingUI(false);
    else state.drawerLoading = false;
    if (typeof App.resetServerOverviewLoading === 'function') App.resetServerOverviewLoading();
    state.raw = null;
    state.agg = null;
    state.serverMeta = null;
    state.serverConvPage = null;
    state.dataVersion = '';
    state.dataMode = 'server';
    state.lastSyncMs = null;
    if (dom.emptyState) dom.emptyState.hidden = false;
    if (dom.dashboardContent) dom.dashboardContent.hidden = true;
    if (dom.generatedAtBadge) dom.generatedAtBadge.textContent = '尚未生成数据';
    if (dom.dataSummaryBadge) dom.dataSummaryBadge.hidden = true;
    if (typeof App.syncQuickNavVisibility === 'function') App.syncQuickNavVisibility();
  }

  function updateTopMeta() {
    var data = state.raw;
    if (!data) return;
    var genText = '更新于 ' + App.formatIsoLocal(data.generated_at);
    var syncDurStr = App.formatSyncDurationMs ? App.formatSyncDurationMs(state.lastSyncMs) : '';
    if (syncDurStr) genText += ' · 上次同步耗时 ' + syncDurStr;
    if (dom.generatedAtBadge) {
      dom.generatedAtBadge.textContent = genText;
      dom.generatedAtBadge.title = data.root ? ('数据来源根目录: ' + data.root) : '';
    }

    var meta = state.serverMeta;
    var rootCount = meta ? (Number(meta.main_convs) || 0) : 0;
    var subCount = meta ? (Number(meta.subagent_convs) || 0) : 0;
    var recCount = meta ? (Number(meta.total_records) || 0) : 0;
    var fmtFull = App.fmtFull;
    if (dom.dataSummaryBadge) {
      dom.dataSummaryBadge.hidden = false;
      dom.dataSummaryBadge.textContent =
        fmtFull(rootCount) + ' 个会话' + (subCount > 0 ? '（+' + fmtFull(subCount) + ' 子代理）' : '') +
        ' · ' + fmtFull(recCount) + ' 次请求';
      dom.dataSummaryBadge.title =
        '主会话 ' + fmtFull(rootCount) + ' · 子代理 ' + fmtFull(subCount) + ' · 请求记录 ' + fmtFull(recCount);
    }
  }

  function recomputeAndRenderAll(opts) {
    if (state.recomputeRafId) {
      cancelAnimationFrame(state.recomputeRafId);
      state.recomputeRafId = null;
    }
    if (!state.raw) return;
    App.refreshServerDashboard(opts);
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
  }

  function scheduleRecompute() {
    if (state.recomputeRafId) return;
    state.recomputeRafId = requestAnimationFrame(function () {
      state.recomputeRafId = null;
      recomputeAndRenderAll();
    });
  }

  App.showEmptyState = showEmptyState;
  App.updateTopMeta = updateTopMeta;
  App.updateHeaderMeta = updateTopMeta;
  App.recomputeAndRenderAll = recomputeAndRenderAll;
  App.scheduleRecompute = scheduleRecompute;
})(typeof window !== 'undefined' ? window : globalThis);
