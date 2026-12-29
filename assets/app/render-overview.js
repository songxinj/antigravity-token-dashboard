/* Antigravity Token Dashboard - Token Trend, Model Donut & Workspaces Card Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var wsEmptyBound = false;

  function getElById(id) {
    return (typeof document !== 'undefined' && typeof document.getElementById === 'function')
      ? document.getElementById(id)
      : null;
  }

  function bindWorkspaceEmptyInteractions() {
    if (wsEmptyBound) return;
    wsEmptyBound = true;
    var allBtn = getElById('workspaceEmptyAllTimeBtn');
    var scopeBtn = getElById('workspaceEmptyResetScopeBtn');
    if (allBtn) {
      allBtn.addEventListener('click', function () {
        if (typeof App.applyDatePreset === 'function') App.applyDatePreset('all');
      });
    }
    if (scopeBtn) {
      scopeBtn.addEventListener('click', function () {
        if (typeof App.resetScopeFilters === 'function') App.resetScopeFilters();
      });
    }
  }

  function syncWorkspaceEmptyState(state, isEmpty) {
    bindWorkspaceEmptyInteractions();
    var section = getElById('workspaceSection');
    var emptyEl = getElById('workspaceEmpty');
    if (section && section.classList) section.classList.toggle('is-empty', isEmpty);
    if (App.dom.chartWorkspaces) App.dom.chartWorkspaces.hidden = isEmpty;
    if (!emptyEl) return false;
    emptyEl.hidden = !isEmpty;
    if (!isEmpty) return true;

    var titleEl = getElById('workspaceEmptyTitle');
    var descEl = getElById('workspaceEmptyDesc');
    var dimsEl = getElById('workspaceEmptyDims');
    var actionsEl = getElById('workspaceEmptyActions');
    var allBtn = getElById('workspaceEmptyAllTimeBtn');
    var scopeBtn = getElById('workspaceEmptyResetScopeBtn');

    var noWsChecked = state.workspaces && state.workspaces.length > 0 && state.selectedWorkspaces && state.selectedWorkspaces.size === 0;
    if (titleEl) titleEl.textContent = noWsChecked ? '未勾选任何工作区' : '当前筛选范围内暂无工作区数据';
    if (descEl) {
      descEl.textContent = noWsChecked
        ? '顶部筛选器已取消勾选全部工作区，点击下方按钮可立即恢复全部工作区。'
        : '所选时间、模型或工作区下暂无会话记录，调整筛选范围或产生新会话后将自动按 Token 排序。';
    }
    var showAll = !noWsChecked && (typeof App.hasNarrowDateFilter === 'function'
      ? App.hasNarrowDateFilter()
      : Boolean(state && state.preset && state.preset !== 'all'));
    var showScope = noWsChecked || (typeof App.hasNarrowScopeFilter === 'function' && App.hasNarrowScopeFilter());
    var hasActions = showAll || showScope;
    if (allBtn) allBtn.hidden = !showAll;
    if (scopeBtn) scopeBtn.hidden = !showScope;
    if (actionsEl) actionsEl.hidden = !hasActions;
    if (dimsEl) dimsEl.hidden = hasActions;
    return true;
  }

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
      if (syncWorkspaceEmptyState(state, true)) {
        dom.chartWorkspaces.innerHTML = '';
      } else {
        dom.chartWorkspaces.innerHTML = '<div class="ws-empty">暂无工作区数据</div>';
      }
      return;
    }
    syncWorkspaceEmptyState(state, false);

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
    } else {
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
    syncTrendEmptyState(agg, trend);
  }

  function syncTrendEmptyState(agg, trend) {
    var dom = App.dom;
    var emptyEl = getElById('trendEmpty');
    var cardEl = getElById('trendCard');
    var isEmpty = !trend || !trend.labels.length || !(Number(agg && agg.totalTokens) > 0);
    if (cardEl && cardEl.classList) cardEl.classList.toggle('is-empty', isEmpty);
    if (dom.trendModeGroup) dom.trendModeGroup.hidden = isEmpty;
    if (dom.chartTrend && emptyEl) dom.chartTrend.hidden = isEmpty;
    if (!emptyEl) return;
    emptyEl.hidden = !isEmpty;
    if (!isEmpty || typeof App.syncEmptyActionButtons !== 'function') return;
    var showAll = typeof App.hasNarrowDateFilter === 'function' ? App.hasNarrowDateFilter() : false;
    var showScope = typeof App.hasNarrowScopeFilter === 'function' ? App.hasNarrowScopeFilter() : false;
    App.syncEmptyActionButtons(emptyEl, { 'all-time': showAll, 'reset-scope': showScope });
  }

  function syncModelsEmptyState(agg, donutItems) {
    var dom = App.dom;
    var state = App.state;
    var emptyEl = getElById('modelsEmpty');
    var cardEl = getElById('donutCard');
    var isEmpty = !donutItems || !donutItems.length || !(Number(agg && agg.totalTokens) > 0);
    if (cardEl && cardEl.classList) cardEl.classList.toggle('is-empty', isEmpty);
    if (dom.chartModels && emptyEl) dom.chartModels.hidden = isEmpty;
    if (!emptyEl) return;
    emptyEl.hidden = !isEmpty;
    if (!isEmpty) return;
    var noModelChecked = Boolean(state.sortedModels && state.sortedModels.length > 0 && state.selectedModels && state.selectedModels.size === 0);
    var titleEl = getElById('modelsEmptyTitle');
    var descEl = getElById('modelsEmptyDesc');
    if (titleEl) titleEl.textContent = noModelChecked ? '未勾选任何模型' : '暂无模型用量分布';
    if (descEl) {
      descEl.textContent = noModelChecked
        ? '顶部筛选器已取消勾选全部模型，点击下方按钮可立即恢复全部模型统计。'
        : '当前筛选范围内暂无模型调用，产生记录后将按模型拆分占比与费用。';
    }
    if (typeof App.syncEmptyActionButtons === 'function') {
      App.syncEmptyActionButtons(emptyEl, { 'reset-scope': noModelChecked });
    }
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
        clickable: !it.isOther && typeof it.key === 'number',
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
    syncModelsEmptyState(agg, donutItems);
  }

  function renderCharts(agg, widths, opts) {
    if (!window.Charts) return;
    var isOptsArg = Boolean(widths && typeof widths === 'object' && ('resizeOnly' in widths) && !('chartTrend' in widths));
    var w = (!isOptsArg && widths) ? widths : App.measureDashboardChartWidths();
    var resizeOnly = Boolean((opts && opts.resizeOnly) || (widths && widths.resizeOnly));
    renderTrendChart(agg, w.chartTrend);
    renderDonutChart(agg, w.chartModels);
    if (!resizeOnly) renderWorkspaceCard(agg);
    App.renderHeatmapCard(agg, w.chartHeatmap);
  }

  App.renderWorkspaceCard = renderWorkspaceCard;
  App.renderTrendChart = renderTrendChart;
  App.renderDonutChart = renderDonutChart;
  App.renderCharts = renderCharts;
})(typeof window !== 'undefined' ? window : globalThis);
