/* Antigravity Token Dashboard - Pure Model Family Pricing, Cost Engine & Settings Persistence */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  var TIER_SUFFIX_RE = /\s*\((XHigh|High|Medium|Low|Thinking)\)\s*$/i;
  var TIER_CANONICAL = { xhigh: 'XHigh', high: 'High', medium: 'Medium', low: 'Low', thinking: 'Thinking' };
  var TIER_ORDER = { XHigh: 1, High: 2, Medium: 3, Low: 4, Thinking: 5 };
  var SETTINGS_SYNC_DEBOUNCE_MS = 250;

  var compiledDefaultRules = null;
  var settingsSaveTimer = null;

  function compilePriceRules(rawRules) {
    if (!Array.isArray(rawRules)) return [];
    var out = [];
    for (var i = 0; i < rawRules.length; i++) {
      var r = rawRules[i];
      if (!r || typeof r !== 'object') continue;
      out.push({
        all: Array.isArray(r.all) ? r.all.map(function (p) { return new RegExp(p, 'i'); }) : [],
        any: Array.isArray(r.any) ? r.any.map(function (p) { return new RegExp(p, 'i'); }) : [],
        input: Number(r.input),
        cache: Number(r.cache),
        output: Number(r.output),
        isFallback: Boolean(r.isFallback)
      });
    }
    return out;
  }

  function matchCompiledRules(rules, text) {
    for (var i = 0; i < rules.length; i++) {
      var rule = rules[i];
      var ok = true;
      for (var a = 0; a < rule.all.length; a++) {
        if (!rule.all[a].test(text)) { ok = false; break; }
      }
      if (!ok) continue;
      if (rule.any.length > 0) {
        var anyHit = false;
        for (var b = 0; b < rule.any.length; b++) {
          if (rule.any[b].test(text)) { anyHit = true; break; }
        }
        if (!anyHit) continue;
      }
      return rule;
    }
    return null;
  }

  function getCompiledDefaultRules() {
    if (compiledDefaultRules !== null) return compiledDefaultRules;
    var cat = App.PRICING_CATALOG;
    if (cat && Array.isArray(cat.defaultPriceRules) && cat.defaultPriceRules.length > 0) {
      compiledDefaultRules = compilePriceRules(cat.defaultPriceRules);
    } else {
      compiledDefaultRules = [];
    }
    return compiledDefaultRules;
  }

  function parsePricingFamily(modelName) {
    var raw = String(modelName || 'unknown').trim();
    var tiers = [];
    var name = raw;
    // 仅剥离推理档位后缀，保留 Tiered 作为独立定价家族
    var m = TIER_SUFFIX_RE.exec(name);
    if (m) {
      tiers.push(TIER_CANONICAL[m[1].toLowerCase()] || m[1]);
      name = name.slice(0, m.index).trim();
    }
    return { family: name || raw, tiers: tiers };
  }

  function getPricingFamily(modelName) {
    return parsePricingFamily(modelName).family;
  }

  function getDefaultModelPrice(modelName) {
    var s = String(modelName || '').toLowerCase();
    var rules = getCompiledDefaultRules();
    if (rules.length > 0) {
      var hit = matchCompiledRules(rules, s);
      if (hit) {
        return { input: hit.input, cache: hit.cache, output: hit.output, isFallback: hit.isFallback };
      }
      var fb = (App.PRICING_CATALOG && App.PRICING_CATALOG.fallbackPrice) || { input: 1.00, cache: 0.10, output: 6.00, isFallback: true };
      return { input: fb.input, cache: fb.cache, output: fb.output, isFallback: Boolean(fb.isFallback) };
    }

    // 兜底逻辑（仅当 pricing-catalog.js 未加载的隔离单测场景使用）
    if (/claude/.test(s) && /opus/.test(s) && /5\.5/.test(s)) return { input: 4.00, cache: 0.20, output: 20.00, isFallback: false };
    if (/claude/.test(s) && /sonnet/.test(s) && /5\.5/.test(s)) return { input: 2.00, cache: 0.10, output: 10.00, isFallback: false };
    if (/claude/.test(s) && /opus/.test(s)) return { input: 5.00, cache: 0.50, output: 25.00, isFallback: false };
    if (/claude/.test(s) && /sonnet/.test(s)) return { input: 3.00, cache: 0.30, output: 15.00, isFallback: false };
    if (/\bneon\b/.test(s)) return { input: 3.00, cache: 0.15, output: 15.00, isFallback: false };
    if (/hydrogen/.test(s)) return { input: 1.50, cache: 0.075, output: 7.50, isFallback: false };
    if (/\bargon\b/.test(s) || /\bcarbon\b/.test(s)) return { input: 2.00, cache: 0.10, output: 10.00, isFallback: false };
    if (/browser\s*subagent/.test(s)) return { input: 0.75, cache: 0.075, output: 3.75, isFallback: false };
    if (/context\s*compaction/.test(s)) return { input: 0.75, cache: 0.075, output: 3.75, isFallback: true };
    if (/gemini/.test(s) && /\bflash\b/.test(s)) return { input: 0.75, cache: 0.075, output: 3.75, isFallback: false };
    if (/gemini/.test(s) && /3\.1/.test(s) && /\bpro\b/.test(s)) return { input: 2.00, cache: 0.20, output: 12.00, isFallback: false };
    if (/gpt-?oss/.test(s) && /120b/.test(s)) return { input: 0.15, cache: 0.075, output: 0.60, isFallback: false };
    return { input: 1.00, cache: 0.10, output: 6.00, isFallback: true };
  }

  function parseNonNegFinite(val) {
    if (val === null || val === undefined || typeof val === 'boolean') return null;
    if (typeof val === 'string' && val.trim() === '') return null;
    var n = Number(val);
    return (isFinite(n) && n >= 0) ? n : null;
  }

  function sanitizePriceNum(val, fallback) {
    var n = parseNonNegFinite(val);
    return n !== null ? n : fallback;
  }

  function sanitizeRateNum(val) {
    var r = parseNonNegFinite(val);
    return (r !== null && r > 0 && r < 10000) ? Number(r.toFixed(4)) : null;
  }

  function hasOwn(obj, key) {
    return Boolean(obj && Object.prototype.hasOwnProperty.call(obj, key));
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
        var inp = parseNonNegFinite(item.input);
        var cch = parseNonNegFinite(item.cache);
        var out = parseNonNegFinite(item.output);
        if (inp === null || inp >= 100000) continue;
        if (cch === null || cch >= 100000) continue;
        if (out === null || out >= 100000) continue;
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

  function sanitizePricingConfigObject(parsed) {
    var defaultRate = (App.PRICING_CATALOG && App.PRICING_CATALOG.defaultUsdCnyRate) || App.DEFAULT_USD_CNY_RATE;
    var cfg = { currency: 'USD', rate: defaultRate, overrides: {}, live: null, autoSync: false };
    if (!parsed || typeof parsed !== 'object') return cfg;
    if (parsed.currency === 'CNY' || parsed.currency === 'USD') cfg.currency = parsed.currency;
    var r = sanitizeRateNum(parsed.rate);
    if (r !== null) cfg.rate = r;
    if (typeof parsed.autoSync === 'boolean') cfg.autoSync = parsed.autoSync;
    cfg.live = sanitizeLivePricing(parsed.live);
    if (parsed.overrides && typeof parsed.overrides === 'object') {
      var keys = Object.keys(parsed.overrides);
      for (var i = 0; i < keys.length; i++) {
        var k = getPricingFamily(keys[i]);
        var ov = parsed.overrides[keys[i]];
        if (!ov || typeof ov !== 'object') continue;
        var liveM = (cfg.live && cfg.live.models && hasOwn(cfg.live.models, k)) ? cfg.live.models[k] : null;
        var base = liveM || getDefaultModelPrice(k);
        var inp = sanitizePriceNum(ov.input, base.input);
        var cch = sanitizePriceNum(ov.cache, base.cache);
        var out = sanitizePriceNum(ov.output, base.output);
        if (Math.abs(inp - base.input) > 1e-9 || Math.abs(cch - base.cache) > 1e-9 || Math.abs(out - base.output) > 1e-9) {
          cfg.overrides[k] = { input: inp, cache: cch, output: out };
        }
      }
    }
    return cfg;
  }

  function buildPricingStoragePayload() {
    return {
      currency: state.pricing.currency,
      rate: state.pricing.rate,
      autoSync: Boolean(state.pricing.autoSync),
      overrides: state.pricing.overrides || {},
      live: state.pricing.live || null
    };
  }

  function loadPricingConfig() {
    var parsed = null;
    try {
      var raw = localStorage.getItem(App.PRICING_STORAGE_KEY);
      if (raw) parsed = JSON.parse(raw);
    } catch (e) {}
    state.pricing = sanitizePricingConfigObject(parsed);
  }

  function savePricingConfigLocalOnly() {
    try {
      var payload = buildPricingStoragePayload();
      if (!payload.live) delete payload.live;
      localStorage.setItem(App.PRICING_STORAGE_KEY, JSON.stringify(payload));
    } catch (e) {}
  }

  function scheduleServerSettingsSave(patch) {
    if (!state.syncAvailable || typeof fetch !== 'function') return;
    if (settingsSaveTimer) clearTimeout(settingsSaveTimer);
    settingsSaveTimer = setTimeout(function () {
      settingsSaveTimer = null;
      try {
        fetch('/api/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(patch)
        }).catch(function () {});
      } catch (e) {}
    }, SETTINGS_SYNC_DEBOUNCE_MS);
  }

  function savePricingConfig(opts) {
    savePricingConfigLocalOnly();
    if (!(opts && opts.skipServerSync)) {
      scheduleServerSettingsSave({ pricing: buildPricingStoragePayload() });
    }
  }

  function hydrateSettingsFromServer() {
    if (!state.syncAvailable || typeof fetch !== 'function') return Promise.resolve(false);
    return fetch('/api/settings', { method: 'GET', cache: 'no-store' })
      .then(function (res) {
        if (!res.ok) return null;
        return res.json();
      })
      .then(function (body) {
        if (!body || !body.ok) return false;
        if (body.exists && body.settings && typeof body.settings === 'object') {
          var changed = false;
          if (body.settings.pricing && typeof body.settings.pricing === 'object') {
            state.pricing = sanitizePricingConfigObject(body.settings.pricing);
            savePricingConfigLocalOnly();
            changed = true;
          }
          if (changed && typeof App.syncDashboardAfterPricing === 'function') {
            App.syncDashboardAfterPricing();
          }
          if (changed && typeof App.updatePricingModalHeaderMeta === 'function') {
            App.updatePricingModalHeaderMeta();
          }
          return changed;
        }
        // 服务端尚无 settings.json 且本地已有自定义配置时，自动迁入服务端持久化文件
        var hasCustom = countCustomPriceOverrides() > 0 ||
          state.pricing.currency !== 'USD' ||
          Math.abs(state.pricing.rate - App.DEFAULT_USD_CNY_RATE) > 1e-6 ||
          Boolean(state.pricing.live) ||
          Boolean(state.pricing.autoSync);
        if (hasCustom) {
          scheduleServerSettingsSave({ pricing: buildPricingStoragePayload() });
        }
        return false;
      })
      .catch(function () { return false; });
  }

  function getBaseModelPrice(modelName) {
    var family = getPricingFamily(modelName);
    var liveModels = state.pricing.live && state.pricing.live.models;
    var liveEntry = hasOwn(liveModels, family) ? liveModels[family] : null;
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

  function getEffectiveModelPrice(modelName) {
    var base = getBaseModelPrice(modelName);
    var ov = hasOwn(state.pricing.overrides, base.family) ? state.pricing.overrides[base.family] : null;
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

  function resetModelPriceOverride(modelName) {
    var fam = getPricingFamily(modelName);
    if (!state.pricing.overrides || !Object.prototype.hasOwnProperty.call(state.pricing.overrides, fam)) {
      return false;
    }
    delete state.pricing.overrides[fam];
    return true;
  }

  function resetPricingToDefault() {
    var defaultRate = (App.PRICING_CATALOG && App.PRICING_CATALOG.defaultUsdCnyRate) || App.DEFAULT_USD_CNY_RATE;
    state.pricing.rate = defaultRate;
    state.pricing.overrides = {};
    state.pricing.live = null;
    savePricingConfig();
  }

  function applyLivePricingSync(payload) {
    var prevLive = state.pricing.live || null;
    var incomingRate = sanitizeRateNum(payload && payload.rate);
    var incomingPrices = (payload && payload.prices && typeof payload.prices === 'object') ? payload.prices : {};
    var hasIncomingPrices = Object.keys(incomingPrices).length > 0;
    var sanitizedIncoming = sanitizeLivePricing({
      syncedAt: payload && (payload.synced_at || payload.syncedAt),
      rate: incomingRate !== null ? incomingRate : (prevLive ? prevLive.rate : null),
      rateSource: (incomingRate !== null && payload && (payload.rate_source || payload.rateSource))
        ? (payload.rate_source || payload.rateSource)
        : (prevLive ? prevLive.rateSource : ''),
      rateDate: (incomingRate !== null && payload && (payload.rate_date || payload.rateDate))
        ? (payload.rate_date || payload.rateDate)
        : (prevLive ? prevLive.rateDate : ''),
      priceSource: (hasIncomingPrices && payload && (payload.price_source || payload.priceSource))
        ? (payload.price_source || payload.priceSource)
        : (prevLive ? prevLive.priceSource : ''),
      models: hasIncomingPrices ? incomingPrices : (prevLive ? prevLive.models : {})
    });

    if (sanitizedIncoming) state.pricing.live = sanitizedIncoming;

    var rateUpdated = false;
    if (incomingRate !== null) {
      state.pricing.rate = incomingRate;
      rateUpdated = true;
    }

    var sanitizedIncomingModels = hasIncomingPrices
      ? (sanitizeLivePricing({ models: incomingPrices }) || { models: {} }).models
      : {};
    var validIncomingKeys = Object.keys(sanitizedIncomingModels);
    var matchedCount = validIncomingKeys.length;
    if (state.pricing.overrides && typeof state.pricing.overrides === 'object') {
      for (var k = 0; k < validIncomingKeys.length; k++) {
        delete state.pricing.overrides[validIncomingKeys[k]];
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
    return { input: inCost, cache: cacheCost, output: outCost, total: totalCost, saved: savedCost };
  }

  function computeCostFromModelArrays(models, modelInput, modelCache, modelOutput) {
    var n = models ? models.length : 0;
    var perModel = new Float64Array(n);
    var perModelSaved = new Float64Array(n);
    var inSum = 0, cacheSum = 0, outSum = 0, totalSum = 0, savedSum = 0;
    for (var i = 0; i < n; i++) {
      var mi = modelInput ? (modelInput[i] || 0) : 0;
      var mc = modelCache ? (modelCache[i] || 0) : 0;
      var mo = modelOutput ? (modelOutput[i] || 0) : 0;
      if (mi === 0 && mc === 0 && mo === 0) continue;
      var c = calcModelCostUsd(mi, mc, mo, getEffectiveModelPrice(models[i]));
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
    return val.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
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
  App.sanitizeRateNum = sanitizeRateNum;
  App.sanitizeLivePricing = sanitizeLivePricing;
  App.loadPricingConfig = loadPricingConfig;
  App.savePricingConfig = savePricingConfig;
  App.hydrateSettingsFromServer = hydrateSettingsFromServer;
  App.scheduleServerSettingsSave = scheduleServerSettingsSave;
  App.getEffectiveModelPrice = getEffectiveModelPrice;
  App.resetModelPriceOverride = resetModelPriceOverride;
  App.resetPricingToDefault = resetPricingToDefault;
  App.applyLivePricingSync = applyLivePricingSync;
  App.countCustomPriceOverrides = countCustomPriceOverrides;
  App.calcModelCostUsd = calcModelCostUsd;
  App.computeCostFromModelArrays = computeCostFromModelArrays;
  App.recomputeAggCost = recomputeAggCost;
  App.formatGroupedMoney = formatGroupedMoney;
  App.fmtMoney = fmtMoney;
  App.formatRateNum = formatRateNum;
})(typeof window !== 'undefined' ? window : globalThis);
