/* Antigravity Token Dashboard - Heatmap Card, Insights Sidebar & Band Hover Controller */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var activeHeatBand = null;
  var heatBandBound = false;
  var HEATMAP_SIDEBAR_OFFSET_PX = 348; // 324px sidebar + 24px grid gap (heatmap.css)
  var HEATMAP_STACK_BREAKPOINT_PX = 960; // matches nav-responsive.css @media (max-width: 960px)
  var HEATMAP_BAND_SIZE_HOURS = 6;
  var HEATMAP_BAND_COUNT = 4;

  // 每次重绘热力图侧栏时清空悬挂 DOM 引用，并移除 SVG 上的残留时段高亮属性
  function resetActiveHeatBand() {
    activeHeatBand = null;
    var dom = App.dom;
    if (!dom || !dom.chartHeatmap || typeof dom.chartHeatmap.querySelector !== 'function') return;
    var svg = dom.chartHeatmap.querySelector('svg');
    if (svg) svg.removeAttribute('data-active-band');
  }

  function activateHeatBand(dom, band) {
    if (!band || band === activeHeatBand) return;
    activeHeatBand = band;
    var svg = dom.chartHeatmap.querySelector('svg');
    if (svg) svg.setAttribute('data-active-band', band.getAttribute('data-band-idx'));
  }

  function handleHeatBandLeave(dom, nextEl) {
    if (!activeHeatBand) return;
    if (nextEl && activeHeatBand.contains(nextEl)) return;
    var nextBand = nextEl && typeof nextEl.closest === 'function' ? nextEl.closest('.heat-band[data-band-idx]') : null;
    if (nextBand && dom.heatmapInsights.contains(nextBand)) {
      activateHeatBand(dom, nextBand);
      return;
    }
    resetActiveHeatBand();
  }

  function bindHeatmapBandHover() {
    var dom = App.dom;
    if (heatBandBound || !dom || !dom.heatmapInsights || !dom.chartHeatmap) return;
    heatBandBound = true;

    dom.heatmapInsights.addEventListener('pointerover', function (e) {
      activateHeatBand(dom, e.target.closest('.heat-band[data-band-idx]'));
    });
    dom.heatmapInsights.addEventListener('pointerout', function (e) {
      handleHeatBandLeave(dom, e.relatedTarget);
    });
    dom.heatmapInsights.addEventListener('focusin', function (e) {
      activateHeatBand(dom, e.target.closest('.heat-band[data-band-idx]'));
    });
    dom.heatmapInsights.addEventListener('focusout', function (e) {
      handleHeatBandLeave(dom, e.relatedTarget);
    });
  }

  function syncHeatmapHeaderControls(dom, state, hmObj, scope, metric, isReq, useSingleDay, insights) {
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
      var pillText = '跟随顶部筛选';
      if (scope === 'all') pillText = hmObj.activeDays > 0 ? ('全部 · ' + hmObj.activeDays + ' 个活跃日') : '全部历史';
      else if (scope === '30d') pillText = hmObj.activeDays > 0 ? ('近 30 天 · ' + hmObj.activeDays + ' 个活跃日') : '近 30 天';
      else if (scope === '7d') pillText = hmObj.activeDays > 0 ? ('近 7 天 · ' + hmObj.activeDays + ' 个活跃日') : '近 7 天';
      else if (useSingleDay) pillText = '单日自适应 · ' + (hmObj.singleDayDate || insights.peakWd);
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
  }

  function renderHeatmapLegend(dom, C, hasData, insights, unit, fmtVal) {
    if (!dom.heatmapLegend) return;
    if (!hasData) {
      dom.heatmapLegend.hidden = true;
      dom.heatmapLegend.innerHTML = '';
      return;
    }
    var escapeHtml = App.escapeHtml;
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
      '<span class="heat-leg-lbl tabular-nums" title="单格峰值：' + escapeHtml(insights.maxCellWd + ' ' + insights.maxCellHr + ' · ' + App.fmtFull(insights.maxCellVal)) + ' ' + unit + '">多 (' + escapeHtml(fmtVal(insights.maxCellVal)) + ')</span>';
    dom.heatmapLegend.hidden = false;
  }

  function buildHeatmapPeriodBandsHtml(periods, unit, fmtVal) {
    var escapeHtml = App.escapeHtml;
    var fmtFull = App.fmtFull;
    var html = '';
    for (var pi = 0; pi < periods.length; pi++) {
      var pr = periods[pi];
      var pTitle = pr.name + ' ' + pr.range + '：' + fmtVal(pr.val) + ' ' + unit + '（' + fmtFull(pr.val) + '），占 ' + pr.share + ' · 悬停高亮左侧时段';
      var pBarW = pr.pctNum >= 0.8 ? pr.pctNum.toFixed(1) + '%' : '0%';
      html +=
        '<div class="heat-band' + (pr.isDom ? ' is-dom' : '') + '" data-band-idx="' + pi + '" tabindex="0" aria-label="' + escapeHtml(pTitle) + '" title="' + escapeHtml(pTitle) + '">' +
          '<span class="heat-band-lbl">' + escapeHtml(pr.name) + ' <span class="heat-band-rg tabular-nums">' + escapeHtml(pr.range) + '</span></span>' +
          '<span class="heat-band-track" aria-hidden="true"><span class="heat-band-fill" style="width:' + pBarW + '"></span></span>' +
          '<span class="heat-band-pct tabular-nums">' + escapeHtml(pr.share) + '</span>' +
        '</div>';
    }
    return html;
  }

  function renderHeatmapInsightsSidebar(dom, hasData, useSingleDay, isReq, unit, fmtVal, insights) {
    if (!dom.heatmapInsights) return;
    activeHeatBand = null;
    if (!hasData) {
      dom.heatmapInsights.hidden = true;
      dom.heatmapInsights.innerHTML = '';
      return;
    }
    var escapeHtml = App.escapeHtml;
    var fmtFull = App.fmtFull;
    var pctStr = App.pctStr;
    var hrTitle = '全周 ' + insights.peakHr + ' 累计 ' + fmtFull(insights.peakHrVal) + ' ' + unit + '（占 ' + pctStr(insights.peakHrVal, insights.total) + '）；单格峰值 ' + insights.maxCellWd + ' ' + insights.maxCellHr + '（' + fmtFull(insights.maxCellVal) + ' ' + unit + '）';
    var secondK = useSingleDay ? '活跃小时' : '最活跃日';
    var secondV = useSingleDay ? ((insights.activeHours || 0) + ' 小时') : insights.peakWd;
    var secondSub = useSingleDay
      ? (insights.peakWd + ' · 共 ' + fmtVal(insights.total) + (isReq ? ' 次' : ''))
      : (fmtVal(insights.peakWdVal) + (isReq ? ' 次' : '') + ' · ' + pctStr(insights.peakWdVal, insights.total));
    var secondTitle = useSingleDay
      ? (insights.peakWd + ' 共有 ' + (insights.activeHours || 0) + ' 个活跃小时，累计 ' + fmtFull(insights.total) + ' ' + unit)
      : (insights.peakWd + '累计 ' + fmtFull(insights.peakWdVal) + ' ' + unit + '（占 ' + pctStr(insights.peakWdVal, insights.total) + '）');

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
        '<div class="heat-bands-head"><span class="heat-insight-k">时段分布</span><span class="heat-bands-dom">主力 ' + escapeHtml(insights.domName + ' ' + insights.domRange) + '</span></div>' +
        '<div class="heat-bands">' + buildHeatmapPeriodBandsHtml(insights.periods, unit, fmtVal) + '</div>' +
      '</div>';
    dom.heatmapInsights.hidden = false;
  }

  function renderHeatmapPlot(C, dom, agg, hmObj, isReq, unit, useSingleDay, insights, hmWidth) {
    var primaryMat = isReq
      ? (hmObj.reqMatrix || Array.from({ length: 7 }, function () { return new Array(24).fill(0); }))
      : (hmObj.matrix || agg.heat);
    var secondaryMat = isReq ? (hmObj.matrix || agg.heat) : hmObj.reqMatrix;
    var reqFmt = function (v) { return App.fmtFull(v); };
    var sharedOpts = {
      format: isReq ? reqFmt : C.fmt, tooltipFormat: isReq ? reqFmt : null, unit: unit,
      metricLabel: isReq ? '请求次数' : 'Token 用量',
      secondaryLabel: isReq ? 'Token 用量' : '请求次数',
      secondaryUnit: isReq ? 'Token' : '次',
      secondaryFormat: isReq ? C.fmt : reqFmt,
      bandSize: HEATMAP_BAND_SIZE_HOURS,
      bandCount: HEATMAP_BAND_COUNT,
      width: hmWidth || undefined
    };
    if (useSingleDay) {
      var wdIdx = typeof insights.peakWdIdx === 'number' ? insights.peakWdIdx : 0;
      C.heatmapSingleDay(dom.chartHeatmap, Object.assign({}, sharedOpts, {
        cols: App.HOUR_LABELS, values: primaryMat[wdIdx] || [],
        secondaryValues: secondaryMat ? secondaryMat[wdIdx] : null,
        dayLabel: (hmObj.singleDayDate ? (hmObj.singleDayDate + ' ') : '') + insights.peakWd,
        integerTicks: isReq
      }));
      return;
    }
    C.heatmap(dom.chartHeatmap, Object.assign({}, sharedOpts, {
      rows: App.WEEKDAY_LABELS, cols: App.HOUR_LABELS,
      values: primaryMat, secondaryValues: secondaryMat, hideLegend: true
    }));
  }

  function renderHeatmapCard(agg, width) {
    var dom = App.dom;
    var state = App.state;
    if (!window.Charts || !dom.chartHeatmap) return;
    var C = window.Charts;
    var metric = state.heatmapMetric === 'requests' ? 'requests' : 'tokens';
    var isReq = metric === 'requests';
    var unit = isReq ? '次' : 'Token';
    var fmtVal = function (n) { return isReq ? App.fmtFull(n) : App.fmtCompact(n); };

    var hmObj = agg.heatmap || {
      scope: state.heatmapScope || 'all', matrix: agg.heat, reqMatrix: null,
      activeDays: agg.activeDays || 0, minDay: agg.minHitDay || '', maxDay: agg.maxHitDay || '',
      isSingleDay: Boolean(agg.isSingleDay), singleDayDate: agg.singleDayDate || ''
    };
    var scope = hmObj.scope || state.heatmapScope || 'all';
    var insights = App.getHeatmapInsights(agg, metric);
    var hasData = insights.total > 0;
    var useSingleDay = scope === 'follow' && Boolean(hmObj.isSingleDay) && hasData && typeof C.heatmapSingleDay === 'function';

    // 严格在任何 DOM 写操作前读取旧状态与宽度，再按侧栏宽(324+24=348px)补偿，消除同步回流
    var wasEmpty = Boolean(dom.heatmapLayout && dom.heatmapLayout.classList.contains('is-empty'));
    var baseW = width || App.readWidth(dom.chartHeatmap) || 0;
    var hmWidth = baseW;
    if (baseW > 0 && wasEmpty !== !hasData) {
      var vw = (typeof window !== 'undefined' && window.innerWidth) ? window.innerWidth : 1400;
      if (vw > HEATMAP_STACK_BREAKPOINT_PX) {
        hmWidth = hasData ? Math.max(320, baseW - HEATMAP_SIDEBAR_OFFSET_PX) : (baseW + HEATMAP_SIDEBAR_OFFSET_PX);
      }
    }

    syncHeatmapHeaderControls(dom, state, hmObj, scope, metric, isReq, useSingleDay, insights);
    if (dom.heatmapLayout) dom.heatmapLayout.classList.toggle('is-empty', !hasData);
    renderHeatmapLegend(dom, C, hasData, insights, unit, fmtVal);
    renderHeatmapInsightsSidebar(dom, hasData, useSingleDay, isReq, unit, fmtVal, insights);
    renderHeatmapPlot(C, dom, agg, hmObj, isReq, unit, useSingleDay, insights, hmWidth);
    syncHeatmapEmptyState(hasData, scope);
  }

  function syncHeatmapEmptyState(hasData, scope) {
    var getEl = (typeof document !== 'undefined' && typeof document.getElementById === 'function')
      ? function (id) { return document.getElementById(id); }
      : function () { return null; };
    var section = getEl('heatmapSection');
    var emptyEl = getEl('heatmapEmpty');
    if (section && section.classList) section.classList.toggle('is-empty', !hasData);
    if (App.dom.heatmapLayout && emptyEl) App.dom.heatmapLayout.hidden = !hasData;
    if (!emptyEl) return;
    emptyEl.hidden = hasData;
    if (hasData || typeof App.syncEmptyActionButtons !== 'function') return;
    var showAllHist = scope !== 'all';
    var showScope = typeof App.hasNarrowScopeFilter === 'function' ? App.hasNarrowScopeFilter() : false;
    App.syncEmptyActionButtons(emptyEl, { 'heatmap-all': showAllHist, 'reset-scope': showScope });
  }

  function setHeatmapScope(scope) {
    var state = App.state;
    if (scope !== 'all' && scope !== '30d' && scope !== '7d' && scope !== 'follow') return;
    if (state.heatmapScope === scope) return;
    state.heatmapScope = scope;
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    if (!state.raw) return;
    if (typeof App.refreshServerHeatmap === 'function') App.refreshServerHeatmap();
    else App.refreshServerDashboard();
  }

  function setHeatmapMetric(metric) {
    var state = App.state;
    var next = metric === 'requests' ? 'requests' : 'tokens';
    if (state.heatmapMetric === next) return;
    state.heatmapMetric = next;
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    if (state.agg) renderHeatmapCard(state.agg);
  }

  App.resetActiveHeatBand = resetActiveHeatBand;
  App.bindHeatmapBandHover = bindHeatmapBandHover;
  App.renderHeatmapCard = renderHeatmapCard;
  App.setHeatmapScope = setHeatmapScope;
  App.setHeatmapMetric = setHeatmapMetric;
})(typeof window !== 'undefined' ? window : globalThis);
