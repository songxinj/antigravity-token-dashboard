/* Antigravity Token Dashboard - Model Summary Table Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var compareText = App.compareText;
  var dom = App.dom;
  var dualParts = App.dualParts;
  var escapeHtml = App.escapeHtml;
  var fmtFull = App.fmtFull;
  var fmtSpeed = App.fmtSpeed;
  var fmtSpeedNum = App.fmtSpeedNum;
  var getSemanticColors = App.getSemanticColors;
  var state = App.state;
  var computeCostFromModelArrays = App.computeCostFromModelArrays;
  var fmtMoney = App.fmtMoney;
  var numCell = App.numCell;
  var syncTableTabMeta = App.syncTableTabMeta;

  // Per-aggregate WeakMap cache for per-model speed quantiles so pricing/sort/search edits never re-sort Float64Arrays
  var modelSpeedQuantileCache = typeof WeakMap === 'function' ? new WeakMap() : null;

  function getModelSpeedQuantiles(agg, modelIdx) {
    var ms = agg && agg.modelSpeeds ? agg.modelSpeeds[modelIdx] : null;
    var arr = ms && ms.speeds ? ms.speeds : null;
    var len = arr ? arr.length : 0;
    if (!len) {
      return { samples: 0, p50: null, p90: null, weighted: null };
    }
    var derivedMap = agg && agg.derived && agg.derived.modelSpeedQuantiles instanceof Map
      ? agg.derived.modelSpeedQuantiles
      : null;
    var cacheMap = derivedMap;
    if (!cacheMap && modelSpeedQuantileCache && agg && typeof agg === 'object') {
      cacheMap = modelSpeedQuantileCache.get(agg);
      if (!cacheMap) {
        cacheMap = new Map();
        modelSpeedQuantileCache.set(agg, cacheMap);
      }
    }
    if (cacheMap) {
      var cached = cacheMap.get(modelIdx);
      if (cached && cached.arrRef === arr && cached.len === len && cached.outSum === ms.outSum && cached.durSum === ms.durSum) {
        return cached.stats;
      }
    }
    var sorted = App.sortNumeric(arr);
    var stats = {
      samples: len,
      p50: App.calcPercentile(sorted, 0.5),
      p90: App.calcPercentile(sorted, 0.9),
      weighted: ms.durSum > 0 ? ms.outSum / ms.durSum : null
    };
    if (cacheMap) {
      cacheMap.set(modelIdx, { arrRef: arr, len: len, outSum: ms.outSum, durSum: ms.durSum, stats: stats });
    }
    return stats;
  }

  function buildModelSummaryRows(agg) {
    if (!agg || !state.raw) return [];
    var models = state.raw.models;
    var cost = computeCostFromModelArrays(models, agg.modelInput, agg.modelCache, agg.modelOutput);
    agg.derived.cost = cost;
    var out = [];

    if (Array.isArray(agg.serverModelsSummary)) {
      for (var smi = 0; smi < agg.serverModelsSummary.length; smi++) {
        var sm = agg.serverModelsSummary[smi];
        var mIdx = Number(sm.model_idx);
        var sTot = Number(sm.total) || 0;
        var sReqs = Number(sm.requests) || 0;
        if (sTot <= 0 && sReqs <= 0) continue;
        var sName = String(sm.name || (models[mIdx] || 'unknown'));
        var sInp = Number(sm.input) || 0;
        var sCch = Number(sm.cache_read) || 0;
        var sOut = Number(sm.output) || 0;
        var sNonOut = sInp + sCch;
        var sCacheRate = sNonOut > 0 ? (sCch / sNonOut) * 100 : null;
        var sAvg = sReqs > 0 ? Math.round(sTot / sReqs) : 0;
        var sSpdCnt = Number(sm.speed_samples) || 0;
        out.push({
          modelIdx: mIdx,
          name: sName,
          searchName: sName.toLowerCase(),
          requests: sReqs,
          input: sInp,
          cache_read: sCch,
          output: sOut,
          total: sTot,
          cacheRate: sCacheRate,
          avgPerReq: sAvg,
          speedSamples: sSpdCnt,
          speedP50: (sm.p50_speed !== null && sm.p50_speed !== undefined) ? Number(sm.p50_speed) : null,
          speedP90: (sm.p90_speed !== null && sm.p90_speed !== undefined) ? Number(sm.p90_speed) : null,
          speedWeighted: (sm.weighted_speed !== null && sm.weighted_speed !== undefined) ? Number(sm.weighted_speed) : null,
          costUsd: (mIdx >= 0 && mIdx < cost.perModel.length) ? (cost.perModel[mIdx] || 0) : 0,
          savedUsd: (mIdx >= 0 && mIdx < cost.perModelSaved.length) ? (cost.perModelSaved[mIdx] || 0) : 0
        });
      }
      return out;
    }

    for (var i = 0; i < models.length; i++) {
      var tot = agg.modelTotals[i] || 0;
      var reqs = agg.modelReqs[i] || 0;
      if (tot <= 0 && reqs <= 0) continue;
      var name = String(models[i] || 'unknown');
      var inp = agg.modelInput[i] || 0;
      var cch = agg.modelCache[i] || 0;
      var outTok = agg.modelOutput[i] || 0;
      var nonOut = inp + cch;
      var cacheRate = nonOut > 0 ? (cch / nonOut) * 100 : null;
      var avgPerReq = reqs > 0 ? Math.round(tot / reqs) : 0;
      var qStats = getModelSpeedQuantiles(agg, i);
      out.push({
        modelIdx: i,
        name: name,
        searchName: name.toLowerCase(),
        requests: reqs,
        input: inp,
        cache_read: cch,
        output: outTok,
        total: tot,
        cacheRate: cacheRate,
        avgPerReq: avgPerReq,
        speedSamples: qStats.samples,
        speedP50: qStats.p50,
        speedP90: qStats.p90,
        speedWeighted: qStats.weighted,
        costUsd: cost.perModel[i] || 0,
        savedUsd: cost.perModelSaved[i] || 0
      });
    }
    return out;
  }

  function applyModelTableFilterSortAndRender() {
    if (!state.agg) return;
    var allRows = buildModelSummaryRows(state.agg);
    var q = state.modelTableSearch.trim().toLowerCase();
    var filtered = q
      ? allRows.filter(function (r) { return r.searchName.indexOf(q) !== -1; })
      : allRows;

    var key = state.modelSortKey;
    var dir = state.modelSortDir === 'asc' ? 1 : -1;
    filtered.sort(function (a, b) {
      if (key === 'name') {
        var c = compareText(a.name, b.name);
        return c !== 0 ? c * dir : b.total - a.total;
      }
      if (key === 'cacheRate' || key === 'speedP50') {
        var av = a[key];
        var bv = b[key];
        if (av === null && bv === null) return b.total - a.total;
        if (av === null) return 1;
        if (bv === null) return -1;
        if (av !== bv) return (av - bv) * dir;
        return b.total - a.total;
      }
      var diff = (Number(a[key]) || 0) - (Number(b[key]) || 0);
      if (diff !== 0) return diff * dir;
      return b.total - a.total;
    });

    state.filteredModelRows = filtered;
    renderModelTableUI();
  }

  function renderModelTableUI() {
    if (!dom.modelTableBody || !state.agg) return;
    syncTableTabMeta();

    for (var h = 0; h < dom.modelSortHeaders.length; h++) {
      var th = dom.modelSortHeaders[h];
      var col = th.getAttribute('data-model-sort');
      var active = col === state.modelSortKey;
      th.classList.remove('active-sort', 'asc', 'desc');
      if (active) th.classList.add('active-sort', state.modelSortDir);
      th.setAttribute('aria-sort', active ? (state.modelSortDir === 'asc' ? 'ascending' : 'descending') : 'none');
    }

    var rows = state.filteredModelRows || [];
    var totalReqs = state.agg.reqCount || 0;
    var cur = state.pricing.currency;
    var sem = getSemanticColors();
    var soloModel = state.selectedModels.size === 1 ? Array.from(state.selectedModels)[0] : null;

    if (rows.length === 0) {
      dom.modelTableBody.innerHTML = '';
      if (dom.modelTableEmptyMsg) dom.modelTableEmptyMsg.hidden = false;
      if (dom.modelTableFootInfo) {
        dom.modelTableFootInfo.textContent = '共 0 个活跃模型 · 点击模型行可快速筛选';
      }
      return;
    }

    if (dom.modelTableEmptyMsg) dom.modelTableEmptyMsg.hidden = true;
    var htmlParts = new Array(rows.length);
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var color = state.modelColorMap[r.modelIdx] || sem.accent;
      var isSolo = soloModel === r.modelIdx;
      var reqShare = totalReqs > 0 ? ((r.requests / totalReqs) * 100).toFixed(1) + '%' : '0.0%';
      var reqDual = dualParts(r.requests);
      var reqCellHtml = '<td class="col-num" title="' + escapeHtml(reqDual.full + ' 次请求（占 ' + reqShare + '）') + '">' +
        '<div class="dual-num"><span class="dual-main">' + escapeHtml(reqDual.compact) + '</span>' +
        (reqDual.same ? '' : '<span class="dual-sub">' + escapeHtml(reqDual.full) + '</span>') +
        '</div></td>';

      var rateCellHtml;
      if (r.cacheRate === null) {
        rateCellHtml = '<td class="col-num" title="无输入与缓存记录"><span class="rate-val" style="color:var(--muted)">—</span></td>';
      } else {
        var rateLvl = r.cacheRate >= 80 ? 'is-high' : r.cacheRate >= 50 ? 'is-mid' : 'is-low';
        var rateStr = r.cacheRate.toFixed(1) + '%';
        rateCellHtml = '<td class="col-num" title="' + escapeHtml('缓存命中率 ' + rateStr + '（缓存 ' + fmtFull(r.cache_read) + ' / 非输出 ' + fmtFull(r.input + r.cache_read) + '）') + '">' +
          '<div class="rate-cell">' +
            '<span class="rate-val">' + escapeHtml(rateStr) + '</span>' +
            '<span class="rate-bar" aria-hidden="true"><span class="rate-bar-fill ' + rateLvl + '" style="width:' + Math.min(100, Math.max(0, r.cacheRate)).toFixed(1) + '%"></span></span>' +
          '</div></td>';
      }

      var speedCellHtml;
      if (r.speedSamples > 0 && r.speedP50 !== null) {
        var spSub = '均 ' + fmtSpeedNum(r.speedWeighted) + ' · P90 ' + fmtSpeedNum(r.speedP90);
        var spTitle = 'P50 ' + fmtSpeed(r.speedP50) + ' · 加权均速 ' + fmtSpeed(r.speedWeighted) + ' · P90 ' + fmtSpeed(r.speedP90) + '（有效样本 ' + fmtFull(r.speedSamples) + ' 条）';
        speedCellHtml = '<td class="col-num cell-speed" title="' + escapeHtml(spTitle) + '">' +
          '<div class="model-speed-cell">' +
            '<span class="model-speed-main">' + escapeHtml(fmtSpeed(r.speedP50)) + '</span>' +
            '<span class="model-speed-sub">' + escapeHtml(spSub) + '</span>' +
          '</div></td>';
      } else {
        speedCellHtml = '<td class="col-num cell-speed" title="无有效速度样本">—</td>';
      }

      var costStr = fmtMoney(r.costUsd, cur);
      var savedStr = r.savedUsd > 0 ? fmtMoney(r.savedUsd, cur) : '';
      var costTitle = '预估费用 ' + costStr + (savedStr ? (' · 缓存已省 ' + savedStr) : '');
      var costCellHtml = '<td class="col-num" title="' + escapeHtml(costTitle) + '">' +
        '<div class="model-cost-cell">' +
          '<span class="model-cost-main">' + escapeHtml(costStr) + '</span>' +
          (savedStr ? '<span class="model-cost-saved">省 ' + escapeHtml(savedStr) + '</span>' : '') +
        '</div></td>';

      htmlParts[i] =
        '<tr data-model-idx="' + r.modelIdx + '"' + (isSolo ? ' class="row-active"' : '') + ' tabindex="0" title="' + escapeHtml(isSolo ? '点击恢复全部模型' : '点击筛选该模型') + '">' +
          '<td><span class="model-summary-name"><span class="model-dot" style="background:' + escapeHtml(color) + '"></span>' +
            '<span class="model-summary-name-text" title="' + escapeHtml(r.name) + '">' + escapeHtml(r.name) + '</span></span></td>' +
          reqCellHtml +
          numCell(r.input) +
          numCell(r.cache_read) +
          numCell(r.output) +
          numCell(r.total, 'cell-total') +
          rateCellHtml +
          numCell(r.avgPerReq) +
          speedCellHtml +
          costCellHtml +
        '</tr>';
    }

    dom.modelTableBody.innerHTML = htmlParts.join('');
    if (dom.modelTableFootInfo) {
      dom.modelTableFootInfo.textContent = soloModel !== null
        ? ('当前已单独筛选：' + rows[0].name + ' · 再次点击该行恢复全部模型')
        : ('共 ' + fmtFull(rows.length) + ' 个活跃模型 · 点击模型行可快速筛选');
    }
  }


  App.getModelSpeedQuantiles = getModelSpeedQuantiles;
  App.buildModelSummaryRows = buildModelSummaryRows;
  App.applyModelTableFilterSortAndRender = applyModelTableFilterSortAndRender;
  App.renderModelTableUI = renderModelTableUI;
})(typeof window !== 'undefined' ? window : globalThis);
