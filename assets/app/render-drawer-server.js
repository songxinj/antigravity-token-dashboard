/* Antigravity Token Dashboard - Server-Mode Detail Drawer ViewModel Adapter & Async Controller */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var drawerReqSeq = 0;

  function safeCssEscape(val) {
    if (typeof App.cssEscape === 'function') return App.cssEscape(val);
    var str = String(val === null || val === undefined ? '' : val);
    if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') return CSS.escape(str);
    return str.replace(/["\\]/g, '\\$&');
  }

  function coercePosNumOrNull(val) {
    var n = typeof App.toFiniteNumberOrNull === 'function'
      ? App.toFiniteNumberOrNull(val)
      : ((val !== null && val !== undefined && val !== '' && typeof val !== 'boolean' && isFinite(Number(val))) ? Number(val) : null);
    return (n !== null && n > 0) ? n : null;
  }

  function coerceIntIndex(val, fallback) {
    if (val === null || val === undefined || val === '') return fallback;
    var n = Number(val);
    return (isFinite(n) && n >= 0) ? Math.floor(n) : fallback;
  }

  function buildDrawerLoadingViewModel(d) {
    return {
      loadingState: true,
      loadingError: d.error || '',
      backBtn: { hidden: Boolean(d.rollup !== false), text: '返回主会话', title: '返回主会话' },
      badges: [],
      title: d.titleHint || '正在加载会话详情…',
      convId: d.convId || '',
      meta: null,
      stats: null,
      cost: null,
      context: null,
      split: null,
      subagents: null,
      models: null,
      tools: null,
      chartItems: null
    };
  }

  function scanSubagentCtxPeaks(subs, baseMaxPeak) {
    var maxSubPeak = baseMaxPeak;
    var maxSubPct = null;
    for (var i = 0; i < subs.length; i++) {
      var subRaw = subs[i];
      if (!subRaw.just_compacted && subRaw.ctx_pct !== null && subRaw.ctx_pct !== undefined && isFinite(Number(subRaw.ctx_pct))) {
        var spVal = Number(subRaw.ctx_pct);
        if (maxSubPct === null || spVal > maxSubPct) maxSubPct = spVal;
      }
      var sPk = Math.max(Number(subRaw.peak_ctx) || 0, Number(subRaw.all_peak_ctx) || 0);
      if (sPk > maxSubPeak) maxSubPeak = sPk;
    }
    return { maxSubPeak: maxSubPeak, maxSubPct: maxSubPct };
  }

  function buildServerDrawerContextVm(ctx, subs, hasSubs) {
    var justCompacted = Boolean(ctx.just_compacted);
    var curCtx = Number(ctx.cur_ctx) || 0;
    var peakCtx = Number(ctx.peak_ctx) || 0;
    var allPeakCtx = Number(ctx.all_peak_ctx !== undefined ? ctx.all_peak_ctx : peakCtx) || peakCtx;
    var ctxLimit = Number(ctx.ctx_limit) || 0;
    var hasRegular = ctx.has_regular !== undefined ? Boolean(ctx.has_regular) : (!justCompacted && (curCtx > 0 || peakCtx > 0));
    var ctxPct = (!justCompacted && ctx.ctx_pct !== null && ctx.ctx_pct !== undefined && isFinite(Number(ctx.ctx_pct)))
      ? Number(ctx.ctx_pct)
      : ((!justCompacted && hasRegular && ctxLimit > 0) ? (curCtx / ctxLimit) * 100 : null);

    var maxSubPeak = hasSubs ? (Number(ctx.sub_max_peak_ctx) || 0) : 0;
    var maxSubPct = null;
    if (hasSubs && ctx.sub_max_ctx_pct !== undefined) {
      if (ctx.sub_max_ctx_pct !== null && isFinite(Number(ctx.sub_max_ctx_pct))) maxSubPct = Number(ctx.sub_max_ctx_pct);
    } else if (hasSubs) {
      var scanned = scanSubagentCtxPeaks(subs, maxSubPeak);
      maxSubPeak = scanned.maxSubPeak;
      maxSubPct = scanned.maxSubPct;
    }
    var mainComp = Number(ctx.main_compactions) || 0;
    var subComp = hasSubs ? (Number(ctx.sub_compactions) || 0) : 0;
    return {
      hasSubs: hasSubs, justCompacted: justCompacted, currentCtx: curCtx, peakCtx: peakCtx,
      allPeakCtx: allPeakCtx, ctxLimit: ctxLimit, hasRegular: hasRegular, ctxPct: ctxPct,
      maxSubPeak: maxSubPeak, maxSubPct: maxSubPct, mainCompactions: mainComp, subCompactions: subComp,
      totalCompactions: ctx.total_compactions !== undefined ? (Number(ctx.total_compactions) || 0) : (mainComp + subComp),
      totalCompactionTokens: Number(ctx.compaction_tokens) || 0
    };
  }

  function buildServerSubagentsVm(subs, totalDesc, stTotal, rawModels) {
    var activeSubs = subs.filter(function (s) { return (Number(s.requests) || 0) > 0 || (Number(s.total) || 0) > 0; });
    activeSubs.sort(function (a, b) { return (Number(b.total) || 0) - (Number(a.total) || 0); });
    var subItems = activeSubs.map(function (sc) {
      var sTot = Number(sc.total) || 0;
      var sCur = Number(sc.cur_ctx) || 0;
      var sLim = Number(sc.ctx_limit) || 0;
      var sJust = Boolean(sc.just_compacted);
      var sHasReg = sc.has_regular !== undefined ? Boolean(sc.has_regular) : (!sJust && sCur > 0);
      var sPeak = sc.peak_ctx !== undefined ? (Number(sc.peak_ctx) || 0) : sCur;
      var sAllPeak = sc.all_peak_ctx !== undefined ? (Number(sc.all_peak_ctx) || 0) : sPeak;
      var sPct = (!sJust && sc.ctx_pct !== null && sc.ctx_pct !== undefined && isFinite(Number(sc.ctx_pct)))
        ? Number(sc.ctx_pct)
        : ((!sJust && sHasReg && sLim > 0) ? (sCur / sLim) * 100 : null);
      return {
        convIdx: coerceIntIndex(sc.conv_idx, -1), id: sc.id ? String(sc.id) : '',
        title: sc.title || '(未命名子代理)', agent: sc.agent ? String(sc.agent) : '',
        depth: Number(sc.depth) || 1, mainModelIdx: coerceIntIndex(sc.main_model_idx, rawModels.indexOf(sc.main_model)),
        mainModelName: sc.main_model ? String(sc.main_model) : 'unknown',
        requests: Number(sc.requests) || 0, total: sTot, sharePct: stTotal > 0 ? (sTot / stTotal) * 100 : 0,
        ttftSamples: Number(sc.ttft_samples) || 0,
        p50Ttft: coercePosNumOrNull(sc.p50_ttft_s),
        p90Ttft: coercePosNumOrNull(sc.p90_ttft_s),
        avgTtft: coercePosNumOrNull(sc.avg_ttft_s),
        ctx: {
          justCompacted: sJust, currentCtx: sCur, peakCtx: sPeak, allPeakCtx: sAllPeak,
          ctxLimit: sLim, ctxPct: sPct, compactions: Number(sc.compactions) || 0,
          compactionTokens: Number(sc.compaction_tokens) || 0
        }
      };
    });
    return { totalDesc: totalDesc, inactiveCount: Math.max(0, totalDesc - activeSubs.length), items: subItems };
  }

  function buildServerDrawerMetaVm(conv, st, d, isRootView, isOrphanConv, hasSubs, hasData) {
    var firstTs = Number(st.first_ts !== undefined ? st.first_ts : conv.first_ts) || 0;
    var lastTs = Number(st.last_ts !== undefined ? st.last_ts : conv.last_ts) || 0;
    var timeRange = hasData && firstTs > 0
      ? (App.formatEpochLocal(firstTs, true) + ' ~ ' + App.formatEpochLocal(lastTs, true))
      : '当前筛选范围无记录';
    var parentLink = null;
    var rootLink = null;
    var orphanParentId = '';
    if (!isRootView) {
      var parentId = conv.parent ? String(conv.parent) : '';
      var rootId = conv.root_id ? String(conv.root_id) : (d.rootId || '');
      if (parentId) parentLink = { label: conv.parent_title || parentId, navId: parentId, navRollup: parentId === rootId };
      if (rootId && rootId !== parentId && rootId !== conv.id) rootLink = { label: conv.root_title || rootId, navId: rootId, navRollup: true };
    } else if (isOrphanConv && conv.parent) {
      orphanParentId = String(conv.parent);
    }
    return {
      workspace: conv.workspace || App.NO_WS,
      userMsgs: Number(st.user_msgs !== undefined ? st.user_msgs : conv.user_msgs) || 0,
      hasSubs: hasSubs, timeRange: timeRange,
      workspacePath: conv.workspace_path || conv.root_workspace_path || '无',
      parentLink: parentLink, rootLink: rootLink, orphanParentId: orphanParentId
    };
  }

  function buildServerModelsAndCost(modelList, rawModels, stTotal) {
    var costKeyFn = typeof App.getModelCostKey === 'function'
      ? App.getModelCostKey
      : function (idx, nm) { return idx >= 0 ? idx : ('name:' + String(nm || 'unknown')); };
    var indexed = modelList.map(function (mm, seqIdx) {
      var mIdx = coerceIntIndex(mm.model_idx, -1);
      var mName = String(mm.name || (rawModels[mIdx] || 'unknown'));
      return {
        raw: mm,
        modelIdx: mIdx,
        name: mName,
        costKey: mIdx >= 0 ? mIdx : ('row:' + seqIdx + ':' + mName),
        input: Number(mm.input) || 0,
        cache_read: Number(mm.cache_read) || 0,
        output: Number(mm.output) || 0,
        total: Number(mm.total) || 0
      };
    });
    var costRes = App.computePerModelCostSummary(indexed);
    var sortedM = indexed.slice().sort(function (x, y) { return y.total - x.total; });
    var items = sortedM.map(function (entry) {
      var mm = entry.raw;
      var mCost = costRes.perModelCost.get(entry.costKey) || costRes.perModelCost.get(costKeyFn(entry.modelIdx, entry.name));
      return {
        modelIdx: entry.modelIdx, name: entry.name, requests: Number(mm.requests) || 0,
        input: entry.input, cacheRead: entry.cache_read, output: entry.output,
        total: entry.total, sharePct: stTotal > 0 ? (entry.total / stTotal) * 100 : 0, costUsd: mCost ? mCost.total : null,
        ttftSamples: Number(mm.ttft_samples) || 0,
        p50Ttft: coercePosNumOrNull(mm.p50_ttft_s),
        p90Ttft: coercePosNumOrNull(mm.p90_ttft_s),
        avgTtft: coercePosNumOrNull(mm.avg_ttft_s)
      };
    });
    return { cost: costRes.cost, items: items };
  }

  function buildServerStatsVm(st, state, hasSubs, reqs, mainReq, subReq, stTotal) {
    var stInput = Number(st.input) || 0;
    var stCache = Number(st.cache_read) || 0;
    var stOutput = Number(st.output) || 0;
    var nonOut = stInput + stCache;
    return {
      hasSubs: hasSubs, total: stTotal, aggTotal: state.agg ? state.agg.totalTokens : stTotal,
      requests: reqs, mainRequests: mainReq, subRequests: subReq, input: stInput, cacheRead: stCache, output: stOutput,
      hitRateText: nonOut > 0 ? ((stCache / nonOut) * 100).toFixed(1) + '%' : '0.0%',
      weightedSpeed: (st.weighted_speed !== null && st.weighted_speed !== undefined) ? Number(st.weighted_speed) : null,
      p50Speed: (st.p50_speed !== null && st.p50_speed !== undefined) ? Number(st.p50_speed) : null,
      speedSamples: Number(st.speed_samples) || 0,
      ttftSamples: Number(st.ttft_samples) || 0,
      p50Ttft: coercePosNumOrNull(st.p50_ttft_s),
      p90Ttft: coercePosNumOrNull(st.p90_ttft_s),
      avgTtft: coercePosNumOrNull(st.avg_ttft_s)
    };
  }

  function buildServerDrawerViewModel(d) {
    var state = App.state;
    var detail = d.detail;
    if (!detail) return buildDrawerLoadingViewModel(d);

    var conv = detail.conv || {};
    var st = detail.stats || {};
    var subs = Array.isArray(detail.subagents) ? detail.subagents : [];
    var tl = detail.timeline || {};
    var isOrphanConv = conv.is_orphan !== undefined ? Boolean(conv.is_orphan) : Boolean(conv.is_subagent && conv.parent);
    var isRootView = Boolean(detail.rollup !== false && (!conv.is_subagent || isOrphanConv)) ||
      (Boolean(detail.rollup) && conv.id === conv.root_id);
    var totalDesc = Number(conv.descendant_count) || subs.length;
    var hasSubs = isRootView && totalDesc > 0;
    var reqs = Number(st.requests) || 0;
    var stTotal = Number(st.total) || ((Number(st.input) || 0) + (Number(st.cache_read) || 0) + (Number(st.output) || 0));
    var mainReq = Number(st.main_requests) || 0;
    var subReq = st.sub_requests !== undefined ? (Number(st.sub_requests) || 0) : Math.max(0, reqs - mainReq);
    var rawModels = (state.raw && Array.isArray(state.raw.models)) ? state.raw.models : [];
    var mc = buildServerModelsAndCost(Array.isArray(detail.models) ? detail.models : [], rawModels, stTotal);
    var mainTot = Number(st.main_total) || 0;
    var subTot = st.sub_total !== undefined ? (Number(st.sub_total) || 0) : Math.max(0, stTotal - mainTot);
    var tlTokens = Array.isArray(tl.tokens) ? tl.tokens : [];
    var tlSpeeds = Array.isArray(tl.speeds) ? tl.speeds : [];
    var tlTtfts = Array.isArray(tl.ttfts) ? tl.ttfts : [];

    return {
      loadingState: false, loadingError: '',
      backBtn: { hidden: isRootView, text: '返回主会话', title: '返回主会话' + (conv.root_title ? ('：' + conv.root_title) : '') },
      badges: App.buildDrawerBadges(isRootView, isOrphanConv, hasSubs, totalDesc, Number(conv.depth) || 0, conv.agent),
      title: conv.title || '(未命名会话)', convId: conv.id || d.convId || '',
      meta: buildServerDrawerMetaVm(conv, st, d, isRootView, isOrphanConv, hasSubs, reqs > 0),
      stats: buildServerStatsVm(st, state, hasSubs, reqs, mainReq, subReq, stTotal),
      cost: reqs > 0 ? Object.assign({ hasSubs: hasSubs }, mc.cost) : null,
      context: buildServerDrawerContextVm(detail.context || {}, subs, hasSubs),
      split: hasSubs ? { mainTotal: mainTot, subTotal: subTot, mainRequests: mainReq, subRequests: subReq, totalDesc: totalDesc } : null,
      subagents: hasSubs ? buildServerSubagentsVm(subs, totalDesc, stTotal, rawModels) : null,
      models: { hasSubs: hasSubs, items: mc.items },
      tools: typeof App.normalizeServerToolsSummary === 'function' ? App.normalizeServerToolsSummary(detail.tools) : null,
      chartItems: {
        labels: Array.isArray(tl.labels) ? tl.labels : [], values: tlTokens, speeds: tlSpeeds,
        ttfts: tlTtfts,
        durs: Array.isArray(tl.durations) ? tl.durations : [], validCount: App.countValidSpeedSamples(tlSpeeds),
        ttftValidCount: typeof App.countValidTtftSamples === 'function' ? App.countValidTtftSamples(tlTtfts) : 0,
        count: Number(tl.count) || tlTokens.length, hasSubs: hasSubs
      }
    };
  }

  function setDrawerLoadingUI(loading) {
    var state = App.state;
    var dom = App.dom;
    state.drawerLoading = Boolean(loading);
    if (dom && dom.drawerBody) {
      dom.drawerBody.classList.toggle('is-loading', state.drawerLoading);
      dom.drawerBody.setAttribute('aria-busy', state.drawerLoading ? 'true' : 'false');
    }
  }

  function renderServerDrawerContent() {
    if (typeof App.renderDrawerContent === 'function') App.renderDrawerContent();
  }

  function syncResolvedServerDrawerIds(state, detail, targetId, targetRollup) {
    if (!detail || !detail.conv) return;
    var resolvedRootId = detail.conv.root_id
      ? String(detail.conv.root_id)
      : (detail.conv.id ? String(detail.conv.id) : '');
    if (resolvedRootId) state.drawer.rootId = resolvedRootId;
    if (targetRollup && resolvedRootId && state.drawer.convId !== resolvedRootId) {
      state.drawer.convId = resolvedRootId;
      if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    }
    if (!targetRollup && !state.drawerLastSubId) state.drawerLastSubId = targetId;
    state.drawer.convIdx = coerceIntIndex(detail.conv.conv_idx, state.drawer.convIdx);
    state.drawer.rootIdx = coerceIntIndex(detail.conv.root_idx, state.drawer.rootIdx);
  }

  function applyDrawerFocusAfterLoad(dom, state, focusTarget) {
    if (!focusTarget) return;
    var elFocus = null;
    if (focusTarget === 'sub' && state.drawerLastSubId && dom.drawerSubList) {
      elFocus = dom.drawerSubList.querySelector('.drawer-sub-row[data-sub-id="' + safeCssEscape(state.drawerLastSubId) + '"]');
      if (elFocus && typeof elFocus.scrollIntoView === 'function') elFocus.scrollIntoView({ block: 'nearest' });
    }
    if (!elFocus) elFocus = (dom.drawerBackBtn && !dom.drawerBackBtn.hidden) ? dom.drawerBackBtn : dom.drawerCloseBtn;
    if (elFocus) elFocus.focus();
  }

  function handleServerDrawerError(err, state, reqSeq, targetId, targetRollup) {
    if (App.isAbortError && App.isAbortError(err)) return;
    if (reqSeq !== drawerReqSeq || !state.drawer || state.drawer.convId !== targetId || (state.drawer.rollup !== false) !== targetRollup) {
      return;
    }
    setDrawerLoadingUI(false);
    if (err && err.status === 404) {
      if (typeof App.closeDrawer === 'function') App.closeDrawer();
      if (typeof App.showToast === 'function') App.showToast('该会话在最新数据中已不存在', true);
      return;
    }
    if (state.drawer.detail && state.drawer.detail.conv && state.drawer.detail.conv.title) {
      state.drawer.titleHint = state.drawer.detail.conv.title;
    }
    state.drawer.detail = null;
    state.drawer.loading = false;
    state.drawer.error = '加载会话详情失败：' + ((err && err.message) || '网络错误');
    if (typeof App.renderDrawerContent === 'function') App.renderDrawerContent();
    if (typeof App.showToast === 'function') App.showToast(state.drawer.error, true);
  }

  function refreshServerDrawer(opts, focusTarget) {
    var state = App.state;
    var dom = App.dom;
    var d = state.drawer;
    if (!d || !d.convId || !App.ApiClient) return Promise.resolve();
    var targetId = d.convId;
    var targetRollup = d.rollup !== false;
    var reqSeq = ++drawerReqSeq;
    d.loading = true;
    d.error = '';
    setDrawerLoadingUI(true);

    return App.ApiClient.fetchConversationDetail(targetId, targetRollup, opts).then(function (detail) {
      if (reqSeq !== drawerReqSeq || !state.drawer ||
          state.drawer.convId !== targetId || (state.drawer.rollup !== false) !== targetRollup) {
        return;
      }
      setDrawerLoadingUI(false);
      state.drawer.loading = false;
      state.drawer.error = '';
      state.drawer.detail = detail;
      syncResolvedServerDrawerIds(state, detail, targetId, targetRollup);
      if (typeof App.renderDrawerContent === 'function') App.renderDrawerContent();
      if (typeof App.syncTableActiveRow === 'function') App.syncTableActiveRow();
      applyDrawerFocusAfterLoad(dom, state, focusTarget);
    }, function (err) {
      handleServerDrawerError(err, state, reqSeq, targetId, targetRollup);
    });
  }

  function navigateDrawerToServer(convId, rollup, focusTarget) {
    var state = App.state;
    var dom = App.dom;
    if (!state.drawer || !convId) return;
    var prevRootId = state.drawer.rootId || (rollup ? String(convId) : '');
    state.drawer = {
      convId: String(convId),
      rootId: rollup ? String(convId) : prevRootId,
      rollup: Boolean(rollup),
      convIdx: -1,
      rootIdx: -1,
      titleHint: '正在加载会话详情…',
      detail: null,
      loading: true,
      error: ''
    };
    if (typeof App.renderDrawerContent === 'function') App.renderDrawerContent();
    if (dom.drawerBody) dom.drawerBody.scrollTop = 0;
    if (typeof App.syncTableActiveRow === 'function') App.syncTableActiveRow();
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    refreshServerDrawer(null, focusTarget);
  }

  App.buildDrawerLoadingViewModel = buildDrawerLoadingViewModel;
  App.buildServerDrawerViewModel = buildServerDrawerViewModel;
  App.setDrawerLoadingUI = setDrawerLoadingUI;
  App.renderServerDrawerContent = renderServerDrawerContent;
  App.refreshServerDrawer = refreshServerDrawer;
  App.navigateDrawerToServer = navigateDrawerToServer;
})(typeof window !== 'undefined' ? window : globalThis);
