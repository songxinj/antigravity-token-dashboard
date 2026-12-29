/* Antigravity Token Dashboard - Pricing Modal Lifecycle, Debounce & Control Bindings */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  var PRICING_DEBOUNCE_MS = 150;
  var PRICING_SEARCH_DEBOUNCE_MS = 120;
  var pricingSearchDebounceTimer = null;

  function cancelPendingPricingDebounce() {
    if (state.pricingDebounceTimer) {
      clearTimeout(state.pricingDebounceTimer);
      state.pricingDebounceTimer = null;
    }
  }

  function cancelPendingPricingSearchDebounce() {
    if (pricingSearchDebounceTimer) {
      clearTimeout(pricingSearchDebounceTimer);
      pricingSearchDebounceTimer = null;
    }
  }

  function syncDashboardAfterPricing() {
    state.pricingDirty = false;
    App.syncCurrencyToggleUI();
    if (state.agg) {
      if (typeof App.renderCostSummary === 'function') App.renderCostSummary(state.agg);
      if (typeof App.renderDonutChart === 'function') App.renderDonutChart(state.agg);
      if (state.tableTab === 'model' && typeof App.applyModelTableFilterSortAndRender === 'function') {
        App.applyModelTableFilterSortAndRender();
      }
    }
    if (state.drawer && typeof App.renderDrawerContent === 'function') {
      App.renderDrawerContent();
    }
  }

  function applyPricingChange(skipModalRebuild) {
    cancelPendingPricingDebounce();
    App.savePricingConfig();
    App.syncCurrencyToggleUI();
    var cost = state.agg ? App.recomputeAggCost(state.agg) : null;
    if (state.pricingModalOpen) {
      state.pricingDirty = true;
      if (skipModalRebuild) App.updatePricingModalLiveValues(cost);
      else App.renderPricingModalTable(cost);
      return;
    }
    syncDashboardAfterPricing();
  }

  function schedulePricingModalUpdate() {
    cancelPendingPricingDebounce();
    state.pricingDirty = true;
    if (typeof App.markPricingMutated === 'function') App.markPricingMutated();
    state.pricingDebounceTimer = setTimeout(function () {
      state.pricingDebounceTimer = null;
      applyPricingChange(true);
    }, PRICING_DEBOUNCE_MS);
  }

  function flushPricingDebounce() {
    if (!state.pricingDebounceTimer) return;
    cancelPendingPricingDebounce();
    applyPricingChange(true);
  }

  function commitPricingInput(inp, deferRender) {
    if (!inp) return false;
    var fIdx = Number(inp.getAttribute('data-p-fidx'));
    var field = inp.getAttribute('data-p-field');
    var grp = state.pricingFamilies[fIdx];
    if (!grp) return false;
    var val = parseFloat(inp.value);
    var valid = isFinite(val) && val >= 0 && val < 100000;
    inp.classList.toggle('is-invalid', !valid);
    if (!valid) return false;

    var roundedVal = Number(val.toFixed(6));
    var family = grp.family;
    var base = typeof App.getBaseModelPrice === 'function' ? App.getBaseModelPrice(family) : App.getDefaultModelPrice(family);
    var cur = App.getEffectiveModelPrice(family);
    var next = { input: cur.input, cache: cur.cache, output: cur.output };
    next[field] = roundedVal;

    if (Math.abs(next.input - base.input) < 1e-9 && Math.abs(next.cache - base.cache) < 1e-9 && Math.abs(next.output - base.output) < 1e-9) {
      delete state.pricing.overrides[family];
    } else {
      state.pricing.overrides[family] = next;
    }
    if (deferRender) schedulePricingModalUpdate();
    else applyPricingChange(true);
    return true;
  }

  function commitPricingRateInput(deferRender) {
    if (!dom.pricingRateInput) return false;
    var val = parseFloat(dom.pricingRateInput.value);
    var sanitized = App.sanitizeRateNum ? App.sanitizeRateNum(val) : ((isFinite(val) && val > 0 && val < 10000) ? Number(val.toFixed(4)) : null);
    var field = dom.pricingRateInput.closest('.pricing-rate-field');
    var valid = sanitized !== null;
    if (field) field.classList.toggle('is-invalid', !valid);
    if (!valid) return false;
    var defaultRate = (App.PRICING_CATALOG && App.PRICING_CATALOG.defaultUsdCnyRate) || App.DEFAULT_USD_CNY_RATE;
    var baseRate = (state.pricing.live && state.pricing.live.rate !== null) ? state.pricing.live.rate : defaultRate;
    state.pricing.rate = sanitized;
    state.pricing.rateCustom = Math.abs(sanitized - baseRate) > 1e-6;
    if (deferRender) schedulePricingModalUpdate();
    else applyPricingChange(true);
    return true;
  }

  function openPricingModal() {
    if (!state.raw) return;
    App.closeAllPopovers(null);
    if (!state.pricingModalOpen) {
      var activeEl = document.activeElement;
      state.pricingReturnFocusEl = (activeEl && activeEl !== document.body) ? activeEl : dom.openPricingBtn;
    }
    state.pricingModalOpen = true;
    state.pricingSearch = '';
    if (dom.pricingSearchInput) dom.pricingSearchInput.value = '';
    App.syncCurrencyToggleUI();
    App.updatePricingModalHeaderMeta();
    App.renderPricingModalTable();
    App.syncQuickNavVisibility();
    if (dom.pricingBackdrop) dom.pricingBackdrop.hidden = false;
    if (dom.pricingModal) {
      dom.pricingModal.hidden = false;
      requestAnimationFrame(function () {
        if (!state.pricingModalOpen) return;
        var focusTarget = dom.pricingCloseBtn || App.getFocusableElements(dom.pricingModal)[0] || dom.pricingModal;
        if (focusTarget && typeof focusTarget.focus === 'function') focusTarget.focus();
      });
    }
  }

  function closePricingModal() {
    if (!state.pricingModalOpen) return;
    cancelPendingPricingSearchDebounce();
    var hadPending = Boolean(state.pricingDebounceTimer);
    cancelPendingPricingDebounce();
    if (hadPending) {
      App.savePricingConfig();
      state.pricingDirty = true;
    }
    state.pricingModalOpen = false;
    App.syncQuickNavVisibility();
    if (dom.pricingBackdrop) dom.pricingBackdrop.hidden = true;
    if (dom.pricingModal) dom.pricingModal.hidden = true;
    if (state.pricingDirty) syncDashboardAfterPricing();
    var returnEl = state.pricingReturnFocusEl;
    state.pricingReturnFocusEl = null;
    App.restoreFocus(returnEl);
  }

  function setCurrency(nextCur) {
    var cur = nextCur === 'CNY' ? 'CNY' : 'USD';
    if (state.pricing.currency === cur) return;
    state.pricing.currency = cur;
    applyPricingChange(true);
  }

  function bindPricingRateInputEvents() {
    if (!dom.pricingRateInput) return;
    dom.pricingRateInput.addEventListener('input', function () { commitPricingRateInput(true); });
    dom.pricingRateInput.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      if (commitPricingRateInput(false)) {
        closePricingModal();
        App.showToast('单价设置已保存');
      } else {
        App.showToast('请输入大于 0 的有效汇率', true);
      }
    });
    dom.pricingRateInput.addEventListener('blur', function () {
      flushPricingDebounce();
      var field = dom.pricingRateInput.closest('.pricing-rate-field');
      if (field) field.classList.remove('is-invalid');
      dom.pricingRateInput.value = App.formatRateNum(state.pricing.rate);
    });
  }

  function bindPricingTableBodyEvents() {
    if (!dom.pricingTableBody) return;
    dom.pricingTableBody.addEventListener('click', function (e) {
      var resetBtn = e.target.closest('.pricing-row-reset[data-p-reset-fidx]');
      if (!resetBtn) return;
      var fIdx = Number(resetBtn.getAttribute('data-p-reset-fidx'));
      var grp = state.pricingFamilies[fIdx];
      if (!grp) return;
      if (App.resetModelPriceOverride(grp.family)) {
        applyPricingChange(false);
        App.showToast('已还原 ' + grp.family + ' 参考单价');
      }
    });
    dom.pricingTableBody.addEventListener('input', function (e) {
      var inp = e.target.closest('.pricing-input[data-p-fidx]');
      if (inp) commitPricingInput(inp, true);
    });
    dom.pricingTableBody.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter') return;
      var inp = e.target.closest('.pricing-input[data-p-fidx]');
      if (!inp) return;
      e.preventDefault();
      if (commitPricingInput(inp, false)) {
        closePricingModal();
        App.showToast('单价设置已保存');
      } else {
        App.showToast('请输入大于等于 0 的有效单价', true);
      }
    });
    dom.pricingTableBody.addEventListener('blur', function (e) {
      var inp = e.target.closest('.pricing-input[data-p-fidx]');
      if (!inp) return;
      flushPricingDebounce();
      var fIdx = Number(inp.getAttribute('data-p-fidx'));
      var field = inp.getAttribute('data-p-field');
      var grp = state.pricingFamilies[fIdx];
      if (!grp) return;
      inp.classList.remove('is-invalid');
      var eff = App.getEffectiveModelPrice(grp.family);
      var fmtPrice = App.formatPriceNum || App.formatRateNum;
      inp.value = fmtPrice(eff[field]);
    }, true);
  }

  function bindPricingControls() {
    function onCurrencyClick(e) {
      var btn = e.target.closest('.seg-btn[data-currency]');
      if (btn) setCurrency(btn.getAttribute('data-currency'));
    }
    if (dom.costCurrencyGroup) dom.costCurrencyGroup.addEventListener('click', onCurrencyClick);
    if (dom.pricingCurrencyGroup) dom.pricingCurrencyGroup.addEventListener('click', onCurrencyClick);
    if (dom.openPricingBtn) dom.openPricingBtn.addEventListener('click', openPricingModal);
    if (dom.pricingBackdrop) dom.pricingBackdrop.addEventListener('click', closePricingModal);
    if (dom.pricingCloseBtn) dom.pricingCloseBtn.addEventListener('click', closePricingModal);
    if (dom.pricingDoneBtn) dom.pricingDoneBtn.addEventListener('click', closePricingModal);

    if (dom.pricingResetBtn) {
      dom.pricingResetBtn.addEventListener('click', function () {
        cancelPendingPricingDebounce();
        App.resetPricingToDefault({ skipSave: true });
        applyPricingChange(false);
        App.updatePricingModalHeaderMeta();
        App.showToast('已恢复默认参考单价与汇率');
      });
    }
    if (dom.pricingAutoSyncToggle) {
      dom.pricingAutoSyncToggle.addEventListener('change', function () {
        state.pricing.autoSync = Boolean(dom.pricingAutoSyncToggle.checked);
        App.savePricingConfig();
        App.showToast(state.pricing.autoSync ? '已开启启动时自动同步参考价' : '已关闭启动时自动联网同步');
      });
    }
    if (dom.pricingSearchInput) {
      dom.pricingSearchInput.addEventListener('input', function () {
        flushPricingDebounce();
        state.pricingSearch = dom.pricingSearchInput.value || '';
        cancelPendingPricingSearchDebounce();
        pricingSearchDebounceTimer = setTimeout(function () {
          pricingSearchDebounceTimer = null;
          if (state.pricingModalOpen) App.renderPricingModalTable(null, { reuseGroups: true });
        }, PRICING_SEARCH_DEBOUNCE_MS);
      });
      dom.pricingSearchInput.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') e.preventDefault();
      });
    }
    if (dom.pricingSyncBtn) {
      dom.pricingSyncBtn.addEventListener('click', function () {
        if (typeof App.syncLatestPricing === 'function') App.syncLatestPricing();
      });
    }
    bindPricingRateInputEvents();
    bindPricingTableBodyEvents();
  }

  App.syncDashboardAfterPricing = syncDashboardAfterPricing;
  App.flushPricingDebounce = flushPricingDebounce;
  App.applyPricingChange = applyPricingChange;
  App.commitPricingInput = commitPricingInput;
  App.commitPricingRateInput = commitPricingRateInput;
  App.closePricingModal = closePricingModal;
  App.bindPricingControls = bindPricingControls;
})(typeof window !== 'undefined' ? window : globalThis);
