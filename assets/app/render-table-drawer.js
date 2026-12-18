/* Antigravity Token Dashboard - Conversation Leaderboard Table & Pagination Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var STRING_SORT_KEYS = { title: true, workspace: true, mainModel: true };

  // W3C CSSOM-compatible CSS.escape with safe fallback for older/headless environments
  function cssEscape(val) {
    var str = String(val === null || val === undefined ? '' : val);
    if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') {
      return CSS.escape(str);
    }
    var out = '';
    for (var i = 0; i < str.length; i++) {
      var code = str.charCodeAt(i);
      if (code === 0) {
        out += '\uFFFD';
      } else if (
        (code >= 0x0001 && code <= 0x001f) ||
        code === 0x007f ||
        (i === 0 && code >= 0x0030 && code <= 0x0039) ||
        (i === 1 && code >= 0x0030 && code <= 0x0039 && str.charCodeAt(0) === 0x002d)
      ) {
        out += '\\' + code.toString(16) + ' ';
      } else if (i === 0 && str.length === 1 && code === 0x002d) {
        out += '\\-';
      } else if (
        code >= 0x0080 ||
        code === 0x002d ||
        code === 0x005f ||
        (code >= 0x0030 && code <= 0x0039) ||
        (code >= 0x0041 && code <= 0x005a) ||
        (code >= 0x0061 && code <= 0x007a)
      ) {
        out += str.charAt(i);
      } else {
        out += '\\' + str.charAt(i);
      }
    }
    return out;
  }

  function normalizeServerConvRow(it) {
    return {
      convIdx: typeof it.conv_idx === 'number' ? it.conv_idx : -1,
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
      mainModelIdx: typeof it.main_model_idx === 'number' ? it.main_model_idx : -1,
      requests: Number(it.requests) || 0,
      input: Number(it.input) || 0,
      cache_read: Number(it.cache_read) || 0,
      output: Number(it.output) || 0,
      total: Number(it.total) || 0,
      avgSpeed: (it.weighted_speed !== null && it.weighted_speed !== undefined) ? Number(it.weighted_speed) : null,
      speedSamples: Number(it.speed_samples) || 0,
      first_ts: Number(it.first_ts) || 0,
      last_ts: Number(it.last_ts) || 0
    };
  }

  var convReqSeq = 0;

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
    if (state.dataMode !== 'server' || !state.raw || !App.ApiClient) return Promise.resolve(false);
    var PAGE_SIZE = state.pageSize || App.PAGE_SIZE || 10;
    state.convPageDirty = false;
    var reqSeq = ++convReqSeq;
    setConvTableLoading(true);
    return App.ApiClient.fetchConversations(opts).then(function (data) {
      if (reqSeq !== convReqSeq || state.dataMode !== 'server' || state.tableTab !== 'conv' || state.convPageDirty) {
        return false;
      }
      setConvTableLoading(false);
      var rawItems = data && Array.isArray(data.items) ? data.items : [];
      var rows = new Array(rawItems.length);
      for (var i = 0; i < rawItems.length; i++) {
        rows[i] = normalizeServerConvRow(rawItems[i]);
      }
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
      if (App.isAbortError && App.isAbortError(err)) return false;
      if (reqSeq !== convReqSeq || state.dataMode !== 'server') return false;
      setConvTableLoading(false);
      if (typeof App.showToast === 'function') {
        App.showToast('加载会话列表失败：' + ((err && err.message) || '网络错误'), true);
      }
      return false;
    });
  }

  function applyTableFilterSortAndRender() {
    var state = App.state;
    if (state.dataMode === 'server') {
      refreshServerConversations();
      return;
    }
    if (!state.agg) return;
    var PAGE_SIZE = state.pageSize || App.PAGE_SIZE || 10;
    var compareText = App.compareText;
    var rows = state.agg.rows;
    var q = state.search.trim().toLowerCase();

    var filtered = q
      ? rows.filter(function (r) { return r.searchText.indexOf(q) !== -1; })
      : rows.slice();

    var key = state.sortKey;
    var dir = state.sortDir === 'asc' ? 1 : -1;
    var isStr = STRING_SORT_KEYS[key] === true;

    filtered.sort(function (a, b) {
      if (key === 'avgSpeed') {
        var av = a.avgSpeed;
        var bv = b.avgSpeed;
        if (av === null && bv === null) return b.total - a.total;
        if (av === null) return 1;
        if (bv === null) return -1;
        if (av !== bv) return (av - bv) * dir;
        return b.total - a.total;
      }
      var cmp = isStr
        ? compareText(a[key], b[key])
        : (Number(a[key]) || 0) - (Number(b[key]) || 0);
      if (cmp !== 0) return cmp * dir;
      return b.total - a.total;
    });

    state.filteredRows = filtered;
    var totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
    if (state.page > totalPages) state.page = totalPages;
    if (state.page < 1) state.page = 1;

    renderTableUI();
  }

  function numCell(n, extraCls) {
    var escapeHtml = App.escapeHtml;
    var p = App.dualParts(n);
    return '<td class="col-num' + (extraCls ? ' ' + extraCls : '') + '" title="' + escapeHtml(p.full) + '">' +
      '<div class="dual-num"><span class="dual-main">' + escapeHtml(p.compact) + '</span>' +
      (p.same ? '' : '<span class="dual-sub">' + escapeHtml(p.full) + '</span>') +
      '</div></td>';
  }

  function modelChipHtml(name, modelIdx) {
    var escapeHtml = App.escapeHtml;
    var color = modelIdx >= 0 ? (App.state.modelColorMap[modelIdx] || '') : '';
    return '<span class="model-chip" title="' + escapeHtml(name) + '">' +
      (color ? '<span class="model-dot" style="background:' + escapeHtml(color) + '"></span>' : '') +
      '<span class="model-chip-text">' + escapeHtml(name) + '</span></span>';
  }

  function renderTableUI() {
    var dom = App.dom;
    // 重新渲染前记录键盘焦点（分页按钮 / 表格行），渲染后恢复，避免焦点掉到 <body>
    var activeEl = document.activeElement;
    var pagFocusRole = activeEl && dom.paginationControls.contains(activeEl) ? activeEl.getAttribute('data-role') : null;
    var focusedRowConv = activeEl && activeEl.parentNode === dom.convTableBody ? activeEl.getAttribute('data-conv-idx') : null;
    var focusedRowId = activeEl && activeEl.parentNode === dom.convTableBody ? activeEl.getAttribute('data-conv-id') : null;

    renderTableBody();

    if (pagFocusRole) {
      restorePaginationFocus(pagFocusRole);
    } else if (focusedRowId) {
      var rowById = dom.convTableBody.querySelector('tr[data-conv-id="' + cssEscape(focusedRowId) + '"]');
      if (rowById) rowById.focus();
    } else if (focusedRowConv !== null) {
      var row = dom.convTableBody.querySelector('tr[data-conv-idx="' + cssEscape(focusedRowConv) + '"]');
      if (row) row.focus();
    }
  }

  function renderTableBody() {
    var state = App.state;
    var dom = App.dom;
    var PAGE_SIZE = state.pageSize || App.PAGE_SIZE || 10;
    var escapeHtml = App.escapeHtml;
    var fmtFull = App.fmtFull;
    var fmtSpeed = App.fmtSpeed;
    var formatEpochLocal = App.formatEpochLocal;

    if (dom.pageSizeSelect && String(dom.pageSizeSelect.value) !== String(PAGE_SIZE)) {
      dom.pageSizeSelect.value = String(PAGE_SIZE);
    }

    var isServer = state.dataMode === 'server';
    var srvPage = isServer ? state.serverConvPage : null;
    var pageRows;
    var total;
    var startIdx;
    var endIdx;
    var totalPages;

    if (isServer) {
      pageRows = srvPage ? srvPage.items : [];
      total = srvPage ? srvPage.total : 0;
      var pageSize = srvPage ? srvPage.page_size : PAGE_SIZE;
      startIdx = (state.page - 1) * pageSize;
      endIdx = Math.min(startIdx + pageRows.length, total);
      totalPages = srvPage ? srvPage.total_pages : 1;
    } else {
      var allRows = state.filteredRows || [];
      total = allRows.length;
      startIdx = (state.page - 1) * PAGE_SIZE;
      endIdx = Math.min(startIdx + PAGE_SIZE, total);
      pageRows = allRows.slice(startIdx, endIdx);
      totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    }

    if (typeof App.syncTableTabMeta === 'function') App.syncTableTabMeta();

    for (var h = 0; h < dom.sortHeaders.length; h++) {
      var th = dom.sortHeaders[h];
      var col = th.getAttribute('data-sort');
      var active = col === state.sortKey;
      th.classList.remove('active-sort', 'asc', 'desc');
      if (active) th.classList.add('active-sort', state.sortDir);
      th.setAttribute('aria-sort', active ? (state.sortDir === 'asc' ? 'ascending' : 'descending') : 'none');
    }

    if (total === 0 || pageRows.length === 0) {
      dom.convTableBody.innerHTML = '';
      dom.tableEmptyMsg.hidden = false;
      dom.paginationInfo.textContent = '第 0 - 0 条，共 0 条';
      dom.paginationControls.innerHTML = '';
      return;
    }

    dom.tableEmptyMsg.hidden = true;
    var activeRoot = state.drawer && typeof state.drawer.rootIdx === 'number' ? state.drawer.rootIdx : -1;
    var activeRootId = state.drawer && state.drawer.rootId ? state.drawer.rootId : '';

    var htmlParts = new Array(pageRows.length);
    for (var i = 0; i < pageRows.length; i++) {
      var r = pageRows[i];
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
      var speedTitle = r.avgSpeed !== null
        ? (speedStr + '（有效样本 ' + fmtFull(r.speedSamples) + ' 条）')
        : '无有效速度样本';
      var isRowActive = isServer
        ? (Boolean(activeRootId) && r.id === activeRootId)
        : (r.convIdx === activeRoot);

      htmlParts[i] =
        '<tr data-conv-idx="' + r.convIdx + '" data-conv-id="' + escapeHtml(r.id) + '"' + (isRowActive ? ' class="row-active"' : '') + ' tabindex="0">' +
          '<td><div class="cell-title-wrap">' + lead +
            '<span class="cell-title-text" title="' + safeTitle + '">' + safeTitle + '</span>' + trail +
          '</div></td>' +
          '<td class="cell-ws" title="' + escapeHtml(r.workspace_path || r.workspace) + '">' + escapeHtml(r.workspace) + '</td>' +
          '<td class="cell-model">' + modelChipHtml(r.mainModel, r.mainModelIdx) + '</td>' +
          numCell(r.requests) +
          numCell(r.input) +
          numCell(r.cache_read) +
          numCell(r.output) +
          numCell(r.total, 'cell-total') +
          '<td class="col-num cell-speed" title="' + escapeHtml(speedTitle) + '">' + escapeHtml(speedStr) + '</td>' +
          '<td class="cell-time" title="' + escapeHtml(formatEpochLocal(r.last_ts, true)) + '">' + escapeHtml(formatEpochLocal(r.last_ts, false)) + '</td>' +
        '</tr>';
    }

    dom.convTableBody.innerHTML = htmlParts.join('');
    dom.paginationInfo.textContent = '第 ' + fmtFull(startIdx + 1) + ' - ' + fmtFull(endIdx) + ' 条，共 ' + fmtFull(total) + ' 条';
    renderPaginationControls(totalPages);
  }

  function renderPaginationControls(totalPages) {
    var cur = App.state.page;
    var container = App.dom.paginationControls;
    container.innerHTML = '';
    if (totalPages <= 1) return;

    function addBtn(label, page, disabled, active, role) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'page-btn' + (active ? ' active' : '');
      btn.textContent = label;
      btn.disabled = !!disabled;
      btn.setAttribute('data-role', role);
      if (active) btn.setAttribute('aria-current', 'page');
      if (!disabled && page !== null) btn.setAttribute('data-page', String(page));
      if (role === 'page') btn.setAttribute('aria-label', '第 ' + label + ' 页');
      container.appendChild(btn);
    }

    function addEllipsis() {
      var sp = document.createElement('span');
      sp.className = 'page-ellipsis';
      sp.textContent = '…';
      container.appendChild(sp);
    }

    addBtn('上一页', cur - 1, cur <= 1, false, 'prev');

    var pages = [];
    if (totalPages <= 7) {
      for (var i = 1; i <= totalPages; i++) pages.push(i);
    } else {
      pages.push(1);
      var left = Math.max(2, cur - 1);
      var right = Math.min(totalPages - 1, cur + 1);
      if (cur <= 3) right = 4;
      if (cur >= totalPages - 2) left = totalPages - 3;
      if (left > 2) pages.push('...');
      for (var p = left; p <= right; p++) pages.push(p);
      if (right < totalPages - 1) pages.push('...');
      pages.push(totalPages);
    }

    for (var j = 0; j < pages.length; j++) {
      if (pages[j] === '...') {
        addEllipsis();
      } else {
        addBtn(String(pages[j]), pages[j], false, pages[j] === cur, 'page');
      }
    }

    addBtn('下一页', cur + 1, cur >= totalPages, false, 'next');
  }

  // 分页重建 DOM 后仅在无模态层且焦点仍在分页区/已落空到 body 时恢复焦点，避免抢走搜索框或抽屉焦点
  function restorePaginationFocus(role) {
    var state = App.state;
    if (state.drawer || state.pricingModalOpen || state.syncGuideOpen) return;
    var controls = App.dom.paginationControls;
    if (!controls) return;
    if (typeof document !== 'undefined' && document.activeElement) {
      var activeEl = document.activeElement;
      var safeFocus = activeEl === document.body ||
        activeEl === document.documentElement ||
        (typeof controls.contains === 'function' && controls.contains(activeEl));
      if (!safeFocus) return;
    }
    var target = null;
    if (role === 'prev' || role === 'next') {
      target = controls.querySelector('.page-btn[data-role="' + role + '"]:not(:disabled)');
    }
    if (!target) target = controls.querySelector('.page-btn.active');
    if (target) target.focus();
  }

  App.STRING_SORT_KEYS = STRING_SORT_KEYS;
  App.cssEscape = cssEscape;
  App.normalizeServerConvRow = normalizeServerConvRow;
  App.setConvTableLoading = setConvTableLoading;
  App.refreshServerConversations = refreshServerConversations;
  App.applyTableFilterSortAndRender = applyTableFilterSortAndRender;
  App.numCell = numCell;
  App.modelChipHtml = modelChipHtml;
  App.renderTableUI = renderTableUI;
  App.renderTableBody = renderTableBody;
  App.renderPaginationControls = renderPaginationControls;
  App.restorePaginationFocus = restorePaginationFocus;
})(typeof window !== 'undefined' ? window : globalThis);
