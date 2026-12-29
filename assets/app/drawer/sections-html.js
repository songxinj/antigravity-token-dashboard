/* Antigravity Token Dashboard - Detail Drawer Section HTML Builders (Context, Meta, Split, Models) */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function ctxLevelClass(pct) {
    if (pct === null || pct === undefined || !isFinite(pct)) return 'ctx-low';
    if (pct >= 85) return 'ctx-high';
    if (pct >= 65) return 'ctx-warn';
    return 'ctx-low';
  }

  function buildContextOccupancyCardParts(ctx, ctxLabel, levelCls) {
    var escapeHtml = App.escapeHtml;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var curDual = App.dualParts(ctx.currentCtx);
    var limDual = ctx.ctxLimit > 0 ? App.dualParts(ctx.ctxLimit) : null;

    if (ctx.justCompacted) {
      var cPeakTitle = ctx.allPeakCtx > 0 ? ('压缩前最高上下文 ' + fmtFull(ctx.allPeakCtx) + ' Token') : '已完成上下文压缩';
      return {
        pctBadgeHtml: '<span class="drawer-ctx-pct ctx-compacted">已压缩</span>',
        valRowHtml: '<span class="drawer-ctx-val is-compacted">刚完成压缩</span>',
        exactLine: '等待新回合' + (limDual ? (' · 上限 ' + limDual.compact) : ''),
        barHtml: '',
        peakSub: ctx.allPeakCtx > 0 ? ('压缩前峰值 ' + fmtCompact(ctx.allPeakCtx)) : '已完成上下文压缩',
        peakTitle: cPeakTitle,
        cardLead: ctxLabel + '：刚完成压缩 · 等待新回合 · '
      };
    }

    var exactLine = '';
    if (ctx.hasRegular) {
      if (ctx.ctxLimit > 0 && (!curDual.same || !limDual.same)) exactLine = curDual.full + ' / ' + limDual.full;
      else if (ctx.ctxLimit <= 0 && !curDual.same) exactLine = curDual.full;
    }
    var peakTitle = ctx.hasRegular ? ('主会话峰值 ' + fmtFull(ctx.peakCtx) + ' Token') : '暂无主对话记录';
    if (ctx.allPeakCtx > ctx.peakCtx) peakTitle += '（含压缩前最高 ' + fmtFull(ctx.allPeakCtx) + '）';
    var pctParen = (limDual && ctx.ctxPct !== null) ? (' (' + ctx.ctxPct.toFixed(1) + '%)') : '';

    return {
      pctBadgeHtml: ctx.ctxPct !== null ? '<span class="drawer-ctx-pct ' + levelCls + '">' + ctx.ctxPct.toFixed(1) + '%</span>' : '',
      valRowHtml: '<span class="drawer-ctx-val' + (ctx.hasRegular ? '' : ' is-muted') + '">' + escapeHtml(ctx.hasRegular ? curDual.compact : '—') + '</span>' +
        (limDual && ctx.hasRegular ? '<span class="drawer-ctx-limit">/ ' + escapeHtml(limDual.compact) + '</span>' : ''),
      exactLine: exactLine,
      barHtml: ctx.ctxPct !== null
        ? '<div class="drawer-ctx-bar" role="progressbar" aria-label="' + escapeHtml(ctxLabel) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + Math.max(0, Math.min(100, Math.round(ctx.ctxPct))) + '">' +
            '<span class="drawer-ctx-bar-fill ' + levelCls + '" style="width:' + Math.min(100, Math.max(0, ctx.ctxPct)).toFixed(1) + '%"></span>' +
          '</div>'
        : '',
      peakSub: ctx.hasRegular ? ('峰值 ' + fmtCompact(ctx.peakCtx)) : '暂无主对话记录',
      peakTitle: peakTitle,
      cardLead: ctxLabel + '：' + (ctx.hasRegular ? (curDual.full + (limDual ? (' / ' + limDual.full + pctParen) : '')) : '—') + ' · '
    };
  }

  function renderDrawerContextHtml(ctx) {
    var escapeHtml = App.escapeHtml;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var levelCls = ctxLevelClass(ctx.ctxPct);
    var ctxLabel = ctx.hasSubs ? '主会话上下文占用' : '上下文占用';
    var parts = buildContextOccupancyCardParts(ctx, ctxLabel, levelCls);

    if (ctx.hasSubs) {
      if (ctx.maxSubPeak > ctx.peakCtx) {
        parts.peakSub += ' · 子代理最高峰值 ' + fmtCompact(ctx.maxSubPeak);
        parts.peakTitle += '；子代理最高峰值 ' + fmtFull(ctx.maxSubPeak) + ' Token';
      } else if (ctx.maxSubPct !== null && (ctx.ctxPct === null || ctx.maxSubPct > ctx.ctxPct)) {
        parts.peakSub += ' · 子代理最高占用 ' + ctx.maxSubPct.toFixed(0) + '%';
        parts.peakTitle += '；子代理最高当前占用 ' + ctx.maxSubPct.toFixed(1) + '%';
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

    return '<div class="drawer-ctx-card" title="' + escapeHtml(parts.cardLead + parts.peakTitle) + '">' +
        '<div class="drawer-ctx-head"><span class="drawer-ctx-k">' + escapeHtml(ctxLabel) + '</span>' + parts.pctBadgeHtml + '</div>' +
        '<div class="drawer-ctx-val-row">' + parts.valRowHtml + '</div>' +
        (parts.exactLine ? '<div class="drawer-ctx-exact">' + escapeHtml(parts.exactLine) + '</div>' : '') +
        parts.barHtml +
        '<div class="drawer-ctx-sub">' + escapeHtml(parts.peakSub) + '</div>' +
      '</div>' +
      '<div class="drawer-ctx-card" title="' + escapeHtml('全会话历史压缩统计（不受日期筛选裁剪）：' + fmtFull(totalComp) + ' 次 · ' + compBreakdown) + '">' +
        '<div class="drawer-ctx-head"><span class="drawer-ctx-k">上下文压缩</span></div>' +
        '<div class="drawer-ctx-val-row"><span class="drawer-ctx-val' + (totalComp === 0 ? ' is-muted' : '') + '">' + escapeHtml(fmtFull(totalComp) + ' 次') + '</span></div>' +
        '<div class="drawer-ctx-sub">' + escapeHtml(compBreakdown) + '</div>' +
        compTokenHtml +
      '</div>';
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
    if (!link || link.navId === undefined || link.navId === null || link.navId === '') {
      return '<span>' + escapeHtml(link && link.label ? link.label : '') + '</span>';
    }
    return '<button type="button" class="link-btn" data-nav-conv-id="' + escapeHtml(link.navId) + '" data-nav-rollup="' + (link.navRollup ? '1' : '0') + '">' + escapeHtml(link.label) + '</button>';
  }

  function renderDrawerMetaHtml(meta) {
    var escapeHtml = App.escapeHtml;
    var hasPath = Boolean(meta.workspacePath && meta.workspacePath !== '无');
    var pathHtml = hasPath
      ? '<span class="drawer-meta-path" title="' + escapeHtml(meta.workspacePath) + '">' + escapeHtml(meta.workspacePath) + '</span>'
      : '';
    var wsIcon = '<svg class="drawer-meta-icon" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
    var msgIcon = '<svg class="drawer-meta-icon" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-9l-6 3v-3a2 2 0 0 1-1-2V6a2 2 0 0 1 2-2Z"/></svg>';
    var clkIcon = '<svg class="drawer-meta-icon" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>';

    var html =
      '<div class="drawer-meta-top">' +
        '<div class="drawer-meta-cell">' +
          '<div class="drawer-meta-k">' + wsIcon + '<span>工作区</span></div>' +
          '<div class="drawer-meta-v-row">' +
            '<span class="drawer-meta-v" title="' + escapeHtml(meta.workspace) + '">' + escapeHtml(meta.workspace) + '</span>' +
            pathHtml +
          '</div>' +
        '</div>' +
        '<div class="drawer-meta-cell drawer-meta-cell-msgs">' +
          '<div class="drawer-meta-k">' + msgIcon + '<span>用户消息数' + (meta.hasSubs ? '（含子代理）' : '') + '</span></div>' +
          '<div class="drawer-meta-v tabular-nums">全会话共 ' + App.fmtFull(meta.userMsgs) + ' 条</div>' +
        '</div>' +
      '</div>' +
      '<div class="drawer-meta-row">' +
        '<span class="drawer-meta-k">' + clkIcon + '<span>活跃时间</span><span class="drawer-meta-hint">当前筛选</span></span>' +
        '<span class="drawer-meta-v tabular-nums">' + escapeHtml(meta.timeRange) + '</span>' +
      '</div>';

    if (meta.parentLink) {
      html += '<div class="drawer-meta-row"><span class="drawer-meta-k">父会话</span><span class="drawer-meta-v">' + renderNavLinkButton(meta.parentLink) + '</span></div>';
    }
    if (meta.rootLink) {
      html += '<div class="drawer-meta-row"><span class="drawer-meta-k">所属主会话</span><span class="drawer-meta-v">' + renderNavLinkButton(meta.rootLink) + '</span></div>';
    }
    if (meta.orphanParentId) {
      html += '<div class="drawer-meta-row"><span class="drawer-meta-k">父会话 ID（未找到）</span><span class="drawer-meta-v drawer-meta-path">' + escapeHtml(meta.orphanParentId) + '</span></div>';
    }
    return html;
  }

  function formatTtftVal(sec) {
    if (typeof App.formatTtft === 'function') return App.formatTtft(sec);
    return (sec > 0) ? sec.toFixed(2) + ' s' : '—';
  }

  function renderSubagentTtftPill(sc) {
    var primary = (sc.p50Ttft !== null && sc.p50Ttft > 0) ? sc.p50Ttft : ((sc.avgTtft !== null && sc.avgTtft > 0) ? sc.avgTtft : null);
    if (!(sc.ttftSamples > 0) || primary === null) return '';
    var tip = '首字中位数 ' + formatTtftVal(primary) +
      (sc.avgTtft !== null && sc.avgTtft > 0 ? (' · 平均 ' + formatTtftVal(sc.avgTtft)) : '') +
      (sc.p90Ttft !== null && sc.p90Ttft > 0 ? (' · P90 ' + formatTtftVal(sc.p90Ttft)) : '') +
      '（' + App.fmtFull(sc.ttftSamples) + ' 条样本）';
    return '<span class="sub-ttft-pill" title="' + App.escapeHtml(tip) + '">首字 ' + App.escapeHtml(formatTtftVal(primary)) + '</span>';
  }

  function renderDrawerSubagentRowsHtml(subList) {
    var escapeHtml = App.escapeHtml;
    var fmtFull = App.fmtFull;
    var dualHtml = App.dualHtml;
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
            '<span class="drawer-sub-meta">' + App.modelChipHtml(sc.mainModelName, sc.mainModelIdx) + '<span>' + fmtFull(sc.requests) + ' 次请求</span>' + renderSubagentTtftPill(sc) + renderSubagentCtxPills(sc.ctx) + '</span>' +
          '</span>' +
          '<span class="drawer-sub-tokens">' + dualHtml(sc.total) + '</span>' +
          '<span class="drawer-sub-share"><span>' + sc.sharePct.toFixed(1) + '%</span>' +
            '<span class="share-track"><span class="share-fill" style="width:' + Math.min(100, sc.sharePct).toFixed(2) + '%"></span></span></span>' +
        '</button>';
    }
    return subHtml;
  }

  function renderDrawerModelsHtml(mList, sem) {
    if (!mList.length) return '<div class="drawer-empty">当前筛选条件下暂无模型请求记录</div>';
    var state = App.state;
    var escapeHtml = App.escapeHtml;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var mHtml = '';
    for (var mi = 0; mi < mList.length; mi++) {
      var mm = mList[mi];
      var mp = App.dualParts(mm.total);
      var color = state.modelColorMap[mm.modelIdx] || sem.accent;
      var mCostTxt = mm.costUsd !== null ? (' · 预估 ' + App.fmtMoney(mm.costUsd, state.pricing.currency)) : '';
      var mTtftPrimary = (mm.p50Ttft !== null && mm.p50Ttft > 0) ? mm.p50Ttft : ((mm.avgTtft !== null && mm.avgTtft > 0) ? mm.avgTtft : null);
      var mTtftDisp = (mm.ttftSamples > 0 && mTtftPrimary !== null) ? (' · 首字 ' + formatTtftVal(mTtftPrimary)) : '';
      var mTtftFull = (mm.ttftSamples > 0 && mTtftPrimary !== null)
        ? (' · 首字中位数 ' + formatTtftVal(mTtftPrimary) +
          (mm.avgTtft !== null && mm.avgTtft > 0 ? (' / 平均 ' + formatTtftVal(mm.avgTtft)) : '') +
          (mm.p90Ttft !== null && mm.p90Ttft > 0 ? (' / P90 ' + formatTtftVal(mm.p90Ttft)) : '') +
          '（' + fmtFull(mm.ttftSamples) + ' 样本）')
        : '';
      var subDisplay = fmtFull(mm.requests) + ' 次请求 · 输入 ' + fmtCompact(mm.input) +
        ' · 缓存 ' + fmtCompact(mm.cacheRead) + ' · 输出 ' + fmtCompact(mm.output) + mTtftDisp + mCostTxt;
      var subFull = fmtFull(mm.requests) + ' 次请求 · 输入 ' + fmtFull(mm.input) +
        ' · 缓存 ' + fmtFull(mm.cacheRead) + ' · 输出 ' + fmtFull(mm.output) + mTtftFull + mCostTxt;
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
    return mHtml;
  }

  App.ctxLevelClass = ctxLevelClass;
  App.renderDrawerContextHtml = renderDrawerContextHtml;
  App.renderSubagentCtxPills = renderSubagentCtxPills;
  App.renderDrawerMetaHtml = renderDrawerMetaHtml;
  App.renderDrawerSubagentRowsHtml = renderDrawerSubagentRowsHtml;
  App.renderDrawerModelsHtml = renderDrawerModelsHtml;
})(typeof window !== 'undefined' ? window : globalThis);
