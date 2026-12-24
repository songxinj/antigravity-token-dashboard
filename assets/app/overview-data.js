/* Antigravity Token Dashboard - Overview View Data Derivation (Trend, Donut, Workspaces, Heatmap) */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function populateIntradayTrendData(res, agg, id) {
    if (id.mode === 'rolling24h') {
      res.title = '近 24 小时 Token 趋势';
      res.sub = '近 24 小时按小时堆叠展示（' + id.rangeStr + '）';
      res.cumSub = '近 24 小时累计 Token 曲线（' + id.rangeStr + '）';
    } else if (id.mode === 'today' && id.bucketMin < 60) {
      res.title = '今日 Token 趋势';
      res.sub = '按每 ' + id.bucketMin + ' 分钟堆叠展示输入、缓存读取与输出（' + agg.singleDayDate + ' ' + id.rangeStr + '）';
      res.cumSub = '按每 ' + id.bucketMin + ' 分钟累计 Token 曲线（' + agg.singleDayDate + ' ' + id.rangeStr + '）';
    } else if (id.mode === 'today') {
      res.title = '今日 Token 趋势';
      res.sub = '按本地小时堆叠展示输入、缓存读取与输出（' + agg.singleDayDate + ' ' + id.rangeStr + '）';
      res.cumSub = '按本地小时累计 Token 曲线（' + agg.singleDayDate + ' ' + id.rangeStr + '）';
    } else {
      res.title = '每小时 Token 趋势';
      res.sub = '按本地小时堆叠展示输入、缓存读取与输出（' + (agg.singleDayDate || '单日') + '）';
      res.cumSub = '按本地小时累计 Token 曲线（' + (agg.singleDayDate || '单日') + '）';
    }
    if (agg.reqCount === 0) return res;

    res.labels = id.labels.slice();
    res.tooltipLabels = id.tooltipLabels !== id.labels ? id.tooltipLabels.slice() : null;
    var runIntra = 0;
    for (var si = 0; si < id.slots.length; si++) {
      var sVal = id.slots[si];
      res.input.push(sVal.input);
      res.cache.push(sVal.cache_read);
      res.output.push(sVal.output);
      runIntra += sVal.input + sVal.cache_read + sVal.output;
      res.cumTotal.push(runIntra);
    }
    return res;
  }

  function populateWeeklyTrendData(res, agg, axisStart, axisEnd, spanDays, crossYear) {
    res.title = '每周 Token 趋势';
    res.sub = '跨度 ' + spanDays + ' 天，自动按自然周聚合';
    res.cumSub = '跨度 ' + spanDays + ' 天，按自然周累计 Token 曲线';
    var weekMap = new Map();
    agg.dailyMap.forEach(function (day, dayKey) {
      var wk = App.getMondayKey(dayKey);
      var cur = weekMap.get(wk);
      if (!cur) { cur = { input: 0, cache_read: 0, output: 0 }; weekMap.set(wk, cur); }
      cur.input += day.input;
      cur.cache_read += day.cache_read;
      cur.output += day.output;
    });
    var weeks = App.buildWeekKeys(axisStart, axisEnd);
    var runWk = 0;
    for (var w = 0; w < weeks.length; w++) {
      var wv = weekMap.get(weeks[w]);
      var wi = wv ? wv.input : 0;
      var wc = wv ? wv.cache_read : 0;
      var wo = wv ? wv.output : 0;
      res.labels.push((crossYear ? weeks[w] : weeks[w].slice(5)) + ' 周');
      res.input.push(wi);
      res.cache.push(wc);
      res.output.push(wo);
      runWk += wi + wc + wo;
      res.cumTotal.push(runWk);
    }
    return res;
  }

  function populateMultiDayTrendData(res, agg, keys) {
    var axisStart = keys[0];
    var axisEnd = keys[keys.length - 1];
    var spanDays = App.diffNaturalDays(axisStart, axisEnd);
    var crossYear = axisStart.slice(0, 4) !== axisEnd.slice(0, 4);
    if (spanDays > 120) return populateWeeklyTrendData(res, agg, axisStart, axisEnd, spanDays, crossYear);

    res.sub = '按本地自然日堆叠展示输入、缓存读取与输出（共 ' + keys.length + ' 天）';
    res.cumSub = '按本地自然日累计 Token 曲线（共 ' + keys.length + ' 天）';
    var runDay = 0;
    for (var i = 0; i < keys.length; i++) {
      var dv = agg.dailyMap.get(keys[i]);
      var di = dv ? dv.input : 0;
      var dc = dv ? dv.cache_read : 0;
      var doOut = dv ? dv.output : 0;
      res.labels.push(crossYear ? keys[i] : keys[i].slice(5));
      res.input.push(di);
      res.cache.push(dc);
      res.output.push(doOut);
      runDay += di + dc + doOut;
      res.cumTotal.push(runDay);
    }
    return res;
  }

  function getTrendData(agg) {
    var d = agg.derived;
    if (d.trend) return d.trend;
    var res = {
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
    if (agg.intraday) {
      d.trend = populateIntradayTrendData(res, agg, agg.intraday);
      return d.trend;
    }
    if (!agg.dailyKeys.length) {
      d.trend = res;
      return res;
    }
    d.trend = populateMultiDayTrendData(res, agg, agg.dailyKeys);
    return d.trend;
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

  function formatShareShort(part, total) {
    if (!total || !(part > 0)) return '0.0%';
    var p = (part / total) * 100;
    return p < 0.1 ? '<0.1%' : p.toFixed(1) + '%';
  }

  function getWorkspaceItems(agg) {
    var d = agg.derived;
    if (d.wsItems) return d.wsItems;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var grand = agg.totalTokens;
    d.wsItems = Array.from(agg.wsMap.entries())
      .map(function (entry) {
        return {
          key: entry[0],
          name: entry[0],
          path: entry[1].path || '',
          value: entry[1].total,
          requests: entry[1].requests,
          convs: entry[1].rootSet.size,
          share: formatShareShort(entry[1].total, grand),
          sub: fmtCompact(entry[1].requests) + ' 次 · ' + fmtFull(entry[1].rootSet.size) + ' 会话'
        };
      })
      .filter(function (item) { return item.value > 0; })
      .sort(function (a, b) { return b.value - a.value; });
    return d.wsItems;
  }

  function buildHeatPeriodsSummary(hrSums, total) {
    var HEAT_PERIODS = App.HEAT_PERIODS;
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
        share: formatShareShort(sum, total),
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
  App.formatShareShort = formatShareShort;
  App.getWorkspaceItems = getWorkspaceItems;
  App.getHeatmapInsights = getHeatmapInsights;
})(typeof window !== 'undefined' ? window : globalThis);
