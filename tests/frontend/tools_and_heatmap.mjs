// Tools analytics, real Tools DOM/Board/Interactions rendering, and decoupled heatmap scope tests
import test from 'node:test';
import assert from 'node:assert/strict';
import { createSandbox } from './helpers/sandbox.mjs';
import { createUISandbox, initServerAggDataset } from './helpers/ui_sandbox.mjs';

test('Tools analytics: server normalizer, category grouping, metric sorting & 3-tab table', () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  const t = AgyApp.normalizeServerToolsSummary({
    total_calls: 4, ok_calls: 3, error_calls: 1, cancelled_calls: 0, other_calls: 0,
    total_dur_s: 5.3, total_tokens: 5500, input: 1900, cache_read: 3100, output: 500,
    active_tools: 4, active_convs: 2, main_calls: 3, sub_calls: 1,
    items: [
      { tool_idx: 0, name: 'run_command', calls: 1, ok_calls: 1, error_calls: 0, total_dur_s: 3.5, input: 600, cache_read: 1200, output: 200, total_tokens: 2000 },
      { tool_idx: 1, name: 'read_file', calls: 1, ok_calls: 1, error_calls: 0, total_dur_s: 0.2, input: 400, cache_read: 800, output: 100, total_tokens: 1300 },
      { tool_idx: 2, name: 'view_file', calls: 1, ok_calls: 0, error_calls: 1, total_dur_s: 0.4, input: 500, cache_read: 500, output: 100, total_tokens: 1100 },
      { tool_idx: 3, name: 'edit_file', calls: 1, ok_calls: 1, error_calls: 0, total_dur_s: 1.2, input: 400, cache_read: 600, output: 100, total_tokens: 1100 }
    ]
  });

  assert.equal(t.totalCalls, 4);
  assert.equal(t.okCalls, 3);
  assert.equal(t.errorCalls, 1);
  assert.equal(t.successRate, 75);
  assert.equal(t.totalTokens, 5500);
  assert.equal(t.activeTools, 4);

  const cats = AgyApp.groupToolItems(t, 'category');
  const readCat = cats.find((c) => c.key === 'read');
  assert.ok(readCat);
  assert.equal(readCat.calls, 2);
  assert.equal(readCat.toolCount, 2);
  assert.equal(readCat.okCalls, 1);
  assert.equal(readCat.errorCalls, 1);
  assert.equal(readCat.successRate, 50);

  const byDur = AgyApp.sortToolItemsByMetric(t.items, 'dur');
  assert.equal(byDur[0].name, 'run_command');

  AgyApp.state.agg = { tools: t, rootConvCount: 2, includedSubCount: 1, modelTotals: [] };
  AgyApp.switchTableTab('tool');
  assert.equal(AgyApp.state.tableTab, 'tool');
  assert.equal(AgyApp.state.filteredToolRows.length, 4);
});

test('Tools UI & Board DOM (#10 blind-spot fix): renderToolsSection, renderToolsBoard, dataset guard & delegated interactions', () => {
  const { App, getEl, createMockElement } = createUISandbox();
  const toolNames = Array.from({ length: 12 }, (_, i) => (i === 0 ? 'run_command' : i === 1 ? 'read_file' : `mcp_tool_${i}`));
  const items = toolNames.map((name, idx) => ({
    tool_idx: idx,
    name,
    calls: 1,
    ok_calls: idx === 1 ? 0 : 1,
    error_calls: idx === 1 ? 1 : 0,
    cancelled_calls: 0,
    other_calls: 0,
    total_dur_s: 10.0 - idx * 0.5,
    input: 100 * (12 - idx),
    cache_read: 200,
    output: 50,
    total_tokens: 100 * (12 - idx) + 250
  }));

  const agg = initServerAggDataset(App, {
    models: ['Gemini 4 Neon (High)'],
    workspaces: ['ws'],
    overview: {
      tools: {
        total_calls: 12,
        ok_calls: 11,
        error_calls: 1,
        cancelled_calls: 0,
        other_calls: 0,
        total_dur_s: items.reduce((s, x) => s + x.total_dur_s, 0),
        total_tokens: items.reduce((s, x) => s + x.total_tokens, 0),
        input: items.reduce((s, x) => s + x.input, 0),
        cache_read: items.reduce((s, x) => s + x.cache_read, 0),
        output: items.reduce((s, x) => s + x.output, 0),
        active_tools: 12,
        active_convs: 1,
        main_calls: 12,
        sub_calls: 0,
        items
      }
    }
  });
  App.bindToolsInteractions();
  App.renderToolsSection(agg);

  assert.equal(App.dom.toolsSection.dataset.toolsBound, '1');
  assert.match(App.dom.toolsBadge.textContent, /12 种工具 · 12 次调用/);
  assert.equal(App.dom.toolsValCalls.textContent, '12');
  assert.match(App.dom.toolsSubSuccess.textContent, /成功 11 · 失败 1/);
  assert.match(App.dom.toolsCatGrid.innerHTML, /data-cat-key="exec"/);
  assert.match(App.dom.toolsCatGrid.innerHTML, /data-cat-key="read"/);

  assert.equal(App.dom.toolsBoardFoot.hidden, false);
  assert.equal(App.dom.toolsMoreBtn.hidden, false);
  assert.match(App.dom.toolsMoreText.textContent, /展开其余 2 种/);
  assert.match(App.dom.toolsBoard.innerHTML, /run_command/);
  assert.equal(App.dom.toolsBoard.innerHTML.includes('mcp_tool_11'), false);

  App.dom.toolsMoreBtn.dispatch('click', {});
  assert.equal(App.state.toolsShowAll, true);
  assert.equal(App.dom.toolsBoard.innerHTML.includes('mcp_tool_11'), true);
  assert.equal(App.dom.toolsMoreText.textContent, '收起');
  App.dom.toolsMoreBtn.dispatch('click', {});
  assert.equal(App.state.toolsShowAll, false);

  const catCard = createMockElement('button', { 'data-cat-key': 'exec' });
  catCard.classList.add('tools-cat-card');
  App.dom.toolsCatGrid.dispatch('click', { target: catCard });
  assert.equal(App.state.toolsCategory, 'exec');
  assert.equal(App.dom.toolsCatClearBtn.hidden, false);
  assert.match(App.dom.toolsBoardTitle.textContent, /命令执行/);
  assert.equal(App.dom.toolsBoard.innerHTML.includes('read_file'), false);

  App.dom.toolsCatClearBtn.dispatch('click', {});
  assert.equal(App.state.toolsCategory, null);
  assert.equal(App.dom.toolsCatClearBtn.hidden, true);

  const durSortBtn = createMockElement('button', { 'data-tools-metric': 'dur' });
  durSortBtn.classList.add('tools-sort');
  App.dom.toolsBoard.dispatch('click', { target: durSortBtn });
  assert.equal(App.state.toolsMetricMode, 'dur');

  const rowEl = createMockElement('div', { 'data-tool-key': 'run_command' });
  rowEl.classList.add('tools-tr');
  App.dom.toolsBoard.dispatch('click', { target: rowEl });
  assert.equal(App.state.toolsOpenKey, 'run_command');
  assert.match(App.dom.toolsBoard.innerHTML, /aria-label="run_command 明细"/);

  const tableSec = getEl('tableSection');
  App.dom.toolsOpenTableBtn.dispatch('click', {});
  assert.equal(App.state.tableTab, 'tool');
  assert.equal(tableSec._scrolled, true);
});

test('Heatmap scope decoupling (default all), metric switch, single-day adaptive 24h & configurable page size (default 10)', async () => {
  const ctx = createSandbox();
  const { AgyApp, Charts } = ctx;
  const Api = AgyApp.ApiClient;

  assert.equal(AgyApp.PAGE_SIZE, 10);
  assert.equal(AgyApp.state.pageSize, 10);
  AgyApp.state.page = 3;
  AgyApp.setPageSize(50);
  assert.equal(AgyApp.state.pageSize, 50);
  assert.equal(AgyApp.state.page, 1);
  assert.equal(AgyApp.readSavedPageSize(), 50);
  const q50 = new URLSearchParams(Api.buildConversationsUrl({ preset: 'all' }).split('?')[1]);
  assert.equal(q50.get('page_size'), '50');

  assert.equal(AgyApp.state.heatmapScope, 'all');
  assert.equal(AgyApp.state.heatmapMetric, 'tokens');

  const mat = Array.from({ length: 7 }, () => new Array(24).fill(0));
  const reqMat = Array.from({ length: 7 }, () => new Array(24).fill(0));
  mat[2][21] = 5500;
  reqMat[2][21] = 1;
  const singleDayOverview = {
    ok: true, data_version: 'v1',
    kpi: { total: 5500, input: 1000, cache_read: 4000, output: 500, requests: 1, main_convs: 1, merged_subagents: 0, active_buckets: 1, active_hours: 1 },
    models_summary: [], workspaces: [], sparklines: {}, trend: {},
    heatmap: {
      scope: 'follow', matrix: mat, req_matrix: reqMat, total: 5500, max_val: 5500,
      active_days: 1, min_day: '2026-11-25', max_day: '2026-11-25',
      is_single_day: true, single_day_date: '2026-11-25',
      peak_day: 2, peak_day_label: '周三', peak_hour: 21, peak_hour_total: 5500,
      busiest_day: 2, busiest_day_label: '周三', busiest_day_total: 5500,
      bands: [
        { name: '凌晨', range: '0–6时', total: 0, share: 0, is_dominant: false },
        { name: '上午', range: '6–12时', total: 0, share: 0, is_dominant: false },
        { name: '下午', range: '12–18时', total: 0, share: 0, is_dominant: false },
        { name: '晚间', range: '18–24时', total: 5500, share: 1.0, is_dominant: true }
      ]
    },
    speed: { valid_samples: 0, total_requests: 1, histogram: [0,0,0,0,0,0,0,0,0], trend: {} }
  };

  AgyApp.state.raw = { models: ['Claude Sonnet 4.6'], generated_at: '', root: '' };
  AgyApp.state.dataVersion = 'v1';
  AgyApp.state.agg = AgyApp.adaptServerOverviewToAgg(singleDayOverview);

  let renderedSingleDay = false;
  let renderedMatrix = false;
  const origSingle = Charts.heatmapSingleDay;
  const origMat = Charts.heatmap;
  Charts.heatmapSingleDay = (el, opts) => {
    renderedSingleDay = true;
    assert.equal(opts.values.length, 24);
    assert.equal(opts.values[21], 5500);
    return origSingle(el, opts);
  };
  Charts.heatmap = (el, opts) => {
    renderedMatrix = true;
    return origMat(el, opts);
  };

  ctx.fetch = async () => ({ ok: true, status: 200, json: async () => singleDayOverview });
  AgyApp.setHeatmapScope('follow');
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(AgyApp.state.agg.heatmap.isSingleDay, true);
  assert.equal(renderedSingleDay, true, 'single-day follow mode must use heatmapSingleDay');
  assert.equal(renderedMatrix, false);

  renderedSingleDay = false;
  Charts.heatmapSingleDay = (el, opts) => {
    renderedSingleDay = true;
    assert.equal(opts.values[21], 1);
    assert.equal(opts.unit, '次');
    return origSingle(el, opts);
  };
  AgyApp.setHeatmapMetric('requests');
  assert.equal(renderedSingleDay, true);
  assert.equal(AgyApp.getHeatmapInsights(AgyApp.state.agg, 'requests').total, 1);
});
