/* Antigravity Token Dashboard - Payload Validation, Conversation Tree & Context Stats */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  function validateTokenData(data) {
    if (!data || typeof data !== 'object') return '数据不是 JSON 对象';
    if (!Array.isArray(data.models) || !Array.isArray(data.conversations) || !Array.isArray(data.records)) {
      return '缺少 models / conversations / records 数组';
    }
    var nConv = data.conversations.length;
    var nModel = data.models.length;
    for (var c = 0; c < nConv; c++) {
      var cv = data.conversations[c];
      if (cv !== null && cv !== undefined && typeof cv !== 'object') {
        return '第 ' + (c + 1) + ' 个会话结构无效';
      }
    }
    var recs = data.records;
    for (var i = 0; i < recs.length; i++) {
      var r = recs[i];
      if (!Array.isArray(r) || r.length < 6) {
        return '第 ' + (i + 1) + ' 条记录结构无效（应为 [ts, convIdx, modelIdx, input, cache, output, dur]）';
      }
      var ci = r[1];
      var mi = r[2];
      if (typeof ci !== 'number' || ci !== Math.floor(ci) || ci < 0 || ci >= nConv) {
        return '第 ' + (i + 1) + ' 条记录的会话索引越界';
      }
      if (typeof mi !== 'number' || mi !== Math.floor(mi) || mi < 0 || mi >= nModel) {
        return '第 ' + (i + 1) + ' 条记录的模型索引越界';
      }
    }
    return '';
  }

  function isValidTokenData(data) {
    return validateTokenData(data) === '';
  }

  function buildConversationTree(conversations) {
    var n = conversations.length;
    var idById = new Map();
    for (var i = 0; i < n; i++) {
      var cv = conversations[i];
      if (cv && cv.id !== undefined && cv.id !== null && cv.id !== '') {
        var key = String(cv.id);
        if (!idById.has(key)) idById.set(key, i);
      }
    }

    var parent = new Int32Array(n).fill(-1);
    var orphan = new Uint8Array(n);
    for (var c = 0; c < n; c++) {
      var conv = conversations[c];
      var pid = conv && conv.parent ? String(conv.parent) : '';
      if (!pid) continue;
      // D3-FE：仅当确认为子代理（带 agent 标识，或无人类用户输入消息）时才合并到父会话，防止人类 @[Quote] / 分支对话被误吞并
      var isSubagentConv = Boolean(conv.agent) || !(Number(conv.user_msgs) > 0);
      if (!isSubagentConv) continue;
      var pIdx = idById.has(pid) ? idById.get(pid) : -1;
      if (pIdx >= 0 && pIdx !== c) {
        parent[c] = pIdx;
      } else {
        orphan[c] = 1;
      }
    }

    var root = new Int32Array(n).fill(-1);
    var depth = new Int32Array(n);
    var stamp = new Int32Array(n);
    var walkId = 0;
    for (var s = 0; s < n; s++) {
      if (root[s] !== -1) continue;
      walkId += 1;
      var path = [];
      var cur = s;
      while (cur !== -1 && root[cur] === -1 && stamp[cur] !== walkId) {
        stamp[cur] = walkId;
        path.push(cur);
        cur = parent[cur];
      }
      if (cur !== -1 && root[cur] === -1) {
        // 检测到环：在重复节点处断开，使其成为根（按孤立子代理展示），然后重算本轮
        parent[cur] = -1;
        orphan[cur] = 1;
        s -= 1;
        continue;
      }
      var last = path.length - 1;
      var rootIdx;
      var baseDepth;
      if (cur === -1) {
        rootIdx = path[last];
        root[rootIdx] = rootIdx;
        depth[rootIdx] = 0;
        last -= 1;
        baseDepth = 0;
      } else {
        rootIdx = root[cur];
        baseDepth = depth[cur];
      }
      for (var k = last; k >= 0; k--) {
        baseDepth += 1;
        root[path[k]] = rootIdx;
        depth[path[k]] = baseDepth;
      }
    }

    var descendants = new Array(n);
    for (var d = 0; d < n; d++) {
      if (root[d] !== d) {
        var r = root[d];
        if (!descendants[r]) descendants[r] = [];
        descendants[r].push(d);
      }
    }

    return {
      idById: idById,
      parent: parent,
      root: root,
      depth: depth,
      orphan: orphan,
      descendants: descendants
    };
  }

  // 基于完整会话记录（不受日期/模型筛选裁剪）计算上下文占用与压缩统计
  // D1/D2/D7：排除 kind===1（压缩）与 kind===2（浏览器子代理）对主会话上下文的污染，识别刚完成压缩状态
  function getConvContextStats(convIdx) {
    var conv = state.raw && state.raw.conversations ? (state.raw.conversations[convIdx] || {}) : {};
    var records = state.raw ? state.raw.records : [];
    var list = state.convRecIdx[convIdx] || [];
    var ccIdx = state.ccModelIdx;
    var recKind = state.recKind;

    var latestRegTs = -Infinity;
    var latestRegSeq = -1;
    var latestRegCtx = 0;
    var regPeakCtx = 0;

    var latestCompTs = -Infinity;
    var latestCompSeq = -1;
    var compPeakCtx = 0;
    var ccRecCount = 0;
    var compactionTokens = 0;

    for (var i = 0; i < list.length; i++) {
      var ri = list[i];
      var rec = records[ri];
      if (!rec) continue;
      var ts = state.recTs[ri];
      var inp = Number(rec[3]) || 0;
      var cache = Number(rec[4]) || 0;
      var out = Number(rec[5]) || 0;
      var promptCtx = inp + cache;
      var kind = recKind ? recKind[ri] : (ccIdx >= 0 && rec[2] === ccIdx ? 1 : 0);

      if (kind === 1) {
        ccRecCount += 1;
        compactionTokens += inp + cache + out;
        if (promptCtx > compPeakCtx) compPeakCtx = promptCtx;
        if (ts > latestCompTs || (ts === latestCompTs && ri > latestCompSeq)) {
          latestCompTs = ts;
          latestCompSeq = ri;
        }
      } else if (kind === 2) {
        // 浏览器子代理使用独立短上下文，不计入主对话上下文占用与峰值
        continue;
      } else {
        if (promptCtx > regPeakCtx) regPeakCtx = promptCtx;
        if (ts > latestRegTs || (ts === latestRegTs && ri > latestRegSeq)) {
          latestRegTs = ts;
          latestRegSeq = ri;
          latestRegCtx = promptCtx;
        }
      }
    }

    var hasRecords = list.length > 0;
    var hasRegular = latestRegSeq >= 0;
    // D7：若最后一次压缩晚于（或同秒且序号靠后于）最后一次常规回合，则当前刚完成压缩、等待新回合
    var justCompacted = latestCompSeq >= 0 && (
      !hasRegular ||
      latestCompTs > latestRegTs ||
      (latestCompTs === latestRegTs && latestCompSeq > latestRegSeq)
    );
    var currentCtx = (!justCompacted && hasRegular) ? latestRegCtx : 0;
    var allPeakCtx = Math.max(regPeakCtx, compPeakCtx);
    var peakCtx = regPeakCtx > 0 ? regPeakCtx : allPeakCtx;
    var rawLimit = Number(conv.ctx_limit);
    var ctxLimit = (isFinite(rawLimit) && rawLimit > 0) ? Math.round(rawLimit) : 0;
    var ctxPct = (!justCompacted && hasRegular && ctxLimit > 0) ? (currentCtx / ctxLimit) * 100 : null;
    var compactions = (typeof conv.compactions === 'number' && isFinite(conv.compactions) && conv.compactions >= 0)
      ? Math.max(Math.round(conv.compactions), ccRecCount)
      : ccRecCount;

    return {
      hasRecords: hasRecords,
      hasRegular: hasRegular,
      justCompacted: justCompacted,
      currentCtx: currentCtx,
      peakCtx: peakCtx,
      allPeakCtx: allPeakCtx,
      ctxLimit: ctxLimit,
      ctxPct: ctxPct,
      compactions: compactions,
      compactionTokens: compactionTokens
    };
  }

  App.validateTokenData = validateTokenData;
  App.isValidTokenData = isValidTokenData;
  App.buildConversationTree = buildConversationTree;
  App.getConvContextStats = getConvContextStats;
})(typeof window !== 'undefined' ? window : globalThis);
