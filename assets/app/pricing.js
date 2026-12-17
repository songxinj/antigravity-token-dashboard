/* Antigravity Token Dashboard - Pure Model Family Pricing & Cost Calculation Engine */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  var TIER_SUFFIX_RE = /\s*\((XHigh|High|Medium|Low|Thinking)\)\s*$/i;

  var TIER_CANONICAL = {
    xhigh: 'XHigh',
    high: 'High',
    medium: 'Medium',
    low: 'Low',
    thinking: 'Thinking'
  };

  var TIER_ORDER = { XHigh: 1, High: 2, Medium: 3, Low: 4, Thinking: 5 };

  function parsePricingFamily(modelName) {
    var raw = String(modelName || 'unknown').trim();
    var tiers = [];
    var name = raw;
    // 仅剥离推理档位后缀，保留 Tiered（如 Gemini 4 Hydrogen Tiered / Gemini 3.8 Flash (Tiered)）作为独立定价家族
    var m = TIER_SUFFIX_RE.exec(name);
    if (m) {
      var t1 = TIER_CANONICAL[m[1].toLowerCase()] || m[1];
      tiers.push(t1);
      name = name.slice(0, m.index).trim();
    }
    return { family: name || raw, tiers: tiers };
  }

  function getPricingFamily(modelName) {
    return parsePricingFamily(modelName).family;
  }

  function getDefaultModelPrice(modelName) {
    var s = String(modelName || '').toLowerCase();
    // 精确版本优先匹配（5.5 先于 4.6，Orchestrator 按括号家族归类）
    if (/claude/.test(s) && /opus/.test(s) && /5\.5/.test(s)) {
      return { input: 4.00, cache: 0.20, output: 20.00, isFallback: false };
    }
    if (/claude/.test(s) && /sonnet/.test(s) && /5\.5/.test(s)) {
      return { input: 2.00, cache: 0.10, output: 10.00, isFallback: false };
    }
    if (/claude/.test(s) && /opus/.test(s)) {
      return { input: 5.00, cache: 0.50, output: 25.00, isFallback: false };
    }
    if (/claude/.test(s) && /sonnet/.test(s)) {
      return { input: 3.00, cache: 0.30, output: 15.00, isFallback: false };
    }
    if (/\bneon\b/.test(s)) {
      return { input: 3.00, cache: 0.15, output: 15.00, isFallback: false };
    }
    if (/hydrogen/.test(s)) {
      return { input: 1.50, cache: 0.075, output: 7.50, isFallback: false };
    }
    if (/\bargon\b/.test(s) || /\bcarbon\b/.test(s)) {
      return { input: 2.00, cache: 0.10, output: 10.00, isFallback: false };
    }
    if (/browser\s*subagent/.test(s)) {
      return { input: 0.75, cache: 0.075, output: 3.75, isFallback: false };
    }
    // 仅纯日志兜底且缺失真实模型信息的 "Context Compaction" 标为默认兜底（DB 压缩记录携带实际模型）
    if (/context\s*compaction/.test(s)) {
      return { input: 0.75, cache: 0.075, output: 3.75, isFallback: true };
    }
    // 仅匹配显式 Flash 标识，避免未来 Gemini 3.7 Pro / 3.8 Pro 被静默误配为 Flash 单价
    if (/gemini/.test(s) && /\bflash\b/.test(s)) {
      return { input: 0.75, cache: 0.075, output: 3.75, isFallback: false };
    }
    if (/gemini/.test(s) && /3\.1/.test(s) && /\bpro\b/.test(s)) {
      return { input: 2.00, cache: 0.20, output: 12.00, isFallback: false };
    }
    if (/gpt-?oss/.test(s) && /120b/.test(s)) {
      return { input: 0.15, cache: 0.075, output: 0.60, isFallback: false };
    }
    return { input: 1.00, cache: 0.10, output: 6.00, isFallback: true };
  }

  function sanitizePriceNum(val, fallback) {
    var n = Number(val);
    return (isFinite(n) && n >= 0) ? n : fallback;
  }

  function sanitizeRateNum(val) {
    var r = Number(val);
    return (isFinite(r) && r > 0 && r < 10000) ? Number(r.toFixed(4)) : null;
  }

  function sanitizeLivePricing(rawLive) {
    if (!rawLive || typeof rawLive !== 'object') return null;
    var models = {};
    var modelCount = 0;
    if (rawLive.models && typeof rawLive.models === 'object') {
      var mKeys = Object.keys(rawLive.models);
      for (var i = 0; i < mKeys.length; i++) {
        var fam = getPricingFamily(mKeys[i]);
        var item = rawLive.models[mKeys[i]];
        if (!fam || !item || typeof item !== 'object') continue;
        var inp = Number(item.input);
        var cch = Number(item.cache);
        var out = Number(item.output);
        if (!isFinite(inp) || inp < 0 || inp >= 100000) continue;
        if (!isFinite(cch) || cch < 0 || cch >= 100000) continue;
        if (!isFinite(out) || out < 0 || out >= 100000) continue;
        models[fam] = {
          input: Number(inp.toFixed(6)),
          cache: Number(cch.toFixed(6)),
          output: Number(out.toFixed(6)),
          remoteId: typeof item.remoteId === 'string'
            ? item.remoteId.trim().slice(0, 160)
            : (typeof item.remote_id === 'string' ? item.remote_id.trim().slice(0, 160) : '')
        };
        modelCount++;
      }
    }
    var rateVal = sanitizeRateNum(rawLive.rate);
    if (rateVal === null && modelCount === 0) return null;
    return {
      syncedAt: typeof rawLive.syncedAt === 'string'
        ? rawLive.syncedAt.trim().slice(0, 64)
        : (typeof rawLive.synced_at === 'string' ? rawLive.synced_at.trim().slice(0, 64) : ''),
      rate: rateVal,
      rateSource: typeof rawLive.rateSource === 'string'
        ? rawLive.rateSource.trim().slice(0, 80)
        : (typeof rawLive.rate_source === 'string' ? rawLive.rate_source.trim().slice(0, 80) : ''),
      rateDate: typeof rawLive.rateDate === 'string'
        ? rawLive.rateDate.trim().slice(0, 32)
        : (typeof rawLive.rate_date === 'string' ? rawLive.rate_date.trim().slice(0, 32) : ''),
      priceSource: typeof rawLive.priceSource === 'string'
        ? rawLive.priceSource.trim().slice(0, 80)
        : (typeof rawLive.price_source === 'string' ? rawLive.price_source.trim().slice(0, 80) : ''),
      models: models
    };
  }

  function getBaseModelPrice(modelName) {
    var family = getPricingFamily(modelName);
    var liveEntry = state.pricing.live && state.pricing.live.models && state.pricing.live.models[family];
    if (liveEntry) {
      return {
        family: family,
        input: sanitizePriceNum(liveEntry.input, 0),
        cache: sanitizePriceNum(liveEntry.cache, 0),
        output: sanitizePriceNum(liveEntry.output, 0),
        isFallback: false,
        isLive: true,
        remoteId: liveEntry.remoteId || ''
      };
    }
    var def = getDefaultModelPrice(family);
    return {
      family: family,
      input: def.input,
      cache: def.cache,
      output: def.output,
      isFallback: def.isFallback,
      isLive: false,
      remoteId: ''
    };
  }

  function loadPricingConfig() {
    var cfg = { currency: 'USD', rate: App.DEFAULT_USD_CNY_RATE, overrides: {}, live: null };
    try {
      var raw = localStorage.getItem(App.PRICING_STORAGE_KEY);
      if (raw) {
        var parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') {
          if (parsed.currency === 'CNY' || parsed.currency === 'USD') {
            cfg.currency = parsed.currency;
          }
          var r = sanitizeRateNum(parsed.rate);
          if (r !== null) {
            cfg.rate = r;
          }
          cfg.live = sanitizeLivePricing(parsed.live);
          if (parsed.overrides && typeof parsed.overrides === 'object') {
            var keys = Object.keys(parsed.overrides);
            for (var i = 0; i < keys.length; i++) {
              var k = getPricingFamily(keys[i]);
              var ov = parsed.overrides[keys[i]];
              if (!ov || typeof ov !== 'object') continue;
              var liveM = cfg.live && cfg.live.models && cfg.live.models[k];
              var base = liveM || getDefaultModelPrice(k);
              var inp = sanitizePriceNum(ov.input, base.input);
              var cch = sanitizePriceNum(ov.cache, base.cache);
              var out = sanitizePriceNum(ov.output, base.output);
              if (Math.abs(inp - base.input) > 1e-9 || Math.abs(cch - base.cache) > 1e-9 || Math.abs(out - base.output) > 1e-9) {
                cfg.overrides[k] = { input: inp, cache: cch, output: out };
              }
            }
          }
        }
      }
    } catch (e) {}
    state.pricing = cfg;
  }

  function savePricingConfig() {
    try {
      var payload = {
        currency: state.pricing.currency,
        rate: state.pricing.rate,
        overrides: state.pricing.overrides
      };
      if (state.pricing.live) {
        payload.live = state.pricing.live;
      }
      localStorage.setItem(App.PRICING_STORAGE_KEY, JSON.stringify(payload));
    } catch (e) {}
  }

  function getEffectiveModelPrice(modelName) {
    var base = getBaseModelPrice(modelName);
    var ov = state.pricing.overrides && state.pricing.overrides[base.family];
    if (ov) {
      return {
        family: base.family,
        input: sanitizePriceNum(ov.input, base.input),
        cache: sanitizePriceNum(ov.cache, base.cache),
        output: sanitizePriceNum(ov.output, base.output),
        isFallback: base.isFallback,
        isLive: base.isLive,
        remoteId: base.remoteId,
        isCustom: true
      };
    }
    return {
      family: base.family,
      input: base.input,
      cache: base.cache,
      output: base.output,
      isFallback: base.isFallback,
      isLive: base.isLive,
      remoteId: base.remoteId,
      isCustom: false
    };
  }

  function applyLivePricingSync(payload) {
    var prevLive = state.pricing.live || null;
    var incomingRate = sanitizeRateNum(payload && payload.rate);
    var incomingPrices = (payload && payload.prices && typeof payload.prices === 'object') ? payload.prices : {};
    var sanitizedIncoming = sanitizeLivePricing({
      syncedAt: payload && (payload.synced_at || payload.syncedAt),
      rate: incomingRate !== null ? incomingRate : (prevLive ? prevLive.rate : null),
      rateSource: (incomingRate !== null && payload && (payload.rate_source || payload.rateSource))
        ? (payload.rate_source || payload.rateSource)
        : (prevLive ? prevLive.rateSource : ''),
      rateDate: (incomingRate !== null && payload && (payload.rate_date || payload.rateDate))
        ? (payload.rate_date || payload.rateDate)
        : (prevLive ? prevLive.rateDate : ''),
      priceSource: (Object.keys(incomingPrices).length > 0 && payload && (payload.price_source || payload.priceSource))
        ? (payload.price_source || payload.priceSource)
        : (prevLive ? prevLive.priceSource : ''),
      models: Object.keys(incomingPrices).length > 0
        ? incomingPrices
        : (prevLive ? prevLive.models : {})
    });

    if (sanitizedIncoming) {
      state.pricing.live = sanitizedIncoming;
    }

    var rateUpdated = false;
    if (incomingRate !== null) {
      state.pricing.rate = incomingRate;
      rateUpdated = true;
    }

    var matchedCount = Object.keys(incomingPrices).length;
    if (state.pricing.overrides && typeof state.pricing.overrides === 'object') {
      var incomingKeys = Object.keys(incomingPrices);
      for (var k = 0; k < incomingKeys.length; k++) {
        delete state.pricing.overrides[getPricingFamily(incomingKeys[k])];
      }
      var ovKeys = Object.keys(state.pricing.overrides);
      for (var i = 0; i < ovKeys.length; i++) {
        var fam = ovKeys[i];
        var ov = state.pricing.overrides[fam];
        var base = getBaseModelPrice(fam);
        if (!ov || (Math.abs(ov.input - base.input) < 1e-9 && Math.abs(ov.cache - base.cache) < 1e-9 && Math.abs(ov.output - base.output) < 1e-9)) {
          delete state.pricing.overrides[fam];
        }
      }
    }

    return {
      rateUpdated: rateUpdated,
      rate: state.pricing.rate,
      matchedCount: matchedCount,
      preservedCustomCount: countCustomPriceOverrides()
    };
  }

  function countCustomPriceOverrides() {
    if (!state.pricing.overrides) return 0;
    return Object.keys(state.pricing.overrides).length;
  }

  function calcModelCostUsd(inp, cache, out, price) {
    var inCost = (inp / 1e6) * price.input;
    var cacheCost = (cache / 1e6) * price.cache;
    var outCost = (out / 1e6) * price.output;
    var totalCost = inCost + cacheCost + outCost;
    var savedCost = (cache / 1e6) * Math.max(0, price.input - price.cache);
    return {
      input: inCost,
      cache: cacheCost,
      output: outCost,
      total: totalCost,
      saved: savedCost
    };
  }

  function computeCostFromModelArrays(models, modelInput, modelCache, modelOutput) {
    var n = models ? models.length : 0;
    var perModel = new Float64Array(n);
    var perModelSaved = new Float64Array(n);
    var inSum = 0;
    var cacheSum = 0;
    var outSum = 0;
    var totalSum = 0;
    var savedSum = 0;
    for (var i = 0; i < n; i++) {
      var mi = modelInput ? (modelInput[i] || 0) : 0;
      var mc = modelCache ? (modelCache[i] || 0) : 0;
      var mo = modelOutput ? (modelOutput[i] || 0) : 0;
      if (mi === 0 && mc === 0 && mo === 0) continue;
      var p = getEffectiveModelPrice(models[i]);
      var c = calcModelCostUsd(mi, mc, mo, p);
      perModel[i] = c.total;
      perModelSaved[i] = c.saved;
      inSum += c.input;
      cacheSum += c.cache;
      outSum += c.output;
      totalSum += c.total;
      savedSum += c.saved;
    }
    var gross = totalSum + savedSum;
    return {
      input: inSum,
      cache: cacheSum,
      output: outSum,
      total: totalSum,
      saved: savedSum,
      gross: gross,
      savePct: gross > 0 ? (savedSum / gross) * 100 : 0,
      perModel: perModel,
      perModelSaved: perModelSaved
    };
  }

  function recomputeAggCost(agg) {
    if (!agg || !state.raw) return null;
    var cost = computeCostFromModelArrays(state.raw.models, agg.modelInput, agg.modelCache, agg.modelOutput);
    if (!agg.derived) agg.derived = {};
    agg.derived.cost = cost;
    return cost;
  }

  function formatGroupedMoney(val, decimals) {
    return val.toLocaleString('en-US', {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals
    });
  }

  function fmtMoney(usdAmount, currency, highPrecision) {
    var cur = currency === 'CNY' ? 'CNY' : 'USD';
    var rate = (state.pricing.rate > 0 && isFinite(state.pricing.rate)) ? state.pricing.rate : App.DEFAULT_USD_CNY_RATE;
    var sym = cur === 'CNY' ? '¥' : '$';
    var raw = Number(usdAmount);
    var val = (isFinite(raw) && raw > 0) ? (cur === 'CNY' ? raw * rate : raw) : 0;
    if (val === 0) return sym + '0.00';
    if (val < 0.0001) return '<' + sym + '0.0001';
    if (highPrecision) {
      if (val < 0.001) return sym + val.toFixed(4);
      if (val < 1) return sym + val.toFixed(3);
      return sym + formatGroupedMoney(val, 2);
    }
    if (val < 0.01) return sym + val.toFixed(4);
    return sym + formatGroupedMoney(val, 2);
  }

  function formatRateNum(n) {
    var v = Number(n);
    if (!isFinite(v) || v < 0) return '0';
    return String(Number(v.toFixed(4)));
  }

  App.TIER_SUFFIX_RE = TIER_SUFFIX_RE;
  App.TIER_CANONICAL = TIER_CANONICAL;
  App.TIER_ORDER = TIER_ORDER;
  App.parsePricingFamily = parsePricingFamily;
  App.getPricingFamily = getPricingFamily;
  App.getDefaultModelPrice = getDefaultModelPrice;
  App.getBaseModelPrice = getBaseModelPrice;
  App.sanitizePriceNum = sanitizePriceNum;
  App.sanitizeLivePricing = sanitizeLivePricing;
  App.loadPricingConfig = loadPricingConfig;
  App.savePricingConfig = savePricingConfig;
  App.getEffectiveModelPrice = getEffectiveModelPrice;
  App.applyLivePricingSync = applyLivePricingSync;
  App.countCustomPriceOverrides = countCustomPriceOverrides;
  App.calcModelCostUsd = calcModelCostUsd;
  App.computeCostFromModelArrays = computeCostFromModelArrays;
  App.recomputeAggCost = recomputeAggCost;
  App.formatGroupedMoney = formatGroupedMoney;
  App.fmtMoney = fmtMoney;
  App.formatRateNum = formatRateNum;
})(typeof window !== 'undefined' ? window : globalThis);
