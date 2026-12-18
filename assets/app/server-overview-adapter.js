/* Antigravity Token Dashboard - Pure SQLite /api/overview -> Dashboard Aggregate Adapter */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  function formatShareShortLocal(part, total) {
    if (!total || !(part > 0)) return '0.0%';
    var p = (part / total) * 100;
    return p < 0.1 ? '<0.1%' : p.toFixed(1) + '%';
  }

  function countActiveHoursFromMatrix(matrix) {
    if (!Array.isArray(matrix) || matrix.length !== 7) return 0;
    var active = 0;
    for (var h = 0; h < 24; h++) {
      for (var w = 0; w < 7; w++) {
        if (matrix[w] && (Number(matrix[w][h]) || 0) > 0) {
          active += 1;
          break;
        }
      }
    }
    return active;
  }

  function adaptServerHeatmapInsights(hm) {
    if (!hm || !Array.isArray(hm.bands) || !hm.bands.length) return null;
    if (typeof hm.peak_hour !== 'number' || !isFinite(hm.peak_hour)) return null;

    var WEEKDAY_LABELS = App.WEEKDAY_LABELS || ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
    var pad2 = App.pad2;
    var total = Number(hm.total) || 0;
    var maxCellVal = Number(hm.max_val !== undefined ? hm.max_val : hm.peak_val) || 0;
    var maxCellDayIdx = (typeof hm.max_cell_day === 'number' && isFinite(hm.max_cell_day))
      ? hm.max_cell_day
      : (Number(hm.peak_day) || 0);
    var maxCellHrIdx = (typeof hm.max_cell_hour === 'number' && isFinite(hm.max_cell_hour))
      ? hm.max_cell_hour
      : (Number(hm.peak_hour) || 0);
    var maxCellWd = hm.max_cell_day_label || hm.peak_day_label || WEEKDAY_LABELS[maxCellDayIdx] || WEEKDAY_LABELS[0];

    var peakHrIdx = Math.max(0, Math.min(23, Math.floor(Number(hm.peak_hour) || 0)));
    var peakHrVal = Number(hm.peak_hour_total) || 0;
    var busiestDayIdx = Math.max(0, Math.min(6, Math.floor(Number(hm.busiest_day) || 0)));
    var peakWd = hm.busiest_day_label || WEEKDAY_LABELS[busiestDayIdx] || WEEKDAY_LABELS[0];
    var peakWdVal = Number(hm.busiest_day_total) || 0;

    var periods = [];
    var explicitDom = null;
    var bestPeriod = null;
    var bestVal = -1;
    for (var i = 0; i < hm.bands.length; i++) {
      var b = hm.bands[i];
      var bVal = Number(b.total) || 0;
      var item = {
        name: String(b.name || ''),
        range: String(b.range || ''),
        val: bVal,
        pctNum: total > 0 ? (bVal / total) * 100 : 0,
        share: formatShareShortLocal(bVal, total),
        isDom: Boolean(b.is_dominant) && total > 0
      };
      periods.push(item);
      if (item.isDom) {
        explicitDom = item;
      }
      if (bVal > bestVal) {
        bestVal = bVal;
        bestPeriod = item;
      }
    }
    var domPeriod = explicitDom || bestPeriod || (periods.length ? periods[0] : null);

    return {
      total: total,
      maxCellVal: maxCellVal,
      maxCellWd: String(maxCellWd),
      maxCellHr: pad2(Math.max(0, Math.min(23, Math.floor(maxCellHrIdx)))) + ':00',
      peakHr: pad2(peakHrIdx) + ':00',
      peakHrVal: peakHrVal,
      peakWd: String(peakWd),
      peakWdIdx: busiestDayIdx,
      peakWdVal: peakWdVal,
      activeHours: countActiveHoursFromMatrix(hm.matrix),
      domName: domPeriod ? domPeriod.name : '',
      domRange: domPeriod ? domPeriod.range : '',
      domVal: domPeriod ? domPeriod.val : 0,
      periods: periods
    };
  }

  function adaptServerOverviewToAgg(ov) {
    var NO_WS = App.NO_WS;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;

    var kpi = (ov && ov.kpi) || {};
    var totalInput = Number(kpi.input) || 0;
    var totalCache = Number(kpi.cache_read) || 0;
    var totalOutput = Number(kpi.output) || 0;
    var totalTokens = Number(kpi.total) || (totalInput + totalCache + totalOutput);
    var reqCount = Number(kpi.requests) || 0;
    var rootConvCount = Number(kpi.main_convs) || 0;
    var includedSubCount = Number(kpi.merged_subagents) || 0;
    var nonOut = totalInput + totalCache;
    var cacheRate = nonOut > 0 ? totalCache / nonOut : 0;
    var avgPerReq = reqCount > 0 ? totalTokens / reqCount : 0;

    var modelsSummary = (ov && Array.isArray(ov.models_summary)) ? ov.models_summary : [];
    var prevKpi = (ov && ov.prev_kpi) || null;
    var modelsLen = state.raw && Array.isArray(state.raw.models) ? state.raw.models.length : 0;
    for (var mi = 0; mi < modelsSummary.length; mi++) {
      var mIdx0 = Number(modelsSummary[mi].model_idx);
      if (isFinite(mIdx0) && mIdx0 + 1 > modelsLen) modelsLen = mIdx0 + 1;
    }
    if (prevKpi && Array.isArray(prevKpi.by_model)) {
      for (var pmi = 0; pmi < prevKpi.by_model.length; pmi++) {
        var pmIdx0 = Number(prevKpi.by_model[pmi][0]);
        if (isFinite(pmIdx0) && pmIdx0 + 1 > modelsLen) modelsLen = pmIdx0 + 1;
      }
    }

    var modelTotals = new Float64Array(modelsLen);
    var modelReqs = new Uint32Array(modelsLen);
    var modelInput = new Float64Array(modelsLen);
    var modelCache = new Float64Array(modelsLen);
    var modelOutput = new Float64Array(modelsLen);
    for (var m = 0; m < modelsSummary.length; m++) {
      var ms = modelsSummary[m];
      var idx = Number(ms.model_idx);
      if (!isFinite(idx) || idx < 0 || idx >= modelsLen) continue;
      modelTotals[idx] = Number(ms.total) || 0;
      modelReqs[idx] = Number(ms.requests) || 0;
      modelInput[idx] = Number(ms.input) || 0;
      modelCache[idx] = Number(ms.cache_read) || 0;
      modelOutput[idx] = Number(ms.output) || 0;
    }

    var prevSummary = null;
    if (prevKpi) {
      var pInp = Number(prevKpi.input) || 0;
      var pCch = Number(prevKpi.cache_read) || 0;
      var pOut = Number(prevKpi.output) || 0;
      var pTot = Number(prevKpi.total) || (pInp + pCch + pOut);
      var pReq = Number(prevKpi.requests) || 0;
      var pNonOut = pInp + pCch;
      var prevModelInput = new Float64Array(modelsLen);
      var prevModelCache = new Float64Array(modelsLen);
      var prevModelOutput = new Float64Array(modelsLen);
      if (Array.isArray(prevKpi.by_model)) {
        for (var bm = 0; bm < prevKpi.by_model.length; bm++) {
          var tup = prevKpi.by_model[bm];
          if (!Array.isArray(tup) || tup.length < 4) continue;
          var bIdx = Number(tup[0]);
          if (!isFinite(bIdx) || bIdx < 0 || bIdx >= modelsLen) continue;
          prevModelInput[bIdx] = Number(tup[1]) || 0;
          prevModelCache[bIdx] = Number(tup[2]) || 0;
          prevModelOutput[bIdx] = Number(tup[3]) || 0;
        }
      }
      prevSummary = {
        label: String(prevKpi.label || ''),
        rangeText: String(prevKpi.period_desc || prevKpi.rangeText || ''),
        totalInput: pInp,
        totalCache: pCch,
        totalOutput: pOut,
        totalTokens: pTot,
        reqCount: pReq,
        mainConvs: Number(prevKpi.main_convs) || 0,
        cacheRate: pNonOut > 0 ? pCch / pNonOut : 0,
        avgPerReq: pReq > 0 ? pTot / pReq : 0,
        speedWeighted: (prevKpi.weighted_speed !== null && prevKpi.weighted_speed !== undefined && isFinite(Number(prevKpi.weighted_speed)))
          ? Number(prevKpi.weighted_speed)
          : null,
        modelInput: prevModelInput,
        modelCache: prevModelCache,
        modelOutput: prevModelOutput
      };
    }

    // Trend & intraday metadata
    var tr = (ov && ov.trend) || {};
    var trMode = String(tr.mode || 'daily');
    var trStepMin = Number(tr.step_min) || 60;
    var isIntradayMode = trMode === 'rolling24h' || trMode === 'today' || trMode === 'pastDay' || trMode === 'hourly';
    var trLabels = Array.isArray(tr.labels) ? tr.labels : [];
    var trTipLabels = Array.isArray(tr.tooltip_labels) && tr.tooltip_labels.length === trLabels.length
      ? tr.tooltip_labels
      : null;
    var trTitle = trMode === 'rolling24h' ? '近 24 小时 Token 趋势'
      : trMode === 'today' ? '今日 Token 趋势'
      : (trMode === 'pastDay' || trMode === 'hourly') ? '每小时 Token 趋势'
      : trMode === 'weekly' ? '每周 Token 趋势'
      : '每日 Token 趋势';
    var trSub = tr.subtitle ? String(tr.subtitle) : '按本地自然日堆叠展示输入、缓存读取与输出';
    var trCumSub = tr.cum_subtitle
      ? String(tr.cum_subtitle)
      : (tr.subtitle ? String(tr.subtitle).replace(/按小时堆叠展示|堆叠展示输入、缓存读取与输出|堆叠展示/, '累计 Token 曲线') : '累计 Token 曲线');

    var intraday = null;
    var activeBuckets = Number(kpi.active_buckets) || 0;
    if (isIntradayMode) {
      intraday = {
        mode: trMode === 'hourly' ? 'pastDay' : trMode,
        bucketMin: trStepMin,
        labels: trLabels,
        tooltipLabels: trTipLabels || trLabels,
        activeSlots: activeBuckets
      };
    }

    // Sparklines (exact 0..100 cache_rate; server sparklines.cache_rate is already 0..100, never multiply by 100)
    var sp = (ov && ov.sparklines) || {};
    var spLabels = Array.isArray(sp.tooltip_labels) && sp.tooltip_labels.length
      ? sp.tooltip_labels
      : (Array.isArray(sp.labels) ? sp.labels : []);
    var spInput = Array.isArray(sp.input) ? sp.input : [];
    var spCache = Array.isArray(sp.cache_read) ? sp.cache_read : [];
    var spRate = [];
    if (spInput.length === spLabels.length && spCache.length === spLabels.length) {
      for (var sri = 0; sri < spLabels.length; sri++) {
        var siVal = Number(spInput[sri]) || 0;
        var scVal = Number(spCache[sri]) || 0;
        var sDenom = siVal + scVal;
        spRate.push(sDenom > 0 ? Number(((scVal / sDenom) * 100).toFixed(1)) : null);
      }
    } else if (Array.isArray(sp.cache_rate)) {
      spRate = sp.cache_rate.map(function (v) {
        if (v === null || v === undefined || v === '' || !isFinite(Number(v))) return null;
        return Number(Number(v).toFixed(1));
      });
    }

    // Speed summary & speed trend
    var spd = (ov && ov.speed) || {};
    var spdSamples = Number(spd.valid_samples) || 0;
    var spdTotalReq = Number(spd.total_requests) || reqCount;
    var spdOutSum = Number(spd.valid_output) || 0;
    var spdDurSum = Number(spd.total_dur_s) || 0;
    var spdTrend = spd.trend || {};
    var spdTrendMode = String(spdTrend.mode || trMode);
    var spdTrendLabels = Array.isArray(spdTrend.labels) ? spdTrend.labels : [];
    var spdTrendTipLabels = Array.isArray(spdTrend.tooltip_labels) && spdTrend.tooltip_labels.length === spdTrendLabels.length
      ? spdTrend.tooltip_labels
      : null;
    var spdTrendTitle = spdTrendMode === 'rolling24h' ? '输出速度趋势（近 24 小时）'
      : (spdTrendMode === 'today' && trStepMin < 60) ? ('输出速度趋势（按 ' + trStepMin + ' 分钟）')
      : (spdTrendMode === 'today' || spdTrendMode === 'pastDay' || spdTrendMode === 'hourly') ? '输出速度趋势（按小时）'
      : spdTrendMode === 'weekly' ? '输出速度趋势（按周）'
      : '输出速度趋势';

    // Workspaces
    var wsList = (ov && Array.isArray(ov.workspaces)) ? ov.workspaces : [];
    var wsItems = [];
    for (var wi = 0; wi < wsList.length; wi++) {
      var w = wsList[wi];
      var wVal = Number(w.total) || 0;
      if (!(wVal > 0)) continue;
      var wReq = Number(w.requests) || 0;
      var wConvs = Number(w.main_convs) || 0;
      wsItems.push({
        key: String(w.name || NO_WS),
        name: String(w.name || NO_WS),
        path: w.path ? String(w.path) : '',
        value: wVal,
        requests: wReq,
        convs: wConvs,
        share: formatShareShortLocal(wVal, totalTokens),
        sub: fmtCompact(wReq) + ' 次 · ' + fmtFull(wConvs) + ' 会话'
      });
    }
    wsItems.sort(function (a, b) { return b.value - a.value; });

    // Heatmap 7x24 matrix + request matrix + scope metadata
    var ovHm = (ov && ov.heatmap) || null;
    var rawHeat = ovHm && Array.isArray(ovHm.matrix) && ovHm.matrix.length === 7
      ? ovHm.matrix
      : Array.from({ length: 7 }, function () { return new Array(24).fill(0); });
    var rawHeatReqs = ovHm && Array.isArray(ovHm.req_matrix) && ovHm.req_matrix.length === 7
      ? ovHm.req_matrix
      : Array.from({ length: 7 }, function () { return new Array(24).fill(0); });
    var hmScope = (ovHm && typeof ovHm.scope === 'string' && ovHm.scope) ? ovHm.scope : (state.heatmapScope || 'follow');
    var hmIsSingleDay = ovHm && ovHm.is_single_day !== undefined
      ? Boolean(ovHm.is_single_day)
      : (hmScope === 'follow' && isIntradayMode && trMode !== 'rolling24h');
    var heatmapObj = {
      scope: hmScope,
      matrix: rawHeat,
      reqMatrix: rawHeatReqs,
      activeDays: ovHm && typeof ovHm.active_days === 'number' ? ovHm.active_days : (isIntradayMode ? (reqCount > 0 ? 1 : 0) : activeBuckets),
      minDay: ovHm && ovHm.min_day ? String(ovHm.min_day) : '',
      maxDay: ovHm && ovHm.max_day ? String(ovHm.max_day) : '',
      isSingleDay: hmIsSingleDay,
      singleDayDate: ovHm && ovHm.single_day_date ? String(ovHm.single_day_date) : (hmIsSingleDay ? (state.startDate || '') : '')
    };
    var heatInsights = adaptServerHeatmapInsights(ovHm);

    // activeHours: prefer server kpi.active_hours / ov.active_hours so multi-day 1-active-day never shows "活跃 0 个时段"
    var rawActiveHours = (kpi.active_hours !== undefined && kpi.active_hours !== null)
      ? Number(kpi.active_hours)
      : ((ov && ov.active_hours !== undefined && ov.active_hours !== null) ? Number(ov.active_hours) : NaN);
    var activeHours = (isFinite(rawActiveHours) && rawActiveHours >= 0)
      ? Math.round(rawActiveHours)
      : (isIntradayMode ? activeBuckets : countActiveHoursFromMatrix(rawHeat));

    var derived = {
      spark: {
        labels: spLabels,
        total: Array.isArray(sp.total) ? sp.total : [],
        input: spInput,
        cache: spCache,
        output: Array.isArray(sp.output) ? sp.output : [],
        req: Array.isArray(sp.requests) ? sp.requests : [],
        conv: Array.isArray(sp.convs) ? sp.convs : [],
        rate: spRate,
        avg: Array.isArray(sp.avg_per_req) ? sp.avg_per_req : []
      },
      trend: {
        title: trTitle,
        sub: trSub,
        cumSub: trCumSub,
        labels: trLabels,
        tooltipLabels: trTipLabels,
        input: Array.isArray(tr.input) ? tr.input : [],
        cache: Array.isArray(tr.cache_read) ? tr.cache_read : [],
        output: Array.isArray(tr.output) ? tr.output : [],
        cumTotal: Array.isArray(tr.cumulative) ? tr.cumulative : []
      },
      speedTrend: {
        title: spdTrendTitle,
        sub: spdTrend.subtitle ? String(spdTrend.subtitle) : 'P50 与 P90 输出速度（tok/s）',
        labels: spdTrendLabels,
        tooltipLabels: spdTrendTipLabels,
        p50: Array.isArray(spdTrend.p50) ? spdTrend.p50 : [],
        p90: Array.isArray(spdTrend.p90) ? spdTrend.p90 : []
      },
      wsItems: wsItems
    };
    if (heatInsights) {
      derived.heatInsights = heatInsights;
    }

    return {
      isServerAgg: true,
      totalInput: totalInput,
      totalCache: totalCache,
      totalOutput: totalOutput,
      totalTokens: totalTokens,
      reqCount: reqCount,
      rootConvCount: rootConvCount,
      includedSubCount: includedSubCount,
      activeDays: isIntradayMode ? (reqCount > 0 ? 1 : 0) : activeBuckets,
      activeHours: activeHours,
      isRolling24h: trMode === 'rolling24h',
      isSingleDay: isIntradayMode && trMode !== 'rolling24h',
      singleDayDate: state.startDate || '',
      intraday: intraday,
      cacheRate: cacheRate,
      avgPerReq: avgPerReq,
      modelTotals: modelTotals,
      modelReqs: modelReqs,
      modelInput: modelInput,
      modelCache: modelCache,
      modelOutput: modelOutput,
      serverModelsSummary: modelsSummary,
      prev: prevSummary,
      heat: rawHeat,
      heatmap: heatmapObj,
      dailyKeys: [],
      rows: [],
      speedSampleCount: spdSamples,
      speedValidOutSum: spdOutSum,
      speedValidDurSum: spdDurSum,
      speedWeighted: spd.weighted_speed !== null && spd.weighted_speed !== undefined ? Number(spd.weighted_speed) : (spdDurSum > 0 ? spdOutSum / spdDurSum : null),
      speedP50: spd.p50_speed !== null && spd.p50_speed !== undefined ? Number(spd.p50_speed) : null,
      speedP90: spd.p90_speed !== null && spd.p90_speed !== undefined ? Number(spd.p90_speed) : null,
      speedAvgDur: spd.avg_dur_s !== null && spd.avg_dur_s !== undefined ? Number(spd.avg_dur_s) : (spdSamples > 0 ? spdDurSum / spdSamples : null),
      speedCoverage: spdTotalReq > 0 ? (spdSamples / spdTotalReq) * 100 : 0,
      speedBins: Array.isArray(spd.histogram) && spd.histogram.length === 9 ? spd.histogram : [0, 0, 0, 0, 0, 0, 0, 0, 0],
      tools: typeof App.normalizeServerToolsSummary === 'function'
        ? App.normalizeServerToolsSummary(ov && ov.tools)
        : null,
      derived: derived
    };
  }

  App.adaptServerHeatmapInsights = adaptServerHeatmapInsights;
  App.adaptServerOverviewToAgg = adaptServerOverviewToAgg;
})(typeof window !== 'undefined' ? window : globalThis);
