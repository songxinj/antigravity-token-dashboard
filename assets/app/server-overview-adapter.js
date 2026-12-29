/* Antigravity Token Dashboard - Pure SQLite /api/overview -> Dashboard Aggregate Adapter */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;
  var MAX_MODEL_IDX = 100000;

  function toNumOrNull(val) {
    return typeof App.toFiniteNumberOrNull === 'function'
      ? App.toFiniteNumberOrNull(val)
      : ((val !== null && val !== undefined && typeof val !== 'boolean' && String(val).trim() !== '' && isFinite(Number(val))) ? Number(val) : null);
  }

  function isValidModelIdx(idx) {
    return typeof idx === 'number' && Number.isInteger(idx) && idx >= 0 && idx < MAX_MODEL_IDX;
  }

  function buildServerModelArrays(modelsSummary, prevKpi) {
    var modelsLen = state.raw && Array.isArray(state.raw.models) ? state.raw.models.length : 0;
    for (var mi = 0; mi < modelsSummary.length; mi++) {
      var item0 = modelsSummary[mi];
      if (!item0 || typeof item0 !== 'object') continue;
      var mIdx0 = toNumOrNull(item0.model_idx);
      if (isValidModelIdx(mIdx0) && mIdx0 + 1 > modelsLen) modelsLen = mIdx0 + 1;
    }
    if (prevKpi && Array.isArray(prevKpi.by_model)) {
      for (var pmi = 0; pmi < prevKpi.by_model.length; pmi++) {
        var tup0 = prevKpi.by_model[pmi];
        if (!Array.isArray(tup0) || tup0.length < 1) continue;
        var pmIdx0 = toNumOrNull(tup0[0]);
        if (isValidModelIdx(pmIdx0) && pmIdx0 + 1 > modelsLen) modelsLen = pmIdx0 + 1;
      }
    }

    var modelTotals = new Float64Array(modelsLen);
    var modelReqs = new Uint32Array(modelsLen);
    var modelInput = new Float64Array(modelsLen);
    var modelCache = new Float64Array(modelsLen);
    var modelOutput = new Float64Array(modelsLen);
    for (var m = 0; m < modelsSummary.length; m++) {
      var ms = modelsSummary[m];
      if (!ms || typeof ms !== 'object') continue;
      var idx = toNumOrNull(ms.model_idx);
      if (!isValidModelIdx(idx) || idx >= modelsLen) continue;
      modelTotals[idx] = Number(ms.total) || 0;
      modelReqs[idx] = Number(ms.requests) || 0;
      modelInput[idx] = Number(ms.input) || 0;
      modelCache[idx] = Number(ms.cache_read) || 0;
      modelOutput[idx] = Number(ms.output) || 0;
    }
    return {
      modelsLen: modelsLen,
      totals: modelTotals,
      reqs: modelReqs,
      input: modelInput,
      cache: modelCache,
      output: modelOutput
    };
  }

  function buildServerPrevSummary(prevKpi, modelsLen) {
    if (!prevKpi) return null;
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
        var bIdx = toNumOrNull(tup[0]);
        if (!isValidModelIdx(bIdx) || bIdx >= modelsLen) continue;
        prevModelInput[bIdx] = Number(tup[1]) || 0;
        prevModelCache[bIdx] = Number(tup[2]) || 0;
        prevModelOutput[bIdx] = Number(tup[3]) || 0;
      }
    }
    var rawSpd = toNumOrNull(prevKpi.weighted_speed);
    return {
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
      speedWeighted: rawSpd,
      ttftSamples: Number(prevKpi.ttft_samples) || 0,
      ttftP50: toNumOrNull(prevKpi.ttft_p50_s),
      modelInput: prevModelInput,
      modelCache: prevModelCache,
      modelOutput: prevModelOutput
    };
  }

  function buildServerTrendAndIntraday(tr, activeBuckets) {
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

    var intraday = isIntradayMode ? {
      mode: trMode === 'hourly' ? 'pastDay' : trMode,
      bucketMin: trStepMin,
      labels: trLabels,
      tooltipLabels: trTipLabels || trLabels,
      activeSlots: activeBuckets
    } : null;

    return {
      mode: trMode,
      stepMin: trStepMin,
      isIntraday: isIntradayMode,
      intraday: intraday,
      derived: {
        title: trTitle,
        sub: trSub,
        cumSub: trCumSub,
        labels: trLabels,
        tooltipLabels: trTipLabels,
        input: Array.isArray(tr.input) ? tr.input : [],
        cache: Array.isArray(tr.cache_read) ? tr.cache_read : [],
        output: Array.isArray(tr.output) ? tr.output : [],
        cumTotal: Array.isArray(tr.cumulative) ? tr.cumulative : []
      }
    };
  }

  // 服务端 sparklines.cache_rate 已是 0..100 百分比，严禁重复乘 100
  function buildServerSparklines(sp) {
    var spLabels = Array.isArray(sp.tooltip_labels) && sp.tooltip_labels.length
      ? sp.tooltip_labels
      : (Array.isArray(sp.labels) ? sp.labels : []);
    var spInput = Array.isArray(sp.input) ? sp.input : [];
    var spCache = Array.isArray(sp.cache_read) ? sp.cache_read : [];
    var spRate = [];
    if (spInput.length === spLabels.length && spCache.length === spLabels.length) {
      for (var i = 0; i < spLabels.length; i++) {
        var sDenom = (Number(spInput[i]) || 0) + (Number(spCache[i]) || 0);
        spRate.push(sDenom > 0 ? Number((((Number(spCache[i]) || 0) / sDenom) * 100).toFixed(1)) : null);
      }
    } else if (Array.isArray(sp.cache_rate)) {
      spRate = sp.cache_rate.map(function (v) {
        if (v === null || v === undefined || v === '' || !isFinite(Number(v))) return null;
        return Number(Number(v).toFixed(1));
      });
    }
    return {
      labels: spLabels,
      total: Array.isArray(sp.total) ? sp.total : [],
      input: spInput,
      cache: spCache,
      output: Array.isArray(sp.output) ? sp.output : [],
      req: Array.isArray(sp.requests) ? sp.requests : [],
      conv: Array.isArray(sp.convs) ? sp.convs : [],
      rate: spRate,
      avg: Array.isArray(sp.avg_per_req) ? sp.avg_per_req : [],
      speed: Array.isArray(sp.speed) ? sp.speed : null,
      ttft: Array.isArray(sp.ttft) ? sp.ttft : null
    };
  }

  function buildServerWorkspaceItems(wsList, totalTokens) {
    var wsItems = [];
    for (var wi = 0; wi < wsList.length; wi++) {
      var w = wsList[wi];
      if (!w || typeof w !== 'object') continue;
      var wVal = Number(w.total) || 0;
      if (!(wVal > 0)) continue;
      var wReq = Number(w.requests) || 0;
      var wConvs = Number(w.main_convs) || 0;
      var wName = String(w.name || App.NO_WS);
      wsItems.push({
        key: wName, name: wName, path: w.path ? String(w.path) : '', value: wVal,
        requests: wReq, convs: wConvs, share: App.formatSharePctShort(wVal, totalTokens),
        sub: App.fmtCompact(wReq) + ' 次 · ' + App.fmtFull(wConvs) + ' 会话'
      });
    }
    wsItems.sort(function (a, b) { return b.value - a.value; });
    return wsItems;
  }

  function buildPercentileTrendMeta(rawTrend, trMode, trStepMin, baseTitle, defaultSub) {
    var mode = (rawTrend && rawTrend.mode) ? String(rawTrend.mode) : trMode;
    var labels = (rawTrend && Array.isArray(rawTrend.labels)) ? rawTrend.labels : [];
    var tip = (rawTrend && Array.isArray(rawTrend.tooltip_labels) && rawTrend.tooltip_labels.length === labels.length)
      ? rawTrend.tooltip_labels
      : null;
    var suffix = mode === 'rolling24h' ? '（近 24 小时）'
      : (mode === 'today' && trStepMin < 60) ? ('（按 ' + trStepMin + ' 分钟）')
      : (mode === 'today' || mode === 'pastDay' || mode === 'hourly') ? '（按小时）'
      : mode === 'weekly' ? '（按周）' : '';
    return {
      title: baseTitle + suffix,
      sub: (rawTrend && rawTrend.subtitle) ? String(rawTrend.subtitle) : defaultSub,
      labels: labels,
      tooltipLabels: tip,
      p50: (rawTrend && Array.isArray(rawTrend.p50)) ? rawTrend.p50 : [],
      p90: (rawTrend && Array.isArray(rawTrend.p90)) ? rawTrend.p90 : []
    };
  }

  function buildServerSpeedAndWorkspaces(ov, trMode, trStepMin, reqCount, totalTokens) {
    var spd = (ov && ov.speed) || {};
    var spdSamples = Number(spd.valid_samples) || 0;
    var spdTotalReq = Number(spd.total_requests) || reqCount;
    var spdOutSum = Number(spd.valid_output) || 0;
    var spdDurSum = Number(spd.total_dur_s) || 0;
    var weightedVal = toNumOrNull(spd.weighted_speed);
    var avgDurVal = toNumOrNull(spd.avg_dur_s);
    var ttftSamples = Number(spd.ttft_samples) || 0;
    var ttftValidSum = Number(spd.ttft_valid_sum_s) || 0;
    var ttftAvgVal = toNumOrNull(spd.ttft_avg_s);
    var rawTtftTrend = (spd.ttft_trend && typeof spd.ttft_trend === 'object') ? spd.ttft_trend : null;

    return {
      samples: spdSamples, outSum: spdOutSum, durSum: spdDurSum,
      weighted: weightedVal !== null ? weightedVal : (spdDurSum > 0 ? spdOutSum / spdDurSum : null),
      p50: toNumOrNull(spd.p50_speed),
      p90: toNumOrNull(spd.p90_speed),
      avgDur: avgDurVal !== null ? avgDurVal : (spdSamples > 0 ? spdDurSum / spdSamples : null),
      ttftSamples: ttftSamples,
      ttftP50: toNumOrNull(spd.ttft_p50_s),
      ttftP90: toNumOrNull(spd.ttft_p90_s),
      ttftAvg: ttftAvgVal !== null ? ttftAvgVal : (ttftSamples > 0 && ttftValidSum > 0 ? ttftValidSum / ttftSamples : null),
      ttftValidSum: ttftValidSum,
      ttftCoverage: spdTotalReq > 0 ? (ttftSamples / spdTotalReq) * 100 : 0,
      ttftBins: Array.isArray(spd.ttft_bins) && spd.ttft_bins.length === 6 ? spd.ttft_bins : [0, 0, 0, 0, 0, 0],
      ttftTrend: rawTtftTrend ? buildPercentileTrendMeta(rawTtftTrend, trMode, trStepMin, '首 Token 延迟趋势', '中位数与 P90 首 Token 延迟（越低越快）') : null,
      coverage: spdTotalReq > 0 ? (spdSamples / spdTotalReq) * 100 : 0,
      bins: Array.isArray(spd.histogram) && spd.histogram.length === 9 ? spd.histogram : [0, 0, 0, 0, 0, 0, 0, 0, 0],
      speedTrend: buildPercentileTrendMeta(spd.trend || {}, trMode, trStepMin, '输出速度趋势', '中位数与 P90 输出速度（tok/s）'),
      wsItems: buildServerWorkspaceItems((ov && Array.isArray(ov.workspaces)) ? ov.workspaces : [], totalTokens)
    };
  }

  function resolveServerActiveHours(kpi, ov, isIntraday, activeBuckets, rawHeat) {
    var raw = (kpi.active_hours !== undefined && kpi.active_hours !== null)
      ? Number(kpi.active_hours)
      : ((ov && ov.active_hours !== undefined && ov.active_hours !== null) ? Number(ov.active_hours) : NaN);
    if (isFinite(raw) && raw >= 0) return Math.round(raw);
    return isIntraday ? activeBuckets : App.countActiveHoursFromMatrix(rawHeat);
  }

  function adaptServerOverviewToAgg(ov) {
    var kpi = (ov && ov.kpi) || {};
    var totalInput = Number(kpi.input) || 0;
    var totalCache = Number(kpi.cache_read) || 0;
    var totalOutput = Number(kpi.output) || 0;
    var totalTokens = Number(kpi.total) || (totalInput + totalCache + totalOutput);
    var reqCount = Number(kpi.requests) || 0;
    var nonOut = totalInput + totalCache;
    var activeBuckets = Number(kpi.active_buckets) || 0;
    var modelsSummary = (ov && Array.isArray(ov.models_summary)) ? ov.models_summary : [];
    var prevKpi = (ov && ov.prev_kpi) || null;
    var mArr = buildServerModelArrays(modelsSummary, prevKpi);
    var trBuilt = buildServerTrendAndIntraday((ov && ov.trend) || {}, activeBuckets);
    var swBuilt = buildServerSpeedAndWorkspaces(ov, trBuilt.mode, trBuilt.stepMin, reqCount, totalTokens);
    var hmBuilt = App.buildServerHeatmapMeta((ov && ov.heatmap) || null, trBuilt.isIntraday, trBuilt.mode, reqCount, activeBuckets);
    var derived = {
      spark: buildServerSparklines((ov && ov.sparklines) || {}),
      trend: trBuilt.derived, speedTrend: swBuilt.speedTrend, ttftTrend: swBuilt.ttftTrend, wsItems: swBuilt.wsItems
    };
    if (hmBuilt.insights) derived.heatInsights = hmBuilt.insights;

    return {
      isServerAgg: true, totalInput: totalInput, totalCache: totalCache, totalOutput: totalOutput,
      totalTokens: totalTokens, reqCount: reqCount,
      rootConvCount: Number(kpi.main_convs) || 0, includedSubCount: Number(kpi.merged_subagents) || 0,
      activeDays: trBuilt.isIntraday ? (reqCount > 0 ? 1 : 0) : activeBuckets,
      activeHours: resolveServerActiveHours(kpi, ov, trBuilt.isIntraday, activeBuckets, hmBuilt.rawHeat),
      isRolling24h: trBuilt.mode === 'rolling24h', isSingleDay: trBuilt.isIntraday && trBuilt.mode !== 'rolling24h',
      singleDayDate: state.startDate || '', intraday: trBuilt.intraday,
      cacheRate: nonOut > 0 ? totalCache / nonOut : 0, avgPerReq: reqCount > 0 ? totalTokens / reqCount : 0,
      modelTotals: mArr.totals, modelReqs: mArr.reqs, modelInput: mArr.input, modelCache: mArr.cache, modelOutput: mArr.output,
      serverModelsSummary: modelsSummary, prev: buildServerPrevSummary(prevKpi, mArr.modelsLen),
      heat: hmBuilt.rawHeat, heatmap: hmBuilt.heatmapObj, dailyKeys: [], rows: [],
      speedSampleCount: swBuilt.samples, speedValidOutSum: swBuilt.outSum, speedValidDurSum: swBuilt.durSum,
      speedWeighted: swBuilt.weighted, speedP50: swBuilt.p50, speedP90: swBuilt.p90,
      speedAvgDur: swBuilt.avgDur, speedCoverage: swBuilt.coverage, speedBins: swBuilt.bins,
      ttftSamples: swBuilt.ttftSamples, ttftP50: swBuilt.ttftP50, ttftP90: swBuilt.ttftP90,
      ttftAvg: swBuilt.ttftAvg, ttftValidSum: swBuilt.ttftValidSum, ttftCoverage: swBuilt.ttftCoverage,
      ttftBins: swBuilt.ttftBins, ttftTrend: swBuilt.ttftTrend,
      tools: typeof App.normalizeServerToolsSummary === 'function' ? App.normalizeServerToolsSummary(ov && ov.tools) : null,
      derived: derived
    };
  }

  App.adaptServerOverviewToAgg = adaptServerOverviewToAgg;
})(typeof window !== 'undefined' ? window : globalThis);
