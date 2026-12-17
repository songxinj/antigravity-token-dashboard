/* Antigravity Token Dashboard - CSV Export (Client & Server) & Clipboard Helpers */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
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

  function downloadCsvLines(lines, filePrefix, toastMsg) {
    var pad2 = App.pad2;
    var csvContent = '\uFEFF' + lines.join('\r\n');
    var blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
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
    setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 1000);

    App.showToast(toastMsg);
  }

  function exportModelSummaryCsv() {
    var rows = state.filteredModelRows;
    if (!rows || rows.length === 0) {
      App.showToast('当前没有可导出的模型记录', true);
      return;
    }
    var cur = state.pricing.currency;
    var totReq = state.agg ? state.agg.reqCount : 0;
    var totTok = state.agg ? state.agg.totalTokens : 0;
    var header = [
      '模型', '请求数', '请求占比', '输入Token', '缓存读取Token', '输出Token', '总Token', 'Token占比',
      '缓存命中率', '单次均值Token', 'P50速度 (tok/s)', '加权均速 (tok/s)', 'P90速度 (tok/s)', '速度样本数',
      '预估费用 (USD)', '预估费用 (' + cur + ')', '缓存已节省 (' + cur + ')'
    ];
    var lines = [header.map(csvCell).join(',')];
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      lines.push([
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
        r.costUsd.toFixed(4),
        App.fmtMoney(r.costUsd, cur),
        App.fmtMoney(r.savedUsd, cur)
      ].map(csvCell).join(','));
    }
    downloadCsvLines(lines, 'antigravity-models', '已导出 ' + App.fmtFull(rows.length) + ' 个模型汇总');
  }

  function exportFilteredCsv() {
    if (state.tableTab === 'model') {
      exportModelSummaryCsv();
      return;
    }
    if (state.tableTab === 'tool') {
      if (typeof App.exportToolSummaryCsv === 'function') App.exportToolSummaryCsv();
      return;
    }
    if (state.dataMode === 'server' && App.ApiClient) {
      var totalSrv = state.serverConvPage ? state.serverConvPage.total : 0;
      if (!(totalSrv > 0)) {
        App.showToast('当前没有可导出的会话记录', true);
        return;
      }
      var csvUrl = App.ApiClient.buildExportConversationsCsvUrl();
      fetch(csvUrl, { method: 'GET', cache: 'no-store' })
        .then(function (res) {
          if (!res.ok) throw new Error('HTTP ' + res.status);
          return res.blob();
        })
        .then(function (blob) {
          var pad2 = App.pad2;
          var url = URL.createObjectURL(blob);
          var now = new Date();
          var fileName = 'antigravity-token-' +
            now.getFullYear() + pad2(now.getMonth() + 1) + pad2(now.getDate()) +
            '-' + pad2(now.getHours()) + pad2(now.getMinutes()) + pad2(now.getSeconds()) + '.csv';
          var a = document.createElement('a');
          a.href = url;
          a.download = fileName;
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
          App.showToast('已导出 ' + App.fmtFull(totalSrv) + ' 个会话（子代理已合并）');
        })
        .catch(function (err) {
          App.showToast('导出 CSV 失败：' + ((err && err.message) || '网络错误'), true);
        });
      return;
    }
    var rows = state.filteredRows;
    if (!rows || rows.length === 0) {
      App.showToast('当前没有可导出的会话记录', true);
      return;
    }

    var header = [
      '会话ID', '标题', '类型', 'Agent', '工作区', '工作区路径', '主要模型',
      '合并子代理数', '请求数', '输入Token', '缓存读取Token', '输出Token', '总Token', '其中子代理Token',
      '均速 (tok/s)', '缓存命中率', '用户消息数（全会话，含子代理）', '首次活跃时间', '最后活跃时间'
    ];
    var lines = [header.map(csvCell).join(',')];

    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var denom = r.input + r.cache_read;
      lines.push([
        r.id,
        r.title,
        r.isOrphanSub ? '子代理（父会话缺失）' : '主会话',
        r.agent,
        r.workspace,
        r.workspace_path,
        r.mainModel,
        r.subCount,
        r.requests,
        r.input,
        r.cache_read,
        r.output,
        r.total,
        r.subTokens,
        r.avgSpeed !== null ? App.fmtSpeedNum(r.avgSpeed) : '—',
        denom > 0 ? ((r.cache_read / denom) * 100).toFixed(1) + '%' : '0.0%',
        r.user_msgs,
        App.formatEpochLocal(r.first_ts, true),
        App.formatEpochLocal(r.last_ts, true)
      ].map(csvCell).join(','));
    }

    downloadCsvLines(lines, 'antigravity-token', '已导出 ' + App.fmtFull(rows.length) + ' 个会话（子代理已合并）');
  }

  function copyText(text, btn) {
    if (!text) return;
    function onCopied() {
      btn.textContent = '已复制 ✓';
      if (state.copyTimer) clearTimeout(state.copyTimer);
      state.copyTimer = setTimeout(function () {
        btn.textContent = '复制 ID';
      }, 1800);
      App.showToast('会话 ID 已复制到剪贴板');
    }
    function onFailed() {
      App.showToast('复制失败，请手动选择复制', true);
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
      try {
        ok = document.execCommand('copy') === true;
      } catch (e) {
        ok = false;
      }
      document.body.removeChild(ta);
      if (ok) onCopied();
      else onFailed();
    }

    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(text).then(onCopied, fallbackCopy);
    } else {
      fallbackCopy();
    }
  }

  App.csvCell = csvCell;
  App.downloadCsvLines = downloadCsvLines;
  App.exportModelSummaryCsv = exportModelSummaryCsv;
  App.exportFilteredCsv = exportFilteredCsv;
  App.copyText = copyText;
})(typeof window !== 'undefined' ? window : globalThis);
