/* Antigravity Token Dashboard - Unified Detail Drawer DOM Renderer */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function makeStatBox(label, opts) {
    var escapeHtml = App.escapeHtml;
    var valueText;
    var exactText = '';
    var title = opts.title || '';
    if (typeof opts.n === 'number') {
      var p = App.dualParts(opts.n);
      valueText = p.compact;
      exactText = p.same ? '' : p.full;
      if (!title) title = p.full;
    } else {
      valueText = opts.text;
      if (!title) title = opts.text;
    }
    return (
      '<div class="drawer-stat-box' + (opts.primary ? ' is-primary' : '') + '" title="' + escapeHtml(title + (opts.sub ? ' · ' + opts.sub : '')) + '">' +
        '<div class="drawer-stat-k">' + escapeHtml(label) + '</div>' +
        '<div class="drawer-stat-v">' + escapeHtml(valueText) + '</div>' +
        '<div class="drawer-stat-exact' + (exactText ? '' : ' is-empty') + '">' + escapeHtml(exactText || '—') + '</div>' +
        (opts.sub ? '<div class="drawer-stat-sub">' + escapeHtml(opts.sub) + '</div>' : '') +
      '</div>'
    );
  }

  function ctxLevelClass(pct) {
    if (pct === null || pct === undefined || !isFinite(pct)) return 'ctx-low';
    if (pct >= 85) return 'ctx-high';
    if (pct >= 65) return 'ctx-warn';
    return 'ctx-low';
  }

  function renderDrawerContextHtml(ctx) {
    var escapeHtml = App.escapeHtml;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var dualParts = App.dualParts;

    var levelCls = ctxLevelClass(ctx.ctxPct);
    var ctxLabel = ctx.hasSubs ? '主会话上下文占用' : '上下文占用';
    var curDual = dualParts(ctx.currentCtx);
    var limDual = ctx.ctxLimit > 0 ? dualParts(ctx.ctxLimit) : null;
    var pctBadgeHtml = '';
    var valRowHtml = '';
    var exactLine = '';
    var barHtml = '';
    var peakSub = '';
    var peakTitle = '';
    var ctxCardTitle = '';

    if (ctx.justCompacted) {
      pctBadgeHtml = '<span class="drawer-ctx-pct ctx-compacted">已压缩</span>';
      valRowHtml = '<span class="drawer-ctx-val is-compacted">刚完成压缩</span>';
      exactLine = '等待新回合' + (limDual ? (' · 上限 ' + limDual.compact) : '');
      peakSub = ctx.allPeakCtx > 0 ? ('压缩前峰值 ' + fmtCompact(ctx.allPeakCtx)) : '已完成上下文压缩';
      peakTitle = ctx.allPeakCtx > 0 ? ('压缩前最高上下文 ' + fmtFull(ctx.allPeakCtx) + ' Token') : '已完成上下文压缩';
      ctxCardTitle = ctxLabel + '：刚完成压缩 · 等待新回合 · ' + peakTitle;
    } else {
      pctBadgeHtml = ctx.ctxPct !== null
        ? '<span class="drawer-ctx-pct ' + levelCls + '">' + ctx.ctxPct.toFixed(1) + '%</span>'
        : '';
      valRowHtml =
        '<span class="drawer-ctx-val' + (ctx.hasRegular ? '' : ' is-muted') + '">' + escapeHtml(ctx.hasRegular ? curDual.compact : '—') + '</span>' +
        (limDual && ctx.hasRegular ? '<span class="drawer-ctx-limit">/ ' + escapeHtml(limDual.compact) + '</span>' : '');
      if (ctx.hasRegular) {
        if (ctx.ctxLimit > 0) {
          if (!curDual.same || !limDual.same) exactLine = curDual.full + ' / ' + limDual.full;
        } else if (!curDual.same) {
          exactLine = curDual.full;
        }
      }
      barHtml = ctx.ctxPct !== null
        ? '<div class="drawer-ctx-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + Math.min(100, Math.round(ctx.ctxPct)) + '">' +
            '<span class="drawer-ctx-bar-fill ' + levelCls + '" style="width:' + Math.min(100, Math.max(0, ctx.ctxPct)).toFixed(1) + '%"></span>' +
          '</div>'
        : '';
      peakSub = ctx.hasRegular ? ('峰值 ' + fmtCompact(ctx.peakCtx)) : '暂无主对话记录';
      peakTitle = ctx.hasRegular ? ('主会话峰值 ' + fmtFull(ctx.peakCtx) + ' Token') : '暂无主对话记录';
      if (ctx.allPeakCtx > ctx.peakCtx) {
        peakTitle += '（含压缩前最高 ' + fmtFull(ctx.allPeakCtx) + '）';
      }
      var pctParen = (limDual && ctx.ctxPct !== null) ? (' (' + ctx.ctxPct.toFixed(1) + '%)') : '';
      ctxCardTitle = ctxLabel + '：' + (ctx.hasRegular ? (curDual.full + (limDual ? (' / ' + limDual.full + pctParen) : '')) : '—') + ' · ' + peakTitle;
    }

    if (ctx.hasSubs) {
      if (ctx.maxSubPeak > ctx.peakCtx) {
        peakSub += ' · 子代理最高峰值 ' + fmtCompact(ctx.maxSubPeak);
        peakTitle += '；子代理最高峰值 ' + fmtFull(ctx.maxSubPeak) + ' Token';
      } else if (ctx.maxSubPct !== null && (ctx.ctxPct === null || ctx.maxSubPct > ctx.ctxPct)) {
        peakSub += ' · 子代理最高占用 ' + ctx.maxSubPct.toFixed(0) + '%';
        peakTitle += '；子代理最高当前占用 ' + ctx.maxSubPct.toFixed(1) + '%';
      }
    }

    var totalComp = ctx.totalCompactions;
    var totalCompTokens = ctx.totalCompactionTokens;
    var compBreakdown = ctx.hasSubs
      ? (totalComp > 0 ? ('主会话 ' + fmtFull(ctx.mainCompactions) + ' 次 · 子代理 ' + fmtFull(ctx.subCompactions) + ' 次') : '主会话与子代理均未触发压缩')
      : (totalComp > 0 ? '该会话已触发自动压缩' : '未触发压缩');
    var compTokenHtml = totalCompTokens > 0
      ? '<div class="drawer-ctx-sub-secondary" title="' + escapeHtml('压缩累计消耗 ' + fmtFull(totalCompTokens) + ' Token') + '">压缩消耗 ' + escapeHtml(fmtCompact(totalCompTokens)) + '</div>'
      : '';

    return (
      '<div class="drawer-ctx-card" title="' + escapeHtml(ctxCardTitle) + '">' +
        '<div class="drawer-ctx-head">' +
          '<span class="drawer-ctx-k">' + escapeHtml(ctxLabel) + '</span>' +
          pctBadgeHtml +
        '</div>' +
        '<div class="drawer-ctx-val-row">' + valRowHtml + '</div>' +
        (exactLine ? '<div class="drawer-ctx-exact">' + escapeHtml(exactLine) + '</div>' : '') +
        barHtml +
        '<div class="drawer-ctx-sub">' + escapeHtml(peakSub) + '</div>' +
      '</div>' +
      '<div class="drawer-ctx-card" title="' + escapeHtml('全会话历史压缩统计（不受日期筛选裁剪）：' + fmtFull(totalComp) + ' 次 · ' + compBreakdown) + '">' +
        '<div class="drawer-ctx-head">' +
          '<span class="drawer-ctx-k">上下文压缩</span>' +
        '</div>' +
        '<div class="drawer-ctx-val-row">' +
          '<span class="drawer-ctx-val' + (totalComp === 0 ? ' is-muted' : '') + '">' + escapeHtml(fmtFull(totalComp) + ' 次') + '</span>' +
        '</div>' +
        '<div class="drawer-ctx-sub">' + escapeHtml(compBreakdown) + '</div>' +
        compTokenHtml +
      '</div>'
    );
  }

  function renderDrawerContextSection(viewIdx, hasSubs, descendants) {
    var built = App.buildClientContextModel(viewIdx, hasSubs, descendants);
    if (App.dom && App.dom.drawerCtxGrid) {
      App.dom.drawerCtxGrid.innerHTML = renderDrawerContextHtml(built.ctxVm);
      App.dom.drawerCtxGrid.hidden = false;
    }
    return built.subCtxMap;
  }

  function renderSubagentCtxPills(sCtx) {
    if (!sCtx) return '';
    var escapeHtml = App.escapeHtml;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var html = '';
    if (sCtx.justCompacted) {
      var cTip = '刚完成上下文压缩，等待新回合' + (sCtx.allPeakCtx > 0 ? (' · 压缩前峰值 ' + fmtFull(sCtx.allPeakCtx)) : '');
      html += '<span class="sub-ctx-pill is-compacted" title="' + escapeHtml(cTip) + '">刚完成压缩</span>';
    } else if (sCtx.ctxPct !== null) {
      var sLvl = ctxLevelClass(sCtx.ctxPct);
      var sTip = '当前上下文 ' + fmtFull(sCtx.currentCtx) + ' / ' + fmtFull(sCtx.ctxLimit) +
        ' (' + sCtx.ctxPct.toFixed(1) + '%) · 峰值 ' + fmtFull(sCtx.peakCtx);
      html += '<span class="sub-ctx-pill ' + sLvl + '" title="' + escapeHtml(sTip) + '">上下文 ' + Math.round(sCtx.ctxPct) + '%</span>';
    } else if (sCtx.currentCtx > 0) {
      html += '<span class="sub-ctx-pill" title="' + escapeHtml('当前上下文 ' + fmtFull(sCtx.currentCtx) + ' · 峰值 ' + fmtFull(sCtx.peakCtx)) + '">上下文 ' + escapeHtml(fmtCompact(sCtx.currentCtx)) + '</span>';
    }
    if (sCtx.compactions > 0) {
      var compTip = '触发压缩 ' + fmtFull(sCtx.compactions) + ' 次' +
        (sCtx.compactionTokens > 0 ? ('，压缩消耗 ' + fmtFull(sCtx.compactionTokens) + ' Token') : '');
      html += '<span class="sub-comp-pill" title="' + escapeHtml(compTip) + '">压缩 ' + fmtFull(sCtx.compactions) + ' 次</span>';
    }
    return html;
  }

  function renderNavLinkButton(link) {
    var escapeHtml = App.escapeHtml;
    if (link.navId !== undefined) {
      return '<button type="button" class="link-btn" data-nav-conv-id="' + escapeHtml(link.navId) + '" data-nav-rollup="' + (link.navRollup ? '1' : '0') + '">' + escapeHtml(link.label) + '</button>';
    }
    return '<button type="button" class="link-btn" data-nav-conv="' + link.navIdx + '">' + escapeHtml(link.label) + '</button>';
  }

  function clearDrawerSubNote(subSection) {
    if (!subSection) return;
    var noteEl = subSection.querySelector('.drawer-note');
    if (noteEl && noteEl.parentNode) noteEl.parentNode.removeChild(noteEl);
  }

  function renderDrawerViewModel(vm) {
    var state = App.state;
    var dom = App.dom;
    var escapeHtml = App.escapeHtml;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var fmtSpeed = App.fmtSpeed;
    var fmtMoney = App.fmtMoney;
    var dualHtml = App.dualHtml;
    var dualParts = App.dualParts;
    var pctStr = App.pctStr;

    // 1. Header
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

    if (vm.loadingState) {
      dom.drawerMetaGrid.innerHTML = '';
      dom.drawerStatsGrid.innerHTML = vm.loadingError
        ? '<div class="drawer-empty" style="grid-column:1/-1">' + escapeHtml(vm.loadingError) + '</div>'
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
      return;
    }

    var sem = App.getSemanticColors();

    // 2. Meta grid
    var meta = vm.meta;
    var metaHtml =
      '<div class="drawer-meta-item"><div class="drawer-meta-k">工作区</div><div class="drawer-meta-v">' + escapeHtml(meta.workspace) + '</div></div>' +
      '<div class="drawer-meta-item"><div class="drawer-meta-k">用户消息数' + (meta.hasSubs ? '（含子代理）' : '') + '</div>' +
        '<div class="drawer-meta-v tabular-nums">全会话共 ' + fmtFull(meta.userMsgs) + ' 条</div></div>' +
      '<div class="drawer-meta-item full-span"><div class="drawer-meta-k">活跃时间（当前筛选范围）</div><div class="drawer-meta-v tabular-nums">' + escapeHtml(meta.timeRange) + '</div></div>' +
      '<div class="drawer-meta-item full-span"><div class="drawer-meta-k">工作区路径</div><div class="drawer-meta-v">' + escapeHtml(meta.workspacePath) + '</div></div>';
    if (meta.parentLink) {
      metaHtml += '<div class="drawer-meta-item full-span"><div class="drawer-meta-k">父会话</div><div class="drawer-meta-v">' + renderNavLinkButton(meta.parentLink) + '</div></div>';
    }
    if (meta.rootLink) {
      metaHtml += '<div class="drawer-meta-item full-span"><div class="drawer-meta-k">所属主会话</div><div class="drawer-meta-v">' + renderNavLinkButton(meta.rootLink) + '</div></div>';
    }
    if (meta.orphanParentId) {
      metaHtml += '<div class="drawer-meta-item full-span"><div class="drawer-meta-k">父会话 ID（未在当前数据中找到）</div><div class="drawer-meta-v">' + escapeHtml(meta.orphanParentId) + '</div></div>';
    }
    dom.drawerMetaGrid.innerHTML = metaHtml;

    // 3. Core stats
    var st = vm.stats;
    dom.drawerStatsGrid.innerHTML =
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
      });

    // 4. Cost bar
    if (dom.drawerCostBar) {
      if (vm.cost) {
        var cur = state.pricing.currency;
        var alt = cur === 'CNY' ? 'USD' : 'CNY';
        var cMain = fmtMoney(vm.cost.total, cur);
        var cAlt = fmtMoney(vm.cost.total, alt);
        var cSaved = fmtMoney(vm.cost.saved, cur);
        var cBreak = '输入 ' + fmtMoney(vm.cost.input, cur) + ' · 缓存 ' + fmtMoney(vm.cost.cache, cur) + ' · 输出 ' + fmtMoney(vm.cost.output, cur);
        dom.drawerCostBar.title = '按当前参考单价估算：' + cMain + '（≈ ' + cAlt + '）；' + cBreak +
          (vm.cost.saved > 0 ? ('；缓存已省 ' + cSaved + '（省 ' + vm.cost.savePct.toFixed(1) + '%）') : '');
        dom.drawerCostBar.innerHTML =
          '<div class="drawer-cost-left">' +
            '<span class="drawer-cost-k">' + (vm.cost.hasSubs ? '预估费用（含子代理）' : '预估费用') + '</span>' +
            '<span class="drawer-cost-v">' + escapeHtml(cMain) + '</span>' +
            '<span class="drawer-cost-alt">≈ ' + escapeHtml(cAlt) + '</span>' +
          '</div>' +
          '<div class="drawer-cost-right">' +
            (vm.cost.saved > 0 ? '<span class="drawer-cost-saved">缓存已省 ' + escapeHtml(cSaved) + ' · ' + vm.cost.savePct.toFixed(1) + '%</span>' : '') +
            '<span>' + escapeHtml(cBreak) + '</span>' +
          '</div>';
        dom.drawerCostBar.hidden = false;
      } else {
        dom.drawerCostBar.hidden = true;
        dom.drawerCostBar.innerHTML = '';
      }
    }

    // 5. Context & Compactions
    if (dom.drawerCtxGrid) {
      if (vm.context) {
        dom.drawerCtxGrid.innerHTML = renderDrawerContextHtml(vm.context);
        dom.drawerCtxGrid.hidden = false;
      } else {
        dom.drawerCtxGrid.hidden = true;
        dom.drawerCtxGrid.innerHTML = '';
      }
    }

    // 6. Main / Subagent split & subagent list
    if (vm.split && vm.subagents) {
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
      var subHtml = '';
      for (var ai = 0; ai < subList.length; ai++) {
        var sc = subList[ai];
        var idAttr = sc.id ? (' data-sub-id="' + escapeHtml(sc.id) + '"') : '';
        subHtml +=
          '<button type="button" class="drawer-sub-row" data-sub-idx="' + sc.convIdx + '"' + idAttr + ' title="' + escapeHtml('查看子代理详情：' + sc.title) + '">' +
            '<span class="drawer-sub-main">' +
              '<span class="drawer-sub-title">' +
                (sc.depth > 1 ? '<span class="drawer-sub-depth">' + '↳'.repeat(Math.min(sc.depth - 1, 3)) + '</span>' : '') +
                '<span class="drawer-sub-title-text">' + escapeHtml(sc.title) + '</span>' +
                (sc.agent && String(sc.title).indexOf(sc.agent) === -1 ? '<span class="badge-agent">' + escapeHtml(sc.agent) + '</span>' : '') +
              '</span>' +
              '<span class="drawer-sub-meta">' + App.modelChipHtml(sc.mainModelName, sc.mainModelIdx) + '<span>' + fmtFull(sc.requests) + ' 次请求</span>' + renderSubagentCtxPills(sc.ctx) + '</span>' +
            '</span>' +
            '<span class="drawer-sub-tokens">' + dualHtml(sc.total) + '</span>' +
            '<span class="drawer-sub-share"><span>' + sc.sharePct.toFixed(1) + '%</span>' +
              '<span class="share-track"><span class="share-fill" style="width:' + Math.min(100, sc.sharePct).toFixed(2) + '%"></span></span></span>' +
          '</button>';
      }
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
    } else {
      dom.drawerSplitSection.hidden = true;
      dom.drawerSubSection.hidden = true;
      dom.drawerSplit.innerHTML = '';
      dom.drawerSubList.innerHTML = '';
      clearDrawerSubNote(dom.drawerSubSection);
    }

    // 7. Model breakdown
    dom.drawerModelSub.textContent = vm.models.hasSubs ? '含子代理' : '';
    if (!vm.models.items.length) {
      dom.drawerModelBreakdown.innerHTML = '<div class="drawer-empty">当前筛选条件下暂无模型请求记录</div>';
    } else {
      var mList = vm.models.items;
      var mHtml = '';
      for (var mi = 0; mi < mList.length; mi++) {
        var mm = mList[mi];
        var mp = dualParts(mm.total);
        var color = state.modelColorMap[mm.modelIdx] || sem.accent;
        var mCostTxt = mm.costUsd !== null ? (' · 预估 ' + fmtMoney(mm.costUsd, state.pricing.currency)) : '';
        var subDisplay = fmtFull(mm.requests) + ' 次请求 · 输入 ' + fmtCompact(mm.input) +
          ' · 缓存 ' + fmtCompact(mm.cacheRead) + ' · 输出 ' + fmtCompact(mm.output) + mCostTxt;
        var subFull = fmtFull(mm.requests) + ' 次请求 · 输入 ' + fmtFull(mm.input) +
          ' · 缓存 ' + fmtFull(mm.cacheRead) + ' · 输出 ' + fmtFull(mm.output) + mCostTxt;
        mHtml +=
          '<div class="drawer-model-row">' +
            '<div class="drawer-model-top">' +
              '<span class="drawer-model-name" title="' + escapeHtml(mm.name) + '"><span class="model-dot" style="background:' + escapeHtml(color) + '"></span>' +
                '<span class="drawer-model-name-text">' + escapeHtml(mm.name) + '</span></span>' +
              '<span class="drawer-model-val" title="' + escapeHtml(mp.full) + '">' +
                '<span>' + escapeHtml(mp.compact) + '<span class="share">' + mm.sharePct.toFixed(1) + '%</span></span>' +
                (mp.same ? '' : '<span class="dual-sub">' + escapeHtml(mp.full) + '</span>') +
              '</span>' +
            '</div>' +
            '<div class="drawer-model-bar-bg"><div class="drawer-model-bar-fill" style="width:' + mm.sharePct.toFixed(2) + '%;background:' + escapeHtml(color) + '"></div></div>' +
            '<div class="drawer-model-sub" title="' + escapeHtml(subFull) + '">' + escapeHtml(subDisplay) + '</div>' +
          '</div>';
      }
      dom.drawerModelBreakdown.innerHTML = mHtml;
    }

    // 7.5 Tool breakdown
    if (typeof App.renderDrawerToolsSection === 'function') {
      App.renderDrawerToolsSection(vm.tools, vm.models.hasSubs);
    }

    // 8. Per-request Token & Output Speed charts
    state.drawerItems = vm.chartItems;
    if (typeof App.renderDrawerCharts === 'function') {
      App.renderDrawerCharts(state.drawerItems);
    }
  }

  function renderDrawerContent() {
    var state = App.state;
    var d = state.drawer;
    if (!d || !state.raw) return;
    var vm = state.dataMode === 'server'
      ? App.buildServerDrawerViewModel(d)
      : App.buildClientDrawerViewModel(d);
    if (!vm) {
      if (typeof App.closeDrawer === 'function') App.closeDrawer();
      return;
    }
    renderDrawerViewModel(vm);
  }

  App.makeStatBox = makeStatBox;
  App.ctxLevelClass = ctxLevelClass;
  App.renderDrawerContextHtml = renderDrawerContextHtml;
  App.renderDrawerContextSection = renderDrawerContextSection;
  App.renderSubagentCtxPills = renderSubagentCtxPills;
  App.renderDrawerViewModel = renderDrawerViewModel;
  App.renderDrawerContent = renderDrawerContent;
})(typeof window !== 'undefined' ? window : globalThis);
