/* Antigravity Token Dashboard - Shared Drawer ViewModel Helpers & Client ViewModel Builder */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function convTitle(idx) {
    var cv = App.state.raw && App.state.raw.conversations[idx];
    return cv && cv.title ? String(cv.title) : '(未命名会话)';
  }

  function isValidSpeedSample(v) {
    return v !== null && v !== undefined && v !== '' && typeof v !== 'boolean' && isFinite(Number(v)) && Number(v) >= 0;
  }

  function countValidSpeedSamples(speeds) {
    if (!Array.isArray(speeds)) return 0;
    var cnt = 0;
    for (var i = 0; i < speeds.length; i++) {
      if (isValidSpeedSample(speeds[i])) cnt += 1;
    }
    return cnt;
  }

  function mainModelOf(modelsMap) {
    var best = -1;
    var bestVal = -1;
    modelsMap.forEach(function (val, mIdx) {
      if (val > bestVal) {
        bestVal = val;
        best = mIdx;
      }
    });
    return best;
  }

  function buildDrawerBadges(isRootView, isOrphan, hasSubs, totalDesc, depth, agent) {
    var badges = [];
    if (isRootView) {
      if (isOrphan) badges.push({ cls: 'badge-subagent', text: '子代理', title: '父会话不在当前数据中' });
      if (hasSubs) badges.push({ cls: 'badge-subcount', text: '含 ' + App.fmtFull(totalDesc) + ' 个子代理' });
    } else {
      badges.push({ cls: 'badge-subagent', text: '子代理' });
      if (depth > 1) badges.push({ cls: 'badge-agent', text: '第 ' + App.fmtFull(depth) + ' 层' });
    }
    if (agent) badges.push({ cls: 'badge-agent', text: String(agent) });
    return badges;
  }

  function computePerModelCostSummary(entries) {
    var input = 0;
    var cache = 0;
    var output = 0;
    var total = 0;
    var saved = 0;
    var perModelCost = new Map();
    for (var i = 0; i < entries.length; i++) {
      var e = entries[i];
      var price = App.getEffectiveModelPrice(e.name);
      var c = App.calcModelCostUsd(e.input, e.cache_read, e.output, price);
      perModelCost.set(e.modelIdx, c);
      input += c.input;
      cache += c.cache;
      output += c.output;
      total += c.total;
      saved += c.saved;
    }
    var gross = total + saved;
    return {
      perModelCost: perModelCost,
      cost: {
        input: input,
        cache: cache,
        output: output,
        total: total,
        saved: saved,
        gross: gross,
        savePct: gross > 0 ? (saved / gross) * 100 : 0
      }
    };
  }

  function collectDrawerData(viewIdx, rootIdx) {
    var state = App.state;
    var isRootView = viewIdx === rootIdx;
    var members = isRootView ? [rootIdx].concat(state.rootDescendants[rootIdx] || []) : [viewIdx];
    var records = state.raw.records;
    var bounds = App.getActiveTimeBounds();
    var selectedModels = state.selectedModels;
    var wsOk = state.selectedWorkspaces.has(state.convWs[viewIdx]);

    var items = [];
    if (wsOk) {
      for (var m = 0; m < members.length; m++) {
        var list = state.convRecIdx[members[m]];
        if (!list) continue;
        for (var k = 0; k < list.length; k++) {
          var ri = list[k];
          var ts = state.recTs[ri];
          if (ts < bounds.startTs || ts >= bounds.endTsExcl) continue;
          var rec = records[ri];
          if (!selectedModels.has(rec[2])) continue;
          var inp = Number(rec[3]) || 0;
          var cache = Number(rec[4]) || 0;
          var out = Number(rec[5]) || 0;
          var rawDur = Number(rec[6]);
          items.push({
            ts: ts,
            seq: ri,
            conv: members[m],
            model: rec[2],
            inp: inp,
            cache: cache,
            out: out,
            total: inp + cache + out,
            dur: (rawDur > 0 && isFinite(rawDur)) ? rawDur : 0
          });
        }
      }
    }
    items.sort(function (a, b) { return a.ts - b.ts || a.seq - b.seq; });

    var overall = App.newStat(items.length ? items[0].ts : 0);
    var perModel = new Map();
    var perConv = new Map();
    var speeds = [];
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      App.addToStat(overall, it.ts, it.inp, it.cache, it.out, it.total, it.dur);
      if (it.dur > 0) speeds.push(it.out / it.dur);

      var ms = perModel.get(it.model);
      if (!ms) {
        ms = { requests: 0, input: 0, cache_read: 0, output: 0, total: 0 };
        perModel.set(it.model, ms);
      }
      ms.requests += 1;
      ms.input += it.inp;
      ms.cache_read += it.cache;
      ms.output += it.out;
      ms.total += it.total;

      var cs = perConv.get(it.conv);
      if (!cs) {
        cs = App.newStat(it.ts);
        cs.models = new Map();
        perConv.set(it.conv, cs);
      }
      App.addToStat(cs, it.ts, it.inp, it.cache, it.out, it.total, it.dur);
      cs.models.set(it.model, (cs.models.get(it.model) || 0) + it.total);
    }

    var userMsgs = 0;
    for (var u = 0; u < members.length; u++) {
      var mc = state.raw.conversations[members[u]];
      userMsgs += mc ? (Number(mc.user_msgs) || 0) : 0;
    }

    var models = state.raw.models || [];
    var costEntries = [];
    perModel.forEach(function (ms, mIdx) {
      costEntries.push({ modelIdx: mIdx, name: models[mIdx], input: ms.input, cache_read: ms.cache_read, output: ms.output });
    });
    var costRes = computePerModelCostSummary(costEntries);

    return {
      isRootView: isRootView,
      members: members,
      items: items,
      overall: overall,
      perModel: perModel,
      perModelCost: costRes.perModelCost,
      cost: costRes.cost,
      perConv: perConv,
      tools: typeof App.collectClientConvTools === 'function'
        ? App.collectClientConvTools(members, rootIdx, bounds, selectedModels, wsOk)
        : null,
      p50: App.calcPercentile(App.sortNumeric(speeds), 0.5),
      userMsgs: userMsgs
    };
  }

  function buildClientContextModel(viewIdx, hasSubs, descendants) {
    var selfCtx = App.getConvContextStats(viewIdx);
    var subCtxMap = new Map();
    var subCompactions = 0;
    var subCompTokens = 0;
    var maxSubPeak = 0;
    var maxSubPct = null;

    if (hasSubs) {
      for (var i = 0; i < descendants.length; i++) {
        var subIdx = descendants[i];
        var sc = App.getConvContextStats(subIdx);
        subCtxMap.set(subIdx, sc);
        subCompactions += sc.compactions;
        subCompTokens += sc.compactionTokens;
        var sp = Math.max(sc.peakCtx, sc.allPeakCtx);
        if (sp > maxSubPeak) maxSubPeak = sp;
        if (sc.ctxPct !== null && (maxSubPct === null || sc.ctxPct > maxSubPct)) {
          maxSubPct = sc.ctxPct;
        }
      }
    }

    return {
      subCtxMap: subCtxMap,
      ctxVm: {
        hasSubs: hasSubs,
        justCompacted: Boolean(selfCtx.justCompacted),
        currentCtx: selfCtx.currentCtx,
        peakCtx: selfCtx.peakCtx,
        allPeakCtx: selfCtx.allPeakCtx,
        ctxLimit: selfCtx.ctxLimit,
        hasRegular: Boolean(selfCtx.hasRegular),
        ctxPct: selfCtx.ctxPct,
        maxSubPeak: maxSubPeak,
        maxSubPct: maxSubPct,
        mainCompactions: selfCtx.compactions,
        subCompactions: subCompactions,
        totalCompactions: hasSubs ? (selfCtx.compactions + subCompactions) : selfCtx.compactions,
        totalCompactionTokens: hasSubs ? (selfCtx.compactionTokens + subCompTokens) : selfCtx.compactionTokens
      }
    };
  }

  function buildClientDrawerViewModel(d) {
    var state = App.state;
    var conversations = state.raw.conversations;
    var conv = conversations[d.viewIdx];
    if (!conv) return null;

    var models = state.raw.models;
    var data = collectDrawerData(d.viewIdx, d.rootIdx);
    var isRootView = data.isRootView;
    var descendants = state.rootDescendants[d.rootIdx] || [];
    var hasSubs = isRootView && descendants.length > 0;
    var ov = data.overall;
    var hasData = data.items.length > 0;

    var rootConv = conversations[d.rootIdx] || {};
    var timeRange = hasData && ov.first_ts > 0
      ? App.formatEpochLocal(ov.first_ts, true) + ' ~ ' + App.formatEpochLocal(ov.last_ts, true)
      : '当前筛选范围无记录';
    var parentLink = null;
    var rootLink = null;
    var orphanParentId = '';
    if (!isRootView) {
      var pIdx = state.convParent ? state.convParent[d.viewIdx] : -1;
      if (pIdx >= 0) parentLink = { label: convTitle(pIdx), navIdx: pIdx };
      if (pIdx !== d.rootIdx) rootLink = { label: convTitle(d.rootIdx), navIdx: d.rootIdx };
    } else if (state.convOrphanSub && state.convOrphanSub[d.viewIdx] && conv.parent) {
      orphanParentId = String(conv.parent);
    }

    var mainOwn = data.perConv.get(d.rootIdx);
    var mainReq = mainOwn ? mainOwn.requests : 0;
    var subReq = Math.max(0, ov.requests - mainReq);
    var nonOut = ov.input + ov.cache_read;
    var ctxBuilt = buildClientContextModel(d.viewIdx, hasSubs, descendants);

    var splitVm = null;
    var subagentsVm = null;
    if (hasSubs) {
      var mainTot = mainOwn ? mainOwn.total : 0;
      splitVm = { mainTotal: mainTot, subTotal: Math.max(0, ov.total - mainTot), mainRequests: mainReq, subRequests: subReq, totalDesc: descendants.length };
      var active = [];
      var inactiveCount = 0;
      for (var si = 0; si < descendants.length; si++) {
        var st = data.perConv.get(descendants[si]);
        if (st) active.push({ idx: descendants[si], st: st });
        else inactiveCount += 1;
      }
      active.sort(function (a, b) { return b.st.total - a.st.total; });
      var subItems = active.map(function (a) {
        var sc = conversations[a.idx] || {};
        var mIdx = mainModelOf(a.st.models);
        var sCtx = ctxBuilt.subCtxMap.get(a.idx) || null;
        return {
          convIdx: a.idx,
          id: sc.id ? String(sc.id) : '',
          title: sc.title || '(未命名子代理)',
          agent: sc.agent ? String(sc.agent) : '',
          depth: state.convDepth[a.idx] || 1,
          mainModelIdx: mIdx,
          mainModelName: mIdx >= 0 ? String(models[mIdx] || 'unknown') : 'unknown',
          requests: a.st.requests,
          total: a.st.total,
          sharePct: ov.total > 0 ? (a.st.total / ov.total) * 100 : 0,
          ctx: sCtx
            ? {
                justCompacted: Boolean(sCtx.justCompacted),
                currentCtx: sCtx.currentCtx,
                peakCtx: sCtx.peakCtx,
                allPeakCtx: sCtx.allPeakCtx,
                ctxLimit: sCtx.ctxLimit,
                ctxPct: sCtx.ctxPct,
                compactions: sCtx.compactions,
                compactionTokens: sCtx.compactionTokens
              }
            : null
        };
      });
      subagentsVm = { totalDesc: descendants.length, inactiveCount: inactiveCount, items: subItems };
    }

    var mList = [];
    data.perModel.forEach(function (st, idx) {
      var mCost = data.perModelCost ? data.perModelCost.get(idx) : null;
      mList.push({
        modelIdx: idx,
        name: String(models[idx] || 'unknown'),
        requests: st.requests,
        input: st.input,
        cacheRead: st.cache_read,
        output: st.output,
        total: st.total,
        sharePct: ov.total > 0 ? (st.total / ov.total) * 100 : 0,
        costUsd: mCost ? mCost.total : null
      });
    });
    mList.sort(function (x, y) { return y.total - x.total; });

    var n = data.items.length;
    var labels = new Array(n);
    var values = new Array(n);
    var speeds = new Array(n);
    var durs = new Array(n);
    var pad2 = App.pad2;
    for (var j = 0; j < n; j++) {
      var item = data.items[j];
      var dt = new Date(item.ts * 1000);
      var when = isNaN(dt.getTime())
        ? '时间未知'
        : (pad2(dt.getMonth() + 1) + '-' + pad2(dt.getDate()) + ' ' + pad2(dt.getHours()) + ':' + pad2(dt.getMinutes()));
      labels[j] = '#' + (j + 1) + ' ' + when + (hasSubs && item.conv !== d.rootIdx ? ' · 子代理' : '');
      values[j] = item.total;
      if (item.dur > 0) {
        speeds[j] = item.out / item.dur;
        durs[j] = item.dur;
      } else {
        speeds[j] = null;
        durs[j] = 0;
      }
    }

    return {
      loadingState: false,
      loadingError: '',
      backBtn: { hidden: isRootView, text: '返回主会话', title: '返回主会话：' + convTitle(d.rootIdx) },
      badges: buildDrawerBadges(isRootView, Boolean(state.convOrphanSub[d.viewIdx]), hasSubs, descendants.length, state.convDepth[d.viewIdx], conv.agent),
      title: conv.title || '(未命名会话)',
      convId: conv.id || '',
      meta: {
        workspace: state.convWs[d.viewIdx] || App.NO_WS,
        userMsgs: data.userMsgs,
        hasSubs: hasSubs,
        timeRange: timeRange,
        workspacePath: conv.workspace_path || rootConv.workspace_path || '无',
        parentLink: parentLink,
        rootLink: rootLink,
        orphanParentId: orphanParentId
      },
      stats: {
        hasSubs: hasSubs,
        total: ov.total,
        aggTotal: state.agg ? state.agg.totalTokens : ov.total,
        requests: ov.requests,
        mainRequests: mainReq,
        subRequests: subReq,
        input: ov.input,
        cacheRead: ov.cache_read,
        output: ov.output,
        hitRateText: nonOut > 0 ? ((ov.cache_read / nonOut) * 100).toFixed(1) + '%' : '0.0%',
        weightedSpeed: ov.validDurSum > 0 ? ov.validOutSum / ov.validDurSum : null,
        p50Speed: data.p50,
        speedSamples: ov.speedSamples
      },
      cost: hasData && data.cost ? Object.assign({ hasSubs: hasSubs }, data.cost) : null,
      context: ctxBuilt.ctxVm,
      split: splitVm,
      subagents: subagentsVm,
      models: { hasSubs: hasSubs, items: mList },
      tools: data.tools || null,
      chartItems: {
        labels: labels,
        values: values,
        speeds: speeds,
        durs: durs,
        validCount: countValidSpeedSamples(speeds),
        count: n,
        hasSubs: hasSubs
      }
    };
  }

  App.convTitle = convTitle;
  App.isValidSpeedSample = isValidSpeedSample;
  App.countValidSpeedSamples = countValidSpeedSamples;
  App.mainModelOf = mainModelOf;
  App.buildDrawerBadges = buildDrawerBadges;
  App.computePerModelCostSummary = computePerModelCostSummary;
  App.collectDrawerData = collectDrawerData;
  App.buildClientContextModel = buildClientContextModel;
  App.buildClientDrawerViewModel = buildClientDrawerViewModel;
})(typeof window !== 'undefined' ? window : globalThis);
