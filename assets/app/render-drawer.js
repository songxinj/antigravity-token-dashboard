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

  function buildDrawerStatsBoxesHtml(st) {
    var fmtFull = App.fmtFull;
    var fmtSpeed = App.fmtSpeed;
    var pctStr = App.pctStr;
    var makeStatBox = App.makeStatBox;
    return (
      makeStatBox(st.hasSubs ? '总 Token（含子代理）' : '总 Token', { n: st.total, primary: true, sub: '占当前筛选总量 ' + pctStr(st.total, st.aggTotal) }) +
      makeStatBox('请求次数', { n: st.requests, sub: st.hasSubs ? ('主 ' + fmtFull(st.mainRequests) + ' · 子代理 ' + fmtFull(st.subRequests)) : '当前筛选命中' }) +
      makeStatBox('缓存命中率', { text: st.hitRateText, sub: 'cache / (input + cache)' }) +
      makeStatBox('输入', { n: st.input, sub: '占 ' + pctStr(st.input, st.total) }) +
      makeStatBox('缓存读取', { n: st.cacheRead, sub: '占 ' + pctStr(st.cacheRead, st.total) }) +
      makeStatBox('输出', { n: st.output, sub: '占 ' + pctStr(st.output, st.total) }) +
      makeStatBox('加权均速', {
        text: fmtSpeed(st.weightedSpeed),
        sub: st.speedSamples > 0 ? ('P50 ' + fmtSpeed(st.p50Speed) + ' · ' + fmtFull(st.speedSamples) + ' 样本') : '无有效样本',
        title: st.speedSamples > 0 ? ('加权均速 ' + fmtSpeed(st.weightedSpeed) + '，P50 ' + fmtSpeed(st.p50Speed)) : '无有效样本'
      })
    );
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
