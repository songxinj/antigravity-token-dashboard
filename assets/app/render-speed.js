/* Antigravity Token Dashboard - Output Speed Metrics & Charts Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function renderSpeedSection(agg, widths) {
    if (!dom.speedSection) return;
    var fmtFull = App.fmtFull;
    var fmtSpeed = App.fmtSpeed;
    var fmtDuration = App.fmtDuration;
    var setSubText = App.setSubText;

    dom.speedSampleBadge.textContent = '有效样本 ' + fmtFull(agg.speedSampleCount) + ' / ' + fmtFull(agg.reqCount);
    dom.speedSampleBadge.title = '有效速度样本（dur > 0）' + fmtFull(agg.speedSampleCount) + ' 条 / 命中请求 ' + fmtFull(agg.reqCount) + ' 条';

    var hasSamples = agg.speedSampleCount > 0;
    dom.speedValWeighted.textContent = fmtSpeed(agg.speedWeighted);
    dom.speedValWeighted.title = hasSamples
      ? ('Σout_有效 ' + fmtFull(agg.speedValidOutSum) + ' / Σdur ' + fmtFull(agg.speedValidDurSum) + ' s')
      : '无有效样本';
    var outC = App.compactWithTitle(agg.speedValidOutSum);
    setSubText(
      dom.speedSubWeighted,
      hasSamples ? ('有效输出 ' + outC.text + ' · 总耗时 ' + fmtDuration(agg.speedValidDurSum)) : 'Σout_有效 / Σdur',
      hasSamples ? ('有效输出 ' + outC.title + ' Token · 总耗时 ' + fmtFull(agg.speedValidDurSum) + ' s') : 'Σout_有效 / Σdur'
    );

    dom.speedValP50.textContent = fmtSpeed(agg.speedP50);
    setSubText(dom.speedSubP50, hasSamples ? '基于 ' + fmtFull(agg.speedSampleCount) + ' 条有效样本' : '中位输出速度');
    dom.speedValP90.textContent = fmtSpeed(agg.speedP90);
    setSubText(dom.speedSubP90, '90% 样本 ≤ 此值');

    dom.speedValAvgDur.textContent = agg.speedAvgDur !== null ? agg.speedAvgDur.toFixed(1) + ' s' : '—';
    setSubText(
      dom.speedSubAvgDur,
      hasSamples ? ('Σdur ' + fmtDuration(agg.speedValidDurSum) + ' / ' + fmtFull(agg.speedSampleCount) + ' 条') : 'Σdur / 有效样本数',
      hasSamples ? ('Σdur ' + fmtFull(agg.speedValidDurSum) + ' s / ' + fmtFull(agg.speedSampleCount) + ' 条') : 'Σdur / 有效样本数'
    );

    dom.speedValCoverage.textContent = agg.reqCount > 0 ? agg.speedCoverage.toFixed(1) + '%' : '0.0%';
    setSubText(dom.speedSubCoverage, fmtFull(agg.speedSampleCount) + ' / ' + fmtFull(agg.reqCount) + ' 次请求');

    renderSpeedCharts(agg, widths);
  }

  function buildServerModelSpeedItems(list) {
    var fmtSpeed = App.fmtSpeed;
    var fmtFull = App.fmtFull;
    var items = [];
    var hasAnySamples = false;
    for (var i = 0; i < list.length; i++) {
      var sm = list[i];
      var cnt = Number(sm.speed_samples) || 0;
      if (!(cnt > 0)) continue;
      hasAnySamples = true;
      if (cnt < 10 || sm.p50_speed === null || sm.p50_speed === undefined) continue;
      var sp50 = Number(sm.p50_speed);
      var sp90 = sm.p90_speed !== null && sm.p90_speed !== undefined ? Number(sm.p90_speed) : null;
      var sw = sm.weighted_speed !== null && sm.weighted_speed !== undefined ? Number(sm.weighted_speed) : null;
      items.push({
        key: Number(sm.model_idx),
        name: String(sm.name || 'unknown'),
        value: sp50,
        sub: '均速 ' + fmtSpeed(sw) + ' · P90 ' + fmtSpeed(sp90) + ' · ' + fmtFull(cnt) + ' 样本'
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
    var fmtSpeed = App.fmtSpeed;
    var fmtFull = App.fmtFull;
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
        sub: '均速 ' + fmtSpeed(qStats.weighted) + ' · P90 ' + fmtSpeed(qStats.p90) + ' · ' + fmtFull(qStats.samples) + ' 样本'
      });
    }
    items.sort(function (a, b) { return b.value - a.value; });
    d.modelSpeedItems = { items: items.slice(0, 10), eligible: items.length, hasAnySamples: hasAnySamples };
    return d.modelSpeedItems;
  }

  function pushSpeedPercentiles(res, arr) {
    if (!arr || !arr.length) {
      res.p50.push(null);
      res.p90.push(null);
      return;
    }
    var sArr = App.sortNumeric(arr);
    res.p50.push(App.calcPercentile(sArr, 0.5));
    res.p90.push(App.calcPercentile(sArr, 0.9));
  }

  function buildIntradaySpeedTrend(res, agg, id) {
    if (id.mode === 'rolling24h') {
      res.title = '输出速度趋势（近 24 小时）';
      res.sub = '近 24 小时按小时统计 P50 与 P90（' + id.rangeStr + '，tok/s）';
    } else if (id.mode === 'today' && id.bucketMin < 60) {
      res.title = '输出速度趋势（按 ' + id.bucketMin + ' 分钟）';
      res.sub = '按每 ' + id.bucketMin + ' 分钟统计 P50 与 P90（' + agg.singleDayDate + ' ' + id.rangeStr + '，tok/s）';
    } else if (id.mode === 'today') {
      res.title = '输出速度趋势（按小时）';
      res.sub = '按本地小时统计 P50 与 P90（' + agg.singleDayDate + ' ' + id.rangeStr + '，tok/s）';
    } else {
      res.title = '输出速度趋势（按小时）';
      res.sub = '按本地小时统计 P50 与 P90（' + (agg.singleDayDate || '单日') + '，tok/s）';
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
    var res = { title: '输出速度趋势', sub: 'P50 与 P90 输出速度（tok/s）', labels: [], tooltipLabels: null, p50: [], p90: [] };
    if (agg.intraday) {
      d.speedTrend = buildIntradaySpeedTrend(res, agg, agg.intraday);
      return d.speedTrend;
    }

    var keys = agg.dailyKeys;
    if (!keys.length || agg.speedSampleCount === 0) {
      d.speedTrend = res;
      return res;
    }
    var axisStart = keys[0];
    var axisEnd = keys[keys.length - 1];
    var spanDays = App.diffNaturalDays(axisStart, axisEnd);
    var crossYear = axisStart.slice(0, 4) !== axisEnd.slice(0, 4);

    if (spanDays > 60) {
      res.title = '输出速度趋势（按周）';
      res.sub = '跨度 ' + spanDays + ' 天 · 按自然周聚合 P50 / P90（tok/s）';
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
      res.sub = '按本地自然日统计 P50 / P90（共 ' + keys.length + ' 天，tok/s）';
      for (var k = 0; k < keys.length; k++) {
        res.labels.push(crossYear ? keys[k] : keys[k].slice(5));
        pushSpeedPercentiles(res, agg.dailySpeedMap.get(keys[k]));
      }
    }
    d.speedTrend = res;
    return res;
  }

  function resolveSpeedModelColWidths(w, useTwoCols, wasSingle, vw) {
    var colGap = vw <= 1200 ? 20 : 28;
    var w1 = (w && w.chartSpeedModels) || 0;
    var w2 = (w && w.chartSpeedModels2) || 0;
    var fullW = (w && w.chartWorkspaces) || 0;
    var col1W;
    var col2W;
    if (useTwoCols) {
      if (!wasSingle && w1 > 0 && w2 > 0) {
        col1W = w1;
        col2W = w2;
      } else {
        var baseFull = (wasSingle && w1 > 0) ? w1 : (fullW || w1);
        if (baseFull > 0) {
          col1W = vw <= 760 ? baseFull : Math.max(280, Math.floor((baseFull - colGap) / 2));
          col2W = col1W;
        }
      }
      return { col1W: col1W, col2W: col2W };
    }
    if (wasSingle && w1 > 0) col1W = w1;
    else if (fullW > 0) col1W = fullW;
    else if (w1 > 0 && w2 > 0) col1W = vw <= 760 ? w1 : (w1 + w2 + colGap);
    else if (w1 > 0) col1W = vw <= 760 ? w1 : (w1 * 2 + colGap);
    return { col1W: col1W, col2W: col2W };
  }

  function renderSpeedModelHBarPair(C, ms, grid, useTwoCols, colW, sem, fmtSpeed) {
    var half = Math.ceil(ms.items.length / 2);
    if (dom.speedModelsSub) {
      dom.speedModelsSub.textContent = ms.eligible > ms.items.length
        ? '按 P50 降序 · 前 ' + ms.items.length + ' / ' + ms.eligible + ' 个模型（样本 ≥ 10）· 悬停查看均速与样本数'
        : '按 P50 降序（样本 ≥ 10）· 悬停查看均速与样本数';
    }
    if (grid && grid.classList) grid.classList.toggle('is-single', !useTwoCols);
    if (dom.chartSpeedModels2) dom.chartSpeedModels2.hidden = !useTwoCols;

    var baseOpts = {
      format: fmtSpeed, tooltipFormat: fmtSpeed, metricLabel: 'P50 速度',
      color: sem.accent, maxValue: ms.items.length ? ms.items[0].value : 0
    };
    C.hBar(dom.chartSpeedModels, Object.assign({}, baseOpts, {
      items: useTwoCols ? ms.items.slice(0, half) : ms.items, rankStart: 1,
      emptyText: ms.hasAnySamples ? '样本不足：每个模型需 ≥ 10 条有效样本' : '暂无有效速度样本',
      width: colW.col1W || undefined
    }));
    if (useTwoCols) {
      C.hBar(dom.chartSpeedModels2, Object.assign({}, baseOpts, {
        items: ms.items.slice(half), rankStart: half + 1, width: colW.col2W || undefined
      }));
    } else if (dom.chartSpeedModels2) {
      dom.chartSpeedModels2.textContent = '';
    }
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
    var fmtSpeed = App.fmtSpeed;
    var chartH = App.SPEED_CHART_HEIGHT;
    var trend = getSpeedTrendData(agg);
    var ms = getModelSpeedItems(agg);
    var useTwoCols = ms.items.length > 5 && Boolean(dom.chartSpeedModels2);
    var colW = resolveSpeedModelColWidths(w, useTwoCols, wasSingle, vw);

    dom.speedTrendTitle.textContent = trend.title;
    dom.speedTrendSub.textContent = trend.sub;
    C.line(dom.chartSpeedTrend, {
      labels: trend.labels, tooltipLabels: trend.tooltipLabels || undefined,
      series: trend.labels.length ? [
        { name: 'P50 速度', color: sem.speedA, values: trend.p50 },
        { name: 'P90 速度', color: sem.speedB, values: trend.p90 }
      ] : [],
      format: App.fmtSpeedAxis, tooltipFormat: fmtSpeed, connectNulls: true,
      ensureLastTick: Boolean(agg.intraday && agg.intraday.mode === 'today'),
      height: chartH, emptyText: '暂无有效速度样本', width: w.chartSpeedTrend || undefined
    });

    var hasSamples = agg.speedSampleCount > 0;
    C.bar(dom.chartSpeedHist, {
      labels: hasSamples ? App.SPEED_BIN_LABELS : [], values: hasSamples ? agg.speedBins : [],
      color: sem.accent, format: C.fmt, metricLabel: '请求数', unit: '次',
      integerTicks: true, compactLabels: true, height: chartH, emptyText: '暂无有效速度样本',
      width: w.chartSpeedHist || undefined
    });

    renderSpeedModelHBarPair(C, ms, grid, useTwoCols, colW, sem, fmtSpeed);
  }

  App.renderSpeedSection = renderSpeedSection;
  App.getModelSpeedItems = getModelSpeedItems;
  App.getSpeedTrendData = getSpeedTrendData;
  App.renderSpeedCharts = renderSpeedCharts;
})(typeof window !== 'undefined' ? window : globalThis);
