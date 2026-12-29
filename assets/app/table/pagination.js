/* Antigravity Token Dashboard - Table Cell Primitives, CSS Escape & Pagination Controls */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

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

  function appendPageButton(container, label, page, disabled, active, role) {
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

  function buildPaginationWindow(cur, totalPages) {
    var pages = [];
    if (totalPages <= 7) {
      for (var i = 1; i <= totalPages; i++) pages.push(i);
      return pages;
    }
    pages.push(1);
    var left = Math.max(2, cur - 1);
    var right = Math.min(totalPages - 1, cur + 1);
    if (cur <= 3) right = 4;
    if (cur >= totalPages - 2) left = totalPages - 3;
    if (left > 2) pages.push('...');
    for (var p = left; p <= right; p++) pages.push(p);
    if (right < totalPages - 1) pages.push('...');
    pages.push(totalPages);
    return pages;
  }

  function renderPaginationControls(totalPages) {
    var cur = App.state.page;
    var container = App.dom.paginationControls;
    container.innerHTML = '';
    if (totalPages <= 1) return;

    appendPageButton(container, '上一页', cur - 1, cur <= 1, false, 'prev');
    var pages = buildPaginationWindow(cur, totalPages);
    for (var j = 0; j < pages.length; j++) {
      if (pages[j] === '...') {
        var sp = document.createElement('span');
        sp.className = 'page-ellipsis';
        sp.textContent = '…';
        container.appendChild(sp);
      } else {
        appendPageButton(container, String(pages[j]), pages[j], false, pages[j] === cur, 'page');
      }
    }
    appendPageButton(container, '下一页', cur + 1, cur >= totalPages, false, 'next');
  }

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

  App.cssEscape = cssEscape;
  App.numCell = numCell;
  App.modelChipHtml = modelChipHtml;
  App.renderPaginationControls = renderPaginationControls;
  App.restorePaginationFocus = restorePaginationFocus;
  App.normalizePageSize = normalizePageSize;
  App.readSavedPageSize = readSavedPageSize;
})(typeof window !== 'undefined' ? window : globalThis);
