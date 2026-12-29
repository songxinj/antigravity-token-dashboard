/* Antigravity Token Dashboard - Pricing Modal Family Grouping & Table DOM Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;
  var cachedGroups = null;
  var cachedGroupsAgg = null;
  var cachedGroupsModels = null;

  var DEFAULT_MODAL_SUBTEXT = '按基础模型家族配置（所有档位共享同一单价）';

  function formatSyncStamp(isoStr) {
    if (!isoStr || typeof isoStr !== 'string') return '';
    var d = new Date(isoStr);
    if (!isFinite(d.getTime())) return isoStr.slice(0, 16).replace('T', ' ');
    var pad = App.pad2;
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' +
      pad(d.getHours()) + ':' + pad(d.getMinutes());
  }

  function updatePricingModalHeaderMeta() {
    var live = state.pricing && state.pricing.live;
    if (dom.pricingModalSub) {
      if (live) {
        var tsLabel = formatSyncStamp(live.syncedAt);
        dom.pricingModalSub.textContent =
          '已同步最新参考价与汇率' +
          (tsLabel ? ('（' + tsLabel + '）') : '');
      } else {
        dom.pricingModalSub.textContent = DEFAULT_MODAL_SUBTEXT;
      }
    }
    if (dom.pricingRateInput && typeof dom.pricingRateInput.closest === 'function') {
      var rateLabel = dom.pricingRateInput.closest('.pricing-rate-field');
      if (rateLabel) {
        rateLabel.title = (live && live.rateSource && live.rate)
          ? ('最近同步汇率（' + live.rateSource + (live.rateDate ? (' · ' + live.rateDate) : '') + '）：1 USD = ' + App.formatRateNum(live.rate) + ' CNY')
          : '默认汇率参考 2026-11-27 人民币汇率中间价 6.7075';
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
      if (typeof App.isHiddenPricingFamily === 'function' && App.isHiddenPricingFamily(fam)) continue;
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
      grp.activeTotal += agg ? (agg.modelTotals[m.idx] || 0) : 0;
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
      return (b.activeTotal - a.activeTotal) || (b.allTotal - a.allTotal) || compareText(a.family, b.family);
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
    if (dom.pricingResetBtn) dom.pricingResetBtn.disabled = !hasNonDefaultPricing();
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
    var cost = precomputedCost || (state.agg ? App.recomputeAggCost(state.agg) : null);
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

  function buildPricingRowHtml(grp, i, eff, usd, cur, liveSrc) {
    var escapeHtml = App.escapeHtml;
    var fmtPrice = App.formatPriceNum || App.formatRateNum;
    var tagCls = eff.isCustom ? 'is-custom' : (eff.isLive ? 'is-live' : 'is-fallback');
    var tagTxt = eff.isCustom ? '已自定义' : (eff.isLive ? '实时' : '默认兜底');
    var tagTitle = eff.isCustom
      ? '手动自定义参考单价'
      : (eff.isLive ? ('实时参考价（' + liveSrc + (eff.remoteId ? (': ' + eff.remoteId) : '') + '）') : '');
    var tagHidden = (!eff.isCustom && !eff.isLive && !eff.isFallback) ? ' hidden' : '';
    var tiersSub = grp.tiers.length > 1
      ? '<span class="pricing-model-tiers" title="' + escapeHtml('覆盖 ' + grp.tiers.join(' / ')) + '">覆盖 ' + escapeHtml(grp.tiers.join(' / ')) + '</span>'
      : '';

    return (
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
        '<td class="pricing-num-cell"><input type="number" class="pricing-input" data-p-fidx="' + i + '" data-p-field="input" min="0" step="any" value="' + escapeHtml(fmtPrice(eff.input)) + '" aria-label="' + escapeHtml(grp.family + ' 输入单价') + '" /></td>' +
        '<td class="pricing-num-cell"><input type="number" class="pricing-input" data-p-fidx="' + i + '" data-p-field="cache" min="0" step="any" value="' + escapeHtml(fmtPrice(eff.cache)) + '" aria-label="' + escapeHtml(grp.family + ' 缓存读取单价') + '" /></td>' +
        '<td class="pricing-num-cell"><input type="number" class="pricing-input" data-p-fidx="' + i + '" data-p-field="output" min="0" step="any" value="' + escapeHtml(fmtPrice(eff.output)) + '" aria-label="' + escapeHtml(grp.family + ' 输出单价') + '" /></td>' +
        '<td class="pricing-cost-cell' + (usd > 0 ? '' : ' is-zero') + '">' + escapeHtml(App.fmtMoney(usd, cur)) + '</td>' +
      '</tr>'
    );
  }

  function renderPricingModalTable(precomputedCost, opts) {
    if (!dom.pricingTableBody || !state.raw) return;
    var agg = state.agg;
    var cur = state.pricing.currency;
    var cost = precomputedCost || (agg ? ((agg.derived && agg.derived.cost) || App.recomputeAggCost(agg)) : null);

    var reuseGroups = Boolean(opts && opts.reuseGroups) && cachedGroups &&
      cachedGroupsAgg === agg && cachedGroupsModels === state.sortedModels;
    var allGroups = reuseGroups ? cachedGroups : buildPricingFamilyGroups();
    if (!reuseGroups) {
      cachedGroups = allGroups;
      cachedGroupsAgg = agg;
      cachedGroupsModels = state.sortedModels;
    }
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
      htmlParts[i] = buildPricingRowHtml(grp, i, eff, sumFamilyCostUsd(grp, cost), cur, liveSrc);
    }
    dom.pricingTableBody.innerHTML = htmlParts.join('');
    updatePricingModalFooter(cost);
  }

  App.updatePricingModalHeaderMeta = updatePricingModalHeaderMeta;
  App.syncCurrencyToggleUI = syncCurrencyToggleUI;
  App.buildPricingFamilyGroups = buildPricingFamilyGroups;
  App.updatePricingModalLiveValues = updatePricingModalLiveValues;
  App.renderPricingModalTable = renderPricingModalTable;
})(typeof window !== 'undefined' ? window : globalThis);
