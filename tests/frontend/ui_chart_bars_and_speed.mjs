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
