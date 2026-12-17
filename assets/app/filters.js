/* Antigravity Token Dashboard - Shared Multi-Select Dropdown Factory (Model & Workspace) */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function createMultiSelectController(cfg) {
    var rowSelector = '.dropdown-option[' + cfg.attrName + ']';

    function getListEl() {
      return dom[cfg.listDomKey];
    }

    function getItems() {
      return cfg.getItems() || [];
    }

    function getSelected() {
      return state[cfg.selectedStateKey];
    }

    function getSummary() {
      return cfg.getSummary(getItems(), getSelected());
    }

    function syncTriggerLabel() {
      var items = getItems();
      var selected = getSelected();
      var countEl = dom[cfg.countDomKey];
      var textEl = dom[cfg.textDomKey];
      if (countEl) {
        countEl.textContent = selected.size + '/' + items.length;
      }
      if (textEl) {
        textEl.textContent = getSummary();
      }
    }

    function setFocus(idx, scrollInto, moveDomFocus) {
      var listEl = getListEl();
      if (!listEl) {
        state[cfg.focusStateKey] = -1;
        return;
      }
      var opts = listEl.querySelectorAll(rowSelector);
      if (!opts.length) {
        state[cfg.focusStateKey] = -1;
        return;
      }
      var next = ((idx % opts.length) + opts.length) % opts.length;
      state[cfg.focusStateKey] = next;
      for (var i = 0; i < opts.length; i++) {
        opts[i].classList.toggle('is-focused', i === next);
      }
      if (moveDomFocus && typeof opts[next].focus === 'function') {
        opts[next].focus({ preventScroll: !scrollInto });
      }
      if (scrollInto && typeof opts[next].scrollIntoView === 'function') {
        opts[next].scrollIntoView({ block: 'nearest' });
      }
    }

    function renderOptions() {
      var listEl = getListEl();
      if (!listEl) return;
      var q = String(state[cfg.searchStateKey] || '').trim().toLowerCase();
      listEl.innerHTML = '';

      var items = getItems();
      var visible = [];
      for (var i = 0; i < items.length; i++) {
        if (!q || cfg.matches(items[i], q)) visible.push(items[i]);
      }

      if (visible.length === 0) {
        var empty = document.createElement('div');
        empty.className = 'dropdown-empty';
        empty.textContent = cfg.emptyText;
        listEl.appendChild(empty);
        state[cfg.focusStateKey] = -1;
        return;
      }

      var selected = getSelected();
      var sem = cfg.getDotColor ? App.getSemanticColors() : null;
      var frag = document.createDocumentFragment();
      for (var k = 0; k < visible.length; k++) {
        var it = visible[k];
        var key = cfg.getKey(it);
        var checked = selected.has(key);

        var row = document.createElement('div');
        row.className = 'dropdown-option' + (checked ? ' is-selected' : '');
        row.setAttribute('role', 'option');
        row.setAttribute('aria-selected', checked ? 'true' : 'false');
        row.setAttribute(cfg.attrName, String(key));
        row.tabIndex = -1;
        row.title = cfg.getTitle(it);

        var cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.className = 'custom-checkbox';
        cb.tabIndex = -1;
        cb.checked = checked;
        cb.setAttribute('aria-hidden', 'true');
        row.appendChild(cb);

        if (cfg.getDotColor) {
          var dot = document.createElement('span');
          dot.className = 'model-dot';
          dot.style.backgroundColor = cfg.getDotColor(it, sem);
          row.appendChild(dot);
        }

        var lbl = document.createElement('span');
        lbl.className = 'dropdown-option-label';
        lbl.textContent = it.name;
        row.appendChild(lbl);

        var meta = document.createElement('span');
        meta.className = 'dropdown-option-meta';
        meta.textContent = cfg.getMeta(it);
        row.appendChild(meta);

        frag.appendChild(row);
      }
      listEl.appendChild(frag);

      if (state[cfg.focusStateKey] >= visible.length) {
        state[cfg.focusStateKey] = visible.length - 1;
      }
      if (state[cfg.focusStateKey] >= 0) {
        setFocus(state[cfg.focusStateKey], false, false);
      }
    }

    function toggleOptionByRow(row, forcedChecked) {
      if (!row) return;
      var key = cfg.parseKey(row.getAttribute(cfg.attrName));
      if (key === null) return;
      var selected = getSelected();
      var checked = typeof forcedChecked === 'boolean' ? forcedChecked : !selected.has(key);
      if (checked) {
        selected.add(key);
      } else {
        selected.delete(key);
      }
      row.classList.toggle('is-selected', checked);
      row.setAttribute('aria-selected', checked ? 'true' : 'false');
      var cb = row.querySelector('input[type="checkbox"]');
      if (cb) cb.checked = checked;

      syncTriggerLabel();
      state.page = 1;
      App.scheduleRecompute();
    }

    function syncCheckboxesUI() {
      var listEl = getListEl();
      if (listEl) {
        var selected = getSelected();
        var rows = listEl.querySelectorAll(rowSelector);
        for (var i = 0; i < rows.length; i++) {
          var key = cfg.parseKey(rows[i].getAttribute(cfg.attrName));
          var checked = key !== null && selected.has(key);
          rows[i].classList.toggle('is-selected', checked);
          rows[i].setAttribute('aria-selected', checked ? 'true' : 'false');
          var cb = rows[i].querySelector('input[type="checkbox"]');
          if (cb) cb.checked = checked;
        }
      }
      syncTriggerLabel();
    }

    function selectAll() {
      state[cfg.selectedStateKey] = new Set(getItems().map(cfg.getKey));
    }

    function toggleSolo(key) {
      if (!cfg.isValidSoloKey(key)) return;
      var selected = getSelected();
      if (selected.size === 1 && selected.has(key)) {
        selectAll();
      } else {
        state[cfg.selectedStateKey] = new Set([key]);
      }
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

    function bind() {
      var wrapEl = dom[cfg.wrapDomKey];
      var btnEl = dom[cfg.btnDomKey];
      var menuEl = dom[cfg.menuDomKey];
      var searchEl = dom[cfg.searchDomKey];
      var selectAllEl = dom[cfg.selectAllDomKey];
      var clearAllEl = dom[cfg.clearAllDomKey];
      var listEl = getListEl();

      if (wrapEl) {
        wrapEl.addEventListener('click', function (e) {
          e.stopPropagation();
        });
      }
      if (btnEl) {
        btnEl.addEventListener('click', function () {
          if (!state.raw) return;
          if (state.activePopover === cfg.popoverName) {
            App.closeAllPopovers(null);
          } else {
            App.openPopover(cfg.popoverName);
          }
        });
        btnEl.addEventListener('keydown', function (e) {
          if (!state.raw) return;
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            if (state.activePopover !== cfg.popoverName) {
              App.openPopover(cfg.popoverName);
              setFocus(e.key === 'ArrowDown' ? 0 : -1, true, true);
            } else {
              var curIdx = state[cfg.focusStateKey];
              var nextIdx = e.key === 'ArrowDown'
                ? (curIdx < 0 ? 0 : curIdx + 1)
                : (curIdx <= 0 ? -1 : curIdx - 1);
              setFocus(nextIdx, true, true);
            }
          } else if (
            (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') &&
            state.activePopover === cfg.popoverName &&
            state[cfg.focusStateKey] >= 0 &&
            listEl
          ) {
            e.preventDefault();
            var btnOpts = listEl.querySelectorAll(rowSelector);
            if (btnOpts[state[cfg.focusStateKey]]) toggleOptionByRow(btnOpts[state[cfg.focusStateKey]]);
          }
        });
      }

      if (searchEl) {
        searchEl.addEventListener('input', function () {
          state[cfg.searchStateKey] = searchEl.value || '';
          scheduleSearch();
        });
      }

      if (menuEl) {
        menuEl.addEventListener('keydown', function (e) {
          var isSearchInput = e.target === searchEl;
          var isActionBtn = e.target === selectAllEl || e.target === clearAllEl;
          var curIdx = state[cfg.focusStateKey];
          var opts;
          if (e.key === 'ArrowDown') {
            e.preventDefault();
            setFocus(curIdx < 0 ? 0 : curIdx + 1, true, true);
          } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            setFocus(curIdx <= 0 ? -1 : curIdx - 1, true, true);
          } else if (e.key === 'Enter' && !isActionBtn && curIdx >= 0 && listEl) {
            e.preventDefault();
            opts = listEl.querySelectorAll(rowSelector);
            if (opts[curIdx]) toggleOptionByRow(opts[curIdx]);
          } else if ((e.key === ' ' || e.key === 'Spacebar') && !isSearchInput && !isActionBtn && curIdx >= 0 && listEl) {
            e.preventDefault();
            opts = listEl.querySelectorAll(rowSelector);
            if (opts[curIdx]) toggleOptionByRow(opts[curIdx]);
          }
        });
      }

      // 仅监听 click：复选框点击同时会派发 change，避免双击回弹
      if (listEl) {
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

      if (selectAllEl) {
        selectAllEl.addEventListener('click', function () {
          selectAll();
          syncCheckboxesUI();
          state.page = 1;
          App.scheduleRecompute();
        });
      }

      if (clearAllEl) {
        clearAllEl.addEventListener('click', function () {
          getSelected().clear();
          syncCheckboxesUI();
          state.page = 1;
          App.scheduleRecompute();
        });
      }
    }

    return {
      renderOptions: renderOptions,
      setFocus: setFocus,
      toggleOptionByRow: toggleOptionByRow,
      syncCheckboxesUI: syncCheckboxesUI,
      getSummary: getSummary,
      syncTriggerLabel: syncTriggerLabel,
      selectAll: selectAll,
      toggleSolo: toggleSolo,
      scheduleSearch: scheduleSearch,
      bind: bind
    };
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
    getMeta: function (it) {
      return App.fmtCompact(it.total) + ' · ' + App.fmtFull(it.convCount) + ' 会话';
    },
    getSummary: function (items, selected) {
      var totalCount = items.length;
      var selectedCount = selected.size;
      if (totalCount === 0) return '暂无工作区';
      if (selectedCount === totalCount) return '全部工作区 (' + totalCount + ')';
      if (selectedCount === 0) return '未选工作区';
      if (selectedCount === 1) {
        return Array.from(selected)[0] || '已选 1 个工作区';
      }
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
    matches: function (m, q) {
      return m.name.toLowerCase().indexOf(q) !== -1;
    },
    getDotColor: function (mod, sem) {
      return state.modelColorMap[mod.idx] || sem.accent;
    },
    getTitle: function (mod) {
      return mod.name + '（全量 ' + App.fmtFull(mod.total) + ' Token）';
    },
    getMeta: function (mod) {
      return App.fmtCompact(mod.total);
    },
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
