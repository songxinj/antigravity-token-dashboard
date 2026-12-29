/* Antigravity Token Dashboard - Shared Multi-Select Dropdown Factory (Model & Workspace) */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;
  var View = App.MultiSelectView;
  var ModelGroups = App.ModelFilterGroups;

  function bindTriggerKeydown(cfg, btnEl, getListEl, rowSelector, setFocus, toggleOptionByRow) {
    btnEl.addEventListener('keydown', function (e) {
      if (!state.raw) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (state.activePopover !== cfg.popoverName) {
          App.openPopover(cfg.popoverName);
          setFocus(e.key === 'ArrowDown' ? 0 : -1, true, true);
          return;
        }
        var curIdx = state[cfg.focusStateKey];
        var nextIdx = e.key === 'ArrowDown' ? (curIdx < 0 ? 0 : curIdx + 1) : (curIdx <= 0 ? -1 : curIdx - 1);
        setFocus(nextIdx, true, true);
        return;
      }
      var isToggleKey = e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar';
      var listEl = getListEl();
      if (!isToggleKey || state.activePopover !== cfg.popoverName || state[cfg.focusStateKey] < 0 || !listEl) return;
      e.preventDefault();
      var btnOpts = listEl.querySelectorAll(rowSelector);
      if (btnOpts[state[cfg.focusStateKey]]) toggleOptionByRow(btnOpts[state[cfg.focusStateKey]]);
    });
  }

  function bindMenuKeyboard(cfg, menuEl, searchEl, selectAllEl, clearAllEl, getListEl, rowSelector, setFocus, toggleOptionByRow) {
    menuEl.addEventListener('keydown', function (e) {
      var isSearchInput = e.target === searchEl;
      var isActionBtn = e.target === selectAllEl || e.target === clearAllEl;
      var curIdx = state[cfg.focusStateKey];
      var listEl = getListEl();
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        setFocus(curIdx < 0 ? 0 : curIdx + 1, true, true);
        return;
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault();
        setFocus(curIdx <= 0 ? -1 : curIdx - 1, true, true);
        return;
      }
      var enterOk = e.key === 'Enter' && !isActionBtn;
      var spaceOk = (e.key === ' ' || e.key === 'Spacebar') && !isSearchInput && !isActionBtn;
      if ((!enterOk && !spaceOk) || curIdx < 0 || !listEl) return;
      e.preventDefault();
      var opts = listEl.querySelectorAll(rowSelector);
      if (opts[curIdx]) toggleOptionByRow(opts[curIdx]);
    });
  }

  function bindOptionListClick(cfg, listEl, rowSelector, ctrl) {
    // 仅监听 click：复选框点击同时会派发 change，避免双击回弹
    listEl.addEventListener('click', function (e) {
      var head = cfg.getGroup ? e.target.closest('.dropdown-group-head[data-group-key]') : null;
      if (head) {
        ctrl.toggleGroup(head.getAttribute('data-group-key'));
        return;
      }
      var row = e.target.closest(rowSelector);
      if (!row) return;
      var allRows = listEl.querySelectorAll(rowSelector);
      for (var ri = 0; ri < allRows.length; ri++) {
        var isRow = allRows[ri] === row;
        if (isRow) state[cfg.focusStateKey] = ri;
        allRows[ri].classList.toggle('is-focused', isRow);
      }
      if (e.target && e.target.type === 'checkbox') {
        ctrl.toggleOptionByRow(row, !!e.target.checked);
      } else {
        ctrl.toggleOptionByRow(row);
      }
    });
  }

  function bindMultiSelectBulkActions(cfg, ctrl, selectAllEl, clearAllEl, groupBarEl) {
    if (groupBarEl) {
      groupBarEl.addEventListener('click', function (e) {
        var pill = e.target.closest('.dropdown-group-pill[data-group-key]');
        if (pill) ctrl.setGroupFilter(pill.getAttribute('data-group-key'));
      });
    }
    if (selectAllEl) {
      selectAllEl.addEventListener('click', function () {
        ctrl.selectAll();
        ctrl.syncCheckboxesUI();
        state.page = 1;
        App.scheduleRecompute();
      });
    }
    if (clearAllEl) {
      clearAllEl.addEventListener('click', function () {
        state[cfg.selectedStateKey].clear();
        ctrl.syncCheckboxesUI();
        state.page = 1;
        App.scheduleRecompute();
      });
    }
  }

  function bindMultiSelectDom(cfg, ctrl) {
    var wrapEl = dom[cfg.wrapDomKey];
    var btnEl = dom[cfg.btnDomKey];
    var menuEl = dom[cfg.menuDomKey];
    var searchEl = dom[cfg.searchDomKey];
    var selectAllEl = dom[cfg.selectAllDomKey];
    var clearAllEl = dom[cfg.clearAllDomKey];
    var listEl = ctrl.getListEl();

    if (wrapEl) wrapEl.addEventListener('click', function (e) { e.stopPropagation(); });
    if (btnEl) {
      btnEl.addEventListener('click', function () {
        if (!state.raw) return;
        if (state.activePopover === cfg.popoverName) App.closeAllPopovers(null);
        else App.openPopover(cfg.popoverName);
      });
      bindTriggerKeydown(cfg, btnEl, ctrl.getListEl, ctrl.rowSelector, ctrl.setFocus, ctrl.toggleOptionByRow);
    }
    if (searchEl) {
      searchEl.addEventListener('input', function () {
        state[cfg.searchStateKey] = searchEl.value || '';
        ctrl.scheduleSearch();
      });
    }
    if (menuEl) {
      bindMenuKeyboard(cfg, menuEl, searchEl, selectAllEl, clearAllEl, ctrl.getListEl, ctrl.rowSelector, ctrl.setFocus, ctrl.toggleOptionByRow);
    }
    if (listEl) bindOptionListClick(cfg, listEl, ctrl.rowSelector, ctrl);
    bindMultiSelectBulkActions(cfg, ctrl, selectAllEl, clearAllEl, ctrl.getGroupBarEl());
  }

  function findRowTargetKeys(cfg, items, rawAttr) {
    if (rawAttr === null) return null;
    if (cfg.getKeys) {
      for (var i = 0; i < items.length; i++) {
        if (String(cfg.getKey(items[i])) === rawAttr) return cfg.getKeys(items[i]);
      }
      return null;
    }
    var key = cfg.parseKey(rawAttr);
    return key === null ? null : [key];
  }

  function toggleMultiSelectOptionRow(cfg, ctrl, row, forcedChecked) {
    if (!row) return;
    var items = cfg.getItems() || [];
    var targetKeys = findRowTargetKeys(cfg, items, row.getAttribute(cfg.attrName));
    if (!targetKeys || !targetKeys.length) return;
    var selected = state[cfg.selectedStateKey];
    var allNow = targetKeys.every(function (k) { return selected.has(k); });
    var checked = typeof forcedChecked === 'boolean' ? forcedChecked : !allNow;
    for (var i = 0; i < targetKeys.length; i++) {
      if (checked) selected.add(targetKeys[i]);
      else selected.delete(targetKeys[i]);
    }
    View.applyOptionRowState(row, { sel: checked ? targetKeys.length : 0, total: targetKeys.length, all: checked, partial: false });
    if (cfg.getGroup) View.syncGroupControls(cfg, ctrl.getListEl(), ctrl.getGroupBarEl(), items, selected);
    ctrl.syncTriggerLabel();
    state.page = 1;
    App.scheduleRecompute();
  }

  function toggleGroupSelection(cfg, ctrl, groupKey) {
    if (!cfg.getGroup || !groupKey) return;
    var items = cfg.getItems() || [];
    var q = String(state[cfg.searchStateKey] || '').trim().toLowerCase();
    var targetKeys = [];
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      if (cfg.getGroup(it) !== groupKey) continue;
      if (q && !cfg.matches(it, q)) continue;
      var keys = View.getItemKeys(cfg, it);
      for (var k = 0; k < keys.length; k++) targetKeys.push(keys[k]);
    }
    if (!targetKeys.length) return;
    var selected = state[cfg.selectedStateKey];
    var allSelected = targetKeys.every(function (k) { return selected.has(k); });
    for (var j = 0; j < targetKeys.length; j++) {
      if (allSelected) selected.delete(targetKeys[j]);
      else selected.add(targetKeys[j]);
    }
    ctrl.syncCheckboxesUI();
    state.page = 1;
    App.scheduleRecompute();
  }

  function setGroupFilterOnly(cfg, ctrl, groupKey) {
    if (!cfg.groupFilterStateKey) return;
    var nextKey = groupKey ? String(groupKey) : 'all';
    if (state[cfg.groupFilterStateKey] === nextKey) return;
    state[cfg.groupFilterStateKey] = nextKey;
    state[cfg.focusStateKey] = -1;
    ctrl.renderOptions();
  }

  function toggleSoloSelection(cfg, ctrl, key) {
    if (!cfg.isValidSoloKey(key)) return;
    var selected = state[cfg.selectedStateKey];
    if (selected.size === 1 && selected.has(key)) ctrl.selectAll();
    else state[cfg.selectedStateKey] = new Set([key]);
    ctrl.syncCheckboxesUI();
    state.page = 1;
    App.scheduleRecompute();
  }

  function collectAllSelectableKeys(cfg, items) {
    var out = [];
    for (var i = 0; i < items.length; i++) {
      var keys = View.getItemKeys(cfg, items[i]);
      for (var j = 0; j < keys.length; j++) out.push(keys[j]);
    }
    return out;
  }

  function createMultiSelectController(cfg) {
    var rowSelector = '.dropdown-option[' + cfg.attrName + ']';
    function getListEl() { return dom[cfg.listDomKey]; }
    function getGroupBarEl() { return cfg.groupBarDomKey ? dom[cfg.groupBarDomKey] : null; }
    function getItems() { return cfg.getItems() || []; }
    function getSelected() { return state[cfg.selectedStateKey]; }
    function getSummary() { return cfg.getSummary(getItems(), getSelected()); }

    function syncTriggerLabel() {
      var items = getItems();
      var selected = getSelected();
      var countEl = dom[cfg.countDomKey];
      var textEl = dom[cfg.textDomKey];
      var selDisplay = cfg.countSelectedItems ? cfg.countSelectedItems(items, selected) : selected.size;
      if (countEl) countEl.textContent = selDisplay + '/' + items.length;
      if (textEl) textEl.textContent = getSummary();
    }
    function renderOptions() {
      View.renderOptions(cfg, getListEl(), rowSelector, getItems(), getSelected(), getGroupBarEl());
    }
    function syncCheckboxesUI() {
      View.syncCheckboxes(cfg, getListEl(), rowSelector, getSelected(), getItems(), getGroupBarEl());
      syncTriggerLabel();
    }
    function selectAll() { state[cfg.selectedStateKey] = new Set(collectAllSelectableKeys(cfg, getItems())); }
    function scheduleSearch() {
      if (state[cfg.debounceTimerKey]) clearTimeout(state[cfg.debounceTimerKey]);
      state[cfg.debounceTimerKey] = setTimeout(function () {
        state[cfg.debounceTimerKey] = null;
        state[cfg.focusStateKey] = -1;
        renderOptions();
      }, 120);
    }
    var ctrl = {
      rowSelector: rowSelector, getListEl: getListEl, getGroupBarEl: getGroupBarEl,
      renderOptions: renderOptions,
      setFocus: function (idx, scrollInto, moveDomFocus) { View.syncFocus(cfg, getListEl(), rowSelector, idx, scrollInto, moveDomFocus); },
      toggleOptionByRow: function (row, forced) { toggleMultiSelectOptionRow(cfg, ctrl, row, forced); },
      toggleGroup: function (gk) { toggleGroupSelection(cfg, ctrl, gk); },
      setGroupFilter: function (gk) { setGroupFilterOnly(cfg, ctrl, gk); },
      syncCheckboxesUI: syncCheckboxesUI, getSummary: getSummary, syncTriggerLabel: syncTriggerLabel,
      selectAll: selectAll,
      toggleSolo: function (key) { toggleSoloSelection(cfg, ctrl, key); },
      scheduleSearch: scheduleSearch,
      bind: function () { bindMultiSelectDom(cfg, ctrl); }
    };
    return ctrl;
  }

  var workspaceCtrl = createMultiSelectController({
    popoverName: 'workspace',
    attrName: 'data-ws',
    wrapDomKey: 'workspaceFilterWrap',
    btnDomKey: 'workspaceFilterBtn',
    textDomKey: 'workspaceFilterText',
    menuDomKey: 'workspaceFilterMenu',
    searchDomKey: 'workspaceSearchInput',
    selectAllDomKey: 'workspaceSelectAll',
    clearAllDomKey: 'workspaceClearAll',
    countDomKey: 'workspaceSelectedCount',
    listDomKey: 'workspaceOptionList',
    searchStateKey: 'workspaceSearch',
    selectedStateKey: 'selectedWorkspaces',
    focusStateKey: 'wsFocusIdx',
    debounceTimerKey: 'wsSearchDebounceTimer',
    emptyText: '无匹配工作区',
    getItems: function () { return state.workspaces; },
    getKey: function (it) { return it.name; },
    parseKey: function (raw) { return raw ? String(raw) : null; },
    isValidSoloKey: function (k) { return Boolean(k); },
    matches: function (ws, q) {
      return ws.name.toLowerCase().indexOf(q) !== -1 || Boolean(ws.path && ws.path.toLowerCase().indexOf(q) !== -1);
    },
    getTitle: function (it) {
      return it.name + (it.path && it.path !== it.name ? ' · ' + it.path : '') +
        '（全量 ' + App.fmtFull(it.convCount) + ' 个会话 · ' + App.fmtFull(it.total) + ' Token）';
    },
    getMeta: function (it) { return App.fmtCompact(it.total) + ' · ' + App.fmtFull(it.convCount) + ' 会话'; },
    getSummary: function (items, selected) {
      var totalCount = items.length;
      var selectedCount = selected.size;
      if (totalCount === 0) return '暂无工作区';
      if (selectedCount === totalCount) return '全部工作区 (' + totalCount + ')';
      if (selectedCount === 0) return '未选工作区';
      if (selectedCount === 1) return Array.from(selected)[0] || '已选 1 个工作区';
      return '已选 ' + selectedCount + ' 个工作区';
    }
  });

  var modelCtrlCfg = {
    popoverName: 'model',
    attrName: 'data-model-family',
    wrapDomKey: 'modelFilterWrap',
    btnDomKey: 'modelFilterBtn',
    textDomKey: 'modelFilterText',
    menuDomKey: 'modelFilterMenu',
    searchDomKey: 'modelSearchInput',
    selectAllDomKey: 'modelSelectAll',
    clearAllDomKey: 'modelClearAll',
    countDomKey: 'modelSelectedCount',
    groupBarDomKey: 'modelGroupBar',
    listDomKey: 'modelCheckboxList',
    searchStateKey: 'modelSearch',
    groupFilterStateKey: 'modelCategoryFilter',
    selectedStateKey: 'selectedModels',
    focusStateKey: 'modelFocusIdx',
    debounceTimerKey: 'modelSearchDebounceTimer',
    emptyText: '无匹配模型',
    groups: App.MODEL_CATEGORY_GROUPS,
    getGroup: function (mod) { return App.getModelCategoryKey(mod.name); },
    getItems: function () { return ModelGroups.getMergedItems(state.sortedModels); },
    getKey: function (it) { return it.key; },
    getKeys: function (it) { return it.keys; },
    parseKey: function (raw) { return raw ? String(raw) : null; },
    isValidSoloKey: function (k) { return typeof k === 'number' && k >= 0; },
    matches: function (m, q) { return ModelGroups.matches(m, q); },
    getDotColor: function (mod, sem) { return state.modelColorMap[mod.primaryIdx] || sem.accent; },
    getTitle: function (mod) { return ModelGroups.formatTitle(mod); },
    getMeta: function (mod) { return App.fmtCompact(mod.total); },
    countSelectedItems: function (items, selected) { return ModelGroups.countAnySelected(items, selected); },
    getSummary: function (items, selected) {
      var exact = View.findExactSelectedGroup(modelCtrlCfg, items, selected);
      return ModelGroups.formatSummary(items, selected, state.raw && state.raw.models, exact);
    }
  };
  var modelCtrl = createMultiSelectController(modelCtrlCfg);

  App.renderWorkspaceOptions = workspaceCtrl.renderOptions;
  App.getWorkspaceFilterSummary = workspaceCtrl.getSummary;
  App.syncWorkspaceTriggerLabel = workspaceCtrl.syncTriggerLabel;
  App.selectAllWorkspaces = workspaceCtrl.selectAll;
  App.renderModelOptions = modelCtrl.renderOptions;
  App.getModelFilterSummary = modelCtrl.getSummary;
  App.syncModelTriggerLabel = modelCtrl.syncTriggerLabel;
  App.selectAllModels = modelCtrl.selectAll;
  App.toggleSoloModel = modelCtrl.toggleSolo;
  App.setModelCategoryFilter = modelCtrl.setGroupFilter;
  App.toggleModelCategory = modelCtrl.toggleGroup;
  App.toggleSoloWorkspace = workspaceCtrl.toggleSolo;
  App.bindModelDropdown = modelCtrl.bind;
  App.bindWorkspaceDropdown = workspaceCtrl.bind;
})(typeof window !== 'undefined' ? window : globalThis);
