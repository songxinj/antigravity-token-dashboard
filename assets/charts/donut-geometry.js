/* Antigravity Token Dashboard - Donut Ring Sector Math & Center Summary Renderer */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var createSvgEl = H.createSvgEl;
  var estimateTextWidth = H.estimateTextWidth;
  var truncateText = H.truncateText;

  function describeAnnularSector(cx, cy, rOut, rIn, startA, endA) {
    var largeArc = endA - startA > Math.PI ? 1 : 0;
    var x1 = cx + rOut * Math.cos(startA);
    var y1 = cy + rOut * Math.sin(startA);
    var x2 = cx + rOut * Math.cos(endA);
    var y2 = cy + rOut * Math.sin(endA);
    var x3 = cx + rIn * Math.cos(endA);
    var y3 = cy + rIn * Math.sin(endA);
    var x4 = cx + rIn * Math.cos(startA);
    var y4 = cy + rIn * Math.sin(startA);

    return [
      'M', x1.toFixed(2), y1.toFixed(2),
      'A', rOut, rOut, 0, largeArc, 1, x2.toFixed(2), y2.toFixed(2),
      'L', x3.toFixed(2), y3.toFixed(2),
      'A', rIn, rIn, 0, largeArc, 0, x4.toFixed(2), y4.toFixed(2),
      'Z'
    ].join(' ');
  }

  function formatDonutPct(value, total) {
    var pctVal = total > 0 ? (value / total) * 100 : 0;
    if (pctVal > 0 && pctVal < 0.1) return '<0.1%';
    return pctVal.toFixed(1) + '%';
  }

  function computeDonutSweeps(items, total) {
    var TWO_PI = Math.PI * 2;
    var mSlices = items.length;
    var minAngle = Math.min(0.018, (TWO_PI * 0.25) / mSlices);
    var allocSweeps = new Array(mSlices);
    var sumAlloc = 0;

    for (var as = 0; as < mSlices; as++) {
      var rawSweep = (items[as].value / total) * TWO_PI;
      allocSweeps[as] = rawSweep < minAngle ? minAngle : rawSweep;
      sumAlloc += allocSweeps[as];
    }

    if (sumAlloc > TWO_PI) {
      var excessA = sumAlloc - TWO_PI;
      var slackA = sumAlloc - mSlices * minAngle;
      if (slackA > 1e-9) {
        var keepFactor = Math.max(0, 1 - excessA / slackA);
        for (var ks = 0; ks < mSlices; ks++) {
          allocSweeps[ks] = minAngle + (allocSweeps[ks] - minAngle) * keepFactor;
        }
      } else {
        var scaleA = TWO_PI / sumAlloc;
        for (var sc = 0; sc < mSlices; sc++) allocSweeps[sc] *= scaleA;
      }
    }
    return allocSweeps;
  }

  function fitCenterFontSize(str, baseSize, maxW, minSize) {
    var estW = estimateTextWidth(str, baseSize);
    if (estW > maxW && estW > 0) {
      return Math.max(minSize, Math.floor(baseSize * (maxW / estW) * 10) / 10);
    }
    return baseSize;
  }

  function computeCenterMainFontSize(valStr, rIn, baseLarge) {
    var len = valStr.length;
    var fs = len > 11 ? 13 : len > 8 ? 15 : (baseLarge || 18);
    return fitCenterFontSize(valStr, fs, rIn * 1.82, 9.5);
  }

  function renderThreeLineCenter(svg, tokens, cx, cy, rIn, centerLabel, centerValue, centerSubValue) {
    var lines = [];
    if (centerLabel) {
      lines.push({ text: truncateText(centerLabel, rIn * 1.75, 11), fs: 11, fill: tokens.muted, weight: null });
    }
    if (centerValue) {
      var vFs = Math.min(17, computeCenterMainFontSize(centerValue, rIn, 17));
      lines.push({ text: centerValue, fs: vFs, fill: tokens.text, weight: '700' });
    }
    lines.push({ text: centerSubValue, fs: fitCenterFontSize(centerSubValue, 10.5, rIn * 1.8, 7.5), fill: tokens.muted, weight: null });
    var gapY = 3;
    var totalH = 0;
    for (var ln = 0; ln < lines.length; ln++) {
      totalH += lines[ln].fs * 1.12 + (ln > 0 ? gapY : 0);
    }
    var curY = cy - totalH / 2;
    for (var lm = 0; lm < lines.length; lm++) {
      var lh = lines[lm].fs * 1.12;
      if (lm > 0) curY += gapY;
      svg.appendChild(createSvgEl('text', {
        x: cx,
        y: (curY + lh / 2).toFixed(1),
        'text-anchor': 'middle',
        'dominant-baseline': 'central',
        fill: lines[lm].fill,
        'font-size': String(lines[lm].fs),
        'font-weight': lines[lm].weight,
        'font-family': 'inherit',
        style: 'font-variant-numeric: tabular-nums'
      }, lines[lm].text));
      curY += lh;
    }
  }

  function renderDonutCenterSummary(svg, tokens, cx, cy, rIn, centerLabel, centerValue, centerSubValue) {
    if (centerSubValue && (centerLabel || centerValue)) {
      renderThreeLineCenter(svg, tokens, cx, cy, rIn, centerLabel, centerValue, centerSubValue);
      return;
    }
    if (centerLabel && centerValue) {
      svg.appendChild(createSvgEl('text', {
        x: cx, y: cy - 11, 'text-anchor': 'middle', 'dominant-baseline': 'central',
        fill: tokens.muted, 'font-size': '11.5', 'font-family': 'inherit'
      }, truncateText(centerLabel, rIn * 1.75, 11.5)));
      svg.appendChild(createSvgEl('text', {
        x: cx, y: cy + 10, 'text-anchor': 'middle', 'dominant-baseline': 'central',
        fill: tokens.text, 'font-size': computeCenterMainFontSize(centerValue, rIn, 18), 'font-weight': '700', 'font-family': 'inherit'
      }, centerValue));
      return;
    }
    var singleCenterText = centerValue || centerLabel || centerSubValue;
    if (!singleCenterText) return;
    svg.appendChild(createSvgEl('text', {
      x: cx, y: cy, 'text-anchor': 'middle', 'dominant-baseline': 'central',
      fill: tokens.text, 'font-size': computeCenterMainFontSize(singleCenterText, rIn, 16), 'font-weight': '700', 'font-family': 'inherit'
    }, singleCenterText));
  }

  H.describeAnnularSector = describeAnnularSector;
  H.formatDonutPct = formatDonutPct;
  H.computeDonutSweeps = computeDonutSweeps;
  H.renderDonutCenterSummary = renderDonutCenterSummary;
})(typeof window !== 'undefined' ? window : globalThis);
