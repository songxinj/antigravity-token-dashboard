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
