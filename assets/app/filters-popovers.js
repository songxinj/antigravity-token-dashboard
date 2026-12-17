/* Antigravity Token Dashboard - Filter State Snapshots, Reset & Popover Coordinator */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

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

    // 保留已选模型（新增模型默认勾选）
    state.selectedModels = new Set();
    for (var i = 0; i < state.sortedModels.length; i++) {
      var m = state.sortedModels[i];
      if (!pf.knownModelNames.has(m.name) || pf.selectedModelNames.has(m.name)) {
        state.selectedModels.add(m.idx);
      }
    }

    // 保留已选工作区（新增工作区默认勾选）
    state.selectedWorkspaces = new Set();
    for (var wi = 0; wi < state.workspaces.length; wi++) {
      var wName = state.workspaces[wi].name;
      if (!pf.knownWorkspaces || !pf.knownWorkspaces.has(wName) || (pf.selectedWorkspaces && pf.selectedWorkspaces.has(wName))) {
        state.selectedWorkspaces.add(wName);
      }
    }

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
    App.renderWorkspaceOptions();
    App.syncWorkspaceTriggerLabel();
    App.renderModelOptions();
    App.syncModelTriggerLabel();

    if (shouldRender && state.raw) {
      if (typeof App.closeDrawer === 'function') App.closeDrawer();
      App.scheduleRecompute();
    }
  }

  function populateFilterOptions() {
    App.renderWorkspaceOptions();
    App.syncWorkspaceTriggerLabel();
    App.renderModelOptions();
    App.syncModelTriggerLabel();
  }

  // 把弹层限制在视口内：按 offsetParent 换算成 left 定位，左右锚点（left:0 / right:0）通用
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

  function closeAllPopovers(except) {
    if (except !== 'model' && dom.modelFilterMenu && !dom.modelFilterMenu.hidden) {
      dom.modelFilterMenu.hidden = true;
      dom.modelFilterWrap.classList.remove('open');
      dom.modelFilterBtn.setAttribute('aria-expanded', 'false');
      state.modelFocusIdx = -1;
    }
    if (except !== 'workspace' && dom.workspaceFilterMenu && !dom.workspaceFilterMenu.hidden) {
      dom.workspaceFilterMenu.hidden = true;
      dom.workspaceFilterWrap.classList.remove('open');
      dom.workspaceFilterBtn.setAttribute('aria-expanded', 'false');
      state.wsFocusIdx = -1;
    }
    if (except !== 'startCal' && dom.startCalPopover && !dom.startCalPopover.hidden) {
      dom.startCalPopover.hidden = true;
      dom.startDateWrap.classList.remove('open');
      dom.startDateBtn.setAttribute('aria-expanded', 'false');
    }
    if (except !== 'endCal' && dom.endCalPopover && !dom.endCalPopover.hidden) {
      dom.endCalPopover.hidden = true;
      dom.endDateWrap.classList.remove('open');
      dom.endDateBtn.setAttribute('aria-expanded', 'false');
    }
    if (except !== 'speedInfo' && dom.speedInfoWrap && dom.speedInfoWrap.classList.contains('is-open')) {
      dom.speedInfoWrap.classList.remove('is-open');
      dom.speedInfoPopover.hidden = true;
      dom.speedInfoBtn.setAttribute('aria-expanded', 'false');
    }
    if (except !== 'toolsInfo' && dom.toolsInfoWrap && dom.toolsInfoWrap.classList.contains('is-open')) {
      dom.toolsInfoWrap.classList.remove('is-open');
      dom.toolsInfoPopover.hidden = true;
      dom.toolsInfoBtn.setAttribute('aria-expanded', 'false');
    }
    if (except !== 'syncMenu' && dom.syncMenu && !dom.syncMenu.hidden) {
      dom.syncMenu.hidden = true;
      dom.syncSplitWrap.classList.remove('open');
      dom.syncMenuBtn.setAttribute('aria-expanded', 'false');
    }
    if (except !== 'autoSync' && dom.autoSyncMenu && !dom.autoSyncMenu.hidden) {
      dom.autoSyncMenu.hidden = true;
      dom.autoSyncWrap.classList.remove('open');
      dom.autoSyncBtn.setAttribute('aria-expanded', 'false');
    }
    if (!except) {
      state.activePopover = null;
    }
  }

  function openPopover(name) {
    closeAllPopovers(name);
    state.activePopover = name;

    if (name === 'model') {
      dom.modelFilterMenu.hidden = false;
      dom.modelFilterWrap.classList.add('open');
      dom.modelFilterBtn.setAttribute('aria-expanded', 'true');
      clampPopoverPosition(dom.modelFilterMenu);
      if (state.modelSearchDebounceTimer) {
        clearTimeout(state.modelSearchDebounceTimer);
        state.modelSearchDebounceTimer = null;
      }
      App.renderModelOptions();
      state.modelFocusIdx = -1;
    } else if (name === 'workspace') {
      dom.workspaceFilterMenu.hidden = false;
      dom.workspaceFilterWrap.classList.add('open');
      dom.workspaceFilterBtn.setAttribute('aria-expanded', 'true');
      clampPopoverPosition(dom.workspaceFilterMenu);
      if (state.wsSearchDebounceTimer) {
        clearTimeout(state.wsSearchDebounceTimer);
        state.wsSearchDebounceTimer = null;
      }
      App.renderWorkspaceOptions();
      state.wsFocusIdx = -1;
    } else if (name === 'startCal' || name === 'endCal') {
      var side = name === 'startCal' ? 'start' : 'end';
      var pop = side === 'start' ? dom.startCalPopover : dom.endCalPopover;
      var wrap = side === 'start' ? dom.startDateWrap : dom.endDateWrap;
      var btn = side === 'start' ? dom.startDateBtn : dom.endDateBtn;
      App.initCalendarViewForSide(side);
      App.renderCalendar(side);
      pop.hidden = false;
      wrap.classList.add('open');
      btn.setAttribute('aria-expanded', 'true');
      clampPopoverPosition(pop);
    } else if (name === 'speedInfo') {
      dom.speedInfoWrap.classList.add('is-open');
      dom.speedInfoPopover.hidden = false;
      dom.speedInfoBtn.setAttribute('aria-expanded', 'true');
      clampPopoverPosition(dom.speedInfoPopover);
    } else if (name === 'toolsInfo') {
      dom.toolsInfoWrap.classList.add('is-open');
      dom.toolsInfoPopover.hidden = false;
      dom.toolsInfoBtn.setAttribute('aria-expanded', 'true');
      clampPopoverPosition(dom.toolsInfoPopover);
    } else if (name === 'syncMenu') {
      dom.syncMenu.hidden = false;
      dom.syncSplitWrap.classList.add('open');
      dom.syncMenuBtn.setAttribute('aria-expanded', 'true');
      clampPopoverPosition(dom.syncMenu);
    } else if (name === 'autoSync') {
      dom.autoSyncMenu.hidden = false;
      dom.autoSyncWrap.classList.add('open');
      dom.autoSyncBtn.setAttribute('aria-expanded', 'true');
      clampPopoverPosition(dom.autoSyncMenu);
    }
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
    var drawerViewId = null;
    var drawerConvId = null;
    var drawerRootId = null;
    var drawerRollup = true;
    if (state.drawer && state.raw) {
      if (state.dataMode === 'server') {
        drawerConvId = state.drawer.convId ? String(state.drawer.convId) : null;
        drawerViewId = drawerConvId;
        drawerRootId = state.drawer.rootId ? String(state.drawer.rootId) : drawerConvId;
        drawerRollup = state.drawer.rollup !== false;
      } else {
        var vc = state.raw.conversations[state.drawer.viewIdx];
        var rc = state.raw.conversations[state.drawer.rootIdx];
        drawerViewId = vc && vc.id ? String(vc.id) : null;
        drawerConvId = drawerViewId;
        drawerRootId = rc && rc.id ? String(rc.id) : null;
        drawerRollup = state.drawer.viewIdx === state.drawer.rootIdx;
      }
    }
    var knownWorkspaces = new Set();
    for (var wi = 0; wi < state.workspaces.length; wi++) {
      knownWorkspaces.add(state.workspaces[wi].name);
    }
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
      drawerConvId: drawerConvId,
      drawerViewId: drawerViewId,
      drawerRootId: drawerRootId,
      drawerRollup: drawerRollup
    };
  }

  App.applyPreservedFilter = applyPreservedFilter;
  App.resetFiltersToDefault = resetFiltersToDefault;
  App.populateFilterOptions = populateFilterOptions;
  App.clampPopoverPosition = clampPopoverPosition;
  App.closeAllPopovers = closeAllPopovers;
  App.openPopover = openPopover;
  App.captureFilterSnapshot = captureFilterSnapshot;
})(typeof window !== 'undefined' ? window : globalThis);
