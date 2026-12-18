/* Antigravity Token Dashboard - Live Pricing Sync Client (Server API + Offline Fallback) */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  var PRICING_SYNC_TIMEOUT_MS = 15000;
  var compiledOpenRouterRules = null;

  var FALLBACK_FX_SOURCES = [
    { name: 'ExchangeRate-API', url: 'https://open.er-api.com/v6/latest/USD', format: 'er_api' },
    { name: 'Fawaz Currency API', url: 'https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json', format: 'fawaz' },
    { name: 'Frankfurter (ECB)', url: 'https://api.frankfurter.dev/v1/latest?base=USD&symbols=CNY', format: 'frankfurter' }
  ];

  function getCatalog() {
    return App.PRICING_CATALOG || {};
  }

  function getCompiledOpenRouterRules() {
    if (compiledOpenRouterRules !== null) return compiledOpenRouterRules;
    var raw = getCatalog().openRouterRules;
    if (!Array.isArray(raw)) {
      compiledOpenRouterRules = [];
      return compiledOpenRouterRules;
    }
    compiledOpenRouterRules = raw.map(function (r) {
      return {
        all: Array.isArray(r.all) ? r.all.map(function (p) { return new RegExp(p, 'i'); }) : [],
        any: Array.isArray(r.any) ? r.any.map(function (p) { return new RegExp(p, 'i'); }) : [],
        candidates: Array.isArray(r.candidates) ? r.candidates.slice() : []
      };
    });
    return compiledOpenRouterRules;
  }

  function resolveOpenRouterCandidatesClient(familyName) {
    var s = String(familyName || '').trim().toLowerCase();
    if (!s || s.indexOf('context compaction') !== -1 || s.indexOf('未记录模型') !== -1) return [];
    if (s.indexOf('claude') !== -1) {
      var vm = /(\d+(?:\.\d+)?)/.exec(s);
      if (s.indexOf('opus') !== -1) {
        if (s.indexOf('5.5') !== -1) return ['anthropic/claude-opus-5.5'];
        return [vm ? ('anthropic/claude-opus-' + vm[1]) : 'anthropic/claude-opus-4.6'];
      }
      if (s.indexOf('sonnet') !== -1) {
        if (s.indexOf('5.5') !== -1) return ['anthropic/claude-sonnet-5.5'];
        return [vm ? ('anthropic/claude-sonnet-' + vm[1]) : 'anthropic/claude-sonnet-4.6'];
      }
    }

    var rules = getCompiledOpenRouterRules();
    for (var i = 0; i < rules.length; i++) {
      var r = rules[i];
      var allOk = true;
      for (var a = 0; a < r.all.length; a++) {
        if (!r.all[a].test(s)) { allOk = false; break; }
      }
      if (!allOk) continue;
      if (r.any.length > 0) {
        var anyOk = false;
        for (var b = 0; b < r.any.length; b++) {
          if (r.any[b].test(s)) { anyOk = true; break; }
        }
        if (!anyOk) continue;
      }
      return r.candidates.slice();
    }

    var gm = /gemini[^0-9]*(\d+(?:\.\d+)?)\s*(pro|flash)\b/.exec(s);
    if (gm) {
      return ['google/gemini-' + gm[1] + '-' + gm[2], 'google/gemini-' + gm[1] + '-' + gm[2] + '-preview'];
    }
    return [];
  }

  function extractFxByFormat(fmt, data) {
    if (!data || typeof data !== 'object') return { rate: null, date: '' };
    if (fmt === 'fawaz') {
      return {
        rate: data.usd && data.usd.cny,
        date: typeof data.date === 'string' ? data.date.slice(0, 10) : ''
      };
    }
    if (fmt === 'er_api') {
      return {
        rate: data.rates && data.rates.CNY,
        date: typeof data.time_last_update_utc === 'string' ? data.time_last_update_utc.slice(0, 16) : ''
      };
    }
    return {
      rate: data.rates && data.rates.CNY,
      date: typeof data.date === 'string' ? data.date.slice(0, 10) : ''
    };
  }

  function fetchJsonWithTimeout(url, initOpts, timeoutMs) {
    if (typeof fetch !== 'function') {
      return Promise.reject(new Error('当前环境不支持网络请求'));
    }
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    var timer = null;
    var opts = Object.assign({}, initOpts || {});
    if (ctrl) {
      opts.signal = ctrl.signal;
      timer = setTimeout(function () {
        try { ctrl.abort(); } catch (e) {}
      }, timeoutMs || PRICING_SYNC_TIMEOUT_MS);
    }
    return fetch(url, opts).then(function (resp) {
      if (timer) clearTimeout(timer);
      return resp.text().then(function (txt) {
        var parsed = null;
        try { parsed = txt ? JSON.parse(txt) : null; } catch (e) {}
        return { ok: resp.ok, status: resp.status, data: parsed };
      });
    }, function (err) {
      if (timer) clearTimeout(timer);
      throw err;
    });
  }

  function fetchDirectFxClient() {
    var sources = Array.isArray(getCatalog().fxSources) && getCatalog().fxSources.length > 0
      ? getCatalog().fxSources
      : FALLBACK_FX_SOURCES;
    var idx = 0;
    var errs = [];
    function next() {
      if (idx >= sources.length) {
        return Promise.reject(new Error('汇率源不可达 (' + errs.join('; ') + ')'));
      }
      var src = sources[idx++];
      return fetchJsonWithTimeout(src.url, { method: 'GET' }, 6000).then(function (res) {
        if (!res.ok || !res.data) throw new Error('HTTP ' + res.status);
        var info = extractFxByFormat(src.format, res.data);
        var rate = Number(info.rate);
        if (!isFinite(rate) || rate <= 0 || rate >= 10000) throw new Error('汇率数据无效');
        return { rate: Number(rate.toFixed(4)), source: src.name, date: info.date || '' };
      }).catch(function (err) {
        errs.push(src.name + ': ' + (err && err.message ? err.message : '失败'));
        return next();
      });
    }
    return next();
  }

  function parsePer1mPriceClient(raw) {
    if (raw === null || raw === undefined || typeof raw === 'boolean') return null;
    if (typeof raw === 'string' && raw.trim() === '') return null;
    var perTok = Number(raw);
    if (!isFinite(perTok) || perTok < 0) return null;
    var per1m = Number((perTok * 1e6).toFixed(6));
    return (isFinite(per1m) && per1m >= 0 && per1m < 100000) ? per1m : null;
  }

  function fetchDirectOpenRouterClient(families) {
    var url = getCatalog().openRouterModelsUrl || 'https://openrouter.ai/api/v1/models';
    return fetchJsonWithTimeout(url, { method: 'GET' }, 10000).then(function (res) {
      if (!res.ok || !res.data || !Array.isArray(res.data.data)) {
        throw new Error('OpenRouter 响应异常');
      }
      var catalog = Object.create(null);
      for (var i = 0; i < res.data.data.length; i++) {
        var item = res.data.data[i];
        if (!item || typeof item !== 'object' || !item.id || !item.pricing) continue;
        var inp = parsePer1mPriceClient(item.pricing.prompt);
        var out = parsePer1mPriceClient(item.pricing.completion);
        if (inp === null || out === null) continue;
        var cch = parsePer1mPriceClient(item.pricing.input_cache_read);
        if (cch === null) cch = Number((inp * 0.1).toFixed(6));
        catalog[item.id] = {
          input: inp,
          cache: cch,
          output: out,
          remote_id: String(item.id)
        };
      }
      var prices = {};
      var matchedCount = 0;
      for (var fi = 0; fi < families.length; fi++) {
        var fam = families[fi];
        var cands = resolveOpenRouterCandidatesClient(fam);
        for (var ci = 0; ci < cands.length; ci++) {
          if (catalog[cands[ci]]) {
            prices[fam] = catalog[cands[ci]];
            matchedCount++;
            break;
          }
        }
      }
      return { source: 'OpenRouter', prices: prices, matched_count: matchedCount };
    });
  }

  function syncDirectClient(families) {
    var fxDone = fetchDirectFxClient().then(
      function (val) { return { ok: true, val: val }; },
      function (err) { return { ok: false, err: err && err.message ? err.message : '汇率同步失败' }; }
    );
    var priceDone = fetchDirectOpenRouterClient(families).then(
      function (val) { return { ok: true, val: val }; },
      function (err) { return { ok: false, err: err && err.message ? err.message : '模型单价同步失败' }; }
    );
    return Promise.all([fxDone, priceDone]).then(function (pair) {
      var fx = pair[0];
      var pr = pair[1];
      var warnings = [];
      if (!fx.ok) warnings.push(fx.err);
      if (!pr.ok) warnings.push(pr.err);
      if (!fx.ok && !pr.ok) {
        throw new Error('实时同步失败：汇率与模型单价源均不可达');
      }
      return {
        ok: true,
        synced_at: new Date().toISOString(),
        rate: fx.ok ? fx.val.rate : null,
        rate_source: fx.ok ? fx.val.source : '',
        rate_date: fx.ok ? fx.val.date : '',
        price_source: pr.ok ? pr.val.source : '',
        prices: pr.ok ? pr.val.prices : {},
        matched_count: pr.ok ? pr.val.matched_count : 0,
        warnings: warnings
      };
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

  function isServerPricingEligible() {
    if (state.syncAvailable) return true;
    try {
      return typeof location !== 'undefined' && (location.protocol === 'http:' || location.protocol === 'https:');
    } catch (e) {
      return false;
    }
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
    var defaults = Array.isArray(getCatalog().defaultSyncFamilies) ? getCatalog().defaultSyncFamilies : [];
    for (var j = 0; j < defaults.length; j++) {
      if (!set.has(defaults[j])) {
        set.add(defaults[j]);
        out.push(defaults[j]);
      }
    }
    return out;
  }

  function requestLatestPricing(families, hasLoadedModels) {
    if (!isServerPricingEligible() || typeof fetch !== 'function') {
      return syncDirectClient(families);
    }
    var serverFamilies = hasLoadedModels ? families : [];
    return fetchJsonWithTimeout('/api/pricing/sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ families: serverFamilies })
    }, PRICING_SYNC_TIMEOUT_MS).then(function (res) {
      if (res.data && res.data.ok) return res.data;
      if (res.status === 404 || res.status === 405) return syncDirectClient(families);
      var errMsg = (res.data && res.data.error) ? res.data.error : ('HTTP ' + res.status);
      var err = new Error(errMsg);
      err.isServerPayloadError = Boolean(res.data && res.status >= 400 && res.status !== 404 && res.status !== 405);
      throw err;
    }).catch(function (err) {
      if (err && err.isServerPayloadError) throw err;
      return syncDirectClient(families);
    });
  }

  function syncLatestPricing(opts) {
    var silent = Boolean(opts && opts.silent);
    if (state.pricingSyncing) return Promise.resolve(null);
    if (typeof App.flushPricingDebounce === 'function') App.flushPricingDebounce();
    var hasLoadedModels = Boolean(state.raw && Array.isArray(state.sortedModels) && state.sortedModels.length > 0);
    var families = collectTargetFamilies();
    setPricingSyncUi(true);

    return requestLatestPricing(families, hasLoadedModels).then(function (payload) {
      var summary = App.applyLivePricingSync(payload);
      if (dom.pricingRateInput && summary.rateUpdated) {
        dom.pricingRateInput.value = App.formatRateNum(summary.rate);
        var field = typeof dom.pricingRateInput.closest === 'function'
          ? dom.pricingRateInput.closest('.pricing-rate-field')
          : null;
        if (field) field.classList.remove('is-invalid');
      }
      if (typeof App.applyPricingChange === 'function') App.applyPricingChange(false);
      if (typeof App.updatePricingModalHeaderMeta === 'function') App.updatePricingModalHeaderMeta();

      if (!silent) {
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
        App.showToast(toastMsg);
      }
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

  function maybeInitLivePricing() {
    if ((state.pricing && state.pricing.live) || state.pricingInitAttempted || state.pricingSyncing) {
      return Promise.resolve(null);
    }
    state.pricingInitAttempted = true;
    return syncLatestPricing({ silent: true });
  }

  App.resolveOpenRouterCandidatesClient = resolveOpenRouterCandidatesClient;
  App.syncLatestPricing = syncLatestPricing;
  App.maybeInitLivePricing = maybeInitLivePricing;
})(typeof window !== 'undefined' ? window : globalThis);
