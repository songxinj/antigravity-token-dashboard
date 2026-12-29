/* Antigravity Token Dashboard - Pricing Config Persistence, Server Hydration & Live Sync Apply */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  var SETTINGS_SYNC_DEBOUNCE_MS = 250;
  var SETTINGS_FETCH_TIMEOUT_MS = 4000;

  var settingsSaveTimer = null;
  var settingsSaveInFlight = false;
  var pendingSettingsPatch = null;
  var pricingMutationSeq = 0;
  var pendingPreHydrateEdit = false;

  function getPricingMutationSeq() {
    return pricingMutationSeq;
  }

  function markPricingMutated() {
    pricingMutationSeq += 1;
    if (!state.syncAvailable) {
      pendingPreHydrateEdit = true;
    }
  }

  function buildPricingStoragePayload() {
    var overridesOut = {};
    if (state.pricing.overrides && typeof state.pricing.overrides === 'object') {
      var keys = Object.keys(state.pricing.overrides);
      for (var i = 0; i < keys.length; i++) {
        overridesOut[keys[i]] = state.pricing.overrides[keys[i]];
      }
    }
    return {
      currency: state.pricing.currency,
      rate: state.pricing.rate,
      rateCustom: Boolean(state.pricing.rateCustom),
      autoSync: Boolean(state.pricing.autoSync),
      overrides: overridesOut,
      live: state.pricing.live || null
    };
  }

  function loadPricingConfig() {
    var parsed = null;
    try {
      var raw = localStorage.getItem(App.PRICING_STORAGE_KEY);
      if (raw) parsed = JSON.parse(raw);
    } catch (e) {}
    state.pricing = App.sanitizePricingConfigObject(parsed);
  }

  function savePricingConfigLocalOnly() {
    try {
      var payload = buildPricingStoragePayload();
      if (!payload.live) delete payload.live;
      localStorage.setItem(App.PRICING_STORAGE_KEY, JSON.stringify(payload));
    } catch (e) {}
  }

  function drainServerSettingsQueue() {
    if (settingsSaveInFlight || !pendingSettingsPatch || !state.syncAvailable || typeof fetch !== 'function') return;
    var patchToSend = pendingSettingsPatch;
    pendingSettingsPatch = null;
    settingsSaveInFlight = true;
    try {
      fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patchToSend)
      }).then(function (res) {
        if (!res || !res.ok) throw new Error('HTTP ' + (res ? res.status : 0));
      }).catch(function () {
        if (!pendingSettingsPatch && typeof App.showToast === 'function') {
          App.showToast('保存单价设置至本地服务失败，已暂存在浏览器', true);
        }
      }).finally(function () {
        settingsSaveInFlight = false;
        if (pendingSettingsPatch) drainServerSettingsQueue();
      });
    } catch (e) {
      settingsSaveInFlight = false;
    }
  }

  function scheduleServerSettingsSave(patch) {
    if (!state.syncAvailable || typeof fetch !== 'function') return;
    pendingSettingsPatch = Object.assign({}, pendingSettingsPatch || {}, patch);
    if (settingsSaveTimer) clearTimeout(settingsSaveTimer);
    settingsSaveTimer = setTimeout(function () {
      settingsSaveTimer = null;
      drainServerSettingsQueue();
    }, SETTINGS_SYNC_DEBOUNCE_MS);
  }

  function savePricingConfig(opts) {
    savePricingConfigLocalOnly();
    if (!(opts && opts.skipServerSync)) {
      markPricingMutated();
      scheduleServerSettingsSave({ pricing: buildPricingStoragePayload() });
    }
  }

  function fetchSettingsJsonWithTimeout(timeoutMs) {
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    var reqOpts = { method: 'GET', cache: 'no-store' };
    var timer = null;
    if (ctrl) {
      reqOpts.signal = ctrl.signal;
      timer = setTimeout(function () {
        try { ctrl.abort(); } catch (e) {}
      }, timeoutMs);
    }
    return fetch('/api/settings', reqOpts).then(function (res) {
      if (timer) clearTimeout(timer);
      return res.ok ? res.json() : null;
    }, function (err) {
      if (timer) clearTimeout(timer);
      throw err;
    });
  }

  function hasNonDefaultLocalSettings() {
    var defaultRate = (App.PRICING_CATALOG && App.PRICING_CATALOG.defaultUsdCnyRate) || App.DEFAULT_USD_CNY_RATE;
    return countCustomPriceOverrides() > 0 ||
      state.pricing.currency !== 'USD' ||
      Math.abs(state.pricing.rate - defaultRate) > 1e-6 ||
      Boolean(state.pricing.live) ||
      Boolean(state.pricing.autoSync);
  }

  function applyHydratedServerSettings(serverPricing) {
    state.pricing = App.sanitizePricingConfigObject(serverPricing);
    // 递增变更序列以失效 agg.derived.prevCost 缓存，但不置 pendingPreHydrateEdit
    pricingMutationSeq += 1;
    savePricingConfigLocalOnly();
    if (typeof App.syncDashboardAfterPricing === 'function') App.syncDashboardAfterPricing();
    if (typeof App.updatePricingModalHeaderMeta === 'function') App.updatePricingModalHeaderMeta();
    if (state.pricingModalOpen && typeof App.renderPricingModalTable === 'function') {
      App.renderPricingModalTable();
    }
  }

  function hydrateSettingsFromServer(opts) {
    if (!state.syncAvailable || typeof fetch !== 'function') return Promise.resolve(false);
    var baselineSeq = (opts && typeof opts.sinceSeq === 'number') ? opts.sinceSeq : pricingMutationSeq;
    var hadPreHydrateEdit = pendingPreHydrateEdit;

    return fetchSettingsJsonWithTimeout(SETTINGS_FETCH_TIMEOUT_MS)
      .then(function (body) {
        var editedLocally = hadPreHydrateEdit || pricingMutationSeq !== baselineSeq || Boolean(state.pricingDebounceTimer);
        if (editedLocally) {
          pendingPreHydrateEdit = false;
          if (!state.pricingDebounceTimer) {
            scheduleServerSettingsSave({ pricing: buildPricingStoragePayload() });
          }
          return false;
        }
        if (!body || !body.ok) return false;
        if (body.exists && body.settings && typeof body.settings === 'object') {
          if (body.settings.pricing && typeof body.settings.pricing === 'object') {
            applyHydratedServerSettings(body.settings.pricing);
            return true;
          }
          return false;
        }
        if (hasNonDefaultLocalSettings()) {
          scheduleServerSettingsSave({ pricing: buildPricingStoragePayload() });
        }
        return false;
      })
      .catch(function () { return false; });
  }

  function resetModelPriceOverride(modelName) {
    var fam = App.getPricingFamily(modelName);
    if (!state.pricing.overrides || !App.hasOwnPricingKey(state.pricing.overrides, fam)) {
      return false;
    }
    delete state.pricing.overrides[fam];
    return true;
  }

  function resetPricingToDefault(opts) {
    var defaultRate = (App.PRICING_CATALOG && App.PRICING_CATALOG.defaultUsdCnyRate) || App.DEFAULT_USD_CNY_RATE;
    state.pricing.rate = defaultRate;
    state.pricing.rateCustom = false;
    state.pricing.overrides = Object.create(null);
    state.pricing.live = null;
    if (!(opts && opts.skipSave)) savePricingConfig();
  }

  function reconcileOverridesAfterLiveSync(validIncomingKeys, preserveOverrides) {
    if (!state.pricing.overrides || typeof state.pricing.overrides !== 'object') return;
    if (!preserveOverrides) {
      for (var k = 0; k < validIncomingKeys.length; k++) {
        delete state.pricing.overrides[validIncomingKeys[k]];
      }
    }
    var ovKeys = Object.keys(state.pricing.overrides);
    for (var i = 0; i < ovKeys.length; i++) {
      var fam = ovKeys[i];
      var ov = state.pricing.overrides[fam];
      if (!ov) {
        delete state.pricing.overrides[fam];
        continue;
      }
      if (!preserveOverrides) {
        var base = App.getBaseModelPrice(fam);
        if (Math.abs(ov.input - base.input) < 1e-9 && Math.abs(ov.cache - base.cache) < 1e-9 && Math.abs(ov.output - base.output) < 1e-9) {
          delete state.pricing.overrides[fam];
        }
      }
    }
  }

  function applyLivePricingSync(payload, opts) {
    var preserveOverrides = Boolean(opts && (opts.preserveOverrides || opts.silent));
    var prevLive = state.pricing.live || null;
    var incomingRate = App.sanitizeRateNum(payload && payload.rate);
    var incomingPrices = (payload && payload.prices && typeof payload.prices === 'object') ? payload.prices : {};
    var hasIncomingPrices = Object.keys(incomingPrices).length > 0;
    var mergedModels = hasIncomingPrices
      ? (preserveOverrides && prevLive && prevLive.models ? Object.assign({}, prevLive.models, incomingPrices) : incomingPrices)
      : (prevLive ? prevLive.models : {});
    var sanitizedIncoming = App.sanitizeLivePricing({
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
      models: mergedModels
    });

    if (sanitizedIncoming) state.pricing.live = sanitizedIncoming;

    var defaultRate = (App.PRICING_CATALOG && App.PRICING_CATALOG.defaultUsdCnyRate) || App.DEFAULT_USD_CNY_RATE;
    var prevBaseRate = (prevLive && prevLive.rate !== null) ? prevLive.rate : defaultRate;
    var userCustomizedRate = Boolean(state.pricing.rateCustom) || Math.abs(state.pricing.rate - prevBaseRate) > 1e-6;
    var rateUpdated = false;
    if (incomingRate !== null && (!preserveOverrides || !userCustomizedRate)) {
      state.pricing.rate = incomingRate;
      if (!preserveOverrides) state.pricing.rateCustom = false;
      rateUpdated = true;
    }

    var sanitizedIncomingModels = hasIncomingPrices
      ? (App.sanitizeLivePricing({ models: incomingPrices }) || { models: Object.create(null) }).models
      : Object.create(null);
    var validIncomingKeys = Object.keys(sanitizedIncomingModels);
    reconcileOverridesAfterLiveSync(validIncomingKeys, preserveOverrides);

    return {
      rateUpdated: rateUpdated,
      rate: state.pricing.rate,
      matchedCount: validIncomingKeys.length,
      preservedCustomCount: countCustomPriceOverrides()
    };
  }

  function countCustomPriceOverrides() {
    if (!state.pricing.overrides) return 0;
    return Object.keys(state.pricing.overrides).length;
  }

  App.getPricingMutationSeq = getPricingMutationSeq;
  App.markPricingMutated = markPricingMutated;
  App.scheduleServerSettingsSave = scheduleServerSettingsSave;
  App.loadPricingConfig = loadPricingConfig;
  App.savePricingConfig = savePricingConfig;
  App.hydrateSettingsFromServer = hydrateSettingsFromServer;
  App.resetModelPriceOverride = resetModelPriceOverride;
  App.resetPricingToDefault = resetPricingToDefault;
  App.applyLivePricingSync = applyLivePricingSync;
  App.countCustomPriceOverrides = countCustomPriceOverrides;
})(typeof window !== 'undefined' ? window : globalThis);
