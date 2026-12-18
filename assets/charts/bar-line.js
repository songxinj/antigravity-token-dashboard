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

  function bar(el, opts) {
    var vbW = resolveWidth(el, opts, 480, 280);
    var tokens = clearAndPrepare(el);
    if (!tokens) return null;

    var rawValues = opts && Array.isArray(opts.values) ? opts.values : [];
    var rawLabels = opts && Array.isArray(opts.labels) ? opts.labels : [];
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var formatFn = rawFormatOpt || fmt;
    var unit = opts && opts.unit ? String(opts.unit) : '';
    var integerTicks = Boolean(opts && opts.integerTicks);
    var palette = getActivePalette(tokens);
    var color = safeColor(opts && opts.color, palette[1]);
    var metricLabel = opts && typeof opts.metricLabel === 'string' && opts.metricLabel
      ? opts.metricLabel
      : (isTokenUnit(unit) ? 'Token' : '数值');
    var missingText = opts && typeof opts.missingText === 'string' && opts.missingText
      ? opts.missingText
      : (opts && typeof opts.emptyText === 'string' && opts.emptyText ? opts.emptyText : '— (无有效样本)');
    var bucketMode = opts && (opts.bucketMode === 'avg' || opts.bucketMode === 'max') ? opts.bucketMode : 'sum';
    var bucketWeights = opts && Array.isArray(opts.bucketWeights) && opts.bucketWeights.length === rawValues.length
      ? opts.bucketWeights
      : null;
    var compactLabels = Boolean(opts && opts.compactLabels);
    var allowZero = (opts && opts.allowZero !== undefined) ? Boolean(opts.allowZero) : (bucketMode === 'avg');
    var showZeroSamples = (opts && opts.showZeroSamples !== undefined) ? Boolean(opts.showZeroSamples) : allowZero;

    var vbH = opts && Number(opts.height) > 80 ? Math.round(Number(opts.height)) : 215;

    if (!rawValues.length) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts));
      return { bucketSize: 1, bucketCount: 0, totalCount: 0, bucketed: false, partialTailCount: 0, normalized: false, validSamples: 0 };
    }

    var n = rawValues.length;
    var srcValues = new Array(n);
    var labels = new Array(n);
    var totalValidSamples = 0;
    for (var i = 0; i < n; i++) {
      var raw = rawValues[i];
      if (isValidNumber(raw) && Number(raw) >= 0) {
        srcValues[i] = Number(raw);
        totalValidSamples += 1;
      } else {
        srcValues[i] = null;
      }
      labels[i] = rawLabels[i] !== undefined && rawLabels[i] !== null ? String(rawLabels[i]) : ('#' + (i + 1));
    }

    // Bucket long series so every bar gets >= BAR_MIN_STEP px of plot width (no overlapping rects).
    // When bucketMode === 'sum' and bucketSize > 1, normalize bar heights to per-item mean (sum / valid)
    // so a partial tail bucket never creates a false "cliff" drop, while keeping exact bucket sum in tooltip.
    var padR = 12;
    var bucketSize = 1;
    var buckets = null;
    var scale = null;
    var padL = 54;
    var plotW = 40;
    var maxVal = 0;
    var hasValid = false;
    var normalizeSumBuckets = false;
    for (var attempt = 0; attempt < 4; attempt++) {
      buckets = bucketValues(srcValues, bucketSize, bucketMode, bucketWeights);
      normalizeSumBuckets = bucketSize > 1 && bucketMode === 'sum';
      maxVal = 0;
      hasValid = false;
      for (var b = 0; b < buckets.length; b++) {
        var bkItem = buckets[b];
        var plotVal = bkItem.value;
        if (plotVal !== null && normalizeSumBuckets && bkItem.valid > 0) {
          plotVal = plotVal / bkItem.valid;
        }
        bkItem.plotValue = plotVal;
        if (plotVal !== null) {
          hasValid = true;
          if (plotVal > maxVal) maxVal = plotVal;
        }
      }
      if (allowZero ? !hasValid : maxVal <= 0) break;
      scale = niceScale(maxVal > 0 ? maxVal : 1, 4, integerTicks);
      padL = computeLeftPad(scale, formatFn, vbW, padR);
      plotW = Math.max(40, vbW - padL - padR);
      var needed = Math.max(1, Math.ceil((BAR_MIN_STEP * n) / plotW));
      if (needed <= bucketSize) break;
      bucketSize = needed;
    }

    if (allowZero ? !hasValid : maxVal <= 0) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts, '暂无有效数据'));
      return { bucketSize: 1, bucketCount: 0, totalCount: n, bucketed: false, partialTailCount: 0, normalized: false, validSamples: totalValidSamples };
    }

    var bucketed = bucketSize > 1;
    var nb = buckets.length;
    var partialTailCount = (bucketed && nb > 0 && buckets[nb - 1].count < bucketSize) ? buckets[nb - 1].count : 0;
    var axisLabels = new Array(nb);
    for (var al = 0; al < nb; al++) {
      axisLabels[al] = labels[buckets[al].start];
    }

    var padT = 14;
    var padB = 30;
    var plotH = Math.max(40, vbH - padT - padB);

    var svg = createResponsiveSvg(vbW, vbH);

    drawGridAndYAxis(svg, tokens, padL, padT, plotW, plotH, scale, formatFn);

    var step = plotW / nb;
    var barW = Math.min(compactLabels ? 40 : 28, step * (compactLabels ? 0.68 : 0.78));
    var barFill = color;
    var barRx = barW >= 4 ? Math.min(3, barW / 2) : 0;
    var yBase = padT + plotH;
    var yBaseRounded = Number(yBase.toFixed(2));

    var barLayer = createSvgEl('g');
    for (var k = 0; k < nb; k++) {
      var bkBar = buckets[k];
      var val = bkBar.plotValue;
      if (val === null) continue;
      var isPartialTail = bucketed && bkBar.count < bucketSize;
      var cx = padL + (k + 0.5) * step;
      var bx = cx - barW / 2;
      if (val <= 0) {
        if (!showZeroSamples) continue;
        barLayer.appendChild(createSvgEl('rect', {
          x: bx.toFixed(2),
          y: (yBaseRounded - 2).toFixed(2),
          width: barW.toFixed(2),
          height: '2.00',
          rx: barW >= 4 ? '1' : '0',
          fill: barFill,
          'fill-opacity': isPartialTail ? '0.32' : '0.45',
          'data-zero-sample': '1',
          'data-partial-bucket': isPartialTail ? '1' : null
        }));
        continue;
      }
      var rawBh = Math.max(1.0, Math.min(plotH, (val / scale.max) * plotH));
      var by = Number(Math.max(padT, yBase - rawBh).toFixed(2));
      var bh = Number((yBaseRounded - by).toFixed(2));
      if (bh <= 0) continue;

      barLayer.appendChild(createSvgEl('rect', {
        x: bx.toFixed(2),
        y: by.toFixed(2),
        width: barW.toFixed(2),
        height: bh.toFixed(2),
        rx: barRx && bh >= 3 ? Math.min(barRx, bh / 2).toFixed(1) : '0',
        fill: barFill,
        'fill-opacity': isPartialTail ? '0.68' : '0.88',
        'data-partial-bucket': isPartialTail ? '1' : null
      }));
    }
    svg.appendChild(barLayer);

    // Single reusable highlight band
    var bandW = Math.max(step, 3);
    var highlightBand = createSvgEl('rect', {
      x: 0,
      y: padT,
      width: bandW.toFixed(1),
      height: plotH,
      fill: tokens.light
        ? (step < 4 ? 'rgba(24, 24, 27, 0.13)' : 'rgba(24, 24, 27, 0.075)')
        : (step < 4 ? 'rgba(255, 255, 255, 0.20)' : 'rgba(255, 255, 255, 0.10)'),
      rx: step >= 6 ? 3 : 1,
      opacity: '0',
      'pointer-events': 'none'
    });
    svg.appendChild(highlightBand);

    var bucketRowLabel = normalizeSumBuckets
      ? (metricLabel + '（单次均值）')
      : (metricLabel + '（' + BUCKET_MODE_LABELS[bucketMode] + '）');

    attachPlotHover(
      svg,
      vbW,
      vbH,
      function (svgX, svgY) {
        if (svgX < padL || svgX > padL + plotW || svgY < padT || svgY > padT + plotH) return -1;
        return Math.min(nb - 1, Math.max(0, Math.floor((svgX - padL) / step)));
      },
      function (idx) {
        if (idx < 0) {
          highlightBand.setAttribute('opacity', '0');
        } else {
          var bandX = step >= 3
            ? (padL + idx * step)
            : (padL + (idx + 0.5) * step - bandW / 2);
          highlightBand.setAttribute('x', bandX.toFixed(1));
          highlightBand.setAttribute('opacity', '1');
        }
      },
      function (tip, idx) {
        var bk = buckets[idx];
        var plotVal = bk.plotValue;
        var valText = plotVal === null
          ? missingText
          : formatTooltipValue(plotVal, rawFormatOpt, unit, tooltipFormatOpt);
        if (bucketed) {
          var isPartial = bk.count < bucketSize;
          var titleStr = bk.count > 1 ? (labels[bk.start] + ' ~ ' + labels[bk.end]) : labels[bk.start];
          var subStr = isPartial
            ? ('末桶仅含 ' + bk.count + ' / ' + bucketSize + ' 步' + (normalizeSumBuckets ? '（按单次均值归一化显示）' : ''))
            : ('按每 ' + bucketSize + ' 步' + (normalizeSumBuckets ? '均值' : BUCKET_MODE_LABELS[bucketMode]) + '聚合');
          addTipTitle(tip, titleStr, subStr, tokens.muted);
          addTipRow(tip, bucketRowLabel, valText, plotVal === null ? tokens.muted : color);
          if (normalizeSumBuckets && bk.value !== null) {
            addTipRow(tip, '区间合计', formatTooltipValue(bk.value, rawFormatOpt, unit, tooltipFormatOpt));
          }
          addTipRow(
            tip,
            '包含',
            bk.count + ' 项' + (isPartial ? (' / 满桶 ' + bucketSize + ' 项') : '') + (bk.valid < bk.count ? ('（有效 ' + bk.valid + '）') : '')
          );
        } else {
          addTipTitle(tip, labels[bk.start]);
          addTipRow(tip, metricLabel, valText, plotVal === null ? tokens.muted : color);
        }
      },
      tokens
    );

    drawXAxisLabels(svg, tokens, axisLabels, padL, padT + plotH + 9, step, plotW, compactLabels);
    el.appendChild(svg);
    return {
      bucketSize: bucketSize,
      bucketCount: nb,
      totalCount: n,
      bucketed: bucketed,
      partialTailCount: partialTailCount,
      normalized: normalizeSumBuckets,
      validSamples: totalValidSamples
    };
  }

  Charts.bar = bar;
})(typeof window !== 'undefined' ? window : globalThis);
