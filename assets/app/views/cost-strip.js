/* Antigravity Token Dashboard - Cost Summary Strip & KPI Sparkline Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  var costMixSnapshot = null;
  var costMixActiveKey = '';
  var costMixEventsBound = false;
  var SPARK_COMPACT_BREAKPOINT_PX = 1020;
  var SPARK_DEFAULT_HEIGHTS = { hero: 76, heroCompact: 72, primary: 39, secondary: 23 };

  function updateCostMixHint() {
    if (!dom.costMixHint || !dom.costMixCell) return;
    var active = costMixActiveKey && costMixSnapshot ? costMixSnapshot[costMixActiveKey] : null;
    if (active) {
      dom.costMixCell.setAttribute('data-active-mix', costMixActiveKey);
      dom.costMixHint.textContent = active.label + ' ' + active.money + ' · ' + active.pct;
      dom.costMixHint.setAttribute('data-mix-tone', costMixActiveKey);
      return;
    }
    dom.costMixCell.removeAttribute('data-active-mix');
    dom.costMixHint.textContent = '按计费项占比';
    dom.costMixHint.removeAttribute('data-mix-tone');
  }

  function resolveCostMixKey(target) {
    if (!target || typeof target.closest !== 'function') return '';
    var hit = target.closest('[data-mix-key]');
    return hit ? (hit.getAttribute('data-mix-key') || '') : '';
  }

  function bindCostMixHover() {
    if (costMixEventsBound || !dom.costMixCell || typeof dom.costMixCell.addEventListener !== 'function') return;
    costMixEventsBound = true;

    dom.costMixCell.addEventListener('mouseover', function (e) {
      var key = resolveCostMixKey(e.target);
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
      var key = resolveCostMixKey(e.target);
      if (key && key !== costMixActiveKey) {
        costMixActiveKey = key;
        updateCostMixHint();
      }
    });
    dom.costMixCell.addEventListener('focusout', function (e) {
      if ((!e.relatedTarget || !dom.costMixCell.contains(e.relatedTarget)) && costMixActiveKey) {
        costMixActiveKey = '';
        updateCostMixHint();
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

  function renderCostStripNote() {
    if (!dom.costStripNote) return;
    var customCount = App.countCustomPriceOverrides();
    var livePricing = state.pricing.live;
    if (customCount > 0) {
      dom.costStripNote.textContent = livePricing
        ? ('按实时同步 + 自定义单价估算（已自定义 ' + customCount + ' 项）')
        : ('按自定义参考单价估算（已自定义 ' + customCount + ' 项）');
    } else {
      dom.costStripNote.textContent = livePricing ? '按实时同步参考单价估算' : '按参考 API 单价估算';
    }
    var rateTxt = App.formatRateNum(state.pricing.rate);
    if (!livePricing) {
      dom.costStripNote.title = '默认单价基于 2026-11-27 官方公开 API 参考价，汇率 1 USD = ' + rateTxt + ' CNY';
      return;
    }
    var srcParts = [];
    if (livePricing.priceSource) srcParts.push(livePricing.priceSource);
    if (livePricing.rateSource) srcParts.push(livePricing.rateSource);
    dom.costStripNote.title = '已同步实时参考价与汇率' +
      (srcParts.length ? ('（' + srcParts.join(' / ') + '）') : '') +
      '，当前汇率 1 USD = ' + rateTxt + ' CNY';
  }

  function renderCostMixSection(cost, cur) {
    var fmtMoney = App.fmtMoney;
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

    if (dom.costMixBar) dom.costMixBar.classList.toggle('is-empty', !(cost.total > 0));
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
  }

  function renderCostAvgCell(agg, cost, cur) {
    var fmtMoney = App.fmtMoney;
    var fmtFull = App.fmtFull;
    var setSubText = App.setSubText;
    if (agg.reqCount > 0) {
      var perReqStr = fmtMoney(cost.total / agg.reqCount, cur, true);
      var perConvStr = agg.rootConvCount > 0 ? fmtMoney(cost.total / agg.rootConvCount, cur) : '—';
      dom.costValAvg.textContent = perReqStr;
      dom.costValAvg.title = '每次请求平均费用 ' + perReqStr + '（共 ' + fmtFull(agg.reqCount) + ' 次请求）';
      if (dom.costAvgUnit) dom.costAvgUnit.hidden = false;
      setSubText(dom.costSubAvg, '每会话 ' + perConvStr, '每个主会话平均费用 ' + perConvStr + '（共 ' + fmtFull(agg.rootConvCount) + ' 个主会话）');
      return;
    }
    dom.costValAvg.textContent = '—';
    dom.costValAvg.title = '当前筛选范围无请求';
    if (dom.costAvgUnit) dom.costAvgUnit.hidden = true;
    setSubText(dom.costSubAvg, '每会话 —');
  }

  function resolvePrevCost(agg, models, prev) {
    var derived = agg.derived || (agg.derived = {});
    if (!prev) {
      derived.prevCost = null;
      derived.prevCostRef = null;
      derived.prevCostPricingSeq = -1;
      return null;
    }
    var pricingSeq = typeof App.getPricingMutationSeq === 'function' ? App.getPricingMutationSeq() : 0;
    if (derived.prevCost && derived.prevCostRef === prev && derived.prevCostPricingSeq === pricingSeq) {
      return derived.prevCost;
    }
    var prevCost = App.computeCostFromModelArrays(models, prev.modelInput, prev.modelCache, prev.modelOutput);
    derived.prevCost = prevCost;
    derived.prevCostRef = prev;
    derived.prevCostPricingSeq = pricingSeq;
    return prevCost;
  }

  function renderCostSummary(agg) {
    if (!dom.costStrip || !state.raw) return;
    App.syncCurrencyToggleUI();
    bindCostMixHover();

    var models = state.raw.models;
    var cur = state.pricing.currency;
    var alt = cur === 'CNY' ? 'USD' : 'CNY';
    var fmtMoney = App.fmtMoney;
    var setSubText = App.setSubText;

    var derived = agg.derived || (agg.derived = {});
    var cost = App.computeCostFromModelArrays(models, agg.modelInput, agg.modelCache, agg.modelOutput);
    derived.cost = cost;
    renderCostStripNote();

    var totMain = fmtMoney(cost.total, cur);
    var totAlt = fmtMoney(cost.total, alt);
    dom.costValTotal.textContent = totMain;
    dom.costValTotal.title = totMain + '（≈ ' + totAlt + '）';
    setSubText(dom.costSubTotal, '≈ ' + totAlt, '按当前汇率 1 USD = ' + App.formatRateNum(state.pricing.rate) + ' CNY 换算：' + totAlt);

    var prev = agg.prev || null;
    var prevCost = resolvePrevCost(agg, models, prev);
    App.setVolumeDeltaBadge(dom.costDeltaTotal, cost.total, prevCost ? prevCost.total : 0, prev, function (usd) {
      return fmtMoney(usd, cur);
    });

    var savedStr = fmtMoney(cost.saved, cur);
    var grossStr = fmtMoney(cost.gross, cur);
    var savePctText = cost.savePct.toFixed(1) + '%';
    dom.costValSaved.textContent = savedStr;
    dom.costValSaved.title = '缓存命中节省 ' + savedStr + '（未命中缓存原价约 ' + grossStr + '，节省 ' + savePctText + '）';
    if (dom.costSavedBadge) {
      dom.costSavedBadge.hidden = !(cost.gross > 0 && cost.saved > 0);
      dom.costSavedBadge.textContent = '省 ' + savePctText;
      dom.costSavedBadge.title = '相比无缓存原价 ' + grossStr + '，已节省 ' + savedStr + '（' + savePctText + '）';
    }
    setSubText(dom.costSubSaved, cost.gross > 0 ? ('原价 ' + grossStr) : '当前无缓存节省', '若无缓存折扣原价 ' + grossStr + '，当前已省 ' + savedStr + '（' + savePctText + '）');

    renderCostMixSection(cost, cur);
    renderCostAvgCell(agg, cost, cur);
  }

  function pushSparkSlot(s, sl) {
    s.total.push(sl.total);
    s.input.push(sl.input);
    s.cache.push(sl.cache_read);
    s.output.push(sl.output);
    s.req.push(sl.requests);
    s.conv.push(sl.rootSet.size);
    var denom = sl.input + sl.cache_read;
    s.rate.push(denom > 0 ? Number(((sl.cache_read / denom) * 100).toFixed(1)) : null);
    s.avg.push(sl.requests > 0 ? Math.round(sl.total / sl.requests) : null);
  }

  function getSparkSeries(agg) {
    var d = agg.derived;
    if (d.spark) return d.spark;
    var s = { labels: [], total: [], input: [], cache: [], output: [], req: [], conv: [], rate: [], avg: [] };
    if (agg.intraday && agg.reqCount > 0) {
      s.labels = agg.intraday.tooltipLabels;
      for (var si = 0; si < agg.intraday.slots.length; si++) {
        pushSparkSlot(s, agg.intraday.slots[si]);
      }
      d.spark = s;
      return s;
    }
    var keys = agg.dailyKeys;
    s.labels = keys;
    for (var i = 0; i < keys.length; i++) {
      var day = agg.dailyMap.get(keys[i]);
      if (day) {
        pushSparkSlot(s, day);
      } else {
        s.total.push(0);
        s.input.push(0);
        s.cache.push(0);
        s.output.push(0);
        s.req.push(0);
        s.conv.push(0);
        s.rate.push(null);
        s.avg.push(null);
      }
    }
    d.spark = s;
    return s;
  }

  function resolveSparkHeights(w) {
    var vw = (typeof window !== 'undefined' && window.innerWidth) ? window.innerWidth : 1400;
    var heroFallback = vw <= SPARK_COMPACT_BREAKPOINT_PX ? SPARK_DEFAULT_HEIGHTS.heroCompact : SPARK_DEFAULT_HEIGHTS.hero;
    return {
      hero: (w && w.sparkHeroH > 0) ? w.sparkHeroH : heroFallback,
      primary: (w && w.sparkPrimaryH > 0) ? w.sparkPrimaryH : SPARK_DEFAULT_HEIGHTS.primary,
      secondary: (w && w.sparkSecondaryH > 0) ? w.sparkSecondaryH : SPARK_DEFAULT_HEIGHTS.secondary
    };
  }

  function renderSampleTrend(el, values, labels, color, format, width, height, unit) {
    var start = 0;
    var end = values.length;
    while (start < end && values[start] == null) start++;
    while (end > start && values[end - 1] == null) end--;
    window.Charts.sparkline(el, {
      values: values.slice(start, end), labels: labels.slice(start, end),
      color: color, format: format, unit: unit, connectNulls: true,
      width: width || undefined, height: height, fillHeight: true
    });
  }

  function resolveTtftSparkData(agg, s, keys) {
    if (Array.isArray(s.ttft) && s.ttft.length) {
      return { values: s.ttft, labels: keys };
    }
    var ttft = agg && agg.ttftTrend;
    var hasTrend = Boolean(ttft && Array.isArray(ttft.p50) && ttft.p50.length);
    var values = hasTrend ? ttft.p50 : [];
    var labels = keys;
    if (hasTrend) {
      var tip = Array.isArray(ttft.tooltipLabels) ? ttft.tooltipLabels
        : (Array.isArray(ttft.tooltip_labels) ? ttft.tooltip_labels : null);
      if (tip && tip.length === ttft.p50.length) labels = tip;
      else if (Array.isArray(ttft.labels) && ttft.labels.length === ttft.p50.length) labels = ttft.labels;
    }
    return { values: values, labels: labels };
  }

  function resolveSpeedSparkData(agg, s, keys) {
    if (Array.isArray(s.speed) && s.speed.length) {
      return { values: s.speed, labels: keys };
    }
    var spdTrend = typeof App.getSpeedTrendData === 'function'
      ? App.getSpeedTrendData(agg)
      : (agg && agg.derived ? agg.derived.speedTrend : null);
    var values = spdTrend && Array.isArray(spdTrend.p50) ? spdTrend.p50 : [];
    var labels = keys;
    if (spdTrend) {
      var tip = Array.isArray(spdTrend.tooltipLabels) ? spdTrend.tooltipLabels
        : (Array.isArray(spdTrend.tooltip_labels) ? spdTrend.tooltip_labels : null);
      if (tip && tip.length === values.length) labels = tip;
      else if (Array.isArray(spdTrend.labels) && spdTrend.labels.length === values.length) labels = spdTrend.labels;
    }
    return { values: values, labels: labels };
  }

  function renderSparklines(agg, widths) {
    if (!window.Charts || typeof window.Charts.sparkline !== 'function') return;
    // 严格在任何 DOM 写之前读取宽度，杜绝强制同步回流
    var w = widths || App.measureDashboardChartWidths();
    var sem = App.getSemanticColors();
    var s = getSparkSeries(agg);
    var keys = s.labels;
    var C = window.Charts;
    var fmt = C.fmt;
    var heights = resolveSparkHeights(w);
    var mobile = window.innerWidth <= 640;
    var hHero = mobile ? 54 : heights.hero;
    var hP = mobile ? 32 : heights.primary;
    var hS = heights.secondary;

    C.sparkline(dom.sparkTotal, { values: s.total, labels: keys, color: sem.accent, format: fmt, unit: 'Token', width: w.sparkTotal || undefined, height: hHero, fillHeight: true });
    C.sparkline(dom.sparkInput, { values: s.input, labels: keys, color: sem.input, format: fmt, unit: 'Token', width: w.sparkInput || undefined, height: hS, fillHeight: true });
    C.sparkline(dom.sparkCache, { values: s.cache, labels: keys, color: sem.cache, format: fmt, unit: 'Token', width: w.sparkCache || undefined, height: hS, fillHeight: true });
    C.sparkline(dom.sparkOutput, { values: s.output, labels: keys, color: sem.output, format: fmt, unit: 'Token', width: w.sparkOutput || undefined, height: hS, fillHeight: true });
    C.sparkline(dom.sparkRequests, { values: s.req, labels: keys, color: sem.requests, format: fmt, unit: '次', width: w.sparkRequests || undefined, height: hP, fillHeight: true });
    C.sparkline(dom.sparkConversations, { values: s.conv, labels: keys, color: sem.convs, format: fmt, unit: '个会话', width: w.sparkConversations || undefined, height: hP, fillHeight: true });
    // 无请求时命中率与均值无定义，只截去首尾空时段，保留真实的零值。
    renderSampleTrend(dom.sparkCacheRate, s.rate, keys, sem.rate, App.fmtPct, w.sparkCacheRate, hP);
    renderSampleTrend(dom.sparkAvg, s.avg, keys, sem.input, fmt, w.sparkAvg, 32, 'Token');
    if (dom.sparkTtft) {
      var ttftData = resolveTtftSparkData(agg, s, keys);
      if (ttftData.values.some(function (v) { return v != null; })) {
        renderSampleTrend(dom.sparkTtft, ttftData.values, ttftData.labels, sem.accent, App.formatTtft, w.sparkTtft, 32);
      } else {
        dom.sparkTtft.textContent = '';
      }
    }
    if (dom.sparkSpeed) {
      var spdData = resolveSpeedSparkData(agg, s, keys);
      renderSampleTrend(dom.sparkSpeed, spdData.values, spdData.labels, sem.speed, App.fmtSpeed, w.sparkSpeed, 32);
    }
  }

  App.renderCostSummary = renderCostSummary;
  App.getSparkSeries = getSparkSeries;
  App.renderSparklines = renderSparklines;
})(typeof window !== 'undefined' ? window : globalThis);
