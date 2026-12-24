/* Antigravity Token Dashboard - Shared Multi-Select Dropdown Factory (Model & Workspace) */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;
  var View = App.MultiSelectView;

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

  function bindOptionListClick(cfg, listEl, rowSelector, toggleOptionByRow) {
    // 仅监听 click：复选框点击同时会派发 change，避免双击回弹
    listEl.addEventListener('click', function (e) {
      var row = e.target.closest(rowSelector);
      if (!row) return;
      var allRows = listEl.querySelectorAll(rowSelector);
      for (var ri = 0; ri < allRows.length; ri++) {
        var isRow = allRows[ri] === row;
        if (isRow) state[cfg.focusStateKey] = ri;
        allRows[ri].classList.toggle('is-focused', isRow);
      }
      if (e.target && e.target.type === 'checkbox') {
        toggleOptionByRow(row, !!e.target.checked);
      } else {
        toggleOptionByRow(row);
      }
    });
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
    if (listEl) bindOptionListClick(cfg, listEl, ctrl.rowSelector, ctrl.toggleOptionByRow);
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

  function toggleMultiSelectOptionRow(cfg, ctrl, row, forcedChecked) {
    if (!row) return;
    var key = cfg.parseKey(row.getAttribute(cfg.attrName));
    if (key === null) return;
    var selected = state[cfg.selectedStateKey];
    var checked = typeof forcedChecked === 'boolean' ? forcedChecked : !selected.has(key);
    if (checked) selected.add(key);
    else selected.delete(key);
    row.classList.toggle('is-selected', checked);
    row.setAttribute('aria-selected', checked ? 'true' : 'false');
    var cb = row.querySelector('input[type="checkbox"]');
    if (cb) cb.checked = checked;
    ctrl.syncTriggerLabel();
    state.page = 1;
    App.scheduleRecompute();
  }

  function createMultiSelectController(cfg) {
    var rowSelector = '.dropdown-option[' + cfg.attrName + ']';
    function getListEl() { return dom[cfg.listDomKey]; }
    function getItems() { return cfg.getItems() || []; }
    function getSelected() { return state[cfg.selectedStateKey]; }
    function getSummary() { return cfg.getSummary(getItems(), getSelected()); }

    function syncTriggerLabel() {
      var countEl = dom[cfg.countDomKey];
      var textEl = dom[cfg.textDomKey];
      if (countEl) countEl.textContent = getSelected().size + '/' + getItems().length;
      if (textEl) textEl.textContent = getSummary();
    }
    function setFocus(idx, scrollInto, moveDomFocus) {
      View.syncFocus(cfg, getListEl(), rowSelector, idx, scrollInto, moveDomFocus);
    }
    function renderOptions() {
      View.renderOptions(cfg, getListEl(), rowSelector, getItems(), getSelected());
    }
    function syncCheckboxesUI() {
      View.syncCheckboxes(cfg, getListEl(), rowSelector, getSelected());
      syncTriggerLabel();
    }
    function selectAll() { state[cfg.selectedStateKey] = new Set(getItems().map(cfg.getKey)); }
    function toggleSolo(key) {
      if (!cfg.isValidSoloKey(key)) return;
      var selected = getSelected();
      if (selected.size === 1 && selected.has(key)) selectAll();
      else state[cfg.selectedStateKey] = new Set([key]);
      syncCheckboxesUI();
      state.page = 1;
      App.scheduleRecompute();
    }
    function scheduleSearch() {
      if (state[cfg.debounceTimerKey]) clearTimeout(state[cfg.debounceTimerKey]);
      state[cfg.debounceTimerKey] = setTimeout(function () {
        state[cfg.debounceTimerKey] = null;
        state[cfg.focusStateKey] = -1;
        renderOptions();
      }, 120);
    }
    var ctrl = {
      rowSelector: rowSelector, getListEl: getListEl, renderOptions: renderOptions, setFocus: setFocus,
      toggleOptionByRow: function (row, forced) { toggleMultiSelectOptionRow(cfg, ctrl, row, forced); },
      syncCheckboxesUI: syncCheckboxesUI, getSummary: getSummary, syncTriggerLabel: syncTriggerLabel,
      selectAll: selectAll, toggleSolo: toggleSolo, scheduleSearch: scheduleSearch,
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

  var modelCtrl = createMultiSelectController({
    popoverName: 'model',
    attrName: 'data-model-idx',
    wrapDomKey: 'modelFilterWrap',
    btnDomKey: 'modelFilterBtn',
    textDomKey: 'modelFilterText',
    menuDomKey: 'modelFilterMenu',
    searchDomKey: 'modelSearchInput',
    selectAllDomKey: 'modelSelectAll',
    clearAllDomKey: 'modelClearAll',
    countDomKey: 'modelSelectedCount',
    listDomKey: 'modelCheckboxList',
    searchStateKey: 'modelSearch',
    selectedStateKey: 'selectedModels',
    focusStateKey: 'modelFocusIdx',
    debounceTimerKey: 'modelSearchDebounceTimer',
    emptyText: '无匹配模型',
    getItems: function () { return state.sortedModels; },
    getKey: function (it) { return it.idx; },
    parseKey: function (raw) {
      var n = parseInt(raw, 10);
      return isNaN(n) ? null : n;
    },
    isValidSoloKey: function (k) { return typeof k === 'number' && k >= 0; },
    matches: function (m, q) { return m.name.toLowerCase().indexOf(q) !== -1; },
    getDotColor: function (mod, sem) { return state.modelColorMap[mod.idx] || sem.accent; },
    getTitle: function (mod) { return mod.name + '（全量 ' + App.fmtFull(mod.total) + ' Token）'; },
    getMeta: function (mod) { return App.fmtCompact(mod.total); },
    getSummary: function (items, selected) {
      var totalCount = items.length;
      var selectedCount = selected.size;
      if (totalCount === 0) return '暂无模型';
      if (selectedCount === totalCount) return '全部模型 (' + totalCount + ')';
      if (selectedCount === 0) return '未选择模型';
      if (selectedCount === 1) {
        var onlyIdx = Array.from(selected)[0];
        return (state.raw && state.raw.models[onlyIdx]) || '已选 1 个模型';
      }
      return '已选 ' + selectedCount + ' / ' + totalCount + ' 个模型';
    }
  });

  App.createMultiSelectController = createMultiSelectController;
  App.renderWorkspaceOptions = workspaceCtrl.renderOptions;
  App.setWorkspaceFocus = workspaceCtrl.setFocus;
  App.toggleWorkspaceOptionByRow = workspaceCtrl.toggleOptionByRow;
  App.syncWorkspaceCheckboxesUI = workspaceCtrl.syncCheckboxesUI;
  App.getWorkspaceFilterSummary = workspaceCtrl.getSummary;
  App.syncWorkspaceTriggerLabel = workspaceCtrl.syncTriggerLabel;
  App.selectAllWorkspaces = workspaceCtrl.selectAll;
  App.renderModelOptions = modelCtrl.renderOptions;
  App.setModelFocus = modelCtrl.setFocus;
  App.toggleModelOptionByRow = modelCtrl.toggleOptionByRow;
  App.syncModelCheckboxesUI = modelCtrl.syncCheckboxesUI;
  App.getModelFilterSummary = modelCtrl.getSummary;
  App.syncModelTriggerLabel = modelCtrl.syncTriggerLabel;
  App.selectAllModels = modelCtrl.selectAll;
  App.toggleSoloModel = modelCtrl.toggleSolo;
  App.toggleSoloWorkspace = workspaceCtrl.toggleSolo;
  App.scheduleModelSearch = modelCtrl.scheduleSearch;
  App.scheduleWorkspaceSearch = workspaceCtrl.scheduleSearch;
  App.bindModelDropdown = modelCtrl.bind;
  App.bindWorkspaceDropdown = workspaceCtrl.bind;
})(typeof window !== 'undefined' ? window : globalThis);
