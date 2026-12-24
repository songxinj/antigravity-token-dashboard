/* Antigravity Token Dashboard - Token Trend, Model Donut & Workspaces Card Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function syncWorkspaceCardHead(dom, state, allItems, canExpand, expanded, allWsSelected, hasWsFilter) {
    if (dom.wsToggleAllBtn) {
      dom.wsToggleAllBtn.hidden = !canExpand;
      if (canExpand) {
        dom.wsToggleAllBtn.textContent = expanded ? '收起' : ('查看全部 (' + allItems.length + ')');
        dom.wsToggleAllBtn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
      }
    }
    var soloWs = state.selectedWorkspaces.size === 1 ? Array.from(state.selectedWorkspaces)[0] : null;
    if (soloWs !== null && !allWsSelected) {
      dom.workspacesSub.textContent = '已筛选：' + soloWs + ' · 再次点击恢复全部';
    } else if (hasWsFilter) {
      dom.workspacesSub.textContent = '已筛选 ' + state.selectedWorkspaces.size + ' 个工作区 · 点击可单独筛选';
    } else if (canExpand && !expanded) {
      dom.workspacesSub.textContent = '前 ' + App.WS_DEFAULT_LIMIT + ' / 共 ' + allItems.length + ' 个工作区 · 点击可筛选';
    } else if (allItems.length > 0) {
      dom.workspacesSub.textContent = '共 ' + allItems.length + ' 个工作区 · 点击可筛选';
    } else {
      dom.workspacesSub.textContent = '按总 Token 排名 · 点击可筛选';
    }
  }

  function buildWorkspaceTileHtml(it, idx, maxVal, isActive) {
    var escapeHtml = App.escapeHtml;
    var p = App.dualParts(it.value);
    var rawPct = maxVal > 0 ? (it.value / maxVal) * 100 : 0;
    var barW = rawPct >= 0.8 ? rawPct.toFixed(2) + '%' : '0%';
    var titleTip = it.path && it.path !== it.name ? (it.name + ' (' + it.path + ')') : it.name;
    return (
      '<button type="button" class="ws-tile' + (isActive ? ' is-active' : '') + '"' +
        ' aria-pressed="' + (isActive ? 'true' : 'false') + '"' +
        ' aria-label="' + escapeHtml('#' + (idx + 1) + ' ' + it.name + ' ' + p.compact + ' Token，占比 ' + it.share) + '"' +
        ' data-ws-idx="' + idx + '" data-ws-key="' + escapeHtml(it.key) + '">' +
        '<span class="ws-tile-top">' +
          '<span class="ws-rank tabular-nums">' + (idx + 1) + '</span>' +
          '<span class="ws-name" title="' + escapeHtml(titleTip) + '">' + escapeHtml(it.name) + '</span>' +
          '<span class="ws-val tabular-nums">' + escapeHtml(p.compact) + '</span>' +
        '</span>' +
        '<span class="ws-tile-meta">' +
          '<span class="ws-sub tabular-nums"><strong class="ws-share">' + escapeHtml(it.share) + '</strong> · ' + escapeHtml(it.sub) + '</span>' +
          (p.same ? '' : '<span class="ws-exact tabular-nums">' + escapeHtml(p.full) + '</span>') +
        '</span>' +
        '<span class="ws-bar" aria-hidden="true"><span class="ws-bar-fill" style="width:' + barW + '"></span></span>' +
      '</button>'
    );
  }

  function renderWorkspaceCard(agg) {
    var dom = App.dom;
    var state = App.state;
    if (!dom.chartWorkspaces) return;
    if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();

    var allItems = App.getWorkspaceItems(agg);
    var canExpand = allItems.length > App.WS_DEFAULT_LIMIT;
    var expanded = canExpand && state.wsExpanded;
    var visibleItems = expanded ? allItems : allItems.slice(0, App.WS_DEFAULT_LIMIT);
    var allWsSelected = state.selectedWorkspaces.size === state.workspaces.length;
    var hasWsFilter = !allWsSelected && state.selectedWorkspaces.size > 0;
    state.wsVisibleItems = visibleItems;

    syncWorkspaceCardHead(dom, state, allItems, canExpand, expanded, allWsSelected, hasWsFilter);
    if (!visibleItems.length) {
      dom.chartWorkspaces.innerHTML = '<div class="ws-empty">暂无工作区数据</div>';
      return;
    }

    var maxVal = visibleItems[0].value || 1;
    var cols = visibleItems.length === 1 ? 1 : visibleItems.length === 2 ? 2 : 3;
    var html = '<div class="ws-grid' + (hasWsFilter ? ' has-active' : '') + '" data-cols="' + cols + '">';
    for (var i = 0; i < visibleItems.length; i++) {
      html += buildWorkspaceTileHtml(visibleItems[i], i, maxVal, hasWsFilter && state.selectedWorkspaces.has(visibleItems[i].key));
    }
    dom.chartWorkspaces.innerHTML = html + '</div>';
  }

  function renderTrendChart(agg, width) {
    var dom = App.dom;
    var state = App.state;
    if (!window.Charts || !dom.chartTrend) return;
    var chartW = width || App.readWidth(dom.chartTrend) || undefined;
    var sem = App.getSemanticColors();
    var C = window.Charts;
    var trend = App.getTrendData(agg);
    var isCum = state.trendMode === 'cumulative';
    var isElapsedToday = Boolean(agg.intraday && agg.intraday.mode === 'today');

    if (dom.trendModeButtons) {
      for (var i = 0; i < dom.trendModeButtons.length; i++) {
        var btn = dom.trendModeButtons[i];
        var on = btn.getAttribute('data-trend-mode') === state.trendMode;
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      }
    }
    if (dom.trendLegend) dom.trendLegend.hidden = isCum || !trend.labels.length;
    dom.trendTitle.textContent = trend.title;
    dom.trendSub.textContent = isCum ? trend.cumSub : trend.sub;

    if (isCum) {
      C.line(dom.chartTrend, {
        labels: trend.labels, tooltipLabels: trend.tooltipLabels || undefined,
        series: trend.labels.length ? [{ name: '累计 Token', color: sem.accent, values: trend.cumTotal }] : [],
        format: C.fmt, unit: 'Token', height: App.TREND_CHART_HEIGHT,
        hideLegend: true, ensureLastTick: isElapsedToday, width: chartW
      });
      return;
    }
    C.stackedBar(dom.chartTrend, {
      labels: trend.labels, tooltipLabels: trend.tooltipLabels || undefined,
      series: trend.labels.length ? [
        { name: '输入', color: sem.input, values: trend.input },
        { name: '缓存读取', color: sem.cache, values: trend.cache },
        { name: '输出', color: sem.output, values: trend.output }
      ] : [],
      format: C.fmt, unit: 'Token', height: App.TREND_CHART_HEIGHT,
      hideLegend: true, showSparseLabels: true, showZeroTicks: true, ensureLastTick: isElapsedToday, width: chartW
    });
  }

  function renderDonutChart(agg, width) {
    var dom = App.dom;
    var state = App.state;
    if (!window.Charts || !dom.chartModels || !state.raw) return;
    var chartW = width || App.readWidth(dom.chartModels) || undefined;
    var sem = App.getSemanticColors();
    var C = window.Charts;
    var donut = App.getDonutBaseItems(agg);
    var palette = App.getActivePalette();
    var cost = agg.derived.cost || App.computeCostFromModelArrays(state.raw.models, agg.modelInput, agg.modelCache, agg.modelOutput);
    agg.derived.cost = cost;
    var cur = state.pricing.currency;
    var fmtMoney = App.fmtMoney;

    var donutItems = donut.items.map(function (it, idx) {
      var sliceCostUsd = 0;
      if (it.isOther && Array.isArray(it.otherKeys)) {
        for (var oi = 0; oi < it.otherKeys.length; oi++) sliceCostUsd += cost.perModel[it.otherKeys[oi]] || 0;
      } else if (typeof it.key === 'number') {
        sliceCostUsd = cost.perModel[it.key] || 0;
      }
      return {
        key: it.key, name: it.name, sub: it.sub || '',
        extraRows: [{ label: '预估费用', value: fmtMoney(sliceCostUsd, cur) }],
        value: it.value, color: it.isOther ? sem.other : (state.modelColorMap[it.key] || palette[idx % palette.length])
      };
    });

    var soloModel = state.selectedModels.size === 1 ? Array.from(state.selectedModels)[0] : null;
    dom.modelsSub.textContent = soloModel !== null
      ? '已筛选单一模型 · 再次点击恢复全部'
      : (donut.activeCount > 0 ? ('共 ' + donut.activeCount + ' 个活跃模型 · 点击扇区可单独筛选') : '各模型总 Token 分布');

    var totalDual = App.dualParts(agg.totalTokens);
    C.donut(dom.chartModels, {
      items: donutItems, centerLabel: '总 Token', centerValue: totalDual.compact,
      centerSubValue: totalDual.same ? '' : totalDual.full, format: C.fmt, unit: 'Token',
      metricLabel: 'Token 用量', height: App.TREND_CHART_HEIGHT, activeKey: soloModel,
      onItemClick: function (item) {
        if (item && typeof item.key === 'number' && typeof App.toggleSoloModel === 'function') App.toggleSoloModel(item.key);
      },
      width: chartW
    });
  }

  function renderCharts(agg, widths) {
    if (!window.Charts) return;
    var w = widths || App.measureDashboardChartWidths();
    renderTrendChart(agg, w.chartTrend);
    renderDonutChart(agg, w.chartModels);
    renderWorkspaceCard(agg);
    App.renderHeatmapCard(agg, w.chartHeatmap);
  }

  App.renderWorkspaceCard = renderWorkspaceCard;
  App.renderTrendChart = renderTrendChart;
  App.renderDonutChart = renderDonutChart;
  App.renderCharts = renderCharts;
})(typeof window !== 'undefined' ? window : globalThis);
