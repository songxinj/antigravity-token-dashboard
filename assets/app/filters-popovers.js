/* Antigravity Token Dashboard - Filter State Snapshots, Reset & Popover Coordinator */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function applyPreservedSelections(pf) {
    state.selectedModels = new Set();
    for (var i = 0; i < state.sortedModels.length; i++) {
      var m = state.sortedModels[i];
      if (!pf.knownModelNames.has(m.name) || pf.selectedModelNames.has(m.name)) {
        state.selectedModels.add(m.idx);
      }
    }
    state.selectedWorkspaces = new Set();
    for (var wi = 0; wi < state.workspaces.length; wi++) {
      var wName = state.workspaces[wi].name;
      if (!pf.knownWorkspaces || !pf.knownWorkspaces.has(wName) || (pf.selectedWorkspaces && pf.selectedWorkspaces.has(wName))) {
        state.selectedWorkspaces.add(wName);
      }
    }
  }

  function applyPreservedFilter(pf) {
    state.preset = pf.preset || 'today';
    if (state.preset === 'custom') {
      state.startDate = pf.startDate || '';
      state.endDate = pf.endDate || '';
      state.rolling24hEndSec = 0;
    } else {
      var range = App.computePresetRange(state.preset);
      state.startDate = range.startDate;
      state.endDate = range.endDate;
      state.rolling24hEndSec = state.preset === '24h' ? (range.rollingEndSec || Math.ceil(Date.now() / 60000) * 60) : 0;
    }

    applyPreservedSelections(pf);

    state.tableTab = pf.tableTab === 'model' ? 'model' : (pf.tableTab === 'tool' ? 'tool' : 'conv');
    state.search = pf.search || '';
    state.modelTableSearch = pf.modelTableSearch || '';
    state.toolTableSearch = pf.toolTableSearch || '';
    state.sortKey = pf.sortKey || 'total';
    state.sortDir = pf.sortDir || 'desc';
    state.modelSortKey = pf.modelSortKey || 'total';
    state.modelSortDir = pf.modelSortDir || 'desc';
    state.toolSortKey = pf.toolSortKey || 'calls';
    state.toolSortDir = pf.toolSortDir || 'desc';
    state.page = pf.page || 1;
    if (pf.pageSize) state.pageSize = pf.pageSize;
    if (pf.heatmapScope) state.heatmapScope = pf.heatmapScope;
    if (pf.heatmapMetric) state.heatmapMetric = pf.heatmapMetric;

    App.setDateInvalid('start', false);
    App.setDateInvalid('end', false);
    var activeSearch = state.tableTab === 'tool'
      ? state.toolTableSearch
      : (state.tableTab === 'model' ? state.modelTableSearch : state.search);
    if (dom.convSearchInput) {
      dom.convSearchInput.value = activeSearch;
      dom.convSearchClear.hidden = !activeSearch;
    }
  }

  function resetFiltersToDefault(shouldRender) {
    closeAllPopovers(null);
    App.clearDebounceTimers();
    state.preset = 'today';
    var todayRange = App.computePresetRange('today');
    state.startDate = todayRange.startDate;
    state.endDate = todayRange.endDate;
    state.rolling24hEndSec = 0;
    state.selectedModels = new Set(state.sortedModels.map(function (m) { return m.idx; }));
    state.modelSearch = '';
    state.modelCategoryFilter = 'all';
    App.selectAllWorkspaces();
    state.workspaceSearch = '';
    state.wsExpanded = false;
    state.search = '';
    state.modelTableSearch = '';
    state.toolTableSearch = '';
    state.page = 1;

    App.setDateInvalid('start', false);
    App.setDateInvalid('end', false);

    if (dom.modelSearchInput) dom.modelSearchInput.value = '';
    if (dom.workspaceSearchInput) dom.workspaceSearchInput.value = '';
    if (dom.convSearchInput) {
      dom.convSearchInput.value = '';
      dom.convSearchClear.hidden = true;
    }

    App.syncDateControlsUI();
    // 弹窗已关闭，跳过隐藏下拉列表的 DOM 全量重建，仅同步触发器文案（展开时由 openPopover 按需渲染）
    if (typeof App.syncWorkspaceTriggerLabel === 'function') App.syncWorkspaceTriggerLabel();
    if (typeof App.syncModelTriggerLabel === 'function') App.syncModelTriggerLabel();

    if (shouldRender && state.raw) {
      if (typeof App.closeDrawer === 'function') App.closeDrawer();
      App.scheduleRecompute();
    }
  }

  function clampPopoverPosition(popoverEl) {
    if (!popoverEl) return;
    popoverEl.style.left = '';
    popoverEl.style.right = '';
    var vw = document.documentElement.clientWidth || window.innerWidth;
    var margin = 10;
    var rect = popoverEl.getBoundingClientRect();
    if (rect.left >= margin && rect.right <= vw - margin) return;
    var desiredLeft = Math.max(margin, Math.min(rect.left, vw - margin - rect.width));
    var parent = popoverEl.offsetParent;
    var parentLeft = parent ? parent.getBoundingClientRect().left + (parent.clientLeft || 0) : 0;
    popoverEl.style.right = 'auto';
    popoverEl.style.left = Math.round(desiredLeft - parentLeft) + 'px';
  }

  function closeSinglePopover(menuEl, wrapEl, btnEl, openCls) {
    if (!menuEl || menuEl.hidden) return false;
    menuEl.hidden = true;
    if (wrapEl) wrapEl.classList.remove(openCls || 'open');
    if (btnEl) btnEl.setAttribute('aria-expanded', 'false');
    return true;
  }

  function closeAllPopovers(except) {
    if (except !== 'model' && closeSinglePopover(dom.modelFilterMenu, dom.modelFilterWrap, dom.modelFilterBtn, 'open')) {
      state.modelFocusIdx = -1;
    }
    if (except !== 'workspace' && closeSinglePopover(dom.workspaceFilterMenu, dom.workspaceFilterWrap, dom.workspaceFilterBtn, 'open')) {
      state.wsFocusIdx = -1;
    }
    if (except !== 'startCal') closeSinglePopover(dom.startCalPopover, dom.startDateWrap, dom.startDateBtn, 'open');
    if (except !== 'endCal') closeSinglePopover(dom.endCalPopover, dom.endDateWrap, dom.endDateBtn, 'open');
    if (except !== 'speedInfo') closeSinglePopover(dom.speedInfoPopover, dom.speedInfoWrap, dom.speedInfoBtn, 'is-open');
    if (except !== 'toolsInfo') closeSinglePopover(dom.toolsInfoPopover, dom.toolsInfoWrap, dom.toolsInfoBtn, 'is-open');
    if (except !== 'syncMenu') closeSinglePopover(dom.syncMenu, dom.syncSplitWrap, dom.syncMenuBtn, 'open');
    if (except !== 'autoSync') closeSinglePopover(dom.autoSyncMenu, dom.autoSyncWrap, dom.autoSyncBtn, 'open');
    if (except !== 'quota' && state.quotaPopoverOpen && typeof App.setQuotaPopoverOpen === 'function') {
      App.setQuotaPopoverOpen(false);
    }
    if (!except) state.activePopover = null;
  }

  function showSinglePopover(menuEl, wrapEl, btnEl, openCls) {
    if (!menuEl) return;
    menuEl.hidden = false;
    if (wrapEl) wrapEl.classList.add(openCls || 'open');
    if (btnEl) btnEl.setAttribute('aria-expanded', 'true');
    clampPopoverPosition(menuEl);
  }

  function openPopover(name) {
    closeAllPopovers(name);
    state.activePopover = name;

    if (name === 'model') {
      showSinglePopover(dom.modelFilterMenu, dom.modelFilterWrap, dom.modelFilterBtn, 'open');
      if (state.modelSearchDebounceTimer) {
        clearTimeout(state.modelSearchDebounceTimer);
        state.modelSearchDebounceTimer = null;
      }
      App.renderModelOptions();
      state.modelFocusIdx = -1;
      return;
    }
    if (name === 'workspace') {
      showSinglePopover(dom.workspaceFilterMenu, dom.workspaceFilterWrap, dom.workspaceFilterBtn, 'open');
      if (state.wsSearchDebounceTimer) {
        clearTimeout(state.wsSearchDebounceTimer);
        state.wsSearchDebounceTimer = null;
      }
      App.renderWorkspaceOptions();
      state.wsFocusIdx = -1;
      return;
    }
    if (name === 'startCal' || name === 'endCal') {
      var side = name === 'startCal' ? 'start' : 'end';
      App.initCalendarViewForSide(side);
      App.renderCalendar(side);
      showSinglePopover(
        side === 'start' ? dom.startCalPopover : dom.endCalPopover,
        side === 'start' ? dom.startDateWrap : dom.endDateWrap,
        side === 'start' ? dom.startDateBtn : dom.endDateBtn,
        'open'
      );
      return;
    }
    var simpleMap = {
      speedInfo: [dom.speedInfoPopover, dom.speedInfoWrap, dom.speedInfoBtn, 'is-open'],
      toolsInfo: [dom.toolsInfoPopover, dom.toolsInfoWrap, dom.toolsInfoBtn, 'is-open'],
      syncMenu: [dom.syncMenu, dom.syncSplitWrap, dom.syncMenuBtn, 'open'],
      autoSync: [dom.autoSyncMenu, dom.autoSyncWrap, dom.autoSyncBtn, 'open']
    };
    var cfg = simpleMap[name];
    if (cfg) showSinglePopover(cfg[0], cfg[1], cfg[2], cfg[3]);
  }

  function captureDrawerSnapshot() {
    if (!state.drawer || !state.raw) {
      return { convId: null, viewId: null, rootId: null, rollup: true };
    }
    var convId = state.drawer.convId ? String(state.drawer.convId) : null;
    var isRollup = state.drawer.rollup !== false;
    var rootId = state.drawer.rootId ? String(state.drawer.rootId) : (isRollup ? convId : null);
    return { convId: convId, viewId: convId, rootId: rootId, rollup: isRollup };
  }

  function captureFilterSnapshot() {
    var selectedModelNames = new Set();
    var knownModelNames = new Set();
    if (state.raw && Array.isArray(state.raw.models)) {
      for (var i = 0; i < state.raw.models.length; i++) {
        var name = String(state.raw.models[i] || 'unknown');
        knownModelNames.add(name);
        if (state.selectedModels.has(i)) selectedModelNames.add(name);
      }
    }
    var knownWorkspaces = new Set();
    for (var wi = 0; wi < state.workspaces.length; wi++) {
      knownWorkspaces.add(state.workspaces[wi].name);
    }
    var dr = captureDrawerSnapshot();

    return {
      preset: state.preset,
      startDate: state.startDate,
      endDate: state.endDate,
      selectedWorkspaces: new Set(state.selectedWorkspaces),
      knownWorkspaces: knownWorkspaces,
      selectedModelNames: selectedModelNames,
      knownModelNames: knownModelNames,
      tableTab: state.tableTab,
      search: state.search,
      modelTableSearch: state.modelTableSearch,
      toolTableSearch: state.toolTableSearch,
      sortKey: state.sortKey,
      sortDir: state.sortDir,
      modelSortKey: state.modelSortKey,
      modelSortDir: state.modelSortDir,
      toolSortKey: state.toolSortKey,
      toolSortDir: state.toolSortDir,
      page: state.page,
      pageSize: state.pageSize,
      heatmapScope: state.heatmapScope,
      heatmapMetric: state.heatmapMetric,
      drawerConvId: dr.convId,
      drawerViewId: dr.viewId,
      drawerRootId: dr.rootId,
      drawerRollup: dr.rollup
    };
  }

  function hasNarrowDateFilter() {
    return Boolean(state && state.preset && state.preset !== 'all');
  }

  function hasNarrowScopeFilter() {
    if (!state) return false;
    var modelsNarrow = Array.isArray(state.sortedModels) && state.sortedModels.length > 0 &&
      state.selectedModels && state.selectedModels.size < state.sortedModels.length;
    var wsNarrow = Array.isArray(state.workspaces) && state.workspaces.length > 0 &&
      state.selectedWorkspaces && state.selectedWorkspaces.size < state.workspaces.length;
    return Boolean(modelsNarrow || wsNarrow);
  }

  function resetScopeFilters() {
    if (!state || !state.raw) return;
    closeAllPopovers(null);
    if (typeof App.selectAllModels === 'function') App.selectAllModels();
    if (typeof App.selectAllWorkspaces === 'function') App.selectAllWorkspaces();
    state.modelSearch = '';
    state.modelCategoryFilter = 'all';
    state.workspaceSearch = '';
    if (dom.modelSearchInput) dom.modelSearchInput.value = '';
    if (dom.workspaceSearchInput) dom.workspaceSearchInput.value = '';
    if (typeof App.syncModelTriggerLabel === 'function') App.syncModelTriggerLabel();
    if (typeof App.syncWorkspaceTriggerLabel === 'function') App.syncWorkspaceTriggerLabel();
    state.page = 1;
    if (typeof App.scheduleRecompute === 'function') App.scheduleRecompute();
  }

  App.applyPreservedFilter = applyPreservedFilter;
  App.resetFiltersToDefault = resetFiltersToDefault;
  App.hasNarrowDateFilter = hasNarrowDateFilter;
  App.hasNarrowScopeFilter = hasNarrowScopeFilter;
  App.resetScopeFilters = resetScopeFilters;
  App.closeAllPopovers = closeAllPopovers;
  App.openPopover = openPopover;
  App.captureFilterSnapshot = captureFilterSnapshot;
})(typeof window !== 'undefined' ? window : globalThis);
