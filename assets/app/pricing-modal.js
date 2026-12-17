/* Antigravity Token Dashboard - Pricing Configuration Modal, Currency Toggle & Debounced Sync */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  var PRICING_DEBOUNCE_MS = 150;
  var PRICING_SYNC_TIMEOUT_MS = 15000;
  var DEFAULT_MODAL_SUBTEXT =
    '按基础模型家族配置（自动覆盖所有推理档位），默认基于 2026-11-27 官方公开 API 参考价与汇率中间价 6.7075，仅保存在本地浏览器';

  var DIRECT_FX_SOURCES = [
    {
      name: 'ExchangeRate-API',
      url: 'https://open.er-api.com/v6/latest/USD',
      extract: function (data) {
        return {
          rate: data && data.rates && data.rates.CNY,
          date: data && typeof data.time_last_update_utc === 'string' ? data.time_last_update_utc.slice(0, 16) : ''
        };
      }
    },
    {
      name: 'Fawaz Currency API',
      url: 'https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json',
      extract: function (data) {
        return {
          rate: data && data.usd && data.usd.cny,
          date: data && typeof data.date === 'string' ? data.date.slice(0, 10) : ''
        };
      }
    },
    {
      name: 'Frankfurter (ECB)',
      url: 'https://api.frankfurter.dev/v1/latest?base=USD&symbols=CNY',
      extract: function (data) {
        return {
          rate: data && data.rates && data.rates.CNY,
          date: data && typeof data.date === 'string' ? data.date.slice(0, 10) : ''
        };
      }
    }
  ];

  var DIRECT_OPENROUTER_URL = 'https://openrouter.ai/api/v1/models';

  var DEFAULT_DIRECT_FAMILIES = [
    'Gemini 4 Neon',
    'Gemini 4 Hydrogen',
    'Gemini 4 Hydrogen Tiered',
    'Gemini 4 Argon',
    'Gemini 4 Carbon',
    'Orchestrator (Neon)',
    'Orchestrator (Argon)',
    'Gemini 3.8 Flash',
    'Gemini 3.8 Flash (Tiered)',
    'Gemini 3.7 Flash',
    'Gemini 3.1 Pro',
    'Gemini Flash Worker',
    'Gemini Browser Subagent',
    'Gemini Flash (Compaction)',
    'Claude Opus 5.5',
    'Claude Sonnet 5.5',
    'Claude Opus 4.6',
    'Claude Sonnet 4.6',
    'GPT-OSS 120B'
  ];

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
          '，仅保存在本地浏览器';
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
      for (var ti = 0; ti < parsed.tiers.length; ti++) {
        grp.tierSet.add(parsed.tiers[ti]);
      }
      grp.activeTotal += curTot;
      grp.allTotal += m.total;
    }

    var groups = Array.from(map.values());
    for (var g = 0; g < groups.length; g++) {
      var tiers = Array.from(groups[g].tierSet).sort(function (a, b) {
        return (tierOrder[a] || 99) - (tierOrder[b] || 99);
      });
      groups[g].tiers = tiers;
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

  function updatePricingModalFooter(precomputedCost) {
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
    var tagEl = typeof tr.querySelector === 'function' ? tr.querySelector('.pricing-tag') : null;
    if (tagEl) {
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
      var eff = App.getEffectiveModelPrice(grp.family);
      applyTagState(tr, eff);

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
    var list = q
      ? allGroups.filter(function (g) { return g.searchText.indexOf(q) !== -1; })
      : allGroups;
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
      // 仅在“模型汇总”页签可见时重绘模型表；处于“会话排行”时切页签会按需重绘，避免隐藏 Tab 无效排序与 DOM 重建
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
      // 弹窗遮挡主看板期间仅更新弹窗内实时数值，避免重复重建被遮挡的 Donut SVG / 隐藏 Tab / 抽屉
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
    if (deferRender) {
      schedulePricingModalUpdate();
    } else {
      applyPricingChange(true);
    }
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
    if (deferRender) {
      schedulePricingModalUpdate();
    } else {
      applyPricingChange(true);
    }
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
    if (state.pricingDirty) {
      syncDashboardAfterPricing();
    }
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

  function resolveOpenRouterCandidatesClient(familyName) {
    var s = String(familyName || '').trim().toLowerCase();
    if (!s || s.indexOf('context compaction') !== -1 || s.indexOf('未记录模型') !== -1) return [];
    if (s.indexOf('claude') !== -1) {
      var vm = /(\d+(?:\.\d+)?)/.exec(s);
      if (s.indexOf('opus') !== -1) {
        if (s.indexOf('5.5') !== -1) return ['anthropic/claude-opus-5.5'];
        if (vm) return ['anthropic/claude-opus-' + vm[1]];
        return ['anthropic/claude-opus-4.6'];
      }
      if (s.indexOf('sonnet') !== -1) {
        if (s.indexOf('5.5') !== -1) return ['anthropic/claude-sonnet-5.5'];
        if (vm) return ['anthropic/claude-sonnet-' + vm[1]];
        return ['anthropic/claude-sonnet-4.6'];
      }
    }
    if (/\bneon\b/.test(s)) return ['google/gemini-4-neon'];
    if (s.indexOf('hydrogen') !== -1) return ['google/gemini-4-hydrogen'];
    if (/\bargon\b/.test(s)) return ['google/gemini-4-argon'];
    if (/\bcarbon\b/.test(s)) return ['google/gemini-4-carbon'];
    if (s.indexOf('gemini') !== -1 && s.indexOf('3.8') !== -1 && /\bflash\b/.test(s)) return ['google/gemini-3.8-flash'];
    if (s.indexOf('gemini') !== -1 && s.indexOf('3.7') !== -1 && /\bflash\b/.test(s)) return ['google/gemini-3.7-flash'];
    if (s.indexOf('browser subagent') !== -1 || s.indexOf('gemini flash worker') !== -1 || s.indexOf('gemini flash (compaction)') !== -1) {
      return ['google/gemini-3.7-flash', 'google/gemini-3.8-flash'];
    }
    if (s.indexOf('gemini') !== -1 && s.indexOf('3.1') !== -1 && /\bpro\b/.test(s)) {
      return ['google/gemini-3.1-pro', 'google/gemini-3.1-pro-preview'];
    }
    var gm = /gemini[^0-9]*(\d+(?:\.\d+)?)\s*(pro|flash)\b/.exec(s);
    if (gm) {
      return ['google/gemini-' + gm[1] + '-' + gm[2], 'google/gemini-' + gm[1] + '-' + gm[2] + '-preview'];
    }
    if (/gpt-?oss.*120b/.test(s)) return ['openai/gpt-oss-120b'];
    return [];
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
    var idx = 0;
    var errs = [];
    function next() {
      if (idx >= DIRECT_FX_SOURCES.length) {
        return Promise.reject(new Error('汇率源不可达 (' + errs.join('; ') + ')'));
      }
      var src = DIRECT_FX_SOURCES[idx++];
      return fetchJsonWithTimeout(src.url, { method: 'GET' }, 6000).then(function (res) {
        if (!res.ok || !res.data) throw new Error('HTTP ' + res.status);
        var info = src.extract(res.data);
        var rate = Number(info.rate);
        if (!isFinite(rate) || rate <= 0 || rate >= 10000) {
          throw new Error('汇率数据无效');
        }
        return {
          rate: Number(rate.toFixed(4)),
          source: src.name,
          date: info.date || ''
        };
      }).catch(function (err) {
        errs.push(src.name + ': ' + (err && err.message ? err.message : '失败'));
        return next();
      });
    }
    return next();
  }

  function fetchDirectOpenRouterClient(families) {
    return fetchJsonWithTimeout(DIRECT_OPENROUTER_URL, { method: 'GET' }, 10000).then(function (res) {
      if (!res.ok || !res.data || !Array.isArray(res.data.data)) {
        throw new Error('OpenRouter 响应异常');
      }
      var catalog = Object.create(null);
      for (var i = 0; i < res.data.data.length; i++) {
        var item = res.data.data[i];
        if (!item || typeof item !== 'object' || !item.id || !item.pricing) continue;
        var inp = Number(item.pricing.prompt) * 1e6;
        var out = Number(item.pricing.completion) * 1e6;
        if (!isFinite(inp) || inp < 0 || inp >= 100000 || !isFinite(out) || out < 0 || out >= 100000) continue;
        var cchRaw = item.pricing.input_cache_read;
        var cch = (cchRaw !== undefined && cchRaw !== null) ? Number(cchRaw) * 1e6 : inp * 0.1;
        if (!isFinite(cch) || cch < 0 || cch >= 100000) cch = inp * 0.1;
        catalog[item.id] = {
          input: Number(inp.toFixed(6)),
          cache: Number(cch.toFixed(6)),
          output: Number(out.toFixed(6)),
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
    if (txtEl) {
      txtEl.textContent = state.pricingSyncing ? '同步中…' : '同步最新价格';
    }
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
    if (state.raw && Array.isArray(state.sortedModels) && state.sortedModels.length > 0) {
      var groups = buildPricingFamilyGroups();
      for (var i = 0; i < groups.length; i++) {
        if (!set.has(groups[i].family)) {
          set.add(groups[i].family);
          out.push(groups[i].family);
        }
      }
    }
    for (var j = 0; j < DEFAULT_DIRECT_FAMILIES.length; j++) {
      var defFam = DEFAULT_DIRECT_FAMILIES[j];
      if (!set.has(defFam)) {
        set.add(defFam);
        out.push(defFam);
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
      if (res.data && res.data.ok) {
        return res.data;
      }
      if (res.status === 404 || res.status === 405) {
        return syncDirectClient(families);
      }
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
    flushPricingDebounce();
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
      applyPricingChange(false);
      updatePricingModalHeaderMeta();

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
        var msg = (err && err.message) ? err.message : '实时价格同步失败，请检查网络连接';
        App.showToast(msg, true);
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

  function bindPricingControls() {
    if (dom.costCurrencyGroup) {
      dom.costCurrencyGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-currency]');
        if (!btn) return;
        setCurrency(btn.getAttribute('data-currency'));
      });
    }
    if (dom.pricingCurrencyGroup) {
      dom.pricingCurrencyGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-currency]');
        if (!btn) return;
        setCurrency(btn.getAttribute('data-currency'));
      });
    }
    if (dom.openPricingBtn) {
      dom.openPricingBtn.addEventListener('click', openPricingModal);
    }
    if (dom.pricingBackdrop) dom.pricingBackdrop.addEventListener('click', closePricingModal);
    if (dom.pricingCloseBtn) dom.pricingCloseBtn.addEventListener('click', closePricingModal);
    if (dom.pricingDoneBtn) dom.pricingDoneBtn.addEventListener('click', closePricingModal);

    if (dom.pricingRateInput) {
      dom.pricingRateInput.addEventListener('input', function () {
        commitPricingRateInput(true);
      });
      dom.pricingRateInput.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') {
          e.preventDefault();
          if (commitPricingRateInput(false)) {
            closePricingModal();
            App.showToast('单价设置已保存');
          } else {
            App.showToast('请输入大于 0 的有效汇率', true);
          }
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
        if (e.key === 'Enter') {
          e.preventDefault();
        }
      });
    }

    if (dom.pricingSyncBtn) {
      dom.pricingSyncBtn.addEventListener('click', function () {
        syncLatestPricing();
      });
    }

    if (dom.pricingTableBody) {
      dom.pricingTableBody.addEventListener('input', function (e) {
        var inp = e.target.closest('.pricing-input[data-p-fidx]');
        if (!inp) return;
        commitPricingInput(inp, true);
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
  App.syncLatestPricing = syncLatestPricing;
  App.maybeInitLivePricing = maybeInitLivePricing;
  App.bindPricingControls = bindPricingControls;
})(typeof window !== 'undefined' ? window : globalThis);
