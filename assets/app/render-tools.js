/* Antigravity Token Dashboard - Tool Summary Table, Drawer Tools & CSV Export */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function fmtToolDuration(sec) {
    if (sec === null || sec === undefined || !isFinite(sec)) return '—';
    if (sec <= 0) return '0 s';
    if (sec < 0.01) return '<0.01 s';
    if (sec < 10) return sec.toFixed(2) + ' s';
    return App.fmtDuration(sec);
  }

  function successRateClass(rate) {
    if (rate === null || rate === undefined || !isFinite(rate)) return 'is-muted';
    if (rate >= 98) return 'is-high';
    if (rate >= 90) return 'is-mid';
    return 'is-low';
  }

  function applyToolTableFilterSortAndRender() {
    var state = App.state;
    if (!state.agg) return;
    var tools = state.agg.tools || App.createEmptyToolsSummary();
    var allRows = tools.items ? tools.items.slice() : [];
    var q = (state.toolTableSearch || '').trim().toLowerCase();
    var filtered = q
      ? allRows.filter(function (r) { return r.searchName.indexOf(q) !== -1; })
      : allRows;

    var key = state.toolSortKey || 'calls';
    var dir = state.toolSortDir === 'asc' ? 1 : -1;
    filtered.sort(function (a, b) {
      if (key === 'name' || key === 'categoryLabel') {
        var c = App.compareText(a[key], b[key]);
        return c !== 0 ? c * dir : (b.calls - a.calls);
      }
      if (key === 'successRate' || key === 'avgDurSec') {
        var av = a[key];
        var bv = b[key];
        if (av === null && bv === null) return b.calls - a.calls;
        if (av === null) return 1;
        if (bv === null) return -1;
        if (av !== bv) return (av - bv) * dir;
        return b.calls - a.calls;
      }
      var diff = (Number(a[key]) || 0) - (Number(b[key]) || 0);
      if (diff !== 0) return diff * dir;
      return b.calls - a.calls;
    });

    state.filteredToolRows = filtered;
    renderToolTableUI();
  }

  function renderToolTableUI() {
    var dom = App.dom;
    var state = App.state;
    if (!dom.toolTableBody || !state.agg) return;
    if (typeof App.syncTableTabMeta === 'function') App.syncTableTabMeta();

    if (dom.toolSortHeaders) {
      for (var h = 0; h < dom.toolSortHeaders.length; h++) {
        var th = dom.toolSortHeaders[h];
        var col = th.getAttribute('data-tool-sort');
        var active = col === state.toolSortKey;
        th.classList.remove('active-sort', 'asc', 'desc');
        if (active) th.classList.add('active-sort', state.toolSortDir);
        th.setAttribute('aria-sort', active ? (state.toolSortDir === 'asc' ? 'ascending' : 'descending') : 'none');
      }
    }

    var rows = state.filteredToolRows || [];
    var escapeHtml = App.escapeHtml;
    var fmtFull = App.fmtFull;
    var dualParts = App.dualParts;
    var numCell = App.numCell;

    if (!rows.length) {
      dom.toolTableBody.innerHTML = '';
      if (dom.toolTableEmptyMsg) dom.toolTableEmptyMsg.hidden = false;
      if (dom.toolTableFootInfo) dom.toolTableFootInfo.textContent = '共 0 种活跃工具';
      return;
    }

    if (dom.toolTableEmptyMsg) dom.toolTableEmptyMsg.hidden = true;
    var htmlParts = new Array(rows.length);
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var color = App.getToolCategory(r.key).color;
      var callsDual = dualParts(r.calls);
      var callsCell = '<td class="col-num" title="' + escapeHtml(callsDual.full + ' 次调用（占比 ' + r.callShare.toFixed(1) + '%）') + '">' +
        '<div class="dual-num"><span class="dual-main">' + escapeHtml(callsDual.compact) + '</span>' +
        '<span class="dual-sub">' + r.callShare.toFixed(1) + '%</span></div></td>';

      var srCell;
      if (r.successRate === null) {
        srCell = '<td class="col-num"><span style="color:var(--muted)">—</span></td>';
      } else {
        var srCls = successRateClass(r.successRate);
        var srStr = r.successRate.toFixed(1) + '%';
        var srTip = '成功 ' + fmtFull(r.okCalls) + ' · 失败 ' + fmtFull(r.errorCalls) + ' · 取消 ' + fmtFull(r.cancelledCalls);
        srCell = '<td class="col-num" title="' + escapeHtml(srTip) + '">' +
          '<div class="rate-cell"><span class="rate-val">' + escapeHtml(srStr) + '</span>' +
          '<span class="rate-bar" aria-hidden="true"><span class="rate-bar-fill ' + srCls + '" style="width:' + Math.min(100, Math.max(0, r.successRate)).toFixed(1) + '%"></span></span>' +
          '</div></td>';
      }

      var durCell = '<td class="col-num" title="' + escapeHtml('累计耗时 ' + fmtToolDuration(r.totalDurSec) + '（占 ' + r.durShare.toFixed(1) + '%），平均单次 ' + fmtToolDuration(r.avgDurSec)) + '">' +
        '<div class="dual-num"><span class="dual-main">' + escapeHtml(fmtToolDuration(r.totalDurSec)) + '</span>' +
        '<span class="dual-sub">均 ' + escapeHtml(fmtToolDuration(r.avgDurSec)) + '</span></div></td>';

      var tokDual = dualParts(r.totalTokens);
      var tokCell = '<td class="col-num cell-total" title="' + escapeHtml(tokDual.full + ' Token（占工具 Token ' + r.tokenShare.toFixed(1) + '%）') + '">' +
        '<div class="dual-num"><span class="dual-main">' + escapeHtml(tokDual.compact) + '</span>' +
        '<span class="dual-sub">' + r.tokenShare.toFixed(1) + '%</span></div></td>';

      htmlParts[i] =
        '<tr>' +
          '<td><span class="model-summary-name"><span class="model-dot" style="background:' + escapeHtml(color) + '"></span>' +
            '<span class="model-summary-name-text" title="' + escapeHtml(r.name) + '">' + escapeHtml(r.name) + '</span>' +
            '<span class="tool-cat-tag">' + escapeHtml(r.categoryLabel) + '</span></span></td>' +
          callsCell +
          srCell +
          durCell +
          tokCell +
          numCell(r.input) +
          numCell(r.cacheRead) +
          numCell(r.output) +
        '</tr>';
    }
    dom.toolTableBody.innerHTML = htmlParts.join('');
    if (dom.toolTableFootInfo) {
      dom.toolTableFootInfo.textContent = '共 ' + fmtFull(rows.length) + ' 种活跃工具 · Token 按触发轮次均摊归因（叠加浏览器子代理独立计费）';
    }
  }

  function renderDrawerToolsSection(tools, hasSubs) {
    var dom = App.dom;
    var state = App.state;
    if (!dom.drawerToolSection || !dom.drawerToolBreakdown) return;

    var escapeHtml = App.escapeHtml;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var metricMode = (state.drawerToolMetric === 'tokens' || state.drawerToolMetric === 'dur') ? state.drawerToolMetric : 'calls';

    if (dom.drawerToolMetricButtons) {
      for (var i = 0; i < dom.drawerToolMetricButtons.length; i++) {
        var btn = dom.drawerToolMetricButtons[i];
        var on = btn.getAttribute('data-drawer-tool-metric') === metricMode;
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      }
    }

    if (!tools || !(tools.totalCalls > 0) || !tools.items || !tools.items.length) {
      dom.drawerToolSection.hidden = false;
      if (dom.drawerToolSub) dom.drawerToolSub.textContent = hasSubs ? '含子代理' : '';
      if (dom.drawerToolSummary) { dom.drawerToolSummary.hidden = true; dom.drawerToolSummary.innerHTML = ''; }
      dom.drawerToolBreakdown.innerHTML = '<div class="drawer-empty">当前筛选条件下暂无工具调用记录</div>';
      return;
    }

    dom.drawerToolSection.hidden = false;
    var subText = fmtFull(tools.activeTools) + ' 种 · ' + fmtFull(tools.totalCalls) + ' 次';
    if (hasSubs && tools.subCalls > 0) {
      subText += '（主 ' + fmtFull(tools.mainCalls) + ' · 子代理 ' + fmtFull(tools.subCalls) + '）';
    }
    if (dom.drawerToolSub) dom.drawerToolSub.textContent = subText;

    if (dom.drawerToolSummary) {
      var srText = tools.successRate !== null ? tools.successRate.toFixed(1) + '%' : '—';
      var srCls = successRateClass(tools.successRate);
      dom.drawerToolSummary.hidden = false;
      dom.drawerToolSummary.innerHTML =
        '<div class="drawer-tool-stat"><span class="drawer-tool-k">调用次数</span><strong class="drawer-tool-v tabular-nums">' + fmtFull(tools.totalCalls) + '</strong></div>' +
        '<div class="drawer-tool-stat"><span class="drawer-tool-k">成功率</span><strong class="drawer-tool-v tabular-nums tools-rate-val ' + srCls + '">' + escapeHtml(srText) + '</strong></div>' +
        '<div class="drawer-tool-stat"><span class="drawer-tool-k">累计耗时</span><strong class="drawer-tool-v tabular-nums">' + escapeHtml(fmtToolDuration(tools.totalDurSec)) + '</strong></div>' +
        '<div class="drawer-tool-stat"><span class="drawer-tool-k">Token 用量</span><strong class="drawer-tool-v tabular-nums" title="' + escapeHtml(fmtFull(tools.totalTokens)) + '">' + escapeHtml(fmtCompact(tools.totalTokens)) + '</strong></div>';
    }

    var sorted = App.sortToolItemsByMetric(tools.items, metricMode);
    var html = '';
    for (var j = 0; j < sorted.length; j++) {
      var it = sorted[j];
      var color = App.getToolCategory(it.key).color;
      var share = App.getToolMetricShare(it, metricMode);
      var mainVal = metricMode === 'tokens'
        ? fmtCompact(it.totalTokens)
        : metricMode === 'dur'
          ? fmtToolDuration(it.totalDurSec)
          : fmtFull(it.calls) + ' 次';
      var srStr = it.successRate !== null ? it.successRate.toFixed(1) + '%' : '—';
      var srCls2 = successRateClass(it.successRate);
      var errTxt = (it.errorCalls > 0 || it.cancelledCalls > 0)
        ? (' · 失败 ' + fmtFull(it.errorCalls) + (it.cancelledCalls > 0 ? (' / 取消 ' + fmtFull(it.cancelledCalls)) : ''))
        : '';
      var subLine = fmtFull(it.calls) + ' 次 (' + it.callShare.toFixed(1) + '%) · Token ' + fmtCompact(it.totalTokens) +
        ' · 耗时 ' + fmtToolDuration(it.totalDurSec) + ' (均 ' + fmtToolDuration(it.avgDurSec) + ')' + errTxt;

      html +=
        '<div class="drawer-model-row drawer-tool-row">' +
          '<div class="drawer-model-top">' +
            '<span class="drawer-model-name" title="' + escapeHtml(it.name + ' · ' + it.categoryLabel) + '">' +
              '<span class="model-dot" style="background:' + escapeHtml(color) + '"></span>' +
              '<span class="drawer-model-name-text">' + escapeHtml(it.name) + '</span>' +
              '<span class="tool-cat-tag">' + escapeHtml(it.categoryLabel) + '</span>' +
            '</span>' +
            '<span class="drawer-model-val">' +
              '<span>' + escapeHtml(mainVal) + '<span class="share">' + share.toFixed(1) + '%</span></span>' +
            '</span>' +
          '</div>' +
          '<div class="drawer-model-bar-bg"><div class="drawer-model-bar-fill" style="width:' + Math.min(100, Math.max(0, share)).toFixed(2) + '%;background:' + escapeHtml(color) + '"></div></div>' +
          '<div class="drawer-tool-sub-row">' +
            '<span class="drawer-model-sub" title="' + escapeHtml(subLine) + '">' + escapeHtml(subLine) + '</span>' +
            '<span class="tool-sr-pill ' + srCls2 + '">' + escapeHtml(srStr) + '</span>' +
          '</div>' +
        '</div>';
    }
    dom.drawerToolBreakdown.innerHTML = html;
  }

  function exportToolSummaryCsv() {
    var rows = App.state.filteredToolRows;
    if (!rows || !rows.length) {
      App.showToast('当前没有可导出的工具记录', true);
      return;
    }
    var csvCell = App.csvCell;
    var header = [
      '工具名称', '功能分类', '调用次数', '调用占比', '成功次数', '失败次数', '取消次数', '成功率',
      '累计耗时 (s)', '耗时占比', '平均耗时 (s)', 'Token 用量', 'Token占比', '输入Token', '缓存读取Token', '输出Token'
    ];
    var lines = [header.map(csvCell).join(',')];
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      lines.push([
        r.name,
        r.categoryLabel,
        r.calls,
        r.callShare.toFixed(1) + '%',
        r.okCalls,
        r.errorCalls,
        r.cancelledCalls,
        r.successRate !== null ? r.successRate.toFixed(1) + '%' : '—',
        r.totalDurSec.toFixed(2),
        r.durShare.toFixed(1) + '%',
        r.avgDurSec !== null ? r.avgDurSec.toFixed(2) : '—',
        r.totalTokens,
        r.tokenShare.toFixed(1) + '%',
        r.input,
        r.cacheRead,
        r.output
      ].map(csvCell).join(','));
    }
    App.downloadCsvLines(lines, 'antigravity-tools', '已导出 ' + App.fmtFull(rows.length) + ' 种工具汇总');
  }

  App.fmtToolDuration = fmtToolDuration;
  App.toolSuccessRateClass = successRateClass;
  App.applyToolTableFilterSortAndRender = applyToolTableFilterSortAndRender;
  App.renderToolTableUI = renderToolTableUI;
  App.renderDrawerToolsSection = renderDrawerToolsSection;
  App.exportToolSummaryCsv = exportToolSummaryCsv;
})(typeof window !== 'undefined' ? window : globalThis);
