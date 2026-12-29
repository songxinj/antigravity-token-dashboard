/* Antigravity Token Dashboard - Live Pricing Sync Client (CSP-Safe Local Server Proxy) */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  var PRICING_SYNC_TIMEOUT_MS = 15000;
  var LIVE_PRICING_TTL_MS = 24 * 60 * 60 * 1000;
  var UNPRICED_SYNC_COOLDOWN_MS = 10 * 60 * 1000;
  var IGNORED_SYNTHETIC_FAMILIES = {
    '未记录模型 (旧日志)': true,
    'Context Compaction': true,
    '未知模型': true,
    'unknown': true
  };
  var lastUnpricedSig = '';
  var lastUnpricedAttemptAt = 0;

  function isLivePricingFresh(live) {
    if (!live || !live.syncedAt) return false;
    var syncedMs = Date.parse(live.syncedAt);
    if (!isFinite(syncedMs)) return false;
    var age = Date.now() - syncedMs;
    return age >= -60000 && age < LIVE_PRICING_TTL_MS;
  }

  function fetchPricingJsonWithTimeout(url, options, timeoutMs) {
    if (typeof fetch !== 'function') {
      return Promise.reject(new Error('当前环境不支持网络请求'));
    }
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    var reqOpts = options ? Object.assign({}, options) : {};
    var timedOut = false;
    var timer = null;
    if (ctrl) {
      reqOpts.signal = ctrl.signal;
      timer = setTimeout(function () {
        timedOut = true;
        try { ctrl.abort(); } catch (e) {}
      }, timeoutMs);
    }
    return fetch(url, reqOpts).then(function (res) {
      var readP = typeof res.text === 'function'
        ? res.text().then(function (t) { try { return JSON.parse(t); } catch (e) { return null; } }, function () { return null; })
        : (typeof res.json === 'function' ? res.json().catch(function () { return null; }) : Promise.resolve(null));
      return readP.then(function (data) {
        if (timer) clearTimeout(timer);
        return { ok: Boolean(res.ok), status: res.status, data: data };
      });
    }, function (err) {
      if (timer) clearTimeout(timer);
      if (timedOut || (err && err.name === 'AbortError')) {
        var tErr = new Error('网络请求超时');
        tErr.isTimeout = true;
        throw tErr;
      }
      throw err;
    });
  }

  function setPricingSyncUi(syncing) {
    state.pricingSyncing = Boolean(syncing);
    var btn = dom.pricingSyncBtn;
    if (!btn) return;
    btn.disabled = state.pricingSyncing;
    if (btn.classList && typeof btn.classList.toggle === 'function') {
      btn.classList.toggle('is-syncing', state.pricingSyncing);
    }
    var txtEl = typeof btn.querySelector === 'function' ? btn.querySelector('.pricing-sync-text') : null;
    if (txtEl) txtEl.textContent = state.pricingSyncing ? '同步中…' : '同步最新价格';
  }

  function collectTargetFamilies() {
    var set = new Set();
    var out = [];
    if (state.raw && Array.isArray(state.sortedModels) && state.sortedModels.length > 0 && typeof App.buildPricingFamilyGroups === 'function') {
      var groups = App.buildPricingFamilyGroups();
      for (var i = 0; i < groups.length; i++) {
        if (!set.has(groups[i].family)) {
          set.add(groups[i].family);
          out.push(groups[i].family);
        }
      }
    }
    var cat = App.PRICING_CATALOG || {};
    var defaults = Array.isArray(cat.defaultSyncFamilies) ? cat.defaultSyncFamilies : [];
    for (var j = 0; j < defaults.length; j++) {
      if (!set.has(defaults[j])) {
        set.add(defaults[j]);
        out.push(defaults[j]);
      }
    }
    var prevLiveModels = state.pricing && state.pricing.live && state.pricing.live.models;
    if (prevLiveModels && typeof prevLiveModels === 'object') {
      var liveKeys = Object.keys(prevLiveModels);
      for (var k = 0; k < liveKeys.length; k++) {
        if (!set.has(liveKeys[k])) {
          set.add(liveKeys[k]);
          out.push(liveKeys[k]);
        }
      }
    }
    return out;
  }

  function requestLatestPricing(families, hasLoadedModels) {
    var serverFamilies = hasLoadedModels ? families : [];
    return App.fetchPricingJsonWithTimeout('/api/pricing/sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ families: serverFamilies })
    }, PRICING_SYNC_TIMEOUT_MS).then(function (res) {
      if (res.data && res.data.ok) return res.data;
      var errMsg = (res.data && res.data.error)
        ? res.data.error
        : ((res.status === 404 || res.status === 405)
          ? '当前本地服务不支持实时价格同步接口'
          : ('后端价格同步失败（HTTP ' + res.status + '）'));
      var err = new Error(errMsg);
      err.isServerPayloadError = true;
      throw err;
    }).catch(function (err) {
      if (err && (err.isTimeout || err.name === 'AbortError')) {
        throw new Error('后端实时价格同步超时（' + Math.round(PRICING_SYNC_TIMEOUT_MS / 1000) + ' 秒），请稍后重试');
      }
      if (err && err.isServerPayloadError) throw err;
      throw new Error('无法连接本地服务同步实时价格，请确认服务正在运行');
    });
  }

  function buildSyncSuccessToast(summary, payload) {
    var msgParts = [];
    if (summary.rateUpdated) msgParts.push('汇率 ' + App.formatRateNum(summary.rate));
    if (summary.matchedCount > 0) msgParts.push(summary.matchedCount + ' 项模型单价');
    var toastMsg = msgParts.length ? ('已同步最新' + msgParts.join('与')) : '已完成实时同步';
    if (summary.preservedCustomCount > 0) {
      toastMsg += '（保留 ' + summary.preservedCustomCount + ' 项自定义）';
    }
    if (Array.isArray(payload.warnings) && payload.warnings.length > 0) {
      toastMsg += ' · 部分源未就绪';
    }
    return toastMsg;
  }

  function syncLatestPricing(opts) {
    var silent = Boolean(opts && opts.silent);
    if (state.pricingSyncing) return Promise.resolve(null);
    if (typeof App.flushPricingDebounce === 'function') App.flushPricingDebounce();
    var hasLoadedModels = Boolean(state.raw && Array.isArray(state.sortedModels) && state.sortedModels.length > 0);
    var families = collectTargetFamilies();
    setPricingSyncUi(true);

    var preserveOv = Boolean(silent || (opts && opts.preserveOverrides));
    return requestLatestPricing(families, hasLoadedModels).then(function (payload) {
      var summary = App.applyLivePricingSync(payload, { preserveOverrides: preserveOv });
      if (dom.pricingRateInput && summary.rateUpdated && (!silent || document.activeElement !== dom.pricingRateInput)) {
        dom.pricingRateInput.value = App.formatRateNum(summary.rate);
        var field = typeof dom.pricingRateInput.closest === 'function'
          ? dom.pricingRateInput.closest('.pricing-rate-field')
          : null;
        if (field) field.classList.remove('is-invalid');
      }
      if (typeof App.applyPricingChange === 'function') App.applyPricingChange(false);
      if (typeof App.updatePricingModalHeaderMeta === 'function') App.updatePricingModalHeaderMeta();
      if (!silent) App.showToast(buildSyncSuccessToast(summary, payload));
      return payload;
    }).catch(function (err) {
      if (!silent) {
        App.showToast((err && err.message) ? err.message : '实时价格同步失败，请检查网络连接', true);
      }
      return null;
    }).finally(function () {
      setPricingSyncUi(false);
    });
  }

  function collectUnpricedFamilies() {
    var names = [];
    if (Array.isArray(state.sortedModels) && state.sortedModels.length > 0) {
      for (var i = 0; i < state.sortedModels.length; i++) names.push(state.sortedModels[i].name);
    } else if (state.raw && Array.isArray(state.raw.models)) {
      names = state.raw.models;
    }
    var liveModels = state.pricing && state.pricing.live && state.pricing.live.models;
    var overrides = state.pricing && state.pricing.overrides;
    var seen = Object.create(null);
    var missing = [];
    for (var j = 0; j < names.length; j++) {
      var fam = typeof App.getPricingFamily === 'function' ? App.getPricingFamily(names[j]) : String(names[j] || '').trim();
      if (!fam || IGNORED_SYNTHETIC_FAMILIES[fam] || seen[fam]) continue;
      seen[fam] = true;
      if (App.hasOwnPricingKey && App.hasOwnPricingKey(liveModels, fam)) continue;
      if (App.hasOwnPricingKey && App.hasOwnPricingKey(overrides, fam)) continue;
      var defP = typeof App.getDefaultModelPrice === 'function' ? App.getDefaultModelPrice(fam) : null;
      if (defP && defP.isFallback === true) missing.push(fam);
    }
    missing.sort();
    return missing;
  }

  function maybeAutoSyncUnpricedModels() {
    if (!state.syncAvailable || state.pricingSyncing || !state.raw) return Promise.resolve(null);
    var missing = collectUnpricedFamilies();
    if (!missing.length) return Promise.resolve(null);
    var sig = missing.join('\n');
    var nowMs = Date.now();
    if (sig === lastUnpricedSig && (nowMs - lastUnpricedAttemptAt) < UNPRICED_SYNC_COOLDOWN_MS) {
      return Promise.resolve(null);
    }
    lastUnpricedSig = sig;
    lastUnpricedAttemptAt = nowMs;
    return syncLatestPricing({ silent: true, preserveOverrides: true });
  }

  function maybeInitLivePricing() {
    if (isLivePricingFresh(state.pricing && state.pricing.live) || state.pricingInitAttempted || state.pricingSyncing) {
      return Promise.resolve(null);
    }
    state.pricingInitAttempted = true;
    return syncLatestPricing({ silent: true });
  }

  App.fetchPricingJsonWithTimeout = fetchPricingJsonWithTimeout;
  App.syncLatestPricing = syncLatestPricing;
  App.maybeInitLivePricing = maybeInitLivePricing;
  App.maybeAutoSyncUnpricedModels = maybeAutoSyncUnpricedModels;
})(typeof window !== 'undefined' ? window : globalThis);
