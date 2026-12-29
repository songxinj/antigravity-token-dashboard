// Unified DrawerViewModel parity (static vs server), load-order independence, and cssEscape safety
import test from 'node:test';
import assert from 'node:assert/strict';
import { createUISandbox, initServerAggDataset, readShellDeferredScripts } from './helpers/ui_sandbox.mjs';

test('Drawer modules load cleanly in reversed order (no circular dependency)', () => {
  const baseScripts = readShellDeferredScripts({ includeAppEntry: false });
  const drawerEntrySet = new Set([
    'assets/app/render-drawer-server.js',
    'assets/app/render-drawer.js',
    'assets/app/render-drawer-charts.js'
  ]);
  const nonEntry = baseScripts.filter((s) => !drawerEntrySet.has(s));
  const reversedDrawerEntries = baseScripts.filter((s) => drawerEntrySet.has(s)).reverse();
  const { App } = createUISandbox({ scripts: [...nonEntry, ...reversedDrawerEntries] });
  assert.equal(typeof App.buildServerDrawerViewModel, 'function');
  assert.equal(typeof App.renderDrawerViewModel, 'function');
  assert.equal(typeof App.renderDrawerContent, 'function');
  assert.equal(typeof App.renderDrawerCharts, 'function');
});

test('Server DrawerViewModel renders subagent peak/pct warning, capsule tooltips & clears stale notes', () => {
  const { App } = createUISandbox();
  const nowSec = 1764200000;
  initServerAggDataset(App, { models: ['gemini-2.5-pro', 'claude-sonnet-4'], workspaces: ['demo-ws'] });

  App.state.drawer = {
    convId: 'root-conv-1',
    rootId: 'root-conv-1',
    rollup: true,
    loading: false,
    detail: {
      rollup: true,
      conv: {
        id: 'root-conv-1',
        root_id: 'root-conv-1',
        title: '主会话测试',
        workspace: 'demo-ws',
        workspace_path: 'd:/demo',
        user_msgs: 4,
        is_subagent: false,
        descendant_count: 2
      },
      stats: {
        requests: 3, main_requests: 1, sub_requests: 2,
        input: 544000, cache_read: 5000, output: 1800, total: 550800,
        main_total: 351000, sub_total: 199800,
        first_ts: nowSec - 120, last_ts: nowSec - 30,
        weighted_speed: 500, p50_speed: 500, speed_samples: 2
      },
      context: {
        just_compacted: false,
        cur_ctx: 350000,
        peak_ctx: 350000,
        all_peak_ctx: 350000,
        ctx_limit: 1000000,
        has_regular: true,
        ctx_pct: 35.0,
        sub_max_peak_ctx: 190000,
        sub_max_ctx_pct: 92.0,
        main_compactions: 0,
        sub_compactions: 2,
        total_compactions: 2,
        compaction_tokens: 15000
      },
      subagents: [
        {
          id: 'sub-conv-1',
          conv_idx: 1,
          title: '高占用子代理',
          agent: 'explorer',
          depth: 1,
          main_model: 'claude-sonnet-4',
          main_model_idx: 1,
          requests: 2,
          total: 199800,
          cur_ctx: 184000,
          peak_ctx: 184000,
          all_peak_ctx: 190000,
          ctx_limit: 200000,
          ctx_pct: 92.0,
          has_regular: true,
          just_compacted: false,
          compactions: 2,
          compaction_tokens: 15000
        }
      ],
      models: [
        { model_idx: 0, name: 'gemini-2.5-pro', requests: 1, input: 350000, cache_read: 0, output: 1000, total: 351000 },
        { model_idx: 1, name: 'claude-sonnet-4', requests: 2, input: 194000, cache_read: 5000, output: 800, total: 199800 }
      ],
      timeline: { labels: ['#1', '#2', '#3'], tokens: [351000, 184800, 15000], speeds: [500, 500, 0], durations: [2.0, 1.6, 0.5], count: 3 }
    }
  };
  App.renderDrawerContent();
  const serverCtxHtml = App.dom.drawerCtxGrid.innerHTML;
  const serverSubHtml = App.dom.drawerSubList.innerHTML;

  assert.match(serverCtxHtml, /子代理最高占用 92%/, 'server mode MUST render subagent max ctx % warning');
  assert.match(serverSubHtml, /峰值 184,000/, 'server mode subagent capsule MUST include peak token detail');
  assert.match(serverSubHtml, /压缩消耗 15,000 Token/, 'server mode subagent capsule MUST include compaction token detail');
  assert.ok(App.dom.drawerSubSection.querySelector('.drawer-note'), 'root view should display inactive subagent note');

  App.state.drawer = {
    convId: 'sub-conv-1', rootId: 'root-conv-1', rollup: false, loading: false,
    detail: {
      rollup: false,
      conv: { id: 'sub-conv-1', root_id: 'root-conv-1', title: '高占用子代理', workspace: 'demo-ws', user_msgs: 1, is_subagent: true, agent: 'explorer', depth: 1 },
      stats: { requests: 2, total: 199800, input: 194000, cache_read: 5000, output: 800, first_ts: nowSec - 90, last_ts: nowSec - 60, weighted_speed: 500, p50_speed: 500, speed_samples: 1 },
      context: { cur_ctx: 184000, peak_ctx: 184000, all_peak_ctx: 190000, ctx_limit: 200000, has_regular: true, ctx_pct: 92.0, total_compactions: 2, compaction_tokens: 15000 },
      subagents: [], models: [], timeline: { labels: [], tokens: [], speeds: [], durations: [], count: 0 }
    }
  };
  App.renderDrawerContent();
  assert.equal(App.dom.drawerSubSection.querySelector('.drawer-note'), null, 'subagent view must clear stale .drawer-note');
});

test('cssEscape safely escapes quotes/backslashes with and without CSS.escape, and guards all 3 querySelector sites', async () => {
  const { App: AppFallback } = createUISandbox({ includeCSS: false });
  const { App: AppNative } = createUISandbox({ includeCSS: true });
  const trickyId = 'conv"evil\\id]1';

  const escFallback = AppFallback.cssEscape(trickyId);
  const escNative = AppNative.cssEscape(trickyId);
  assert.ok(!/(^|[^\\])"/.test(escFallback), 'fallback cssEscape must escape raw double quotes');
  assert.ok(escFallback.includes('\\\\'), 'fallback cssEscape must escape backslashes');
  assert.ok(escNative.includes('\\"') && escNative.includes('\\\\'), 'native CSS.escape path must escape quotes & backslashes');

  const seenSelectors = [];
  const spyQuerySelector = (sel) => {
    seenSelectors.push(sel);
    const inner = /="([\s\S]*)"\]$/.exec(sel);
    assert.ok(inner, `expected attribute selector, got: ${sel}`);
    assert.equal(/(^|[^\\])"/.test(inner[1]), false, `unescaped quote in selector: ${sel}`);
    return null;
  };

  AppFallback.dom.convTableBody.querySelector = spyQuerySelector;
  AppFallback.state.drawer = { rootIdx: 0, rootId: trickyId };
  AppFallback.closeDrawer();

  const sb = createUISandbox({ includeCSS: false });
  sb.ctx.document.activeElement = {
    parentNode: sb.App.dom.convTableBody,
    getAttribute: (k) => (k === 'data-conv-id' ? trickyId : null)
  };
  sb.App.dom.convTableBody.querySelector = spyQuerySelector;
  sb.App.state.dataMode = 'server';
  sb.App.state.raw = { conversations: [], models: [], workspaces: [] };
  sb.App.state.serverConvPage = { items: [], total: 0, page: 1, page_size: 20, total_pages: 1 };
  sb.App.renderTableUI();

  sb.App.dom.drawerSubList.querySelector = spyQuerySelector;
  sb.App.state.drawer = { convId: trickyId, rootId: trickyId, rollup: true };
  sb.App.state.drawerLastSubId = trickyId;
  sb.App.ApiClient = {
    fetchConversationDetail: () => Promise.resolve({
      rollup: true,
      conv: { id: trickyId, root_id: trickyId, title: 'T', workspace: 'W' },
      stats: { requests: 0, total: 0 },
      context: {},
      subagents: [],
      models: [],
      timeline: { labels: [], tokens: [], speeds: [], durations: [], count: 0 }
    })
  };
  await sb.App.refreshServerDrawer(null, 'sub');

  assert.equal(seenSelectors.length, 3, 'all 3 querySelector sites must have been exercised and validated');
});

test('P1-16: refreshServerConversations clears loading state and marks dirty when tab switches mid-flight or aborts', async () => {
  const { App } = createUISandbox();
  App.state.raw = { models: ['m1'], workspaces: ['ws'] };
  App.state.tableTab = 'conv';
  App.dom.convTablePanel = App.dom.convTablePanel || App.dom.convTableBody.parentNode;

  let resolveFetch;
  App.ApiClient = {
    fetchConversations: () => new Promise((res) => { resolveFetch = res; })
  };

  const p1 = App.refreshServerConversations();
  assert.equal(App.state.convLoading, true);
  assert.equal(App.dom.convTablePanel.classList.contains('is-loading'), true);
  assert.equal(App.dom.convTablePanel.getAttribute('aria-busy'), 'true');

  // Switch away from conv tab while request is still in-flight
  App.state.tableTab = 'model';
  resolveFetch({ page: 2, page_size: 10, total: 20, total_pages: 2, items: [] });
  const ok1 = await p1;
  assert.equal(ok1, false);
  assert.equal(App.state.convLoading, false, 'convLoading MUST be reset when response discarded on tab switch');
  assert.equal(App.state.convPageDirty, true, 'convPageDirty MUST be marked true so returning to conv tab refreshes');
  assert.equal(App.dom.convTablePanel.classList.contains('is-loading'), false);
  assert.equal(App.dom.convTablePanel.getAttribute('aria-busy'), 'false');

  // Abort error on latest request must also clear loading and mark dirty
  App.state.tableTab = 'conv';
  App.isAbortError = (e) => Boolean(e && e.name === 'AbortError');
  App.ApiClient = {
    fetchConversations: () => Promise.reject(Object.assign(new Error('aborted'), { name: 'AbortError' }))
  };
  const ok2 = await App.refreshServerConversations();
  assert.equal(ok2, false);
  assert.equal(App.state.convLoading, false);
  assert.equal(App.state.convPageDirty, true);
});

test('Drawer: unindexed model_idx (-1) costs do not collide, progressbar has aria-label/clamped value, and bindDrawer is idempotent', () => {
  const { App } = createUISandbox();
  initServerAggDataset(App, { models: ['known-model'], workspaces: ['ws'] });

  const vm = App.buildServerDrawerViewModel({
    convId: 'c1',
    rootId: 'c1',
    rollup: true,
    detail: {
      rollup: true,
      conv: { id: 'c1', root_id: 'c1', title: 'Cost Test', workspace: 'ws' },
      stats: { requests: 2, input: 2_000_000, cache_read: 0, output: 1_000_000, total: 3_000_000 },
      context: { cur_ctx: 1000, peak_ctx: 1000, ctx_limit: 10000, has_regular: true, ctx_pct: -5 },
      subagents: [],
      models: [
        { model_idx: -1, name: 'claude-opus-4-6', requests: 1, input: 1_000_000, cache_read: 0, output: 500_000, total: 1_500_000 },
        { model_idx: -1, name: 'gemini-2.5-flash', requests: 1, input: 1_000_000, cache_read: 0, output: 500_000, total: 1_500_000 }
      ],
      timeline: { labels: [], tokens: [], speeds: [], durations: [], count: 0 }
    }
  });
  assert.equal(vm.models.items.length, 2);
  assert.notEqual(vm.models.items[0].costUsd, vm.models.items[1].costUsd, 'distinct unindexed models must not overwrite each other cost');

  const ctxHtml = App.renderDrawerContextHtml(vm.context);
  assert.match(ctxHtml, /role="progressbar"[^>]*aria-label="上下文占用"/);
  assert.match(ctxHtml, /aria-valuenow="0"/);

  App.bindDrawer();
  const before = App.dom.drawerCloseBtn.getListeners('click').length;
  App.bindDrawer();
  assert.equal(App.dom.drawerCloseBtn.getListeners('click').length, before, 'bindDrawer must be idempotent');
});

test('TTFT (#14): conversations table, model summary table & detail drawer render TTFT cleanly with schema < 4 fallback', () => {
  const { App, Charts } = createUISandbox();
  initServerAggDataset(App, { models: ['Gemini 4 Neon', 'Claude Sonnet 4.6'], workspaces: ['demo-ws'] });

  // 1. Conversations table renders avg_ttft_s + plain-Chinese tooltip and graceful '—' when schema < 4 / missing
  App.state.serverConvPage = {
    page: 1, page_size: 10, total: 2, total_pages: 1, merged_subagents: 0,
    items: [
      App.normalizeServerConvRow({
        conv_idx: 0, id: 'conv-ttft', title: 'With TTFT', workspace: 'demo-ws',
        main_model_idx: 0, main_model: 'Gemini 4 Neon', requests: 5,
        input: 1000, cache_read: 2000, output: 500, total: 3500,
        weighted_speed: 65.5, speed_samples: 5,
        ttft_samples: 4, avg_ttft_s: 1.45, p50_ttft_s: 1.2, p90_ttft_s: 2.8,
        first_ts: 1764200000, last_ts: 1764200600
      }),
      App.normalizeServerConvRow({
        conv_idx: 1, id: 'conv-legacy', title: 'Legacy Schema', workspace: 'demo-ws',
        main_model_idx: 1, main_model: 'Claude Sonnet 4.6', requests: 3,
        input: 500, cache_read: 500, output: 100, total: 1100,
        weighted_speed: 40, speed_samples: 2,
        first_ts: 1764200000, last_ts: 1764200100
      })
    ]
  };
  App.renderTableBody();
  const tableHtml = App.dom.convTableBody.innerHTML;
  assert.match(tableHtml, /class="col-num cell-ttft"[^>]*title="平均首字 1\.45 s · 中位数 1\.20 s · P90 2\.80 s（有效样本 4 条）">1\.45 s<\/td>/);
  assert.match(tableHtml, /class="col-num cell-ttft" title="暂无首字计时样本">—<\/td>/);

  // 2. Model summary table renders TTFT column and sorts ttftP50 with NULLs last
  App.state.agg.serverModelsSummary = [
    { model_idx: 0, name: 'Gemini 4 Neon', requests: 10, input: 1000, cache_read: 1000, output: 500, total: 2500, speed_samples: 8, weighted_speed: 80, p50_speed: 78, p90_speed: 110, ttft_samples: 6, p50_ttft_s: 0.45, avg_ttft_s: 0.62, p90_ttft_s: 1.35 },
    { model_idx: 1, name: 'Claude Sonnet 4.6', requests: 5, input: 500, cache_read: 500, output: 200, total: 1200, speed_samples: 4, weighted_speed: 55, p50_speed: 54, p90_speed: 70, ttft_samples: 0, p50_ttft_s: null, avg_ttft_s: null, p90_ttft_s: null }
  ];
  App.state.modelSortKey = 'ttftP50';
  App.state.modelSortDir = 'asc';
  App.applyModelTableFilterSortAndRender();
  assert.equal(App.state.filteredModelRows[0].name, 'Gemini 4 Neon', 'non-null TTFT must sort ahead of null');
  assert.equal(App.state.filteredModelRows[1].name, 'Claude Sonnet 4.6');
  const modelHtml = App.dom.modelTableBody.innerHTML;
  assert.match(modelHtml, /450 ms/);
  assert.match(modelHtml, /均 620 ms · P90 1\.35 s/);
  assert.match(modelHtml, /title="暂无首字计时样本">—<\/td>/);

  // 3. Detail drawer renders overview TTFT stat box, subagent pill, model breakdown TTFT & per-request TTFT bar chart
  const capturedBarCalls = [];
  const origBar = Charts.bar;
  Charts.bar = (el, opts) => {
    capturedBarCalls.push({ el, opts });
    return origBar(el, opts);
  };
  App.state.drawer = {
    convId: 'conv-ttft', rootId: 'conv-ttft', rollup: true, loading: false,
    detail: {
      rollup: true,
      conv: { id: 'conv-ttft', root_id: 'conv-ttft', title: 'With TTFT', workspace: 'demo-ws', user_msgs: 2, is_subagent: false, descendant_count: 1 },
      stats: {
        requests: 3, main_requests: 2, sub_requests: 1, input: 1000, cache_read: 2000, output: 500, total: 3500,
        main_total: 2500, sub_total: 1000, weighted_speed: 70, p50_speed: 68, speed_samples: 3,
        ttft_samples: 2, p50_ttft_s: 0.85, p90_ttft_s: 1.9, avg_ttft_s: 1.05
      },
      context: { cur_ctx: 1000, peak_ctx: 1000, ctx_limit: 10000, has_regular: true, ctx_pct: 10 },
      subagents: [{
        id: 'sub-1', conv_idx: 2, title: 'Sub Explorer', agent: 'explorer', depth: 1,
        main_model: 'Gemini 4 Neon', main_model_idx: 0, requests: 1, total: 1000,
        ttft_samples: 1, p50_ttft_s: 0.52, p90_ttft_s: 0.52, avg_ttft_s: 0.52
      }],
      models: [{
        model_idx: 0, name: 'Gemini 4 Neon', requests: 3, input: 1000, cache_read: 2000, output: 500, total: 3500,
        ttft_samples: 2, p50_ttft_s: 0.85, p90_ttft_s: 1.9, avg_ttft_s: 1.05
      }],
      timeline: {
        count: 3, labels: ['#1', '#2', '#3 · 子代理'],
        tokens: [1200, 1300, 1000], speeds: [65, 75, 70], durations: [2, 2, 1.5],
        ttfts: [0.85, null, 0.52]
      }
    }
  };
  App.renderDrawerContent();
  Charts.bar = origBar;

  assert.match(App.dom.drawerStatsGrid.innerHTML, /首字中位数/);
  assert.equal(App.dom.drawerStatsGrid.innerHTML.includes('P50'), false, 'drawer stats must use 中位数 without P50');
  assert.match(App.dom.drawerStatsGrid.innerHTML, /850 ms/);
  assert.match(App.dom.drawerStatsGrid.innerHTML, /均 1\.05 s · P90 1\.90 s/);
  assert.match(App.dom.drawerSubList.innerHTML, /sub-ttft-pill[^>]*>首字 520 ms<\/span>/);
  assert.match(App.dom.drawerModelBreakdown.innerHTML, /首字 850 ms/);
  assert.equal(App.dom.drawerTtftCount.textContent, '有效样本 2 / 3');
  const ttftBar = capturedBarCalls.find((c) => c.el === App.dom.drawerTtftChart);
  assert.ok(ttftBar, 'drawerTtftChart must be rendered via Charts.bar');
  assert.deepEqual(Array.from(ttftBar.opts.values), [0.85, null, 0.52]);

  // 4. Schema < 4 / empty-TTFT drawer gracefully shows '—' and '暂无首字计时' without throwing
  App.state.drawer = {
    convId: 'conv-legacy', rootId: 'conv-legacy', rollup: true, loading: false,
    detail: {
      rollup: true,
      conv: { id: 'conv-legacy', root_id: 'conv-legacy', title: 'Legacy', workspace: 'demo-ws', user_msgs: 1 },
      stats: { requests: 1, input: 100, cache_read: 0, output: 20, total: 120 },
      context: {}, subagents: [], models: [{ model_idx: 0, name: 'Gemini 4 Neon', requests: 1, input: 100, cache_read: 0, output: 20, total: 120 }],
      timeline: { count: 1, labels: ['#1'], tokens: [120], speeds: [null], durations: [0] }
    }
  };
  assert.doesNotThrow(() => App.renderDrawerContent());
  assert.match(App.dom.drawerStatsGrid.innerHTML, /暂无首字计时/);
  assert.equal(App.dom.drawerTtftCount.textContent, '有效样本 0 / 1');
});

test('Model filter dropdown DOM merges thinking tiers, renders 全部/Gemini/Claude/其他 list-only pills & tri-state checkboxes', () => {
  const { App } = createUISandbox();
  let recomputeCalls = 0;
  App.scheduleRecompute = () => { recomputeCalls += 1; };
  const models = [
    'Gemini 4 Neon (XHigh)',
    'Gemini 4 Neon (High)',
    'Orchestrator (Argon)',
    'Claude Opus 5.5 (High)',
    'Claude Opus 5.5 (Low)',
    'Claude Sonnet 5.5 (Medium)',
    'GPT-OSS 120B (Medium)'
  ];
  App.state.raw = { models, conversations: [], records: [] };
  App.state.sortedModels = models.map((name, idx) => ({ idx, name, total: (7 - idx) * 1000 }));
  App.rebuildModelColorMap();
  App.selectAllModels();
  App.bindModelDropdown();
  App.renderModelOptions();

  // 7 raw models merged into 5 family rows: Gemini(2), Claude(2), 其他(1)
  assert.equal(App.dom.modelGroupBar.hidden, false);
  const pills = App.dom.modelGroupBar.querySelectorAll('.dropdown-group-pill[data-group-key]');
  assert.deepEqual(pills.map((p) => p.getAttribute('data-group-key')), ['all', 'gemini', 'claude', 'other']);
  assert.equal(pills[0].querySelector('.dropdown-group-pill-count').textContent, '5');
  assert.equal(pills[1].querySelector('.dropdown-group-pill-count').textContent, '2');
  assert.equal(pills[2].querySelector('.dropdown-group-pill-count').textContent, '2');

  const allOpts = App.dom.modelCheckboxList.querySelectorAll('.dropdown-option[data-model-family]');
  assert.deepEqual(
    allOpts.map((o) => o.getAttribute('data-model-family')),
    ['Gemini 4 Neon', 'Orchestrator (Argon)', 'Claude Opus 5.5', 'Claude Sonnet 5.5', 'GPT-OSS 120B']
  );

  // Filtering dropdown list to Claude ONLY updates visible options (zero recompute, selection untouched)
  App.setModelCategoryFilter('claude');
  assert.equal(recomputeCalls, 0, 'filtering list by category must NOT trigger query');
  assert.equal(App.state.selectedModels.size, 7);
  const claudeOpts = App.dom.modelCheckboxList.querySelectorAll('.dropdown-option[data-model-family]');
  assert.deepEqual(claudeOpts.map((o) => o.getAttribute('data-model-family')), ['Claude Opus 5.5', 'Claude Sonnet 5.5']);

  // Clicking a merged family row unchecks ALL of its raw thinking tiers at once
  App.dom.modelCheckboxList.dispatch('click', { target: claudeOpts[0] });
  assert.equal(recomputeCalls, 1);
  assert.equal(App.state.selectedModels.has(3), false);
  assert.equal(App.state.selectedModels.has(4), false);
  assert.equal(App.state.selectedModels.has(5), true);

  // Partial raw-tier selection (e.g. Donut chart solo on XHigh only) shows indeterminate on family & group head
  App.setModelCategoryFilter('gemini');
  App.state.selectedModels = new Set([0]);
  App.renderModelOptions();
  const neonRow = App.dom.modelCheckboxList.querySelectorAll('.dropdown-option[data-model-family]')[0];
  assert.equal(neonRow.classList.contains('is-partial'), true);
  assert.equal(neonRow.querySelector('.custom-checkbox').indeterminate, true);
  const geminiHead = App.dom.modelCheckboxList.querySelectorAll('.dropdown-group-head[data-group-key]')[0];
  assert.equal(geminiHead.querySelector('.custom-checkbox').indeterminate, true);

  // Search still matches raw tier keywords ('xhigh') and category labels
  App.setModelCategoryFilter('all');
  App.state.modelSearch = 'xhigh';
  App.renderModelOptions();
  const xhighOpts = App.dom.modelCheckboxList.querySelectorAll('.dropdown-option[data-model-family]');
  assert.deepEqual(xhighOpts.map((o) => o.getAttribute('data-model-family')), ['Gemini 4 Neon']);
});
