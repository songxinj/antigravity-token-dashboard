/* Antigravity Token Dashboard - Date Preset Ranges & Inference Helpers */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  function computePresetRange(preset, now) {
    now = now || new Date();
    var todayStr = App.toLocalDateStr(now);
    if (preset === 'all') return { startDate: state.globalMinDate, endDate: state.globalMaxDate };
    if (preset === 'today') return { startDate: todayStr, endDate: todayStr };
    if (preset === '24h') {
      var endSec = Math.ceil(now.getTime() / 60000) * 60;
      var startDt = new Date((endSec - 86399) * 1000);
      var endDt = new Date(endSec * 1000);
      return { startDate: App.toLocalDateStr(startDt), endDate: App.toLocalDateStr(endDt), rollingEndSec: endSec };
    }
    if (preset === 'yesterday') {
      var yest = App.toLocalDateStr(App.noonDate(now.getFullYear(), now.getMonth(), now.getDate() - 1));
      return { startDate: yest, endDate: yest };
    }
    if (preset === '3d' || preset === '7d' || preset === '30d' || preset === '90d') {
      var days = preset === '3d' ? 2 : preset === '7d' ? 6 : preset === '30d' ? 29 : 89;
      var from = App.noonDate(now.getFullYear(), now.getMonth(), now.getDate() - days);
      return { startDate: App.toLocalDateStr(from), endDate: todayStr };
    }
    return {
      startDate: state.startDate || state.globalMinDate || todayStr,
      endDate: state.endDate || state.globalMaxDate || todayStr
    };
  }

  function inferDatePreset(startDate, endDate) {
    if (!startDate || !endDate) return 'custom';
    var presets = ['today', 'yesterday', '3d', '7d', '30d', '90d'];
    for (var i = 0; i < presets.length; i++) {
      var r = computePresetRange(presets[i]);
      if (r.startDate === startDate && r.endDate === endDate) return presets[i];
    }
    return 'custom';
  }

  App.computePresetRange = computePresetRange;
  App.inferDatePreset = inferDatePreset;
})(typeof window !== 'undefined' ? window : globalThis);
