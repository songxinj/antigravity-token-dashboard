/* Antigravity Token Dashboard - Pure Date, Number, Speed, Sync & Percentile Formatters */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var zhCollator = (typeof Intl !== 'undefined' && typeof Intl.Collator === 'function')
    ? new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' })
    : null;

  function compareText(a, b) {
    var sa = String(a);
    var sb = String(b);
    return zhCollator ? zhCollator.compare(sa, sb) : sa.localeCompare(sb, 'zh-CN');
  }

  function escapeHtml(val) {
    if (val === null || val === undefined) return '';
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function pad2(n) {
    return n < 10 ? '0' + n : String(n);
  }

  function toLocalDateStr(date) {
    return date.getFullYear() + '-' + pad2(date.getMonth() + 1) + '-' + pad2(date.getDate());
  }

  function formatEpochLocal(tsSec, withSeconds) {
    if (!tsSec && tsSec !== 0) return '-';
    var d = new Date(tsSec * 1000);
    if (isNaN(d.getTime())) return '-';
    var base = d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) +
      ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    return withSeconds ? base + ':' + pad2(d.getSeconds()) : base;
  }

  function formatShortMonthDayTime(tsSec) {
    var d = new Date(tsSec * 1000);
    if (isNaN(d.getTime())) return '';
    return pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function formatIsoLocal(isoStr) {
    if (!isoStr) return '未知时间';
    var d = new Date(isoStr);
    if (isNaN(d.getTime())) return String(isoStr);
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) +
      ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
  }

  function parseDayStr(dayStr) {
    var parts = String(dayStr).split('-');
    return {
      y: parseInt(parts[0], 10),
      m: parseInt(parts[1], 10),
      d: parseInt(parts[2], 10)
    };
  }

  // 以本地正午构造日期，规避 DST 在午夜切换导致的日期漂移
  function noonDate(y, m0, d) {
    return new Date(y, m0, d, 12, 0, 0, 0);
  }

  function parseLocalDayStartEpoch(dayStr) {
    if (!dayStr) return -Infinity;
    var p = parseDayStr(dayStr);
    return Math.floor(new Date(p.y, p.m - 1, p.d, 0, 0, 0, 0).getTime() / 1000);
  }

  // 结束边界采用“次日 00:00（不含）”，避免丢失 23:59:59.x 的小数秒记录
  function parseLocalNextDayStartEpoch(dayStr) {
    if (!dayStr) return Infinity;
    var p = parseDayStr(dayStr);
    return Math.floor(new Date(p.y, p.m - 1, p.d + 1, 0, 0, 0, 0).getTime() / 1000);
  }

  function diffNaturalDays(startDayStr, endDayStr) {
    var a = parseDayStr(startDayStr);
    var b = parseDayStr(endDayStr);
    var t1 = Date.UTC(a.y, a.m - 1, a.d);
    var t2 = Date.UTC(b.y, b.m - 1, b.d);
    return Math.floor((t2 - t1) / 86400000) + 1;
  }

  function shiftDayStr(dayStr, deltaDays) {
    var p = parseDayStr(dayStr);
    return toLocalDateStr(noonDate(p.y, p.m - 1, p.d + deltaDays));
  }

  function getMondayKey(dayStr) {
    var p = parseDayStr(dayStr);
    var dt = noonDate(p.y, p.m - 1, p.d);
    var offset = (dt.getDay() + 6) % 7;
    dt.setDate(dt.getDate() - offset);
    return toLocalDateStr(dt);
  }

  // 生成 [axisStart, axisEnd] 覆盖的自然周（周一）键列表，循环次数按跨度精确限定
  function buildWeekKeys(axisStart, axisEnd) {
    var firstWk = getMondayKey(axisStart);
    var lastWk = getMondayKey(axisEnd);
    var maxWeeks = Math.ceil(diffNaturalDays(firstWk, lastWk) / 7) + 2;
    var keys = [];
    var p = parseDayStr(firstWk);
    var cur = noonDate(p.y, p.m - 1, p.d);
    for (var i = 0; i < maxWeeks; i++) {
      var k = toLocalDateStr(cur);
      keys.push(k);
      if (k >= lastWk) break;
      cur.setDate(cur.getDate() + 7);
    }
    return keys;
  }

  // 解析手动输入日期：YYYY-MM-DD / YYYY/MM/DD / YYYY.MM.DD / YYYYMMDD / MM-DD
  function parseUserDateInput(rawStr) {
    var s = String(rawStr === null || rawStr === undefined ? '' : rawStr).trim();
    if (!s) {
      return { valid: true, empty: true, value: '' };
    }

    var y, m, d;
    var matchFull = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(s);
    var matchCompact = /^(\d{4})(\d{2})(\d{2})$/.exec(s);
    var matchMonthDay = /^(\d{1,2})[-/.](\d{1,2})$/.exec(s);

    if (matchFull) {
      y = parseInt(matchFull[1], 10);
      m = parseInt(matchFull[2], 10);
      d = parseInt(matchFull[3], 10);
    } else if (matchCompact) {
      y = parseInt(matchCompact[1], 10);
      m = parseInt(matchCompact[2], 10);
      d = parseInt(matchCompact[3], 10);
    } else if (matchMonthDay) {
      y = new Date().getFullYear();
      m = parseInt(matchMonthDay[1], 10);
      d = parseInt(matchMonthDay[2], 10);
    } else {
      return { valid: false };
    }

    if (y < 1970 || y > 2100 || m < 1 || m > 12 || d < 1 || d > 31) {
      return { valid: false };
    }
    var dt = noonDate(y, m - 1, d);
    if (dt.getFullYear() !== y || dt.getMonth() !== m - 1 || dt.getDate() !== d) {
      return { valid: false };
    }

    return { valid: true, empty: false, value: y + '-' + pad2(m) + '-' + pad2(d) };
  }

  function fmtCompact(n) {
    if (window.Charts && typeof window.Charts.fmt === 'function') return window.Charts.fmt(n);
    var num = Number(n);
    return isFinite(num) ? String(Math.round(num)) : '0';
  }

  function fmtFull(n) {
    if (window.Charts && typeof window.Charts.fmtFull === 'function') return window.Charts.fmtFull(n);
    var num = Number(n);
    return isFinite(num) ? String(Math.round(num)) : '0';
  }

  // 双行数字：上行简写，下行完整千分位（两者相同则省略下行，避免出现 0 下面再写 0）
  function dualParts(n) {
    var c = fmtCompact(n);
    var f = fmtFull(n);
    return { compact: c, full: f, same: c === f };
  }

  function dualHtml(n, mainCls) {
    var p = dualParts(n);
    return '<span class="dual-num">' +
      '<span class="dual-main' + (mainCls ? ' ' + mainCls : '') + '">' + escapeHtml(p.compact) + '</span>' +
      (p.same ? '' : '<span class="dual-sub">' + escapeHtml(p.full) + '</span>') +
    '</span>';
  }

  // 简写数字 + 悬浮完整数值（用于徽标与次要说明行）
  function compactWithTitle(n) {
    return { text: fmtCompact(n), title: fmtFull(n) };
  }

  function fmtPct(n) {
    var v = Number(n);
    if (!isFinite(v)) return '0.0%';
    return v.toFixed(1) + '%';
  }

  function pctStr(part, total) {
    if (!total) return '0.0%';
    return ((part / total) * 100).toFixed(1) + '%';
  }

  function fmtSpeedNum(val) {
    if (val === null || val === undefined || !isFinite(val)) return '';
    if (val > 0 && val < 0.05) return '<0.1';
    return val > 100 ? String(Math.round(val)) : Number(val).toFixed(1);
  }

  function fmtSpeed(val) {
    if (val === null || val === undefined || !isFinite(val)) return '—';
    return fmtSpeedNum(val) + ' tok/s';
  }

  function fmtSpeedAxis(val) {
    var v = Number(val);
    if (!isFinite(v)) return '';
    return v >= 1000 ? fmtCompact(v) : String(Math.round(v * 10) / 10);
  }

  function fmtDuration(sec) {
    if (sec === null || sec === undefined || !isFinite(sec)) return '—';
    if (sec < 59.95) return sec.toFixed(1) + ' s';
    if (sec >= 3599.5) {
      var hours = Math.floor(sec / 3600);
      var mins = Math.round((sec - hours * 3600) / 60);
      if (mins === 60) {
        hours += 1;
        mins = 0;
      }
      return fmtFull(hours) + ' 小时 ' + mins + ' 分';
    }
    var m = Math.floor(sec / 60);
    var s = Math.round(sec - m * 60);
    if (s === 60) {
      m += 1;
      s = 0;
    }
    if (m >= 60) return '1 小时 0 分';
    return m + ' 分 ' + s + ' 秒';
  }

  function calcPercentile(sortedArr, p) {
    var n = sortedArr.length;
    if (n === 0) return null;
    if (n === 1) return sortedArr[0];
    var idx = (n - 1) * p;
    var lo = Math.floor(idx);
    var hi = Math.ceil(idx);
    if (lo === hi) return sortedArr[lo];
    var frac = idx - lo;
    return sortedArr[lo] + (sortedArr[hi] - sortedArr[lo]) * frac;
  }

  function sortNumeric(arr) {
    var copy = Float64Array.from(arr);
    copy.sort();
    return copy;
  }

  function getSpeedBinIndex(spd) {
    if (spd < 10) return 0;
    if (spd < 25) return 1;
    if (spd < 50) return 2;
    if (spd < 75) return 3;
    if (spd < 100) return 4;
    if (spd < 150) return 5;
    if (spd < 200) return 6;
    if (spd < 300) return 7;
    return 8;
  }

  function formatSyncDurationMs(ms) {
    if (ms === null || ms === undefined || ms === '') return '';
    var v = Number(ms);
    if (!isFinite(v) || v < 0) return '';
    var rounded = Math.round(v);
    if (rounded < 1000) return rounded + 'ms';
    return (v / 1000).toFixed(2) + 's';
  }

  function extractLastSyncMs(obj) {
    if (!obj || typeof obj !== 'object') return null;
    var raw = obj.last_sync_ms;
    if (raw === undefined || raw === null) raw = obj.elapsed_ms;
    if (raw === undefined || raw === null) raw = obj.duration_ms;
    if ((raw === undefined || raw === null) && obj.summary && typeof obj.summary === 'object') {
      raw = obj.summary.collect_elapsed_ms;
    }
    if (raw === undefined || raw === null || raw === '') return null;
    var n = Number(raw);
    return (isFinite(n) && n >= 0) ? n : null;
  }

  App.zhCollator = zhCollator;
  App.compareText = compareText;
  App.escapeHtml = escapeHtml;
  App.pad2 = pad2;
  App.toLocalDateStr = toLocalDateStr;
  App.formatEpochLocal = formatEpochLocal;
  App.formatShortMonthDayTime = formatShortMonthDayTime;
  App.formatIsoLocal = formatIsoLocal;
  App.parseDayStr = parseDayStr;
  App.noonDate = noonDate;
  App.parseLocalDayStartEpoch = parseLocalDayStartEpoch;
  App.parseLocalNextDayStartEpoch = parseLocalNextDayStartEpoch;
  App.diffNaturalDays = diffNaturalDays;
  App.shiftDayStr = shiftDayStr;
  App.getMondayKey = getMondayKey;
  App.buildWeekKeys = buildWeekKeys;
  App.parseUserDateInput = parseUserDateInput;
  App.fmtCompact = fmtCompact;
  App.fmtFull = fmtFull;
  App.dualParts = dualParts;
  App.dualHtml = dualHtml;
  App.compactWithTitle = compactWithTitle;
  App.fmtPct = fmtPct;
  App.pctStr = pctStr;
  App.fmtSpeedNum = fmtSpeedNum;
  App.fmtSpeed = fmtSpeed;
  App.fmtSpeedAxis = fmtSpeedAxis;
  App.fmtDuration = fmtDuration;
  App.calcPercentile = calcPercentile;
  App.sortNumeric = sortNumeric;
  App.getSpeedBinIndex = getSpeedBinIndex;
  App.formatSyncDurationMs = formatSyncDurationMs;
  App.extractLastSyncMs = extractLastSyncMs;
})(typeof window !== 'undefined' ? window : globalThis);
