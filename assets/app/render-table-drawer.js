/* Antigravity Token Dashboard - Conversation Leaderboard Table Renderer & Server Page Loader */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var STRING_SORT_KEYS = { title: true, workspace: true, mainModel: true };
  var convReqSeq = 0;

  function coerceNonNegIndex(val) {
    if (val === null || val === undefined || val === '') return -1;
    var n = Number(val);
    return (isFinite(n) && n >= 0) ? Math.floor(n) : -1;
  }

  function normalizeServerConvRow(it) {
    return {
      convIdx: coerceNonNegIndex(it.conv_idx),
      id: it.id ? String(it.id) : '',
      title: it.title ? String(it.title) : '(未命名会话)',
      workspace: it.workspace ? String(it.workspace) : App.NO_WS,
      workspace_path: it.workspace_path ? String(it.workspace_path) : '',
      parent: it.parent ? String(it.parent) : '',
      agent: it.agent ? String(it.agent) : '',
      isOrphanSub: it.is_orphan !== undefined ? Boolean(it.is_orphan) : Boolean(it.is_subagent),
      subCount: Number(it.active_subagent_count) || 0,
      subTotalAll: Number(it.subagent_count) || 0,
      subTokens: Number(it.sub_tokens) || 0,
      mainModel: it.main_model ? String(it.main_model) : 'unknown',
      mainModelIdx: coerceNonNegIndex(it.main_model_idx),
      requests: Number(it.requests) || 0,
      input: Number(it.input) || 0,
      cache_read: Number(it.cache_read) || 0,
      output: Number(it.output) || 0,
      total: Number(it.total) || 0,
      avgSpeed: (it.weighted_speed !== null && it.weighted_speed !== undefined) ? Number(it.weighted_speed) : null,
      speedSamples: Number(it.speed_samples) || 0,
      avgTtft: App.toFiniteNumberOrNull ? App.toFiniteNumberOrNull(it.avg_ttft_s) : ((it.avg_ttft_s !== null && it.avg_ttft_s !== undefined) ? Number(it.avg_ttft_s) : null),
      p50Ttft: App.toFiniteNumberOrNull ? App.toFiniteNumberOrNull(it.p50_ttft_s) : ((it.p50_ttft_s !== null && it.p50_ttft_s !== undefined) ? Number(it.p50_ttft_s) : null),
      p90Ttft: App.toFiniteNumberOrNull ? App.toFiniteNumberOrNull(it.p90_ttft_s) : ((it.p90_ttft_s !== null && it.p90_ttft_s !== undefined) ? Number(it.p90_ttft_s) : null),
      ttftSamples: Number(it.ttft_samples) || 0,
      first_ts: Number(it.first_ts) || 0,
      last_ts: Number(it.last_ts) || 0
    };
  }

  function setConvTableLoading(loading) {
    var state = App.state;
    var dom = App.dom;
    state.convLoading = Boolean(loading);
    if (!state.convLoading) convReqSeq += 1;
    if (dom.convTablePanel) {
      dom.convTablePanel.classList.toggle('is-loading', state.convLoading);
      dom.convTablePanel.setAttribute('aria-busy', state.convLoading ? 'true' : 'false');
    }
  }

  function refreshServerConversations(opts) {
    var state = App.state;
    if (!state.raw || !App.ApiClient) return Promise.resolve(false);
    var PAGE_SIZE = state.pageSize || App.PAGE_SIZE || 10;
    state.convPageDirty = false;
    var reqSeq = ++convReqSeq;
    setConvTableLoading(true);

    return App.ApiClient.fetchConversations(opts).then(function (data) {
      if (reqSeq !== convReqSeq) return false;
      if (state.tableTab !== 'conv' || state.convPageDirty) {
        state.convPageDirty = true;
        setConvTableLoading(false);
        return false;
      }
      setConvTableLoading(false);
      var rawItems = data && Array.isArray(data.items) ? data.items : [];
      var rows = new Array(rawItems.length);
      for (var i = 0; i < rawItems.length; i++) rows[i] = normalizeServerConvRow(rawItems[i]);

      var curPage = Math.max(1, Number(data && data.page) || 1);
      var pageSize = Math.max(1, Number(data && data.page_size) || PAGE_SIZE);
      var total = Math.max(0, Number(data && data.total) || 0);
      var totalPages = Math.max(1, Number(data && data.total_pages) || Math.ceil(total / pageSize) || 1);
      state.page = curPage;
      state.serverConvPage = {
        page: curPage,
        page_size: pageSize,
        total: total,
        total_pages: totalPages,
        merged_subagents: Math.max(0, Number(data && data.merged_subagents) || 0),
        items: rows
      };
      state.filteredRows = rows;
      renderTableUI();
      return true;
    }, function (err) {
      if (reqSeq !== convReqSeq) return false;
      setConvTableLoading(false);
      if (App.isAbortError && App.isAbortError(err)) {
        state.convPageDirty = true;
        return false;
      }
      if (typeof App.showToast === 'function') {
        App.showToast('加载会话列表失败：' + ((err && err.message) || '网络错误'), true);
      }
      return false;
    });
  }

  function applyTableFilterSortAndRender() {
    refreshServerConversations();
  }

  function renderTableUI() {
    var dom = App.dom;
    var cssEscape = App.cssEscape;
    var activeEl = document.activeElement;
    var pagFocusRole = activeEl && dom.paginationControls.contains(activeEl) ? activeEl.getAttribute('data-role') : null;
    var focusedRowConv = activeEl && activeEl.parentNode === dom.convTableBody ? activeEl.getAttribute('data-conv-idx') : null;
    var focusedRowId = activeEl && activeEl.parentNode === dom.convTableBody ? activeEl.getAttribute('data-conv-id') : null;

    renderTableBody();

    if (pagFocusRole) {
      App.restorePaginationFocus(pagFocusRole);
    } else if (focusedRowId) {
      var rowById = dom.convTableBody.querySelector('tr[data-conv-id="' + cssEscape(focusedRowId) + '"]');
      if (rowById) rowById.focus();
    } else if (focusedRowConv !== null) {
      var row = dom.convTableBody.querySelector('tr[data-conv-idx="' + cssEscape(focusedRowConv) + '"]');
      if (row) row.focus();
    }
  }

  function buildConvTableRowHtml(r, activeRootId) {
    var escapeHtml = App.escapeHtml;
    var fmtFull = App.fmtFull;
    var fmtSpeed = App.fmtSpeed;
    var formatEpochLocal = App.formatEpochLocal;
    var numCell = App.numCell;

    var safeTitle = escapeHtml(r.title);
    var lead = r.isOrphanSub
      ? '<span class="badge-subagent" title="' + escapeHtml('父会话 ' + (r.parent || '') + ' 不在当前数据中，作为独立行展示') + '">子代理</span>'
      : '';
    var trailTip = r.subTokens > 0
      ? ('已合并 ' + fmtFull(r.subCount) + ' 个子代理的用量（共 ' + fmtFull(r.subTotalAll) + ' 个，子代理 Token ' + fmtFull(r.subTokens) + '）')
      : ('已合并 ' + fmtFull(r.subCount) + ' 个子代理的用量（共 ' + fmtFull(r.subTotalAll || r.subCount) + ' 个）');
    var trail = r.subCount > 0
      ? '<span class="badge-subcount" title="' + escapeHtml(trailTip) + '">含 ' + fmtFull(r.subCount) + ' 个子代理</span>'
      : '';
    var speedStr = fmtSpeed(r.avgSpeed);
    var speedTitle = r.avgSpeed !== null ? (speedStr + '（有效样本 ' + fmtFull(r.speedSamples) + ' 条）') : '无有效速度样本';
    var fmtTtft = typeof App.formatTtft === 'function' ? App.formatTtft : function (v) { return v > 0 ? v.toFixed(2) + ' s' : '—'; };
    var primaryTtft = (r.avgTtft !== null && r.avgTtft > 0) ? r.avgTtft : ((r.p50Ttft !== null && r.p50Ttft > 0) ? r.p50Ttft : null);
    var hasTtft = r.ttftSamples > 0 && primaryTtft !== null;
    var ttftStr = hasTtft ? fmtTtft(primaryTtft) : '—';
    var ttftTitle = '暂无首字计时样本';
    if (hasTtft) {
      var ttftParts = [];
      if (r.avgTtft !== null && r.avgTtft > 0) ttftParts.push('平均首字 ' + fmtTtft(r.avgTtft));
      if (r.p50Ttft !== null && r.p50Ttft > 0) ttftParts.push('中位数 ' + fmtTtft(r.p50Ttft));
      if (r.p90Ttft !== null && r.p90Ttft > 0) ttftParts.push('P90 ' + fmtTtft(r.p90Ttft));
      ttftTitle = ttftParts.join(' · ') + '（有效样本 ' + fmtFull(r.ttftSamples) + ' 条）';
    }
    var isRowActive = Boolean(activeRootId) && r.id === activeRootId;

    return '<tr data-conv-idx="' + r.convIdx + '" data-conv-id="' + escapeHtml(r.id) + '"' + (isRowActive ? ' class="row-active"' : '') + ' tabindex="0">' +
      '<td><div class="cell-title-wrap">' + lead +
        '<span class="cell-title-text" title="' + safeTitle + '">' + safeTitle + '</span>' + trail +
      '</div></td>' +
      '<td class="cell-ws" title="' + escapeHtml(r.workspace_path || r.workspace) + '">' + escapeHtml(r.workspace) + '</td>' +
      '<td class="cell-model">' + App.modelChipHtml(r.mainModel, r.mainModelIdx) + '</td>' +
      numCell(r.requests) + numCell(r.input) + numCell(r.cache_read) + numCell(r.output) + numCell(r.total, 'cell-total') +
      '<td class="col-num cell-speed" title="' + escapeHtml(speedTitle) + '">' + escapeHtml(speedStr) + '</td>' +
      '<td class="col-num cell-ttft" title="' + escapeHtml(ttftTitle) + '">' + escapeHtml(ttftStr) + '</td>' +
      '<td class="cell-time" title="' + escapeHtml(formatEpochLocal(r.last_ts, true)) + '">' + escapeHtml(formatEpochLocal(r.last_ts, false)) + '</td>' +
    '</tr>';
  }

  function renderTableBody() {
    var state = App.state;
    var dom = App.dom;
    var PAGE_SIZE = state.pageSize || App.PAGE_SIZE || 10;
    var fmtFull = App.fmtFull;

    if (dom.pageSizeSelect && String(dom.pageSizeSelect.value) !== String(PAGE_SIZE)) {
      dom.pageSizeSelect.value = String(PAGE_SIZE);
    }

    var srvPage = state.serverConvPage;
    var pageSize = srvPage ? srvPage.page_size : PAGE_SIZE;
    var total = srvPage ? srvPage.total : 0;
    var startIdx = (state.page - 1) * pageSize;
    var pageRows = srvPage ? srvPage.items : [];
    var endIdx = Math.min(startIdx + pageRows.length, total);
    var totalPages = srvPage ? srvPage.total_pages : 1;

    if (typeof App.syncTableTabMeta === 'function') App.syncTableTabMeta();

    for (var h = 0; h < dom.sortHeaders.length; h++) {
      var th = dom.sortHeaders[h];
      var active = th.getAttribute('data-sort') === state.sortKey;
      th.classList.remove('active-sort', 'asc', 'desc');
      if (active) th.classList.add('active-sort', state.sortDir);
      th.setAttribute('aria-sort', active ? (state.sortDir === 'asc' ? 'ascending' : 'descending') : 'none');
    }

    if (total === 0 || pageRows.length === 0) {
      dom.convTableBody.innerHTML = '';
      dom.tableEmptyMsg.hidden = false;
      if (typeof App.syncTableEmptyState === 'function') App.syncTableEmptyState('conv', dom.tableEmptyMsg, state.search);
      dom.paginationInfo.textContent = '第 0 - 0 条，共 0 条';
      dom.paginationControls.innerHTML = '';
      return;
    }

    dom.tableEmptyMsg.hidden = true;
    var activeRootId = state.drawer && state.drawer.rootId ? state.drawer.rootId : '';
    var htmlParts = new Array(pageRows.length);
    for (var i = 0; i < pageRows.length; i++) {
      htmlParts[i] = buildConvTableRowHtml(pageRows[i], activeRootId);
    }

    dom.convTableBody.innerHTML = htmlParts.join('');
    dom.paginationInfo.textContent = '第 ' + fmtFull(startIdx + 1) + ' - ' + fmtFull(endIdx) + ' 条，共 ' + fmtFull(total) + ' 条';
    App.renderPaginationControls(totalPages);
  }

  App.STRING_SORT_KEYS = STRING_SORT_KEYS;
  App.normalizeServerConvRow = normalizeServerConvRow;
  App.setConvTableLoading = setConvTableLoading;
  App.refreshServerConversations = refreshServerConversations;
  App.applyTableFilterSortAndRender = applyTableFilterSortAndRender;
  App.renderTableUI = renderTableUI;
  App.renderTableBody = renderTableBody;
})(typeof window !== 'undefined' ? window : globalThis);
