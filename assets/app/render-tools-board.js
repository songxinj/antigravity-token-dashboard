/* Antigravity Token Dashboard - Tools Leaderboard (clean aligned rows + neutral 4-cell expandable detail) */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var BOARD_LIMIT = 10;
  var METRIC_COLS = [
    { key: 'calls', label: '调用次数' },
    { key: 'tokens', label: 'Token 用量' },
    { key: 'dur', label: '累计耗时' }
  ];
  var METRIC_LABELS = { calls: '调用次数', tokens: 'Token 用量', dur: '累计耗时' };
  var CHEVRON = '<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 4l4 4-4 4"/></svg>';

  function esc(v) {
    return App.escapeHtml(String(v));
  }

  function categoryLabel(key) {
    var defs = App.TOOL_CATEGORY_DEFS || [];
    for (var i = 0; i < defs.length; i++) {
      if (defs[i].key === key) return defs[i].label;
    }
    return '';
  }

  function headHtml(metric) {
    var cols = '';
    for (var i = 0; i < METRIC_COLS.length; i++) {
      var c = METRIC_COLS[i];
      var on = c.key === metric;
      cols += '<button type="button" class="tc-num tools-sort' + (on ? ' is-active' : '') + '" data-tools-metric="' + c.key +
        '" aria-pressed="' + on + '" title="按' + c.label + '排序">' + c.label + '<i class="tools-sort-ind" aria-hidden="true"></i></button>';
    }
    return '<div class="tools-thead">' +
      '<span class="tc-rank">#</span><span class="tc-name">工具</span>' + cols +
      '<span class="tc-num">成功率</span><span class="tc-caret"></span>' +
    '</div>';
  }

  function numCellHtml(main, sub, title, isActive) {
    return '<span class="tc-num' + (isActive ? ' is-active' : '') + '" title="' + esc(title) + '">' +
      '<b>' + esc(main) + '</b><small>' + esc(sub) + '</small></span>';
  }

  function rateCellHtml(it) {
    var fmtFull = App.fmtFull;
    if (it.successRate === null) return '<span class="tc-num tools-rate is-muted"><b>—</b><small></small></span>';
    var errN = it.errorCalls + it.cancelledCalls;
    var othN = it.otherCalls || 0;
    var subText = '全部成功';
    if (errN > 0) subText = '异常 ' + fmtFull(errN);
    else if (othN > 0) subText = '其他 ' + fmtFull(othN);
    else if (it.okCalls < it.calls) subText = '异常 ' + fmtFull(it.calls - it.okCalls);
    var tip = '成功 ' + fmtFull(it.okCalls) + ' · 失败 ' + fmtFull(it.errorCalls) + ' · 取消 ' + fmtFull(it.cancelledCalls) +
      (othN > 0 ? ' · 其他 ' + fmtFull(othN) : '');
    return '<span class="tc-num tools-rate ' + App.toolSuccessRateClass(it.successRate) + '" title="' + esc(tip) + '">' +
      '<b>' + it.successRate.toFixed(1) + '%</b><small>' + subText + '</small></span>';
  }

  function detailCellHtml(label, value, sub, title) {
    var tip = title ? (' title="' + esc(title) + '"') : '';
    return '<div class="tools-dcell"' + tip + '>' +
      '<div class="tools-dcell-k">' + esc(label) + '</div>' +
      '<div class="tools-dcell-v tabular-nums">' + esc(value) + '</div>' +
      '<div class="tools-dcell-sub tabular-nums">' + esc(sub) + '</div>' +
    '</div>';
  }

  function detailInnerHtml(it) {
    var fmtFull = App.fmtFull;
    var fmtCompact = App.fmtCompact;
    var totTok = it.totalTokens || 0;
    var totCalls = it.calls || 0;
    var pctStr = function (v, base) { return base > 0 ? ((v / base) * 100).toFixed(1) + '%' : '0.0%'; };

    var inPlusCache = (it.input || 0) + (it.cacheRead || 0);
    var cacheHit = inPlusCache > 0 ? (' · 命中率 ' + ((it.cacheRead / inPlusCache) * 100).toFixed(1) + '%') : '';
    var perCall = totCalls > 0 ? fmtCompact(Math.round(totTok / totCalls)) : '—';

    var statusParts = ['成功 ' + fmtFull(it.okCalls)];
    if (it.errorCalls > 0) statusParts.push('失败 ' + fmtFull(it.errorCalls));
    if (it.cancelledCalls > 0) statusParts.push('取消 ' + fmtFull(it.cancelledCalls));
    if (it.otherCalls > 0) statusParts.push('其他 ' + fmtFull(it.otherCalls));
    var statusMain = statusParts.join(' · ');
    var statusSub = '耗时占全部工具 ' + it.durShare.toFixed(1) + '%';

    return detailCellHtml('输入 Token', fmtCompact(it.input), '占 ' + pctStr(it.input, totTok) + ' · 均 ' + perCall + ' / 次', fmtFull(it.input) + ' Token') +
      detailCellHtml('缓存读取', fmtCompact(it.cacheRead), '占 ' + pctStr(it.cacheRead, totTok) + cacheHit, fmtFull(it.cacheRead) + ' Token') +
      detailCellHtml('输出 Token', fmtCompact(it.output), '占 ' + pctStr(it.output, totTok), fmtFull(it.output) + ' Token') +
      detailCellHtml('执行状态与耗时', statusMain, statusSub, statusMain + '（' + statusSub + '）');
  }

  function detailHtml(it) {
    return '<div class="tools-detail" role="region" aria-label="' + esc(it.name + ' 明细') + '">' +
      detailInnerHtml(it) +
    '</div>';
  }

  function rowHtml(it, idx, ctx) {
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var dur = App.fmtToolDuration;
    var color = App.getToolCategory(it.key).color;
    var val = App.getToolMetricValue(it, ctx.metric);
    var fillPct = ctx.maxVal > 0 ? Math.max(val > 0 ? 1.2 : 0, (val / ctx.maxVal) * 100) : 0;
    var open = ctx.openKey === it.key;
    var tag = ctx.showTag ? '<span class="tool-cat-tag">' + esc(it.categoryLabel) + '</span>' : '';
    var iconHtml = typeof App.getToolCategoryIconSvg === 'function'
      ? App.getToolCategoryIconSvg(it.categoryKey, 'tools-row-icon')
      : '';

    return '<div class="tools-item' + (open ? ' is-open' : '') + '">' +
      '<div class="tools-tr" role="button" tabindex="0" aria-expanded="' + open +
        '" data-tool-key="' + esc(it.key) + '" style="--c:' + esc(color) + '">' +
        '<span class="tc-rank tabular-nums">' + (idx + 1) + '</span>' +
        '<span class="tc-name">' +
          '<span class="tools-name-row">' +
            iconHtml +
            '<span class="tools-name" title="' + esc(it.name) + '">' + esc(it.name) + '</span>' + tag +
          '</span>' +
          '<span class="tools-track" aria-hidden="true"><span class="tools-track-fill" style="width:' + fillPct.toFixed(2) + '%"></span></span>' +
        '</span>' +
        numCellHtml(fmtCompact(it.calls), it.callShare.toFixed(1) + '%', fmtFull(it.calls) + ' 次调用（占 ' + it.callShare.toFixed(1) + '%）', ctx.metric === 'calls') +
        numCellHtml(fmtCompact(it.totalTokens), it.tokenShare.toFixed(1) + '%', fmtFull(it.totalTokens) + ' Token（占 ' + it.tokenShare.toFixed(1) + '%）', ctx.metric === 'tokens') +
        numCellHtml(dur(it.totalDurSec), '均 ' + dur(it.avgDurSec), '累计 ' + dur(it.totalDurSec) + '（占 ' + it.durShare.toFixed(1) + '%）', ctx.metric === 'dur') +
        rateCellHtml(it) +
        '<span class="tc-caret">' + CHEVRON + '</span>' +
      '</div>' +
      (open ? detailHtml(it) : '') +
    '</div>';
  }

  function syncBoardHead(listLen, visibleLen, metric) {
    var dom = App.dom;
    var cat = App.state.toolsCategory;
    if (dom.toolsBoardTitle) dom.toolsBoardTitle.textContent = cat ? (categoryLabel(cat) + ' · 工具排行榜') : '工具排行榜';
    if (dom.toolsBoardSub) {
      var mLabel = METRIC_LABELS[metric];
      var prefix = /^[A-Za-z]/.test(mLabel) ? '按 ' : '按';
      dom.toolsBoardSub.textContent = listLen > 0
        ? (prefix + mLabel + '排序 · 显示 ' + visibleLen + ' / ' + listLen + ' 种 · 点击行查看明细')
        : '当前筛选范围内暂无工具调用记录';
    }
  }

  function syncBoardFoot(listLen) {
    var dom = App.dom;
    if (!dom.toolsBoardFoot) return;
    var showAll = Boolean(App.state.toolsShowAll);
    dom.toolsBoardFoot.hidden = listLen <= BOARD_LIMIT;
    if (dom.toolsMoreBtn) {
      dom.toolsMoreBtn.setAttribute('aria-expanded', showAll ? 'true' : 'false');
      dom.toolsMoreBtn.classList.toggle('is-expanded', showAll);
    }
    if (dom.toolsMoreText) {
      dom.toolsMoreText.textContent = showAll ? '收起' : ('展开其余 ' + App.fmtFull(listLen - BOARD_LIMIT) + ' 种');
    }
  }

  function renderToolsBoard(tools, metric) {
    var dom = App.dom;
    var state = App.state;
    if (!dom.toolsBoard) return;
    var all = App.sortToolItemsByMetric(tools.items || [], metric);
    var cat = state.toolsCategory;
    var list = cat ? all.filter(function (it) { return it.categoryKey === cat; }) : all;
    var visible = state.toolsShowAll ? list : list.slice(0, BOARD_LIMIT);

    syncBoardHead(list.length, visible.length, metric);
    syncBoardFoot(list.length);
    if (!list.length) {
      dom.toolsBoard.innerHTML = '<div class="ws-empty">当前筛选范围内暂无工具调用记录</div>';
      return;
    }

    var openKey = state.toolsOpenKey;
    if (openKey && !visible.some(function (it) { return it.key === openKey; })) {
      openKey = state.toolsOpenKey = null;
    }
    var ctx = {
      metric: metric,
      maxVal: App.getToolMetricValue(list[0], metric) || 0,
      openKey: openKey,
      showTag: !cat
    };
    var parts = [headHtml(metric)];
    for (var i = 0; i < visible.length; i++) parts.push(rowHtml(visible[i], i, ctx));
    dom.toolsBoard.innerHTML = parts.join('');
  }

  function closeBoardItemEl(itemEl) {
    if (!itemEl) return;
    itemEl.classList.remove('is-open');
    var tr = itemEl.querySelector ? itemEl.querySelector('.tools-tr') : null;
    if (tr) tr.setAttribute('aria-expanded', 'false');
    var det = itemEl.querySelector ? itemEl.querySelector('.tools-detail') : null;
    if (det && det.parentNode) det.parentNode.removeChild(det);
  }

  function toggleToolsBoardDetail(boardEl, rowEl, item, open) {
    if (!boardEl || !rowEl || !rowEl.parentNode || !rowEl.parentNode.classList) return false;
    var itemEl = rowEl.parentNode;
    if (!itemEl.classList.contains('tools-item')) return false;
    var openItems = boardEl.querySelectorAll ? boardEl.querySelectorAll('.tools-item.is-open') : [];
    for (var i = 0; i < openItems.length; i++) {
      if (openItems[i] !== itemEl) closeBoardItemEl(openItems[i]);
    }
    if (!open) {
      closeBoardItemEl(itemEl);
      return true;
    }
    closeBoardItemEl(itemEl);
    if (!item) return false;
    itemEl.classList.add('is-open');
    rowEl.setAttribute('aria-expanded', 'true');
    if (typeof itemEl.insertAdjacentHTML === 'function') {
      itemEl.insertAdjacentHTML('beforeend', detailHtml(item));
    } else if (typeof document !== 'undefined' && typeof document.createElement === 'function') {
      var wrap = document.createElement('div');
      wrap.className = 'tools-detail';
      wrap.setAttribute('role', 'region');
      wrap.setAttribute('aria-label', item.name + ' 明细');
      wrap.innerHTML = detailInnerHtml(item);
      itemEl.appendChild(wrap);
    }
    return true;
  }

  App.TOOLS_BOARD_LIMIT = BOARD_LIMIT;
  App.TOOLS_METRIC_LABELS = METRIC_LABELS;
  App.getToolCategoryLabel = categoryLabel;
  App.renderToolsBoard = renderToolsBoard;
  App.toggleToolsBoardDetail = toggleToolsBoardDetail;
})(typeof window !== 'undefined' ? window : globalThis);
