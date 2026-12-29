// Charts formatting/bucketing, pricing catalog/families, modal debounce, and live sync tests
import test from 'node:test';
import assert from 'node:assert/strict';
import { createSandbox } from './helpers/sandbox.mjs';

test('Charts: fmt, fmtFull, fmtDual, niceScale, and weighted bucketValues (B7)', () => {
  const { Charts } = createSandbox();
  assert.equal(Charts.fmt(0), '0');
  assert.equal(Charts.fmt(-0), '0');
  assert.equal(Charts.fmt(950), '950');
  assert.equal(Charts.fmt(1540), '1.54K');
  assert.equal(Charts.fmt(12500000), '12.5M');
  assert.equal(Charts.fmt(2550000000), '2.55B');
  assert.equal(Charts.fmt(1200000000000), '1.2T');
  assert.equal(Charts.fmtFull(1234567), '1,234,567');
  const d500 = JSON.parse(JSON.stringify(Charts.fmtDual(500)));
  assert.deepEqual(d500, { compact: '500', full: '500', same: true });
  const d1540 = JSON.parse(JSON.stringify(Charts.fmtDual(1540)));
  assert.deepEqual(d1540, { compact: '1.54K', full: '1,540', same: false });

  const scale = Charts.niceScale(730, 4, false);
  assert.ok(scale.max >= 730 && scale.ticks.length >= 2 && scale.ticks[0] === 0 && scale.ticks[scale.ticks.length - 1] === scale.max);

  const bks = Charts.bucketValues([100, 10, null, 40], 3, 'avg', [1, 9, 0, 2]);
  assert.equal(bks.length, 2);
  assert.equal(bks[0].valid, 2);
  assert.ok(Math.abs(bks[0].value - 19) < 1e-9, `expected 19, got ${bks[0].value}`);
  assert.equal(bks[1].value, 40);

  const nullBks = Charts.bucketValues([null, null], 2, 'avg', [0, 0]);
  assert.equal(nullBks[0].value, null);
});

test('Pricing (D5 & #92 & #94): Tiered preserved, Browser Subagent & Context Compaction fallback, 6.7075 CNY rate', () => {
  const { AgyApp } = createSandbox();
  assert.equal(AgyApp.DEFAULT_USD_CNY_RATE, 6.7075);

  assert.equal(AgyApp.getPricingFamily('Gemini 4 Neon (XHigh)'), 'Gemini 4 Neon');
  assert.equal(AgyApp.getPricingFamily('Gemini 4 Hydrogen Tiered (High)'), 'Gemini 4 Hydrogen');
  assert.equal(AgyApp.getPricingFamily('Gemini 3.8 Flash (Tiered)'), 'Gemini 3.8 Flash');
  assert.equal(AgyApp.getPricingFamily('Orchestrator (Neon)'), 'Gemini 4 Neon');
  assert.equal(AgyApp.getPricingFamily('Orchestrator (Argon)'), 'Gemini 4 Argon');
  assert.equal(AgyApp.getPricingFamily('Orchestrator (Carbon)'), 'Gemini 4 Carbon');
  assert.equal(AgyApp.getPricingFamily('Orchestrator (Helium)'), 'Gemini Helium');
  assert.equal(AgyApp.getPricingFamily('Claude Opus 4.6 (Thinking)'), 'Claude Opus 4.6');

  const browserP = JSON.parse(JSON.stringify(AgyApp.getDefaultModelPrice('Gemini Browser Subagent')));
  assert.deepEqual(browserP, { input: 0.75, cache: 0.075, output: 3.75, isFallback: false });

  assert.equal(AgyApp.getPricingFamily('Gemini Flash (Compaction)'), 'Gemini Flash (Compaction)');
  const compP = JSON.parse(JSON.stringify(AgyApp.getDefaultModelPrice('Gemini Flash (Compaction)')));
  assert.deepEqual(compP, { input: 0.75, cache: 0.075, output: 3.75, isFallback: false });

  const ccP = AgyApp.getDefaultModelPrice('Context Compaction');
  assert.equal(ccP.isFallback, true);

  const neonP = JSON.parse(JSON.stringify(AgyApp.getDefaultModelPrice('Gemini 4 Neon (XHigh)')));
  assert.deepEqual(neonP, { input: 3.0, cache: 0.15, output: 15.0, isFallback: false });

  const models = ['Gemini 4 Neon (XHigh)', 'Gemini Browser Subagent'];
  const summary = AgyApp.computeCostFromModelArrays(
    models,
    new Float64Array([1_000_000, 1_000_000]),
    new Float64Array([10_000_000, 0]),
    new Float64Array([1_000_000, 1_000_000])
  );
  assert.ok(Math.abs(summary.total - 24.0) < 1e-9);
  assert.ok(Math.abs(summary.saved - 28.5) < 1e-9);
  assert.equal(AgyApp.fmtMoney(100, 'CNY'), '¥670.75');
});

test('Pricing (P1): Gemini 3.7/3.8 Pro NOT matched as Flash & debounced modal updates skip occluded renders', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  const p37Pro = AgyApp.getDefaultModelPrice('Gemini 3.7 Pro (High)');
  const p38Pro = AgyApp.getDefaultModelPrice('Gemini 3.8 Pro');
  assert.equal(p37Pro.isFallback, true);
  assert.notEqual(p37Pro.input, 0.75);
  assert.equal(p38Pro.isFallback, true);
  assert.notEqual(p38Pro.input, 0.75);

  for (const name of ['Gemini 3.7 Flash (High)', 'Gemini 3.8 Flash (Tiered)', 'Gemini Flash Worker', 'Gemini Flash (Compaction)']) {
    const p = AgyApp.getDefaultModelPrice(name);
    assert.equal(p.input, 0.75, name);
    assert.equal(p.output, 3.75, name);
    assert.equal(p.isFallback, false, name);
  }

  let donutCalls = 0;
  let costCalls = 0;
  let modelTableCalls = 0;
  AgyApp.renderDonutChart = () => { donutCalls += 1; };
  AgyApp.renderCostSummary = () => { costCalls += 1; };
  AgyApp.applyModelTableFilterSortAndRender = () => { modelTableCalls += 1; };

  AgyApp.state.raw = { models: ['Gemini 4 Neon (XHigh)'] };
  AgyApp.state.tableTab = 'conv';
  AgyApp.state.agg = {
    modelInput: new Float64Array([1000000]),
    modelCache: new Float64Array([0]),
    modelOutput: new Float64Array([0]),
    modelTotals: new Float64Array([1000000]),
    derived: {}
  };
  AgyApp.state.pricingFamilies = [{ family: 'Gemini 4 Neon', modelIndices: [0] }];
  AgyApp.state.pricingModalOpen = true;
  AgyApp.dom.pricingTableBody = ctx.__noopEl();
  AgyApp.dom.pricingFooterSummary = ctx.__noopEl();

  const fakeInput = ctx.__noopEl('input');
  fakeInput.getAttribute = (k) => (k === 'data-p-fidx' ? '0' : 'input');
  fakeInput.value = '4';
  AgyApp.commitPricingInput(fakeInput, true);
  fakeInput.value = '4.5';
  AgyApp.commitPricingInput(fakeInput, true);
  fakeInput.value = '5';
  AgyApp.commitPricingInput(fakeInput, true);

  assert.equal(donutCalls, 0);
  assert.equal(costCalls, 0);
  assert.equal(modelTableCalls, 0);

  AgyApp.closePricingModal();
  assert.equal(costCalls, 1);
  assert.equal(donutCalls, 1);
  assert.equal(modelTableCalls, 0);
  assert.equal(AgyApp.state.pricing.overrides['Gemini 4 Neon'].input, 5);
});

test('Pricing live sync: server sync, offline fallback, override overwrite & init auto-sync', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  AgyApp.state.raw = { models: ['Gemini 4 Neon (XHigh)', 'Gemini 3.8 Flash (High)', 'GPT-OSS 120B (Medium)'] };
  AgyApp.state.sortedModels = [
    { idx: 0, name: 'Gemini 4 Neon (XHigh)', total: 1000 },
    { idx: 1, name: 'Gemini 3.8 Flash (High)', total: 500 },
    { idx: 2, name: 'GPT-OSS 120B (Medium)', total: 200 }
  ];
  AgyApp.state.agg = {
    modelInput: new Float64Array([1000000, 1000000, 1000000]),
    modelCache: new Float64Array([0, 0, 0]),
    modelOutput: new Float64Array([0, 0, 0]),
    modelTotals: new Float64Array([1000000, 1000000, 1000000]),
    derived: {}
  };
  AgyApp.dom.pricingTableBody = ctx.__noopEl();
  AgyApp.dom.pricingFooterSummary = ctx.__noopEl();
  AgyApp.dom.pricingRateInput = ctx.__noopEl('input');
  AgyApp.dom.pricingModalSub = ctx.__noopEl('p');
  AgyApp.dom.pricingSyncBtn = ctx.__noopEl('button');

  AgyApp.state.pricing.overrides = {
    'Gemini 4 Neon': { input: 9, cache: 0.5, output: 30 },
    'Claude Opus 5.5': { input: 12, cache: 1, output: 40 }
  };
  AgyApp.state.syncAvailable = true;

  let seenUrl = '';
  let seenBody = null;
  ctx.fetch = async (url, opts) => {
    seenUrl = url;
    seenBody = JSON.parse(opts.body);
    return {
      ok: true,
      status: 200,
      text: async () => JSON.stringify({
        ok: true,
        synced_at: '2026-11-29T18:00:00+08:00',
        rate: 6.675,
        rate_source: 'ExchangeRate-API',
        rate_date: '2026-11-29',
        price_source: 'OpenRouter',
        prices: {
          'Gemini 4 Neon': { input: 3.1, cache: 0.16, output: 15.5, remote_id: 'google/gemini-4-neon' },
          'Gemini 3.8 Flash': { input: 0.825, cache: 0.0825, output: 4.125, remote_id: 'google/gemini-3.8-flash' },
          'GPT-OSS 120B': { input: 0.05, cache: 0.05, output: 0.25, remote_id: 'openai/gpt-oss-120b' }
        },
        warnings: []
      })
    };
  };

  await AgyApp.syncLatestPricing();
  assert.equal(seenUrl, '/api/pricing/sync');
  assert.ok(seenBody.families.includes('Gemini 4 Neon'));
  assert.equal(AgyApp.state.pricing.rate, 6.675);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Neon (XHigh)').isCustom, false);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Neon (XHigh)').isLive, true);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Neon (XHigh)').input, 3.1);
  assert.equal(AgyApp.getEffectiveModelPrice('Claude Opus 5.5 (High)').isCustom, true);
  assert.equal(AgyApp.getEffectiveModelPrice('Claude Opus 5.5 (High)').input, 12);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 3.8 Flash (High)').input, 0.825);
  assert.equal(AgyApp.getEffectiveModelPrice('GPT-OSS 120B (Medium)').output, 0.25);

  AgyApp.loadPricingConfig();
  assert.equal(AgyApp.state.pricing.rate, 6.675);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 3.8 Flash (High)').isLive, true);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 3.8 Flash (High)').input, 0.825);

  const initCtx = createSandbox();
  const initApp = initCtx.AgyApp;
  let toastCalls = 0;
  let fetchCalls = 0;
  initApp.showToast = () => { toastCalls += 1; };
  initApp.state.syncAvailable = true;
  initCtx.fetch = async () => {
    fetchCalls += 1;
    return {
      ok: true,
      status: 200,
      text: async () => JSON.stringify({
        ok: true,
        synced_at: '2026-11-29T18:20:00+08:00',
        rate: 6.655,
        rate_source: 'ExchangeRate-API',
        price_source: 'OpenRouter',
        prices: { 'Gemini 4 Neon': { input: 3.0, cache: 0.15, output: 15.0, remote_id: 'google/gemini-4-neon' } },
        warnings: []
      })
    };
  };
  await initApp.maybeInitLivePricing();
  assert.equal(fetchCalls, 1);
  assert.equal(toastCalls, 0);
  assert.equal(initApp.state.pricing.rate, 6.655);
  assert.equal(initApp.getEffectiveModelPrice('Gemini 4 Neon (XHigh)').isLive, true);
  await initApp.maybeInitLivePricing();
  assert.equal(fetchCalls, 1, 'second maybeInitLivePricing must not re-fetch');

  const failCtx = createSandbox();
  const failApp = failCtx.AgyApp;
  let failToasts = 0;
  failApp.showToast = () => { failToasts += 1; };
  failApp.state.syncAvailable = true;
  failCtx.fetch = async () => { throw new Error('offline'); };
  await failApp.maybeInitLivePricing();
  assert.equal(failToasts, 0);
  assert.equal(failApp.state.pricing.rate, failApp.DEFAULT_USD_CNY_RATE);
});

test('Pricing P1/P2 fixes: live TTL expiry, silent rateCustom preservation, stacked tiers, price upper bound & serialized settings queue', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  // Stacked tier suffixes normalize cleanly
  const parsed = AgyApp.parsePricingFamily('Claude Opus 4.6 (Thinking) (High)');
  assert.equal(parsed.family, 'Claude Opus 4.6');
  assert.deepEqual(Array.from(parsed.tiers).sort(), ['High', 'Thinking']);

  // Sanitize upper bound (< 100000) prevents Infinity -> $0.00 overflow
  const sanitized = AgyApp.sanitizePricingConfigObject({
    overrides: { 'Gemini 4 Neon': { input: 1e308, cache: -5, output: 12.1234567 } }
  });
  assert.equal(sanitized.overrides['Gemini 4 Neon'].input, 3.0);
  assert.equal(sanitized.overrides['Gemini 4 Neon'].cache, 0.15);
  assert.equal(sanitized.overrides['Gemini 4 Neon'].output, 12.123457);

  // Fresh live.syncedAt skips maybeInitLivePricing; stale (>24h) re-syncs and preserves custom rate
  let syncCalls = 0;
  AgyApp.state.syncAvailable = true;
  ctx.fetch = async (url) => {
    if (url === '/api/pricing/sync') {
      syncCalls += 1;
      return {
        ok: true, status: 200,
        text: async () => JSON.stringify({
          ok: true, synced_at: new Date().toISOString(), rate: 6.88,
          prices: { 'Gemini 4 Neon': { input: 3.05, cache: 0.15, output: 15.2 } }
        })
      };
    }
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  };

  AgyApp.state.pricing.live = { syncedAt: new Date(Date.now() - 3600 * 1000).toISOString(), rate: 6.7, models: Object.create(null) };
  AgyApp.state.pricingInitAttempted = false;
  await AgyApp.maybeInitLivePricing();
  assert.equal(syncCalls, 0, 'fresh (<24h) live pricing must skip startup sync');

  AgyApp.state.pricing.live = { syncedAt: new Date(Date.now() - 25 * 3600 * 1000).toISOString(), rate: 6.7, models: Object.create(null) };
  AgyApp.state.pricing.rate = 7.42;
  AgyApp.state.pricing.rateCustom = true;
  AgyApp.state.pricingInitAttempted = false;
  await AgyApp.maybeInitLivePricing();
  assert.equal(syncCalls, 1, 'stale (>24h) live pricing must re-sync on startup');
  assert.equal(AgyApp.state.pricing.rate, 7.42, 'silent startup sync must preserve user-customized exchange rate');
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Neon').input, 3.05);

  // Serialized settings save queue prevents concurrent overlapping POSTs and toasts on failure
  const qCtx = createSandbox();
  const qApp = qCtx.AgyApp;
  qApp.state.syncAvailable = true;
  let inFlight = 0;
  let maxConcurrent = 0;
  const postedRates = [];
  qCtx.fetch = (url, opts) => {
    if (url === '/api/settings' && opts && opts.method === 'POST') {
      inFlight += 1;
      maxConcurrent = Math.max(maxConcurrent, inFlight);
      const body = JSON.parse(opts.body);
      postedRates.push(body.pricing.rate);
      return new Promise((res) => setTimeout(() => {
        inFlight -= 1;
        res({ ok: false, status: 500 });
      }, 20));
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({ ok: true }) });
  };
  qApp.state.pricing.rate = 7.11;
  qApp.savePricingConfig();
  await new Promise((r) => setTimeout(r, 270));
  qApp.state.pricing.rate = 7.22;
  qApp.savePricingConfig();
  await new Promise((r) => setTimeout(r, 320));
  assert.equal(maxConcurrent, 1, 'settings POST queue must serialize requests');
  assert.deepEqual(postedRates, [7.11, 7.22]);
  assert.ok(qCtx.__toasts.some((t) => t.includes('保存单价设置')), 'failed settings POST must toast');
});

test('Pricing Catalog (#37): Helium default price, Argon/Carbon 4/0.2/20 update, 2026-12-26 date & OpenRouter rules', () => {
  const { AgyApp } = createSandbox();
  const cat = AgyApp.PRICING_CATALOG;
  assert.equal(cat.referenceDate, '2026-12-26');
  assert.ok(cat.defaultSyncFamilies.includes('Gemini Helium'));
  assert.equal(cat.defaultSyncFamilies.includes('Orchestrator (Carbon)'), false);
  assert.equal(cat.defaultSyncFamilies.includes('Orchestrator (Neon)'), false);
  assert.equal(cat.defaultSyncFamilies.includes('Orchestrator (Argon)'), false);

  for (const name of ['Gemini Helium', 'Gemini Helium (High)', 'Gemini 4 Helium (Thinking)']) {
    const p = JSON.parse(JSON.stringify(AgyApp.getDefaultModelPrice(name)));
    assert.deepEqual(p, { input: 1.5, cache: 0.075, output: 7.5, isFallback: false }, name);
  }
  for (const name of ['Gemini 4 Carbon (High)', 'Orchestrator (Carbon)', 'Gemini 4 Argon']) {
    const p = JSON.parse(JSON.stringify(AgyApp.getDefaultModelPrice(name)));
    assert.deepEqual(p, { input: 4.0, cache: 0.2, output: 20.0, isFallback: false }, name);
  }

  const heliumRule = cat.openRouterRules.find((r) => Array.isArray(r.all) && r.all.some((k) => k.includes('helium')));
  assert.ok(heliumRule, 'openRouterRules must contain helium rule');
  assert.deepEqual(Array.from(heliumRule.candidates), ['google/gemini-helium', 'google/gemini-4-helium', '~google/gemini-helium-latest']);

  const neonRule = cat.openRouterRules.find((r) => Array.isArray(r.all) && r.all.some((k) => k.includes('neon')));
  assert.ok(neonRule && neonRule.candidates.includes('~google/gemini-neon-latest'));

  const carbonRule = cat.openRouterRules.find((r) => Array.isArray(r.all) && r.all.some((k) => k.includes('carbon')));
  assert.ok(carbonRule && carbonRule.candidates.includes('~google/gemini-carbon-latest'));
});

test('Pricing (#44): full tier/Tiered/slug stripping unification & auto-sync for unpriced fallback models with cooldown', async () => {
  const ctx = createSandbox();
  const { AgyApp } = ctx;

  // 1. Default sync families have no redundant Tiered entries
  const fams = AgyApp.PRICING_CATALOG.defaultSyncFamilies;
  assert.equal(fams.includes('Gemini 4 Hydrogen Tiered'), false);
  assert.equal(fams.includes('Gemini 3.8 Flash (Tiered)'), false);

  // 2. All tier & Tiered variants unify into one pricing family and preserve tiers list
  const cases = [
    ['Gemini 4 Hydrogen (High)', 'Gemini 4 Hydrogen', ['High']],
    ['Gemini 4 Hydrogen Tiered (High)', 'Gemini 4 Hydrogen', ['High', 'Tiered']],
    ['Gemini 3.8 Flash (Low)', 'Gemini 3.8 Flash', ['Low']],
    ['Gemini 3.8 Flash (Tiered)', 'Gemini 3.8 Flash', ['Tiered']],
    ['Gemini 5 Krypton (Max)', 'Gemini 5 Krypton', ['Max']],
    ['Gemini 5 Krypton (Extra)', 'Gemini 5 Krypton', ['Extra']],
    ['Gemini 5 Krypton (Minimal)', 'Gemini 5 Krypton', ['Minimal']],
    ['Gemini 5 Krypton (None)', 'Gemini 5 Krypton', ['None']],
    ['gemini-5-krypton-xhigh', 'gemini-5-krypton', ['XHigh']],
    ['gemini-5-krypton-tiered-thinking', 'gemini-5-krypton', ['Thinking', 'Tiered']],
    ['Orchestrator (Neon)', 'Gemini 4 Neon', []],
    ['Orchestrator (Argon)', 'Gemini 4 Argon', []],
    ['Gemini Flash (Compaction)', 'Gemini Flash (Compaction)', []]
  ];
  for (const [input, expectedFam, expectedTiers] of cases) {
    const parsed = AgyApp.parsePricingFamily(input);
    assert.equal(parsed.family, expectedFam, `family mismatch for ${input}`);
    assert.deepEqual(Array.from(parsed.tiers), expectedTiers, `tiers mismatch for ${input}`);
  }

  // Hidden placeholder families are excluded from modal groups; Orchestrator merges into base model
  AgyApp.state.sortedModels = [
    { idx: 0, name: 'Gemini 4 Argon (High)', total: 100 },
    { idx: 1, name: 'Orchestrator (Argon)', total: 50 },
    { idx: 2, name: '未记录模型 (旧日志)', total: 20 },
    { idx: 3, name: '未知模型', total: 10 }
  ];
  AgyApp.state.modelColorMap = { 0: '#111', 1: '#222', 2: '#333', 3: '#444' };
  const modalGroups = AgyApp.buildPricingFamilyGroups();
  assert.deepEqual(modalGroups.map((g) => g.family), ['Gemini 4 Argon']);
  assert.equal(modalGroups[0].allTotal, 150);

  // Override on base family applies equally to all tiers & Tiered variants
  AgyApp.state.pricing.overrides['Gemini 4 Hydrogen'] = { input: 2.22, cache: 0.11, output: 8.88 };
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Hydrogen (High)').input, 2.22);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Hydrogen Tiered (High)').input, 2.22);
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 4 Hydrogen (Max)').input, 2.22);

  // 3. maybeAutoSyncUnpricedModels skips synthetic/already-priced models and auto-fetches new fallback models
  AgyApp.state.syncAvailable = true;
  AgyApp.state.pricing.rate = 7.33;
  AgyApp.state.pricing.rateCustom = true;
  AgyApp.state.pricing.live = {
    syncedAt: new Date().toISOString(),
    rate: 6.7,
    models: { 'Existing Live Model': { input: 5.0, cache: 0.5, output: 15.0, remoteId: 'vendor/existing' } }
  };
  AgyApp.state.raw = { models: ['Context Compaction', '未记录模型 (旧日志)', '未知模型', 'Gemini 4 Neon (High)', 'Existing Live Model'] };
  AgyApp.state.sortedModels = AgyApp.state.raw.models.map((name, idx) => ({ idx, name, total: 100 }));

  const syncRequests = [];
  ctx.fetch = async (url, opts) => {
    if (url === '/api/pricing/sync') {
      const body = JSON.parse(opts.body);
      syncRequests.push(body.families);
      return {
        ok: true, status: 200,
        text: async () => JSON.stringify({
          ok: true, synced_at: new Date().toISOString(), rate: 6.80,
          prices: { 'Gemini 5 Xenon': { input: 2.5, cache: 0.125, output: 12.5, remote_id: 'google/gemini-5-xenon' } }
        })
      };
    }
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  };

  await AgyApp.maybeAutoSyncUnpricedModels();
  assert.equal(syncRequests.length, 0, 'synthetic and already-priced models must not trigger auto-sync');

  // Introduce a brand-new unpriced fallback model -> auto-triggers silent sync preserving live.models, overrides & custom rate
  AgyApp.state.raw.models.push('Gemini 5 Xenon (Max)');
  AgyApp.state.sortedModels.push({ idx: 5, name: 'Gemini 5 Xenon (Max)', total: 500 });
  await AgyApp.maybeAutoSyncUnpricedModels();
  assert.equal(syncRequests.length, 1, 'new fallback model must auto-trigger silent pricing sync');
  assert.ok(syncRequests[0].includes('Gemini 5 Xenon'), 'request must include new family');
  assert.ok(syncRequests[0].includes('Existing Live Model'), 'request must include existing live families');
  assert.equal(AgyApp.getEffectiveModelPrice('Gemini 5 Xenon (High)').input, 2.5);
  assert.equal(AgyApp.getEffectiveModelPrice('Existing Live Model').input, 5.0, 'existing live.models entry must be preserved');
  assert.equal(AgyApp.state.pricing.overrides['Gemini 4 Hydrogen'].input, 2.22, 'custom override must be preserved');
  assert.equal(AgyApp.state.pricing.rate, 7.33, 'custom exchange rate must be preserved');

  // Introduce another unpriced model that OpenRouter still does not return -> cooldown blocks repeat sync for same missing set
  AgyApp.state.raw.models.push('BrandNew Unlisted Model (Extra)');
  AgyApp.state.sortedModels.push({ idx: 6, name: 'BrandNew Unlisted Model (Extra)', total: 100 });
  await AgyApp.maybeAutoSyncUnpricedModels();
  assert.equal(syncRequests.length, 2, 'new missing family signature must trigger sync');
  await AgyApp.maybeAutoSyncUnpricedModels();
  assert.equal(syncRequests.length, 2, 'identical missing signature within 10m cooldown must not re-fetch');
});
