/* Antigravity Token Dashboard - Vertical Bar Chart (with Auto-Bucketing & Zero-Sample Parity) */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var BAR_MIN_STEP = H.BAR_MIN_STEP;
  var BUCKET_MODE_LABELS = H.BUCKET_MODE_LABELS;
  var safeColor = H.safeColor;
  var fmt = H.fmt;
  var getActivePalette = H.getActivePalette;
  var createSvgEl = H.createSvgEl;
  var createResponsiveSvg = H.createResponsiveSvg;
  var resolveWidth = H.resolveWidth;
  var isTokenUnit = H.isTokenUnit;
  var formatTooltipValue = H.formatTooltipValue;
  var emptyMessage = H.emptyMessage;
  var addTipRow = H.addTipRow;
  var addTipTitle = H.addTipTitle;
  var clearAndPrepare = H.clearAndPrepare;
  var renderEmpty = H.renderEmpty;
  var niceScale = H.niceScale;
  var computeLeftPad = H.computeLeftPad;
  var attachPlotHover = H.attachPlotHover;
  var drawGridAndYAxis = H.drawGridAndYAxis;
  var drawXAxisLabels = H.drawXAxisLabels;
  var isValidNumber = H.isValidNumber;
  var bucketValues = H.bucketValues;

  function normalizeBarInputs(rawValues, rawLabels) {
    var n = rawValues.length;
    var srcValues = new Array(n);
    var labels = new Array(n);
    var validSamples = 0;
    for (var i = 0; i < n; i++) {
      var raw = rawValues[i];
      if (isValidNumber(raw) && Number(raw) >= 0) {
        srcValues[i] = Number(raw);
        validSamples += 1;
      } else {
        srcValues[i] = null;
      }
      labels[i] = rawLabels[i] !== undefined && rawLabels[i] !== null ? String(rawLabels[i]) : ('#' + (i + 1));
    }
    return { srcValues: srcValues, labels: labels, validSamples: validSamples };
  }

  // Normalize sum-bucket heights by valid count when bucketSize > 1 so partial tail buckets avoid a false cliff.
  function resolveAdaptiveBuckets(srcValues, cfg) {
    var n = srcValues.length;
    var bucketSize = 1;
    var buckets = null;
    var scale = null;
    var padL = 54;
    var plotW = 40;
    var maxVal = 0;
    var hasValid = false;
    var normalizeSumBuckets = false;
    for (var attempt = 0; attempt < 4; attempt++) {
      buckets = bucketValues(srcValues, bucketSize, cfg.bucketMode, cfg.bucketWeights);
      normalizeSumBuckets = bucketSize > 1 && cfg.bucketMode === 'sum';
      maxVal = 0;
      hasValid = false;
      for (var b = 0; b < buckets.length; b++) {
        var bkItem = buckets[b];
        var plotVal = bkItem.value;
        if (plotVal !== null && normalizeSumBuckets && bkItem.valid > 0) plotVal = plotVal / bkItem.valid;
        bkItem.plotValue = plotVal;
        if (plotVal !== null) {
          hasValid = true;
          if (plotVal > maxVal) maxVal = plotVal;
        }
      }
      if (cfg.allowZero ? !hasValid : maxVal <= 0) break;
      scale = niceScale(maxVal > 0 ? maxVal : 1, 4, cfg.integerTicks);
      padL = computeLeftPad(scale, cfg.formatFn, cfg.vbW, cfg.padR);
      plotW = Math.max(40, cfg.vbW - padL - cfg.padR);
      var needed = Math.max(1, Math.ceil((BAR_MIN_STEP * n) / plotW));
      if (needed <= bucketSize) break;
      bucketSize = needed;
    }
    return {
      bucketSize: bucketSize,
      buckets: buckets,
      scale: scale,
      padL: padL,
      plotW: plotW,
      maxVal: maxVal,
      hasValid: hasValid,
      normalizeSumBuckets: normalizeSumBuckets
    };
  }

  function renderBucketBarLayer(buckets, geom) {
    var barLayer = createSvgEl('g');
    var barRx = geom.barW >= 4 ? Math.min(3, geom.barW / 2) : 0;
    var yBaseRounded = Number(geom.yBase.toFixed(2));
    for (var k = 0; k < buckets.length; k++) {
      var bkBar = buckets[k];
      var val = bkBar.plotValue;
      if (val === null) continue;
      var isPartialTail = geom.bucketed && bkBar.count < geom.bucketSize;
      var bx = geom.padL + (k + 0.5) * geom.step - geom.barW / 2;
      if (val <= 0) {
        if (!geom.showZeroSamples) continue;
        barLayer.appendChild(createSvgEl('rect', {
          x: bx.toFixed(2),
          y: (yBaseRounded - 2).toFixed(2),
          width: geom.barW.toFixed(2),
          height: '2.00',
          rx: geom.barW >= 4 ? '1' : '0',
          fill: geom.color,
          'fill-opacity': isPartialTail ? '0.32' : '0.45',
          'data-zero-sample': '1',
          'data-partial-bucket': isPartialTail ? '1' : null
        }));
        continue;
      }
      var rawBh = Math.max(1.0, Math.min(geom.plotH, (val / geom.scaleMax) * geom.plotH));
      var by = Number(Math.max(geom.padT, geom.yBase - rawBh).toFixed(2));
      var bh = Number((yBaseRounded - by).toFixed(2));
      if (bh <= 0) continue;
      barLayer.appendChild(createSvgEl('rect', {
        x: bx.toFixed(2),
        y: by.toFixed(2),
        width: geom.barW.toFixed(2),
        height: bh.toFixed(2),
        rx: barRx && bh >= 3 ? Math.min(barRx, bh / 2).toFixed(1) : '0',
        fill: geom.color,
        'fill-opacity': isPartialTail ? '0.68' : '0.88',
        'data-partial-bucket': isPartialTail ? '1' : null
      }));
    }
    return barLayer;
  }

  function buildBarTooltipFn(cfg) {
    var bucketRowLabel = cfg.normalizeSumBuckets
      ? (cfg.metricLabel + '（单次均值）')
      : (cfg.metricLabel + '（' + BUCKET_MODE_LABELS[cfg.bucketMode] + '）');
    return function (tip, idx) {
      var bk = cfg.buckets[idx];
      var plotVal = bk.plotValue;
      var valText = plotVal === null
        ? cfg.missingText
        : formatTooltipValue(plotVal, cfg.rawFormatOpt, cfg.unit, cfg.tooltipFormatOpt);
      if (!cfg.bucketed) {
        addTipTitle(tip, cfg.labels[bk.start]);
        addTipRow(tip, cfg.metricLabel, valText, plotVal === null ? cfg.tokens.muted : cfg.color);
        return;
      }
      var isPartial = bk.count < cfg.bucketSize;
      var titleStr = bk.count > 1 ? (cfg.labels[bk.start] + ' ~ ' + cfg.labels[bk.end]) : cfg.labels[bk.start];
      var subStr = isPartial
        ? ('末桶仅含 ' + bk.count + ' / ' + cfg.bucketSize + ' 步' + (cfg.normalizeSumBuckets ? '（按单次均值归一化显示）' : ''))
        : ('按每 ' + cfg.bucketSize + ' 步' + (cfg.normalizeSumBuckets ? '均值' : BUCKET_MODE_LABELS[cfg.bucketMode]) + '聚合');
      addTipTitle(tip, titleStr, subStr, cfg.tokens.muted);
      addTipRow(tip, bucketRowLabel, valText, plotVal === null ? cfg.tokens.muted : cfg.color);
      if (cfg.normalizeSumBuckets && bk.value !== null) {
        addTipRow(tip, '区间合计', formatTooltipValue(bk.value, cfg.rawFormatOpt, cfg.unit, cfg.tooltipFormatOpt));
      }
      addTipRow(
        tip,
        '包含',
        bk.count + ' 项' + (isPartial ? (' / 满桶 ' + cfg.bucketSize + ' 项') : '') + (bk.valid < bk.count ? ('（有效 ' + bk.valid + '）') : '')
      );
    };
  }

  function bindBarHoverAndAxis(svg, geom, opts, tipCfg, tokens, axisLabels, compactLabels) {
    var bandW = Math.max(geom.step, 3);
    var highlightBand = createSvgEl('rect', {
      x: 0, y: geom.padT, width: bandW.toFixed(1), height: geom.plotH, rx: geom.step >= 6 ? 3 : 1, opacity: '0', 'pointer-events': 'none',
      fill: tokens.light ? (geom.step < 4 ? 'rgba(24, 24, 27, 0.13)' : 'rgba(24, 24, 27, 0.075)') : (geom.step < 4 ? 'rgba(255, 255, 255, 0.20)' : 'rgba(255, 255, 255, 0.10)')
    });
    svg.appendChild(highlightBand);

    attachPlotHover(
      svg, geom.vbW, geom.vbH,
      function (svgX, svgY) {
        if (svgX < geom.padL || svgX > geom.padL + geom.plotW || svgY < geom.padT || svgY > geom.padT + geom.plotH) return -1;
        return Math.min(geom.nb - 1, Math.max(0, Math.floor((svgX - geom.padL) / geom.step)));
      },
      function (idx) {
        if (idx < 0) { highlightBand.setAttribute('opacity', '0'); return; }
        var bandX = geom.step >= 3 ? (geom.padL + idx * geom.step) : (geom.padL + (idx + 0.5) * geom.step - bandW / 2);
        highlightBand.setAttribute('x', bandX.toFixed(1));
        highlightBand.setAttribute('opacity', '1');
      },
      buildBarTooltipFn(tipCfg),
      tokens
    );
    drawXAxisLabels(svg, tokens, axisLabels, geom.padL, geom.padT + geom.plotH + 9, geom.step, geom.plotW, compactLabels);
  }

  function emptyBarReturn(totalCount, validSamples) {
    return { bucketSize: 1, bucketCount: 0, totalCount: totalCount, bucketed: false, partialTailCount: 0, normalized: false, validSamples: validSamples };
  }

  function resolveBarOptions(opts, tokens) {
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var bucketMode = opts && (opts.bucketMode === 'avg' || opts.bucketMode === 'max') ? opts.bucketMode : 'sum';
    var allowZero = (opts && opts.allowZero !== undefined) ? Boolean(opts.allowZero) : (bucketMode === 'avg');
    var unit = opts && opts.unit ? String(opts.unit) : '';
    return {
      rawFormatOpt: rawFormatOpt,
      tooltipFormatOpt: opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null,
      formatFn: rawFormatOpt || fmt,
      unit: unit,
      bucketMode: bucketMode,
      allowZero: allowZero,
      showZeroSamples: (opts && opts.showZeroSamples !== undefined) ? Boolean(opts.showZeroSamples) : allowZero,
      compactLabels: Boolean(opts && opts.compactLabels),
      color: safeColor(opts && opts.color, getActivePalette(tokens)[1]),
      metricLabel: opts && typeof opts.metricLabel === 'string' && opts.metricLabel ? opts.metricLabel : (isTokenUnit(unit) ? 'Token' : '数值'),
      missingText: opts && typeof opts.missingText === 'string' && opts.missingText
        ? opts.missingText
        : (opts && typeof opts.emptyText === 'string' && opts.emptyText ? opts.emptyText : '— (无有效样本)')
    };
  }

  function bar(el, opts) {
    var vbW = resolveWidth(el, opts, 480, 280);
    var tokens = clearAndPrepare(el);
    if (!tokens) return null;

    var rawValues = opts && Array.isArray(opts.values) ? opts.values : [];
    var rawLabels = opts && Array.isArray(opts.labels) ? opts.labels : [];
    var vbH = opts && Number(opts.height) > 80 ? Math.round(Number(opts.height)) : 215;
    if (!rawValues.length) { renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts)); return emptyBarReturn(0, 0); }

    var cfg = resolveBarOptions(opts, tokens);
    var normIn = normalizeBarInputs(rawValues, rawLabels);
    var res = resolveAdaptiveBuckets(normIn.srcValues, {
      bucketMode: cfg.bucketMode,
      bucketWeights: opts && Array.isArray(opts.bucketWeights) && opts.bucketWeights.length === rawValues.length ? opts.bucketWeights : null,
      allowZero: cfg.allowZero, integerTicks: Boolean(opts && opts.integerTicks), formatFn: cfg.formatFn, vbW: vbW, padR: 12
    });
    if (cfg.allowZero ? !res.hasValid : res.maxVal <= 0) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts, '暂无有效数据'));
      return emptyBarReturn(rawValues.length, normIn.validSamples);
    }

    var buckets = res.buckets;
    var nb = buckets.length;
    var bucketed = res.bucketSize > 1;
    var padT = 14;
    var plotH = Math.max(40, vbH - padT - 30);
    var step = res.plotW / nb;
    var barW = Math.min(cfg.compactLabels ? 40 : 28, step * (cfg.compactLabels ? 0.68 : 0.78));

    var svg = createResponsiveSvg(vbW, vbH);
    drawGridAndYAxis(svg, tokens, res.padL, padT, res.plotW, plotH, res.scale, cfg.formatFn);
    svg.appendChild(renderBucketBarLayer(buckets, {
      padL: res.padL, padT: padT, plotH: plotH, yBase: padT + plotH, step: step, barW: barW,
      scaleMax: res.scale.max, color: cfg.color, bucketed: bucketed, bucketSize: res.bucketSize, showZeroSamples: cfg.showZeroSamples
    }));

    var axisLabels = new Array(nb);
    for (var al = 0; al < nb; al++) axisLabels[al] = normIn.labels[buckets[al].start];
    bindBarHoverAndAxis(svg, { vbW: vbW, vbH: vbH, padL: res.padL, padT: padT, plotW: res.plotW, plotH: plotH, step: step, nb: nb }, opts, {
      buckets: buckets, labels: normIn.labels, bucketed: bucketed, bucketSize: res.bucketSize, bucketMode: cfg.bucketMode,
      normalizeSumBuckets: res.normalizeSumBuckets, metricLabel: cfg.metricLabel, missingText: cfg.missingText,
      rawFormatOpt: cfg.rawFormatOpt, tooltipFormatOpt: cfg.tooltipFormatOpt, unit: cfg.unit, color: cfg.color, tokens: tokens
    }, tokens, axisLabels, cfg.compactLabels);

    el.appendChild(svg);
    var partialTailCount = (bucketed && nb > 0 && buckets[nb - 1].count < res.bucketSize) ? buckets[nb - 1].count : 0;
    return { bucketSize: res.bucketSize, bucketCount: nb, totalCount: rawValues.length, bucketed: bucketed, partialTailCount: partialTailCount, normalized: res.normalizeSumBuckets, validSamples: normIn.validSamples };
  }

  Charts.bar = bar;
})(typeof window !== 'undefined' ? window : globalThis);
