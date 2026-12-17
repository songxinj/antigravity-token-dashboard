/* Antigravity Token Dashboard - KPI Cards, PoP Deltas, Cost Strip & Sparklines Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var dualParts = App.dualParts;
  var fmtCompact = App.fmtCompact;
  var fmtFull = App.fmtFull;
  var fmtPct = App.fmtPct;
  var fmtSpeed = App.fmtSpeed;
  var fmtSpeedNum = App.fmtSpeedNum;
  var fmtDuration = App.fmtDuration;
  var getSemanticColors = App.getSemanticColors;
  var measureDashboardChartWidths = App.measureDashboardChartWidths;
  var pctStr = App.pctStr;
  var state = App.state;
  var computeCostFromModelArrays = App.computeCostFromModelArrays;
  var countCustomPriceOverrides = App.countCustomPriceOverrides;
  var fmtMoney = App.fmtMoney;
  var formatRateNum = App.formatRateNum;
  var syncCurrencyToggleUI = App.syncCurrencyToggleUI;

  function setDualMetric(valEl, exactEl, n, titleExtra) {
    if (!valEl) return;
    var p = dualParts(n);
    valEl.textContent = p.compact;
    valEl.title = p.full + (titleExtra ? ' · ' + titleExtra : '');
    if (exactEl) {
      exactEl.textContent = p.same ? '' : p.full;
      exactEl.classList.toggle('is-empty', p.same);
    }
  }

  function setSubText(el, text, title) {
    if (!el) return;
    el.textContent = text;
    el.title = title || text;
  }

  var DELTA_SVG_UP =
    '<svg class="delta-ico" viewBox="0 0 12 12" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M3 9L9 3M4.5 3H9v4.5" />' +
    '</svg>';

  var DELTA_SVG_DOWN =
    '<svg class="delta-ico" viewBox="0 0 12 12" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M3 3l6 6M9 4.5V9H4.5" />' +
    '</svg>';

  var DELTA_SVG_FLAT =
    '<svg class="delta-ico" viewBox="0 0 12 12" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true">' +
      '<path d="M2.5 6h7" />' +
    '</svg>';

  var DELTA_SVG_NEW =
    '<svg class="delta-ico" viewBox="0 0 12 12" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true">' +
      '<path d="M6 2.5v7M2.5 6h7" />' +
    '</svg>';

  function setVolumeDeltaBadge(el, currVal, prevVal, prevMeta, fmtValFn) {
    if (!el) return;
    if (!prevMeta || (currVal === 0 && prevVal === 0)) {
      el.hidden = true;
      el.innerHTML = '';
      el.title = '';
      el.className = 'kpi-delta tabular-nums';
      return;
    }
    var fmt = typeof fmtValFn === 'function' ? fmtValFn : fmtCompact;
    var currStr = fmt(currVal);
    var prevStr = fmt(prevVal);
    var prefix = prevMeta.label + '（' + prevMeta.rangeText + '）：';
    var cls = 'kpi-delta tabular-nums ';

    if (prevVal === 0 && currVal > 0) {
      el.innerHTML = DELTA_SVG_NEW + '<span>新增</span>';
      el.className = cls + 'is-new';
      el.title = prefix + '上期为 0，本期 ' + currStr;
      el.hidden = false;
      return;
    }

    var pct = ((currVal - prevVal) / prevVal) * 100;
    var absPct = Math.abs(pct);
    var signedPct = (pct >= 0 ? '+' : '') + pct.toFixed(1) + '%';
    var multNote = '';
    if (absPct < 0.05) {
      el.innerHTML = DELTA_SVG_FLAT + '<span>0.0%</span>';
      el.className = cls + 'is-flat';
    } else if (pct >= 1000) {
      var mult = currVal / prevVal;
      var multStr = (mult >= 100 ? String(Math.round(mult)) : mult.toFixed(1)) + '×';
      el.innerHTML = DELTA_SVG_UP + '<span>' + multStr + '</span>';
      el.className = cls + 'is-up';
      multNote = '，' + (mult >= 100 ? String(Math.round(mult)) : mult.toFixed(1)) + ' 倍';
    } else if (pct > 0) {
      el.innerHTML = DELTA_SVG_UP + '<span>' + absPct.toFixed(1) + '%</span>';
      el.className = cls + 'is-up';
    } else {
      el.innerHTML = DELTA_SVG_DOWN + '<span>' + absPct.toFixed(1) + '%</span>';
      el.className = cls + 'is-down';
    }
    el.title = prefix + prevStr + ' → ' + currStr + '（' + signedPct + multNote + '）';
    el.hidden = false;
  }

  function setRateDeltaBadge(el, currRate, prevRate, currNonOut, prevNonOut, prevMeta) {
    if (!el) return;
    if (!prevMeta || !(currNonOut > 0) || !(prevNonOut > 0)) {
      el.hidden = true;
      el.innerHTML = '';
      el.title = '';
      el.className = 'kpi-delta tabular-nums';
      return;
    }
    var currPct = currRate * 100;
    var prevPct = prevRate * 100;
    var diffPt = currPct - prevPct;
    var absPt = Math.abs(diffPt);
    var signedPt = (diffPt >= 0 ? '+' : '') + diffPt.toFixed(1) + ' 个百分点';
    var cls = 'kpi-delta tabular-nums ';
    if (absPt < 0.05) {
      el.innerHTML = DELTA_SVG_FLAT + '<span>0.0 pt</span>';
      el.className = cls + 'is-flat';
    } else if (diffPt > 0) {
      el.innerHTML = DELTA_SVG_UP + '<span>' + absPt.toFixed(1) + ' pt</span>';
      el.className = cls + 'is-up';
    } else {
      el.innerHTML = DELTA_SVG_DOWN + '<span>' + absPt.toFixed(1) + ' pt</span>';
      el.className = cls + 'is-down';
    }
    el.title = prevMeta.label + '（' + prevMeta.rangeText + '）：' + prevPct.toFixed(1) + '% → ' + currPct.toFixed(1) + '%（' + signedPt + '）';
    el.hidden = false;
  }

  function renderKpis(agg) {
    var prev = agg.prev || null;
    var fmtCount = function (n) { return fmtFull(Math.round(n)); };
    var fmtTok = function (n) {
      var p = dualParts(Math.round(n));
      return p.same ? p.full : (p.compact + ' (' + p.full + ')');
    };

    setDualMetric(dom.kpiValTotal, dom.kpiExactTotal, agg.totalTokens);
    setVolumeDeltaBadge(dom.kpiDeltaTotal, agg.totalTokens, prev ? prev.totalTokens : 0, prev, fmtTok);
    // 色块使用 CSS 变量，主题切换时无需重新渲染 KPI
    dom.kpiSubTotal.innerHTML =
      '<span class="mix"><i style="background:var(--c-input)"></i>输入 <strong>' + pctStr(agg.totalInput, agg.totalTokens) + '</strong></span>' +
      '<span class="mix"><i style="background:var(--c-cache)"></i>缓存 <strong>' + pctStr(agg.totalCache, agg.totalTokens) + '</strong></span>' +
      '<span class="mix"><i style="background:var(--c-output)"></i>输出 <strong>' + pctStr(agg.totalOutput, agg.totalTokens) + '</strong></span>';
    dom.kpiSubTotal.title = 'Token 构成：输入 ' + fmtFull(agg.totalInput) + ' · 缓存读取 ' + fmtFull(agg.totalCache) + ' · 输出 ' + fmtFull(agg.totalOutput);

    setDualMetric(dom.kpiValRequests, dom.kpiExactRequests, agg.reqCount);
    setVolumeDeltaBadge(dom.kpiDeltaRequests, agg.reqCount, prev ? prev.reqCount : 0, prev, fmtCount);
    var perDay = agg.activeDays > 0 ? agg.reqCount / agg.activeDays : 0;
    var perConv = agg.rootConvCount > 0 ? agg.reqCount / agg.rootConvCount : 0;
    if (agg.intraday) {
      var slotUnit = agg.intraday.bucketMin < 60 ? ('每 ' + agg.intraday.bucketMin + ' 分钟') : '小时';
      setSubText(
        dom.kpiSubRequests,
        '活跃 ' + agg.intraday.activeSlots + ' 个时段 · 每会话 ' + fmtCompact(Math.round(perConv)) + ' 次',
        '活跃 ' + agg.intraday.activeSlots + ' 个' + slotUnit + '时段；每个主会话平均 ' + fmtFull(Math.round(perConv)) + ' 次请求'
      );
    } else if (agg.activeDays <= 1) {
      setSubText(
        dom.kpiSubRequests,
        '活跃 ' + agg.activeHours + ' 个时段 · 每会话 ' + fmtCompact(Math.round(perConv)) + ' 次',
        '活跃 ' + agg.activeHours + ' 个小时时段；每个主会话平均 ' + fmtFull(Math.round(perConv)) + ' 次请求'
      );
    } else {
      setSubText(
        dom.kpiSubRequests,
        '日均 ' + fmtCompact(Math.round(perDay)) + ' 次 · 每会话 ' + fmtCompact(Math.round(perConv)) + ' 次',
        '活跃 ' + fmtFull(agg.activeDays) + ' 天，日均 ' + fmtFull(Math.round(perDay)) + ' 次；每个主会话平均 ' + fmtFull(Math.round(perConv)) + ' 次请求'
      );
    }

    setDualMetric(dom.kpiValConversations, dom.kpiExactConversations, agg.rootConvCount, '主会话数（子代理已合并）');
    setVolumeDeltaBadge(dom.kpiDeltaConversations, agg.rootConvCount, prev ? prev.mainConvs : 0, prev, fmtCount);
    setSubText(
      dom.kpiSubConversations,
      agg.includedSubCount > 0 ? '已合并 ' + fmtFull(agg.includedSubCount) + ' 个子代理会话' : '主会话 · 无子代理',
      '按主会话统计：' + fmtFull(agg.rootConvCount) + ' 个（含孤立子代理），另有 ' + fmtFull(agg.includedSubCount) + ' 个子代理的用量已合并到其主会话'
    );

    var rateText = (agg.cacheRate * 100).toFixed(1) + '%';
    dom.kpiValCacheRate.textContent = rateText;
    dom.kpiValCacheRate.title = 'cache_read / (input + cache_read) = ' + rateText;
    setRateDeltaBadge(
      dom.kpiDeltaCacheRate,
      agg.cacheRate,
      prev ? prev.cacheRate : 0,
      agg.totalInput + agg.totalCache,
      prev ? (prev.totalInput + prev.totalCache) : 0,
      prev
    );
    setSubText(
      dom.kpiSubCacheRate,
      '缓存 ' + fmtCompact(agg.totalCache) + ' / 非输出 ' + fmtCompact(agg.totalInput + agg.totalCache),
      '缓存读取 ' + fmtFull(agg.totalCache) + ' / (输入 + 缓存读取) ' + fmtFull(agg.totalInput + agg.totalCache)
    );

    setDualMetric(dom.kpiValInput, dom.kpiExactInput, agg.totalInput);
    setVolumeDeltaBadge(dom.kpiDeltaInput, agg.totalInput, prev ? prev.totalInput : 0, prev, fmtTok);
    setSubText(dom.kpiSubInput, '占总量 ' + pctStr(agg.totalInput, agg.totalTokens));
    setDualMetric(dom.kpiValCache, dom.kpiExactCache, agg.totalCache);
    setVolumeDeltaBadge(dom.kpiDeltaCache, agg.totalCache, prev ? prev.totalCache : 0, prev, fmtTok);
    setSubText(dom.kpiSubCache, '占总量 ' + pctStr(agg.totalCache, agg.totalTokens));
    setDualMetric(dom.kpiValOutput, dom.kpiExactOutput, agg.totalOutput);
    setVolumeDeltaBadge(dom.kpiDeltaOutput, agg.totalOutput, prev ? prev.totalOutput : 0, prev, fmtTok);
    setSubText(dom.kpiSubOutput, '占总量 ' + pctStr(agg.totalOutput, agg.totalTokens));

    var avgRounded = Math.round(agg.avgPerReq);
    var avgOut = agg.reqCount > 0 ? Math.round(agg.totalOutput / agg.reqCount) : 0;
    setDualMetric(dom.kpiValAvg, dom.kpiExactAvg, avgRounded);
    setVolumeDeltaBadge(dom.kpiDeltaAvg, agg.avgPerReq, prev ? prev.avgPerReq : 0, prev, fmtTok);
    setSubText(
      dom.kpiSubAvg,
      '其中输出均值 ' + fmtCompact(avgOut),
      '每请求平均输出 ' + fmtFull(avgOut) + ' Token（总 Token / 请求次数 = ' + fmtFull(avgRounded) + '）'
    );

    if (dom.kpiValSpeed) {
      var hasSpeed = (agg.speedSampleCount || 0) > 0 && agg.speedWeighted !== null && agg.speedWeighted !== undefined && isFinite(agg.speedWeighted);
      if (hasSpeed) {
        dom.kpiValSpeed.innerHTML = fmtSpeedNum(agg.speedWeighted) + '<span class="kpi-unit">tok/s</span>';
      } else {
        dom.kpiValSpeed.textContent = '—';
      }
      dom.kpiValSpeed.title = hasSpeed
        ? ('加权平均输出速度 ' + fmtSpeed(agg.speedWeighted) + '（有效输出 ' + fmtFull(agg.speedValidOutSum) + ' / 总耗时 ' + fmtDuration(agg.speedValidDurSum) + '）')
        : '当前筛选范围无有效输出速度样本';
      if (dom.kpiExactSpeed) {
        var avgDurTxt = agg.speedAvgDur !== null && agg.speedAvgDur !== undefined ? (agg.speedAvgDur.toFixed(1) + ' s') : '—';
        dom.kpiExactSpeed.textContent = hasSpeed ? ('均耗时 ' + avgDurTxt) : '';
        dom.kpiExactSpeed.classList.toggle('is-empty', !hasSpeed);
      }
      if (hasSpeed && prev && prev.speedWeighted !== null && prev.speedWeighted !== undefined && prev.speedWeighted > 0) {
        setVolumeDeltaBadge(dom.kpiDeltaSpeed, agg.speedWeighted, prev.speedWeighted, prev, fmtSpeed);
      } else if (dom.kpiDeltaSpeed) {
        dom.kpiDeltaSpeed.hidden = true;
        dom.kpiDeltaSpeed.innerHTML = '';
        dom.kpiDeltaSpeed.title = '';
        dom.kpiDeltaSpeed.className = 'kpi-delta tabular-nums';
      }
      if (dom.kpiSubSpeed) {
        var covTxt = (agg.reqCount > 0 && isFinite(agg.speedCoverage)) ? (agg.speedCoverage.toFixed(0) + '%') : '0%';
        setSubText(
          dom.kpiSubSpeed,
          hasSpeed ? ('P50 ' + fmtSpeedNum(agg.speedP50) + ' · P90 ' + fmtSpeedNum(agg.speedP90)) : '暂无有效速度样本',
          hasSpeed
            ? ('P50 ' + fmtSpeed(agg.speedP50) + ' · P90 ' + fmtSpeed(agg.speedP90) + ' · 覆盖 ' + covTxt + '（' + fmtFull(agg.speedSampleCount) + ' / ' + fmtFull(agg.reqCount) + '），点击查看详情')
            : '当前筛选范围暂无 dur > 0 的有效速度样本'
        );
      }
    }
  }

  var costMixSnapshot = null;
  var costMixActiveKey = '';
  var costMixEventsBound = false;

  function updateCostMixHint() {
    if (!dom.costMixHint || !dom.costMixCell) return;
    var active = costMixActiveKey && costMixSnapshot ? costMixSnapshot[costMixActiveKey] : null;
    if (active) {
      dom.costMixCell.setAttribute('data-active-mix', costMixActiveKey);
      dom.costMixHint.textContent = active.label + ' ' + active.money + ' · ' + active.pct;
      dom.costMixHint.setAttribute('data-mix-tone', costMixActiveKey);
    } else {
      dom.costMixCell.removeAttribute('data-active-mix');
      dom.costMixHint.textContent = '按计费项占比';
      dom.costMixHint.removeAttribute('data-mix-tone');
    }
  }

  function bindCostMixHover() {
    if (costMixEventsBound || !dom.costMixCell || typeof dom.costMixCell.addEventListener !== 'function') return;
    costMixEventsBound = true;

    function resolveKey(target) {
      if (!target || typeof target.closest !== 'function') return '';
      var hit = target.closest('[data-mix-key]');
      return hit ? (hit.getAttribute('data-mix-key') || '') : '';
    }

    dom.costMixCell.addEventListener('mouseover', function (e) {
      var key = resolveKey(e.target);
      if (key !== costMixActiveKey) {
        costMixActiveKey = key;
        updateCostMixHint();
      }
    });
    dom.costMixCell.addEventListener('mouseleave', function () {
      if (costMixActiveKey) {
        costMixActiveKey = '';
        updateCostMixHint();
      }
    });
    dom.costMixCell.addEventListener('focusin', function (e) {
      var key = resolveKey(e.target);
      if (key && key !== costMixActiveKey) {
        costMixActiveKey = key;
        updateCostMixHint();
      }
    });
    dom.costMixCell.addEventListener('focusout', function (e) {
      if (!e.relatedTarget || !dom.costMixCell.contains(e.relatedTarget)) {
        if (costMixActiveKey) {
          costMixActiveKey = '';
          updateCostMixHint();
        }
      }
    });
  }

  function setCostMixSeg(barEl, pct, title) {
    if (!barEl) return;
    var visible = pct > 0.001;
    barEl.hidden = !visible;
    barEl.style.width = visible ? (pct.toFixed(2) + '%') : '0%';
    barEl.title = title;
  }

  function renderCostSummary(agg) {
    if (!dom.costStrip || !state.raw) return;
    syncCurrencyToggleUI();
    bindCostMixHover();

    var models = state.raw.models;
    var cur = state.pricing.currency;
    var alt = cur === 'CNY' ? 'USD' : 'CNY';
    var cost = computeCostFromModelArrays(models, agg.modelInput, agg.modelCache, agg.modelOutput);
    agg.derived.cost = cost;

    var customCount = countCustomPriceOverrides();
    var livePricing = state.pricing.live;
    if (dom.costStripNote) {
      if (customCount > 0) {
        dom.costStripNote.textContent = livePricing
          ? ('按实时同步 + 自定义单价估算（已自定义 ' + customCount + ' 项）')
          : ('按自定义参考单价估算（已自定义 ' + customCount + ' 项）');
      } else if (livePricing) {
        dom.costStripNote.textContent = '按实时同步参考单价估算';
      } else {
        dom.costStripNote.textContent = '按参考 API 单价估算';
      }
      if (livePricing) {
        var srcParts = [];
        if (livePricing.priceSource) srcParts.push(livePricing.priceSource);
        if (livePricing.rateSource) srcParts.push(livePricing.rateSource);
        dom.costStripNote.title =
          '已同步实时参考价与汇率' +
          (srcParts.length ? ('（' + srcParts.join(' / ') + '）') : '') +
          '，当前汇率 1 USD = ' + formatRateNum(state.pricing.rate) + ' CNY';
      } else {
        dom.costStripNote.title = '默认单价基于 2026-11-27 官方公开 API 参考价，汇率 1 USD = ' + formatRateNum(state.pricing.rate) + ' CNY';
      }
    }

    // 1. 预估总费用 + PoP 环比胶囊
    var totMain = fmtMoney(cost.total, cur);
    var totAlt = fmtMoney(cost.total, alt);
    dom.costValTotal.textContent = totMain;
    dom.costValTotal.title = totMain + '（≈ ' + totAlt + '）';
    setSubText(dom.costSubTotal, '≈ ' + totAlt, '按当前汇率 1 USD = ' + formatRateNum(state.pricing.rate) + ' CNY 换算：' + totAlt);

    var prev = agg.prev || null;
    var prevCost = prev
      ? computeCostFromModelArrays(models, prev.modelInput, prev.modelCache, prev.modelOutput)
      : null;
    setVolumeDeltaBadge(
      dom.costDeltaTotal,
      cost.total,
      prevCost ? prevCost.total : 0,
      prev,
      function (usd) { return fmtMoney(usd, cur); }
    );

    // 2. 缓存已节省 + 节省比例胶囊
    var savedStr = fmtMoney(cost.saved, cur);
    var grossStr = fmtMoney(cost.gross, cur);
    var savePctText = cost.savePct.toFixed(1) + '%';
    var hasSavings = cost.gross > 0 && cost.saved > 0;
    dom.costValSaved.textContent = savedStr;
    dom.costValSaved.title = '缓存命中节省 ' + savedStr + '（未命中缓存原价约 ' + grossStr + '，节省 ' + savePctText + '）';
    if (dom.costSavedBadge) {
      dom.costSavedBadge.hidden = !hasSavings;
      dom.costSavedBadge.textContent = '省 ' + savePctText;
      dom.costSavedBadge.title = '相比无缓存原价 ' + grossStr + '，已节省 ' + savedStr + '（' + savePctText + '）';
    }
    setSubText(
      dom.costSubSaved,
      cost.gross > 0 ? ('原价 ' + grossStr) : '当前无缓存节省',
      '若无缓存折扣原价 ' + grossStr + '，当前已省 ' + savedStr + '（' + savePctText + '）'
    );

    // 3. 费用构成（加粗三色比例条 + 色点对齐图例，悬停双向联动）
    var inStr = fmtMoney(cost.input, cur);
    var cchStr = fmtMoney(cost.cache, cur);
    var outStr = fmtMoney(cost.output, cur);
    var inPct = cost.total > 0 ? (cost.input / cost.total) * 100 : 0;
    var cchPct = cost.total > 0 ? (cost.cache / cost.total) * 100 : 0;
    var outPct = cost.total > 0 ? Math.max(0, 100 - inPct - cchPct) : 0;
    var inPctStr = inPct.toFixed(1) + '%';
    var cchPctStr = cchPct.toFixed(1) + '%';
    var outPctStr = outPct.toFixed(1) + '%';

    costMixSnapshot = {
      in: { label: '输入', money: inStr, pct: inPctStr },
      cache: { label: '缓存', money: cchStr, pct: cchPctStr },
      out: { label: '输出', money: outStr, pct: outPctStr }
    };

    if (dom.costMixBar) {
      dom.costMixBar.classList.toggle('is-empty', !(cost.total > 0));
    }
    setCostMixSeg(dom.costBarIn, inPct, '输入 ' + inStr + '（' + inPctStr + '）');
    setCostMixSeg(dom.costBarCache, cchPct, '缓存 ' + cchStr + '（' + cchPctStr + '）');
    setCostMixSeg(dom.costBarOut, outPct, '输出 ' + outStr + '（' + outPctStr + '）');

    if (dom.costMixValIn) dom.costMixValIn.textContent = inStr;
    if (dom.costMixPctIn) dom.costMixPctIn.textContent = inPctStr;
    if (dom.costMixValCache) dom.costMixValCache.textContent = cchStr;
    if (dom.costMixPctCache) dom.costMixPctCache.textContent = cchPctStr;
    if (dom.costMixValOut) dom.costMixValOut.textContent = outStr;
    if (dom.costMixPctOut) dom.costMixPctOut.textContent = outPctStr;
    updateCostMixHint();

    // 4. 平均费用（主数值与弱化单位分离）
    if (agg.reqCount > 0) {
      var perReqUsd = cost.total / agg.reqCount;
      var perConvUsd = agg.rootConvCount > 0 ? cost.total / agg.rootConvCount : 0;
      var perReqStr = fmtMoney(perReqUsd, cur, true);
      var perConvStr = agg.rootConvCount > 0 ? fmtMoney(perConvUsd, cur) : '—';
      dom.costValAvg.textContent = perReqStr;
      dom.costValAvg.title = '每次请求平均费用 ' + perReqStr + '（共 ' + fmtFull(agg.reqCount) + ' 次请求）';
      if (dom.costAvgUnit) dom.costAvgUnit.hidden = false;
      setSubText(
        dom.costSubAvg,
        '每会话 ' + perConvStr,
        '每个主会话平均费用 ' + perConvStr + '（共 ' + fmtFull(agg.rootConvCount) + ' 个主会话）'
      );
    } else {
      dom.costValAvg.textContent = '—';
      dom.costValAvg.title = '当前筛选范围无请求';
      if (dom.costAvgUnit) dom.costAvgUnit.hidden = true;
      setSubText(dom.costSubAvg, '每会话 —');
    }
  }

  function getSparkSeries(agg) {
    var d = agg.derived;
    if (d.spark) return d.spark;
    var s = { labels: [], total: [], input: [], cache: [], output: [], req: [], conv: [], rate: [], avg: [] };
    if (agg.intraday && agg.reqCount > 0) {
      var id = agg.intraday;
      s.labels = id.tooltipLabels;
      for (var si = 0; si < id.slots.length; si++) {
        var h = id.slots[si];
        s.total.push(h.total);
        s.input.push(h.input);
        s.cache.push(h.cache_read);
        s.output.push(h.output);
        s.req.push(h.requests);
        s.conv.push(h.rootSet.size);
        var hDenom = h.input + h.cache_read;
        s.rate.push(hDenom > 0 ? Number(((h.cache_read / hDenom) * 100).toFixed(1)) : null);
        s.avg.push(h.requests > 0 ? Math.round(h.total / h.requests) : null);
      }
      d.spark = s;
      return s;
    }
    var keys = agg.dailyKeys;
    s.labels = keys;
    for (var i = 0; i < keys.length; i++) {
      var day = agg.dailyMap.get(keys[i]);
      if (!day) {
        s.total.push(0);
        s.input.push(0);
        s.cache.push(0);
        s.output.push(0);
        s.req.push(0);
        s.conv.push(0);
        s.rate.push(null);
        s.avg.push(null); // 无请求的日子没有“均值”，用 null 断开曲线而非伪造 0
      } else {
        s.total.push(day.total);
        s.input.push(day.input);
        s.cache.push(day.cache_read);
        s.output.push(day.output);
        s.req.push(day.requests);
        s.conv.push(day.rootSet.size);
        var denom = day.input + day.cache_read;
        s.rate.push(denom > 0 ? Number(((day.cache_read / denom) * 100).toFixed(1)) : null);
        s.avg.push(day.requests > 0 ? Math.round(day.total / day.requests) : null);
      }
    }
    d.spark = s;
    return s;
  }

  function renderSparklines(agg, widths) {
    if (!window.Charts || typeof window.Charts.sparkline !== 'function') return;
    var w = widths || measureDashboardChartWidths();
    var sem = getSemanticColors();
    var s = getSparkSeries(agg);
    var keys = s.labels;
    var C = window.Charts;
    var fmt = C.fmt;
    // 使用与 CSS (.kpi-sparkline / .kpi-secondary .kpi-sparkline) 一致的固定高度，避免写后读 clientHeight 触发同步回流
    var hHero = (w && w.sparkHeroH > 0) ? w.sparkHeroH : 64;
    var hP = (w && w.sparkPrimaryH > 0) ? w.sparkPrimaryH : 40;
    var hS = (w && w.sparkSecondaryH > 0) ? w.sparkSecondaryH : 30;

    C.sparkline(dom.sparkTotal, { values: s.total, labels: keys, color: sem.accent, format: fmt, unit: 'Token', width: w.sparkTotal || undefined, height: hHero });
    C.sparkline(dom.sparkInput, { values: s.input, labels: keys, color: sem.input, format: fmt, unit: 'Token', width: w.sparkInput || undefined, height: hS });
    C.sparkline(dom.sparkCache, { values: s.cache, labels: keys, color: sem.cache, format: fmt, unit: 'Token', width: w.sparkCache || undefined, height: hS });
    C.sparkline(dom.sparkOutput, { values: s.output, labels: keys, color: sem.output, format: fmt, unit: 'Token', width: w.sparkOutput || undefined, height: hS });
    C.sparkline(dom.sparkRequests, { values: s.req, labels: keys, color: sem.requests, format: fmt, unit: '次', width: w.sparkRequests || undefined, height: hP });
    C.sparkline(dom.sparkConversations, { values: s.conv, labels: keys, color: sem.convs, format: fmt, unit: '个会话', width: w.sparkConversations || undefined, height: hP });
    C.sparkline(dom.sparkCacheRate, { values: s.rate, labels: keys, color: sem.rate, format: fmtPct, tooltipFormat: fmtPct, connectNulls: true, width: w.sparkCacheRate || undefined, height: hP });
    C.sparkline(dom.sparkAvg, { values: s.avg, labels: keys, color: sem.avg, format: fmt, unit: 'Token', connectNulls: true, width: w.sparkAvg || undefined, height: hS });
    if (dom.sparkSpeed) {
      var spdTrend = typeof App.getSpeedTrendData === 'function'
        ? App.getSpeedTrendData(agg)
        : (agg && agg.derived ? agg.derived.speedTrend : null);
      var spdLabels = spdTrend ? (spdTrend.tooltipLabels || spdTrend.labels || []) : [];
      var spdValues = spdTrend && Array.isArray(spdTrend.p50) ? spdTrend.p50 : [];
      C.sparkline(dom.sparkSpeed, {
        values: spdValues,
        labels: spdLabels,
        color: sem.speed,
        format: fmtSpeed,
        tooltipFormat: fmtSpeed,
        connectNulls: true,
        width: w.sparkSpeed || undefined,
        height: hS
      });
    }
  }


  App.setDualMetric = setDualMetric;
  App.setSubText = setSubText;
  App.DELTA_SVG_UP = DELTA_SVG_UP;
  App.DELTA_SVG_DOWN = DELTA_SVG_DOWN;
  App.DELTA_SVG_FLAT = DELTA_SVG_FLAT;
  App.DELTA_SVG_NEW = DELTA_SVG_NEW;
  App.setVolumeDeltaBadge = setVolumeDeltaBadge;
  App.setRateDeltaBadge = setRateDeltaBadge;
  App.renderKpis = renderKpis;
  App.renderCostSummary = renderCostSummary;
  App.getSparkSeries = getSparkSeries;
  App.renderSparklines = renderSparklines;
})(typeof window !== 'undefined' ? window : globalThis);
