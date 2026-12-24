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

  App.formatSharePctShort = formatSharePctShort;
  App.countActiveHoursFromMatrix = countActiveHoursFromMatrix;
  App.adaptServerHeatmapInsights = adaptServerHeatmapInsights;
})(typeof window !== 'undefined' ? window : globalThis);
