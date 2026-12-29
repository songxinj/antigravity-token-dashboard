// stackedBar Y-axis fit (0 overshoot), >170-step tail normalization, and zero-speed sample rendering
import test from 'node:test';
import assert from 'node:assert/strict';
import { createUISandbox } from './helpers/ui_sandbox.mjs';

test('stackedBar fits segment gaps and min heights strictly within true Y-axis scale line (0 overshoot)', () => {
  const { Charts, createMockElement } = createUISandbox();
  const container = createMockElement('div');

  Charts.stackedBar(container, {
    labels: ['Normal', 'TinyFlanks', 'ThreeTiny'],
    width: 480,
    height: 220,
    series: [
      { name: '输入', values: [10, 0.1, 0.1], color: '#38bdf8' },
      { name: '缓存', values: [35, 49.8, 0.1], color: '#818cf8' },
      { name: '输出', values: [5, 0.1, 0.1], color: '#fb7185' }
    ]
  });

  const svg = container.children[0];
  assert.equal(svg.tagName, 'SVG');

  const gridLines = svg.querySelectorAll('line').filter((l) => l.getAttribute('x1') !== l.getAttribute('x2'));
  const ys = gridLines.map((l) => Number(l.getAttribute('y1')));
  const yTop = Math.min(...ys);
  const yBase = Math.max(...ys);
  const plotH = yBase - yTop;
  assert.ok(plotH > 100);

  const segNodes = svg.querySelectorAll('rect').concat(svg.querySelectorAll('path'))
    .filter((n) => n.getAttribute('fill') && ['#38bdf8', '#818cf8', '#fb7185'].includes(n.getAttribute('fill')));

  function getSegYBounds(node) {
    if (node.tagName === 'RECT') {
      const y = Number(node.getAttribute('y'));
      const h = Number(node.getAttribute('height'));
      return { top: y, bottom: y + h, x: Number(node.getAttribute('x')) };
    }
    const d = node.getAttribute('d') || '';
    const mMove = /^M([\d.-]+)\s+([\d.-]+)/.exec(d);
    const qMatch = /Q[\d.-]+\s+([\d.-]+)/.exec(d);
    const vMatch = /V([\d.-]+)/.exec(d);
    return {
      top: qMatch ? Number(qMatch[1]) : Number(vMatch[1]),
      bottom: Number(mMove[2]),
      x: Number(mMove[1])
    };
  }

  const colMap = new Map();
  for (const node of segNodes) {
    const b = getSegYBounds(node);
    if (b.bottom < yTop - 1) continue;
    const key = Math.round(b.x);
    if (!colMap.has(key)) colMap.set(key, []);
    colMap.get(key).push(b);
  }
  const cols = Array.from(colMap.entries()).sort((a, b) => a[0] - b[0]).map((e) => e[1]);
  assert.equal(cols.length, 3, 'should render 3 stacked columns');

  const scaleMax = Charts.niceScale(50, 4).max;
  const expectedTop50 = yBase - (50 / scaleMax) * plotH;

  for (const colIdx of [0, 1]) {
    const minTop = Math.min(...cols[colIdx].map((b) => b.top));
    const maxBot = Math.max(...cols[colIdx].map((b) => b.bottom));
    assert.ok(minTop >= expectedTop50 - 0.05, `col ${colIdx} overshot true Y-axis line`);
    assert.ok(Math.abs(minTop - expectedTop50) <= 0.15);
    assert.ok(Math.abs(maxBot - yBase) <= 0.15);
  }
});

test('bar >170-step sum bucketing normalizes partial tail bucket (no cliff) and annotates subtitle & tooltip', () => {
  const { App, Charts, createMockElement } = createUISandbox();
  const n = 171;
  const labels = Array.from({ length: n }, (_, i) => '#' + (i + 1));
  const values = new Array(n).fill(100000);
  const container = createMockElement('div');

  const meta = Charts.bar(container, {
    labels,
    values,
    color: '#818cf8',
    bucketMode: 'sum',
    unit: 'Token',
    metricLabel: 'Token',
    width: 480
  });

  assert.equal(meta.bucketed, true);
  assert.equal(meta.bucketSize, 2);
  assert.equal(meta.partialTailCount, 1);
  assert.equal(meta.normalized, true);

  const svg = container.children[0];
  const barRects = svg.querySelectorAll('rect').filter((r) => r.getAttribute('fill') === '#818cf8');
  assert.equal(barRects.length, 86);

  const firstH = Number(barRects[0].getAttribute('height'));
  const tailRect = barRects[barRects.length - 1];
  const tailH = Number(tailRect.getAttribute('height'));
  assert.equal(tailRect.getAttribute('data-partial-bucket'), '1');
  assert.ok(Math.abs(tailH - firstH) <= 0.1);

  App.renderDrawerCharts({
    labels,
    values,
    speeds: new Array(n).fill(null),
    durs: new Array(n).fill(0),
    validCount: 0,
    count: n,
    hasSubs: false
  });
  assert.match(App.dom.drawerChartCount.textContent, /按每 2 步均值聚合/);
});

test('speed chart handles dur>0, out===0 consistently between header sample count and rendered chart', () => {
  const { App } = createUISandbox();

  App.renderDrawerCharts({
    labels: ['#1', '#2', '#3'],
    values: [1000, 2000, 3000],
    speeds: [0, 0, 0],
    durs: [1.2, 1.5, 0.8],
    validCount: 3,
    count: 3,
    hasSubs: false
  });
  assert.match(App.dom.drawerSpeedCount.textContent, /有效样本 3 \/ 3/);
  const svgZero = App.dom.drawerSpeedChart.children[0];
  assert.equal(svgZero.tagName, 'SVG');
  assert.equal(svgZero.querySelectorAll('rect[data-zero-sample="1"]').length, 3);

  App.renderDrawerCharts({
    labels: ['#1', '#2', '#3'],
    values: [1000, 2000, 3000],
    speeds: [null, null, null],
    durs: [0, 0, 0],
    validCount: 0,
    count: 3,
    hasSubs: false
  });
  assert.match(App.dom.drawerSpeedCount.textContent, /有效样本 0 \/ 3/);
  const emptySvg = App.dom.drawerSpeedChart.children[0];
  assert.ok(emptySvg);
  assert.equal(emptySvg.querySelectorAll('rect').length, 0);
  const emptyText = emptySvg.querySelectorAll('text').map((t) => t.textContent).join(' ');
  assert.match(emptyText, /无有效速度样本/);
});

test('niceScale, line, sparkline handle Infinity/extreme/subnormal/negative values without NaN or infinite loop', () => {
  const { App, Charts, createMockElement, ctx } = createUISandbox();

  for (const bad of [Infinity, -Infinity, NaN, 0, -10]) {
    const s = Charts.niceScale(bad, 4, false);
    assert.ok(Number.isFinite(s.max) && s.max > 0);
    assert.ok(s.ticks.length >= 2 && s.ticks.every(Number.isFinite));
  }

  const huge = Charts.niceScale(1.7e308, 4, false);
  assert.ok(Number.isFinite(huge.max) && huge.max > 0);
  assert.ok(huge.ticks.length <= 21 && huge.ticks.every(Number.isFinite));

  const tiny = Charts.niceScale(1e-22, 4, false);
  assert.ok(Number.isFinite(tiny.max) && tiny.max > 0);
  assert.ok(tiny.ticks.length >= 2 && tiny.ticks.every(Number.isFinite));

  const lineEl = createMockElement('div');
  Charts.line(lineEl, {
    labels: ['a', 'b', 'c'],
    series: [{ name: 's', values: [-1e308, 0, 1e308] }],
    width: 400,
    height: 200
  });
  const lineSvg = lineEl.children[0];
  assert.equal(lineSvg.tagName, 'SVG');
  const lineCoords = lineSvg.querySelectorAll('path').map((p) => p.getAttribute('d')).join(' ');
  assert.equal(/NaN|Infinity/.test(lineCoords), false, 'line path must never contain NaN/Infinity');

  const negEl = createMockElement('div');
  Charts.line(negEl, {
    labels: ['a', 'b'],
    series: [{ name: 'neg', values: [-7, 3] }],
    integerTicks: true,
    width: 400,
    height: 200
  });
  const negTexts = negEl.children[0].querySelectorAll('text').map((t) => t.textContent);
  assert.ok(negTexts.some((t) => t.includes('-')), 'signed line chart must render negative ticks');

  const sparkEl = createMockElement('div');
  Charts.sparkline(sparkEl, {
    values: [-1e308, 1e308],
    labels: ['a', 'b'],
    width: 200,
    height: 46,
    fillHeight: true
  });
  const sparkSvg = sparkEl.children[0];
  assert.equal(sparkSvg.style.height, '100%');
  const sparkPath = sparkSvg.querySelectorAll('path').map((p) => p.getAttribute('d')).join(' ');
  assert.equal(/NaN|Infinity/.test(sparkPath), false, 'sparkline path must never contain NaN/Infinity');

  ctx.innerWidth = 900;
  let capturedHeroH = 0;
  let ttftOptions;
  App.dom.sparkTtft = createMockElement('div');
  const origSpark = Charts.sparkline;
  Charts.sparkline = (el, opts) => {
    if (el === App.dom.sparkTtft) ttftOptions = opts;
    if (el === App.dom.sparkTotal) {
      capturedHeroH = opts.height;
      assert.equal(opts.fillHeight, true);
    }
  };
  App.renderSparklines({
    reqCount: 1,
    ttftTrend: { labels: ['13:30', '13:40', '13:50', '14:00'], p50: [4.36, null, null, 4.65] },
    speedSampleCount: 0,
    dailyKeys: ['2026-11-27'],
    dailyMap: new Map([['2026-11-27', { total: 100, input: 50, cache_read: 30, output: 20, requests: 1, rootSet: new Set(['c1']) }]]),
    dailySpeedMap: new Map(),
    derived: {}
  }, { sparkTotal: 300 });
  Charts.sparkline = origSpark;
  assert.equal(ttftOptions.connectNulls, true);
  assert.deepEqual(ttftOptions.values, [4.36, null, null, 4.65]);
  assert.equal(ttftOptions.labels[2], '13:50');
  assert.equal(capturedHeroH, 72, 'hero sparkline should match the compact summary card');
});

test('donut marks clickable:false ("其他") slice/row as non-button with default cursor', () => {
  const { Charts, createMockElement } = createUISandbox();
  const el = createMockElement('div');
  let clicks = 0;
  Charts.donut(el, {
    items: [
      { key: 0, name: 'Model A', value: 80, clickable: true },
      { key: null, name: '其他 2 个模型', value: 20, clickable: false }
    ],
    width: 520,
    height: 224,
    onItemClick: () => { clicks += 1; }
  });
  const svg = el.children[0];
  const buttons = svg.querySelectorAll('g[role="button"]');
  assert.equal(buttons.length, 1, 'only clickable model row should have role="button"');
  buttons[0].dispatch('click', {});
  assert.equal(clicks, 1);
});

test('sparkline connectNulls draws continuous path, snaps hover via O(log n) binary search, and renders daily speed/TTFT labels', () => {
  const { App, Charts, createMockElement } = createUISandbox();

  // 1. connectNulls bridges interior null buckets and snaps hover to nearest valid point
  const sparkEl = createMockElement('div');
  Charts.sparkline(sparkEl, {
    values: [10, null, null, null, 50],
    labels: ['2026-12-20', '2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24'],
    connectNulls: true,
    format: (v) => `${v} tok/s`,
    width: 210,
    height: 40
  });
  const svg = sparkEl.children[0];
  svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 210, height: 40 });
  const strokePaths = svg.querySelectorAll('path').filter((p) => p.getAttribute('fill') === 'none');
  assert.equal(strokePaths.length, 1, 'connectNulls:true must connect across null buckets as one continuous path');

  const hoverDot = svg.querySelectorAll('circle').slice(-1)[0];
  const guideLine = svg.querySelectorAll('line').slice(-1)[0];
  // padX=5, innerW=200 => idx 0 at x=5, idx 4 at x=205, midpoint x=105
  // Hover at x=80 (over null bucket idx 1/2, closer to idx 0 at x=5) -> must snap to x=5 (idx 0)
  svg.dispatch('pointerenter', { clientX: 80, clientY: 20 });
  assert.equal(hoverDot.getAttribute('opacity'), '1', 'hovering over null interior must snap to valid point');
  assert.equal(hoverDot.getAttribute('cx'), '5.0');
  assert.equal(guideLine.getAttribute('x1'), '5.0');

  // Hover at x=140 (over null bucket idx 2/3, closer to idx 4 at x=205) -> must snap to x=205 (idx 4)
  svg.dispatch('pointermove', { clientX: 140, clientY: 20 });
  assert.equal(hoverDot.getAttribute('opacity'), '1');
  assert.equal(hoverDot.getAttribute('cx'), '205.0');

  // 2. Large sparse array (2048 slots) verifies binary-search snapping accuracy at interior & bounds
  const bigN = 2049;
  const bigVals = new Array(bigN).fill(null);
  bigVals[0] = 10;
  bigVals[512] = 30;
  bigVals[1536] = 70;
  bigVals[2048] = 90;
  const bigEl = createMockElement('div');
  Charts.sparkline(bigEl, { values: bigVals, connectNulls: true, width: 210, height: 40 });
  const bigSvg = bigEl.children[0];
  bigSvg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 210, height: 40 });
  const bigDot = bigSvg.querySelectorAll('circle').slice(-1)[0];
  // idx 512 is at x = 5 + (512/2048)*200 = 55; idx 1536 is at x = 155; midpoint = 105
  bigSvg.dispatch('pointerenter', { clientX: 95, clientY: 20 });
  assert.equal(bigDot.getAttribute('cx'), '55.0');
  bigSvg.dispatch('pointermove', { clientX: 115, clientY: 20 });
  assert.equal(bigDot.getAttribute('cx'), '155.0');

  // 3. renderSparklines passes daily YYYY-MM-DD labels to sparkSpeed & sparkTtft
  let speedOpts = null;
  let ttftOpts = null;
  App.dom.sparkSpeed = createMockElement('div');
  App.dom.sparkTtft = createMockElement('div');
  const origSpark = Charts.sparkline;
  Charts.sparkline = (el, opts) => {
    if (el === App.dom.sparkSpeed) speedOpts = opts;
    if (el === App.dom.sparkTtft) ttftOpts = opts;
  };
  const aggWithSparkSpeed = App.adaptServerOverviewToAgg({
    kpi: { total: 900, input: 300, cache_read: 400, output: 200, requests: 6, main_convs: 2 },
    sparklines: {
      labels: ['2026-12-23', '2026-12-24', '2026-12-25'],
      tooltip_labels: ['2026-12-23', '2026-12-24', '2026-12-25'],
      total: [0, 400, 500],
      speed: [null, 42.5, 68.0],
      ttft: [null, 0.35, 0.22]
    },
    speed: {
      valid_samples: 4,
      ttft_samples: 4,
      ttft_p50_s: 0.28,
      ttft_trend: { labels: ['2026-12-23', '2026-12-24', '2026-12-25'], p50: [null, 0.35, 0.22] },
      trend: { mode: 'daily', labels: ['12-23', '12-24', '12-25'], tooltip_labels: ['2026-12-23', '2026-12-24', '2026-12-25'], p50: [null, 42.5, 68.0], p90: [null, 55, 80] }
    }
  });
  App.renderSparklines(aggWithSparkSpeed, { sparkSpeed: 200, sparkTtft: 200 });
  Charts.sparkline = origSpark;
  assert.ok(speedOpts, 'sparkSpeed must be rendered');
  assert.deepEqual(speedOpts.labels, ['2026-12-24', '2026-12-25']);
  assert.deepEqual(speedOpts.values, [42.5, 68.0]);
  assert.equal(speedOpts.connectNulls, true);
  assert.ok(ttftOpts, 'sparkTtft must be rendered');
  assert.deepEqual(ttftOpts.labels, ['2026-12-24', '2026-12-25']);
  assert.deepEqual(ttftOpts.values, [0.35, 0.22]);

  // 4. On >60d ranges where speed.ttft_trend is weekly, #sparkTtft must prefer daily sparklines.ttft
  let dailyTtftOpts = null;
  Charts.sparkline = (el, opts) => {
    if (el === App.dom.sparkTtft) dailyTtftOpts = opts;
  };
  const weeklyOverviewAgg = App.adaptServerOverviewToAgg({
    kpi: { total: 4000, input: 1000, cache_read: 2000, output: 1000, requests: 20, main_convs: 4 },
    sparklines: {
      labels: ['2026-10-01', '2026-10-02', '2026-10-03', '2026-12-25'],
      tooltip_labels: ['2026-10-01', '2026-10-02', '2026-10-03', '2026-12-25'],
      total: [1000, 1000, 1000, 1000],
      ttft: [0.5, null, 0.7, 0.4]
    },
    speed: {
      valid_samples: 20,
      ttft_samples: 20,
      ttft_p50_s: 0.5,
      ttft_trend: { mode: 'weekly', labels: ['10-01 周', '12-21 周'], p50: [0.6, 0.4], p90: [1.0, 0.8] },
      trend: { mode: 'weekly', labels: ['10-01 周', '12-21 周'], p50: [50, 60], p90: [80, 90] }
    }
  });
  App.renderSparklines(weeklyOverviewAgg, { sparkTtft: 200 });
  Charts.sparkline = origSpark;
  assert.deepEqual(Array.from(dailyTtftOpts.labels), ['2026-10-01', '2026-10-02', '2026-10-03', '2026-12-25']);
  assert.deepEqual(Array.from(dailyTtftOpts.values), [0.5, null, 0.7, 0.4]);
});

test('Speed section dual-pillar stats, plain-Chinese labels, TTFT charts, view-mode switcher, model ranking & empty fallback', () => {
  const { App, Charts, getEl, createMockElement } = createUISandbox();

  // Wire segmented toggle buttons to test active/aria-pressed transitions
  const btnSpeed = createMockElement('button', { 'data-speed-rank': 'speed', 'aria-pressed': 'true' });
  btnSpeed.classList.add('seg-btn', 'active');
  const btnTtft = createMockElement('button', { 'data-speed-rank': 'ttft', 'aria-pressed': 'false' });
  btnTtft.classList.add('seg-btn');
  App.dom.speedModelsModeButtons = [btnSpeed, btnTtft];

  const captured = { line: [], bar: [], hBar: [] };
  const origLine = Charts.line;
  const origBar = Charts.bar;
  const origHBar = Charts.hBar;
  Charts.line = (el, opts) => { captured.line.push({ el, opts }); return origLine(el, opts); };
  Charts.bar = (el, opts) => { captured.bar.push({ el, opts }); return origBar(el, opts); };
  Charts.hBar = (el, opts) => { captured.hBar.push({ el, opts }); return origHBar(el, opts); };

  App.state.raw = { models: ['FastModel', 'SlowModel', 'TinyModel'], generated_at: '', root: '' };
  const agg = App.adaptServerOverviewToAgg({
    kpi: { total: 5000, input: 2000, cache_read: 2000, output: 1000, requests: 40, main_convs: 4 },
    trend: { mode: 'daily', labels: ['12-24', '12-25'], input: [1000, 1000], cache_read: [1000, 1000], output: [500, 500], cumulative: [2500, 5000] },
    sparklines: { labels: ['2026-12-24', '2026-12-25'], total: [2500, 2500] },
    speed: {
      valid_samples: 36,
      total_requests: 40,
      valid_output: 1000,
      total_dur_s: 12.5,
      weighted_speed: 80.0,
      p50_speed: 75.0,
      p90_speed: 120.0,
      avg_dur_s: 0.35,
      histogram: [0, 2, 8, 12, 10, 4, 0, 0, 0],
      trend: { mode: 'daily', labels: ['12-24', '12-25'], tooltip_labels: ['2026-12-24', '2026-12-25'], p50: [70, 80], p90: [110, 130] },
      ttft_samples: 30,
      ttft_p50_s: 1.45,
      ttft_p90_s: 4.8,
      ttft_avg_s: 2.15,
      ttft_valid_sum_s: 64.5,
      ttft_bins: [6, 10, 9, 4, 1, 0],
      ttft_trend: {
        mode: 'daily',
        subtitle: '按本地自然日统计 P50 / P90（共 2 天，越低越快）',
        labels: ['12-24', '12-25'],
        tooltip_labels: ['2026-12-24', '2026-12-25'],
        p50: [1.6, 1.3],
        p90: [5.2, 4.4]
      }
    },
    models_summary: [
      { model_idx: 0, name: 'FastModel', requests: 20, input: 1000, cache_read: 1000, output: 500, total: 2500, speed_samples: 18, weighted_speed: 95, p50_speed: 92, p90_speed: 130, ttft_samples: 15, p50_ttft_s: 0.65, p90_ttft_s: 1.8, avg_ttft_s: 0.9 },
      { model_idx: 1, name: 'SlowModel', requests: 16, input: 800, cache_read: 800, output: 400, total: 2000, speed_samples: 15, weighted_speed: 62, p50_speed: 60, p90_speed: 90, ttft_samples: 12, p50_ttft_s: 3.2, p90_ttft_s: 7.5, avg_ttft_s: 3.9 },
      { model_idx: 2, name: 'TinyModel', requests: 4, input: 200, cache_read: 200, output: 100, total: 500, speed_samples: 3, weighted_speed: 150, p50_speed: 150, p90_speed: 160, ttft_samples: 3, p50_ttft_s: 0.2, p90_ttft_s: 0.4, avg_ttft_s: 0.25 }
    ],
    workspaces: []
  });
  App.state.agg = agg;

  App.renderSpeedSection(agg, { chartSpeedTrend: 500, chartSpeedHist: 400, chartTtftTrend: 500, chartTtftHist: 400, chartSpeedModels: 800 });

  // Dual-pillar Throughput & TTFT metrics + coverage bars
  assert.equal(App.dom.speedValP50.textContent, '75.0 tok/s');
  assert.equal(App.dom.speedSubP50.textContent, '一半请求快于此值 · 36 条样本');
  assert.equal(App.dom.speedValP90.textContent, '120 tok/s');
  assert.equal(App.dom.speedSubP90.textContent, '90% 请求速度 ≤ 此值');
  assert.equal(App.dom.speedValCoverage.textContent, '90.0%');
  assert.equal(getEl('speedCovBar').style.width, '90.0%');

  assert.equal(App.dom.speedValTtftP50.textContent, '1.45 s');
  assert.equal(App.dom.speedSubTtftP50.textContent, '一半请求在此时间内出首字 · 30 条样本');
  assert.equal(App.dom.speedValTtftP90.textContent, '4.80 s');
  assert.equal(App.dom.speedSubTtftP90.textContent, '90% 请求首字 ≤ 此值');
  assert.equal(App.dom.speedValTtftAvg.textContent, '2.15 s');
  assert.equal(App.dom.speedSubTtftAvg.textContent, '累计等待 1 分 5 秒 · 30 样本');
  assert.equal(getEl('speedValTtftCov').textContent, '75.0%');
  assert.equal(getEl('speedTtftCovBar').style.width, '75.0%');

  // Default view is single-band 'speed' (compact height; TTFT band hidden until switched)
  assert.equal(getEl('speedBandThroughput').hidden, false);
  assert.equal(getEl('speedBandLatency').hidden, true);
  const speedLineCall = captured.line.find((c) => c.el === App.dom.chartSpeedTrend);
  assert.ok(speedLineCall, 'chartSpeedTrend must be rendered by default');
  assert.deepEqual(Array.from(speedLineCall.opts.series, (s) => s.name), ['中位数', '90 分位 (P90)']);
  assert.equal(captured.line.find((c) => c.el === App.dom.chartTtftTrend), undefined, 'hidden TTFT trend skipped in speed view');

  // 2-way workspace toggle ('speed' <-> 'ttft'; removed 'both' mode is ignored)
  App.setSpeedViewMode('both');
  assert.equal(getEl('speedBandThroughput').hidden, false);
  assert.equal(getEl('speedBandLatency').hidden, true);

  App.setSpeedViewMode('ttft');
  assert.equal(App.state.speedViewMode, 'ttft');
  assert.equal(getEl('speedBandThroughput').hidden, true);
  assert.equal(getEl('speedBandLatency').hidden, false);

  const ttftLineCall = captured.line.find((c) => c.el === App.dom.chartTtftTrend);
  assert.ok(ttftLineCall, 'chartTtftTrend must be rendered when switched to ttft view');
  assert.equal(ttftLineCall.opts.connectNulls, true);
  assert.equal(ttftLineCall.opts.series.length, 2);
  assert.deepEqual(Array.from(ttftLineCall.opts.series, (s) => s.name), ['中位数', '90 分位 (P90)']);
  assert.equal(App.dom.ttftTrendSub.textContent, '按本地自然日统计中位数 / P90（共 2 天，越低越快）');
  assert.deepEqual(Array.from(ttftLineCall.opts.tooltipLabels), ['2026-12-24', '2026-12-25']);
  assert.equal(App.formatTtftAxis(0.45), '450ms');
  assert.equal(App.formatTtftAxis(2.5), '2.5s');

  const ttftBarCall = captured.bar.find((c) => c.el === App.dom.chartTtftHist);
  assert.ok(ttftBarCall, 'chartTtftHist must be rendered when switched to ttft view');
  assert.deepEqual(Array.from(ttftBarCall.opts.labels), ['<1s', '1–2s', '2–5s', '5–10s', '10–20s', '20s+']);
  assert.deepEqual(Array.from(ttftBarCall.opts.values), [6, 10, 9, 4, 1, 0]);

  App.setSpeedViewMode('speed');
  assert.equal(getEl('speedBandThroughput').hidden, false);
  assert.equal(getEl('speedBandLatency').hidden, true);

  // Speed ranking default includes TTFT P50 in subtext & filters <10 samples
  const speedRankCall = captured.hBar[captured.hBar.length - 1];
  assert.equal(speedRankCall.opts.items.length, 2);
  assert.equal(speedRankCall.opts.items[0].name, 'FastModel');
  assert.equal(speedRankCall.opts.metricLabel, '速度中位数');
  assert.match(speedRankCall.opts.items[0].sub, /首字 650 ms/);

  // Toggle to TTFT model ranking (ascending by p50_ttft_s, >=10 samples, maxValue = slowest)
  App.setSpeedModelsMode('ttft');
  assert.equal(App.state.speedModelsMode, 'ttft');
  assert.equal(btnTtft.getAttribute('aria-pressed'), 'true');
  assert.equal(btnSpeed.getAttribute('aria-pressed'), 'false');
  assert.equal(App.dom.speedModelsTitle.textContent, '模型首字延迟排行榜');
  const ttftRankCall = captured.hBar[captured.hBar.length - 1];
  assert.equal(ttftRankCall.opts.metricLabel, '首字中位数');
  assert.deepEqual(Array.from(ttftRankCall.opts.items, (it) => it.name), ['FastModel', 'SlowModel']);
  assert.equal(ttftRankCall.opts.maxValue, 3.2);
  assert.match(ttftRankCall.opts.items[0].sub, /平均 900 ms · 慢响 1\.80 s · 15 样本/);

  // Client-side / offline fallback derivation without serverModelsSummary
  const offlineAgg = {
    reqCount: 20,
    speedSampleCount: 0,
    dailyKeys: ['2026-12-24', '2026-12-25'],
    dailyTtftMap: new Map([['2026-12-24', [1.0, 2.0]], ['2026-12-25', [0.5, 1.5]]]),
    ttftSamples: 12,
    modelTtfts: [
      Array.from({ length: 10 }, () => 2.5),
      Array.from({ length: 12 }, () => 0.8)
    ],
    derived: {}
  };
  const offTrend = App.getTtftTrendData(offlineAgg);
  assert.deepEqual(Array.from(offTrend.tooltipLabels), ['2026-12-24', '2026-12-25']);
  assert.equal(offTrend.p50.length, 2);
  const offModels = App.getModelTtftItems(offlineAgg);
  assert.deepEqual(Array.from(offModels.items, (it) => it.name), ['SlowModel', 'FastModel']);

  // Empty / zero-TTFT fallback (e.g. schema < 4 or no TTFT samples) in TTFT view
  const emptyAgg = App.adaptServerOverviewToAgg({
    kpi: { total: 100, input: 50, cache_read: 30, output: 20, requests: 2, main_convs: 1 },
    speed: { valid_samples: 0, total_requests: 2, histogram: [0,0,0,0,0,0,0,0,0], trend: {}, ttft_samples: 0, ttft_p50_s: null, ttft_p90_s: null, ttft_avg_s: null, ttft_bins: [0,0,0,0,0,0], ttft_trend: { labels: [], p50: [], p90: [] } },
    models_summary: [],
    workspaces: []
  });
  App.state.agg = emptyAgg;
  App.state.speedViewMode = 'ttft';
  captured.line.length = 0;
  captured.bar.length = 0;
  captured.hBar.length = 0;
  App.renderSpeedSection(emptyAgg, { chartSpeedTrend: 500, chartSpeedHist: 400, chartTtftTrend: 500, chartTtftHist: 400, chartSpeedModels: 800 });
  assert.equal(App.dom.speedValTtftP50.textContent, '—');
  assert.equal(App.dom.speedValTtftP90.textContent, '—');
  assert.equal(App.dom.speedValTtftAvg.textContent, '—');
  assert.equal(App.dom.speedSubTtftAvg.textContent, '暂无首 Token 计时');
  assert.equal(getEl('speedValTtftCov').textContent, '0.0%');
  assert.equal(getEl('speedTtftCovBar').style.width, '0.0%');
  const emptyTtftLine = captured.line.find((c) => c.el === App.dom.chartTtftTrend);
  assert.equal(emptyTtftLine.opts.series.length, 0);
  const emptyTtftBar = captured.bar.find((c) => c.el === App.dom.chartTtftHist);
  assert.equal(emptyTtftBar.opts.values.length, 0);
  const emptyTtftRank = captured.hBar[captured.hBar.length - 1];
  assert.equal(emptyTtftRank.opts.emptyText, '暂无首 Token 计时样本');
  assert.equal(getEl('speedSection').classList.contains('is-empty'), true);
  assert.equal(getEl('speedPillars').hidden, true);
  assert.equal(getEl('speedWorkspace').hidden, true);
  assert.equal(getEl('speedModelsCard').hidden, true);
  assert.equal(getEl('speedSectionEmpty').hidden, false);
  assert.equal(getEl('speedSectionEmptyTitle').textContent, '当前请求无有效速度与首字样本');
  assert.equal(App.dom.speedValP50.classList.contains('is-muted'), true);
  assert.equal(App.dom.speedValTtftP50.classList.contains('is-muted'), true);
  assert.equal(getEl('speedWorkspace').classList.contains('is-empty'), true);
  assert.equal(getEl('speedWorkspaceEmpty').hidden, false);
  assert.equal(getEl('speedBandLatency').hidden, true);
  assert.equal(getEl('speedViewModeGroup').hidden, true);
  assert.equal(getEl('speedModelsCard').classList.contains('is-empty'), true);
  assert.equal(getEl('speedModelsBody').hidden, true);
  assert.equal(getEl('speedModelsEmpty').hidden, false);
  assert.equal(getEl('speedModelsModeGroup').hidden, true);
  assert.equal(getEl('speedModelsAllTimeBtn').hidden, true, 'models empty omits duplicate filter CTA when workspace is also empty');

  // Partial empty: speed has <10 samples/model, ttft has 0 samples
  App.state.preset = 'today';
  const sparseAgg = App.adaptServerOverviewToAgg({
    kpi: { total: 400, input: 150, cache_read: 150, output: 100, requests: 4, main_convs: 1 },
    speed: { valid_samples: 4, total_requests: 4, weighted_speed: 45, p50_speed: 44, p90_speed: 52, histogram: [0,0,1,3,0,0,0,0,0], trend: { labels: ['10:00'], p50: [44], p90: [52] }, ttft_samples: 0, ttft_bins: [0,0,0,0,0,0], ttft_trend: { labels: [], p50: [], p90: [] } },
    models_summary: [{ model_idx: 0, name: 'FastModel', requests: 4, input: 150, cache_read: 150, output: 100, total: 400, speed_samples: 4, p50_speed: 44, ttft_samples: 0 }],
    workspaces: []
  });
  App.state.agg = sparseAgg;
  App.state.speedViewMode = 'ttft';
  App.state.speedModelsMode = 'speed';
  App.renderSpeedSection(sparseAgg, { chartSpeedTrend: 500, chartSpeedHist: 400, chartTtftTrend: 500, chartTtftHist: 400, chartSpeedModels: 800 });
  assert.equal(getEl('speedSection').classList.contains('is-empty'), false);
  assert.equal(getEl('speedPillars').hidden, false);
  assert.equal(getEl('speedWorkspace').hidden, false);
  assert.equal(getEl('speedModelsCard').hidden, false);
  assert.equal(getEl('speedSectionEmpty').hidden, true);
  assert.equal(App.dom.speedValP50.classList.contains('is-muted'), false, 'populated speed value keeps accent gradient');
  assert.equal(App.dom.speedValTtftP50.classList.contains('is-muted'), true, 'empty ttft dash uses muted color');
  assert.equal(getEl('speedWorkspaceEmpty').hidden, false);
  assert.equal(getEl('speedViewModeGroup').hidden, false, 'keep view switcher when speed has data');
  assert.equal(getEl('speedWorkspaceSwitchBtn').hidden, false);
  assert.equal(getEl('speedWorkspaceSwitchBtn').textContent, '查看输出速度走势');
  getEl('speedWorkspaceSwitchBtn').dispatch('click', {});
  assert.equal(App.state.speedViewMode, 'speed');
  assert.equal(getEl('speedWorkspaceEmpty').hidden, true);
  assert.equal(getEl('speedBandThroughput').hidden, false);
  assert.equal(getEl('speedModelsEmpty').hidden, false);
  assert.equal(getEl('speedModelsEmptyTitle').textContent, '单模型样本不足 10 条');
  assert.equal(getEl('speedModelsAllTimeBtn').hidden, false, 'models empty surfaces all-time button when workspace has data');

  App.setSpeedViewMode('speed');
  App.setSpeedModelsMode('speed');
  Charts.line = origLine;
  Charts.bar = origBar;
  Charts.hBar = origHBar;
});

test('Tools section category cards and leaderboard rows render semantic SVG mini-icons instead of plain dots', () => {
  const { App } = createUISandbox();

  // Every defined category + unknown/XSS-like input safely produces a static SVG icon
  for (const def of App.TOOL_CATEGORY_DEFS) {
    const svg = App.getToolCategoryIconSvg(def.key, 'tools-cat-icon');
    assert.match(svg, /^<svg class="tools-cat-icon"[^>]*aria-hidden="true">.*<\/svg>$/);
  }
  const fallbackSvg = App.getToolCategoryIconSvg('<script>alert(1)</script>', 'evil-cls');
  assert.match(fallbackSvg, /^<svg class="tools-cat-icon"/);
  assert.equal(fallbackSvg.includes('<script>'), false);

  const tools = App.normalizeServerToolsSummary({
    total_calls: 100,
    ok_calls: 98,
    error_calls: 2,
    total_dur_s: 45,
    total_tokens: 50000,
    active_tools: 4,
    active_convs: 5,
    items: [
      { name: 'read_file', calls: 40, ok_calls: 40, total_dur_s: 10, total_tokens: 20000 },
      { name: 'edit_file', calls: 30, ok_calls: 29, error_calls: 1, total_dur_s: 12, total_tokens: 15000 },
      { name: 'run_command', calls: 20, ok_calls: 19, error_calls: 1, total_dur_s: 18, total_tokens: 10000 },
      { name: 'search_web', calls: 10, ok_calls: 10, total_dur_s: 5, total_tokens: 5000 }
    ]
  });
  const agg = { totalTokens: 100000, tools };
  App.state.agg = agg;
  App.renderToolsSection(agg);

  const catHtml = App.dom.toolsCatGrid.innerHTML;
  assert.equal((catHtml.match(/<svg class="tools-cat-icon"/g) || []).length, 4, 'each category card renders an SVG icon');
  assert.equal(catHtml.includes('tools-cat-dot'), false, 'category cards must not render legacy dot spans');

  const boardHtml = App.dom.toolsBoard.innerHTML;
  assert.equal((boardHtml.match(/<svg class="tools-row-icon"/g) || []).length, 4, 'each leaderboard row renders an SVG icon');
  assert.equal(boardHtml.includes('tools-dot'), false, 'leaderboard rows must not render legacy dot spans');
});
