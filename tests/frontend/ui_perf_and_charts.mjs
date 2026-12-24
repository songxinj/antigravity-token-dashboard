// Zero forced-reflow guards, model speed quantile caching, and passive tooltip/hover rect refresh
import test from 'node:test';
import assert from 'node:assert/strict';
import { createUISandbox, initServerAggDataset } from './helpers/ui_sandbox.mjs';

test('Zero write-then-read forced reflows across sparklines, speed charts, heatmap, and drawer charts', () => {
  const { App, Charts } = createUISandbox();

  function traceWriteBeforeRead(elements, runFn) {
    let hasWritten = false;
    const violations = [];
    for (const { name, el } of elements) {
      const origW = el.clientWidth;
      const origH = el.clientHeight;
      Object.defineProperty(el, 'clientWidth', {
        configurable: true,
        get() {
          if (hasWritten) violations.push(`${name}.clientWidth read after DOM write`);
          return origW;
        }
      });
      Object.defineProperty(el, 'clientHeight', {
        configurable: true,
        get() {
          if (hasWritten) violations.push(`${name}.clientHeight read after DOM write`);
          return origH;
        }
      });
      const origToggle = el.classList.toggle.bind(el.classList);
      el.classList.toggle = (...args) => { hasWritten = true; return origToggle(...args); };
      let hVal = el.hidden;
      Object.defineProperty(el, 'hidden', {
        configurable: true,
        get() { return hVal; },
        set(v) { hasWritten = true; hVal = v; }
      });
      const origInnerDesc = Object.getOwnPropertyDescriptor(el, 'innerHTML');
      Object.defineProperty(el, 'innerHTML', {
        configurable: true,
        get() { return origInnerDesc.get.call(el); },
        set(v) { hasWritten = true; origInnerDesc.set.call(el, v); }
      });
      const origTextDesc = Object.getOwnPropertyDescriptor(el, 'textContent');
      Object.defineProperty(el, 'textContent', {
        configurable: true,
        get() { return origTextDesc.get.call(el); },
        set(v) { hasWritten = true; origTextDesc.set.call(el, v); }
      });
    }
    runFn();
    return violations;
  }

  Charts.sparkline = () => {};
  Charts.line = () => {};
  Charts.bar = () => ({ bucketSize: 1, bucketCount: 3, totalCount: 3, bucketed: false, partialTailCount: 0, normalized: false, validSamples: 3 });
  Charts.hBar = () => {};
  Charts.heatmap = () => {};

  const agg = initServerAggDataset(App, { models: ['m1'], workspaces: ['w1'] });

  const v1 = traceWriteBeforeRead([
    { name: 'sparkTotal', el: App.dom.sparkTotal },
    { name: 'sparkInput', el: App.dom.sparkInput }
  ], () => App.renderSparklines(agg, { sparkTotal: 200, sparkInput: 200 }));
  assert.deepEqual(v1, [], 'renderSparklines must not read clientHeight/clientWidth after writes');

  const v2 = traceWriteBeforeRead([
    { name: 'chartSpeedModels', el: App.dom.chartSpeedModels },
    { name: 'chartSpeedModels2', el: App.dom.chartSpeedModels2 },
    { name: 'speedModelsGrid', el: App.dom.chartSpeedModels.parentNode }
  ], () => App.renderSpeedCharts(agg, {
    chartSpeedTrend: 600, chartSpeedHist: 400,
    speedModelsGrid: 1000, chartSpeedModels: 480, chartSpeedModels2: 480
  }));
  assert.deepEqual(v2, [], 'renderSpeedCharts must not read widths after toggling is-single/hidden');

  const v3 = traceWriteBeforeRead([
    { name: 'heatmapLayout', el: App.dom.heatmapLayout },
    { name: 'chartHeatmap', el: App.dom.chartHeatmap },
    { name: 'heatmapInsights', el: App.dom.heatmapInsights }
  ], () => App.renderHeatmapCard(agg, 680));
  assert.deepEqual(v3, [], 'renderHeatmapCard must not read widths after writing heatmap DOM');

  const v4 = traceWriteBeforeRead([
    { name: 'drawerRequestChart', el: App.dom.drawerRequestChart },
    { name: 'drawerSpeedChart', el: App.dom.drawerSpeedChart },
    { name: 'drawerChartCount', el: App.dom.drawerChartCount },
    { name: 'drawerSpeedCount', el: App.dom.drawerSpeedCount }
  ], () => App.renderDrawerCharts({
    labels: ['#1', '#2', '#3'],
    values: [100, 200, 300],
    speeds: [20, 30, 40],
    durs: [1, 1, 1],
    validCount: 3,
    count: 3,
    hasSubs: false
  }));
  assert.deepEqual(v4, [], 'renderDrawerCharts must read both chart widths before writing DOM');
});

test('render-model-table caches per-model speed quantiles across repeated pricing edits', () => {
  const { App } = createUISandbox();
  App.state.raw = { models: ['claude-sonnet-4', 'gemini-2.5-pro'], workspaces: ['ws'], conversations: [] };
  App.state.modelColorMap = ['#818cf8', '#38bdf8'];

  let sortCalls = 0;
  const origSort = App.sortNumeric;
  App.sortNumeric = (arr) => {
    sortCalls += 1;
    return origSort(arr);
  };

  const agg = {
    totalTokens: 2000,
    modelTotals: [1000, 1000],
    modelReqs: [5, 5],
    modelInput: [500, 500],
    modelCache: [400, 400],
    modelOutput: [100, 100],
    modelSpeeds: [
      { speeds: [30, 50, 40, 60, 70], outSum: 100, durSum: 2 },
      { speeds: [80, 90, 75, 110, 95], outSum: 100, durSum: 2 }
    ],
    derived: {}
  };

  const rows1 = App.buildModelSummaryRows(agg);
  assert.equal(sortCalls, 2, 'first call should sort each model speedList once');
  assert.equal(rows1[0].speedP50, 50);
  assert.equal(rows1[1].speedP50, 90);

  App.state.pricing.overrides = { 'claude-sonnet-4': { in: 9, cache: 1, out: 30 } };
  App.buildModelSummaryRows(agg);
  App.state.pricing.currency = 'CNY';
  App.buildModelSummaryRows(agg);
  App.buildModelSummaryRows(agg);

  assert.equal(sortCalls, 2, 'subsequent pricing re-renders must reuse cached model speed quantiles');
});

test('charts-tooltip uses passive scroll/wheel, invokes onReset on hide, skips redundant style writes, and refreshes stale svgRect during transitions', () => {
  const nowRef = { value: 1000 };
  const { ctx, Charts, createMockElement } = createUISandbox({ nowRef });

  const svg = createMockElement('svg');
  let rectLeft = 900;
  svg.getBoundingClientRect = () => ({ left: rectLeft, top: 100, right: rectLeft + 500, bottom: 300, width: 500, height: 200 });

  let lastHoverIdx = -1;
  Charts._.attachPlotHover(
    svg,
    500,
    200,
    (x) => (x >= 0 && x <= 500 ? Math.floor(x / 100) : -1),
    (idx) => { lastHoverIdx = idx; },
    (tip, idx) => { tip.textContent = 'bar-' + idx; },
    Charts._.getThemeTokens()
  );

  const scrollLs = ctx.getWindowListeners('scroll');
  const wheelLs = ctx.getWindowListeners('wheel');
  assert.ok(scrollLs.length > 0 && scrollLs.every((l) => l.opts && l.opts.passive === true), 'scroll listener must use { passive: true }');
  assert.ok(wheelLs.length > 0 && wheelLs.every((l) => l.opts && l.opts.passive === true), 'wheel listener must use { passive: true }');

  svg.dispatch('pointerenter', { clientX: 950, clientY: 150 });
  assert.equal(lastHoverIdx, 0);

  nowRef.value += 20;
  rectLeft = 400;
  svg.dispatch('pointermove', { clientX: 650, clientY: 150 });
  assert.equal(lastHoverIdx, 2, 'attachPlotHover must refresh moving svgRect during drawer slide');

  nowRef.value += 20;
  svg.dispatch('pointermove', { clientX: 650, clientY: 150 });
  rectLeft = 200;
  ctx.dispatchWindow('transitionend', { propertyName: 'transform' });
  nowRef.value += 5;
  svg.dispatch('pointermove', { clientX: 650, clientY: 150 });
  assert.equal(lastHoverIdx, 4, 'transitionend must invalidate cached svgRect immediately');

  const tipEl = ctx.document.body.children.find((c) => c.getAttribute && c.getAttribute('data-charts-tooltip') === '1');
  assert.ok(tipEl, 'tooltip DOM element should exist');
  tipEl.resetStyleWrites();
  svg.dispatch('pointermove', { clientX: 650, clientY: 150 });
  assert.equal(tipEl.__styleWrites, 0, 'identical pointer coordinates must not perform redundant style writes');

  let resetCount = 0;
  Charts.tooltip.show(
    { clientX: 100, clientY: 100 },
    { id: 'ws-tile-detached' },
    (t) => { t.textContent = 'ws'; },
    () => {
      resetCount += 1;
      Charts.tooltip.hide();
    }
  );
  Charts.tooltip.hide();
  assert.equal(resetCount, 1, 'Charts.tooltip.hide() must invoke onReset exactly once even with re-entrant hide()');

  tipEl.resetStyleWrites();
  Charts.tooltip.hide();
  assert.equal(tipEl.__styleWrites, 0, 'calling hide() when already hidden must skip redundant style writes');
});
