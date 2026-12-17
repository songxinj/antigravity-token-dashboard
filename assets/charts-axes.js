/* Antigravity Token Dashboard - Charts Axes, Gridlines, Legends & Geometry Primitives */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var createSvgEl = H.createSvgEl;
  var estimateTextWidth = H.estimateTextWidth;
  var truncateText = H.truncateText;

  function drawGridAndYAxis(svg, tokens, padL, padT, plotW, plotH, scale, formatFn) {
    var axisG = createSvgEl('g');
    for (var i = 0; i < scale.ticks.length; i++) {
      var tickVal = scale.ticks[i];
      var y = padT + plotH - (tickVal / scale.max) * plotH;
      axisG.appendChild(createSvgEl('line', {
        x1: padL,
        y1: y.toFixed(1),
        x2: padL + plotW,
        y2: y.toFixed(1),
        stroke: tokens.grid,
        'stroke-width': i === 0 ? '1.2' : '1',
        'stroke-dasharray': i === 0 ? null : '3 3'
      }));
      axisG.appendChild(createSvgEl('text', {
        x: padL - 8,
        y: y.toFixed(1),
        'text-anchor': 'end',
        'dominant-baseline': 'central',
        fill: tokens.muted,
        'font-size': '11',
        'font-family': 'inherit'
      }, String(formatFn(tickVal))));
    }
    svg.appendChild(axisG);
  }

  function drawXAxisLabels(svg, tokens, labels, padL, yPos, step, plotW, compact, ensureLast) {
    var n = labels.length;
    if (!n) return;

    // compact：类目较少的分类轴（如速度分布区间）使用稍小字号与更紧的间距，尽量完整显示每个标签
    var FONT_SIZE = compact ? 10 : 11;
    var MAX_LABEL_PX = 96;
    var SAFETY_GAP = compact ? 4 : 14;
    var WIDTH_BUFFER = compact ? 1.0 : 1.12;

    // 破折号 / 连接号实际渲染宽度与半角字符相近，紧凑模式下按半角估算，避免误判碰撞而跳过标签
    function measureLabel(s) {
      return estimateTextWidth(compact ? String(s).replace(/[\u2013\u2014~]/g, '-') : s, FONT_SIZE);
    }

    function buildTick(idx) {
      var text = truncateText(labels[idx], MAX_LABEL_PX, FONT_SIZE);
      var rawW = measureLabel(text);
      var w = rawW * WIDTH_BUFFER;
      var cx = padL + (idx + 0.5) * step;
      var anchor = 'middle';
      var xTxt = cx;

      if (n > 1 && idx === 0 && cx - w / 2 < padL - 6) {
        anchor = 'start';
        xTxt = Math.max(4, cx - step * 0.35);
      } else if (n > 1 && idx === n - 1 && cx + w / 2 > padL + plotW + 6) {
        anchor = 'end';
        xTxt = Math.min(padL + plotW + 4, cx + step * 0.35);
      }

      var left = anchor === 'start' ? xTxt : anchor === 'end' ? xTxt - w : xTxt - w / 2;
      var right = anchor === 'start' ? xTxt + w : anchor === 'end' ? xTxt : xTxt + w / 2;
      return {
        idx: idx,
        text: text,
        anchor: anchor,
        xTxt: xTxt,
        w: w,
        left: left,
        right: right
      };
    }

    var maxLblPx = 0;
    for (var i = 0; i < n; i++) {
      var lw = Math.min(MAX_LABEL_PX, measureLabel(labels[i])) * WIDTH_BUFFER;
      if (lw > maxLblPx) maxLblPx = lw;
    }

    var selected = [];
    if (n === 1) {
      selected.push(buildTick(0));
    } else {
      var minStride = Math.max(1, Math.ceil((maxLblPx + SAFETY_GAP) / Math.max(0.5, step)));
      var niceStrides = (n === 24 || n === 25)
        ? [1, 2, 3, 4, 6, 8, 12, 24]
        : [1, 2, 3, 4, 5, 6, 7, 10, 12, 14, 15, 20, 28, 30, 45, 60, 90, 120];
      var candidates = [];
      for (var cs = 0; cs < niceStrides.length; cs++) {
        if (niceStrides[cs] >= minStride) candidates.push(niceStrides[cs]);
      }
      if (!candidates.length) candidates.push(minStride);
      // 保底步长，防止边缘锚定偏移导致常规步长仍碰撞
      var lastCand = candidates[candidates.length - 1];
      if (lastCand < n) candidates.push(Math.min(n, Math.max(lastCand + 1, Math.ceil(lastCand * 1.5))));
      if (candidates[candidates.length - 1] < n) candidates.push(n);

      var chosenStride = candidates[candidates.length - 1];
      for (var ci = 0; ci < candidates.length; ci++) {
        var stride = candidates[ci];
        var picks = [];
        var ok = true;
        var prevTick = null;
        for (var idx = 0; idx < n; idx += stride) {
          var tkCand = buildTick(idx);
          if (prevTick && tkCand.left < prevTick.right + SAFETY_GAP) {
            ok = false;
            break;
          }
          picks.push(tkCand);
          prevTick = tkCand;
        }
        if (ok) {
          selected = picks;
          chosenStride = stride;
          break;
        }
      }

      if (!selected.length) {
        selected.push(buildTick(0));
      }

      // 仅当末尾索引与上一个刻度间距接近完整步长且不碰撞时才追加；ensureLast 模式下确保右端最新时段带标签
      var lastSel = selected[selected.length - 1];
      if (lastSel && lastSel.idx < n - 1) {
        var lastTick = buildTick(n - 1);
        if (lastTick.left >= lastSel.right + SAFETY_GAP && (ensureLast || (n - 1 - lastSel.idx) >= chosenStride * 0.8)) {
          selected.push(lastTick);
        } else if (ensureLast && selected.length >= 2 && lastSel.idx === n - 2 && lastTick.left >= selected[selected.length - 2].right + SAFETY_GAP) {
          selected[selected.length - 1] = lastTick;
        }
      }
    }

    for (var k = 0; k < selected.length; k++) {
      var tk = selected[k];
      svg.appendChild(createSvgEl('text', {
        x: tk.xTxt.toFixed(1),
        y: yPos,
        'text-anchor': tk.anchor,
        'dominant-baseline': 'hanging',
        fill: tokens.muted,
        'font-size': String(FONT_SIZE),
        'font-family': 'inherit'
      }, tk.text));
    }
  }

  function drawTopLegend(svg, tokens, series, padL, vbW, padR) {
    var legendX = padL;
    var legendY = 14;
    var groups = [];
    for (var li = 0; li < series.length; li++) {
      var sItem = series[li];
      var lblW = estimateTextWidth(sItem.name, 11.5);
      if (legendX + 16 + lblW > vbW - padR && li > 0) {
        legendX = padL;
        legendY += 18;
      }
      var legG = createSvgEl('g', { style: 'cursor:pointer' });
      legG.appendChild(createSvgEl('rect', {
        x: legendX,
        y: legendY - 5,
        width: 10,
        height: 10,
        rx: 3,
        fill: sItem.color
      }));
      legG.appendChild(createSvgEl('text', {
        x: legendX + 15,
        y: legendY,
        'dominant-baseline': 'central',
        fill: tokens.text,
        'font-size': '11.5',
        'font-family': 'inherit'
      }, sItem.name));
      svg.appendChild(legG);
      legendX += 15 + lblW + 18;
      groups.push({ legG: legG, els: [] });
    }
    return { legendY: legendY, groups: groups };
  }

  function bindSeriesLegendHover(seriesGroups) {
    for (var sg = 0; sg < seriesGroups.length; sg++) {
      (function (activeIdx) {
        var lg = seriesGroups[activeIdx].legG;
        lg.addEventListener('pointerenter', function () {
          for (var j = 0; j < seriesGroups.length; j++) {
            var op = j === activeIdx ? '1' : '0.24';
            var els = seriesGroups[j].els;
            for (var r = 0; r < els.length; r++) {
              els[r].style.opacity = op;
            }
            seriesGroups[j].legG.style.opacity = j === activeIdx ? '1' : '0.45';
          }
        });
        lg.addEventListener('pointerleave', function () {
          for (var j = 0; j < seriesGroups.length; j++) {
            var els = seriesGroups[j].els;
            for (var r = 0; r < els.length; r++) {
              els[r].style.opacity = '1';
            }
            seriesGroups[j].legG.style.opacity = '1';
          }
        });
      })(sg);
    }
  }

  function roundedTopRectPath(x, y, w, h, r) {
    var rad = Math.max(0, Math.min(r, w / 2, h));
    if (rad <= 0.2) {
      return 'M' + x.toFixed(1) + ' ' + y.toFixed(2) +
        'h' + w.toFixed(1) + 'v' + h.toFixed(2) + 'h-' + w.toFixed(1) + 'Z';
    }
    var x0 = x.toFixed(1);
    var x1 = (x + w).toFixed(1);
    var y0 = y.toFixed(2);
    var y1 = (y + h).toFixed(2);
    return 'M' + x0 + ' ' + y1 +
      'L' + x0 + ' ' + (y + rad).toFixed(2) +
      'Q' + x0 + ' ' + y0 + ' ' + (x + rad).toFixed(1) + ' ' + y0 +
      'L' + (x + w - rad).toFixed(1) + ' ' + y0 +
      'Q' + x1 + ' ' + y0 + ' ' + x1 + ' ' + (y + rad).toFixed(2) +
      'L' + x1 + ' ' + y1 + 'Z';
  }

  H.drawGridAndYAxis = drawGridAndYAxis;
  H.drawXAxisLabels = drawXAxisLabels;
  H.drawTopLegend = drawTopLegend;
  H.bindSeriesLegendHover = bindSeriesLegendHover;
  H.roundedTopRectPath = roundedTopRectPath;
})(typeof window !== 'undefined' ? window : globalThis);
