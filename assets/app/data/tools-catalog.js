/* Antigravity Token Dashboard - Tool Category Catalog, Server Normalizer & Metric Helpers */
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

  var TOOL_CATEGORY_ICON_PATHS = {
    exec: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 10 3 2.5L7 15m5 0h5"/>',
    read: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/>',
    edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    web: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    agent: '<circle cx="9" cy="7" r="3"/><path d="M3 20v-1a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v1"/><circle cx="17.5" cy="9" r="2.2"/><path d="M17.5 14a3.5 3.5 0 0 1 3.5 3.5V20"/>',
    plan: '<path d="m4 6.5 1.5 1.5L8.5 5M12 6.5h8M4 12.5l1.5 1.5L8.5 11M12 12.5h8M12 18.5h8"/><circle cx="6" cy="18.5" r="1.4"/>',
    mcp: '<path d="M12 22v-5M9 8V3m6 5V3M6 8h12v4a6 6 0 0 1-12 0z"/>',
    other: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.1-3.1a5.5 5.5 0 0 1-7.4 7.4L6.8 20.2a2.1 2.1 0 0 1-3-3l6.6-6.6a5.5 5.5 0 0 1 7.4-7.4z"/>'
  };

  function getToolCategoryIconSvg(catKey, className) {
    var key = (typeof catKey === 'string' && Object.prototype.hasOwnProperty.call(TOOL_CATEGORY_ICON_PATHS, catKey))
      ? catKey
      : 'other';
    var cls = (className === 'tools-cat-icon' || className === 'tools-row-icon') ? className : 'tools-cat-icon';
    var sz = cls === 'tools-row-icon' ? '14' : '15';
    return '<svg class="' + cls + '" viewBox="0 0 24 24" width="' + sz + '" height="' + sz +
      '" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      TOOL_CATEGORY_ICON_PATHS[key] + '</svg>';
  }

  var TOOL_CATEGORY_BY_KEY = Object.create(null);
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

  function inferFuzzyToolCategoryKey(raw) {
    if (raw.indexOf('mcp') !== -1 || raw.indexOf('plugin') !== -1) return 'mcp';
    if (raw.indexOf('browser') !== -1 || raw.indexOf('web') !== -1 || raw.indexOf('url') !== -1) return 'web';
    if (raw.indexOf('command') !== -1 || raw.indexOf('terminal') !== -1 || raw.indexOf('shell') !== -1) return 'exec';
    if (raw.indexOf('subagent') !== -1 || raw.indexOf('swarm') !== -1 || raw.indexOf('message') !== -1) return 'agent';
    if (raw.indexOf('write') !== -1 || raw.indexOf('edit') !== -1 || raw.indexOf('replace') !== -1) return 'edit';
    if (raw.indexOf('read') !== -1 || raw.indexOf('view') !== -1 || raw.indexOf('grep') !== -1 || raw.indexOf('find') !== -1 || raw.indexOf('list') !== -1) {
      return 'read';
    }
    return 'other';
  }

  function getToolCategory(toolName) {
    var raw = String(toolName || '').trim().toLowerCase();
    var key = (Object.prototype.hasOwnProperty.call(EXACT_TOOL_CATEGORY, raw) ? EXACT_TOOL_CATEGORY[raw] : '')
      || inferFuzzyToolCategoryKey(raw);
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

  function normalizeServerToolItem(it, idx, totalCalls, totalDurSec, totalTokens) {
    var name = String(it.name || 'unknown');
    var cat = getToolCategory(name);
    var calls = Number(it.calls) || 0;
    var ok = Number(it.ok_calls) || 0;
    var dur = Number(it.total_dur_s) || 0;
    var tInp = Number(it.input) || 0;
    var tCch = Number(it.cache_read) || 0;
    var tOut = Number(it.output) || 0;
    var tTok = Number(it.total_tokens) || (tInp + tCch + tOut);
    return {
      key: name,
      toolIdx: typeof it.tool_idx === 'number' ? it.tool_idx : idx,
      name: name,
      searchName: (name + ' ' + cat.label).toLowerCase(),
      categoryKey: cat.key,
      categoryLabel: cat.label,
      calls: calls,
      okCalls: ok,
      errorCalls: Number(it.error_calls) || 0,
      cancelledCalls: Number(it.cancelled_calls) || 0,
      otherCalls: Number(it.other_calls) || 0,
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

  function normalizeServerToolsSummary(raw) {
    if (!raw || typeof raw !== 'object') return createEmptyToolsSummary();
    var totalCalls = Number(raw.total_calls) || 0;
    var okCalls = Number(raw.ok_calls) || 0;
    var totalDurSec = Number(raw.total_dur_s) || 0;
    var totalTokens = Number(raw.total_tokens) || 0;
    var rawItems = Array.isArray(raw.items) ? raw.items : [];
    var items = [];
    for (var i = 0; i < rawItems.length; i++) {
      if (!rawItems[i] || typeof rawItems[i] !== 'object') continue;
      items.push(normalizeServerToolItem(rawItems[i], i, totalCalls, totalDurSec, totalTokens));
    }
    return {
      totalCalls: totalCalls,
      okCalls: okCalls,
      errorCalls: Number(raw.error_calls) || 0,
      cancelledCalls: Number(raw.cancelled_calls) || 0,
      otherCalls: Number(raw.other_calls) || 0,
      successRate: totalCalls > 0 ? (okCalls / totalCalls) * 100 : null,
      totalDurSec: totalDurSec,
      avgDurSec: totalCalls > 0 ? totalDurSec / totalCalls : null,
      totalTokens: totalTokens,
      input: Number(raw.input) || 0,
      cacheRead: Number(raw.cache_read) || 0,
      output: Number(raw.output) || 0,
      activeTools: Number(raw.active_tools) || items.length,
      activeConvs: Number(raw.active_convs) || 0,
      mainCalls: Number(raw.main_calls !== undefined ? raw.main_calls : totalCalls) || 0,
      subCalls: Number(raw.sub_calls) || 0,
      items: items
    };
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

  function groupToolItems(summary, groupMode) {
    if (!summary || !Array.isArray(summary.items)) return [];
    if (groupMode !== 'category') return summary.items.slice();
    var byCat = new Map();
    for (var i = 0; i < summary.items.length; i++) {
      var it = summary.items[i];
      var slot = byCat.get(it.categoryKey);
      if (!slot) {
        slot = {
          key: it.categoryKey, toolIdx: -1, name: it.categoryLabel, searchName: it.categoryLabel.toLowerCase(),
          categoryKey: it.categoryKey, categoryLabel: it.categoryLabel, toolCount: 0,
          calls: 0, okCalls: 0, errorCalls: 0, cancelledCalls: 0, otherCalls: 0,
          totalDurSec: 0, input: 0, cacheRead: 0, output: 0, totalTokens: 0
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

  App.TOOL_CATEGORY_DEFS = TOOL_CATEGORY_DEFS;
  App.getToolCategory = getToolCategory;
  App.getToolCategoryIconSvg = getToolCategoryIconSvg;
  App.createEmptyToolsSummary = createEmptyToolsSummary;
  App.normalizeServerToolsSummary = normalizeServerToolsSummary;
  App.getToolMetricValue = getToolMetricValue;
  App.getToolMetricShare = getToolMetricShare;
  App.sortToolItemsByMetric = sortToolItemsByMetric;
  App.groupToolItems = groupToolItems;
})(typeof window !== 'undefined' ? window : globalThis);
