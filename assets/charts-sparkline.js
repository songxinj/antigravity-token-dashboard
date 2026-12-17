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

  function buildMonotonePath(points) {
    var n = points.length;
    if (n === 0) return '';
    if (n === 1) return 'M ' + points[0].x.toFixed(2) + ' ' + points[0].y.toFixed(2);
    if (n === 2) {
      return 'M ' + points[0].x.toFixed(2) + ' ' + points[0].y.toFixed(2) +
        ' L ' + points[1].x.toFixed(2) + ' ' + points[1].y.toFixed(2);
    }

    var dx = [];
    var dy = [];
    var slopes = [];
    for (var i = 0; i < n - 1; i++) {
      dx[i] = points[i + 1].x - points[i].x;
      dy[i] = points[i + 1].y - points[i].y;
      slopes[i] = dx[i] !== 0 ? dy[i] / dx[i] : 0;
    }

    var tangents = new Array(n);
    tangents[0] = slopes[0];
    tangents[n - 1] = slopes[n - 2];
    for (var k = 1; k < n - 1; k++) {
      if (slopes[k - 1] * slopes[k] <= 0) {
        tangents[k] = 0;
      } else {
        tangents[k] = (slopes[k - 1] + slopes[k]) / 2;
      }
    }

    // Fritsch-Carlson monotonicity clamp
    for (var m = 0; m < n - 1; m++) {
      if (slopes[m] === 0) {
        tangents[m] = 0;
        tangents[m + 1] = 0;
      } else {
        var a = tangents[m] / slopes[m];
        var b = tangents[m + 1] / slopes[m];
        var s = a * a + b * b;
        if (s > 9) {
          var t = 3 / Math.sqrt(s);
          tangents[m] = t * a * slopes[m];
          tangents[m + 1] = t * b * slopes[m];
        }
      }
    }

    var d = ['M', points[0].x.toFixed(2), points[0].y.toFixed(2)];
    for (var p = 0; p < n - 1; p++) {
      var seg = dx[p] / 3;
      var cp1x = points[p].x + seg;
      var cp1y = points[p].y + tangents[p] * seg;
      var cp2x = points[p + 1].x - seg;
      var cp2y = points[p + 1].y - tangents[p + 1] * seg;
      d.push(
        'C',
        cp1x.toFixed(2), cp1y.toFixed(2),
        cp2x.toFixed(2), cp2y.toFixed(2),
        points[p + 1].x.toFixed(2), points[p + 1].y.toFixed(2)
      );
    }
    return d.join(' ');
  }

  function sparkline(el, opts) {
    var vbW = resolveWidth(el, opts, 220, 120);
    var optH = opts && opts.height !== undefined && opts.height !== null ? Number(opts.height) : 0;
    var vbH;
    if (Number.isFinite(optH) && optH > 0) {
      vbH = Math.round(optH);
    } else if (opts && Number(opts.width) > 0 && Number.isFinite(Number(opts.width))) {
      vbH = 38;
    } else {
      var elH = el && el.clientHeight ? el.clientHeight : 0;
      vbH = (elH >= 24 && elH <= 110) ? Math.round(elH) : 44;
    }

    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var rawValues = opts && Array.isArray(opts.values) ? opts.values : [];
    var rawLabels = opts && Array.isArray(opts.labels) ? opts.labels : null;
    var palette = getActivePalette(tokens);
    var color = safeColor(opts && opts.color, palette[0]);
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var unit = opts && opts.unit ? String(opts.unit) : '';
    var minZero = Boolean(opts && opts.minZero === true);
    var connectNulls = Boolean(opts && opts.connectNulls);

    if (!rawValues.length) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts));
      return;
    }

    var n = rawValues.length;
    var values = new Array(n);
    var minV = Infinity;
    var maxV = -Infinity;
    var validCount = 0;
    var lastValidIdx = -1;
    for (var i = 0; i < n; i++) {
      var raw = rawValues[i];
      if (isValidNumber(raw)) {
        var v = Number(raw);
        values[i] = v;
        validCount += 1;
        lastValidIdx = i;
        if (v < minV) minV = v;
        if (v > maxV) maxV = v;
      } else {
        values[i] = null;
      }
    }

    if (validCount === 0) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts));
      return;
    }

    var svg = createResponsiveSvg(vbW, vbH);
    var padX = 5;
    var padT = 6;
    var padB = 6;
    var innerW = Math.max(10, vbW - padX * 2);
    var innerH = Math.max(8, vbH - padT - padB);
    var baseY = vbH - padB;

    var gradId = nextId('spark');
    var defs = createSvgEl('defs');
    var grad = createSvgEl('linearGradient', { id: gradId, x1: '0%', y1: '0%', x2: '0%', y2: '100%' });
    grad.appendChild(createSvgEl('stop', { offset: '0%', 'stop-color': color, 'stop-opacity': '0.35' }));
    grad.appendChild(createSvgEl('stop', { offset: '100%', 'stop-color': color, 'stop-opacity': '0.02' }));
    defs.appendChild(grad);
    svg.appendChild(defs);

    var allZero = maxV === 0 && minV === 0;
    var isConstant = maxV === minV;
    var yMin = 0;
    var yMax = 1;

    if (!allZero && !isConstant) {
      var span = maxV - minV;
      if (minZero && minV >= 0) {
        yMin = 0;
        yMax = maxV;
      } else if (minV > 0) {
        yMin = Math.max(0, minV - span * 0.35);
        yMax = maxV + span * 0.12;
      } else if (minV < 0) {
        yMin = minV - span * 0.15;
        yMax = maxV + span * 0.15;
      } else {
        yMin = 0;
        yMax = maxV;
      }
    }

    var pts = new Array(n);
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
      } else {
        var x = n === 1 ? (padX + innerW / 2) : (padX + (k / (n - 1)) * innerW);
        var y;
        if (allZero) {
          y = baseY;
        } else if (isConstant) {
          y = padT + innerH * 0.45;
        } else {
          var norm = (vk - yMin) / (yMax - yMin);
          y = padT + innerH * (1 - norm);
        }
        var ptObj = { x: x, y: y, val: vk, idx: k };
        pts[k] = ptObj;
        currentSeg.push(ptObj);
      }
    }
    if (currentSeg.length) {
      segments.push(currentSeg);
    }

    if (segments.length === 1 && segments[0].length === 1) {
      var solePt = segments[0][0];
      svg.appendChild(createSvgEl('line', {
        x1: padX,
        y1: solePt.y.toFixed(1),
        x2: padX + innerW,
        y2: solePt.y.toFixed(1),
        stroke: color,
        'stroke-width': '1.4',
        'stroke-opacity': allZero ? '0.38' : '0.45',
        'stroke-dasharray': '3 3'
      }));
      svg.appendChild(createSvgEl('circle', {
        cx: solePt.x.toFixed(1),
        cy: solePt.y.toFixed(1),
        r: '3.2',
        fill: color
      }));
    } else {
      for (var sg = 0; sg < segments.length; sg++) {
        var seg = segments[sg];
        if (seg.length === 1) {
          svg.appendChild(createSvgEl('circle', {
            cx: seg[0].x.toFixed(1),
            cy: seg[0].y.toFixed(1),
            r: '2.6',
            fill: color,
            opacity: allZero ? '0.6' : '1'
          }));
        } else {
          var lineD = buildMonotonePath(seg);
          if (!allZero) {
            var areaD = lineD +
              ' L ' + seg[seg.length - 1].x.toFixed(2) + ' ' + baseY.toFixed(2) +
              ' L ' + seg[0].x.toFixed(2) + ' ' + baseY.toFixed(2) + ' Z';
            svg.appendChild(createSvgEl('path', {
              d: areaD,
              fill: 'url(#' + gradId + ')'
            }));
          }
          svg.appendChild(createSvgEl('path', {
            d: lineD,
            fill: 'none',
            stroke: color,
            'stroke-width': '1.8',
            'stroke-linecap': 'round',
            'stroke-linejoin': 'round',
            'stroke-opacity': allZero ? '0.45' : '1'
          }));
          var segLast = seg[seg.length - 1];
          if (segLast.idx === lastValidIdx) {
            svg.appendChild(createSvgEl('circle', {
              cx: segLast.x.toFixed(1),
              cy: segLast.y.toFixed(1),
              r: '2.5',
              fill: color,
              opacity: allZero ? '0.6' : '1'
            }));
          }
        }
      }
    }

    // Single reusable guide line + hover dot
    var guideLine = createSvgEl('line', {
      x1: 0,
      y1: Math.max(1, padT - 3),
      x2: 0,
      y2: Math.min(vbH - 1, baseY + 3),
      stroke: tokens.muted,
      'stroke-width': '1',
      'stroke-dasharray': '2 2',
      opacity: '0',
      'pointer-events': 'none'
    });
    svg.appendChild(guideLine);

    var hoverDot = createSvgEl('circle', {
      cx: 0,
      cy: 0,
      r: '3.5',
      fill: color,
      stroke: tokens.text,
      'stroke-width': '1.5',
      opacity: '0',
      'pointer-events': 'none'
    });
    svg.appendChild(hoverDot);

    function getSparkLabel(idx) {
      if (rawLabels && rawLabels[idx] !== undefined && rawLabels[idx] !== null) {
        var lbl = String(rawLabels[idx]);
        if (lbl !== '') return lbl;
      }
      return '第 ' + (idx + 1) + ' 项';
    }

    attachPlotHover(
      svg,
      vbW,
      vbH,
      function (svgX, svgY) {
        if (svgX < 0 || svgX > vbW || svgY < 0 || svgY > vbH) return -1;
        if (n === 1) return 0;
        var t = Math.max(0, Math.min(1, (svgX - padX) / innerW));
        return Math.round(t * (n - 1));
      },
      function (idx) {
        if (idx < 0) {
          guideLine.setAttribute('opacity', '0');
          hoverDot.setAttribute('opacity', '0');
        } else {
          var pt = pts[idx];
          var xCoord = pt
            ? pt.x
            : (n === 1 ? (padX + innerW / 2) : (padX + (idx / (n - 1)) * innerW));
          var px = xCoord.toFixed(1);
          guideLine.setAttribute('x1', px);
          guideLine.setAttribute('x2', px);
          guideLine.setAttribute('opacity', '0.65');
          if (pt) {
            hoverDot.setAttribute('cx', px);
            hoverDot.setAttribute('cy', pt.y.toFixed(1));
            hoverDot.setAttribute('opacity', '1');
          } else {
            hoverDot.setAttribute('opacity', '0');
          }
        }
      },
      function (tip, idx) {
        var pt = pts[idx];
        var lbl = getSparkLabel(idx);
        if (!pt) {
          addTipRow(tip, lbl, '—', tokens.muted);
        } else {
          addTipRow(tip, lbl, formatTooltipValue(pt.val, rawFormatOpt, unit, tooltipFormatOpt), color);
        }
      },
      tokens
    );

    el.appendChild(svg);
  }

  H.buildMonotonePath = buildMonotonePath;
  Charts.sparkline = sparkline;
})(typeof window !== 'undefined' ? window : globalThis);
