/* Antigravity Token Dashboard - Table Tabs, Debounced Search & Interaction Bindings */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function countGlobalActiveModels(agg) {
    if (!agg || !agg.modelTotals) return 0;
    var active = 0;
    for (var i = 0; i < agg.modelTotals.length; i++) {
      if (agg.modelTotals[i] > 0 || (agg.modelReqs && agg.modelReqs[i] > 0)) active += 1;
    }
    return active;
  }

  function renderConvCountBadge(dom, state) {
    var fmtFull = App.fmtFull;
    var hasConvQ = Boolean((state.search || '').trim());
    var globalConvs = state.agg ? state.agg.rootConvCount : 0;
    var sp = state.serverConvPage;
    var sTotal = sp ? sp.total : globalConvs;
    var sSubs = sp ? sp.merged_subagents : (state.agg ? state.agg.includedSubCount : 0);
    var srvLead = (hasConvQ && sp)
      ? ('匹配 ' + fmtFull(sTotal) + ' / 共 ' + fmtFull(globalConvs || sTotal) + ' 个会话')
      : (fmtFull(sTotal) + ' 个会话');
    dom.tableCountBadge.textContent = srvLead + (sSubs > 0 ? ' · 含 ' + fmtFull(sSubs) + ' 个子代理' : '');
    dom.tableCountBadge.title = '主会话 ' + fmtFull(sTotal) + ' 个（子代理用量已合并到主会话行）';
  }

  function renderActiveTableBadge(dom, state, activeModels) {
    var fmtFull = App.fmtFull;
    if (state.tableTab === 'tool') {
      var tRows = state.filteredToolRows || [];
      var allTools = state.agg && state.agg.tools ? (Number(state.agg.tools.activeTools) || 0) : tRows.length;
      var hasToolQ = Boolean((state.toolTableSearch || '').trim());
      var tCalls = 0;
      if (hasToolQ) {
        for (var ti = 0; ti < tRows.length; ti++) tCalls += Number(tRows[ti].calls) || 0;
      } else if (state.agg && state.agg.tools) {
        tCalls = Number(state.agg.tools.totalCalls) || 0;
      }
      var toolLead = hasToolQ
        ? ('匹配 ' + fmtFull(tRows.length) + ' / 共 ' + fmtFull(allTools) + ' 种工具')
        : ('共 ' + fmtFull(tRows.length) + ' 种工具');
      dom.tableCountBadge.textContent = toolLead + (tCalls > 0 ? (' · ' + fmtFull(tCalls) + ' 次调用') : '');
      dom.tableCountBadge.title = '当前筛选范围内各工具调用次数、成功率、耗时与 Token 用量汇总';
      return;
    }
    if (state.tableTab === 'model') {
      var mRows = state.filteredModelRows || [];
      var soloModel = state.selectedModels.size === 1 ? Array.from(state.selectedModels)[0] : null;
      var hasModelQ = Boolean((state.modelTableSearch || '').trim());
      dom.tableCountBadge.textContent = soloModel !== null
        ? '已筛选单一模型 · 点击恢复全部'
        : (hasModelQ
          ? ('匹配 ' + fmtFull(mRows.length) + ' / 共 ' + fmtFull(activeModels) + ' 个活跃模型')
          : ('共 ' + fmtFull(mRows.length) + ' 个活跃模型'));
      dom.tableCountBadge.title = '当前筛选范围内各活跃模型汇总指标，点击模型行可单独筛选该模型';
      return;
    }
    renderConvCountBadge(dom, state);
  }

  // 页签胶囊统一展示顶部全局筛选口径总量，避免切页签或输入局部搜索词时跳变；右侧徽标展示当前匹配数
  function syncTableTabMeta() {
    var state = App.state;
    var dom = App.dom;
    var fmtFull = App.fmtFull;
    var activeModels = countGlobalActiveModels(state.agg);

    if (dom.tabConvCount) {
      var globalConvs = state.agg
        ? state.agg.rootConvCount
        : (state.serverConvPage ? state.serverConvPage.total : 0);
      dom.tabConvCount.textContent = fmtFull(globalConvs);
    }
    if (dom.tabModelCount && state.agg) {
      dom.tabModelCount.textContent = fmtFull(activeModels);
    }
    if (dom.tabToolCount && state.agg) {
      var activeT = state.agg.tools ? (Number(state.agg.tools.activeTools) || 0) : 0;
      dom.tabToolCount.textContent = fmtFull(activeT);
    }
    if (dom.tableCountBadge) {
      renderActiveTableBadge(dom, state, activeModels);
    }
  }

  function syncTableTabUI() {
    var state = App.state;
    var dom = App.dom;
    var tab = state.tableTab;
    var isModel = tab === 'model';
    var isTool = tab === 'tool';
    if (dom.tableTabButtons) {
      for (var i = 0; i < dom.tableTabButtons.length; i++) {
        var btn = dom.tableTabButtons[i];
        var on = btn.getAttribute('data-table-tab') === tab;
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-selected', on ? 'true' : 'false');
      }
    }
    if (dom.convTablePanel) dom.convTablePanel.hidden = isModel || isTool;
    if (dom.modelTablePanel) dom.modelTablePanel.hidden = !isModel;
    if (dom.toolTablePanel) dom.toolTablePanel.hidden = !isTool;
    if (dom.convSearchInput) {
      var val = isTool ? state.toolTableSearch : (isModel ? state.modelTableSearch : state.search);
      dom.convSearchInput.value = val;
      dom.convSearchInput.placeholder = isTool ? '搜索工具名称 / 功能分类…' : (isModel ? '搜索模型名称…' : '搜索标题 / ID / 工作区 / 模型 / 子代理…');
      dom.convSearchInput.setAttribute('aria-label', isTool ? '搜索工具名称或分类' : (isModel ? '搜索模型名称' : '搜索会话（标题、ID、工作区、主要模型、子代理）'));
      if (dom.convSearchClear) dom.convSearchClear.hidden = !val;
    }
    if (dom.exportCsvBtn) {
      dom.exportCsvBtn.title = isTool ? '导出当前筛选与排序后的工具汇总为 CSV' : (isModel ? '导出当前筛选与排序后的模型汇总为 CSV' : '导出当前筛选与排序后的全部会话（子代理已合并）为 CSV');
    }
    syncTableTabMeta();
  }

  function cancelTableSearchDebounce() {
    var state = App.state;
    if (!state.searchDebounceTimer) return false;
    clearTimeout(state.searchDebounceTimer);
    state.searchDebounceTimer = null;
    return true;
  }

  function executeActiveTableSearch() {
    var state = App.state;
    if (state.tableTab === 'model') App.applyModelTableFilterSortAndRender();
    else if (state.tableTab === 'tool') { if (typeof App.applyToolTableFilterSortAndRender === 'function') App.applyToolTableFilterSortAndRender(); }
    else { state.page = 1; App.applyTableFilterSortAndRender(); }
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
  }

  function flushTableSearchDebounce() {
    if (!cancelTableSearchDebounce()) return false;
    executeActiveTableSearch();
    return true;
  }

  function switchTableTab(tab) {
    var state = App.state;
    var next = tab === 'model' ? 'model' : (tab === 'tool' ? 'tool' : 'conv');
    if (state.tableTab === next) return;
    cancelTableSearchDebounce();
    state.tableTab = next;
    syncTableTabUI();
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    if (next === 'model') { if (state.agg) App.applyModelTableFilterSortAndRender(); }
    else if (next === 'tool') { if (state.agg && typeof App.applyToolTableFilterSortAndRender === 'function') App.applyToolTableFilterSortAndRender(); }
    else if (state.convPageDirty || !state.serverConvPage) App.refreshServerConversations();
    else App.renderTableUI();
  }

  function scheduleTableSearch() {
    var state = App.state;
    cancelTableSearchDebounce();
    var delayMs = state.tableTab === 'conv' ? 200 : 120;
    state.searchDebounceTimer = setTimeout(function () { state.searchDebounceTimer = null; executeActiveTableSearch(); }, delayMs);
  }

  function clearTableSearch(refocus) {
    var state = App.state;
    var dom = App.dom;
    cancelTableSearchDebounce();
    dom.convSearchInput.value = '';
    dom.convSearchClear.hidden = true;
    if (state.tableTab === 'model') state.modelTableSearch = '';
    else if (state.tableTab === 'tool') state.toolTableSearch = '';
    else state.search = '';
    executeActiveTableSearch();
    if (refocus) dom.convSearchInput.focus();
  }

  function bindSortHeaderGroup(headers, attrName, onTrigger) {
    if (!headers) return;
    headers.forEach(function (th) {
      function run() { onTrigger(th.getAttribute(attrName)); }
      th.addEventListener('click', run);
      th.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); run(); } });
    });
  }

  function bindTableRowInteractions(dom, state) {
    function activateConvRow(tr) {
      if (!tr) return;
      var titleEl = tr.querySelector('.cell-title-text');
      App.openDrawer(Number(tr.getAttribute('data-conv-idx')), tr.getAttribute('data-conv-id') || '', titleEl ? titleEl.textContent : '');
    }
    dom.convTableBody.addEventListener('click', function (e) { activateConvRow(e.target.closest('tr[data-conv-idx]')); });
    dom.convTableBody.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      var tr = e.target.closest('tr[data-conv-idx]');
      if (tr) { e.preventDefault(); activateConvRow(tr); }
    });
    if (dom.modelTableBody) {
      dom.modelTableBody.addEventListener('click', function (e) {
        var tr = e.target.closest('tr[data-model-idx]');
        if (tr && typeof App.toggleSoloModel === 'function') App.toggleSoloModel(Number(tr.getAttribute('data-model-idx')));
      });
      dom.modelTableBody.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        var tr = e.target.closest('tr[data-model-idx]');
        if (tr && typeof App.toggleSoloModel === 'function') { e.preventDefault(); App.toggleSoloModel(Number(tr.getAttribute('data-model-idx'))); }
      });
    }
    dom.paginationControls.addEventListener('click', function (e) {
      var btn = e.target.closest('button[data-page]');
      if (!btn || btn.disabled) return;
      var page = Number(btn.getAttribute('data-page'));
      var role = btn.getAttribute('data-role');
      if (isNaN(page) || page < 1) return;
      cancelTableSearchDebounce();
      state.page = page;
      App.refreshServerConversations().then(function (rendered) { if (rendered) App.restorePaginationFocus(role); });
    });
  }

  function bindTableSortGroups(dom, state) {
    var STRING_SORT_KEYS = App.STRING_SORT_KEYS || { title: true, workspace: true, mainModel: true };
    bindSortHeaderGroup(dom.sortHeaders, 'data-sort', function (key) {
      if (!state.raw) return;
      cancelTableSearchDebounce();
      if (state.sortKey === key) state.sortDir = state.sortDir === 'desc' ? 'asc' : 'desc';
      else { state.sortKey = key; state.sortDir = STRING_SORT_KEYS[key] ? 'asc' : 'desc'; }
      state.page = 1;
      App.applyTableFilterSortAndRender();
      if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    });
    bindSortHeaderGroup(dom.modelSortHeaders, 'data-model-sort', function (key) {
      if (!state.agg) return;
      cancelTableSearchDebounce();
      if (state.modelSortKey === key) state.modelSortDir = state.modelSortDir === 'desc' ? 'asc' : 'desc';
      else { state.modelSortKey = key; state.modelSortDir = key === 'name' ? 'asc' : 'desc'; }
      App.applyModelTableFilterSortAndRender();
      if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    });
    bindSortHeaderGroup(dom.toolSortHeaders, 'data-tool-sort', function (key) {
      if (!state.agg) return;
      cancelTableSearchDebounce();
      if (state.toolSortKey === key) state.toolSortDir = state.toolSortDir === 'desc' ? 'asc' : 'desc';
      else { state.toolSortKey = key; state.toolSortDir = (key === 'name' || key === 'categoryLabel') ? 'asc' : 'desc'; }
      if (typeof App.applyToolTableFilterSortAndRender === 'function') App.applyToolTableFilterSortAndRender();
      if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    });
  }

  function bindTable() {
    var state = App.state;
    var dom = App.dom;
    if (dom.tableTabGroup) {
      dom.tableTabGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.table-tab[data-table-tab]');
        if (btn) switchTableTab(btn.getAttribute('data-table-tab'));
      });
    }
    dom.convSearchInput.addEventListener('input', function () {
      var val = dom.convSearchInput.value || '';
      if (state.tableTab === 'model') state.modelTableSearch = val;
      else if (state.tableTab === 'tool') state.toolTableSearch = val;
      else state.search = val;
      dom.convSearchClear.hidden = !val;
      scheduleTableSearch();
    });
    dom.convSearchInput.addEventListener('keydown', function (e) {
      var curSearch = state.tableTab === 'tool' ? state.toolTableSearch : (state.tableTab === 'model' ? state.modelTableSearch : state.search);
      if (e.key === 'Escape' && curSearch) {
        e.preventDefault();
        e.stopPropagation();
        clearTableSearch(true);
      }
    });
    dom.convSearchClear.addEventListener('click', function () { clearTableSearch(true); });
    dom.exportCsvBtn.addEventListener('click', function () {
      if (typeof App.exportFilteredCsv === 'function') App.exportFilteredCsv();
    });
    bindTableSortGroups(dom, state);
    bindTableRowInteractions(dom, state);
    if (dom.pageSizeSelect) {
      dom.pageSizeSelect.addEventListener('change', function () { setPageSize(Number(dom.pageSizeSelect.value)); });
    }
  }

  function normalizePageSize(val) {
    var opts = App.PAGE_SIZE_OPTIONS || [10, 20, 50, 100];
    var n = Math.floor(Number(val));
    for (var i = 0; i < opts.length; i++) {
      if (opts[i] === n) return n;
    }
    return App.PAGE_SIZE || 10;
  }

  function readSavedPageSize() {
    try {
      var raw = localStorage.getItem(App.PAGE_SIZE_STORAGE_KEY);
      if (raw !== null && raw !== '') return normalizePageSize(raw);
    } catch (e) {}
    return App.PAGE_SIZE || 10;
  }

  function setPageSize(nextSize) {
    var state = App.state;
    var dom = App.dom;
    var valid = normalizePageSize(nextSize);
    if (dom.pageSizeSelect) dom.pageSizeSelect.value = String(valid);
    try { localStorage.setItem(App.PAGE_SIZE_STORAGE_KEY, String(valid)); } catch (e) {}
    if (state.pageSize === valid) return;
    cancelTableSearchDebounce();
    state.pageSize = valid;
    state.page = 1;
    if (state.raw) {
      App.applyTableFilterSortAndRender();
      if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    }
  }

  App.syncTableTabMeta = syncTableTabMeta;
  App.syncTableTabUI = syncTableTabUI;
  App.cancelTableSearchDebounce = cancelTableSearchDebounce;
  App.flushTableSearchDebounce = flushTableSearchDebounce;
  App.switchTableTab = switchTableTab;
  App.scheduleTableSearch = scheduleTableSearch;
  App.clearTableSearch = clearTableSearch;
  App.readSavedPageSize = readSavedPageSize;
  App.setPageSize = setPageSize;
  App.bindTable = bindTable;
})(typeof window !== 'undefined' ? window : globalThis);
