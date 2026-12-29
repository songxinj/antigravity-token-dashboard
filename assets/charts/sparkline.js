/* Antigravity Token Dashboard - Monotone Spline & Sparkline Chart */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var nextId = H.nextId;
  var safeColor = H.safeColor;
  var getActivePalette = H.getActivePalette;
  var createSvgEl = H.createSvgEl;
  var createResponsiveSvg = H.createResponsiveSvg;
  var resolveWidth = H.resolveWidth;
  var formatTooltipValue = H.formatTooltipValue;
  var emptyMessage = H.emptyMessage;
  var addTipRow = H.addTipRow;
  var clearAndPrepare = H.clearAndPrepare;
  var renderEmpty = H.renderEmpty;
  var attachPlotHover = H.attachPlotHover;
  var isValidNumber = H.isValidNumber;

  function computeMonotoneTangents(dx, slopes, n) {
    var tangents = new Array(n);
    tangents[0] = slopes[0];
    tangents[n - 1] = slopes[n - 2];
    for (var k = 1; k < n - 1; k++) {
      tangents[k] = (slopes[k - 1] * slopes[k] <= 0) ? 0 : (slopes[k - 1] + slopes[k]) / 2;
    }
    // Fritsch-Carlson monotonicity clamp
    for (var m = 0; m < n - 1; m++) {
      if (slopes[m] === 0) {
        tangents[m] = 0;
        tangents[m + 1] = 0;
        continue;
      }
      var a = tangents[m] / slopes[m];
      var b = tangents[m + 1] / slopes[m];
      var s = a * a + b * b;
      if (s > 9) {
        var t = 3 / Math.sqrt(s);
        tangents[m] = t * a * slopes[m];
        tangents[m + 1] = t * b * slopes[m];
      }
    }
    return tangents;
  }

  function buildMonotonePath(points) {
    var n = points.length;
    if (n === 0) return '';
    if (n === 1) return 'M ' + points[0].x.toFixed(2) + ' ' + points[0].y.toFixed(2);
    if (n === 2) {
      return 'M ' + points[0].x.toFixed(2) + ' ' + points[0].y.toFixed(2) +
        ' L ' + points[1].x.toFixed(2) + ' ' + points[1].y.toFixed(2);
    }
    var dx = new Array(n - 1);
    var slopes = new Array(n - 1);
    for (var i = 0; i < n - 1; i++) {
      dx[i] = points[i + 1].x - points[i].x;
      var dy = points[i + 1].y - points[i].y;
      slopes[i] = dx[i] !== 0 ? dy / dx[i] : 0;
    }
    var tangents = computeMonotoneTangents(dx, slopes, n);
    var d = ['M', points[0].x.toFixed(2), points[0].y.toFixed(2)];
    for (var p = 0; p < n - 1; p++) {
      var seg = dx[p] / 3;
      d.push(
        'C',
        (points[p].x + seg).toFixed(2), (points[p].y + tangents[p] * seg).toFixed(2),
        (points[p + 1].x - seg).toFixed(2), (points[p + 1].y - tangents[p + 1] * seg).toFixed(2),
        points[p + 1].x.toFixed(2), points[p + 1].y.toFixed(2)
      );
    }
    return d.join(' ');
  }

  function resolveSparkHeight(el, opts) {
    var optH = opts && opts.height !== undefined && opts.height !== null ? Number(opts.height) : 0;
    if (Number.isFinite(optH) && optH > 0) return Math.round(optH);
    if (opts && Number(opts.width) > 0 && Number.isFinite(Number(opts.width))) return 38;
    var elH = el && el.clientHeight ? el.clientHeight : 0;
    return (elH >= 24 && elH <= 110) ? Math.round(elH) : 44;
  }

  function parseSparkValues(rawValues) {
    var n = rawValues.length;
    var values = new Array(n);
    var minV = Infinity;
    var maxV = -Infinity;
    var validCount = 0;
    var lastValidIdx = -1;
    for (var i = 0; i < n; i++) {
      var raw = rawValues[i];
      if (!isValidNumber(raw)) {
        values[i] = null;
        continue;
      }
      var v = Number(raw);
      values[i] = v;
      validCount += 1;
      lastValidIdx = i;
      if (v < minV) minV = v;
      if (v > maxV) maxV = v;
    }
    return { values: values, minV: minV, maxV: maxV, validCount: validCount, lastValidIdx: lastValidIdx };
  }

  function computeSparkYBounds(minV, maxV, minZero) {
    if (!Number.isFinite(minV) || !Number.isFinite(maxV)) {
      return { yMin: 0, yMax: 1, allZero: true, isConstant: true };
    }
    var allZero = maxV === 0 && minV === 0;
    var isConstant = maxV === minV;
    if (allZero || isConstant) return { yMin: 0, yMax: 1, allZero: allZero, isConstant: isConstant };
    var span = maxV - minV;
    if (!Number.isFinite(span) || !(span > 0)) {
      return { yMin: minV, yMax: maxV, allZero: false, isConstant: false, overflowSpan: true };
    }
    if (minZero && minV >= 0) return { yMin: 0, yMax: maxV, allZero: false, isConstant: false };
    if (minV > 0) {
      var padUp = maxV + span * 0.12;
      return { yMin: Math.max(0, minV - span * 0.35), yMax: Number.isFinite(padUp) ? padUp : maxV, allZero: false, isConstant: false };
    }
    if (minV < 0) {
      var lo = minV - span * 0.15;
      var hi = maxV + span * 0.15;
      return { yMin: Number.isFinite(lo) ? lo : minV, yMax: Number.isFinite(hi) ? hi : maxV, allZero: false, isConstant: false };
    }
    return { yMin: 0, yMax: maxV, allZero: false, isConstant: false };
  }

  function projectSparkY(vk, geom, domain) {
    if (domain.allZero) return geom.baseY;
    if (domain.isConstant) return geom.padT + geom.innerH * 0.45;
    var span = domain.yMax - domain.yMin;
    var ratio;
    if (domain.overflowSpan || !Number.isFinite(span) || !(span > 0)) {
      var halfSpan = (domain.yMax / 2) - (domain.yMin / 2);
      ratio = (Number.isFinite(halfSpan) && halfSpan > 0) ? (((vk / 2) - (domain.yMin / 2)) / halfSpan) : 0.5;
    } else {
      ratio = (vk - domain.yMin) / span;
    }
    return geom.padT + geom.innerH * (1 - Math.max(0, Math.min(1, ratio)));
  }

  function buildSparkPointsAndSegments(values, geom, domain, connectNulls) {
    var n = values.length;
    var pts = new Array(n);
    var validPts = [];
    var segments = [];
    var currentSeg = [];
    for (var k = 0; k < n; k++) {
      var vk = values[k];
      if (vk === null) {
        pts[k] = null;
        if (currentSeg.length && !connectNulls) {
          segments.push(currentSeg);
          currentSeg = [];
        }
        continue;
      }
      var x = n === 1 ? (geom.padX + geom.innerW / 2) : (geom.padX + (k / (n - 1)) * geom.innerW);
      var y = projectSparkY(vk, geom, domain);
      var ptObj = { x: x, y: y, val: vk, idx: k };
      pts[k] = ptObj;
      validPts.push(ptObj);
      currentSeg.push(ptObj);
    }
    if (currentSeg.length) segments.push(currentSeg);
    return { pts: pts, validPts: validPts, segments: segments };
  }

  function findNearestValidIdx(validPts, svgX) {
    var len = validPts.length;
    if (len === 0) return -1;
    if (len === 1) return validPts[0].idx;
    var lo = 0;
    var hi = len - 1;
    while (lo < hi) {
      var mid = (lo + hi) >>> 1;
      if (validPts[mid].x < svgX) lo = mid + 1;
      else hi = mid;
    }
    if (lo === 0) return validPts[0].idx;
    var prevPt = validPts[lo - 1];
    var currPt = validPts[lo];
    return (svgX - prevPt.x <= currPt.x - svgX) ? prevPt.idx : currPt.idx;
  }

  function appendSparkGradient(svg, gradId, color) {
    var defs = createSvgEl('defs');
    var grad = createSvgEl('linearGradient', { id: gradId, x1: '0%', y1: '0%', x2: '0%', y2: '100%' });
    grad.appendChild(createSvgEl('stop', { offset: '0%', 'stop-color': color, 'stop-opacity': '0.35' }));
    grad.appendChild(createSvgEl('stop', { offset: '100%', 'stop-color': color, 'stop-opacity': '0.02' }));
    defs.appendChild(grad);
    svg.appendChild(defs);
  }

  function renderSparkSegments(svg, segments, cfg) {
    if (segments.length === 1 && segments[0].length === 1) {
      var solePt = segments[0][0];
      svg.appendChild(createSvgEl('line', {
        x1: cfg.padX, y1: solePt.y.toFixed(1), x2: cfg.padX + cfg.innerW, y2: solePt.y.toFixed(1),
        stroke: cfg.color, 'stroke-width': '1.4', 'stroke-opacity': cfg.allZero ? '0.38' : '0.45', 'stroke-dasharray': '3 3'
      }));
      svg.appendChild(createSvgEl('circle', { cx: solePt.x.toFixed(1), cy: solePt.y.toFixed(1), r: '3.2', fill: cfg.color }));
      return;
    }
    for (var sg = 0; sg < segments.length; sg++) {
      var seg = segments[sg];
      if (seg.length === 1) {
        svg.appendChild(createSvgEl('circle', {
          cx: seg[0].x.toFixed(1), cy: seg[0].y.toFixed(1), r: '2.6', fill: cfg.color, opacity: cfg.allZero ? '0.6' : '1'
        }));
        continue;
      }
      var lineD = buildMonotonePath(seg);
      if (!cfg.allZero) {
        var areaD = lineD + ' L ' + seg[seg.length - 1].x.toFixed(2) + ' ' + cfg.baseY.toFixed(2) + ' L ' + seg[0].x.toFixed(2) + ' ' + cfg.baseY.toFixed(2) + ' Z';
        svg.appendChild(createSvgEl('path', { d: areaD, fill: 'url(#' + cfg.gradId + ')' }));
      }
      svg.appendChild(createSvgEl('path', {
        d: lineD, fill: 'none', stroke: cfg.color, 'stroke-width': '1.8',
        'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'stroke-opacity': cfg.allZero ? '0.45' : '1'
      }));
      var segLast = seg[seg.length - 1];
      if (segLast.idx === cfg.lastValidIdx) {
        svg.appendChild(createSvgEl('circle', {
          cx: segLast.x.toFixed(1), cy: segLast.y.toFixed(1), r: '2.5', fill: cfg.color, opacity: cfg.allZero ? '0.6' : '1'
        }));
      }
    }
  }

  function bindSparkHover(svg, geom, pts, validPts, opts, color, tokens) {
    var rawLabels = opts && Array.isArray(opts.labels) ? opts.labels : null;
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var unit = opts && opts.unit ? String(opts.unit) : '';
    var connectNulls = Boolean(opts && opts.connectNulls);
    var n = pts.length;

    var guideLine = createSvgEl('line', {
      x1: 0, y1: Math.max(1, geom.padT - 3), x2: 0, y2: Math.min(geom.vbH - 1, geom.baseY + 3),
      stroke: tokens.muted, 'stroke-width': '1', 'stroke-dasharray': '2 2', opacity: '0', 'pointer-events': 'none'
    });
    svg.appendChild(guideLine);
    var hoverDot = createSvgEl('circle', {
      cx: 0, cy: 0, r: '3.5', fill: color, stroke: tokens.text, 'stroke-width': '1.5', opacity: '0', 'pointer-events': 'none'
    });
    svg.appendChild(hoverDot);

    attachPlotHover(
      svg, geom.vbW, geom.vbH,
      function (svgX, svgY) {
        if (svgX < 0 || svgX > geom.vbW || svgY < 0 || svgY > geom.vbH) return -1;
        if (connectNulls && validPts.length < n) return findNearestValidIdx(validPts, svgX);
        return n === 1 ? 0 : Math.round(Math.max(0, Math.min(1, (svgX - geom.padX) / geom.innerW)) * (n - 1));
      },
      function (idx) {
        if (idx < 0) { guideLine.setAttribute('opacity', '0'); hoverDot.setAttribute('opacity', '0'); return; }
        var pt = pts[idx];
        var px = (pt ? pt.x : (n === 1 ? (geom.padX + geom.innerW / 2) : (geom.padX + (idx / (n - 1)) * geom.innerW))).toFixed(1);
        guideLine.setAttribute('x1', px);
        guideLine.setAttribute('x2', px);
        guideLine.setAttribute('opacity', '0.65');
        if (!pt) { hoverDot.setAttribute('opacity', '0'); return; }
        hoverDot.setAttribute('cx', px);
        hoverDot.setAttribute('cy', pt.y.toFixed(1));
        hoverDot.setAttribute('opacity', '1');
      },
      function (tip, idx) {
        var rawLbl = rawLabels && rawLabels[idx] !== undefined && rawLabels[idx] !== null ? String(rawLabels[idx]) : '';
        var lbl = rawLbl || ('第 ' + (idx + 1) + ' 项');
        var pt = pts[idx];
        if (!pt) addTipRow(tip, lbl, '—', tokens.muted);
        else addTipRow(tip, lbl, formatTooltipValue(pt.val, rawFormatOpt, unit, tooltipFormatOpt), color);
      },
      tokens
    );
  }

  function sparkline(el, opts) {
    var vbW = resolveWidth(el, opts, 220, 120);
    var vbH = resolveSparkHeight(el, opts);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var rawValues = opts && Array.isArray(opts.values) ? opts.values : [];
    if (!rawValues.length) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts));
      return;
    }
    var parsed = parseSparkValues(rawValues);
    if (parsed.validCount === 0) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts));
      return;
    }

    var palette = getActivePalette(tokens);
    var color = safeColor(opts && opts.color, palette[0]);
    var geom = {
      vbW: vbW,
      vbH: vbH,
      padX: 5,
      padT: 6,
      padB: 6,
      innerW: Math.max(10, vbW - 10),
      innerH: Math.max(8, vbH - 12),
      baseY: vbH - 6
    };
    var domain = computeSparkYBounds(parsed.minV, parsed.maxV, Boolean(opts && opts.minZero === true));
    var built = buildSparkPointsAndSegments(parsed.values, geom, domain, Boolean(opts && opts.connectNulls));

    var svg = createResponsiveSvg(vbW, vbH);
    if (opts && opts.fillHeight) svg.style.height = '100%';
    var gradId = nextId('spark');
    appendSparkGradient(svg, gradId, color);
    renderSparkSegments(svg, built.segments, {
      padX: geom.padX,
      innerW: geom.innerW,
      baseY: geom.baseY,
      color: color,
      gradId: gradId,
      allZero: domain.allZero,
      lastValidIdx: parsed.lastValidIdx
    });
    bindSparkHover(svg, geom, built.pts, built.validPts, opts, color, tokens);
    el.appendChild(svg);
  }

  H.buildMonotonePath = buildMonotonePath;
  Charts.sparkline = sparkline;
})(typeof window !== 'undefined' ? window : globalThis);
