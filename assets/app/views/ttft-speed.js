/* Antigravity Token Dashboard - TTFT Section Stats, Charts & Model Latency Ranking */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;
  var TTFT_PANEL_CHART_HEIGHT = 206;

  function fmtTtftVal(sec) {
    if (typeof App.formatTtft === 'function') return App.formatTtft(sec);
    if (!(sec > 0)) return '—';
    if (sec < 0.001) return '<1 ms';
    return sec < 1 ? Math.round(sec * 1000) + ' ms' : sec.toFixed(2) + ' s';
  }

  function formatTtftAxis(sec) {
    if (!isFinite(sec) || sec < 0) return '';
    if (sec === 0) return '0s';
    if (sec < 1) return Math.round(sec * 1000) + 'ms';
    var rounded = Math.round(sec * 10) / 10;
    return (Math.abs(rounded - Math.round(rounded)) < 1e-6 ? String(Math.round(rounded)) : rounded.toFixed(1)) + 's';
  }

  function getElById(id) {
    return (typeof document !== 'undefined' && typeof document.getElementById === 'function')
      ? document.getElementById(id)
      : null;
  }

  function clampPct(val) {
    var n = Number(val);
    if (!isFinite(n) || n <= 0) return 0;
    return n >= 100 ? 100 : n;
  }

  function renderTtftAvgAndCoverage(agg, hasTtft, count, reqCount, cov, avgVal) {
    var fmtFull = App.fmtFull;
    var setSubText = App.setSubText;
    if (dom.speedValTtftAvg) {
      var hasAvg = hasTtft && avgVal !== null && avgVal > 0;
      dom.speedValTtftAvg.textContent = hasAvg ? fmtTtftVal(avgVal) : '—';
      if (dom.speedValTtftAvg.classList) dom.speedValTtftAvg.classList.toggle('is-muted', !hasAvg);
      dom.speedValTtftAvg.title = hasAvg
        ? ('平均首字等待 ' + fmtTtftVal(avgVal) +
          (agg.ttftValidSum > 0 ? ('（累计 ' + App.fmtDuration(agg.ttftValidSum) + ' / ' + fmtFull(count) + ' 条）') : ''))
        : '当前筛选范围暂无首 Token 计时样本';
    }
    if (dom.speedSubTtftAvg) {
      var hasSum = hasTtft && agg.ttftValidSum > 0;
      var avgSub = hasSum
        ? ('累计等待 ' + App.fmtDuration(agg.ttftValidSum) + ' · ' + fmtFull(count) + ' 样本')
        : (hasTtft ? ('覆盖 ' + cov.toFixed(1) + '% · ' + fmtFull(count) + ' / ' + fmtFull(reqCount) + ' 次') : '暂无首 Token 计时');
      var avgSubTitle = hasTtft
        ? ('首字计时覆盖率 ' + cov.toFixed(1) + '%（' + fmtFull(count) + ' / ' + fmtFull(reqCount) + ' 次请求）' +
          (hasSum ? (' · 累计等待 ' + fmtFull(agg.ttftValidSum) + ' s') : ''))
        : '暂无首 Token 计时';
      setSubText(dom.speedSubTtftAvg, avgSub, avgSubTitle);
    }
    var covValEl = getElById('speedValTtftCov');
    var covBarEl = getElById('speedTtftCovBar');
    var covSubEl = getElById('speedSubTtftCov');
    if (covValEl) covValEl.textContent = reqCount > 0 ? cov.toFixed(1) + '%' : '0.0%';
    if (covBarEl && covBarEl.style) covBarEl.style.width = (reqCount > 0 ? clampPct(cov) : 0).toFixed(1) + '%';
    if (covSubEl) {
      setSubText(
        covSubEl,
        hasTtft ? (fmtFull(count) + ' / ' + fmtFull(reqCount) + ' 次原生首字') : '需有效输出与原生计时',
        hasTtft ? ('具备有效输出与原生首字计时 ' + fmtFull(count) + ' / ' + fmtFull(reqCount) + ' 次；纯工具调用、空输出与旧日志自动剔除') : '需有效输出与原生计时'
      );
    }
  }

  function renderTtftStats(agg) {
    if (!dom.speedValTtftP50 && !dom.speedValTtftP90 && !dom.speedValTtftAvg) return;
    var fmtFull = App.fmtFull;
    var count = Number(agg.ttftSamples) || 0;
    var hasTtft = count > 0 && agg.ttftP50 > 0;
    var reqCount = Number(agg.reqCount) || 0;
    var cov = (agg.ttftCoverage !== undefined && isFinite(agg.ttftCoverage))
      ? agg.ttftCoverage
      : (reqCount > 0 ? (count / reqCount) * 100 : 0);
    var avgVal = (agg.ttftAvg !== undefined && agg.ttftAvg !== null && isFinite(agg.ttftAvg))
      ? agg.ttftAvg
      : (count > 0 && agg.ttftValidSum > 0 ? agg.ttftValidSum / count : null);

    if (dom.speedValTtftP50) {
      dom.speedValTtftP50.textContent = hasTtft ? fmtTtftVal(agg.ttftP50) : '—';
      if (dom.speedValTtftP50.classList) dom.speedValTtftP50.classList.toggle('is-muted', !hasTtft);
      dom.speedValTtftP50.title = hasTtft
        ? ('首字中位数 ' + fmtTtftVal(agg.ttftP50) + '（一半请求在此时间内出首字，基于 ' + fmtFull(count) + ' 条有效首字计时）')
        : '当前筛选范围暂无首 Token 计时样本';
    }
    if (dom.speedSubTtftP50) {
      App.setSubText(
        dom.speedSubTtftP50,
        hasTtft ? ('一半请求在此时间内出首字 · ' + fmtFull(count) + ' 条样本') : '一半请求在此时间内出首字'
      );
    }
    if (dom.speedValTtftP90) {
      var hasP90 = hasTtft && agg.ttftP90 > 0;
      dom.speedValTtftP90.textContent = hasP90 ? fmtTtftVal(agg.ttftP90) : '—';
      if (dom.speedValTtftP90.classList) dom.speedValTtftP90.classList.toggle('is-muted', !hasP90);
      dom.speedValTtftP90.title = hasP90
        ? ('慢响上限 (P90) ' + fmtTtftVal(agg.ttftP90) + '（90% 有效请求首字等待不超过此值）')
        : '当前筛选范围暂无首 Token 计时样本';
    }
    if (dom.speedSubTtftP90) App.setSubText(dom.speedSubTtftP90, '90% 请求首字 ≤ 此值');
    renderTtftAvgAndCoverage(agg, hasTtft, count, reqCount, cov, avgVal);
  }

  function pushTtftPercentiles(res, arr) {
    if (!arr || !arr.length) {
      res.p50.push(null);
      res.p90.push(null);
      return;
    }
    var sArr = App.sortNumeric(arr);
    res.p50.push(App.calcPercentile(sArr, 0.5));
    res.p90.push(App.calcPercentile(sArr, 0.9));
  }

  function buildIntradayTtftTrend(res, agg, id) {
    if (id.mode === 'rolling24h') {
      res.title = '首字延迟趋势（近 24 小时）';
      res.sub = '近 24 小时按小时统计中位数 / P90（' + id.rangeStr + '，越低越快）';
    } else if (id.mode === 'today' && id.bucketMin < 60) {
      res.title = '首字延迟趋势（按 ' + id.bucketMin + ' 分钟）';
      res.sub = '按每 ' + id.bucketMin + ' 分钟统计中位数 / P90（' + agg.singleDayDate + ' ' + id.rangeStr + '，越低越快）';
    } else if (id.mode === 'today') {
      res.title = '首字延迟趋势（按小时）';
      res.sub = '按本地小时统计中位数 / P90（' + agg.singleDayDate + ' ' + id.rangeStr + '，越低越快）';
    } else {
      res.title = '首字延迟趋势（按小时）';
      res.sub = '按本地小时统计中位数 / P90（' + (agg.singleDayDate || '单日') + '，越低越快）';
    }
    if (!agg.ttftSamples || !Array.isArray(id.ttfts)) return res;
    res.labels = id.labels.slice();
    res.tooltipLabels = id.tooltipLabels !== id.labels ? id.tooltipLabels.slice() : null;
    for (var si = 0; si < id.ttfts.length; si++) pushTtftPercentiles(res, id.ttfts[si]);
    return res;
  }

  function buildMultidayTtftTrend(res, agg, keys) {
    var axisStart = keys[0];
    var axisEnd = keys[keys.length - 1];
    var spanDays = App.diffNaturalDays(axisStart, axisEnd);
    var crossYear = axisStart.slice(0, 4) !== axisEnd.slice(0, 4);
    if (spanDays > 60) {
      res.title = '首字延迟趋势（按周）';
      res.sub = '跨度 ' + spanDays + ' 天 · 按自然周聚合中位数 / P90（越低越快）';
      var weekMap = new Map();
      agg.dailyTtftMap.forEach(function (arr, dayKey) {
        var wk = App.getMondayKey(dayKey);
        var cur = weekMap.get(wk);
        if (!cur) { cur = []; weekMap.set(wk, cur); }
        for (var i = 0; i < arr.length; i++) cur.push(arr[i]);
      });
      var weeks = App.buildWeekKeys(axisStart, axisEnd);
      for (var w = 0; w < weeks.length; w++) {
        res.labels.push((crossYear ? weeks[w] : weeks[w].slice(5)) + ' 周');
        pushTtftPercentiles(res, weekMap.get(weeks[w]));
      }
      return res;
    }
    res.sub = '按本地自然日统计中位数 / P90（共 ' + keys.length + ' 天，越低越快）';
    res.tooltipLabels = keys.slice();
    for (var k = 0; k < keys.length; k++) {
      res.labels.push(crossYear ? keys[k] : keys[k].slice(5));
      pushTtftPercentiles(res, agg.dailyTtftMap.get(keys[k]));
    }
    return res;
  }

  function getTtftTrendData(agg) {
    var d = agg.derived || (agg.derived = {});
    if (d.ttftTrend) return d.ttftTrend;
    if (agg.ttftTrend && Array.isArray(agg.ttftTrend.labels)) {
      d.ttftTrend = {
        title: agg.ttftTrend.title || '首字延迟趋势',
        sub: agg.ttftTrend.sub || agg.ttftTrend.subtitle || '中位数 / P90（越低越快）',
        labels: agg.ttftTrend.labels,
        tooltipLabels: agg.ttftTrend.tooltipLabels || agg.ttftTrend.tooltip_labels || null,
        p50: Array.isArray(agg.ttftTrend.p50) ? agg.ttftTrend.p50 : [],
        p90: Array.isArray(agg.ttftTrend.p90) ? agg.ttftTrend.p90 : []
      };
      return d.ttftTrend;
    }
    var res = { title: '首字延迟趋势', sub: '中位数 / P90（越低越快）', labels: [], tooltipLabels: null, p50: [], p90: [] };
    if (agg.intraday) {
      d.ttftTrend = buildIntradayTtftTrend(res, agg, agg.intraday);
      return d.ttftTrend;
    }
    var keys = Array.isArray(agg.dailyKeys) ? agg.dailyKeys : [];
    if (!keys.length || !agg.ttftSamples || !agg.dailyTtftMap) {
      d.ttftTrend = res;
      return res;
    }
    d.ttftTrend = buildMultidayTtftTrend(res, agg, keys);
    return d.ttftTrend;
  }

  function buildServerModelTtftItems(list) {
    var fmtCompact = App.fmtCompact;
    var items = [];
    var hasAnySamples = false;
    for (var i = 0; i < list.length; i++) {
      var sm = list[i];
      var cnt = Number(sm.ttft_samples) || 0;
      if (!(cnt > 0)) continue;
      hasAnySamples = true;
      if (cnt < 10 || sm.p50_ttft_s === null || sm.p50_ttft_s === undefined || !(Number(sm.p50_ttft_s) > 0)) continue;
      var tp50 = Number(sm.p50_ttft_s);
      var tp90 = (sm.p90_ttft_s !== null && sm.p90_ttft_s !== undefined) ? Number(sm.p90_ttft_s) : null;
      var tavg = (sm.avg_ttft_s !== null && sm.avg_ttft_s !== undefined) ? Number(sm.avg_ttft_s) : null;
      items.push({
        key: Number(sm.model_idx),
        name: String(sm.name || 'unknown'),
        value: tp50,
        sub: '平均 ' + fmtTtftVal(tavg) + ' · 慢响 ' + fmtTtftVal(tp90) + ' · ' + fmtCompact(cnt) + ' 样本'
      });
    }
    // 首字延迟越低越快，按 P50 升序排列
    items.sort(function (a, b) { return a.value - b.value || a.key - b.key; });
    return { items: items.slice(0, 10), eligible: items.length, hasAnySamples: hasAnySamples };
  }

  function getModelTtftItems(agg) {
    var d = agg.derived || (agg.derived = {});
    if (d.modelTtftItems) return d.modelTtftItems;
    if (Array.isArray(agg.serverModelsSummary)) {
      d.modelTtftItems = buildServerModelTtftItems(agg.serverModelsSummary);
      return d.modelTtftItems;
    }
    var models = state.raw ? state.raw.models : [];
    var modelTtfts = agg.modelTtfts || [];
    var fmtCompact = App.fmtCompact;
    var items = [];
    var hasAnySamples = false;
    for (var mi = 0; mi < models.length; mi++) {
      var mt = modelTtfts[mi];
      var arr = mt && Array.isArray(mt.values) ? mt.values : (Array.isArray(mt) ? mt : null);
      if (!arr || !arr.length) continue;
      hasAnySamples = true;
      if (arr.length < 10) continue;
      var sorted = App.sortNumeric(arr);
      var tp50 = App.calcPercentile(sorted, 0.5);
      var tp90 = App.calcPercentile(sorted, 0.9);
      var sum = 0;
      for (var j = 0; j < arr.length; j++) sum += arr[j];
      var tavg = sum / arr.length;
      if (!(tp50 > 0)) continue;
      items.push({
        key: mi,
        name: String(models[mi] || 'unknown'),
        value: tp50,
        sub: '平均 ' + fmtTtftVal(tavg) + ' · 慢响 ' + fmtTtftVal(tp90) + ' · ' + fmtCompact(arr.length) + ' 样本'
      });
    }
    items.sort(function (a, b) { return a.value - b.value || a.key - b.key; });
    d.modelTtftItems = { items: items.slice(0, 10), eligible: items.length, hasAnySamples: hasAnySamples };
    return d.modelTtftItems;
  }

  function renderTtftCharts(agg, w, sem, C, heightOverride) {
    var chartH = heightOverride || Math.min(App.SPEED_CHART_HEIGHT || TTFT_PANEL_CHART_HEIGHT, TTFT_PANEL_CHART_HEIGHT);
    var trend = getTtftTrendData(agg);
    if (dom.ttftTrendTitle) dom.ttftTrendTitle.textContent = trend.title;
    if (dom.ttftTrendSub) dom.ttftTrendSub.textContent = String(trend.sub || '').replace(/ ?P50/g, '中位数');

    if (dom.chartTtftTrend) {
      var hasSeries = trend.labels.length > 0 && trend.p50.some(function (v) { return v != null; });
      var series = [];
      if (hasSeries) {
        series.push({ name: '中位数', color: sem.accent, values: trend.p50 });
        if (Array.isArray(trend.p90) && trend.p90.length === trend.labels.length) {
          series.push({ name: '90 分位 (P90)', color: sem.output, values: trend.p90 });
        }
      }
      C.line(dom.chartTtftTrend, {
        labels: hasSeries ? trend.labels : [],
        tooltipLabels: (hasSeries && trend.tooltipLabels) ? trend.tooltipLabels : undefined,
        series: series,
        format: formatTtftAxis,
        tooltipFormat: fmtTtftVal,
        connectNulls: true,
        ensureLastTick: Boolean(agg.intraday && agg.intraday.mode === 'today'),
        height: chartH,
        emptyText: '暂无首 Token 计时样本',
        width: (w && w.chartTtftTrend) || undefined
      });
    }

    if (dom.chartTtftHist) {
      var bins = Array.isArray(agg.ttftBins) && agg.ttftBins.length === 6 ? agg.ttftBins : [0, 0, 0, 0, 0, 0];
      var hasHist = (Number(agg.ttftSamples) || 0) > 0 && bins.some(function (n) { return n > 0; });
      C.bar(dom.chartTtftHist, {
        labels: hasHist ? (App.TTFT_BIN_LABELS || ['<1s', '1–2s', '2–5s', '5–10s', '10–20s', '20s+']) : [],
        values: hasHist ? bins : [],
        color: sem.accent,
        format: C.fmt,
        metricLabel: '请求数',
        unit: '次',
        integerTicks: true,
        compactLabels: true,
        height: chartH,
        emptyText: '暂无首 Token 计时样本',
        width: (w && w.chartTtftHist) || undefined
      });
    }
  }

  App.formatTtftAxis = formatTtftAxis;
  App.renderTtftStats = renderTtftStats;
  App.getTtftTrendData = getTtftTrendData;
  App.getModelTtftItems = getModelTtftItems;
  App.renderTtftCharts = renderTtftCharts;
})(typeof window !== 'undefined' ? window : globalThis);
