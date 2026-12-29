/* Antigravity Token Dashboard - Server Heatmap Insights Adapter & Matrix Helpers */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function formatSharePctShort(part, total) {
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

  function adaptServerHeatmapBands(bands, total) {
    var periods = [];
    var explicitDom = null;
    var bestPeriod = null;
    var bestVal = -1;
    for (var i = 0; i < bands.length; i++) {
      var b = bands[i];
      if (!b || typeof b !== 'object') continue;
      var bVal = Number(b.total) || 0;
      var item = {
        name: String(b.name || ''),
        range: String(b.range || ''),
        val: bVal,
        pctNum: total > 0 ? (bVal / total) * 100 : 0,
        share: formatSharePctShort(bVal, total),
        isDom: Boolean(b.is_dominant) && total > 0
      };
      periods.push(item);
      if (item.isDom) explicitDom = item;
      if (bVal > bestVal) {
        bestVal = bVal;
        bestPeriod = item;
      }
    }
    return {
      periods: periods,
      domPeriod: explicitDom || bestPeriod || (periods.length ? periods[0] : null)
    };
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
    var busiestDayIdx = Math.max(0, Math.min(6, Math.floor(Number(hm.busiest_day) || 0)));
    var peakWd = hm.busiest_day_label || WEEKDAY_LABELS[busiestDayIdx] || WEEKDAY_LABELS[0];
    var adapted = adaptServerHeatmapBands(hm.bands, total);
    var domPeriod = adapted.domPeriod;

    return {
      total: total,
      maxCellVal: maxCellVal,
      maxCellWd: String(maxCellWd),
      maxCellHr: pad2(Math.max(0, Math.min(23, Math.floor(maxCellHrIdx)))) + ':00',
      peakHr: pad2(peakHrIdx) + ':00',
      peakHrVal: Number(hm.peak_hour_total) || 0,
      peakWd: String(peakWd),
      peakWdIdx: busiestDayIdx,
      peakWdVal: Number(hm.busiest_day_total) || 0,
      activeHours: countActiveHoursFromMatrix(hm.matrix),
      domName: domPeriod ? domPeriod.name : '',
      domRange: domPeriod ? domPeriod.range : '',
      domVal: domPeriod ? domPeriod.val : 0,
      periods: adapted.periods
    };
  }

  function buildServerHeatmapMeta(ovHm, isIntradayMode, trMode, reqCount, activeBuckets) {
    var state = App.state || {};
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
    return {
      rawHeat: rawHeat,
      heatmapObj: {
        scope: hmScope,
        matrix: rawHeat,
        reqMatrix: rawHeatReqs,
        activeDays: ovHm && typeof ovHm.active_days === 'number' ? ovHm.active_days : (isIntradayMode ? (reqCount > 0 ? 1 : 0) : activeBuckets),
        minDay: ovHm && ovHm.min_day ? String(ovHm.min_day) : '',
        maxDay: ovHm && ovHm.max_day ? String(ovHm.max_day) : '',
        isSingleDay: hmIsSingleDay,
        singleDayDate: ovHm && ovHm.single_day_date ? String(ovHm.single_day_date) : (hmIsSingleDay ? (state.startDate || '') : '')
      },
      insights: adaptServerHeatmapInsights(ovHm)
    };
  }

  // 轻量适配 /api/heatmap（同时兼容旧版完整 /api/overview 响应结构）
  function adaptServerHeatmapResponse(resp) {
    var state = App.state || {};
    var ovHm = (resp && resp.heatmap && typeof resp.heatmap === 'object') ? resp.heatmap : null;
    var tr = (resp && resp.trend && typeof resp.trend === 'object') ? resp.trend : null;
    var kpi = (resp && resp.kpi && typeof resp.kpi === 'object') ? resp.kpi : null;
    var trMode = tr && tr.mode ? String(tr.mode) : (state.agg && state.agg.isRolling24h ? 'rolling24h' : 'daily');
    var isIntraday = tr
      ? (trMode === 'rolling24h' || trMode === 'today' || trMode === 'pastDay' || trMode === 'hourly')
      : Boolean(state.agg && (state.agg.isSingleDay || state.agg.isRolling24h));
    var reqCount = kpi ? (Number(kpi.requests) || 0) : (state.agg ? (state.agg.reqCount || 0) : 0);
    var activeBuckets = kpi ? (Number(kpi.active_buckets) || 0) : (state.agg ? (state.agg.activeDays || 0) : 0);
    var hmBuilt = buildServerHeatmapMeta(ovHm, isIntraday, trMode, reqCount, activeBuckets);
    return {
      heat: hmBuilt.rawHeat,
      heatmap: hmBuilt.heatmapObj,
      heatInsights: hmBuilt.insights
    };
  }

  App.formatSharePctShort = formatSharePctShort;
  App.countActiveHoursFromMatrix = countActiveHoursFromMatrix;
  App.adaptServerHeatmapInsights = adaptServerHeatmapInsights;
  App.buildServerHeatmapMeta = buildServerHeatmapMeta;
  App.adaptServerHeatmapResponse = adaptServerHeatmapResponse;
})(typeof window !== 'undefined' ? window : globalThis);
