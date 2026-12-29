/* Antigravity Token Dashboard - Model Summary Table Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  // Per-aggregate WeakMap cache for per-model speed quantiles so pricing/sort/search edits never re-sort Float64Arrays
  var modelSpeedQuantileCache = typeof WeakMap === 'function' ? new WeakMap() : null;

  function getModelSpeedQuantiles(agg, modelIdx) {
    var ms = agg && agg.modelSpeeds ? agg.modelSpeeds[modelIdx] : null;
    var arr = ms && ms.speeds ? ms.speeds : null;
    var len = arr ? arr.length : 0;
    if (!len) return { samples: 0, p50: null, p90: null, weighted: null };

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

  function buildServerModelSummaryRows(list, models, cost) {
    var out = [];
    for (var i = 0; i < list.length; i++) {
      var sm = list[i];
      var mIdx = Number(sm.model_idx);
      var sTot = Number(sm.total) || 0;
      var sReqs = Number(sm.requests) || 0;
      if (sTot <= 0 && sReqs <= 0) continue;
      var sName = String(sm.name || (models[mIdx] || 'unknown'));
      var sInp = Number(sm.input) || 0;
      var sCch = Number(sm.cache_read) || 0;
      var sOut = Number(sm.output) || 0;
      var sNonOut = sInp + sCch;
      out.push({
        modelIdx: mIdx,
        name: sName,
        searchName: sName.toLowerCase(),
        requests: sReqs,
        input: sInp,
        cache_read: sCch,
        output: sOut,
        total: sTot,
        cacheRate: sNonOut > 0 ? (sCch / sNonOut) * 100 : null,
        avgPerReq: sReqs > 0 ? Math.round(sTot / sReqs) : 0,
        speedSamples: Number(sm.speed_samples) || 0,
        speedP50: (sm.p50_speed !== null && sm.p50_speed !== undefined) ? Number(sm.p50_speed) : null,
        speedP90: (sm.p90_speed !== null && sm.p90_speed !== undefined) ? Number(sm.p90_speed) : null,
        speedWeighted: (sm.weighted_speed !== null && sm.weighted_speed !== undefined) ? Number(sm.weighted_speed) : null,
        ttftSamples: Number(sm.ttft_samples) || 0,
        ttftP50: App.toFiniteNumberOrNull ? App.toFiniteNumberOrNull(sm.p50_ttft_s) : ((sm.p50_ttft_s !== null && sm.p50_ttft_s !== undefined) ? Number(sm.p50_ttft_s) : null),
        ttftP90: App.toFiniteNumberOrNull ? App.toFiniteNumberOrNull(sm.p90_ttft_s) : ((sm.p90_ttft_s !== null && sm.p90_ttft_s !== undefined) ? Number(sm.p90_ttft_s) : null),
        ttftAvg: App.toFiniteNumberOrNull ? App.toFiniteNumberOrNull(sm.avg_ttft_s) : ((sm.avg_ttft_s !== null && sm.avg_ttft_s !== undefined) ? Number(sm.avg_ttft_s) : null),
        costUsd: (mIdx >= 0 && mIdx < cost.perModel.length) ? (cost.perModel[mIdx] || 0) : 0,
        savedUsd: (mIdx >= 0 && mIdx < cost.perModelSaved.length) ? (cost.perModelSaved[mIdx] || 0) : 0
      });
    }
    return out;
  }

  function getModelTtftQuantiles(rawTtfts) {
    if (!Array.isArray(rawTtfts) || !rawTtfts.length) {
      return { samples: 0, p50: null, p90: null, avg: null };
    }
    var sorted = App.sortNumeric(rawTtfts);
    var sum = 0;
    for (var i = 0; i < sorted.length; i++) sum += sorted[i];
    return {
      samples: sorted.length,
      p50: App.calcPercentile(sorted, 0.5),
      p90: App.calcPercentile(sorted, 0.9),
      avg: sum / sorted.length
    };
  }

  function buildModelSummaryRows(agg, reuseCost) {
    if (!agg || !state.raw) return [];
    var models = state.raw.models;
    // 仅在渲染管线刚算完 renderCostSummary 后复用 agg.derived.cost；外部直接调用仍实时重算
    var cost = (reuseCost && agg.derived && agg.derived.cost)
      ? agg.derived.cost
      : App.computeCostFromModelArrays(models, agg.modelInput, agg.modelCache, agg.modelOutput);
    agg.derived.cost = cost;
    if (Array.isArray(agg.serverModelsSummary)) {
      return buildServerModelSummaryRows(agg.serverModelsSummary, models, cost);
    }

    var out = [];
    for (var i = 0; i < models.length; i++) {
      var tot = agg.modelTotals[i] || 0;
      var reqs = agg.modelReqs[i] || 0;
      if (tot <= 0 && reqs <= 0) continue;
      var name = String(models[i] || 'unknown');
      var inp = agg.modelInput[i] || 0;
      var cch = agg.modelCache[i] || 0;
      var nonOut = inp + cch;
      var qStats = getModelSpeedQuantiles(agg, i);
      var tStats = getModelTtftQuantiles(agg.modelTtfts && agg.modelTtfts[i]);
      out.push({
        modelIdx: i, name: name, searchName: name.toLowerCase(),
        requests: reqs, input: inp, cache_read: cch, output: agg.modelOutput[i] || 0, total: tot,
        cacheRate: nonOut > 0 ? (cch / nonOut) * 100 : null,
        avgPerReq: reqs > 0 ? Math.round(tot / reqs) : 0,
        speedSamples: qStats.samples, speedP50: qStats.p50, speedP90: qStats.p90, speedWeighted: qStats.weighted,
        ttftSamples: tStats.samples, ttftP50: tStats.p50, ttftP90: tStats.p90, ttftAvg: tStats.avg,
        costUsd: cost.perModel[i] || 0, savedUsd: cost.perModelSaved[i] || 0
      });
    }
    return out;
  }

  function applyModelTableFilterSortAndRender(opts) {
    if (!state.agg) return;
    var allRows = buildModelSummaryRows(state.agg, Boolean(opts && opts.reuseCost));
    var q = state.modelTableSearch.trim().toLowerCase();
    var filtered = q
      ? allRows.filter(function (r) { return r.searchName.indexOf(q) !== -1; })
      : allRows;

    var key = state.modelSortKey;
    var dir = state.modelSortDir === 'asc' ? 1 : -1;
    filtered.sort(function (a, b) {
      if (key === 'name') {
        var c = App.compareText(a.name, b.name);
        return c !== 0 ? c * dir : b.total - a.total;
      }
      if (key === 'cacheRate' || key === 'speedP50' || key === 'ttftP50') {
        var av = a[key];
        var bv = b[key];
        if (av === null && bv === null) return b.total - a.total;
        if (av === null) return 1;
        if (bv === null) return -1;
        return av !== bv ? (av - bv) * dir : (b.total - a.total);
      }
      var diff = (Number(a[key]) || 0) - (Number(b[key]) || 0);
      return diff !== 0 ? diff * dir : (b.total - a.total);
    });

    state.filteredModelRows = filtered;
    renderModelTableUI();
  }

  function buildModelTtftCellHtml(r) {
    var fmtTtft = typeof App.formatTtft === 'function' ? App.formatTtft : function (v) { return v > 0 ? v.toFixed(2) + ' s' : '—'; };
    var mainVal = (r.ttftP50 !== null && r.ttftP50 > 0) ? r.ttftP50 : ((r.ttftAvg !== null && r.ttftAvg > 0) ? r.ttftAvg : null);
    if (!(r.ttftSamples > 0) || mainVal === null) {
      return '<td class="col-num cell-ttft" title="暂无首字计时样本">—</td>';
    }
    var subParts = [];
    if (r.ttftAvg !== null && r.ttftAvg > 0) subParts.push('均 ' + fmtTtft(r.ttftAvg));
    if (r.ttftP90 !== null && r.ttftP90 > 0) subParts.push('P90 ' + fmtTtft(r.ttftP90));
    var title = '首字中位数 ' + fmtTtft(mainVal) +
      (r.ttftAvg !== null && r.ttftAvg > 0 ? (' · 平均 ' + fmtTtft(r.ttftAvg)) : '') +
      (r.ttftP90 !== null && r.ttftP90 > 0 ? (' · P90 ' + fmtTtft(r.ttftP90)) : '') +
      '（有效样本 ' + App.fmtFull(r.ttftSamples) + ' 条）';
    return '<td class="col-num cell-ttft" title="' + App.escapeHtml(title) + '"><div class="model-speed-cell"><span class="model-speed-main">' +
      App.escapeHtml(fmtTtft(mainVal)) + '</span>' +
      (subParts.length ? '<span class="model-speed-sub">' + App.escapeHtml(subParts.join(' · ')) + '</span>' : '') + '</div></td>';
  }

  function buildModelTableRowHtml(r, totalReqs, cur, sem, soloModel) {
    var escapeHtml = App.escapeHtml;
    var fmtFull = App.fmtFull;
    var fmtSpeed = App.fmtSpeed;
    var fmtSpeedNum = App.fmtSpeedNum;
    var fmtMoney = App.fmtMoney;
    var numCell = App.numCell;

    var color = state.modelColorMap[r.modelIdx] || sem.accent;
    var isSolo = soloModel === r.modelIdx;
    var reqShare = totalReqs > 0 ? ((r.requests / totalReqs) * 100).toFixed(1) + '%' : '0.0%';
    var reqDual = App.dualParts(r.requests);
    var reqCellHtml = '<td class="col-num" title="' + escapeHtml(reqDual.full + ' 次请求（占 ' + reqShare + '）') + '"><div class="dual-num"><span class="dual-main">' +
      escapeHtml(reqDual.compact) + '</span>' + (reqDual.same ? '' : '<span class="dual-sub">' + escapeHtml(reqDual.full) + '</span>') + '</div></td>';

    var rateCellHtml = '<td class="col-num" title="无输入与缓存记录"><span class="rate-val" style="color:var(--muted)">—</span></td>';
    if (r.cacheRate !== null) {
      var rateLvl = r.cacheRate >= 80 ? 'is-high' : r.cacheRate >= 50 ? 'is-mid' : 'is-low';
      var rateStr = r.cacheRate.toFixed(1) + '%';
      rateCellHtml = '<td class="col-num" title="' + escapeHtml('缓存命中率 ' + rateStr + '（缓存 ' + fmtFull(r.cache_read) + ' / 非输出 ' + fmtFull(r.input + r.cache_read) + '）') + '">' +
        '<div class="rate-cell"><span class="rate-val">' + escapeHtml(rateStr) + '</span><span class="rate-bar" aria-hidden="true"><span class="rate-bar-fill ' + rateLvl + '" style="width:' + Math.min(100, Math.max(0, r.cacheRate)).toFixed(1) + '%"></span></span></div></td>';
    }

    var speedCellHtml = '<td class="col-num cell-speed" title="无有效速度样本">—</td>';
    if (r.speedSamples > 0 && r.speedP50 !== null) {
      var spSub = '均 ' + fmtSpeedNum(r.speedWeighted) + ' · P90 ' + fmtSpeedNum(r.speedP90);
      var spTitle = '中位数 ' + fmtSpeed(r.speedP50) + ' · 加权均速 ' + fmtSpeed(r.speedWeighted) + ' · P90 ' + fmtSpeed(r.speedP90) + '（有效样本 ' + fmtFull(r.speedSamples) + ' 条）';
      speedCellHtml = '<td class="col-num cell-speed" title="' + escapeHtml(spTitle) + '"><div class="model-speed-cell"><span class="model-speed-main">' + escapeHtml(fmtSpeed(r.speedP50)) + '</span><span class="model-speed-sub">' + escapeHtml(spSub) + '</span></div></td>';
    }

    var costStr = fmtMoney(r.costUsd, cur);
    var savedStr = r.savedUsd > 0 ? fmtMoney(r.savedUsd, cur) : '';
    var costCellHtml = '<td class="col-num" title="' + escapeHtml('预估费用 ' + costStr + (savedStr ? (' · 缓存已省 ' + savedStr) : '')) + '"><div class="model-cost-cell"><span class="model-cost-main">' + escapeHtml(costStr) + '</span>' + (savedStr ? '<span class="model-cost-saved">省 ' + escapeHtml(savedStr) + '</span>' : '') + '</div></td>';

    return '<tr data-model-idx="' + r.modelIdx + '"' + (isSolo ? ' class="row-active"' : '') + ' tabindex="0" title="' + escapeHtml(isSolo ? '点击恢复全部模型' : '点击筛选该模型') + '">' +
      '<td><span class="model-summary-name"><span class="model-dot" style="background:' + escapeHtml(color) + '"></span><span class="model-summary-name-text" title="' + escapeHtml(r.name) + '">' + escapeHtml(r.name) + '</span></span></td>' +
      reqCellHtml + numCell(r.input) + numCell(r.cache_read) + numCell(r.output) + numCell(r.total, 'cell-total') +
      rateCellHtml + numCell(r.avgPerReq) + speedCellHtml + buildModelTtftCellHtml(r) + costCellHtml + '</tr>';
  }

  function renderModelTableUI() {
    if (!dom.modelTableBody || !state.agg) return;
    App.syncTableTabMeta();

    for (var h = 0; h < dom.modelSortHeaders.length; h++) {
      var th = dom.modelSortHeaders[h];
      var active = th.getAttribute('data-model-sort') === state.modelSortKey;
      th.classList.remove('active-sort', 'asc', 'desc');
      if (active) th.classList.add('active-sort', state.modelSortDir);
      th.setAttribute('aria-sort', active ? (state.modelSortDir === 'asc' ? 'ascending' : 'descending') : 'none');
    }

    var rows = state.filteredModelRows || [];
    if (rows.length === 0) {
      dom.modelTableBody.innerHTML = '';
      if (dom.modelTableEmptyMsg) {
        dom.modelTableEmptyMsg.hidden = false;
        if (typeof App.syncTableEmptyState === 'function') App.syncTableEmptyState('model', dom.modelTableEmptyMsg, state.modelTableSearch);
      }
      if (dom.modelTableFootInfo) dom.modelTableFootInfo.textContent = '共 0 个活跃模型 · 点击模型行可快速筛选';
      return;
    }

    if (dom.modelTableEmptyMsg) dom.modelTableEmptyMsg.hidden = true;
    var totalReqs = state.agg.reqCount || 0;
    var cur = state.pricing.currency;
    var sem = App.getSemanticColors();
    var soloModel = state.selectedModels.size === 1 ? Array.from(state.selectedModels)[0] : null;
    var htmlParts = new Array(rows.length);
    for (var i = 0; i < rows.length; i++) {
      htmlParts[i] = buildModelTableRowHtml(rows[i], totalReqs, cur, sem, soloModel);
    }

    dom.modelTableBody.innerHTML = htmlParts.join('');
    if (dom.modelTableFootInfo) {
      dom.modelTableFootInfo.textContent = soloModel !== null
        ? ('当前已单独筛选：' + rows[0].name + ' · 再次点击该行恢复全部模型')
        : ('共 ' + App.fmtFull(rows.length) + ' 个活跃模型 · 点击模型行可快速筛选');
    }
  }

  App.getModelSpeedQuantiles = getModelSpeedQuantiles;
  App.buildModelSummaryRows = buildModelSummaryRows;
  App.applyModelTableFilterSortAndRender = applyModelTableFilterSortAndRender;
  App.renderModelTableUI = renderModelTableUI;
})(typeof window !== 'undefined' ? window : globalThis);
