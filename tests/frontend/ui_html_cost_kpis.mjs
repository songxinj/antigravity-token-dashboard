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

  const styleCss = fs.readFileSync(path.join(ROOT, 'assets/style.css'), 'utf8');
  const headerCss = fs.readFileSync(path.join(ROOT, 'assets/styles/header.css'), 'utf8');
  const filtersCss = fs.readFileSync(path.join(ROOT, 'assets/styles/header-filters.css'), 'utf8');
  const tableCss = fs.readFileSync(path.join(ROOT, 'assets/styles/table-drawer.css'), 'utf8');
  const navCss = fs.readFileSync(path.join(ROOT, 'assets/styles/nav-responsive.css'), 'utf8');

  const topbarZ = /\.topbar\s*\{[^}]*z-index:\s*(\d+)/.exec(headerCss);
  assert.ok(topbarZ, '.topbar z-index must be defined');
  const zVal = Number(topbarZ[1]);
  assert.ok(zVal > 50 && zVal < 95, `.topbar z-index (${zVal}) must sit between .info-popover (50) and .drawer-backdrop (95)`);

  assert.match(tableCss, /\.table-wrap\s*\{[^}]*overflow-x:\s*clip;/);
  assert.match(tableCss, /\.conv-table\s+thead\s+th\s*\{[^}]*position:\s*sticky;[^}]*z-index:\s*2;/s);
  assert.match(navCss, /@media\s*\(max-width:\s*1200px\)\s*\{[\s\S]*?\.table-wrap\s*\{[^}]*overflow:\s*auto;/);

  assert.equal(/\.seg-btn:focus-visible/.test(styleCss), false);
  assert.match(filtersCss, /\.seg-btn:focus\s*\{[^}]*outline:\s*none;/);
  assert.match(filtersCss, /\.seg-btn:focus-visible\s*\{[^}]*box-shadow:/);

  const allCss = readAllCssRecursive(path.join(ROOT, 'assets'));
  assert.equal(/\.drawer-sub-chev\b/.test(allCss), false, 'dead .drawer-sub-chev CSS must be removed');
  assert.equal(/\.dropdown-check\b/.test(allCss), false, 'dead .dropdown-check CSS must be removed');
  assert.equal(/\.empty-upload-box\b/.test(allCss), false, 'dead .empty-upload-box CSS must be removed');

  // Sync icon spin rules & reduced-motion preservation (Windows animation-off safe)
  const syncCss = fs.readFileSync(path.join(ROOT, 'assets/styles/header-sync.css'), 'utf8');
  assert.match(syncCss, /\.sync-icon\s*\{[^}]*transform-origin:\s*center;/);
  assert.match(syncCss, /\.btn\.is-syncing\s+\.sync-icon\s*\{[^}]*animation:\s*spin360\b/);
  assert.match(navCss, /@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{[\s\S]*?\.btn\.is-syncing\s+\.sync-icon[\s\S]*?animation:\s*spin360\b[^;]*!important;/);
  assert.match(html, /id="emptySyncBtn"[\s\S]*?<svg[^>]+class="sync-icon"/);
});

test('renderCostSummary renders scheme-A badges, breakdown legend, hover hint, and split avg unit', () => {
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
});

test('renderKpis populates top secondary output speed KPI card and hides delta when samples missing', () => {
  const { App, ctx } = createUISandbox();
  const kpiIds = [
    'kpiValTotal', 'kpiExactTotal', 'kpiSubTotal', 'kpiDeltaTotal',
    'kpiValInput', 'kpiExactInput', 'kpiSubInput', 'kpiDeltaInput',
    'kpiValCache', 'kpiExactCache', 'kpiSubCache', 'kpiDeltaCache',
    'kpiValOutput', 'kpiExactOutput', 'kpiSubOutput', 'kpiDeltaOutput',
    'kpiValRequests', 'kpiExactRequests', 'kpiSubRequests', 'kpiDeltaRequests',
    'kpiValConversations', 'kpiExactConversations', 'kpiSubConversations', 'kpiDeltaConversations',
    'kpiValCacheRate', 'kpiExactCacheRate', 'kpiSubCacheRate', 'kpiDeltaCacheRate',
    'kpiValAvg', 'kpiExactAvg', 'kpiSubAvg', 'kpiDeltaAvg',
    'kpiCardSpeed', 'kpiValSpeed', 'kpiExactSpeed', 'kpiSubSpeed', 'kpiDeltaSpeed'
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
      speedWeighted: 64
    }
  });

  assert.equal(App.dom.kpiValSpeed.innerHTML, '80.0<span class="kpi-unit">tok/s</span>');
  assert.equal(App.dom.kpiExactSpeed.textContent, '均耗时 0.6 s');
  assert.equal(App.dom.kpiExactSpeed.classList.contains('is-empty'), false);
  assert.equal(App.dom.kpiSubSpeed.textContent, 'P50 75.5 · P90 110');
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
  assert.equal(App.dom.kpiExactSpeed.classList.contains('is-empty'), true);
  assert.equal(App.dom.kpiDeltaSpeed.hidden, true);
});
