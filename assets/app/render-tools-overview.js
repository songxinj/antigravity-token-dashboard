/* Antigravity Token Dashboard - Tools Section Overview, Category Grid & Interactions */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var activeCatCard = null;

  function esc(v) {
    return App.escapeHtml(String(v));
  }

  function categoryColor(catKey) {
    var defs = App.TOOL_CATEGORY_DEFS || [];
    var isLight = typeof App.getTheme === 'function' && App.getTheme() === 'light';
    for (var i = 0; i < defs.length; i++) {
      if (defs[i].key === catKey) return isLight ? defs[i].lightColor : defs[i].darkColor;
    }
    return isLight ? '#71717a' : '#8f96a6';
  }

  function formatMetricValue(item, metric) {
    if (metric === 'tokens') return App.fmtCompact(item.totalTokens);
    if (metric === 'dur') return App.fmtToolDuration(item.totalDurSec);
    return App.fmtCompact(item.calls) + ' 次';
  }

  function renderSummaryStats(agg, tools, metric) {
    var dom = App.dom;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var dualParts = App.dualParts;
    var dur = App.fmtToolDuration;

    if (dom.toolsMetricButtons) {
      for (var i = 0; i < dom.toolsMetricButtons.length; i++) {
        var btn = dom.toolsMetricButtons[i];
        var on = btn.getAttribute('data-tools-metric') === metric;
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      }
    }
    if (dom.toolsBadge) {
      dom.toolsBadge.textContent = fmtFull(tools.activeTools) + ' 种工具 · ' + fmtCompact(tools.totalCalls) + ' 次调用';
      dom.toolsBadge.title = '当前筛选范围内共调用 ' + fmtFull(tools.activeTools) + ' 种工具，累计 ' + fmtFull(tools.totalCalls) + ' 次';
    }

    var callsDual = dualParts(tools.totalCalls);
    var tokDual = dualParts(tools.totalTokens);
    var tokPct = agg.totalTokens > 0 ? ((tools.totalTokens / agg.totalTokens) * 100).toFixed(1) + '%' : '0.0%';
    var srText = tools.successRate !== null ? tools.successRate.toFixed(1) + '%' : '—';
    var avgPerConv = tools.activeConvs > 0 ? (tools.totalCalls / tools.activeConvs).toFixed(1) : '0';

    if (dom.toolsValCalls) dom.toolsValCalls.textContent = callsDual.compact;
    if (dom.toolsSubCalls) {
      dom.toolsSubCalls.textContent = tools.totalCalls > 0 ? ((callsDual.same ? '' : (callsDual.full + ' 次 · ')) + '均每会话 ' + avgPerConv + ' 次') : '当前筛选范围无工具调用';
    }
    if (dom.toolsValSuccess) {
      dom.toolsValSuccess.textContent = srText;
      dom.toolsValSuccess.className = 'speed-stat-v tabular-nums tools-rate-val ' + App.toolSuccessRateClass(tools.successRate);
    }
    if (dom.toolsSubSuccess) {
      dom.toolsSubSuccess.textContent = tools.totalCalls > 0
        ? ('成功 ' + fmtFull(tools.okCalls) + ' · 失败 ' + fmtFull(tools.errorCalls) + (tools.cancelledCalls > 0 ? (' · 取消 ' + fmtFull(tools.cancelledCalls)) : ''))
        : '—';
    }
    if (dom.toolsValDur) dom.toolsValDur.textContent = tools.totalCalls > 0 ? dur(tools.totalDurSec) : '—';
    if (dom.toolsSubDur) dom.toolsSubDur.textContent = tools.avgDurSec !== null ? ('平均每次 ' + dur(tools.avgDurSec)) : '—';
    if (dom.toolsValTokens) dom.toolsValTokens.textContent = tokDual.compact;
    if (dom.toolsSubTokens) {
      dom.toolsSubTokens.textContent = tools.totalTokens > 0 ? ((tokDual.same ? '' : (tokDual.full + ' · ')) + '占总 Token ' + tokPct) : '按触发轮次均摊归因';
    }
  }

  function syncCategoryMixHeader(dom, cats, activeCat, metric) {
    var labels = App.TOOLS_METRIC_LABELS || { calls: '调用次数', tokens: 'Token 用量', dur: '累计耗时' };
    if (dom.toolsMixSub) {
      if (!cats.length) {
        dom.toolsMixSub.textContent = '当前筛选范围无工具调用';
      } else if (activeCat) {
        dom.toolsMixSub.textContent = '已筛选「' + App.getToolCategoryLabel(activeCat) + '」· 再次点击或点右侧恢复全部';
      } else {
        var mLabel = labels[metric];
        var prefix = /^[A-Za-z]/.test(mLabel) ? '按 ' : '按';
        dom.toolsMixSub.textContent = prefix + mLabel + '占比（共 ' + App.fmtFull(cats.length) + ' 类）· 点击分类筛选下方排行';
      }
    }
    if (dom.toolsCatClearBtn) dom.toolsCatClearBtn.hidden = !activeCat;
  }

  function renderCategoryGrid(cats, metric) {
    var dom = App.dom;
    var activeCat = App.state.toolsCategory;
    activeCatCard = null;
    if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();

    syncCategoryMixHeader(dom, cats, activeCat, metric);
    if (!dom.toolsCatGrid) return;
    if (!cats.length) {
      dom.toolsCatGrid.classList.remove('has-active');
      dom.toolsCatGrid.removeAttribute('data-cols');
      dom.toolsCatGrid.innerHTML = '';
      return;
    }

    var cols = cats.length <= 5 ? cats.length : (cats.length <= 6 ? 3 : 4);
    dom.toolsCatGrid.setAttribute('data-cols', String(cols));
    dom.toolsCatGrid.classList.toggle('has-active', Boolean(activeCat));

    var html = '';
    for (var i = 0; i < cats.length; i++) {
      var cat = cats[i];
      var share = App.getToolMetricShare(cat, metric);
      var color = categoryColor(cat.key);
      var isAct = activeCat === cat.key;
      var barW = share > 0 ? Math.min(100, Math.max(1.5, share)) : 0;
      var iconHtml = typeof App.getToolCategoryIconSvg === 'function'
        ? App.getToolCategoryIconSvg(cat.key, 'tools-cat-icon')
        : '';
      html +=
        '<button type="button" class="tools-cat-card' + (isAct ? ' is-active' : '') + '" ' +
          'data-cat-key="' + esc(cat.key) + '" aria-pressed="' + isAct + '" style="--c:' + esc(color) + '">' +
          '<div class="tools-cat-top">' +
            '<span class="tools-cat-label">' +
              iconHtml +
              '<span class="tools-cat-name">' + esc(cat.name) + '</span>' +
            '</span>' +
            '<span class="tools-cat-pct tabular-nums">' + share.toFixed(1) + '%</span>' +
          '</div>' +
          '<div class="tools-cat-meta tabular-nums">' +
            '<span>' + esc(formatMetricValue(cat, metric)) + '</span>' +
            '<span>' + App.fmtFull(cat.toolCount || 0) + ' 种工具</span>' +
          '</div>' +
          '<span class="tools-cat-bar" aria-hidden="true"><span style="width:' + barW.toFixed(2) + '%"></span></span>' +
        '</button>';
    }
    dom.toolsCatGrid.innerHTML = html;
  }

  function setToolsEmptyMode(isEmpty) {
    var dom = App.dom;
    if (dom.toolsSection && dom.toolsSection.classList) {
      dom.toolsSection.classList.toggle('is-empty', isEmpty);
    }
    if (dom.toolsMetricSwitch) dom.toolsMetricSwitch.hidden = isEmpty;
    if (dom.toolsStats) dom.toolsStats.hidden = isEmpty;
    if (dom.toolsPanel) dom.toolsPanel.hidden = isEmpty;
    if (dom.toolsEmpty) dom.toolsEmpty.hidden = !isEmpty;
  }

  function renderToolsEmptyState(agg) {
    var dom = App.dom;
    if (dom.toolsBadge) {
      dom.toolsBadge.textContent = '暂无调用';
      dom.toolsBadge.title = '当前筛选范围内暂无工具调用记录';
    }
    var reqCount = Number(agg && agg.reqCount) || 0;
    if (dom.toolsEmptyTitle) {
      dom.toolsEmptyTitle.textContent = reqCount > 0 ? '当前对话未触发工具调用' : '当前筛选范围内暂无工具调用';
    }
    if (dom.toolsEmptyDesc) {
      dom.toolsEmptyDesc.textContent = reqCount > 0
        ? ('当前范围命中 ' + App.fmtFull(reqCount) + ' 次对话请求，均未触发工具执行；后续触发后将自动统计分类占比、成功率与耗时。')
        : '所选时间、模型或工作区下暂无工具执行记录，可调整筛选范围或在触发调用后查看分析。';
    }
    var showAllTime = typeof App.hasNarrowDateFilter === 'function'
      ? App.hasNarrowDateFilter()
      : Boolean(App.state && App.state.preset && App.state.preset !== 'all');
    var showResetScope = typeof App.hasNarrowScopeFilter === 'function' && App.hasNarrowScopeFilter();
    var hasActions = showAllTime || showResetScope;
    if (dom.toolsEmptyAllTimeBtn) dom.toolsEmptyAllTimeBtn.hidden = !showAllTime;
    if (dom.toolsEmptyResetScopeBtn) dom.toolsEmptyResetScopeBtn.hidden = !showResetScope;
    if (dom.toolsEmptyActions) dom.toolsEmptyActions.hidden = !hasActions;
    if (dom.toolsEmptyDims) dom.toolsEmptyDims.hidden = hasActions;
  }

  function renderToolsSection(agg) {
    var dom = App.dom;
    var state = App.state;
    if (!dom.toolsSection || !agg) return;

    var tools = agg.tools || App.createEmptyToolsSummary();
    var isEmpty = !(tools.totalCalls > 0) || !Array.isArray(tools.items) || !tools.items.length;
    setToolsEmptyMode(isEmpty);
    if (isEmpty) {
      state.toolsCategory = null;
      state.toolsOpenKey = null;
      state.toolsShowAll = false;
      state.toolsCategoryMap = Object.create(null);
      activeCatCard = null;
      if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
      if (dom.toolsCatGrid) {
        dom.toolsCatGrid.classList.remove('has-active');
        dom.toolsCatGrid.removeAttribute('data-cols');
        dom.toolsCatGrid.innerHTML = '';
      }
      if (dom.toolsBoard) dom.toolsBoard.innerHTML = '';
      if (dom.toolsBoardFoot) dom.toolsBoardFoot.hidden = true;
      renderToolsEmptyState(agg);
      return;
    }

    var metric = (state.toolsMetricMode === 'tokens' || state.toolsMetricMode === 'dur') ? state.toolsMetricMode : 'calls';
    var cats = App.sortToolItemsByMetric(App.groupToolItems(tools, 'category'), metric);

    if (state.toolsCategory && !cats.some(function (c) { return c.key === state.toolsCategory; })) {
      state.toolsCategory = null;
    }
    state.toolsCategoryMap = Object.create(null);
    for (var i = 0; i < cats.length; i++) state.toolsCategoryMap[cats[i].key] = cats[i];

    renderSummaryStats(agg, tools, metric);
    renderCategoryGrid(cats, metric);
    if (typeof App.renderToolsBoard === 'function') App.renderToolsBoard(tools, metric);
  }

  function setToolsMetric(mode) {
    if (mode !== 'calls' && mode !== 'tokens' && mode !== 'dur') return;
    if (!App.state.agg || App.state.toolsMetricMode === mode) return;
    App.state.toolsMetricMode = mode;
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    renderToolsSection(App.state.agg);
  }

  function toggleToolsCategory(catKey) {
    var state = App.state;
    if (!state.agg) return;
    state.toolsCategory = (!catKey || state.toolsCategory === catKey) ? null : catKey;
    state.toolsShowAll = false;
    if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
    renderToolsSection(state.agg);
  }

  function showCategoryTooltip(evt, targetEl, catKey) {
    if (!window.Charts || !window.Charts.tooltip) return;
    var cat = App.state.toolsCategoryMap && App.state.toolsCategoryMap[catKey];
    if (!cat) return;
    var color = categoryColor(catKey);
    var srText = cat.successRate !== null ? cat.successRate.toFixed(1) + '%' : '—';
    window.Charts.tooltip.show(evt, targetEl, function (tip, tokens, h) {
      h.title(tip, cat.name, App.fmtFull(cat.toolCount || 0) + ' 种工具 · 成功率 ' + srText, tokens.muted);
      h.row(tip, '调用次数', App.fmtFull(cat.calls) + ' 次 (' + cat.callShare.toFixed(1) + '%)', color);
      h.row(tip, 'Token 用量', App.fmtCompact(cat.totalTokens) + ' (' + cat.tokenShare.toFixed(1) + '%)');
      h.row(tip, '累计耗时', App.fmtToolDuration(cat.totalDurSec) + ' (' + cat.durShare.toFixed(1) + '%)');
    }, function () {
      activeCatCard = null;
    });
  }

  function findToolItemByKey(tools, key) {
    var items = tools && Array.isArray(tools.items) ? tools.items : [];
    for (var i = 0; i < items.length; i++) {
      if (items[i].key === key) return items[i];
    }
    return null;
  }

  function toggleBoardRow(rowEl) {
    if (!rowEl || !App.state.agg) return;
    var key = rowEl.getAttribute('data-tool-key');
    if (!key) return;
    var nextOpen = App.state.toolsOpenKey !== key;
    App.state.toolsOpenKey = nextOpen ? key : null;
    var tools = App.state.agg.tools || App.createEmptyToolsSummary();
    if (typeof App.toggleToolsBoardDetail === 'function' && App.dom.toolsBoard) {
      var item = nextOpen ? findToolItemByKey(tools, key) : null;
      if (App.toggleToolsBoardDetail(App.dom.toolsBoard, rowEl, item, nextOpen)) return;
    }
    var metric = (App.state.toolsMetricMode === 'tokens' || App.state.toolsMetricMode === 'dur') ? App.state.toolsMetricMode : 'calls';
    App.renderToolsBoard(tools, metric);
    if (!App.dom.toolsBoard) return;
    var rows = App.dom.toolsBoard.querySelectorAll('.tools-tr[data-tool-key]');
    for (var r = 0; r < rows.length; r++) {
      if (rows[r].getAttribute('data-tool-key') === key) {
        rows[r].focus({ preventScroll: true });
        break;
      }
    }
  }

  function closestMatch(node, selector) {
    return (node && typeof node.closest === 'function') ? node.closest(selector) : null;
  }

  function bindCategoryGridEvents(gridEl) {
    gridEl.addEventListener('click', function (e) {
      var card = closestMatch(e.target, '.tools-cat-card[data-cat-key]');
      if (card) toggleToolsCategory(card.getAttribute('data-cat-key'));
    });
    gridEl.addEventListener('pointerover', function (e) {
      var card = closestMatch(e.target, '.tools-cat-card[data-cat-key]');
      if (!card || card === activeCatCard) return;
      activeCatCard = card;
      showCategoryTooltip(e, card, card.getAttribute('data-cat-key'));
    });
    gridEl.addEventListener('pointerout', function (e) {
      if (!activeCatCard) return;
      var nextCard = closestMatch(e.relatedTarget, '.tools-cat-card[data-cat-key]');
      if (nextCard !== activeCatCard) {
        activeCatCard = null;
        if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
      }
    });
    gridEl.addEventListener('pointermove', function (e) {
      var card = closestMatch(e.target, '.tools-cat-card[data-cat-key]');
      if (!card) {
        if (activeCatCard) {
          activeCatCard = null;
          if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
        }
        return;
      }
      if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.move(e.clientX, e.clientY);
    });
    gridEl.addEventListener('pointerleave', function () {
      activeCatCard = null;
      if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
    });
  }

  function bindToolsInteractions() {
    var dom = App.dom;
    if (dom.toolsSection && dom.toolsSection.dataset.toolsBound === '1') return;
    if (dom.toolsSection) dom.toolsSection.dataset.toolsBound = '1';

    if (dom.toolsCatClearBtn) {
      dom.toolsCatClearBtn.addEventListener('click', function () { toggleToolsCategory(null); });
    }
    if (dom.toolsCatGrid) bindCategoryGridEvents(dom.toolsCatGrid);

    if (dom.toolsBoard) {
      dom.toolsBoard.addEventListener('click', function (e) {
        var sortBtn = closestMatch(e.target, '.tools-sort[data-tools-metric]');
        if (sortBtn) {
          setToolsMetric(sortBtn.getAttribute('data-tools-metric'));
          return;
        }
        var row = closestMatch(e.target, '.tools-tr[data-tool-key]');
        if (row) toggleBoardRow(row);
      });
      dom.toolsBoard.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        var row = closestMatch(e.target, '.tools-tr[data-tool-key]');
        if (!row) return;
        e.preventDefault();
        toggleBoardRow(row);
      });
    }

    if (dom.toolsMoreBtn) {
      dom.toolsMoreBtn.addEventListener('click', function () {
        if (!App.state.agg) return;
        App.state.toolsShowAll = !App.state.toolsShowAll;
        var tools = App.state.agg.tools || App.createEmptyToolsSummary();
        var metric = (App.state.toolsMetricMode === 'tokens' || App.state.toolsMetricMode === 'dur') ? App.state.toolsMetricMode : 'calls';
        App.renderToolsBoard(tools, metric);
      });
    }

    if (dom.toolsOpenTableBtn) {
      dom.toolsOpenTableBtn.addEventListener('click', function () {
        if (typeof App.switchTableTab === 'function') App.switchTableTab('tool');
        var target = document.getElementById('tableSection');
        if (target && typeof target.scrollIntoView === 'function') {
          target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      });
    }

    if (dom.toolsEmptyAllTimeBtn) {
      dom.toolsEmptyAllTimeBtn.addEventListener('click', function () {
        if (typeof App.applyDatePreset === 'function') App.applyDatePreset('all');
      });
    }

    if (dom.toolsEmptyResetScopeBtn) {
      dom.toolsEmptyResetScopeBtn.addEventListener('click', function () {
        if (typeof App.resetScopeFilters === 'function') App.resetScopeFilters();
      });
    }
  }

  App.renderToolsSection = renderToolsSection;
  App.setToolsMetric = setToolsMetric;
  App.bindToolsInteractions = bindToolsInteractions;
})(typeof window !== 'undefined' ? window : globalThis);
