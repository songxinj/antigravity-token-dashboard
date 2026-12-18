/* Antigravity Token Dashboard - Token Trend, Model Donut, Workspaces & Heatmap DOM Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function renderWorkspaceCard(agg) {
    var dom = App.dom;
    var state = App.state;
    if (!dom.chartWorkspaces) return;
    if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
    var escapeHtml = App.escapeHtml;
    var dualParts = App.dualParts;
    var WS_DEFAULT_LIMIT = App.WS_DEFAULT_LIMIT;
    var allItems = App.getWorkspaceItems(agg);
    var canExpand = allItems.length > WS_DEFAULT_LIMIT;
    var expanded = canExpand && state.wsExpanded;
    var visibleItems = expanded ? allItems : allItems.slice(0, WS_DEFAULT_LIMIT);
    var allWsSelected = state.selectedWorkspaces.size === state.workspaces.length;
    var hasWsFilter = !allWsSelected && state.selectedWorkspaces.size > 0;
    var soloWs = state.selectedWorkspaces.size === 1 ? Array.from(state.selectedWorkspaces)[0] : null;
    state.wsVisibleItems = visibleItems;

    if (dom.wsToggleAllBtn) {
      dom.wsToggleAllBtn.hidden = !canExpand;
      if (canExpand) {
        dom.wsToggleAllBtn.textContent = expanded ? '收起' : ('查看全部 (' + allItems.length + ')');
        dom.wsToggleAllBtn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
      }
    }

    if (soloWs !== null && !allWsSelected) {
      dom.workspacesSub.textContent = '已筛选：' + soloWs + ' · 再次点击恢复全部';
    } else if (hasWsFilter) {
      dom.workspacesSub.textContent = '已筛选 ' + state.selectedWorkspaces.size + ' 个工作区 · 点击可单独筛选';
    } else if (canExpand && !expanded) {
      dom.workspacesSub.textContent = '前 ' + WS_DEFAULT_LIMIT + ' / 共 ' + allItems.length + ' 个工作区 · 点击可筛选';
    } else if (allItems.length > 0) {
      dom.workspacesSub.textContent = '共 ' + allItems.length + ' 个工作区 · 点击可筛选';
    } else {
      dom.workspacesSub.textContent = '按总 Token 排名 · 点击可筛选';
    }

    if (!visibleItems.length) {
      dom.chartWorkspaces.innerHTML = '<div class="ws-empty">暂无工作区数据</div>';
      return;
    }

    var maxVal = visibleItems[0].value || 1;
    var cols = visibleItems.length === 1 ? 1 : visibleItems.length === 2 ? 2 : 3;
    var html = '<div class="ws-grid' + (hasWsFilter ? ' has-active' : '') + '" data-cols="' + cols + '">';
    for (var i = 0; i < visibleItems.length; i++) {
      var it = visibleItems[i];
      var isActive = hasWsFilter && state.selectedWorkspaces.has(it.key);
      var p = dualParts(it.value);
      var rawPct = maxVal > 0 ? (it.value / maxVal) * 100 : 0;
      // 极小占比（<0.8%）不强画孤立小圆点，保持卡片简洁，由占比与精确数字传达
      var barW = rawPct >= 0.8 ? rawPct.toFixed(2) + '%' : '0%';
      var titleTip = it.path && it.path !== it.name ? (it.name + ' (' + it.path + ')') : it.name;
      html +=
        '<button type="button" class="ws-tile' + (isActive ? ' is-active' : '') + '"' +
          ' aria-pressed="' + (isActive ? 'true' : 'false') + '"' +
          ' aria-label="' + escapeHtml('#' + (i + 1) + ' ' + it.name + ' ' + p.compact + ' Token，占比 ' + it.share) + '"' +
          ' data-ws-idx="' + i + '" data-ws-key="' + escapeHtml(it.key) + '">' +
          '<span class="ws-tile-top">' +
            '<span class="ws-rank tabular-nums">' + (i + 1) + '</span>' +
            '<span class="ws-name" title="' + escapeHtml(titleTip) + '">' + escapeHtml(it.name) + '</span>' +
            '<span class="ws-val tabular-nums">' + escapeHtml(p.compact) + '</span>' +
          '</span>' +
          '<span class="ws-tile-meta">' +
            '<span class="ws-sub tabular-nums"><strong class="ws-share">' + escapeHtml(it.share) + '</strong> · ' + escapeHtml(it.sub) + '</span>' +
            (p.same ? '' : '<span class="ws-exact tabular-nums">' + escapeHtml(p.full) + '</span>') +
          '</span>' +
          '<span class="ws-bar" aria-hidden="true"><span class="ws-bar-fill" style="width:' + barW + '"></span></span>' +
        '</button>';
    }
    html += '</div>';
    dom.chartWorkspaces.innerHTML = html;
  }

  function renderHeatmapCard(agg, width) {
    var dom = App.dom;
    var state = App.state;
    if (!window.Charts || !dom.chartHeatmap) return;
    var C = window.Charts;
    var escapeHtml = App.escapeHtml;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var pctStr = App.pctStr;

    var metric = state.heatmapMetric === 'requests' ? 'requests' : 'tokens';
    var isReq = metric === 'requests';
    var unit = isReq ? '次' : 'Token';
    var metricLabel = isReq ? '请求次数' : 'Token 用量';
    var secLabel = isReq ? 'Token 用量' : '请求次数';
    var secUnit = isReq ? 'Token' : '次';
    var fmtVal = function (n) { return isReq ? fmtFull(n) : fmtCompact(n); };

    var hmObj = agg.heatmap || {
      scope: state.heatmapScope || 'all',
      matrix: agg.heat,
      reqMatrix: null,
      activeDays: agg.activeDays || 0,
      minDay: agg.minHitDay || '',
      maxDay: agg.maxHitDay || '',
      isSingleDay: Boolean(agg.isSingleDay),
      singleDayDate: agg.singleDayDate || ''
    };
    var scope = hmObj.scope || state.heatmapScope || 'all';
    var insights = App.getHeatmapInsights(agg, metric);
    var hasData = insights.total > 0;
    var useSingleDay = scope === 'follow' && Boolean(hmObj.isSingleDay) && hasData && typeof C.heatmapSingleDay === 'function';

    // 在任何 DOM 写操作前读取旧状态与宽度，再按固定侧栏宽 (324px + 24px gap) 解析目标宽度，消除写后读同步回流
    var wasEmpty = Boolean(dom.heatmapLayout && dom.heatmapLayout.classList.contains('is-empty'));
    var baseW = width || App.readWidth(dom.chartHeatmap) || 0;
    var hmWidth = baseW;
    if (baseW > 0 && wasEmpty !== !hasData) {
      var vw = (typeof window !== 'undefined' && window.innerWidth) ? window.innerWidth : 1400;
      if (vw > 960) {
        hmWidth = hasData ? Math.max(320, baseW - 348) : (baseW + 348);
      }
    }

    if (dom.heatmapScopeButtons) {
      for (var si = 0; si < dom.heatmapScopeButtons.length; si++) {
        var sb = dom.heatmapScopeButtons[si];
        var sOn = sb.getAttribute('data-heatmap-scope') === state.heatmapScope;
        sb.classList.toggle('active', sOn);
        sb.setAttribute('aria-pressed', sOn ? 'true' : 'false');
      }
    }
    if (dom.heatmapMetricButtons) {
      for (var mi = 0; mi < dom.heatmapMetricButtons.length; mi++) {
        var mb = dom.heatmapMetricButtons[mi];
        var mOn = mb.getAttribute('data-heatmap-metric') === metric;
        mb.classList.toggle('active', mOn);
        mb.setAttribute('aria-pressed', mOn ? 'true' : 'false');
      }
    }

    if (dom.heatmapScopePill) {
      var pillText = '';
      if (scope === 'all') {
        pillText = hmObj.activeDays > 0 ? ('全部 · ' + hmObj.activeDays + ' 个活跃日') : '全部历史';
      } else if (scope === '30d') {
        pillText = hmObj.activeDays > 0 ? ('近 30 天 · ' + hmObj.activeDays + ' 个活跃日') : '近 30 天';
      } else if (scope === '7d') {
        pillText = hmObj.activeDays > 0 ? ('近 7 天 · ' + hmObj.activeDays + ' 个活跃日') : '近 7 天';
      } else if (useSingleDay) {
        pillText = '单日自适应 · ' + (hmObj.singleDayDate || insights.peakWd);
      } else {
        pillText = '跟随顶部筛选';
      }
      dom.heatmapScopePill.textContent = pillText;
      dom.heatmapScopePill.hidden = !pillText;
    }

    if (dom.heatmapSub) {
      var rangeHint = (scope !== 'follow' && hmObj.minDay && hmObj.maxDay)
        ? ('（' + hmObj.minDay + (hmObj.minDay === hmObj.maxDay ? '' : (' ~ ' + hmObj.maxDay)) + '，响应模型/工作区筛选）')
        : (scope !== 'follow' ? '（响应模型/工作区筛选）' : '');
      dom.heatmapSub.textContent = useSingleDay
        ? ('按本地时间 24 小时聚合' + (isReq ? '请求次数' : ' Token 总量') + ' · 单日紧凑视图')
        : ('按本地时间 星期 × 小时 聚合' + (isReq ? '请求次数' : ' Token 总量') + rangeHint);
    }

    if (dom.heatmapLayout) {
      dom.heatmapLayout.classList.toggle('is-empty', !hasData);
    }

    if (dom.heatmapLegend) {
      if (!hasData) {
        dom.heatmapLegend.hidden = true;
        dom.heatmapLegend.innerHTML = '';
      } else {
        var pal = typeof C.getHeatmapPalette === 'function'
          ? C.getHeatmapPalette(App.getTheme() === 'light')
          : { swatches: [], zeroStroke: 'transparent' };
        var swHtml = '';
        for (var i = 0; i < pal.swatches.length; i++) {
          var border = i === 0 ? ';box-shadow:inset 0 0 0 1px ' + pal.zeroStroke : '';
          swHtml += '<span class="heat-sw" style="background:' + pal.swatches[i] + border + '"></span>';
        }
        dom.heatmapLegend.innerHTML =
          '<span class="heat-leg-lbl">少</span>' +
          '<span class="heat-leg-swatches">' + swHtml + '</span>' +
          '<span class="heat-leg-lbl tabular-nums" title="单格峰值：' + escapeHtml(insights.maxCellWd + ' ' + insights.maxCellHr + ' · ' + fmtFull(insights.maxCellVal)) + ' ' + unit + '">多 (' + escapeHtml(fmtVal(insights.maxCellVal)) + ')</span>';
        dom.heatmapLegend.hidden = false;
      }
    }

    if (dom.heatmapInsights) {
      if (!hasData) {
        dom.heatmapInsights.hidden = true;
        dom.heatmapInsights.innerHTML = '';
      } else {
        var hrTitle = '全周 ' + insights.peakHr + ' 累计 ' + fmtFull(insights.peakHrVal) + ' ' + unit + '（占 ' + pctStr(insights.peakHrVal, insights.total) + '）；单格峰值 ' + insights.maxCellWd + ' ' + insights.maxCellHr + '（' + fmtFull(insights.maxCellVal) + ' ' + unit + '）';
        var secondK = useSingleDay ? '活跃小时' : '最活跃日';
        var secondV = useSingleDay ? ((insights.activeHours || 0) + ' 小时') : insights.peakWd;
        var secondSub = useSingleDay
          ? (insights.peakWd + ' · 共 ' + fmtVal(insights.total) + (isReq ? ' 次' : ''))
          : (fmtVal(insights.peakWdVal) + (isReq ? ' 次' : '') + ' · ' + pctStr(insights.peakWdVal, insights.total));
        var secondTitle = useSingleDay
          ? (insights.peakWd + ' 共有 ' + (insights.activeHours || 0) + ' 个活跃小时，累计 ' + fmtFull(insights.total) + ' ' + unit)
          : (insights.peakWd + '累计 ' + fmtFull(insights.peakWdVal) + ' ' + unit + '（占 ' + pctStr(insights.peakWdVal, insights.total) + '）');

        var periodsHtml = '';
        for (var pi = 0; pi < insights.periods.length; pi++) {
          var pr = insights.periods[pi];
          var pTitle = pr.name + ' ' + pr.range + '：' + fmtVal(pr.val) + ' ' + unit + '（' + fmtFull(pr.val) + '），占 ' + pr.share + ' · 悬停高亮左侧时段';
          var pBarW = pr.pctNum >= 0.8 ? pr.pctNum.toFixed(1) + '%' : '0%';
          periodsHtml +=
            '<div class="heat-band' + (pr.isDom ? ' is-dom' : '') + '" data-band-idx="' + pi + '" title="' + escapeHtml(pTitle) + '">' +
              '<span class="heat-band-lbl">' + escapeHtml(pr.name) + ' <span class="heat-band-rg tabular-nums">' + escapeHtml(pr.range) + '</span></span>' +
              '<span class="heat-band-track" aria-hidden="true"><span class="heat-band-fill" style="width:' + pBarW + '"></span></span>' +
              '<span class="heat-band-pct tabular-nums">' + escapeHtml(pr.share) + '</span>' +
            '</div>';
        }
        dom.heatmapInsights.innerHTML =
          '<div class="heat-kpi-pair">' +
            '<div class="heat-insight" title="' + escapeHtml(hrTitle) + '">' +
              '<span class="heat-insight-k">高峰时段</span>' +
              '<span class="heat-insight-v tabular-nums">' + escapeHtml(insights.peakHr) + '</span>' +
              '<span class="heat-insight-sub tabular-nums">单格 ' + escapeHtml(insights.maxCellWd + ' ' + fmtVal(insights.maxCellVal) + (isReq ? ' 次' : '')) + '</span>' +
            '</div>' +
            '<div class="heat-insight" title="' + escapeHtml(secondTitle) + '">' +
              '<span class="heat-insight-k">' + escapeHtml(secondK) + '</span>' +
              '<span class="heat-insight-v tabular-nums">' + escapeHtml(secondV) + '</span>' +
              '<span class="heat-insight-sub tabular-nums">' + escapeHtml(secondSub) + '</span>' +
            '</div>' +
          '</div>' +
          '<div class="heat-bands-wrap">' +
            '<div class="heat-bands-head">' +
              '<span class="heat-insight-k">时段分布</span>' +
              '<span class="heat-bands-dom">主力 ' + escapeHtml(insights.domName + ' ' + insights.domRange) + '</span>' +
            '</div>' +
            '<div class="heat-bands">' + periodsHtml + '</div>' +
          '</div>';
        dom.heatmapInsights.hidden = false;
      }
    }

    var primaryMat = isReq
      ? (hmObj.reqMatrix || Array.from({ length: 7 }, function () { return new Array(24).fill(0); }))
      : (hmObj.matrix || agg.heat);
    var secondaryMat = isReq ? (hmObj.matrix || agg.heat) : hmObj.reqMatrix;
    var reqFmt = function (v) { return fmtFull(v); };

    if (useSingleDay) {
      var wdIdx = typeof insights.peakWdIdx === 'number' ? insights.peakWdIdx : 0;
      C.heatmapSingleDay(dom.chartHeatmap, {
        cols: App.HOUR_LABELS,
        values: primaryMat[wdIdx] || [],
        secondaryValues: secondaryMat ? secondaryMat[wdIdx] : null,
        dayLabel: (hmObj.singleDayDate ? (hmObj.singleDayDate + ' ') : '') + insights.peakWd,
        format: isReq ? reqFmt : C.fmt,
        tooltipFormat: isReq ? reqFmt : null,
        integerTicks: isReq,
        unit: unit,
        metricLabel: metricLabel,
        secondaryLabel: secLabel,
        secondaryUnit: secUnit,
        secondaryFormat: isReq ? C.fmt : reqFmt,
        width: hmWidth || undefined
      });
    } else {
      C.heatmap(dom.chartHeatmap, {
        rows: App.WEEKDAY_LABELS,
        cols: App.HOUR_LABELS,
        values: primaryMat,
        secondaryValues: secondaryMat,
        format: isReq ? reqFmt : C.fmt,
        tooltipFormat: isReq ? reqFmt : null,
        unit: unit,
        metricLabel: metricLabel,
        secondaryLabel: secLabel,
        secondaryUnit: secUnit,
        secondaryFormat: isReq ? C.fmt : reqFmt,
        hideLegend: true,
        width: hmWidth || undefined
      });
    }
  }

  function setHeatmapScope(scope) {
    var state = App.state;
    if (scope !== 'all' && scope !== '30d' && scope !== '7d' && scope !== 'follow') return;
    if (state.heatmapScope === scope) return;
    state.heatmapScope = scope;
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    if (!state.raw) return;
    if (state.dataMode === 'server') {
      if (typeof App.refreshServerHeatmap === 'function') {
        App.refreshServerHeatmap();
      } else {
        App.refreshServerDashboard();
      }
      return;
    }
    if (state.agg && typeof App.aggregateClientHeatmap === 'function') {
      var hmData = App.aggregateClientHeatmap(scope);
      state.agg.heatmap = hmData;
      state.agg.heat = hmData.matrix;
      if (state.agg.derived) {
        state.agg.derived.heatInsights = null;
        state.agg.derived.heatInsightsReqs = null;
      }
      renderHeatmapCard(state.agg);
    }
  }

  function setHeatmapMetric(metric) {
    var state = App.state;
    var next = metric === 'requests' ? 'requests' : 'tokens';
    if (state.heatmapMetric === next) return;
    state.heatmapMetric = next;
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    if (state.agg) renderHeatmapCard(state.agg);
  }

  function renderTrendChart(agg, width) {
    var dom = App.dom;
    var state = App.state;
    if (!window.Charts || !dom.chartTrend) return;
    var sem = App.getSemanticColors();
    var C = window.Charts;
    var trend = App.getTrendData(agg);
    var isCum = state.trendMode === 'cumulative';
    var isElapsedToday = Boolean(agg.intraday && agg.intraday.mode === 'today');
    var chartW = width || App.readWidth(dom.chartTrend) || undefined;

    if (dom.trendModeButtons) {
      for (var i = 0; i < dom.trendModeButtons.length; i++) {
        var btn = dom.trendModeButtons[i];
        var on = btn.getAttribute('data-trend-mode') === state.trendMode;
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      }
    }
    if (dom.trendLegend) {
      dom.trendLegend.hidden = isCum || !trend.labels.length;
    }

    dom.trendTitle.textContent = trend.title;
    dom.trendSub.textContent = isCum ? trend.cumSub : trend.sub;

    if (isCum) {
      C.line(dom.chartTrend, {
        labels: trend.labels,
        tooltipLabels: trend.tooltipLabels || undefined,
        series: trend.labels.length ? [
          { name: '累计 Token', color: sem.accent, values: trend.cumTotal }
        ] : [],
        format: C.fmt,
        unit: 'Token',
        height: App.TREND_CHART_HEIGHT,
        hideLegend: true,
        ensureLastTick: isElapsedToday,
        width: chartW
      });
    } else {
      C.stackedBar(dom.chartTrend, {
        labels: trend.labels,
        tooltipLabels: trend.tooltipLabels || undefined,
        series: trend.labels.length ? [
          { name: '输入', color: sem.input, values: trend.input },
          { name: '缓存读取', color: sem.cache, values: trend.cache },
          { name: '输出', color: sem.output, values: trend.output }
        ] : [],
        format: C.fmt,
        unit: 'Token',
        height: App.TREND_CHART_HEIGHT,
        hideLegend: true,
        showSparseLabels: true,
        showZeroTicks: true,
        ensureLastTick: isElapsedToday,
        width: chartW
      });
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
        for (var oi = 0; oi < it.otherKeys.length; oi++) {
          sliceCostUsd += cost.perModel[it.otherKeys[oi]] || 0;
        }
      } else if (typeof it.key === 'number') {
        sliceCostUsd = cost.perModel[it.key] || 0;
      }
      return {
        key: it.key,
        name: it.name,
        sub: it.sub || '',
        extraRows: [{ label: '预估费用', value: fmtMoney(sliceCostUsd, cur) }],
        value: it.value,
        color: it.isOther ? sem.other : (state.modelColorMap[it.key] || palette[idx % palette.length])
      };
    });
    var soloModel = state.selectedModels.size === 1 ? Array.from(state.selectedModels)[0] : null;
    if (soloModel !== null) {
      dom.modelsSub.textContent = '已筛选单一模型 · 再次点击恢复全部';
    } else {
      dom.modelsSub.textContent = donut.activeCount > 0
        ? '共 ' + donut.activeCount + ' 个活跃模型 · 点击扇区可单独筛选'
        : '各模型总 Token 分布';
    }
    var totalDual = App.dualParts(agg.totalTokens);
    C.donut(dom.chartModels, {
      items: donutItems,
      centerLabel: '总 Token',
      centerValue: totalDual.compact,
      centerSubValue: totalDual.same ? '' : totalDual.full,
      format: C.fmt,
      unit: 'Token',
      metricLabel: 'Token 用量',
      height: App.TREND_CHART_HEIGHT,
      activeKey: soloModel,
      onItemClick: function (item) {
        if (item && typeof item.key === 'number' && typeof App.toggleSoloModel === 'function') {
          App.toggleSoloModel(item.key);
        }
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
    renderHeatmapCard(agg, w.chartHeatmap);
  }

  App.renderWorkspaceCard = renderWorkspaceCard;
  App.renderHeatmapCard = renderHeatmapCard;
  App.setHeatmapScope = setHeatmapScope;
  App.setHeatmapMetric = setHeatmapMetric;
  App.renderTrendChart = renderTrendChart;
  App.renderDonutChart = renderDonutChart;
  App.renderCharts = renderCharts;
})(typeof window !== 'undefined' ? window : globalThis);
