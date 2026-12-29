/* Antigravity Token Dashboard - Unified Detail Drawer DOM Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function clearDrawerSubNote(subSection) {
    if (!subSection) return;
    var noteEl = subSection.querySelector('.drawer-note');
    if (noteEl && noteEl.parentNode) noteEl.parentNode.removeChild(noteEl);
  }

  function renderDrawerLoadingSkeleton(dom, state, vm) {
    dom.drawerMetaGrid.innerHTML = '';
    dom.drawerStatsGrid.innerHTML = vm.loadingError
      ? '<div class="drawer-empty" style="grid-column:1/-1">' + App.escapeHtml(vm.loadingError) + '</div>'
      : '<div class="drawer-loading-state" style="grid-column:1/-1">正在加载会话详情…</div>';
    if (dom.drawerCostBar) { dom.drawerCostBar.hidden = true; dom.drawerCostBar.innerHTML = ''; }
    if (dom.drawerCtxGrid) { dom.drawerCtxGrid.hidden = true; dom.drawerCtxGrid.innerHTML = ''; }
    dom.drawerSplitSection.hidden = true;
    dom.drawerSubSection.hidden = true;
    dom.drawerSplit.innerHTML = '';
    dom.drawerSubList.innerHTML = '';
    clearDrawerSubNote(dom.drawerSubSection);
    dom.drawerModelSub.textContent = '';
    dom.drawerModelBreakdown.innerHTML = '';
    if (dom.drawerToolSection) dom.drawerToolSection.hidden = true;
    if (dom.drawerToolSummary) { dom.drawerToolSummary.hidden = true; dom.drawerToolSummary.innerHTML = ''; }
    if (dom.drawerToolBreakdown) dom.drawerToolBreakdown.innerHTML = '';
    dom.drawerRequestChart.innerHTML = '';
    dom.drawerSpeedChart.innerHTML = '';
    dom.drawerChartCount.textContent = '';
    dom.drawerSpeedCount.textContent = '';
    if (dom.drawerTtftChart) dom.drawerTtftChart.innerHTML = '';
    if (dom.drawerTtftCount) dom.drawerTtftCount.textContent = '';
    state.drawerItems = null;
    state.drawerTools = null;
    state.drawerHasSubs = false;
  }

  function renderDrawerCostBar(dom, state, cost) {
    if (!dom.drawerCostBar) return;
    if (!cost) {
      dom.drawerCostBar.hidden = true;
      dom.drawerCostBar.innerHTML = '';
      return;
    }
    var escapeHtml = App.escapeHtml;
    var fmtMoney = App.fmtMoney;
    var cur = state.pricing.currency;
    var alt = cur === 'CNY' ? 'USD' : 'CNY';
    var cMain = fmtMoney(cost.total, cur);
    var cAlt = fmtMoney(cost.total, alt);
    var cSaved = fmtMoney(cost.saved, cur);
    var cBreak = '输入 ' + fmtMoney(cost.input, cur) + ' · 缓存 ' + fmtMoney(cost.cache, cur) + ' · 输出 ' + fmtMoney(cost.output, cur);
    dom.drawerCostBar.title = '按当前参考单价估算：' + cMain + '（≈ ' + cAlt + '）；' + cBreak +
      (cost.saved > 0 ? ('；缓存已省 ' + cSaved + '（省 ' + cost.savePct.toFixed(1) + '%）') : '');
    dom.drawerCostBar.innerHTML =
      '<div class="drawer-cost-left">' +
        '<span class="drawer-cost-k">' + (cost.hasSubs ? '预估费用（含子代理）' : '预估费用') + '</span>' +
        '<span class="drawer-cost-v">' + escapeHtml(cMain) + '</span>' +
        '<span class="drawer-cost-alt">≈ ' + escapeHtml(cAlt) + '</span>' +
      '</div>' +
      '<div class="drawer-cost-right">' +
        (cost.saved > 0 ? '<span class="drawer-cost-saved">缓存已省 ' + escapeHtml(cSaved) + ' · ' + cost.savePct.toFixed(1) + '%</span>' : '') +
        '<span>' + escapeHtml(cBreak) + '</span>' +
      '</div>';
    dom.drawerCostBar.hidden = false;
  }

  function renderDrawerSplitAndSubSection(dom, vm, sem) {
    if (!vm.split || !vm.subagents) {
      dom.drawerSplitSection.hidden = true;
      dom.drawerSubSection.hidden = true;
      dom.drawerSplit.innerHTML = '';
      dom.drawerSubList.innerHTML = '';
      clearDrawerSubNote(dom.drawerSubSection);
      return;
    }
    var escapeHtml = App.escapeHtml;
    var fmtFull = App.fmtFull;
    var dualHtml = App.dualHtml;
    var sp = vm.split;
    var spTot = sp.mainTotal + sp.subTotal;
    var mainPct = spTot > 0 ? (sp.mainTotal / spTot) * 100 : 0;
    var subPct = spTot > 0 ? 100 - mainPct : 0;

    dom.drawerSplitSection.hidden = false;
    dom.drawerSplitSub.textContent = '子代理占 ' + subPct.toFixed(1) + '%';
    dom.drawerSplit.innerHTML =
      '<div class="split-bar" role="img" aria-label="' + escapeHtml('主会话 ' + mainPct.toFixed(1) + '%，子代理 ' + subPct.toFixed(1) + '%') + '">' +
        '<span class="split-main" style="width:' + mainPct.toFixed(2) + '%"></span>' +
        '<span class="split-sub" style="width:' + subPct.toFixed(2) + '%"></span>' +
      '</div>' +
      '<div class="split-legend">' +
        '<div class="split-item"><div><div class="split-item-k"><i style="background:' + sem.accent + '"></i>主会话</div>' +
          '<div class="split-item-meta">' + fmtFull(sp.mainRequests) + ' 次请求 · ' + mainPct.toFixed(1) + '%</div></div>' + dualHtml(sp.mainTotal) + '</div>' +
        '<div class="split-item"><div><div class="split-item-k"><i style="background:' + sem.convs + '"></i>子代理（' + fmtFull(sp.totalDesc) + ' 个）</div>' +
          '<div class="split-item-meta">' + fmtFull(sp.subRequests) + ' 次请求 · ' + subPct.toFixed(1) + '%</div></div>' + dualHtml(sp.subTotal) + '</div>' +
      '</div>';

    var subList = vm.subagents.items;
    var subHtml = App.renderDrawerSubagentRowsHtml(subList);
    dom.drawerSubSection.hidden = false;
    dom.drawerSubCount.textContent = subList.length + ' / ' + vm.subagents.totalDesc + ' 个有记录 · 点击查看';
    dom.drawerSubList.innerHTML = subHtml || '<div class="drawer-empty">当前筛选范围内子代理均无记录</div>';
    dom.drawerSubList.hidden = false;

    var noteEl = dom.drawerSubSection.querySelector('.drawer-note');
    if (vm.subagents.inactiveCount > 0 && subList.length > 0) {
      if (!noteEl) {
        noteEl = document.createElement('div');
        noteEl.className = 'drawer-note';
        dom.drawerSubSection.appendChild(noteEl);
      }
      noteEl.textContent = '另有 ' + vm.subagents.inactiveCount + ' 个子代理在当前筛选范围内无记录';
    } else if (noteEl && noteEl.parentNode) {
      noteEl.parentNode.removeChild(noteEl);
    }
  }

  function renderDrawerHeaderAndBadges(dom, vm) {
    var escapeHtml = App.escapeHtml;
    if (vm.backBtn.hidden) {
      dom.drawerBackBtn.hidden = true;
    } else {
      dom.drawerBackBtn.hidden = false;
      dom.drawerBackText.textContent = vm.backBtn.text;
      dom.drawerBackBtn.title = vm.backBtn.title;
    }
    var badgeHtml = '';
    for (var bi = 0; bi < vm.badges.length; bi++) {
      var b = vm.badges[bi];
      badgeHtml += '<span class="' + escapeHtml(b.cls) + '"' + (b.title ? ' title="' + escapeHtml(b.title) + '"' : '') + '>' + escapeHtml(b.text) + '</span>';
    }
    dom.drawerBadges.innerHTML = badgeHtml;
    dom.drawerTitle.textContent = vm.title;
    dom.drawerConvId.textContent = vm.convId;
    dom.drawerCopyIdBtn.textContent = '复制 ID';
  }

  var DRAWER_ICONS = {
    token: '<svg class="drawer-kpi-icon is-accent" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10"/></svg>',
    req: '<svg class="drawer-kpi-icon" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7h17l-4-4M21 17H4l4 4"/></svg>',
    cache: '<svg class="drawer-kpi-icon" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3M20 6v5M4 12c0 1.7 3.6 3 8 3m3 2 2 2 5-5"/></svg>',
    speed: '<svg class="drawer-kpi-icon" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.6 18a9 9 0 1 1 16.8 0H3.6ZM12 14l4.8-5.6"/><circle cx="12" cy="14" r="1.4"/></svg>',
    ttft: '<svg class="drawer-kpi-icon" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="13.5" r="7.5"/><path d="M10 2.5h4M12 2.5V6m5.6 2.6 1.8-1.8M12 10v3.8l2.8 1.5"/></svg>'
  };

  function buildTokenPartCell(label, toneCls, amount, total) {
    var escapeHtml = App.escapeHtml;
    var p = App.dualParts(amount);
    var share = App.pctStr(amount, total);
    var tip = label + ' ' + p.full + ' Token（占 ' + share + '）';
    return '<div class="drawer-tb-cell" title="' + escapeHtml(tip) + '">' +
      '<div class="drawer-tb-head"><i class="drawer-tb-dot ' + toneCls + '" aria-hidden="true"></i><span>' + escapeHtml(label) + '</span><span class="drawer-tb-pct tabular-nums">' + share + '</span></div>' +
      '<div class="drawer-tb-val tabular-nums">' + escapeHtml(p.compact) + '</div>' +
      (p.same ? '' : '<div class="drawer-tb-exact tabular-nums">' + escapeHtml(p.full) + '</div>') +
    '</div>';
  }

  function buildQuadMetricCard(iconSvg, label, valueText, subText, titleText) {
    var escapeHtml = App.escapeHtml;
    return '<div class="drawer-kpi-card" title="' + escapeHtml(titleText || (valueText + (subText ? ' · ' + subText : ''))) + '">' +
      '<div class="drawer-kpi-head">' + iconSvg + '<span class="drawer-kpi-k">' + escapeHtml(label) + '</span></div>' +
      '<div class="drawer-kpi-v tabular-nums">' + escapeHtml(valueText) + '</div>' +
      '<div class="drawer-kpi-sub tabular-nums">' + escapeHtml(subText) + '</div>' +
    '</div>';
  }

  function buildDrawerTokenHeroHtml(st) {
    var escapeHtml = App.escapeHtml;
    var totDual = App.dualParts(st.total);
    var totShare = App.pctStr(st.total, st.aggTotal);
    var inPct = st.total > 0 ? (st.input / st.total) * 100 : 0;
    var cachePct = st.total > 0 ? (st.cacheRead / st.total) * 100 : 0;
    var outPct = st.total > 0 ? (st.output / st.total) * 100 : 0;
    var trackHtml = st.total > 0
      ? '<div class="drawer-token-track" aria-hidden="true">' +
          (inPct > 0 ? '<i class="seg-in" style="width:' + inPct.toFixed(2) + '%"></i>' : '') +
          (cachePct > 0 ? '<i class="seg-cache" style="width:' + cachePct.toFixed(2) + '%"></i>' : '') +
          (outPct > 0 ? '<i class="seg-out" style="width:' + outPct.toFixed(2) + '%"></i>' : '') +
        '</div>'
      : '<div class="drawer-token-track is-empty" aria-hidden="true"></div>';
    return '<div class="drawer-token-hero" title="' + escapeHtml('总 Token ' + totDual.full + ' · 占当前筛选总量 ' + totShare) + '">' +
      '<div class="drawer-token-head">' +
        '<span class="drawer-token-title">' + DRAWER_ICONS.token + '<span>' + (st.hasSubs ? '总 Token（含子代理）' : '总 Token') + '</span></span>' +
        '<span class="drawer-token-share tabular-nums">占筛选总量 ' + totShare + '</span>' +
      '</div>' +
      '<div class="drawer-token-val-row">' +
        '<span class="drawer-token-val tabular-nums">' + escapeHtml(totDual.compact) + '</span>' +
        (totDual.same ? '' : '<span class="drawer-token-exact tabular-nums">' + escapeHtml(totDual.full) + '</span>') +
      '</div>' +
      trackHtml +
      '<div class="drawer-token-breakdown">' +
        buildTokenPartCell('输入', 'is-in', st.input, st.total) +
        buildTokenPartCell('缓存读取', 'is-cache', st.cacheRead, st.total) +
        buildTokenPartCell('输出', 'is-out', st.output, st.total) +
      '</div>' +
    '</div>';
  }

  function buildDrawerTtftSummary(st, fmtTtft, fmtFull) {
    var ttftMain = (st.p50Ttft !== null && st.p50Ttft > 0) ? st.p50Ttft : ((st.avgTtft !== null && st.avgTtft > 0) ? st.avgTtft : null);
    if (!((st.ttftSamples || 0) > 0 && ttftMain !== null)) {
      return { value: '—', sub: '暂无首字计时', title: '暂无有效首 Token 延迟样本' };
    }
    var subParts = [];
    if (st.avgTtft !== null && st.avgTtft > 0) subParts.push('均 ' + fmtTtft(st.avgTtft));
    if (st.p90Ttft !== null && st.p90Ttft > 0) subParts.push('P90 ' + fmtTtft(st.p90Ttft));
    if (!subParts.length) subParts.push(fmtFull(st.ttftSamples) + ' 样本');
    return {
      value: fmtTtft(ttftMain),
      sub: subParts.join(' · '),
      title: '首字中位数 ' + fmtTtft(ttftMain) +
        (st.avgTtft !== null && st.avgTtft > 0 ? (' · 平均 ' + fmtTtft(st.avgTtft)) : '') +
        (st.p90Ttft !== null && st.p90Ttft > 0 ? (' · P90 ' + fmtTtft(st.p90Ttft)) : '') +
        '（有效样本 ' + fmtFull(st.ttftSamples) + ' 条）'
    };
  }

  function buildDrawerQuadMetricsHtml(st) {
    var fmtFull = App.fmtFull;
    var fmtSpeed = App.fmtSpeed;
    var fmtTtft = typeof App.formatTtft === 'function' ? App.formatTtft : function (v) { return v > 0 ? v.toFixed(2) + ' s' : '—'; };
    var reqDual = App.dualParts(st.requests);
    var reqSub = st.hasSubs ? ('主 ' + fmtFull(st.mainRequests) + ' · 子代理 ' + fmtFull(st.subRequests)) : '当前筛选命中';
    var speedSub = st.speedSamples > 0 ? ('中位 ' + fmtSpeed(st.p50Speed) + ' · ' + fmtFull(st.speedSamples) + ' 样本') : '无有效样本';
    var speedTitle = st.speedSamples > 0
      ? ('加权均速 ' + fmtSpeed(st.weightedSpeed) + '，中位数 ' + fmtSpeed(st.p50Speed) + '（' + fmtFull(st.speedSamples) + ' 条样本）')
      : '无有效样本';
    var ttft = buildDrawerTtftSummary(st, fmtTtft, fmtFull);
    return '<div class="drawer-kpi-quad">' +
      buildQuadMetricCard(DRAWER_ICONS.req, '请求次数', reqDual.compact, reqSub, '共 ' + reqDual.full + ' 次请求 · ' + reqSub) +
      buildQuadMetricCard(DRAWER_ICONS.cache, '缓存命中率', st.hitRateText, '缓存 ÷ (输入 + 缓存)', '缓存命中率 ' + st.hitRateText) +
      buildQuadMetricCard(DRAWER_ICONS.speed, '输出速度', fmtSpeed(st.weightedSpeed), speedSub, speedTitle) +
      buildQuadMetricCard(DRAWER_ICONS.ttft, '首字中位数', ttft.value, ttft.sub, ttft.title) +
    '</div>';
  }

  function buildDrawerStatsBoxesHtml(st) {
    return buildDrawerTokenHeroHtml(st) + buildDrawerQuadMetricsHtml(st);
  }

  function renderDrawerViewModel(vm) {
    var state = App.state;
    var dom = App.dom;
    renderDrawerHeaderAndBadges(dom, vm);
    if (vm.loadingState) {
      renderDrawerLoadingSkeleton(dom, state, vm);
      return;
    }

    var sem = App.getSemanticColors();
    dom.drawerMetaGrid.innerHTML = App.renderDrawerMetaHtml(vm.meta);
    dom.drawerStatsGrid.innerHTML = buildDrawerStatsBoxesHtml(vm.stats);
    renderDrawerCostBar(dom, state, vm.cost);

    if (dom.drawerCtxGrid) {
      dom.drawerCtxGrid.innerHTML = vm.context ? App.renderDrawerContextHtml(vm.context) : '';
      dom.drawerCtxGrid.hidden = !vm.context;
    }

    renderDrawerSplitAndSubSection(dom, vm, sem);
    dom.drawerModelSub.textContent = vm.models.hasSubs ? '含子代理' : '';
    dom.drawerModelBreakdown.innerHTML = App.renderDrawerModelsHtml(vm.models.items, sem);

    state.drawerTools = vm.tools || null;
    state.drawerHasSubs = Boolean(vm.models && vm.models.hasSubs);
    if (typeof App.renderDrawerToolsSection === 'function') {
      App.renderDrawerToolsSection(state.drawerTools, state.drawerHasSubs);
    }

    state.drawerItems = vm.chartItems;
    if (typeof App.renderDrawerCharts === 'function') {
      App.renderDrawerCharts(state.drawerItems);
    }
  }

  function rerenderDrawerToolsOnly() {
    var state = App.state;
    if (!state.drawer || typeof App.renderDrawerToolsSection !== 'function') return;
    if (state.drawerTools === null && !state.drawerLoading) {
      renderDrawerContent();
      return;
    }
    App.renderDrawerToolsSection(state.drawerTools, Boolean(state.drawerHasSubs));
  }

  function renderDrawerContent() {
    var state = App.state;
    var d = state.drawer;
    if (!d || !state.raw) return;
    var vm = App.buildServerDrawerViewModel(d);
    if (!vm) {
      if (typeof App.closeDrawer === 'function') App.closeDrawer();
      return;
    }
    renderDrawerViewModel(vm);
  }

  App.renderDrawerViewModel = renderDrawerViewModel;
  App.rerenderDrawerToolsOnly = rerenderDrawerToolsOnly;
  App.renderDrawerContent = renderDrawerContent;
})(typeof window !== 'undefined' ? window : globalThis);
