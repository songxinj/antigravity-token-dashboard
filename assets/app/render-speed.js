/* Antigravity Token Dashboard - Output Speed Metrics & Charts Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;
  var SPEED_COMPACT_GAP_BREAKPOINT_PX = 1200;
  var SPEED_SINGLE_COL_BREAKPOINT_PX = 760;
  var SPEED_GAP_COMPACT_PX = 22;
  var SPEED_GAP_DEFAULT_PX = 32;
  var SPEED_PANEL_CHART_HEIGHT = 206;
  var viewSwitchBound = false;

  function clampPct(val) {
    var n = Number(val);
    return (!isFinite(n) || n <= 0) ? 0 : (n >= 100 ? 100 : n);
  }

  function getElById(id) {
    return (typeof document !== 'undefined' && typeof document.getElementById === 'function')
      ? document.getElementById(id)
      : null;
  }

  function syncSpeedViewModeUI(mode) {
    var workspace = getElById('speedWorkspace');
    var group = getElById('speedViewModeGroup');
    var bandSpeed = getElById('speedBandThroughput');
    var bandTtft = getElById('speedBandLatency');
    if (workspace) workspace.setAttribute('data-view', mode);
    if (bandSpeed) bandSpeed.hidden = mode === 'ttft';
    if (bandTtft) bandTtft.hidden = mode === 'speed';
    if (!group || typeof group.querySelectorAll !== 'function') return;
    var btns = group.querySelectorAll('.seg-btn[data-speed-view]');
    for (var i = 0; i < btns.length; i++) {
      var on = btns[i].getAttribute('data-speed-view') === mode;
      btns[i].classList.toggle('active', on);
      btns[i].setAttribute('aria-pressed', on ? 'true' : 'false');
    }
  }

  function setSpeedViewMode(mode) {
    var cur = state.speedViewMode === 'ttft' ? 'ttft' : 'speed';
    if ((mode !== 'speed' && mode !== 'ttft') || cur === mode) return;
    state.speedViewMode = mode;
    syncSpeedViewModeUI(mode);
    if (!state.agg) return;
    if (typeof requestAnimationFrame === 'function') {
      requestAnimationFrame(function () { if (state.agg) renderSpeedCharts(state.agg); });
    } else {
      renderSpeedCharts(state.agg);
    }
  }

  function ensureSpeedViewSwitchBound() {
    if (viewSwitchBound) return;
    var group = getElById('speedViewModeGroup');
    if (!group || typeof group.addEventListener !== 'function') return;
    viewSwitchBound = true;
    group.addEventListener('click', function (e) {
      var btn = e.target && typeof e.target.closest === 'function' ? e.target.closest('.seg-btn[data-speed-view]') : null;
      if (btn) setSpeedViewMode(btn.getAttribute('data-speed-view'));
    });
  }

  function renderSpeedSection(agg, widths) {
    if (!dom.speedSection) return;
    ensureSpeedViewSwitchBound();
    var fmtFull = App.fmtFull;
    var fmtSpeed = App.fmtSpeed;
    var fmtDuration = App.fmtDuration;
    var setSubText = App.setSubText;

    dom.speedSampleBadge.textContent = '有效样本 ' + fmtFull(agg.speedSampleCount) + ' / ' + fmtFull(agg.reqCount);
    dom.speedSampleBadge.title = '有效速度样本（耗时 0.1s–600s）' + fmtFull(agg.speedSampleCount) +
      ' 条 / 命中请求 ' + fmtFull(agg.reqCount) + ' 条；纯工具调用、空输出与异常耗时已自动过滤';

    var hasSamples = agg.speedSampleCount > 0;
    dom.speedValWeighted.textContent = fmtSpeed(agg.speedWeighted);
    if (dom.speedValWeighted.classList) dom.speedValWeighted.classList.toggle('is-muted', !hasSamples);
    dom.speedValWeighted.title = hasSamples
      ? ('总有效输出 ' + fmtFull(agg.speedValidOutSum) + ' Token / 总耗时 ' + fmtFull(agg.speedValidDurSum) + ' s')
      : '无有效样本';
    var outC = App.compactWithTitle(agg.speedValidOutSum);
    setSubText(
      dom.speedSubWeighted,
      hasSamples ? ('输出 ' + outC.text + ' · 耗时 ' + fmtDuration(agg.speedValidDurSum)) : '总有效输出 / 总耗时',
      hasSamples ? ('有效输出 ' + outC.title + ' Token · 累计耗时 ' + fmtFull(agg.speedValidDurSum) + ' s') : '总有效输出 / 总耗时'
    );

    dom.speedValP50.textContent = fmtSpeed(agg.speedP50);
    if (dom.speedValP50.classList) dom.speedValP50.classList.toggle('is-muted', !hasSamples);
    setSubText(dom.speedSubP50, hasSamples ? ('一半请求快于此值 · ' + fmtFull(agg.speedSampleCount) + ' 条样本') : '一半请求快于此值');
    dom.speedValP90.textContent = fmtSpeed(agg.speedP90);
    if (dom.speedValP90.classList) dom.speedValP90.classList.toggle('is-muted', !hasSamples);
    setSubText(dom.speedSubP90, '90% 请求速度 ≤ 此值');

    dom.speedValAvgDur.textContent = agg.speedAvgDur !== null ? agg.speedAvgDur.toFixed(1) + ' s' : '—';
    if (dom.speedValAvgDur.classList) dom.speedValAvgDur.classList.toggle('is-muted', agg.speedAvgDur === null);
    setSubText(
      dom.speedSubAvgDur,
      hasSamples ? ('累计 ' + fmtDuration(agg.speedValidDurSum) + ' / ' + fmtFull(agg.speedSampleCount) + ' 条') : '累计耗时 / 有效样本',
      hasSamples ? ('累计耗时 ' + fmtFull(agg.speedValidDurSum) + ' s / ' + fmtFull(agg.speedSampleCount) + ' 条样本') : '累计耗时 / 有效样本'
    );

    var covPct = agg.reqCount > 0 ? clampPct(agg.speedCoverage) : 0;
    dom.speedValCoverage.textContent = agg.reqCount > 0 ? agg.speedCoverage.toFixed(1) + '%' : '0.0%';
    setSubText(dom.speedSubCoverage, fmtFull(agg.speedSampleCount) + ' / ' + fmtFull(agg.reqCount) + ' 次请求');
    var covBar = getElById('speedCovBar');
    if (covBar && covBar.style) covBar.style.width = covPct.toFixed(1) + '%';

    if (typeof App.renderTtftStats === 'function') App.renderTtftStats(agg);
    renderSpeedCharts(agg, widths);
  }

  function buildServerModelSpeedItems(list) {
    var fmtSpeed = App.fmtSpeed;
    var fmtTtft = typeof App.formatTtft === 'function' ? App.formatTtft : null;
    var items = [];
    var hasAnySamples = false;
    for (var i = 0; i < list.length; i++) {
      var sm = list[i];
      var cnt = Number(sm.speed_samples) || 0;
      if (!(cnt > 0)) continue;
      hasAnySamples = true;
      if (cnt < 10 || sm.p50_speed === null || sm.p50_speed === undefined) continue;
      var sp90 = sm.p90_speed != null ? Number(sm.p90_speed) : null;
      var sw = sm.weighted_speed != null ? Number(sm.weighted_speed) : null;
      var tp50 = ((Number(sm.ttft_samples) || 0) > 0 && sm.p50_ttft_s != null && Number(sm.p50_ttft_s) > 0)
        ? Number(sm.p50_ttft_s)
        : null;
      items.push({
        key: Number(sm.model_idx),
        name: String(sm.name || 'unknown'),
        value: Number(sm.p50_speed),
        sub: '均速 ' + fmtSpeed(sw) +
          (tp50 !== null && fmtTtft ? (' · 首字 ' + fmtTtft(tp50)) : (' · 高段 ' + fmtSpeed(sp90))) +
          ' · ' + App.fmtCompact(cnt) + ' 样本'
      });
    }
    items.sort(function (a, b) { return b.value - a.value; });
    return { items: items.slice(0, 10), eligible: items.length, hasAnySamples: hasAnySamples };
  }

  function getCachedModelSpeedQuantiles(qCache, mi, ms) {
    var cached = qCache.get(mi);
    if (cached && cached.arrRef === ms.speeds && cached.len === ms.speeds.length && cached.outSum === ms.outSum && cached.durSum === ms.durSum) {
      return cached.stats;
    }
    var sorted = App.sortNumeric(ms.speeds);
    var stats = {
      samples: ms.speeds.length,
      p50: App.calcPercentile(sorted, 0.5),
      p90: App.calcPercentile(sorted, 0.9),
      weighted: ms.durSum > 0 ? ms.outSum / ms.durSum : null
    };
    qCache.set(mi, { arrRef: ms.speeds, len: ms.speeds.length, outSum: ms.outSum, durSum: ms.durSum, stats: stats });
    return stats;
  }

  function getModelSpeedItems(agg) {
    var d = agg.derived;
    if (d.modelSpeedItems) return d.modelSpeedItems;
    if (Array.isArray(agg.serverModelsSummary)) {
      d.modelSpeedItems = buildServerModelSpeedItems(agg.serverModelsSummary);
      return d.modelSpeedItems;
    }
    var models = state.raw ? state.raw.models : [];
    var qCache = d.modelSpeedQuantiles || (d.modelSpeedQuantiles = new Map());
    var items = [];
    var hasAnySamples = false;
    for (var mi = 0; mi < models.length; mi++) {
      var ms = agg.modelSpeeds[mi];
      if (!ms || !ms.speeds.length) continue;
      hasAnySamples = true;
      if (ms.speeds.length < 10) continue;
      var qStats = getCachedModelSpeedQuantiles(qCache, mi, ms);
      items.push({
        key: mi,
        name: String(models[mi] || 'unknown'),
        value: qStats.p50,
        sub: '均速 ' + App.fmtSpeed(qStats.weighted) + ' · 高段 ' + App.fmtSpeed(qStats.p90) + ' · ' + App.fmtCompact(qStats.samples) + ' 样本'
      });
    }
    items.sort(function (a, b) { return b.value - a.value; });
    d.modelSpeedItems = { items: items.slice(0, 10), eligible: items.length, hasAnySamples: hasAnySamples };
    return d.modelSpeedItems;
  }

  function pushSpeedPercentiles(res, arr) {
    if (!arr || !arr.length) { res.p50.push(null); res.p90.push(null); return; }
    var sArr = App.sortNumeric(arr);
    res.p50.push(App.calcPercentile(sArr, 0.5));
    res.p90.push(App.calcPercentile(sArr, 0.9));
  }

  function buildIntradaySpeedTrend(res, agg, id) {
    if (id.mode === 'rolling24h') {
      res.title = '输出速度趋势（近 24 小时）';
      res.sub = '近 24 小时按小时统计中位数与 90 分位 (P90)（' + id.rangeStr + '，tok/s）';
    } else if (id.mode === 'today' && id.bucketMin < 60) {
      res.title = '输出速度趋势（按 ' + id.bucketMin + ' 分钟）';
      res.sub = '按每 ' + id.bucketMin + ' 分钟统计中位数与 90 分位 (P90)（' + agg.singleDayDate + ' ' + id.rangeStr + '，tok/s）';
    } else {
      res.title = '输出速度趋势（按小时）';
      var dayLabel = id.mode === 'today' ? (agg.singleDayDate + ' ' + id.rangeStr) : (agg.singleDayDate || '单日');
      res.sub = '按本地小时统计中位数与 90 分位 (P90)（' + dayLabel + '，tok/s）';
    }
    if (agg.speedSampleCount === 0) return res;
    res.labels = id.labels.slice();
    res.tooltipLabels = id.tooltipLabels !== id.labels ? id.tooltipLabels.slice() : null;
    for (var si = 0; si < id.speeds.length; si++) pushSpeedPercentiles(res, id.speeds[si]);
    return res;
  }

  function getSpeedTrendData(agg) {
    var d = agg.derived;
    if (d.speedTrend) return d.speedTrend;
    var res = { title: '输出速度趋势', sub: '中位数与 90 分位 (P90) 走势（tok/s）', labels: [], tooltipLabels: null, p50: [], p90: [] };
    if (agg.intraday) {
      d.speedTrend = buildIntradaySpeedTrend(res, agg, agg.intraday);
      return d.speedTrend;
    }
    var keys = agg.dailyKeys;
    if (!keys.length || agg.speedSampleCount === 0) { d.speedTrend = res; return res; }
    var axisStart = keys[0];
    var axisEnd = keys[keys.length - 1];
    var spanDays = App.diffNaturalDays(axisStart, axisEnd);
    var crossYear = axisStart.slice(0, 4) !== axisEnd.slice(0, 4);

    if (spanDays > 60) {
      res.title = '输出速度趋势（按周）';
      res.sub = '跨度 ' + spanDays + ' 天 · 按自然周聚合中位数 / P90（tok/s）';
      var weekSpeeds = new Map();
      agg.dailySpeedMap.forEach(function (arr, dayKey) {
        var wk = App.getMondayKey(dayKey);
        var cur = weekSpeeds.get(wk);
        if (!cur) { cur = []; weekSpeeds.set(wk, cur); }
        for (var i = 0; i < arr.length; i++) cur.push(arr[i]);
      });
      var weeks = App.buildWeekKeys(axisStart, axisEnd);
      for (var w = 0; w < weeks.length; w++) {
        res.labels.push((crossYear ? weeks[w] : weeks[w].slice(5)) + ' 周');
        pushSpeedPercentiles(res, weekSpeeds.get(weeks[w]));
      }
    } else {
      res.sub = '按本地自然日统计中位数 / P90（共 ' + keys.length + ' 天，tok/s）';
      for (var k = 0; k < keys.length; k++) {
        res.labels.push(crossYear ? keys[k] : keys[k].slice(5));
        pushSpeedPercentiles(res, agg.dailySpeedMap.get(keys[k]));
      }
    }
    d.speedTrend = res;
    return res;
  }

  function resolveSpeedModelColWidths(w, useTwoCols, wasSingle, vw) {
    var colGap = vw <= SPEED_COMPACT_GAP_BREAKPOINT_PX ? SPEED_GAP_COMPACT_PX : SPEED_GAP_DEFAULT_PX;
    var w1 = (w && w.chartSpeedModels) || 0;
    var w2 = (w && w.chartSpeedModels2) || 0;
    var fullW = (w && w.chartWorkspaces) || 0;
    if (useTwoCols) {
      if (!wasSingle && w1 > 0 && w2 > 0) return { col1W: w1, col2W: w2 };
      var baseFull = (wasSingle && w1 > 0) ? w1 : (fullW || w1);
      var cw = baseFull > 0 ? (vw <= SPEED_SINGLE_COL_BREAKPOINT_PX ? baseFull : Math.max(280, Math.floor((baseFull - colGap) / 2))) : undefined;
      return { col1W: cw, col2W: cw };
    }
    var singleW = (wasSingle && w1 > 0) ? w1
      : fullW > 0 ? fullW
      : (w1 > 0 && w2 > 0) ? (vw <= SPEED_SINGLE_COL_BREAKPOINT_PX ? w1 : (w1 + w2 + colGap))
      : (w1 > 0 ? (vw <= SPEED_SINGLE_COL_BREAKPOINT_PX ? w1 : (w1 * 2 + colGap)) : undefined);
    return { col1W: singleW, col2W: undefined };
  }

  function syncSpeedModelsToggleUI(mode) {
    var btns = dom.speedModelsModeButtons;
    if (!btns || !btns.length) return;
    for (var i = 0; i < btns.length; i++) {
      var on = btns[i].getAttribute('data-speed-rank') === mode;
      btns[i].classList.toggle('active', on);
      btns[i].setAttribute('aria-pressed', on ? 'true' : 'false');
    }
  }

  function renderSpeedModelHBarPair(C, ms, grid, useTwoCols, colW, sem, fmtSpeed, mode) {
    var isTtft = mode === 'ttft';
    var fmtTtft = typeof App.formatTtft === 'function' ? App.formatTtft : fmtSpeed;
    var half = Math.ceil(ms.items.length / 2);
    if (dom.speedModelsTitle) dom.speedModelsTitle.textContent = isTtft ? '模型首字延迟排行榜' : '模型速度排行榜';
    if (dom.speedModelsSub) {
      var rangePart = ms.eligible > ms.items.length ? ('前 ' + ms.items.length + ' / ' + ms.eligible + ' 个模型 · ') : '';
      dom.speedModelsSub.textContent = isTtft
        ? ('按中位数升序（越低越快）· ' + rangePart + '样本 ≥ 10 · 悬停看明细')
        : ('按中位数降序 · ' + rangePart + '样本 ≥ 10 · 悬停看明细');
    }
    if (grid && grid.classList) grid.classList.toggle('is-single', !useTwoCols);
    if (dom.chartSpeedModels2) dom.chartSpeedModels2.hidden = !useTwoCols;

    var maxVal = ms.items.length ? (isTtft ? ms.items[ms.items.length - 1].value : ms.items[0].value) : 0;
    var baseOpts = {
      format: isTtft ? fmtTtft : fmtSpeed, tooltipFormat: isTtft ? fmtTtft : fmtSpeed,
      metricLabel: isTtft ? '首字中位数' : '速度中位数',
      color: isTtft ? sem.accent : sem.speed, maxValue: maxVal
    };
    var emptyMsg = ms.hasAnySamples
      ? '样本不足：每个模型需 ≥ 10 条有效样本'
      : (isTtft ? '暂无首 Token 计时样本' : '暂无有效速度样本');
    C.hBar(dom.chartSpeedModels, Object.assign({}, baseOpts, {
      items: useTwoCols ? ms.items.slice(0, half) : ms.items, rankStart: 1, emptyText: emptyMsg, width: colW.col1W || undefined
    }));
    if (useTwoCols) {
      C.hBar(dom.chartSpeedModels2, Object.assign({}, baseOpts, {
        items: ms.items.slice(half), rankStart: half + 1, width: colW.col2W || undefined
      }));
    } else if (dom.chartSpeedModels2) {
      dom.chartSpeedModels2.textContent = '';
    }
  }

  function renderSpeedModelsOnly(agg, widths) {
    if (!window.Charts || !agg) return;
    var w = widths || App.measureDashboardChartWidths();
    var vw = (typeof window !== 'undefined' && window.innerWidth) ? window.innerWidth : 1400;
    var grid = dom.chartSpeedModels ? dom.chartSpeedModels.parentNode : null;
    var wasSingle = Boolean(grid && grid.classList && grid.classList.contains('is-single'));
    var mode = state.speedModelsMode === 'ttft' ? 'ttft' : 'speed';
    syncSpeedModelsToggleUI(mode);
    var ms = (mode === 'ttft' && typeof App.getModelTtftItems === 'function') ? App.getModelTtftItems(agg) : getModelSpeedItems(agg);
    var otherMs = mode === 'ttft'
      ? getModelSpeedItems(agg)
      : (typeof App.getModelTtftItems === 'function' ? App.getModelTtftItems(agg) : null);
    var useTwoCols = ms.items.length > 5 && Boolean(dom.chartSpeedModels2);
    renderSpeedModelHBarPair(window.Charts, ms, grid, useTwoCols, resolveSpeedModelColWidths(w, useTwoCols, wasSingle, vw), App.getSemanticColors(), App.fmtSpeed, mode);
    if (typeof App.syncSpeedModelsEmpty === 'function') App.syncSpeedModelsEmpty(agg, ms, mode, otherMs);
  }

  function setSpeedModelsMode(mode) {
    if ((mode !== 'speed' && mode !== 'ttft') || state.speedModelsMode === mode) return;
    state.speedModelsMode = mode;
    if (state.agg) renderSpeedModelsOnly(state.agg);
    else syncSpeedModelsToggleUI(mode);
  }

  function renderSpeedCharts(agg, widths) {
    if (!window.Charts) return;
    // 在任何 DOM 写操作前读取宽度与旧状态，杜绝强制同步回流
    var w = widths || App.measureDashboardChartWidths();
    var vw = (typeof window !== 'undefined' && window.innerWidth) ? window.innerWidth : 1400;
    var grid = dom.chartSpeedModels ? dom.chartSpeedModels.parentNode : null;
    var wasSingle = Boolean(grid && grid.classList && grid.classList.contains('is-single'));
    var sem = App.getSemanticColors();
    var C = window.Charts;
    var chartH = Math.min(App.SPEED_CHART_HEIGHT || SPEED_PANEL_CHART_HEIGHT, SPEED_PANEL_CHART_HEIGHT);
    var trend = getSpeedTrendData(agg);
    var mode = state.speedModelsMode === 'ttft' ? 'ttft' : 'speed';
    var viewMode = state.speedViewMode === 'ttft' ? 'ttft' : 'speed';
    syncSpeedViewModeUI(viewMode);
    syncSpeedModelsToggleUI(mode);
    var ms = (mode === 'ttft' && typeof App.getModelTtftItems === 'function') ? App.getModelTtftItems(agg) : getModelSpeedItems(agg);
    var otherMs = mode === 'ttft'
      ? getModelSpeedItems(agg)
      : (typeof App.getModelTtftItems === 'function' ? App.getModelTtftItems(agg) : null);
    var useTwoCols = ms.items.length > 5 && Boolean(dom.chartSpeedModels2);
    var colW = resolveSpeedModelColWidths(w, useTwoCols, wasSingle, vw);

    dom.speedTrendTitle.textContent = trend.title;
    dom.speedTrendSub.textContent = String(trend.sub || '').replace(/ ?P50/g, '中位数');
    if (viewMode === 'speed') {
      C.line(dom.chartSpeedTrend, {
        labels: trend.labels, tooltipLabels: trend.tooltipLabels || undefined,
        series: trend.labels.length ? [
          { name: '中位数', color: sem.speed, values: trend.p50 },
          { name: '90 分位 (P90)', color: sem.requests, values: trend.p90 }
        ] : [],
        format: App.fmtSpeedAxis, tooltipFormat: App.fmtSpeed, connectNulls: true,
        ensureLastTick: Boolean(agg.intraday && agg.intraday.mode === 'today'),
        height: chartH, emptyText: '暂无有效速度样本', width: w.chartSpeedTrend || undefined
      });
      var hasSamples = agg.speedSampleCount > 0;
      C.bar(dom.chartSpeedHist, {
        labels: hasSamples ? App.SPEED_BIN_LABELS : [], values: hasSamples ? agg.speedBins : [],
        color: sem.speed, format: C.fmt, metricLabel: '请求数', unit: '次',
        integerTicks: true, compactLabels: true, height: chartH, emptyText: '暂无有效速度样本',
        width: w.chartSpeedHist || undefined
      });
    } else if (typeof App.renderTtftCharts === 'function') {
      App.renderTtftCharts(agg, w, sem, C, chartH);
    }
    if (typeof App.syncSpeedWorkspaceEmpty === 'function') App.syncSpeedWorkspaceEmpty(agg, viewMode);
    renderSpeedModelHBarPair(C, ms, grid, useTwoCols, colW, sem, App.fmtSpeed, mode);
    if (typeof App.syncSpeedModelsEmpty === 'function') App.syncSpeedModelsEmpty(agg, ms, mode, otherMs);
    if (typeof App.syncSpeedSectionEmpty === 'function') App.syncSpeedSectionEmpty(agg);
  }

  App.renderSpeedSection = renderSpeedSection;
  App.getModelSpeedItems = getModelSpeedItems;
  App.getSpeedTrendData = getSpeedTrendData;
  App.setSpeedModelsMode = setSpeedModelsMode;
  App.setSpeedViewMode = setSpeedViewMode;
  App.renderSpeedCharts = renderSpeedCharts;
})(typeof window !== 'undefined' ? window : globalThis);
