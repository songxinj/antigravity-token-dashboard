// Date presets, PoP multiplier formatting, speed formatting, filter snapshots, and full shell module load tests
import test from 'node:test';
import assert from 'node:assert/strict';
import { createSandbox } from './helpers/sandbox.mjs';

test('Date Preset Ranges & Inference (today, 24h, yesterday, 7d, all, custom)', () => {
  const { AgyApp } = createSandbox();
  AgyApp.state.globalMinDate = '2026-01-01';
  AgyApp.state.globalMaxDate = '2026-11-30';

  const lateNight = new Date(2026, 10, 30, 23, 59, 10);
  const lateRange = AgyApp.computePresetRange('24h', lateNight);
  assert.equal(lateRange.rollingEndSec, Math.floor(new Date(2026, 11, 1, 0, 0, 0).getTime() / 1000));
  assert.equal(lateRange.endDate, '2026-12-01');

  const todayR = AgyApp.computePresetRange('today', lateNight);
  assert.equal(todayR.startDate, '2026-11-30');
  assert.equal(todayR.endDate, '2026-11-30');

  const yestR = AgyApp.computePresetRange('yesterday', lateNight);
  assert.equal(yestR.startDate, '2026-11-29');
  assert.equal(yestR.endDate, '2026-11-29');

  const weekR = AgyApp.computePresetRange('7d', lateNight);
  assert.equal(weekR.startDate, '2026-11-24');
  assert.equal(weekR.endDate, '2026-11-30');

  const allR = AgyApp.computePresetRange('all', lateNight);
  assert.equal(allR.startDate, '2026-01-01');
  assert.equal(allR.endDate, '2026-11-30');

  const nowToday = AgyApp.toLocalDateStr(new Date());
  assert.equal(AgyApp.inferDatePreset(nowToday, nowToday), 'today');
  assert.equal(AgyApp.inferDatePreset('2026-01-01', '2026-01-05'), 'custom');
});

test('PoP Multiplier (#108), Speed Formatting (B7), Filter Snapshot (B1) & Full Shell Module Load (#110/#126)', () => {
  const ctx = createSandbox(['assets/app.js']);
  const { Charts, AgyApp } = ctx;

  for (const fn of ['stackedBar', 'bar', 'line', 'sparkline', 'donut', 'hBar', 'heatmap', 'getHeatmapPalette']) {
    assert.equal(typeof Charts[fn], 'function', `Charts.${fn} must be a function`);
  }
  assert.equal(typeof AgyApp.renderToolsSection, 'function');
  assert.equal(typeof AgyApp.renderToolsBoard, 'function');
  assert.equal(AgyApp.loadData, undefined, 'offline client loadData must be removed');
  assert.equal(AgyApp.aggregateRecords, undefined, 'offline client aggregateRecords must be removed');

  assert.equal(AgyApp.fmtSpeedNum(0.03), '<0.1');
  assert.equal(AgyApp.fmtSpeedNum(42.6), '42.6');
  assert.equal(AgyApp.fmtSpeedNum(123.4), '123');

  const badge = ctx.__noopEl();
  const prevMeta = { label: '较前 7 天同期', rangeText: '2026-11-14 ~ 2026-11-20' };
  AgyApp.setVolumeDeltaBadge(badge, 1240, 100, prevMeta);
  assert.ok(badge.innerHTML.includes('12.4×'), `expected 12.4×, got ${badge.innerHTML}`);
  assert.ok(badge.className.includes('is-up'));
  assert.ok(badge.title.includes('+1140.0%') && badge.title.includes('12.4 倍'));

  AgyApp.setVolumeDeltaBadge(badge, 80, 100, prevMeta);
  assert.ok(badge.innerHTML.includes('20.0%'));
  assert.ok(badge.className.includes('is-down'));

  AgyApp.state.sortedModels = [{ idx: 0, name: 'Gemini 4 Neon (XHigh)' }];
  AgyApp.state.workspaces = [{ name: 'ws' }];
  AgyApp.state.globalMinDate = '2026-11-01';
  AgyApp.state.globalMaxDate = '2026-11-27';
  AgyApp.state.selectedModels = new Set([0]);
  AgyApp.state.selectedWorkspaces = new Set(['ws']);
  AgyApp.state.preset = '7d';
  AgyApp.state.startDate = '2026-11-21';
  AgyApp.state.endDate = '2026-11-27';
  AgyApp.state.tableTab = 'model';
  AgyApp.state.modelTableSearch = 'neon';
  AgyApp.state.modelSortKey = 'cost';
  AgyApp.state.modelSortDir = 'asc';
  const snap = AgyApp.captureFilterSnapshot();

  AgyApp.state.tableTab = 'conv';
  AgyApp.state.modelTableSearch = '';
  AgyApp.state.modelSortKey = 'total';
  AgyApp.state.modelSortDir = 'desc';
  AgyApp.applyPreservedFilter(snap);

  assert.equal(AgyApp.state.tableTab, 'model');
  assert.equal(AgyApp.state.modelTableSearch, 'neon');
  assert.equal(AgyApp.state.modelSortKey, 'cost');
  assert.equal(AgyApp.state.modelSortDir, 'asc');
});
