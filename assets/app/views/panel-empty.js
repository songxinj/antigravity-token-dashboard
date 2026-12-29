/* Antigravity Token Dashboard - Unified Empty-State Action Delegation & Sync Helpers */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var actionsBound = false;

  function qOne(root, sel) {
    return (root && typeof root.querySelector === 'function') ? root.querySelector(sel) : null;
  }

  function clearActiveTableSearch() {
    var state = App.state;
    var dom = App.dom;
    if (!state) return;
    if (state.tableTab === 'tool') state.toolTableSearch = '';
    else if (state.tableTab === 'model') state.modelTableSearch = '';
    else state.search = '';
    if (dom.convSearchInput) dom.convSearchInput.value = '';
    if (dom.convSearchClear) dom.convSearchClear.hidden = true;
    state.page = 1;
    if (state.tableTab === 'tool' && typeof App.applyToolTableFilterSortAndRender === 'function') {
      App.applyToolTableFilterSortAndRender();
    } else if (state.tableTab === 'model' && typeof App.applyModelTableFilterSortAndRender === 'function') {
      App.applyModelTableFilterSortAndRender();
    } else if (typeof App.applyTableFilterSortAndRender === 'function') {
      App.applyTableFilterSortAndRender();
    }
  }

  function bindPanelEmptyActions() {
    if (actionsBound || typeof document === 'undefined' || typeof document.addEventListener !== 'function') return;
    actionsBound = true;
    document.addEventListener('click', function (e) {
      var target = e && e.target;
      var btn = (target && typeof target.closest === 'function') ? target.closest('[data-empty-action]') : null;
      if (!btn) return;
      var act = btn.getAttribute('data-empty-action');
      if (act === 'all-time' && typeof App.applyDatePreset === 'function') {
        App.applyDatePreset('all');
      } else if (act === 'reset-scope' && typeof App.resetScopeFilters === 'function') {
        App.resetScopeFilters();
      } else if (act === 'heatmap-all' && typeof App.setHeatmapScope === 'function') {
        App.setHeatmapScope('all');
      } else if (act === 'clear-search') {
        clearActiveTableSearch();
      }
    });
  }

  function syncEmptyActionButtons(emptyEl, flags) {
    if (!emptyEl) return false;
    bindPanelEmptyActions();
    var keys = ['clear-search', 'heatmap-all', 'all-time', 'reset-scope'];
    var hasAny = false;
    for (var i = 0; i < keys.length; i++) {
      var k = keys[i];
      var btn = qOne(emptyEl, '[data-empty-action="' + k + '"]');
      var show = Boolean(flags && flags[k]);
      if (btn) btn.hidden = !show;
      if (show) hasAny = true;
    }
    var actionsEl = qOne(emptyEl, '.panel-empty-actions');
    var dimsEl = qOne(emptyEl, '.panel-empty-dims');
    if (actionsEl) actionsEl.hidden = !hasAny;
    if (dimsEl) dimsEl.hidden = hasAny;
    return hasAny;
  }

  var TABLE_EMPTY_META = {
    conv: {
      searchTitle: '未找到匹配的会话记录',
      searchDesc: '请尝试更换关键词，或清除搜索条件查看当前筛选范围内的全部会话。',
      emptyTitle: '当前筛选范围内暂无会话记录',
      emptyDesc: '所选时间、模型或工作区下暂无对话记录，可扩大筛选范围后查看完整明细。'
    },
    model: {
      searchTitle: '未找到匹配的模型记录',
      searchDesc: '请尝试更换模型名称关键词，或清除搜索条件查看全部活跃模型汇总。',
      emptyTitle: '当前筛选范围内暂无活跃模型',
      emptyDesc: '所选时间或工作区下暂无模型调用记录，调整筛选条件后将自动汇总各项指标。'
    },
    tool: {
      searchTitle: '未找到匹配的工具记录',
      searchDesc: '请尝试更换工具名或分类关键词，或清除搜索条件查看全部活跃工具明细。',
      emptyTitle: '当前筛选范围内暂无工具调用记录',
      emptyDesc: '所选时间、模型或工作区下暂无工具执行记录，触发调用后将自动汇总调用与耗时明细。'
    }
  };

  function syncTableEmptyState(tab, emptyEl, searchQuery) {
    if (!emptyEl) return;
    var meta = TABLE_EMPTY_META[tab] || TABLE_EMPTY_META.conv;
    var hasSearch = Boolean(String(searchQuery || '').trim());
    var titleEl = qOne(emptyEl, '.panel-empty-title');
    var descEl = qOne(emptyEl, '.panel-empty-desc');
    if (titleEl) titleEl.textContent = hasSearch ? meta.searchTitle : meta.emptyTitle;
    if (descEl) descEl.textContent = hasSearch ? meta.searchDesc : meta.emptyDesc;

    var showAll = !hasSearch && (typeof App.hasNarrowDateFilter === 'function' ? App.hasNarrowDateFilter() : false);
    var showScope = !hasSearch && (typeof App.hasNarrowScopeFilter === 'function' ? App.hasNarrowScopeFilter() : false);
    syncEmptyActionButtons(emptyEl, {
      'clear-search': hasSearch,
      'all-time': showAll,
      'reset-scope': showScope
    });
  }

  App.bindPanelEmptyActions = bindPanelEmptyActions;
  App.syncEmptyActionButtons = syncEmptyActionButtons;
  App.syncTableEmptyState = syncTableEmptyState;
})(typeof window !== 'undefined' ? window : globalThis);
