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
  assert.equal(AgyApp.getPricingFamily('Gemini 4 Hydrogen Tiered (High)'), 'Gemini 4 Hydrogen Tiered');
  assert.equal(AgyApp.getPricingFamily('Gemini 3.8 Flash (Tiered)'), 'Gemini 3.8 Flash (Tiered)');
  assert.equal(AgyApp.getPricingFamily('Orchestrator (Neon)'), 'Orchestrator (Neon)');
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
