/* Antigravity Token Dashboard - Client Dataset Loader, Header Meta & Recompute Orchestrator */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function loadData(data, sourceName, preserveFilter) {
    var err = App.validateTokenData(data);
    if (err) {
      if (!state.raw) showEmptyState();
      return false;
    }

    var MIN_VALID_TS = App.MIN_VALID_TS;
    var NO_WS = App.NO_WS;
    var compareText = App.compareText;
    var toLocalDateStr = App.toLocalDateStr;

    var rawRecords = data.records;
    var conversations = data.conversations;
    var models = data.models;
    var nConv = conversations.length;
    var maxValidTs = Date.now() / 1000 + 366 * 86400;

    // B6：统一剔除时间戳非法（非有限数 / <= 0 / 超出合理区间）的导入记录，确保 KPI、图表与明细表口径完全一致
    var invalidTsCount = 0;
    for (var vi = 0; vi < rawRecords.length; vi++) {
      var vts = Number(rawRecords[vi][0]);
      if (!isFinite(vts) || vts < MIN_VALID_TS || vts > maxValidTs) {
        invalidTsCount += 1;
      }
    }
    var records = rawRecords;
    if (invalidTsCount > 0) {
      records = [];
      for (var fi = 0; fi < rawRecords.length; fi++) {
        var fts = Number(rawRecords[fi][0]);
        if (isFinite(fts) && fts >= MIN_VALID_TS && fts <= maxValidTs) {
          records.push(rawRecords[fi]);
        }
      }
      state.raw = Object.assign({}, data, { records: records });
    } else {
      state.raw = data;
    }
    if (App.abortAllApiChannels) App.abortAllApiChannels();
    state.dataMode = 'client';
    state.serverMeta = null;
    state.dataVersion = '';
    state.serverConvPage = null;
    if (typeof App.setConvTableLoading === 'function') App.setConvTableLoading(false);
    else state.convLoading = false;
    if (typeof App.setDrawerLoadingUI === 'function') App.setDrawerLoadingUI(false);
    else state.drawerLoading = false;

    var dataSyncMs = App.extractLastSyncMs ? App.extractLastSyncMs(data) : null;
    if (dataSyncMs !== null) {
      state.lastSyncMs = dataSyncMs;
    } else if (!preserveFilter) {
      state.lastSyncMs = null;
    }

    var len = records.length;
    state.sourceName = sourceName || '';
    state.ccModelIdx = models.indexOf('Context Compaction');

    // 1. 会话树（根会话、层级、孤立子代理）
    var tree = App.buildConversationTree(conversations);
    state.convIdById = tree.idById;
    state.convParent = tree.parent;
    state.convRoot = tree.root;
    state.convDepth = tree.depth;
    state.convOrphanSub = tree.orphan;
    state.rootDescendants = tree.descendants;

    state.convWs = new Array(nConv);
    for (var w = 0; w < nConv; w++) {
      var rootConv = conversations[tree.root[w]];
      state.convWs[w] = rootConv && rootConv.workspace ? String(rootConv.workspace) : NO_WS;
    }

    // 2. 记录并行数组 + 每会话记录下标 + rec[7] 种类（0=常规, 1=压缩, 2=浏览器子代理，兼容旧 7 元组）
    state.recTs = new Float64Array(len);
    state.recKind = new Uint8Array(len);
    state.recDayKeys = new Array(len);
    state.recWeekdays = new Uint8Array(len);
    state.recHours = new Uint8Array(len);
    state.convRecIdx = new Array(nConv);
    state.convToolIdx = new Array(nConv);
    if (Array.isArray(data.tool_calls)) {
      for (var tci = 0; tci < data.tool_calls.length; tci++) {
        var tcRow = data.tool_calls[tci];
        if (!Array.isArray(tcRow) || tcRow.length < 6) continue;
        var tcTs = Number(tcRow[0]);
        if (!isFinite(tcTs)) continue;
        var tcConv = tcRow[1];
        if (tcConv >= 0 && tcConv < nConv) {
          var tcList = state.convToolIdx[tcConv];
          if (!tcList) {
            tcList = [];
            state.convToolIdx[tcConv] = tcList;
          }
          tcList.push(tci);
        }
      }
    }

    var modelTotals = new Float64Array(models.length);
    var wsAggMap = new Map();
    var minTs = Infinity;
    var maxTs = -Infinity;

    for (var i = 0; i < len; i++) {
      var rec = records[i];
      var ts = Number(rec[0]);
      var convIdx = rec[1];
      var modelIdx = rec[2];
      var total = (Number(rec[3]) || 0) + (Number(rec[4]) || 0) + (Number(rec[5]) || 0);
      var rawKind = rec.length >= 8 && rec[7] !== undefined && rec[7] !== null
        ? Number(rec[7])
        : (state.ccModelIdx >= 0 && modelIdx === state.ccModelIdx ? 1 : 0);
      state.recKind[i] = (rawKind === 1 || rawKind === 2) ? rawKind : 0;
      state.recTs[i] = ts;
      if (ts < minTs) minTs = ts;
      if (ts > maxTs) maxTs = ts;
      var d = new Date(ts * 1000);
      state.recDayKeys[i] = toLocalDateStr(d);
      state.recWeekdays[i] = (d.getDay() + 6) % 7;
      state.recHours[i] = d.getHours();

      var list = state.convRecIdx[convIdx];
      if (!list) {
        list = [];
        state.convRecIdx[convIdx] = list;
      }
      list.push(i);

      modelTotals[modelIdx] += total;

      var wsName = state.convWs[convIdx];
      var wsEntry = wsAggMap.get(wsName);
      if (!wsEntry) {
        wsEntry = { total: 0, rootSet: new Set(), path: '' };
        wsAggMap.set(wsName, wsEntry);
      }
      wsEntry.total += total;
    }

    for (var c = 0; c < nConv; c++) {
      if (tree.root[c] !== c) continue;
      var cws = state.convWs[c];
      var e = wsAggMap.get(cws);
      if (!e) {
        e = { total: 0, rootSet: new Set(), path: '' };
        wsAggMap.set(cws, e);
      }
      if (!e.path && conversations[c] && conversations[c].workspace_path) {
        e.path = String(conversations[c].workspace_path);
      }
      e.rootSet.add(c);
    }

    // 3. 根会话搜索文本（预先小写化，含全部子代理标题 / ID / 角色）
    state.rootSearchText = new Array(nConv);
    for (var rIdx = 0; rIdx < nConv; rIdx++) {
      if (tree.root[rIdx] !== rIdx) continue;
      var rc = conversations[rIdx] || {};
      var parts = [rc.title || '', rc.id || '', state.convWs[rIdx], rc.agent || ''];
      var desc = tree.descendants[rIdx];
      if (desc) {
        for (var di = 0; di < desc.length; di++) {
          var sc = conversations[desc[di]] || {};
          parts.push(sc.title || '', sc.id || '', sc.agent || '');
        }
      }
      state.rootSearchText[rIdx] = parts.join('\n').toLowerCase();
    }

    state.globalMinDate = isFinite(minTs) ? toLocalDateStr(new Date(minTs * 1000)) : '';
    state.globalMaxDate = isFinite(maxTs) ? toLocalDateStr(new Date(maxTs * 1000)) : '';

    state.sortedModels = models
      .map(function (name, idx) {
        return { idx: idx, name: String(name || 'unknown'), total: modelTotals[idx] };
      })
      .sort(function (a, b) {
        return b.total - a.total || compareText(a.name, b.name);
      });

    App.rebuildModelColorMap();

    state.workspaces = Array.from(wsAggMap.entries())
      .map(function (entry) {
        return { name: entry[0], total: entry[1].total, convCount: entry[1].rootSet.size, path: entry[1].path || '' };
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

    // 4. 仅在抽屉当前仍处于打开状态时重映射会话下标，绝不复活用户已关闭的抽屉（防滚动锁死与不可见焦点陷阱）
    if (state.drawer && preserveFilter && (preserveFilter.drawerViewId || preserveFilter.drawerRootId)) {
      var nextView = preserveFilter.drawerViewId && state.convIdById.has(preserveFilter.drawerViewId)
        ? state.convIdById.get(preserveFilter.drawerViewId)
        : -1;
      if (nextView < 0 && preserveFilter.drawerRootId && state.convIdById.has(preserveFilter.drawerRootId)) {
        nextView = state.convIdById.get(preserveFilter.drawerRootId);
        nextView = state.convRoot[nextView];
      }
      if (nextView >= 0) {
        state.drawer = { viewIdx: nextView, rootIdx: state.convRoot[nextView] };
      } else if (typeof App.closeDrawer === 'function') {
        App.closeDrawer();
      }
    }

    App.populateFilterOptions();
    App.syncDateControlsUI();
    App.syncTableTabUI();
    updateTopMeta(sourceName);

    dom.emptyState.hidden = true;
    dom.dashboardContent.hidden = false;
    App.syncQuickNavVisibility();

    recomputeAndRenderAll();
    App.updateQuickNavScrollSpy();
    if (invalidTsCount > 0) {
      App.showToast('已跳过 ' + App.fmtFull(invalidTsCount) + ' 条时间戳异常的记录', true);
    }
    return true;
  }

  function showEmptyState() {
    if (App.abortAllApiChannels) App.abortAllApiChannels();
    if (typeof App.setConvTableLoading === 'function') App.setConvTableLoading(false);
    else state.convLoading = false;
    if (typeof App.setDrawerLoadingUI === 'function') App.setDrawerLoadingUI(false);
    else state.drawerLoading = false;
    state.raw = null;
    state.agg = null;
    state.serverMeta = null;
    state.serverConvPage = null;
    state.dataVersion = '';
    state.dataMode = 'client';
    state.lastSyncMs = null;
    if (dom.emptyState) dom.emptyState.hidden = false;
    if (dom.dashboardContent) dom.dashboardContent.hidden = true;
    if (dom.generatedAtBadge) dom.generatedAtBadge.textContent = '尚未生成数据';
    if (dom.dataSummaryBadge) dom.dataSummaryBadge.hidden = true;
    if (typeof App.syncQuickNavVisibility === 'function') App.syncQuickNavVisibility();
  }

  function updateTopMeta(sourceName) {
    var data = state.raw;
    if (!data) return;
    var src = sourceName !== undefined ? sourceName : state.sourceName;
    var genText = '更新于 ' + App.formatIsoLocal(data.generated_at);
    if (src) genText += '（导入自 ' + src + '）';
    var syncDurStr = App.formatSyncDurationMs ? App.formatSyncDurationMs(state.lastSyncMs) : '';
    if (syncDurStr) {
      genText += ' · 上次同步耗时 ' + syncDurStr;
    }
    if (dom.generatedAtBadge) {
      dom.generatedAtBadge.textContent = genText;
      dom.generatedAtBadge.title = data.root ? ('数据来源根目录: ' + data.root) : '';
    }

    var rootCount = 0;
    var subCount = 0;
    var recCount = 0;
    if (state.dataMode === 'server' && state.serverMeta) {
      rootCount = Number(state.serverMeta.main_convs) || 0;
      subCount = Number(state.serverMeta.subagent_convs) || 0;
      recCount = Number(state.serverMeta.total_records) || 0;
    } else {
      for (var i = 0; i < data.conversations.length; i++) {
        if (state.convRoot[i] === i) rootCount += 1;
      }
      subCount = data.conversations.length - rootCount;
      recCount = data.records.length;
    }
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

  function recomputeAndRenderAll() {
    if (state.recomputeRafId) {
      cancelAnimationFrame(state.recomputeRafId);
      state.recomputeRafId = null;
    }
    if (!state.raw) return;
    if (state.dataMode === 'server') {
      App.refreshServerDashboard();
      if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
      return;
    }
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    state.agg = App.aggregateRecords();
    var widths = App.measureDashboardChartWidths();
    App.renderKpis(state.agg);
    App.renderCostSummary(state.agg);
    App.renderSparklines(state.agg, widths);
    App.renderSpeedSection(state.agg, widths);
    App.renderCharts(state.agg, widths);
    if (typeof App.renderToolsSection === 'function') App.renderToolsSection(state.agg);
    App.applyTableFilterSortAndRender();
    App.applyModelTableFilterSortAndRender();
    if (typeof App.applyToolTableFilterSortAndRender === 'function') App.applyToolTableFilterSortAndRender();

    if (state.drawer) {
      App.renderDrawerContent();
    }
    if (state.pricingModalOpen && typeof App.renderPricingModalTable === 'function') {
      App.renderPricingModalTable();
    }
  }

  function scheduleRecompute() {
    if (state.recomputeRafId) return;
    state.recomputeRafId = requestAnimationFrame(function () {
      state.recomputeRafId = null;
      recomputeAndRenderAll();
    });
  }

  App.loadData = loadData;
  App.showEmptyState = showEmptyState;
  App.updateTopMeta = updateTopMeta;
  App.updateHeaderMeta = updateTopMeta;
  App.recomputeAndRenderAll = recomputeAndRenderAll;
  App.scheduleRecompute = scheduleRecompute;
})(typeof window !== 'undefined' ? window : globalThis);
