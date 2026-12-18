/* Antigravity Token Dashboard - Tool Classification, Client Aggregation & Server Adapter */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var TOOL_CATEGORY_DEFS = [
    { key: 'exec', label: '命令执行', darkColor: '#f2ba50', lightColor: '#f2ba50' },
    { key: 'read', label: '文件读取', darkColor: '#2dd3c0', lightColor: '#2dd3c0' },
    { key: 'edit', label: '文件编辑', darkColor: '#35d298', lightColor: '#35d298' },
    { key: 'web', label: '网络与浏览器', darkColor: '#51b7fe', lightColor: '#51b7fe' },
    { key: 'agent', label: '多代理协作', darkColor: '#f4727e', lightColor: '#f4727e' },
    { key: 'plan', label: '任务与规划', darkColor: '#a58bf9', lightColor: '#a58bf9' },
    { key: 'mcp', label: 'MCP 与插件', darkColor: '#ea8ad2', lightColor: '#dd74c2' },
    { key: 'other', label: '其他工具', darkColor: '#8f96a6', lightColor: '#71717a' }
  ];

  var TOOL_CATEGORY_BY_KEY = {};
  for (var ci = 0; ci < TOOL_CATEGORY_DEFS.length; ci++) {
    TOOL_CATEGORY_BY_KEY[TOOL_CATEGORY_DEFS[ci].key] = TOOL_CATEGORY_DEFS[ci];
  }

  var EXACT_TOOL_CATEGORY = {
    run_command: 'exec',
    command_status: 'exec',
    send_command_input: 'exec',
    read_terminal: 'exec',
    read_file: 'read',
    view_file: 'read',
    view_file_outline: 'read',
    view_code_item: 'read',
    list_dir: 'read',
    find_by_name: 'read',
    grep_search: 'read',
    read_resource: 'read',
    list_resources: 'read',
    edit_file: 'edit',
    write_file: 'edit',
    write_to_file: 'edit',
    replace_file_content: 'edit',
    multi_replace_file_content: 'edit',
    search_web: 'web',
    read_url_content: 'web',
    browser_subagent: 'web',
    open_browser_url: 'web',
    invoke_subagent: 'agent',
    define_subagent: 'agent',
    manage_subagents: 'agent',
    send_message: 'agent',
    swarm: 'agent',
    read_board: 'agent',
    post_message: 'agent',
    swarm_wait: 'agent',
    update_focus: 'plan',
    update_steps: 'plan',
    manage_task: 'plan',
    schedule: 'plan',
    enter_plan_mode: 'plan',
    exit_plan_mode: 'plan',
    ask_question: 'plan',
    task_boundary: 'plan',
    notify_user: 'plan',
    finish: 'plan',
    call_mcp_tool: 'mcp',
    list_plugin_accounts: 'mcp',
    search_marketplace: 'mcp',
    run_workflow: 'mcp'
  };

  function getToolCategory(toolName) {
    var raw = String(toolName || '').trim().toLowerCase();
    var key = EXACT_TOOL_CATEGORY[raw] || '';
    if (!key) {
      if (raw.indexOf('mcp') !== -1 || raw.indexOf('plugin') !== -1) key = 'mcp';
      else if (raw.indexOf('browser') !== -1 || raw.indexOf('web') !== -1 || raw.indexOf('url') !== -1) key = 'web';
      else if (raw.indexOf('command') !== -1 || raw.indexOf('terminal') !== -1 || raw.indexOf('shell') !== -1) key = 'exec';
      else if (raw.indexOf('subagent') !== -1 || raw.indexOf('swarm') !== -1 || raw.indexOf('message') !== -1) key = 'agent';
      else if (raw.indexOf('write') !== -1 || raw.indexOf('edit') !== -1 || raw.indexOf('replace') !== -1) key = 'edit';
      else if (raw.indexOf('read') !== -1 || raw.indexOf('view') !== -1 || raw.indexOf('grep') !== -1 || raw.indexOf('find') !== -1 || raw.indexOf('list') !== -1) key = 'read';
      else key = 'other';
    }
    var def = TOOL_CATEGORY_BY_KEY[key] || TOOL_CATEGORY_BY_KEY.other;
    var isLight = typeof App.getTheme === 'function' && App.getTheme() === 'light';
    return {
      key: def.key,
      label: def.label,
      color: isLight ? def.lightColor : def.darkColor
    };
  }

  function createEmptyToolsSummary() {
    return {
      totalCalls: 0,
      okCalls: 0,
      errorCalls: 0,
      cancelledCalls: 0,
      otherCalls: 0,
      successRate: null,
      totalDurSec: 0,
      avgDurSec: null,
      totalTokens: 0,
      input: 0,
      cacheRead: 0,
      output: 0,
      activeTools: 0,
      activeConvs: 0,
      mainCalls: 0,
      subCalls: 0,
      items: []
    };
  }

  function normalizeServerToolsSummary(raw) {
    if (!raw || typeof raw !== 'object') return createEmptyToolsSummary();
    var totalCalls = Number(raw.total_calls) || 0;
    var okCalls = Number(raw.ok_calls) || 0;
    var errorCalls = Number(raw.error_calls) || 0;
    var cancelledCalls = Number(raw.cancelled_calls) || 0;
    var otherCalls = Number(raw.other_calls) || 0;
    var totalDurSec = Number(raw.total_dur_s) || 0;
    var totalTokens = Number(raw.total_tokens) || 0;
    var inp = Number(raw.input) || 0;
    var cch = Number(raw.cache_read) || 0;
    var out = Number(raw.output) || 0;
    var rawItems = Array.isArray(raw.items) ? raw.items : [];

    var items = new Array(rawItems.length);
    for (var i = 0; i < rawItems.length; i++) {
      var it = rawItems[i];
      var name = String(it.name || 'unknown');
      var cat = getToolCategory(name);
      var calls = Number(it.calls) || 0;
      var ok = Number(it.ok_calls) || 0;
      var err = Number(it.error_calls) || 0;
      var can = Number(it.cancelled_calls) || 0;
      var oth = Number(it.other_calls) || 0;
      var dur = Number(it.total_dur_s) || 0;
      var tInp = Number(it.input) || 0;
      var tCch = Number(it.cache_read) || 0;
      var tOut = Number(it.output) || 0;
      var tTok = Number(it.total_tokens) || (tInp + tCch + tOut);
      items[i] = {
        key: name,
        toolIdx: typeof it.tool_idx === 'number' ? it.tool_idx : i,
        name: name,
        searchName: (name + ' ' + cat.label).toLowerCase(),
        categoryKey: cat.key,
        categoryLabel: cat.label,
        calls: calls,
        okCalls: ok,
        errorCalls: err,
        cancelledCalls: can,
        otherCalls: oth,
        successRate: calls > 0 ? (ok / calls) * 100 : null,
        totalDurSec: dur,
        avgDurSec: calls > 0 ? dur / calls : null,
        input: tInp,
        cacheRead: tCch,
        output: tOut,
        totalTokens: tTok,
        callShare: totalCalls > 0 ? (calls / totalCalls) * 100 : 0,
        durShare: totalDurSec > 0 ? (dur / totalDurSec) * 100 : 0,
        tokenShare: totalTokens > 0 ? (tTok / totalTokens) * 100 : 0
      };
    }

    return {
      totalCalls: totalCalls,
      okCalls: okCalls,
      errorCalls: errorCalls,
      cancelledCalls: cancelledCalls,
      otherCalls: otherCalls,
      successRate: totalCalls > 0 ? (okCalls / totalCalls) * 100 : null,
      totalDurSec: totalDurSec,
      avgDurSec: totalCalls > 0 ? totalDurSec / totalCalls : null,
      totalTokens: totalTokens,
      input: inp,
      cacheRead: cch,
      output: out,
      activeTools: Number(raw.active_tools) || items.length,
      activeConvs: Number(raw.active_convs) || 0,
      mainCalls: Number(raw.main_calls !== undefined ? raw.main_calls : totalCalls) || 0,
      subCalls: Number(raw.sub_calls) || 0,
      items: items
    };
  }

  function finalizeClientToolMap(map, toolNames, activeConvs, mainCalls, subCalls) {
    var totalCalls = 0;
    var okCalls = 0;
    var errorCalls = 0;
    var cancelledCalls = 0;
    var otherCalls = 0;
    var totalDur = 0;
    var totInp = 0;
    var totCch = 0;
    var totOut = 0;
    var items = [];

    map.forEach(function (v, tIdx) {
      var name = String(toolNames[tIdx] || 'unknown');
      var cat = getToolCategory(name);
      var tok = v.inp + v.cch + v.out;
      totalCalls += v.calls;
      okCalls += v.ok;
      errorCalls += v.err;
      cancelledCalls += v.can;
      otherCalls += v.oth;
      totalDur += v.dur;
      totInp += v.inp;
      totCch += v.cch;
      totOut += v.out;
      items.push({
        key: name,
        toolIdx: tIdx,
        name: name,
        searchName: (name + ' ' + cat.label).toLowerCase(),
        categoryKey: cat.key,
        categoryLabel: cat.label,
        calls: v.calls,
        okCalls: v.ok,
        errorCalls: v.err,
        cancelledCalls: v.can,
        otherCalls: v.oth,
        successRate: v.calls > 0 ? (v.ok / v.calls) * 100 : null,
        totalDurSec: Math.round(v.dur * 100) / 100,
        avgDurSec: v.calls > 0 ? v.dur / v.calls : null,
        input: v.inp,
        cacheRead: v.cch,
        output: v.out,
        totalTokens: tok,
        callShare: 0,
        durShare: 0,
        tokenShare: 0
      });
    });

    var totalTokens = totInp + totCch + totOut;
    for (var i = 0; i < items.length; i++) {
      items[i].callShare = totalCalls > 0 ? (items[i].calls / totalCalls) * 100 : 0;
      items[i].durShare = totalDur > 0 ? (items[i].totalDurSec / totalDur) * 100 : 0;
      items[i].tokenShare = totalTokens > 0 ? (items[i].totalTokens / totalTokens) * 100 : 0;
    }
    items.sort(function (a, b) {
      return b.calls - a.calls || b.totalTokens - a.totalTokens || App.compareText(a.name, b.name);
    });

    return {
      totalCalls: totalCalls,
      okCalls: okCalls,
      errorCalls: errorCalls,
      cancelledCalls: cancelledCalls,
      otherCalls: otherCalls,
      successRate: totalCalls > 0 ? (okCalls / totalCalls) * 100 : null,
      totalDurSec: Math.round(totalDur * 100) / 100,
      avgDurSec: totalCalls > 0 ? totalDur / totalCalls : null,
      totalTokens: totalTokens,
      input: totInp,
      cacheRead: totCch,
      output: totOut,
      activeTools: items.length,
      activeConvs: activeConvs,
      mainCalls: mainCalls,
      subCalls: subCalls,
      items: items
    };
  }

  function addRawToolRowToMap(map, tc) {
    var tIdx = tc[3];
    var dur = Number(tc[4]);
    var durV = (dur > 0 && isFinite(dur)) ? dur : 0;
    var status = Number(tc[5]);
    var inp = Number(tc[6]) || 0;
    var cch = Number(tc[7]) || 0;
    var out = Number(tc[8]) || 0;
    var slot = map.get(tIdx);
    if (!slot) {
      slot = { calls: 0, ok: 0, err: 0, can: 0, oth: 0, dur: 0, inp: 0, cch: 0, out: 0 };
      map.set(tIdx, slot);
    }
    slot.calls += 1;
    if (status === 0) slot.ok += 1;
    else if (status === 1) slot.err += 1;
    else if (status === 2) slot.can += 1;
    else slot.oth += 1;
    slot.dur += durV;
    slot.inp += inp;
    slot.cch += cch;
    slot.out += out;
  }

  function aggregateClientTools(bounds, selectedModels, selectedWorkspaces) {
    var state = App.state;
    var data = state.raw;
    if (!data || !Array.isArray(data.tool_calls) || !Array.isArray(data.tools) || !data.tool_calls.length) {
      return createEmptyToolsSummary();
    }
    var tcs = data.tool_calls;
    var convRoot = state.convRoot;
    var convWs = state.convWs;
    var startTs = bounds.startTs;
    var endTsExcl = bounds.endTsExcl;
    var map = new Map();
    var activeRoots = new Set();

    for (var i = 0; i < tcs.length; i++) {
      var tc = tcs[i];
      if (!Array.isArray(tc) || tc.length < 6) continue;
      var ts = Number(tc[0]);
      if (!isFinite(ts) || ts < startTs || ts >= endTsExcl) continue;
      if (!selectedModels.has(tc[2])) continue;
      var convIdx = tc[1];
      if (!selectedWorkspaces.has(convWs[convIdx])) continue;
      activeRoots.add(convRoot[convIdx]);
      addRawToolRowToMap(map, tc);
    }
    var summary = finalizeClientToolMap(map, data.tools, activeRoots.size, 0, 0);
    summary.mainCalls = summary.totalCalls;
    return summary;
  }

  function collectClientConvTools(members, rootIdx, bounds, selectedModels, wsOk) {
    var state = App.state;
    var data = state.raw;
    if (!wsOk || !data || !Array.isArray(data.tool_calls) || !Array.isArray(data.tools) || !state.convToolIdx) {
      return createEmptyToolsSummary();
    }
    var tcs = data.tool_calls;
    var map = new Map();
    var mainCalls = 0;
    var subCalls = 0;
    for (var m = 0; m < members.length; m++) {
      var cid = members[m];
      var idxs = state.convToolIdx[cid];
      if (!idxs) continue;
      for (var k = 0; k < idxs.length; k++) {
        var tc = tcs[idxs[k]];
        if (!Array.isArray(tc) || tc.length < 6) continue;
        var ts = Number(tc[0]);
        if (!isFinite(ts) || ts < bounds.startTs || ts >= bounds.endTsExcl) continue;
        if (!selectedModels.has(tc[2])) continue;
        addRawToolRowToMap(map, tc);
        if (cid === rootIdx) mainCalls += 1;
        else subCalls += 1;
      }
    }
    return finalizeClientToolMap(map, data.tools, 1, mainCalls, subCalls);
  }

  function groupToolItems(summary, groupMode) {
    if (!summary || !Array.isArray(summary.items)) return [];
    if (groupMode !== 'category') return summary.items.slice();
    var byCat = new Map();
    for (var i = 0; i < summary.items.length; i++) {
      var it = summary.items[i];
      var slot = byCat.get(it.categoryKey);
      if (!slot) {
        slot = {
          key: it.categoryKey,
          toolIdx: -1,
          name: it.categoryLabel,
          searchName: it.categoryLabel.toLowerCase(),
          categoryKey: it.categoryKey,
          categoryLabel: it.categoryLabel,
          toolCount: 0,
          calls: 0,
          okCalls: 0,
          errorCalls: 0,
          cancelledCalls: 0,
          otherCalls: 0,
          totalDurSec: 0,
          input: 0,
          cacheRead: 0,
          output: 0,
          totalTokens: 0
        };
        byCat.set(it.categoryKey, slot);
      }
      slot.toolCount += 1;
      slot.calls += it.calls;
      slot.okCalls += it.okCalls;
      slot.errorCalls += it.errorCalls;
      slot.cancelledCalls += it.cancelledCalls;
      slot.otherCalls += it.otherCalls;
      slot.totalDurSec += it.totalDurSec;
      slot.input += it.input;
      slot.cacheRead += it.cacheRead;
      slot.output += it.output;
      slot.totalTokens += it.totalTokens;
    }
    var out = [];
    byCat.forEach(function (s) {
      s.totalDurSec = Math.round(s.totalDurSec * 100) / 100;
      s.successRate = s.calls > 0 ? (s.okCalls / s.calls) * 100 : null;
      s.avgDurSec = s.calls > 0 ? s.totalDurSec / s.calls : null;
      s.callShare = summary.totalCalls > 0 ? (s.calls / summary.totalCalls) * 100 : 0;
      s.durShare = summary.totalDurSec > 0 ? (s.totalDurSec / summary.totalDurSec) * 100 : 0;
      s.tokenShare = summary.totalTokens > 0 ? (s.totalTokens / summary.totalTokens) * 100 : 0;
      out.push(s);
    });
    return out;
  }

  function getToolMetricValue(item, metricMode) {
    if (metricMode === 'tokens') return item.totalTokens || 0;
    if (metricMode === 'dur') return item.totalDurSec || 0;
    return item.calls || 0;
  }

  function getToolMetricShare(item, metricMode) {
    if (metricMode === 'tokens') return item.tokenShare || 0;
    if (metricMode === 'dur') return item.durShare || 0;
    return item.callShare || 0;
  }

  function sortToolItemsByMetric(items, metricMode) {
    return items.slice().sort(function (a, b) {
      var diff = getToolMetricValue(b, metricMode) - getToolMetricValue(a, metricMode);
      if (diff !== 0) return diff;
      return (b.calls - a.calls) || (b.totalTokens - a.totalTokens) || App.compareText(a.name, b.name);
    });
  }

  App.TOOL_CATEGORY_DEFS = TOOL_CATEGORY_DEFS;
  App.getToolCategory = getToolCategory;
  App.createEmptyToolsSummary = createEmptyToolsSummary;
  App.normalizeServerToolsSummary = normalizeServerToolsSummary;
  App.aggregateClientTools = aggregateClientTools;
  App.collectClientConvTools = collectClientConvTools;
  App.groupToolItems = groupToolItems;
  App.getToolMetricValue = getToolMetricValue;
  App.getToolMetricShare = getToolMetricShare;
  App.sortToolItemsByMetric = sortToolItemsByMetric;
})(typeof window !== 'undefined' ? window : globalThis);
