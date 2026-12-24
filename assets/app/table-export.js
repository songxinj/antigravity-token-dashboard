/* Antigravity Token Dashboard - CSV Export & Clipboard Helpers */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function csvCell(val) {
    var isNum = typeof val === 'number' && isFinite(val);
    var str = val === null || val === undefined ? '' : String(val);
    if (!isNum && str.length > 0) {
      var isPureNumberStr = /^-?\d+(?:\.\d+)?%?$/.test(str);
      // 拦截 =,+,-,@ 开头（允许前置空白）以及以制表符 / 回车 / 换行开头的单元格
      if (!isPureNumberStr && /^[\t\r\n]|^[\s\u00a0\u3000]*[=+\-@\uff1d\uff0b\uff0d\uff20]/.test(str)) {
        str = "'" + str;
      }
    }
    if (/[",\r\n]/.test(str)) {
      return '"' + str.replace(/"/g, '""') + '"';
    }
    return str;
  }

  function triggerBlobDownload(blob, filePrefix) {
    var pad2 = App.pad2;
    var url = URL.createObjectURL(blob);
    var now = new Date();
    var fileName = filePrefix + '-' +
      now.getFullYear() + pad2(now.getMonth() + 1) + pad2(now.getDate()) +
      '-' + pad2(now.getHours()) + pad2(now.getMinutes()) + pad2(now.getSeconds()) + '.csv';

    var a = document.createElement('a');
    a.href = url;
    a.download = fileName;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function downloadCsvLines(lines, filePrefix, toastMsg) {
    var csvContent = '\uFEFF' + lines.join('\r\n');
    var blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    triggerBlobDownload(blob, filePrefix);
    App.showToast(toastMsg);
  }

  // 解析 RFC-4180 引号跨行 CSV 记录数（扣除首行表头），避免含换行的会话标题导致行数虚高
  function countCsvDataRows(csvText) {
    if (!csvText || typeof csvText !== 'string') return 0;
    var s = csvText.charCodeAt(0) === 0xFEFF ? csvText.slice(1) : csvText;
    if (!s.trim()) return 0;
    var inQuotes = false;
    var records = 0;
    var hasCellContent = false;

    for (var i = 0; i < s.length; i++) {
      var ch = s.charAt(i);
      if (ch === '"') {
        if (inQuotes && s.charAt(i + 1) === '"') i += 1;
        else inQuotes = !inQuotes;
        hasCellContent = true;
      } else if (!inQuotes && (ch === '\n' || ch === '\r')) {
        if (ch === '\r' && s.charAt(i + 1) === '\n') i += 1;
        if (hasCellContent) {
          records += 1;
          hasCellContent = false;
        }
      } else {
        hasCellContent = true;
      }
    }
    if (hasCellContent) records += 1;
    return Math.max(0, records - 1);
  }

  function setCsvExportBusy(busy) {
    state.csvExporting = Boolean(busy);
    if (dom.exportCsvBtn) {
      dom.exportCsvBtn.disabled = state.csvExporting;
      dom.exportCsvBtn.setAttribute('aria-busy', state.csvExporting ? 'true' : 'false');
    }
  }

  function exportModelSummaryCsv() {
    var rows = state.filteredModelRows;
    if (!rows || rows.length === 0) {
      App.showToast('当前没有可导出的模型记录', true);
      return;
    }
    var cur = state.pricing.currency;
    var isUsd = cur === 'USD';
    var totReq = state.agg ? state.agg.reqCount : 0;
    var totTok = state.agg ? state.agg.totalTokens : 0;
    var header = [
      '模型', '请求数', '请求占比', '输入Token', '缓存读取Token', '输出Token', '总Token', 'Token占比',
      '缓存命中率', '单次均值Token', 'P50速度 (tok/s)', '加权均速 (tok/s)', 'P90速度 (tok/s)', '速度样本数',
      '预估费用 (USD)'
    ];
    if (!isUsd) header.push('预估费用 (' + cur + ')');
    header.push('缓存已节省 (' + cur + ')');

    var lines = [header.map(csvCell).join(',')];
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var cols = [
        r.name,
        r.requests,
        totReq > 0 ? ((r.requests / totReq) * 100).toFixed(1) + '%' : '0.0%',
        r.input,
        r.cache_read,
        r.output,
        r.total,
        totTok > 0 ? ((r.total / totTok) * 100).toFixed(1) + '%' : '0.0%',
        r.cacheRate !== null ? r.cacheRate.toFixed(1) + '%' : '—',
        r.avgPerReq,
        r.speedP50 !== null ? App.fmtSpeedNum(r.speedP50) : '—',
        r.speedWeighted !== null ? App.fmtSpeedNum(r.speedWeighted) : '—',
        r.speedP90 !== null ? App.fmtSpeedNum(r.speedP90) : '—',
        r.speedSamples,
        r.costUsd.toFixed(4)
      ];
      if (!isUsd) cols.push(App.fmtMoney(r.costUsd, cur));
      cols.push(App.fmtMoney(r.savedUsd, cur));
      lines.push(cols.map(csvCell).join(','));
    }
    downloadCsvLines(lines, 'antigravity-models', '已导出 ' + App.fmtFull(rows.length) + ' 个模型汇总');
  }

  function exportServerConversationsCsv() {
    var pageIsFresh = Boolean(state.serverConvPage && !state.convPageDirty && !state.convLoading);
    var hasSearch = Boolean((state.search || '').trim());
    var ovLoading = typeof App.isServerOverviewLoading === 'function' && App.isServerOverviewLoading();
    var knownEmpty = (pageIsFresh && !(state.serverConvPage.total > 0)) ||
      (!pageIsFresh && !hasSearch && state.agg && !ovLoading && !(state.agg.rootConvCount > 0));
    if (knownEmpty) {
      App.showToast('当前没有可导出的会话记录', true);
      return;
    }

    setCsvExportBusy(true);
    var csvUrl = App.ApiClient.buildExportConversationsCsvUrl();
    fetch(csvUrl, { method: 'GET', cache: 'no-store' })
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        if (typeof res.text === 'function') {
          return res.text().then(function (txt) {
            return { text: txt, blob: new Blob([txt], { type: 'text/csv;charset=utf-8;' }) };
          });
        }
        return res.blob().then(function (b) { return { text: null, blob: b }; });
      })
      .then(function (payload) {
        setCsvExportBusy(false);
        var exportedCount = payload.text !== null
          ? countCsvDataRows(payload.text)
          : (state.serverConvPage ? state.serverConvPage.total : (state.agg ? state.agg.rootConvCount : 0));
        if (!(exportedCount > 0)) {
          App.showToast('当前没有可导出的会话记录', true);
          return;
        }
        triggerBlobDownload(payload.blob, 'antigravity-token');
        App.showToast('已导出 ' + App.fmtFull(exportedCount) + ' 个会话（子代理已合并）');
      })
      .catch(function (err) {
        setCsvExportBusy(false);
        App.showToast('导出 CSV 失败：' + ((err && err.message) || '网络错误'), true);
      });
  }

  function exportFilteredCsv() {
    if (state.csvExporting) return;
    // 导出前立即冲刷未决搜索防抖，确保导出结果与搜索框最新文字严格一致
    if (typeof App.flushTableSearchDebounce === 'function') App.flushTableSearchDebounce();

    if (state.tableTab === 'model') {
      exportModelSummaryCsv();
      return;
    }
    if (state.tableTab === 'tool') {
      if (typeof App.exportToolSummaryCsv === 'function') App.exportToolSummaryCsv();
      return;
    }
    if (App.ApiClient) {
      exportServerConversationsCsv();
      return;
    }
    App.showToast('当前没有可导出的会话记录', true);
  }

  function copyText(text, btn) {
    if (!text) return;
    function onCopied() {
      btn.textContent = '已复制 ✓';
      if (state.copyTimer) clearTimeout(state.copyTimer);
      state.copyTimer = setTimeout(function () { btn.textContent = '复制 ID'; }, 1800);
      App.showToast('会话 ID 已复制到剪贴板');
    }
    function fallbackCopy() {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand('copy') === true; } catch (e) { ok = false; }
      document.body.removeChild(ta);
      if (ok) onCopied();
      else App.showToast('复制失败，请手动选择复制', true);
    }
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(text).then(onCopied, fallbackCopy);
    } else {
      fallbackCopy();
    }
  }

  App.csvCell = csvCell;
  App.downloadCsvLines = downloadCsvLines;
  App.countCsvDataRows = countCsvDataRows;
  App.exportModelSummaryCsv = exportModelSummaryCsv;
  App.exportFilteredCsv = exportFilteredCsv;
  App.copyText = copyText;
})(typeof window !== 'undefined' ? window : globalThis);
