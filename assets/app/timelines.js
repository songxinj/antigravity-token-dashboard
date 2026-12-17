/* Antigravity Token Dashboard - Time Bounds, PoP Windows & Intraday/Daily Timelines */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  function computePresetRange(preset, now) {
    now = now || new Date();
    var todayStr = App.toLocalDateStr(now);
    if (preset === 'all') {
      return { startDate: state.globalMinDate, endDate: state.globalMaxDate };
    }
    if (preset === 'today') {
      return { startDate: todayStr, endDate: todayStr };
    }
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

  function getActiveTimeBounds() {
    if (state.preset === 'all') {
      return { startTs: -Infinity, endTsExcl: Infinity, isRolling24h: false, rollingEndSec: 0 };
    }
    if (state.preset === '24h') {
      var endSec = state.rolling24hEndSec > 0
        ? Math.floor(state.rolling24hEndSec)
        : Math.ceil(Date.now() / 60000) * 60;
      return {
        startTs: endSec - 86399,
        endTsExcl: endSec + 1,
        isRolling24h: true,
        rollingEndSec: endSec
      };
    }
    var s = state.startDate;
    var e = state.endDate;
    if (s && e && s > e) {
      var tmp = s;
      s = e;
      e = tmp;
    }
    var startTs = s ? App.parseLocalDayStartEpoch(s) : -Infinity;
    var endTsExcl = e ? App.parseLocalNextDayStartEpoch(e) : Infinity;
    if (isFinite(startTs) && isFinite(endTsExcl) && endTsExcl <= startTs) {
      endTsExcl = startTs + 86400;
    }
    return {
      startTs: startTs,
      endTsExcl: endTsExcl,
      isRolling24h: false,
      rollingEndSec: 0
    };
  }

  function getPreviousTimeBounds(bounds, nowDate) {
    if (state.preset === 'all') return null;
    var dataMinDayStart = state.globalMinDate ? App.parseLocalDayStartEpoch(state.globalMinDate) : -Infinity;
    if (bounds && bounds.isRolling24h) {
      var endSec = bounds.rollingEndSec > 0 ? Math.floor(bounds.rollingEndSec) : Math.ceil(Date.now() / 60000) * 60;
      var currStart = (bounds && isFinite(bounds.startTs)) ? Math.floor(bounds.startTs) : (endSec - 86399);
      var prevStart = currStart - 86400;
      var prevEnd = currStart;
      // 完整历史护栏：上期起点早于数据集最早有效日时隐藏环比，避免残缺历史失真
      if (isFinite(dataMinDayStart) && prevStart < dataMinDayStart) return null;
      return {
        startTs: prevStart,
        endTsExcl: prevEnd,
        label: '较前 24h',
        rangeText: App.formatShortMonthDayTime(prevStart) + ' ~ ' + App.formatShortMonthDayTime(prevEnd)
      };
    }
    var s = state.startDate;
    var e = state.endDate;
    if (!s || !e) return null;
    if (s > e) {
      var tmp = s;
      s = e;
      e = tmp;
    }
    var spanDays = App.diffNaturalDays(s, e);
    if (!(spanDays >= 1)) return null;
    var prevStartDay = App.shiftDayStr(s, -spanDays);
    var prevEndDay = App.shiftDayStr(s, -1);
    var prevStartTs = App.parseLocalDayStartEpoch(prevStartDay);
    // #108 完整历史护栏：例如 94 天数据集查看 90 天时，上期仅含 5 天历史，隐藏误导性环比
    if (isFinite(dataMinDayStart) && prevStartTs < dataMinDayStart) return null;

    var now = nowDate instanceof Date ? nowDate : new Date();
    var todayStr = App.toLocalDateStr(now);
    // 仅当区间实际截止到今天（e === todayStr）时按同期时刻截断，修复跨午夜未刷新页签时误截断昨日全天的问题
    var endsToday = (e === todayStr);
    if (endsToday) {
      // D4：包含今日的未完结周期按“同期截止时刻”对齐上期结束时间，避免半天比整天
      var pe = App.parseDayStr(prevEndDay);
      var alignedEnd = Math.floor(new Date(pe.y, pe.m - 1, pe.d, now.getHours(), now.getMinutes(), now.getSeconds(), 0).getTime() / 1000) + 1;
      var fullEnd = App.parseLocalDayStartEpoch(s);
      var prevEndExcl = Math.max(prevStartTs, Math.min(fullEnd, alignedEnd));
      var hhmm = App.pad2(now.getHours()) + ':' + App.pad2(now.getMinutes());
      var syncLabel = (spanDays === 1) ? '较昨日同期' : ('较前 ' + spanDays + ' 天同期');
      var syncRange = prevStartDay === prevEndDay
        ? (prevStartDay + ' 00:00–' + hhmm)
        : (prevStartDay + ' ~ ' + prevEndDay + ' ' + hhmm);
      return {
        startTs: prevStartTs,
        endTsExcl: prevEndExcl,
        label: syncLabel,
        rangeText: syncRange
      };
    }

    var label = state.preset === 'yesterday'
      ? '较前日'
      : (spanDays === 1 ? '较前 1 日' : ('较前 ' + spanDays + ' 天'));
    return {
      startTs: prevStartTs,
      endTsExcl: App.parseLocalDayStartEpoch(s),
      label: label,
      rangeText: prevStartDay === prevEndDay ? prevStartDay : (prevStartDay + ' ~ ' + prevEndDay)
    };
  }

  function createEmptySlot() {
    return { input: 0, cache_read: 0, output: 0, total: 0, requests: 0, rootSet: new Set() };
  }

  // 今日自适应已流逝时间分桶：绝不绘制未来空白小时；跨度越短颗粒度越细
  function buildTodayTimeline(hits, todayStr, reqCount) {
    var dayStartSec = App.parseLocalDayStartEpoch(todayStr);
    var nextDayStartSec = App.parseLocalNextDayStartEpoch(todayStr);
    var nowSec = Math.floor(Date.now() / 1000);
    var maxHitTs = dayStartSec;
    if (hits) {
      for (var h = 0; h < hits.length; h++) {
        if (hits[h].ts > maxHitTs) maxHitTs = hits[h].ts;
      }
    }
    var endSec = Math.min(nextDayStartSec - 1, Math.max(dayStartSec, nowSec, maxHitTs));
    var elapsedMin = Math.max(1, (endSec - dayStartSec) / 60);
    var bucketMin = elapsedMin <= 20 ? 2
      : elapsedMin <= 60 ? 5
      : elapsedMin <= 180 ? 15
      : elapsedMin <= 360 ? 30
      : 60;
    var bucketSec = bucketMin * 60;
    var maxSlots = Math.max(1, Math.floor((nextDayStartSec - 1 - dayStartSec) / bucketSec) + 1);
    var lastIdx = Math.floor((endSec - dayStartSec) / bucketSec);
    var count = Math.min(maxSlots, Math.max(reqCount > 0 ? 4 : 1, lastIdx + 1));

    var pad2 = App.pad2;
    var labels = new Array(count);
    var slots = new Array(count);
    var speeds = new Array(count);
    for (var s = 0; s < count; s++) {
      var dt = new Date((dayStartSec + s * bucketSec) * 1000);
      labels[s] = pad2(dt.getHours()) + ':' + pad2(dt.getMinutes());
      slots[s] = createEmptySlot();
      speeds[s] = [];
    }

    if (hits) {
      for (var i = 0; i < hits.length; i++) {
        var rec = hits[i];
        var idx = Math.floor((rec.ts - dayStartSec) / bucketSec);
        if (idx < 0) idx = 0;
        else if (idx >= count) idx = count - 1;
        var sl = slots[idx];
        sl.input += rec.inp;
        sl.cache_read += rec.cache;
        sl.output += rec.out;
        sl.total += rec.tot;
        sl.requests += 1;
        sl.rootSet.add(rec.root);
        if (rec.dur > 0) speeds[idx].push(rec.spd);
      }
    }

    var activeSlots = 0;
    for (var a = 0; a < count; a++) {
      if (slots[a].requests > 0) activeSlots += 1;
    }

    return {
      mode: 'today',
      bucketMin: bucketMin,
      labels: labels,
      tooltipLabels: labels,
      slots: slots,
      speeds: speeds,
      activeSlots: activeSlots,
      rangeStr: labels[0] + '–' + labels[count - 1]
    };
  }

  // D6：滚动近 24 小时采用精确整点槽覆盖 [safeEnd - 86399, safeEnd]（共 86400s），并在首尾提示框标出精确分钟段
  function buildRolling24hTimeline(hits, endSec) {
    var safeEnd = endSec > 0 ? Math.floor(endSec) : Math.ceil(Date.now() / 60000) * 60;
    var startSec = safeEnd - 86399;
    var startDt = new Date(startSec * 1000);
    var endDt = new Date(safeEnd * 1000);
    var endHourEpoch = Math.floor(new Date(endDt.getFullYear(), endDt.getMonth(), endDt.getDate(), endDt.getHours(), 0, 0, 0).getTime() / 1000);
    var pad2 = App.pad2;

    var slotStarts = [];
    var axisLabels = [];
    var tooltipLabels = [];
    var slots = [];
    var speeds = [];

    for (var s = 0; s < 27; s++) {
      var dt = new Date(startDt.getFullYear(), startDt.getMonth(), startDt.getDate(), startDt.getHours() + s, 0, 0, 0);
      var epoch = Math.floor(dt.getTime() / 1000);
      if (epoch > endHourEpoch && s > 0) break;
      slotStarts.push(epoch);
      var mmdd = pad2(dt.getMonth() + 1) + '-' + pad2(dt.getDate());
      var hh = pad2(dt.getHours());
      axisLabels.push((dt.getHours() === 0 && s > 0) ? mmdd : (hh + ':00'));
      tooltipLabels.push(mmdd + ' ' + hh + ':00');
      slots.push(createEmptySlot());
      speeds.push([]);
      if (epoch >= endHourEpoch) break;
    }

    var count = slots.length;
    if (count > 0) {
      var firstDt = new Date(slotStarts[0] * 1000);
      var firstMmdd = pad2(firstDt.getMonth() + 1) + '-' + pad2(firstDt.getDate());
      var firstHh = pad2(firstDt.getHours());
      var startMin = pad2(startDt.getMinutes());
      tooltipLabels[0] = firstMmdd + ' ' + firstHh + ':' + startMin + '–' + firstHh + ':59';

      var lastIdx = count - 1;
      var lastDt = new Date(slotStarts[lastIdx] * 1000);
      var lastMmdd = pad2(lastDt.getMonth() + 1) + '-' + pad2(lastDt.getDate());
      var lastHh = pad2(lastDt.getHours());
      var endMin = pad2(endDt.getMinutes());
      tooltipLabels[lastIdx] = lastMmdd + ' ' + lastHh + ':00–' + lastHh + ':' + endMin;
    }

    if (hits && count > 0) {
      var firstStart = slotStarts[0];
      var lastSlotIdx = count - 1;
      for (var i = 0; i < hits.length; i++) {
        var rec = hits[i];
        var idx = Math.floor((rec.ts - firstStart) / 3600);
        if (idx < 0) idx = 0;
        else if (idx > lastSlotIdx) idx = lastSlotIdx;
        while (idx < lastSlotIdx && rec.ts >= slotStarts[idx + 1]) idx += 1;
        while (idx > 0 && rec.ts < slotStarts[idx]) idx -= 1;
        var sl = slots[idx];
        sl.input += rec.inp;
        sl.cache_read += rec.cache;
        sl.output += rec.out;
        sl.total += rec.tot;
        sl.requests += 1;
        sl.rootSet.add(rec.root);
        if (rec.dur > 0) speeds[idx].push(rec.spd);
      }
    }

    // 剔除向上取整到整点时产生的 0 分钟空尾槽（如 xx:59:xx 进位至 (xx+1):00:00），与服务端口径一致
    if (count > 1 && safeEnd === slotStarts[count - 1] && slots[count - 1].requests === 0) {
      slotStarts.pop();
      axisLabels.pop();
      tooltipLabels.pop();
      slots.pop();
      speeds.pop();
      count = slots.length;
    }

    var activeSlots = 0;
    for (var a = 0; a < count; a++) {
      if (slots[a].requests > 0) activeSlots += 1;
    }

    return {
      mode: 'rolling24h',
      bucketMin: 60,
      labels: axisLabels,
      tooltipLabels: tooltipLabels,
      slots: slots,
      speeds: speeds,
      activeSlots: activeSlots,
      rangeStr: App.formatShortMonthDayTime(startSec) + ' ~ ' + App.formatShortMonthDayTime(safeEnd)
    };
  }

  function enumerateNaturalDays(startDay, span) {
    var keys = new Array(span);
    var p = App.parseDayStr(startDay);
    var cur = App.noonDate(p.y, p.m - 1, p.d);
    var toLocalDateStr = App.toLocalDateStr;
    for (var i = 0; i < span; i++) {
      keys[i] = toLocalDateStr(cur);
      cur.setDate(cur.getDate() + 1);
    }
    return keys;
  }

  function buildDailyTimeline(dailyMap, minHitDay, maxHitDay) {
    if (!minHitDay || !maxHitDay) return [];

    // preset === 'all' 时与服务端保持一致：按实际命中起止日 [minHitDay, maxHitDay] 建轴，避免叠加模型/工作区筛选后拉伸出数百天空白
    var effStart = state.preset === 'all' ? '' : (state.startDate || '');
    var effEnd = state.preset === 'all' ? '' : (state.endDate || '');
    if (effStart && effEnd && effStart > effEnd) {
      var tmp = effStart;
      effStart = effEnd;
      effEnd = tmp;
    }

    var rangeStart = '';
    var rangeEnd = '';
    if (effStart && effEnd) {
      rangeStart = effStart < minHitDay ? effStart : minHitDay;
      rangeEnd = effEnd > maxHitDay ? effEnd : maxHitDay;
    } else if (effStart) {
      rangeStart = effStart <= maxHitDay ? effStart : minHitDay;
      rangeEnd = maxHitDay;
    } else if (effEnd) {
      rangeStart = minHitDay;
      rangeEnd = effEnd >= minHitDay ? effEnd : maxHitDay;
    }

    if (rangeStart && rangeEnd) {
      var filterSpan = App.diffNaturalDays(rangeStart, rangeEnd);
      if (filterSpan >= 1 && filterSpan <= 730) {
        return enumerateNaturalDays(rangeStart, filterSpan);
      }
    }

    var span = App.diffNaturalDays(minHitDay, maxHitDay);
    if (span > 730) {
      return Array.from(dailyMap.keys()).sort();
    }
    return enumerateNaturalDays(minHitDay, span);
  }

  App.computePresetRange = computePresetRange;
  App.inferDatePreset = inferDatePreset;
  App.getActiveTimeBounds = getActiveTimeBounds;
  App.getPreviousTimeBounds = getPreviousTimeBounds;
  App.createEmptySlot = createEmptySlot;
  App.buildTodayTimeline = buildTodayTimeline;
  App.buildRolling24hTimeline = buildRolling24hTimeline;
  App.enumerateNaturalDays = enumerateNaturalDays;
  App.buildDailyTimeline = buildDailyTimeline;
})(typeof window !== 'undefined' ? window : globalThis);
