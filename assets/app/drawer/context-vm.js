/* Antigravity Token Dashboard - Shared Drawer ViewModel Primitives & Cost Builders */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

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

  function isValidTtftSample(v) {
    return v !== null && v !== undefined && v !== '' && typeof v !== 'boolean' && isFinite(Number(v)) && Number(v) > 0;
  }

  function countValidTtftSamples(ttfts) {
    if (!Array.isArray(ttfts)) return 0;
    var cnt = 0;
    for (var i = 0; i < ttfts.length; i++) {
      if (isValidTtftSample(ttfts[i])) cnt += 1;
    }
    return cnt;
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

  function getModelCostKey(modelIdx, name) {
    return (typeof modelIdx === 'number' && isFinite(modelIdx) && modelIdx >= 0)
      ? modelIdx
      : ('name:' + String(name || 'unknown'));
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
      var key = e.costKey !== undefined ? e.costKey : getModelCostKey(e.modelIdx, e.name);
      perModelCost.set(key, c);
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

  App.isValidSpeedSample = isValidSpeedSample;
  App.countValidSpeedSamples = countValidSpeedSamples;
  App.isValidTtftSample = isValidTtftSample;
  App.countValidTtftSamples = countValidTtftSamples;
  App.buildDrawerBadges = buildDrawerBadges;
  App.getModelCostKey = getModelCostKey;
  App.computePerModelCostSummary = computePerModelCostSummary;
})(typeof window !== 'undefined' ? window : globalThis);
