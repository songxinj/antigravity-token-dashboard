// HTML/CSS asset link integrity, stacking contexts, sticky headers, cost strip, and speed KPI tests
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { ROOT, createUISandbox } from './helpers/ui_sandbox.mjs';

function readAllCssRecursive(dir) {
  const chunks = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      chunks.push(readAllCssRecursive(full));
    } else if (entry.isFile() && entry.name.endsWith('.css')) {
      chunks.push(fs.readFileSync(full, 'utf8'));
    }
  }
  return chunks.join('\n');
}

test('HTML script/link integrity, CSS stacking context, sticky table header, dead CSS removal & tab polish', () => {
  const shellHtml = fs.readFileSync(path.join(ROOT, 'templates/shell.html'), 'utf8');
  const html = shellHtml.replace(/<!--\s*@include\s+([A-Za-z0-9_./-]+)\s*-->/g, (_m, rel) =>
    fs.readFileSync(path.join(ROOT, 'templates', rel), 'utf8')
  );

  const linkHrefs = Array.from(html.matchAll(/<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"/g)).map((m) => m[1]);
  const scriptSrcs = Array.from(html.matchAll(/<script[^>]+src="([^"]+)"/g)).map((m) => m[1]);
  assert.ok(linkHrefs.length >= 14, 'all modular stylesheets should be wired in templates/shell.html');
  assert.ok(scriptSrcs.length >= 38, 'all modular scripts should be wired in templates/shell.html');
  for (const rel of [...linkHrefs, ...scriptSrcs]) {
    assert.equal(fs.existsSync(path.join(ROOT, rel)), true, `missing referenced asset in templates/shell.html: ${rel}`);
  }
  assert.equal(fs.existsSync(path.join(ROOT, 'index.html')), false, 'offline generated index.html must be removed');

  assert.equal(/\bseg-group\b/.test(html), false, 'templates should use .segmented instead of .seg-group');
  assert.equal(/\bimportJsonBtn\b/.test(html), false, 'offline JSON import button must be removed');
  assert.equal(/\bexportCsvBtn\b/.test(html), false, 'CSV export button must be removed');
  assert.match(html, /data-sort="avgTtft"/);
  assert.match(html, /data-model-sort="ttftP50"/);
  assert.match(html, /id="drawerTtftChart"/);

  const tokensCss = fs.readFileSync(path.join(ROOT, 'assets/styles/tokens.css'), 'utf8');
  const styleCss = fs.readFileSync(path.join(ROOT, 'assets/style.css'), 'utf8');
  const headerCss = fs.readFileSync(path.join(ROOT, 'assets/styles/header.css'), 'utf8');
  const filtersCss = fs.readFileSync(path.join(ROOT, 'assets/styles/header-filters.css'), 'utf8');
  const tableCss = fs.readFileSync(path.join(ROOT, 'assets/styles/table-drawer.css'), 'utf8');
  const navCss = fs.readFileSync(path.join(ROOT, 'assets/styles/nav-responsive.css'), 'utf8');
  const quotaCss = fs.readFileSync(path.join(ROOT, 'assets/styles/quota-strip.css'), 'utf8');
  const syncCss = fs.readFileSync(path.join(ROOT, 'assets/styles/header-sync.css'), 'utf8');
  const kpiBentoCss = fs.readFileSync(path.join(ROOT, 'assets/styles/kpi-bento.css'), 'utf8');

  // Hero "总 Token" icon keeps accent stroke; input/cache/output sub-metric icons inherit neutral .kpi-icon stroke
  assert.match(kpiBentoCss, /\.kpi-hero\s+\.kpi-icon\s*\{[^}]*stroke:\s*var\(--c-total\);/);
  assert.equal(/\[data-kpi="(?:input|cache|output)"\]\s*\.kpi-icon/.test(kpiBentoCss), false, 'input/cache/output icons must inherit neutral .kpi-icon stroke');
  assert.match(kpiBentoCss, /\.kpi-hero\s+\.kpi-value\s*\{[^}]*-webkit-background-clip:\s*text;\s*background-clip:\s*text;/s);

  const zTokens = Object.create(null);
  for (const m of tokensCss.matchAll(/(--z-[a-z0-9-]+)\s*:\s*(-?\d+)\s*;/g)) {
    zTokens[m[1]] = Number(m[2]);
  }
  const topbarZMatch = /\.topbar\s*\{[^}]*z-index:\s*var\((--z-[a-z0-9-]+)\)\s*;/.exec(headerCss);
  assert.ok(topbarZMatch, '.topbar z-index must use a --z-* token');
  const zVal = zTokens[topbarZMatch[1]];
  assert.ok(Number.isFinite(zVal), `${topbarZMatch[1]} must be defined in tokens.css`);
  assert.ok(
    zVal > zTokens['--z-info-popover'] && zVal < zTokens['--z-drawer-backdrop'],
    `.topbar z-index (${zVal}) must sit between --z-info-popover (${zTokens['--z-info-popover']}) and --z-drawer-backdrop (${zTokens['--z-drawer-backdrop']})`
  );
  assert.equal(zTokens['--z-topbar-popover'], 10, 'topbar-local popover layer must be separated at 10');
  assert.equal(zTokens['--z-topbar-menu'], 20, 'topbar-local menu layer must be separated at 20');
  assert.deepEqual(
    [zTokens['--z-drawer-backdrop'], zTokens['--z-drawer'], zTokens['--z-modal-backdrop'], zTokens['--z-modal'], zTokens['--z-toast']],
    [95, 100, 115, 120, 140],
    'top-level overlay z-index tiers must remain 95/100/115/120/140'
  );

  assert.match(tableCss, /\.table-wrap\s*\{[^}]*overflow-x:\s*clip;/);
  assert.match(tableCss, /\.conv-table\s+thead\s+th\s*\{[^}]*position:\s*sticky;[^}]*z-index:\s*var\(--z-sticky\);/s);
  assert.equal(zTokens['--z-sticky'], 2);
  assert.match(navCss, /@media\s*\(max-width:\s*1200px\)\s*\{[\s\S]*?\.table-wrap\s*\{[^}]*overflow:\s*auto;/);

  // Quota popover must not be clipped by a narrow .quota-strip container
  assert.match(quotaCss, /\.quota-popover\s*\{[^}]*max-width:\s*calc\(100vw - 24px\);[^}]*overflow-x:\s*hidden;/s);
  assert.equal(/\.quota-popover\s*\{[^}]*max-width:\s*100%;/s.test(quotaCss), false);

  // Topbar sync button width stabilization & clean pill-based meta subtitle (no dangling wrapped middle dot)
  assert.match(syncCss, /\.split-btn-main\s*\{[^}]*min-width:\s*\d+px;/);
  assert.equal(/\.meta-text[^{]*::before/.test(headerCss), false, 'meta subtitle must not use ::before dot that dangles on wrap');
  assert.match(headerCss, /#dataSummaryBadge\s*\{[^}]*border-radius:\s*999px;/s);
  assert.match(headerCss, /#dataSummaryBadge:empty\s*\{\s*display:\s*none;\s*\}/);
  assert.match(headerCss, /#generatedAtBadge:empty[\s\S]*?display:\s*none;/);

  assert.equal(/\.seg-btn:focus-visible/.test(styleCss), false);
  assert.match(filtersCss, /\.seg-btn:focus\s*\{[^}]*outline:\s*none;/);
  assert.match(filtersCss, /\.seg-btn:focus-visible\s*\{[^}]*box-shadow:/);

  const allCss = readAllCssRecursive(path.join(ROOT, 'assets'));
  for (const m of allCss.matchAll(/z-index\s*:\s*([^;]+);/g)) {
    const rawVal = m[1].trim();
    const tokMatch = /^var\((--z-[a-z0-9-]+)\)$/.exec(rawVal);
    assert.ok(tokMatch, `raw z-index literal "${rawVal}" must be replaced with a --z-* token`);
    assert.ok(Object.prototype.hasOwnProperty.call(zTokens, tokMatch[1]), `undefined z-index token ${tokMatch[1]}`);
  }
  assert.equal(/\.drawer-sub-chev\b/.test(allCss), false, 'dead .drawer-sub-chev CSS must be removed');
  assert.equal(/\.dropdown-check\b/.test(allCss), false, 'dead .dropdown-check CSS must be removed');
  assert.equal(/\.empty-upload-box\b/.test(allCss), false, 'dead .empty-upload-box CSS must be removed');
  assert.equal(/\.modal-desc-sub\b/.test(allCss), false, 'dead .modal-desc-sub CSS must be removed');
  assert.equal(/\.seg-group\b/.test(allCss), false, 'dead .seg-group CSS must be removed');
  assert.equal(/--sidebar-w\b/.test(allCss), false, 'dead --sidebar-w token must be removed');

  const layoutIdx = linkHrefs.indexOf('assets/styles/layout.css');
  const navRespIdx = linkHrefs.indexOf('assets/styles/nav-responsive.css');
  assert.ok(layoutIdx >= 0 && navRespIdx > layoutIdx, 'layout.css must load before nav-responsive.css');

  assert.match(styleCss, /:root\s*\{[^}]*scrollbar-width:\s*thin;/);
  assert.match(styleCss, /svg\s+\[role="button"\]\[tabindex="0"\]:focus-visible/);
  assert.match(styleCss, /\.heat-band:focus-visible/);
  assert.match(html, /id="pricingSearchInput"[^>]*aria-label=/);
  assert.match(html, /id="costMixHint"[^>]*aria-live="polite"/);
  assert.match(html, /id="kpiDeltaTtft"/);
  assert.match(html, /data-preset="today"[^>]*aria-pressed="true"/);

  // Sync icon spin rules & reduced-motion preservation (Windows animation-off safe)
  assert.match(syncCss, /\.sync-icon\s*\{[^}]*transform-origin:\s*center;/);
  assert.match(syncCss, /\.btn\.is-syncing\s+\.sync-icon\s*\{[^}]*animation:\s*spin360\b/);
  assert.match(navCss, /@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{[\s\S]*?\.btn\.is-syncing\s+\.sync-icon[\s\S]*?animation:\s*spin360\b[^;]*!important;/);
  assert.match(html, /id="emptySyncBtn"[\s\S]*?<svg[^>]+class="sync-icon"/);
});

test('renderCostSummary renders scheme-A badges, breakdown legend, hover hint, and split avg unit', async () => {
  const { App, ctx } = createUISandbox();
  const costIds = [
    'costStrip', 'costStripNote', 'costCurrencyGroup', 'openPricingBtn',
    'costDeltaTotal', 'costValTotal', 'costSubTotal',
    'costValSaved', 'costSavedBadge', 'costSubSaved',
    'costMixCell', 'costMixHint', 'costMixBar', 'costBarIn', 'costBarCache', 'costBarOut', 'costMixLegend',
    'costMixValIn', 'costMixPctIn', 'costMixValCache', 'costMixPctCache', 'costMixValOut', 'costMixPctOut',
    'costValAvg', 'costAvgUnit', 'costSubAvg'
  ];
  for (const id of costIds) App.dom[id] = ctx.document.getElementById(id);

  App.state.raw = { models: ['Claude Sonnet 4.6'] };
  App.state.pricing.currency = 'USD';
  App.state.pricing.rate = 6.7075;
  App.state.pricing.overrides = {};

  App.renderCostSummary({
    modelInput: [1_000_000],
    modelCache: [5_000_000],
    modelOutput: [200_000],
    reqCount: 50,
    rootConvCount: 4,
    derived: {},
    prev: null
  });

  assert.equal(App.dom.costSavedBadge.hidden, false);
  assert.match(App.dom.costSavedBadge.textContent, /^省 \d+\.\d%$/);
  assert.match(App.dom.costSubSaved.textContent, /^原价 \$/);
  assert.equal(App.dom.costMixBar.classList.contains('is-empty'), false);
  assert.match(App.dom.costMixValIn.textContent, /^\$/);
  assert.match(App.dom.costMixPctCache.textContent, /%$/);
  assert.equal(App.dom.costMixHint.textContent, '按计费项占比');
  assert.equal(App.dom.costAvgUnit.hidden, false);
  assert.equal(App.dom.costValAvg.textContent.includes('/ 次'), false);

  const fakeHit = { getAttribute: (k) => (k === 'data-mix-key' ? 'cache' : null) };
  App.dom.costMixCell.dispatch('mouseover', { target: { closest: () => fakeHit } });
  assert.equal(App.dom.costMixCell.getAttribute('data-active-mix'), 'cache');
  assert.match(App.dom.costMixHint.textContent, /^缓存 \$/);
  assert.equal(App.dom.costMixHint.getAttribute('data-mix-tone'), 'cache');

  App.dom.costMixCell.dispatch('mouseleave', {});
  assert.equal(App.dom.costMixCell.getAttribute('data-active-mix'), null);
  assert.equal(App.dom.costMixHint.textContent, '按计费项占比');

  App.renderCostSummary({
    modelInput: [0],
    modelCache: [0],
    modelOutput: [0],
    reqCount: 0,
    rootConvCount: 0,
    derived: {},
    prev: null
  });
  assert.equal(App.dom.costSavedBadge.hidden, true);
  assert.equal(App.dom.costMixBar.classList.contains('is-empty'), true);
  assert.equal(App.dom.costBarIn.hidden, true);
  assert.equal(App.dom.costValAvg.textContent, '—');
  assert.equal(App.dom.costAvgUnit.hidden, true);

  // prevCost cache hit on unchanged prev & pricing seq, invalidation on pricing bump or prev swap
  const origComputeCost = App.computeCostFromModelArrays;
  let prevComputeCalls = 0;
  const prevA = { label: '昨日', rangeText: '2026-12-25', modelInput: [500_000], modelCache: [1_000_000], modelOutput: [100_000] };
  const prevB = { label: '昨日', rangeText: '2026-12-24', modelInput: [250_000], modelCache: [500_000], modelOutput: [50_000] };
  App.computeCostFromModelArrays = (models, mIn, mCch, mOut) => {
    if (mIn === prevA.modelInput || mIn === prevB.modelInput) prevComputeCalls += 1;
    return origComputeCost(models, mIn, mCch, mOut);
  };
  const cachedAgg = {
    modelInput: [1_000_000],
    modelCache: [2_000_000],
    modelOutput: [200_000],
    reqCount: 20,
    rootConvCount: 2,
    derived: {},
    prev: prevA
  };
  App.renderCostSummary(cachedAgg);
  assert.equal(prevComputeCalls, 1);
  const firstPrevCost = cachedAgg.derived.prevCost;
  assert.ok(firstPrevCost && firstPrevCost.total > 0);

  // Repeated render with same prev ref and unchanged pricing seq hits cache
  App.renderCostSummary(cachedAgg);
  assert.equal(prevComputeCalls, 1, 'unchanged prev and pricing seq must reuse cached prevCost');
  assert.equal(cachedAgg.derived.prevCost, firstPrevCost);

  // Pricing mutation seq bump invalidates prevCost cache
  App.state.pricing.overrides = { 'claude sonnet 4.6': { input: 6, cache: 0.6, output: 30 } };
  App.markPricingMutated();
  App.renderCostSummary(cachedAgg);
  assert.equal(prevComputeCalls, 2, 'pricing mutation seq bump must recompute prevCost');
  assert.notEqual(cachedAgg.derived.prevCost, firstPrevCost);

  // Changing prev object reference invalidates prevCost cache even without pricing seq bump
  cachedAgg.prev = prevB;
  App.renderCostSummary(cachedAgg);
  assert.equal(prevComputeCalls, 3, 'new prev reference must recompute prevCost');
  assert.equal(cachedAgg.derived.prevCostRef, prevB);

  // Clearing prev clears cached prevCost
  cachedAgg.prev = null;
  App.renderCostSummary(cachedAgg);
  assert.equal(cachedAgg.derived.prevCost, null);
  assert.equal(App.dom.costDeltaTotal.hidden, true);
  App.computeCostFromModelArrays = origComputeCost;

  // Cold-boot server settings hydration (before any local edit) bumps pricingMutationSeq and invalidates cached prevCost
  const cold = createUISandbox();
  for (const id of costIds) cold.App.dom[id] = cold.ctx.document.getElementById(id);
  cold.App.state.raw = { models: ['Claude Sonnet 4.6'] };
  cold.App.state.pricing.currency = 'USD';
  cold.App.state.pricing.rate = 6.7075;
  cold.App.state.syncAvailable = true;
  const coldPrev = { label: '昨日', rangeText: '2026-12-25', modelInput: [500_000], modelCache: [1_000_000], modelOutput: [100_000] };
  const coldAgg = {
    modelTotals: [3_200_000], modelInput: [1_000_000], modelCache: [2_000_000], modelOutput: [200_000],
    reqCount: 20, rootConvCount: 2, derived: {}, prev: coldPrev
  };
  cold.App.renderDonutChart = () => {};
  cold.App.state.agg = coldAgg;
  const origColdCompute = cold.App.computeCostFromModelArrays;
  let coldPrevCalls = 0;
  cold.App.computeCostFromModelArrays = (models, mIn, mCch, mOut) => {
    if (mIn === coldPrev.modelInput) coldPrevCalls += 1;
    return origColdCompute(models, mIn, mCch, mOut);
  };
  cold.App.renderCostSummary(coldAgg);
  assert.equal(coldPrevCalls, 1);
  const preHydratePrevTotal = coldAgg.derived.prevCost.total;
  const preHydrateSeq = cold.App.getPricingMutationSeq();
  cold.ctx.fetch = async () => ({
    ok: true,
    json: async () => ({
      ok: true,
      exists: true,
      settings: {
        pricing: {
          currency: 'USD',
          rate: 6.7075,
          overrides: { 'Claude Sonnet 4.6': { input: 12, cache: 1.2, output: 60 } }
        }
      }
    })
  });
  const hydrated = await cold.App.hydrateSettingsFromServer({ sinceSeq: preHydrateSeq });
  assert.equal(hydrated, true);
  assert.equal(cold.App.getPricingMutationSeq(), preHydrateSeq + 1);
  assert.equal(coldPrevCalls, 2, 'server settings hydration must invalidate prevCost cache');
  assert.ok(coldAgg.derived.prevCost.total > preHydratePrevTotal);
  assert.equal(cold.App.dom.costDeltaTotal.hidden, false);
  assert.ok(cold.App.dom.costDeltaTotal.title.includes(cold.App.fmtMoney(coldAgg.derived.prevCost.total, 'USD')), 'costDeltaTotal tooltip must reflect hydrated prevCost');

  // Hydration must NOT set pendingPreHydrateEdit (a follow-up hydration with no local edit still applies cleanly)
  cold.ctx.fetch = async () => ({
    ok: true,
    json: async () => ({
      ok: true,
      exists: true,
      settings: {
        pricing: {
          currency: 'USD',
          rate: 6.7075,
          overrides: { 'Claude Sonnet 4.6': { input: 24, cache: 2.4, output: 120 } }
        }
      }
    })
  });
  const hydrated2 = await cold.App.hydrateSettingsFromServer();
  assert.equal(hydrated2, true, 'hydration seq bump must not set pendingPreHydrateEdit');
  assert.equal(coldPrevCalls, 3);

  // Sync button concise labels prevent width jitter across idle / incremental / full states
  App.setSyncingUI(true, 'incremental', false);
  assert.equal(App.dom.syncBtnText.textContent, '同步中…');
  App.setSyncingUI(true, 'full', false);
  assert.equal(App.dom.syncBtnText.textContent, '重建中…');
  App.setSyncingUI(false);
  assert.equal(App.dom.syncBtnText.textContent, '同步数据');

  // Header meta subtitle uses crisp half-width subagent parens and symmetric single-space dot spacing
  App.state.raw = { models: ['Claude Sonnet 4.6'], generated_at: '2026-12-26T13:23:06Z', root: 'D:/logs' };
  App.state.serverMeta = { main_convs: 838, subagent_convs: 822, total_records: 35728 };
  App.state.lastSyncMs = 1350;
  App.updateHeaderMeta();
  assert.equal(App.dom.dataSummaryBadge.hidden, false);
  assert.equal(App.dom.dataSummaryBadge.textContent, '838 个会话 (+822 子代理) · 35,728 次请求');
  assert.equal(/[（）]/.test(App.dom.dataSummaryBadge.textContent), false, 'avoid wide full-width CJK parens causing uneven optical gaps');
  App.state.serverMeta = { main_convs: 12, subagent_convs: 0, total_records: 40 };
  App.updateHeaderMeta();
  assert.equal(App.dom.dataSummaryBadge.textContent, '12 个会话 · 40 次请求');
});

test('renderKpis populates top secondary output speed KPI card and hides delta when samples missing', () => {
  const { App, ctx } = createUISandbox();
  const kpiIds = [
    'tokenTrack', 'kpiSubTtft', 'kpiDeltaTtft', 'sparkTtft',
    'kpiValTotal', 'kpiExactTotal', 'kpiSubTotal', 'kpiDeltaTotal',
    'kpiValInput', 'kpiExactInput', 'kpiSubInput', 'kpiDeltaInput',
    'kpiValCache', 'kpiExactCache', 'kpiSubCache', 'kpiDeltaCache',
    'kpiValOutput', 'kpiExactOutput', 'kpiSubOutput', 'kpiDeltaOutput',
    'kpiValRequests', 'kpiExactRequests', 'kpiSubRequests', 'kpiDeltaRequests',
    'kpiValConversations', 'kpiExactConversations', 'kpiSubConversations', 'kpiDeltaConversations',
    'kpiValCacheRate', 'kpiExactCacheRate', 'kpiSubCacheRate', 'kpiDeltaCacheRate',
    'kpiValAvg', 'kpiExactAvg', 'kpiSubAvg', 'kpiDeltaAvg',
    'kpiCardSpeed', 'kpiValSpeed', 'kpiValTtft', 'kpiSubSpeed', 'kpiDeltaSpeed'
  ];
  for (const id of kpiIds) App.dom[id] = ctx.document.getElementById(id);

  App.renderKpis({
    totalInput: 1000,
    totalCache: 9000,
    totalOutput: 500,
    totalTokens: 10500,
    reqCount: 10,
    rootConvCount: 2,
    includedSubCount: 0,
    activeDays: 1,
    activeHours: 2,
    cacheRate: 0.9,
    avgPerReq: 1050,
    speedSampleCount: 10,
    speedValidOutSum: 500,
    speedValidDurSum: 6.25,
    speedWeighted: 80,
    speedP50: 75.5,
    speedP90: 110,
    speedAvgDur: 0.625,
    ttftSamples: 8, ttftP50: 0.125, ttftP90: 1.2451,
    speedCoverage: 100,
    prev: {
      label: '昨日',
      rangeText: '2026-12-16',
      totalInput: 800,
      totalCache: 7200,
      totalOutput: 400,
      totalTokens: 8400,
      reqCount: 8,
      mainConvs: 2,
      cacheRate: 0.9,
      avgPerReq: 1050,
      speedWeighted: 64,
      ttftP50: 0.25
    }
  });

  assert.equal(App.dom.kpiValSpeed.innerHTML, '80.0<span class="kpi-unit">tok/s</span>');
  assert.equal(App.dom.kpiValTtft.textContent, '125 ms');
  assert.equal(App.dom.kpiDeltaTtft.hidden, false);
  assert.match(App.dom.kpiDeltaTtft.className, /\bis-down\b/);
  assert.match(App.dom.kpiDeltaTtft.innerHTML, /50\.0%/);
  assert.match(App.dom.kpiDeltaTtft.title, /250 ms → 125 ms/);
  assert.equal(App.dom.kpiValTotal.textContent, '10.5K');
  assert.equal(App.dom.kpiExactTotal.textContent, '10,500');
  assert.equal(App.dom.kpiExactTotal.classList.contains('is-empty'), false);
  assert.equal(App.dom.kpiExactRequests.classList.contains('is-empty'), true);
  assert.equal(App.dom.kpiSubTtft.textContent, 'P90 1.25 s · 8 次');
  assert.match(App.dom.kpiValTtft.title, /覆盖 80\.0%/);
  assert.deepEqual(App.dom.tokenTrack.innerHTML.match(/[\d.]+%/g), ['9.5238%', '85.7143%', '4.7619%']);
  assert.equal(App.dom.kpiSubSpeed.textContent, '中位 75.5 · P90 110');
  assert.equal(App.dom.kpiDeltaSpeed.hidden, false);
  assert.match(App.dom.kpiDeltaSpeed.innerHTML, /25\.0%/);

  App.renderKpis({
    totalInput: 0,
    totalCache: 0,
    totalOutput: 0,
    totalTokens: 0,
    reqCount: 0,
    rootConvCount: 0,
    includedSubCount: 0,
    activeDays: 0,
    activeHours: 0,
    cacheRate: 0,
    avgPerReq: 0,
    speedSampleCount: 0,
    speedValidOutSum: 0,
    speedValidDurSum: 0,
    speedWeighted: null,
    speedP50: null,
    speedP90: null,
    speedAvgDur: null,
    speedCoverage: 0,
    prev: { label: '昨日', rangeText: '2026-12-16', speedWeighted: 64 }
  });
  assert.equal(App.dom.kpiValSpeed.textContent, '—');
  assert.equal(App.dom.kpiValTtft.textContent, '—');
  assert.equal(App.dom.kpiSubTtft.textContent, '暂无首 Token 计时');
  assert.equal(App.dom.kpiValTtft.title, '暂无首 Token 计时');
  assert.equal(App.dom.kpiDeltaTtft.hidden, true);
  assert.equal(App.dom.kpiDeltaSpeed.hidden, true);

  // syncKpiTooltips must safely ignore null / non-Element / detached targets without throwing
  const kpiRoot = ctx.document.getElementById('kpiGrid');
  assert.doesNotThrow(() => kpiRoot.dispatch('pointerover', { target: null }));
  assert.doesNotThrow(() => kpiRoot.dispatch('pointerover', { target: { nodeType: 3 } }));
  const orphanTarget = {
    dataset: { kpiTip: 'detail' },
    closest: (sel) => (sel.includes('kpi-tip') ? orphanTarget : null)
  };
  assert.doesNotThrow(() => kpiRoot.dispatch('pointerover', { target: orphanTarget }));
  const cardNoHeading = { querySelector: () => null };
  const headlessTarget = {
    dataset: { kpiTip: 'detail' },
    closest: (sel) => (sel === '.kpi-card' ? cardNoHeading : headlessTarget)
  };
  assert.doesNotThrow(() => kpiRoot.dispatch('pointerover', { target: headlessTarget }));
  assert.doesNotThrow(() => kpiRoot.dispatch('pointerout', { relatedTarget: null }));

  // Server overview adapter maps prev_kpi.ttft_p50_s and sparklines.speed / sparklines.ttft
  const adapted = App.adaptServerOverviewToAgg({
    kpi: { total: 1000, input: 400, cache_read: 400, output: 200, requests: 5, main_convs: 1 },
    prev_kpi: { label: '昨日', period_desc: '2026-12-25', total: 800, requests: 4, weighted_speed: 60, ttft_samples: 3, ttft_p50_s: 0.42 },
    sparklines: {
      labels: ['2026-12-25', '2026-12-26'],
      tooltip_labels: ['2026-12-25', '2026-12-26'],
      total: [400, 600],
      speed: [null, 72.5],
      ttft: [0.4, 0.2]
    },
    speed: {
      valid_samples: 5,
      weighted_speed: 72.5,
      ttft_samples: 4,
      ttft_p50_s: 0.21,
      ttft_p90_s: 0.55,
      ttft_trend: { labels: ['2026-12-25', '2026-12-26'], p50: [0.4, 0.2] },
      trend: { mode: 'daily', labels: ['12-25', '12-26'], tooltip_labels: ['2026-12-25', '2026-12-26'], p50: [null, 72.5], p90: [null, 95] }
    }
  });
  assert.equal(adapted.prev.ttftP50, 0.42);
  assert.equal(adapted.prev.ttftSamples, 3);
  assert.deepEqual(adapted.derived.spark.speed, [null, 72.5]);
  assert.deepEqual(adapted.derived.spark.ttft, [0.4, 0.2]);
  assert.deepEqual(adapted.derived.speedTrend.tooltipLabels, ['2026-12-25', '2026-12-26']);

  App.renderKpis({
    totalInput: 10, totalCache: 0, totalOutput: 1, totalTokens: 11,
    reqCount: 1, rootConvCount: 1, includedSubCount: 0, activeDays: 1, activeHours: 1,
    cacheRate: 0, avgPerReq: 11,
    speedSampleCount: 1, speedValidOutSum: 1, speedValidDurSum: 50,
    speedWeighted: 0.02, speedP50: 0.02, speedP90: 0.02, speedAvgDur: 50, speedCoverage: 100,
    prev: null
  });
  assert.equal(App.dom.kpiValSpeed.innerHTML, '&lt;0.1<span class="kpi-unit">tok/s</span>', '<0.1 must be HTML-escaped in innerHTML');
});

test('renderQuotaStrip renders 2-decimal percentages, 3-tier colors, countdown states, collapsed pills, fallback states & XSS escaping', () => {
  const readTemplate = rel => fs.readFileSync(path.join(ROOT, 'templates', rel), 'utf8')
    .replace(/<!--\s*@include\s+([A-Za-z0-9_./-]+)\s*-->/g, (_m, child) => readTemplate(child));
  const html = readTemplate('shell.html');
  const quotaIds = [
    'quotaStrip', 'quotaStatusNote', 'quotaSummaryPills', 'quotaUpdatedAt',
    'quotaCollapseBtn', 'quotaBody', 'quotaGroups'
  ];
  for (const id of quotaIds) {
    assert.ok(html.includes(`id="${id}"`), `quota-strip.html must include id="${id}"`);
  }
  assert.ok(html.indexOf('id="quotaStrip"') < html.indexOf('id="kpiGrid"'), 'quotaStrip must render above kpiGrid');

  const { App, Charts, createMockElement } = createUISandbox();
  assert.equal(App.formatQuotaPct(0.3638), '36.38%');
  assert.equal(App.formatQuotaPct(0.568), '56.80%');
  assert.equal(App.formatQuotaPct(0.9598), '95.98%');
  assert.equal(App.formatQuotaPct(1), '100.00%');
  assert.equal(App.formatQuotaPct(0), '0.00%');
  assert.equal(App.formatQuotaPct(1.5), '100.00%');
  assert.equal(App.formatQuotaPct(-0.2), '0.00%');

  assert.equal(App.quotaTier(0.5001), 'ok');
  assert.equal(App.quotaTier(0.5), 'warn');
  assert.equal(App.quotaTier(0.2), 'warn');
  assert.equal(App.quotaTier(0.1999), 'danger');

  const nowMs = Date.parse('2026-12-26T12:00:00Z');
  assert.equal(App.formatQuotaReset('', 1.0, nowMs).shortText, '满额未使用');
  assert.equal(App.formatQuotaReset('2026-12-26T11:59:00Z', 0.4, nowMs).shortText, '已到重置时间');
  assert.equal(App.formatQuotaReset('2026-12-26T11:59:00Z', 0.4, nowMs).expired, true);
  assert.match(App.formatQuotaReset('2026-12-30T22:00:00Z', 0.568, nowMs).shortText, /4天10h 后重置/);

  // Loading skeleton state
  App.state.quotaPopoverOpen = true;
  App.renderQuotaStrip({ ok: true, available: true, status: 'loading', refreshing: true, groups: [] });
  assert.match(App.dom.quotaGroups.innerHTML, /quota-skel-bar/);
  assert.equal(App.dom.quotaUpdatedAt.textContent, '获取中…');

  // Full 2-group payload with XSS payload in name/description & out-of-order buckets
  const samplePayload = {
    ok: true,
    available: true,
    status: 'ok',
    refreshing: false,
    stale: false,
    fetched_at: Math.floor(Date.now() / 1000),
    groups: [
      {
        name: 'Gemini Models <img src=x onerror=alert(1)>',
        description: 'Includes: Gemini 2.5 Pro, Gemini 2.5 Flash, Gemini 4 Neon',
        buckets: [
          { id: 'w', window: 'weekly', remaining_fraction: 0.568, reset_time: new Date(Date.now() + 106 * 3600 * 1000).toISOString(), description: 'Weekly cap' },
          { id: '5h', window: '5h', remaining_fraction: 0.3638, reset_time: new Date(Date.now() + 247 * 60 * 1000).toISOString(), description: '5h cap' }
        ]
      },
      {
        name: 'Claude and GPT models',
        description: 'Includes: Claude Sonnet 4.6, GPT-5',
        buckets: [
          { id: '5h2', window: '5h', remaining_fraction: 1.0, reset_time: '', description: '' },
          { id: 'w2', window: 'weekly', remaining_fraction: 0.0, reset_time: new Date(Date.now() - 5000).toISOString(), description: '<script>x</script>' }
        ]
      }
    ]
  };
  App.renderQuotaStrip(samplePayload);
  const bodyHtml = App.dom.quotaGroups.innerHTML;
  assert.equal(bodyHtml.includes('<img src=x'), false, 'group name must be HTML-escaped');
  assert.equal(bodyHtml.includes('<script>'), false, 'bucket description must be HTML-escaped');
  assert.ok(bodyHtml.indexOf('36.38%') < bodyHtml.indexOf('56.80%'), '5h bucket must render above weekly bucket');
  assert.match(bodyHtml, /quota-pct is-warn">36\.38%/);
  assert.match(bodyHtml, /quota-pct is-ok">56\.80%/);
  assert.match(bodyHtml, /quota-pct is-ok">100\.00%/);
  assert.match(bodyHtml, /quota-pct is-danger">0\.00%/);
  assert.match(bodyHtml, /is-depleted/);
  assert.match(bodyHtml, /满额未使用/);
  assert.match(bodyHtml, /已到重置时间/);
  assert.match(bodyHtml, /role="progressbar"[^>]*aria-valuenow="36\.38"/);

  // Tooltip integration passes onReset callback
  let tipReset = null;
  const origShow = Charts.tooltip.show;
  Charts.tooltip.show = (evt, el, buildFn, onReset) => {
    tipReset = onReset;
    return origShow(evt, el, buildFn, onReset);
  };
  const pillTarget = createMockElement('span', { 'data-quota-group-idx': '0' });
  pillTarget.classList.add('quota-model-pill');
  App.dom.quotaGroups.dispatch('pointerover', { target: pillTarget, clientX: 40, clientY: 40 });
  assert.equal(typeof tipReset, 'function', 'quota tooltip must pass onReset callback');
  Charts.tooltip.show = origShow;

  // Collapsed state renders compact summary pills & hides body
  App.state.quotaPopoverOpen = false;
  App.renderQuotaStrip(samplePayload);
  assert.equal(App.dom.quotaStrip.classList.contains('is-open'), false);
  assert.equal(App.dom.quotaBody.hidden, true);
  assert.equal(App.dom.quotaSummaryPills.hidden, false);
  assert.equal(App.dom.quotaCollapseBtn.getAttribute('aria-expanded'), 'false');
  const summary = App.dom.quotaSummaryPills.innerHTML;
  assert.match(summary, /Gemini.*5h.*36%.*周.*56%/);
  assert.match(summary, /Claude\/GPT.*100%.*is-danger.*is-depleted.*>0%</);
  assert.deepEqual([...summary.matchAll(/stroke-dasharray="([\d.]+) 100"/g)].map(m => m[1]), ['36.38', '56.80', '100.00']);

  // P3: skipGroupsWhenClosed preserves #quotaGroups DOM when popover is closed, and state.quotaLoading reflects in chrome
  App.dom.quotaGroups.innerHTML = 'SENTINEL_UNTOUCHED';
  App.state.quotaLoading = true;
  App.renderQuotaStrip(samplePayload, { skipGroupsWhenClosed: true });
  assert.equal(App.dom.quotaGroups.innerHTML, 'SENTINEL_UNTOUCHED', 'tick while closed must not rewrite #quotaGroups');
  assert.match(App.dom.quotaUpdatedAt.textContent, /同步中…/, 'state.quotaLoading must reflect immediately in quota chrome');
  App.state.quotaLoading = false;

  // P3: toggleToolsBoardDetail fallback without insertAdjacentHTML must not double-wrap .tools-detail
  const fakeBoard = createMockElement('div');
  const fakeItem = createMockElement('div');
  fakeItem.classList.add('tools-item');
  const fakeRow = createMockElement('div');
  fakeRow.classList.add('tools-tr');
  fakeItem.appendChild(fakeRow);
  fakeBoard.appendChild(fakeItem);
  const toggled = App.toggleToolsBoardDetail(fakeBoard, fakeRow, {
    key: 'read_file', name: 'read_file', calls: 3, okCalls: 3, errorCalls: 0,
    cancelledCalls: 0, otherCalls: 0, input: 100, cacheRead: 200, output: 50,
    totalTokens: 350, totalDurSec: 1.2, avgDurSec: 0.4, durShare: 50
  }, true);
  assert.equal(toggled, true);
  const appended = fakeItem.children[fakeItem.children.length - 1];
  assert.equal(appended.className, 'tools-detail');
  assert.equal(appended.innerHTML.includes('class="tools-detail"'), false, 'fallback branch must not nest .tools-detail inside .tools-detail');

  // Unavailable fallback state
  App.state.quotaPopoverOpen = true;
  App.renderQuotaStrip({ ok: true, available: false, status: 'unavailable', refreshing: false, groups: [] });
  assert.match(App.dom.quotaGroups.innerHTML, /未检测到本地 agy CLI/);
  assert.equal(App.dom.quotaStatusNote.textContent, '未检测到 agy CLI');

  // Workspace / no-buckets notice
  App.renderQuotaStrip({ ok: true, available: true, status: 'ok', refreshing: false, description: 'Workspace 按席位计费', groups: [] });
  assert.match(App.dom.quotaGroups.innerHTML, /Workspace 按席位计费/);
});
