/* Antigravity Token Dashboard - Table Tabs, Debounced Search & Interaction Bindings */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function syncTableTabMeta() {
    var state = App.state;
    var dom = App.dom;
    var fmtFull = App.fmtFull;
    var tab = state.tableTab;
    var isModel = tab === 'model';
    var isTool = tab === 'tool';
    if (dom.tabConvCount) {
      if (state.dataMode === 'server') {
        var srvTot = state.serverConvPage ? state.serverConvPage.total : (state.agg ? state.agg.rootConvCount : 0);
        dom.tabConvCount.textContent = fmtFull(srvTot);
      } else if (state.agg) {
        var cLen = state.filteredRows ? state.filteredRows.length : (Array.isArray(state.agg.rows) ? state.agg.rows.length : 0);
        dom.tabConvCount.textContent = fmtFull(cLen);
      }
    }
    if (dom.tabModelCount && state.agg && state.agg.modelTotals) {
      var activeM = 0;
      for (var mi = 0; mi < state.agg.modelTotals.length; mi++) {
        if (state.agg.modelTotals[mi] > 0) activeM += 1;
      }
      dom.tabModelCount.textContent = fmtFull(activeM);
    }
    if (dom.tabToolCount && state.agg) {
      var activeT = state.agg.tools ? (Number(state.agg.tools.activeTools) || 0) : 0;
      dom.tabToolCount.textContent = fmtFull(activeT);
    }
    if (!dom.tableCountBadge) return;
    if (isTool) {
      var tRows = state.filteredToolRows || [];
      var tCalls = state.agg && state.agg.tools ? (Number(state.agg.tools.totalCalls) || 0) : 0;
      dom.tableCountBadge.textContent = '共 ' + fmtFull(tRows.length) + ' 种工具' + (tCalls > 0 ? (' · ' + fmtFull(tCalls) + ' 次调用') : '');
      dom.tableCountBadge.title = '当前筛选范围内各工具调用次数、成功率、耗时与 Token 用量汇总';
    } else if (isModel) {
      var mRows = state.filteredModelRows || [];
      var soloModel = state.selectedModels.size === 1 ? Array.from(state.selectedModels)[0] : null;
      dom.tableCountBadge.textContent = soloModel !== null
        ? '已筛选单一模型 · 点击恢复全部'
        : ('共 ' + fmtFull(mRows.length) + ' 个活跃模型');
      dom.tableCountBadge.title = '当前筛选范围内各活跃模型汇总指标，点击模型行可单独筛选该模型';
    } else if (state.dataMode === 'server') {
      var sp = state.serverConvPage;
      var sTotal = sp ? sp.total : (state.agg ? state.agg.rootConvCount : 0);
      var sSubs = sp ? sp.merged_subagents : (state.agg ? state.agg.includedSubCount : 0);
      dom.tableCountBadge.textContent = fmtFull(sTotal) + ' 个会话' + (sSubs > 0 ? ' · 含 ' + fmtFull(sSubs) + ' 个子代理' : '');
      dom.tableCountBadge.title = '主会话 ' + fmtFull(sTotal) + ' 个（子代理用量已合并到主会话行）';
    } else {
      var rows = state.filteredRows || [];
      var subSum = 0;
      for (var s = 0; s < rows.length; s++) subSum += rows[s].subCount;
      dom.tableCountBadge.textContent = fmtFull(rows.length) + ' 个会话' + (subSum > 0 ? ' · 含 ' + fmtFull(subSum) + ' 个子代理' : '');
      dom.tableCountBadge.title = '主会话 ' + fmtFull(rows.length) + ' 个（子代理用量已合并到主会话行）';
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
      dom.convSearchInput.placeholder = isTool
        ? '搜索工具名称 / 功能分类…'
        : isModel
          ? '搜索模型名称…'
          : '搜索标题 / ID / 工作区 / 模型 / 子代理…';
      dom.convSearchInput.setAttribute('aria-label', isTool ? '搜索工具名称或分类' : isModel ? '搜索模型名称' : '搜索会话（标题、ID、工作区、主要模型、子代理）');
      if (dom.convSearchClear) dom.convSearchClear.hidden = !val;
    }
    if (dom.exportCsvBtn) {
      dom.exportCsvBtn.title = isTool
        ? '导出当前筛选与排序后的工具汇总为 CSV'
        : isModel
          ? '导出当前筛选与排序后的模型汇总为 CSV'
          : '导出当前筛选与排序后的全部会话（子代理已合并）为 CSV';
    }
    syncTableTabMeta();
  }

  function switchTableTab(tab) {
    var state = App.state;
    var next = tab === 'model' ? 'model' : (tab === 'tool' ? 'tool' : 'conv');
    if (state.tableTab === next) return;
    if (state.searchDebounceTimer) {
      clearTimeout(state.searchDebounceTimer);
      state.searchDebounceTimer = null;
    }
    state.tableTab = next;
    syncTableTabUI();
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    if (state.dataMode === 'server') {
      if (next === 'model') {
        if (state.agg) App.applyModelTableFilterSortAndRender();
      } else if (next === 'tool') {
        if (state.agg && typeof App.applyToolTableFilterSortAndRender === 'function') App.applyToolTableFilterSortAndRender();
      } else if (state.convPageDirty || !state.serverConvPage) {
        App.refreshServerConversations();
      } else {
        App.renderTableUI();
      }
      return;
    }
    if (state.agg) {
      if (next === 'model') App.applyModelTableFilterSortAndRender();
      else if (next === 'tool' && typeof App.applyToolTableFilterSortAndRender === 'function') App.applyToolTableFilterSortAndRender();
      else App.renderTableUI();
    }
  }

  function scheduleTableSearch() {
    var state = App.state;
    if (state.searchDebounceTimer) clearTimeout(state.searchDebounceTimer);
    var delayMs = (state.dataMode === 'server' && state.tableTab === 'conv') ? 200 : 120;
    state.searchDebounceTimer = setTimeout(function () {
      state.searchDebounceTimer = null;
      if (state.tableTab === 'model') {
        App.applyModelTableFilterSortAndRender();
      } else if (state.tableTab === 'tool') {
        if (typeof App.applyToolTableFilterSortAndRender === 'function') App.applyToolTableFilterSortAndRender();
      } else {
        state.page = 1;
        App.applyTableFilterSortAndRender();
      }
      if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    }, delayMs);
  }

  function clearTableSearch(refocus) {
    var state = App.state;
    var dom = App.dom;
    if (state.searchDebounceTimer) {
      clearTimeout(state.searchDebounceTimer);
      state.searchDebounceTimer = null;
    }
    if (state.tableTab === 'model') {
      state.modelTableSearch = '';
      dom.convSearchInput.value = '';
      dom.convSearchClear.hidden = true;
      App.applyModelTableFilterSortAndRender();
    } else if (state.tableTab === 'tool') {
      state.toolTableSearch = '';
      dom.convSearchInput.value = '';
      dom.convSearchClear.hidden = true;
      if (typeof App.applyToolTableFilterSortAndRender === 'function') App.applyToolTableFilterSortAndRender();
    } else {
      state.search = '';
      dom.convSearchInput.value = '';
      dom.convSearchClear.hidden = true;
      state.page = 1;
      App.applyTableFilterSortAndRender();
    }
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    if (refocus) dom.convSearchInput.focus();
  }

  function bindTable() {
    var state = App.state;
    var dom = App.dom;
    var STRING_SORT_KEYS = App.STRING_SORT_KEYS || { title: true, workspace: true, mainModel: true };

    if (dom.tableTabGroup) {
      dom.tableTabGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.table-tab[data-table-tab]');
        if (!btn) return;
        switchTableTab(btn.getAttribute('data-table-tab'));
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
      var curSearch = state.tableTab === 'tool'
        ? state.toolTableSearch
        : (state.tableTab === 'model' ? state.modelTableSearch : state.search);
      if (e.key === 'Escape' && curSearch) {
        e.preventDefault();
        e.stopPropagation();
        clearTableSearch(true);
      }
    });
    dom.convSearchClear.addEventListener('click', function () {
      clearTableSearch(true);
    });

    dom.exportCsvBtn.addEventListener('click', function () {
      if (typeof App.exportFilteredCsv === 'function') App.exportFilteredCsv();
    });

    dom.sortHeaders.forEach(function (th) {
      function triggerSort() {
        if (!state.raw) return;
        var key = th.getAttribute('data-sort');
        if (state.sortKey === key) {
          state.sortDir = state.sortDir === 'desc' ? 'asc' : 'desc';
        } else {
          state.sortKey = key;
          state.sortDir = STRING_SORT_KEYS[key] ? 'asc' : 'desc';
        }
        state.page = 1;
        App.applyTableFilterSortAndRender();
      }
      th.addEventListener('click', triggerSort);
      th.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          triggerSort();
        }
      });
    });

    dom.modelSortHeaders.forEach(function (th) {
      function triggerModelSort() {
        if (!state.agg) return;
        var key = th.getAttribute('data-model-sort');
        if (state.modelSortKey === key) {
          state.modelSortDir = state.modelSortDir === 'desc' ? 'asc' : 'desc';
        } else {
          state.modelSortKey = key;
          state.modelSortDir = key === 'name' ? 'asc' : 'desc';
        }
        App.applyModelTableFilterSortAndRender();
      }
      th.addEventListener('click', triggerModelSort);
      th.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          triggerModelSort();
        }
      });
    });

    if (dom.toolSortHeaders) {
      dom.toolSortHeaders.forEach(function (th) {
        function triggerToolSort() {
          if (!state.agg) return;
          var key = th.getAttribute('data-tool-sort');
          if (state.toolSortKey === key) {
            state.toolSortDir = state.toolSortDir === 'desc' ? 'asc' : 'desc';
          } else {
            state.toolSortKey = key;
            state.toolSortDir = (key === 'name' || key === 'categoryLabel') ? 'asc' : 'desc';
          }
          if (typeof App.applyToolTableFilterSortAndRender === 'function') App.applyToolTableFilterSortAndRender();
        }
        th.addEventListener('click', triggerToolSort);
        th.addEventListener('keydown', function (e) {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            triggerToolSort();
          }
        });
      });
    }

    dom.convTableBody.addEventListener('click', function (e) {
      var tr = e.target.closest('tr[data-conv-idx]');
      if (!tr) return;
      var titleEl = tr.querySelector('.cell-title-text');
      App.openDrawer(Number(tr.getAttribute('data-conv-idx')), tr.getAttribute('data-conv-id') || '', titleEl ? titleEl.textContent : '');
    });
    dom.convTableBody.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      var tr = e.target.closest('tr[data-conv-idx]');
      if (!tr) return;
      e.preventDefault();
      var titleEl = tr.querySelector('.cell-title-text');
      App.openDrawer(Number(tr.getAttribute('data-conv-idx')), tr.getAttribute('data-conv-id') || '', titleEl ? titleEl.textContent : '');
    });

    if (dom.modelTableBody) {
      dom.modelTableBody.addEventListener('click', function (e) {
        var tr = e.target.closest('tr[data-model-idx]');
        if (!tr) return;
        if (typeof App.toggleSoloModel === 'function') App.toggleSoloModel(Number(tr.getAttribute('data-model-idx')));
      });
      dom.modelTableBody.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        var tr = e.target.closest('tr[data-model-idx]');
        if (!tr) return;
        e.preventDefault();
        if (typeof App.toggleSoloModel === 'function') App.toggleSoloModel(Number(tr.getAttribute('data-model-idx')));
      });
    }

    dom.paginationControls.addEventListener('click', function (e) {
      var btn = e.target.closest('button[data-page]');
      if (!btn || btn.disabled) return;
      var page = Number(btn.getAttribute('data-page'));
      var role = btn.getAttribute('data-role');
      if (!isNaN(page) && page >= 1) {
        state.page = page;
        if (state.dataMode === 'server') {
          App.refreshServerConversations().then(function (rendered) {
            if (rendered) App.restorePaginationFocus(role);
          });
        } else {
          App.renderTableUI();
          App.restorePaginationFocus(role);
        }
      }
    });

    if (dom.pageSizeSelect) {
      dom.pageSizeSelect.addEventListener('change', function () {
        setPageSize(Number(dom.pageSizeSelect.value));
      });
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
    try {
      localStorage.setItem(App.PAGE_SIZE_STORAGE_KEY, String(valid));
    } catch (e) {}
    if (state.pageSize === valid) return;
    state.pageSize = valid;
    state.page = 1;
    if (state.raw) {
      App.applyTableFilterSortAndRender();
    }
  }

  App.syncTableTabMeta = syncTableTabMeta;
  App.syncTableTabUI = syncTableTabUI;
  App.switchTableTab = switchTableTab;
  App.scheduleTableSearch = scheduleTableSearch;
  App.clearTableSearch = clearTableSearch;
  App.readSavedPageSize = readSavedPageSize;
  App.setPageSize = setPageSize;
  App.bindTable = bindTable;
})(typeof window !== 'undefined' ? window : globalThis);
