/* Antigravity Token Dashboard - Pricing Configuration Modal & Currency Controls */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  var PRICING_DEBOUNCE_MS = 150;
  var DEFAULT_MODAL_SUBTEXT =
    '按基础模型家族配置（自动覆盖所有推理档位），默认基于 2026-11-27 官方公开 API 参考价与汇率中间价 6.7075；在线模式自动持久化至本地 data/settings.json';

  function formatSyncStamp(isoStr) {
    if (!isoStr || typeof isoStr !== 'string') return '';
    var d = new Date(isoStr);
    if (!isFinite(d.getTime())) return isoStr.slice(0, 16).replace('T', ' ');
    var pad = function (n) { return (n < 10 ? '0' : '') + n; };
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' +
      pad(d.getHours()) + ':' + pad(d.getMinutes());
  }

  function updatePricingModalHeaderMeta() {
    var live = state.pricing && state.pricing.live;
    if (dom.pricingModalSub) {
      if (live) {
        var parts = [];
        var tsLabel = formatSyncStamp(live.syncedAt);
        if (tsLabel) parts.push(tsLabel);
        if (live.priceSource) parts.push(live.priceSource);
        if (live.rateSource && live.rate) {
          parts.push(live.rateSource + ' ' + App.formatRateNum(live.rate));
        }
        dom.pricingModalSub.textContent =
          '已同步最新参考价与汇率' +
          (parts.length ? ('（' + parts.join(' · ') + '）') : '') +
          (state.syncAvailable ? '，已保存至本地 data/settings.json' : '，保存在本地浏览器');
      } else {
        dom.pricingModalSub.textContent = DEFAULT_MODAL_SUBTEXT;
      }
    }
    if (dom.pricingRateInput && typeof dom.pricingRateInput.closest === 'function') {
      var rateLabel = dom.pricingRateInput.closest('.pricing-rate-field');
      if (rateLabel) {
        if (live && live.rateSource && live.rate) {
          rateLabel.title = '最近同步汇率（' + live.rateSource + (live.rateDate ? (' · ' + live.rateDate) : '') + '）：1 USD = ' + App.formatRateNum(live.rate) + ' CNY';
        } else {
          rateLabel.title = '默认汇率参考 2026-11-27 人民币汇率中间价 6.7075';
        }
      }
    }
    if (dom.pricingAutoSyncToggle) {
      dom.pricingAutoSyncToggle.checked = Boolean(state.pricing && state.pricing.autoSync);
    }
  }

  function syncCurrencyToggleUI() {
    var cur = state.pricing.currency;
    if (dom.costCurrencyButtons) {
      for (var i = 0; i < dom.costCurrencyButtons.length; i++) {
        var btn = dom.costCurrencyButtons[i];
        var on = btn.getAttribute('data-currency') === cur;
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      }
    }
    if (dom.pricingRateInput && document.activeElement !== dom.pricingRateInput) {
      dom.pricingRateInput.value = App.formatRateNum(state.pricing.rate);
    }
    if (dom.pricingAutoSyncToggle) {
      dom.pricingAutoSyncToggle.checked = Boolean(state.pricing.autoSync);
    }
  }

  function buildPricingFamilyGroups() {
    var agg = state.agg;
    var sem = App.getSemanticColors();
    var compareText = App.compareText;
    var tierOrder = App.TIER_ORDER || { XHigh: 1, High: 2, Medium: 3, Low: 4, Thinking: 5 };
    var map = new Map();
    for (var i = 0; i < state.sortedModels.length; i++) {
      var m = state.sortedModels[i];
      var parsed = App.parsePricingFamily(m.name);
      var fam = parsed.family;
      var curTot = agg ? (agg.modelTotals[m.idx] || 0) : 0;
      var grp = map.get(fam);
      if (!grp) {
        grp = {
          family: fam,
          color: state.modelColorMap[m.idx] || sem.accent,
          modelIndices: [],
          rawNames: [],
          tierSet: new Set(),
          activeTotal: 0,
          allTotal: 0
        };
        map.set(fam, grp);
      }
      grp.modelIndices.push(m.idx);
      grp.rawNames.push(m.name);
      for (var ti = 0; ti < parsed.tiers.length; ti++) grp.tierSet.add(parsed.tiers[ti]);
      grp.activeTotal += curTot;
      grp.allTotal += m.total;
    }

    var groups = Array.from(map.values());
    for (var g = 0; g < groups.length; g++) {
      groups[g].tiers = Array.from(groups[g].tierSet).sort(function (a, b) {
        return (tierOrder[a] || 99) - (tierOrder[b] || 99);
      });
      groups[g].searchText = (groups[g].family + '\n' + groups[g].rawNames.join('\n')).toLowerCase();
    }
    groups.sort(function (a, b) {
      if (b.activeTotal !== a.activeTotal) return b.activeTotal - a.activeTotal;
      if (b.allTotal !== a.allTotal) return b.allTotal - a.allTotal;
      return compareText(a.family, b.family);
    });
    return groups;
  }

  function sumFamilyCostUsd(grp, cost) {
    if (!grp || !cost) return 0;
    var sum = 0;
    for (var i = 0; i < grp.modelIndices.length; i++) {
      sum += cost.perModel[grp.modelIndices[i]] || 0;
    }
    return sum;
  }

  function hasNonDefaultPricing() {
    var defaultRate = (App.PRICING_CATALOG && App.PRICING_CATALOG.defaultUsdCnyRate) || App.DEFAULT_USD_CNY_RATE;
    return App.countCustomPriceOverrides() > 0 ||
      Boolean(state.pricing.live) ||
      Math.abs(state.pricing.rate - defaultRate) > 1e-6;
  }

  function updatePricingModalFooter(precomputedCost) {
    if (dom.pricingResetBtn) {
      dom.pricingResetBtn.disabled = !hasNonDefaultPricing();
    }
    if (!dom.pricingFooterSummary || !state.agg || !state.raw) return;
    var cur = state.pricing.currency;
    var cost = precomputedCost || (state.agg.derived && state.agg.derived.cost) || App.recomputeAggCost(state.agg);
    var customCount = App.countCustomPriceOverrides();
    dom.pricingFooterSummary.innerHTML =
      '当前筛选预估总费用：<strong>' + App.escapeHtml(App.fmtMoney(cost.total, cur)) + '</strong>' +
      (cost.saved > 0 ? (' · 缓存已省 <strong>' + App.escapeHtml(App.fmtMoney(cost.saved, cur)) + '</strong>') : '') +
      (customCount > 0 ? (' · 已自定义 ' + App.fmtFull(customCount) + ' 项') : '');
  }

  function applyTagState(tr, eff) {
    if (!tr || !eff) return;
    tr.classList.toggle('is-custom', eff.isCustom);
    var resetBtn = typeof tr.querySelector === 'function' ? tr.querySelector('.pricing-row-reset') : null;
    if (resetBtn) resetBtn.hidden = !eff.isCustom;
    var tagEl = typeof tr.querySelector === 'function' ? tr.querySelector('.pricing-tag') : null;
    if (!tagEl) return;
    if (eff.isCustom) {
      tagEl.textContent = '已自定义';
      tagEl.className = 'pricing-tag is-custom';
      tagEl.title = '手动自定义参考单价';
      tagEl.hidden = false;
    } else if (eff.isLive) {
      var liveSrc = (state.pricing.live && state.pricing.live.priceSource) || '公开 API';
      tagEl.textContent = '实时';
      tagEl.className = 'pricing-tag is-live';
      tagEl.title = '实时参考价（' + liveSrc + (eff.remoteId ? (': ' + eff.remoteId) : '') + '）';
      tagEl.hidden = false;
    } else if (eff.isFallback) {
      tagEl.textContent = '默认兜底';
      tagEl.className = 'pricing-tag is-fallback';
      tagEl.title = '未匹配到公开参考价，使用默认兜底单价';
      tagEl.hidden = false;
    } else {
      tagEl.title = '';
      tagEl.hidden = true;
    }
  }

  function updatePricingModalLiveValues(precomputedCost) {
    if (!dom.pricingTableBody || !state.raw) return;
    var cur = state.pricing.currency;
    var agg = state.agg;
    var cost = precomputedCost || (agg ? App.recomputeAggCost(agg) : null);

    var trs = dom.pricingTableBody.querySelectorAll('tr[data-p-fidx]');
    for (var i = 0; i < trs.length; i++) {
      var tr = trs[i];
      var fIdx = Number(tr.getAttribute('data-p-fidx'));
      var grp = state.pricingFamilies[fIdx];
      if (!grp) continue;
      applyTagState(tr, App.getEffectiveModelPrice(grp.family));
      var costTd = tr.querySelector('.pricing-cost-cell');
      if (costTd) {
        var usd = sumFamilyCostUsd(grp, cost);
        costTd.textContent = App.fmtMoney(usd, cur);
        costTd.classList.toggle('is-zero', !(usd > 0));
      }
    }
    updatePricingModalFooter(cost);
  }

  function renderPricingModalTable(precomputedCost) {
    if (!dom.pricingTableBody || !state.raw) return;
    var agg = state.agg;
    var cur = state.pricing.currency;
    var escapeHtml = App.escapeHtml;
    var formatRateNum = App.formatRateNum;
    var cost = precomputedCost || (agg ? ((agg.derived && agg.derived.cost) || App.recomputeAggCost(agg)) : null);

    var allGroups = buildPricingFamilyGroups();
    var q = state.pricingSearch.trim().toLowerCase();
    var list = q ? allGroups.filter(function (g) { return g.searchText.indexOf(q) !== -1; }) : allGroups;
    state.pricingFamilies = list;

    if (!list.length) {
      dom.pricingTableBody.innerHTML = '';
      if (dom.pricingEmptyMsg) dom.pricingEmptyMsg.hidden = false;
      updatePricingModalFooter(cost);
      return;
    }

    if (dom.pricingEmptyMsg) dom.pricingEmptyMsg.hidden = true;
    var htmlParts = new Array(list.length);
    var liveSrc = (state.pricing.live && state.pricing.live.priceSource) || '公开 API';
    for (var i = 0; i < list.length; i++) {
      var grp = list[i];
      var eff = App.getEffectiveModelPrice(grp.family);
      var usd = sumFamilyCostUsd(grp, cost);
      var tagCls = eff.isCustom ? 'is-custom' : (eff.isLive ? 'is-live' : 'is-fallback');
      var tagTxt = eff.isCustom ? '已自定义' : (eff.isLive ? '实时' : '默认兜底');
      var tagTitle = eff.isCustom
        ? '手动自定义参考单价'
        : (eff.isLive ? ('实时参考价（' + liveSrc + (eff.remoteId ? (': ' + eff.remoteId) : '') + '）') : '');
      var tagHidden = (!eff.isCustom && !eff.isLive && !eff.isFallback) ? ' hidden' : '';
      var tiersSub = grp.tiers.length > 1
        ? '<span class="pricing-model-tiers" title="' + escapeHtml('覆盖 ' + grp.tiers.join(' / ')) + '">覆盖 ' + escapeHtml(grp.tiers.join(' / ')) + '</span>'
        : '';

      htmlParts[i] =
        '<tr data-p-fidx="' + i + '"' + (eff.isCustom ? ' class="is-custom"' : '') + '>' +
          '<td><div class="pricing-model-cell">' +
            '<span class="model-dot" style="background:' + escapeHtml(grp.color) + '"></span>' +
            '<div class="pricing-model-info">' +
              '<div class="pricing-model-head">' +
                '<span class="pricing-model-name" title="' + escapeHtml(grp.family) + '">' + escapeHtml(grp.family) + '</span>' +
                '<span class="pricing-tag ' + tagCls + '"' + (tagTitle ? (' title="' + escapeHtml(tagTitle) + '"') : '') + tagHidden + '>' + tagTxt + '</span>' +
                '<button type="button" class="link-btn pricing-row-reset" data-p-reset-fidx="' + i + '" title="恢复该模型参考单价"' + (eff.isCustom ? '' : ' hidden') + '>还原</button>' +
              '</div>' +
              tiersSub +
            '</div>' +
          '</div></td>' +
          '<td class="pricing-num-cell"><input type="number" class="pricing-input" data-p-fidx="' + i + '" data-p-field="input" min="0" step="any" value="' + escapeHtml(formatRateNum(eff.input)) + '" aria-label="' + escapeHtml(grp.family + ' 输入单价') + '" /></td>' +
          '<td class="pricing-num-cell"><input type="number" class="pricing-input" data-p-fidx="' + i + '" data-p-field="cache" min="0" step="any" value="' + escapeHtml(formatRateNum(eff.cache)) + '" aria-label="' + escapeHtml(grp.family + ' 缓存读取单价') + '" /></td>' +
          '<td class="pricing-num-cell"><input type="number" class="pricing-input" data-p-fidx="' + i + '" data-p-field="output" min="0" step="any" value="' + escapeHtml(formatRateNum(eff.output)) + '" aria-label="' + escapeHtml(grp.family + ' 输出单价') + '" /></td>' +
          '<td class="pricing-cost-cell' + (usd > 0 ? '' : ' is-zero') + '">' + escapeHtml(App.fmtMoney(usd, cur)) + '</td>' +
        '</tr>';
    }
    dom.pricingTableBody.innerHTML = htmlParts.join('');
    updatePricingModalFooter(cost);
  }

  function cancelPendingPricingDebounce() {
    if (state.pricingDebounceTimer) {
      clearTimeout(state.pricingDebounceTimer);
      state.pricingDebounceTimer = null;
    }
  }

  function syncDashboardAfterPricing() {
    state.pricingDirty = false;
    syncCurrencyToggleUI();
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
    syncCurrencyToggleUI();
    var cost = state.agg ? App.recomputeAggCost(state.agg) : null;
    if (state.pricingModalOpen) {
      state.pricingDirty = true;
      if (skipModalRebuild) updatePricingModalLiveValues(cost);
      else renderPricingModalTable(cost);
      return;
    }
    syncDashboardAfterPricing();
  }

  function schedulePricingModalUpdate() {
    cancelPendingPricingDebounce();
    state.pricingDirty = true;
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

    var family = grp.family;
    var base = typeof App.getBaseModelPrice === 'function' ? App.getBaseModelPrice(family) : App.getDefaultModelPrice(family);
    var cur = App.getEffectiveModelPrice(family);
    var next = { input: cur.input, cache: cur.cache, output: cur.output };
    next[field] = val;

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
    var field = dom.pricingRateInput.closest('.pricing-rate-field');
    var valid = isFinite(val) && val > 0 && val < 10000;
    if (field) field.classList.toggle('is-invalid', !valid);
    if (!valid) return false;
    state.pricing.rate = val;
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
    syncCurrencyToggleUI();
    updatePricingModalHeaderMeta();
    renderPricingModalTable();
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

  function bindPricingControls() {
    if (dom.costCurrencyGroup) {
      dom.costCurrencyGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-currency]');
        if (btn) setCurrency(btn.getAttribute('data-currency'));
      });
    }
    if (dom.pricingCurrencyGroup) {
      dom.pricingCurrencyGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-currency]');
        if (btn) setCurrency(btn.getAttribute('data-currency'));
      });
    }
    if (dom.openPricingBtn) dom.openPricingBtn.addEventListener('click', openPricingModal);
    if (dom.pricingBackdrop) dom.pricingBackdrop.addEventListener('click', closePricingModal);
    if (dom.pricingCloseBtn) dom.pricingCloseBtn.addEventListener('click', closePricingModal);
    if (dom.pricingDoneBtn) dom.pricingDoneBtn.addEventListener('click', closePricingModal);

    if (dom.pricingResetBtn) {
      dom.pricingResetBtn.addEventListener('click', function () {
        cancelPendingPricingDebounce();
        App.resetPricingToDefault();
        applyPricingChange(false);
        updatePricingModalHeaderMeta();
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

    if (dom.pricingRateInput) {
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

    if (dom.pricingSearchInput) {
      dom.pricingSearchInput.addEventListener('input', function () {
        flushPricingDebounce();
        state.pricingSearch = dom.pricingSearchInput.value || '';
        renderPricingModalTable();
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

    if (dom.pricingTableBody) {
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
        inp.value = App.formatRateNum(eff[field]);
      }, true);
    }
  }

  App.PRICING_DEBOUNCE_MS = PRICING_DEBOUNCE_MS;
  App.syncCurrencyToggleUI = syncCurrencyToggleUI;
  App.buildPricingFamilyGroups = buildPricingFamilyGroups;
  App.sumFamilyCostUsd = sumFamilyCostUsd;
  App.updatePricingModalFooter = updatePricingModalFooter;
  App.updatePricingModalLiveValues = updatePricingModalLiveValues;
  App.renderPricingModalTable = renderPricingModalTable;
  App.syncDashboardAfterPricing = syncDashboardAfterPricing;
  App.flushPricingDebounce = flushPricingDebounce;
  App.applyPricingChange = applyPricingChange;
  App.commitPricingInput = commitPricingInput;
  App.commitPricingRateInput = commitPricingRateInput;
  App.openPricingModal = openPricingModal;
  App.closePricingModal = closePricingModal;
  App.setCurrency = setCurrency;
  App.updatePricingModalHeaderMeta = updatePricingModalHeaderMeta;
  App.bindPricingControls = bindPricingControls;
})(typeof window !== 'undefined' ? window : globalThis);
