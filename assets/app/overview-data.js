/* Antigravity Token Dashboard - Overview View Data Derivation (Trend, Donut, Workspaces, Heatmap) */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function getTrendData(agg) {
    var d = agg && agg.derived;
    if (d && d.trend) return d.trend;
    var empty = {
      title: '每日 Token 趋势',
      sub: '按本地自然日堆叠展示输入、缓存读取与输出',
      cumSub: '按本地自然日累计 Token 曲线',
      labels: [],
      tooltipLabels: null,
      input: [],
      cache: [],
      output: [],
      cumTotal: []
    };
    if (d) d.trend = empty;
    return empty;
  }

  function getDonutBaseItems(agg) {
    var d = agg.derived;
    if (d.donut) return d.donut;
    var state = App.state;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var models = state.raw ? state.raw.models : [];
    var rawItems = [];
    for (var i = 0; i < models.length; i++) {
      var val = agg.modelTotals[i] || 0;
      if (!(val > 0)) continue;
      var reqs = agg.modelReqs ? (agg.modelReqs[i] || 0) : 0;
      var mInp = agg.modelInput ? (agg.modelInput[i] || 0) : 0;
      var mCache = agg.modelCache ? (agg.modelCache[i] || 0) : 0;
      var nonOut = mInp + mCache;
      var cacheHit = nonOut > 0 ? ((mCache / nonOut) * 100).toFixed(1) + '%' : '0.0%';
      var reqTxt = reqs >= 100000 ? fmtCompact(reqs) : fmtFull(reqs);
      rawItems.push({
        key: i,
        name: String(models[i] || 'unknown'),
        value: val,
        sub: reqTxt + ' 次请求 · 缓存命中 ' + cacheHit
      });
    }
    rawItems.sort(function (a, b) { return b.value - a.value; });
    var items = rawItems.length <= 9 ? rawItems.slice() : rawItems.slice(0, 8);
    var otherSum = 0;
    var otherCount = 0;
    var otherKeys = [];
    for (var k = 8; rawItems.length > 9 && k < rawItems.length; k++) {
      otherSum += rawItems[k].value;
      otherCount += 1;
      otherKeys.push(rawItems[k].key);
    }
    if (otherSum > 0) {
      items.push({ key: null, name: '其他 ' + otherCount + ' 个模型', value: otherSum, isOther: true, otherKeys: otherKeys });
    }
    d.donut = { items: items, activeCount: rawItems.length };
    return d.donut;
  }

  function getWorkspaceItems(agg) {
    var d = agg && agg.derived;
    if (d && Array.isArray(d.wsItems)) return d.wsItems;
    if (d) d.wsItems = [];
    return [];
  }

  function buildHeatPeriodsSummary(hrSums, total) {
    var HEAT_PERIODS = App.HEAT_PERIODS;
    var fmtShare = App.formatSharePctShort;
    var bestIdx = 0;
    var bestVal = -1;
    var periods = [];
    for (var pi = 0; pi < HEAT_PERIODS.length; pi++) {
      var p = HEAT_PERIODS[pi];
      var sum = 0;
      for (var ph = p.start; ph <= p.end; ph++) sum += hrSums[ph];
      if (sum > bestVal) {
        bestVal = sum;
        bestIdx = pi;
      }
      periods.push({
        name: p.name,
        range: p.range,
        val: sum,
        pctNum: total > 0 ? (sum / total) * 100 : 0,
        share: fmtShare(sum, total),
        isDom: false
      });
    }
    if (periods[bestIdx] && total > 0) periods[bestIdx].isDom = true;
    return { periods: periods, best: periods[bestIdx] };
  }

  function computeHeatmapInsightsFromMatrix(heat) {
    var WEEKDAY_LABELS = App.WEEKDAY_LABELS;
    var pad2 = App.pad2;
    var total = 0;
    var maxCellVal = 0;
    var maxCellWd = 0;
    var maxCellHr = 0;
    var wdSums = [0, 0, 0, 0, 0, 0, 0];
    var hrSums = new Array(24).fill(0);

    for (var w = 0; w < 7; w++) {
      var row = (heat && heat[w]) || [];
      for (var h = 0; h < 24; h++) {
        var v = row[h] || 0;
        total += v;
        wdSums[w] += v;
        hrSums[h] += v;
        if (v > maxCellVal) { maxCellVal = v; maxCellWd = w; maxCellHr = h; }
      }
    }
    var peakWd = 0;
    for (var wi = 1; wi < 7; wi++) if (wdSums[wi] > wdSums[peakWd]) peakWd = wi;
    var peakHr = 0;
    var activeHours = 0;
    for (var hi = 0; hi < 24; hi++) {
      if (hrSums[hi] > 0) activeHours += 1;
      if (hrSums[hi] > hrSums[peakHr]) peakHr = hi;
    }
    var ps = buildHeatPeriodsSummary(hrSums, total);
    return {
      total: total, maxCellVal: maxCellVal, maxCellWd: WEEKDAY_LABELS[maxCellWd],
      maxCellHr: pad2(maxCellHr) + ':00', peakHr: pad2(peakHr) + ':00', peakHrVal: hrSums[peakHr],
      peakWd: WEEKDAY_LABELS[peakWd], peakWdIdx: peakWd, peakWdVal: wdSums[peakWd],
      activeHours: activeHours, domName: ps.best.name, domRange: ps.best.range, domVal: ps.best.val, periods: ps.periods
    };
  }

  function getHeatmapInsights(agg, metric) {
    var d = agg.derived;
    if (metric === 'requests') {
      if (d.heatInsightsReqs) return d.heatInsightsReqs;
      var reqMat = (agg.heatmap && agg.heatmap.reqMatrix) || Array.from({ length: 7 }, function () { return new Array(24).fill(0); });
      d.heatInsightsReqs = computeHeatmapInsightsFromMatrix(reqMat);
      return d.heatInsightsReqs;
    }
    if (d.heatInsights) return d.heatInsights;
    var tokMat = (agg.heatmap && agg.heatmap.matrix) || agg.heat;
    d.heatInsights = computeHeatmapInsightsFromMatrix(tokMat);
    return d.heatInsights;
  }

  App.getTrendData = getTrendData;
  App.getDonutBaseItems = getDonutBaseItems;
  App.getWorkspaceItems = getWorkspaceItems;
  App.getHeatmapInsights = getHeatmapInsights;
})(typeof window !== 'undefined' ? window : globalThis);
