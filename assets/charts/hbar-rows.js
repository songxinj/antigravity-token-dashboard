/* Antigravity Token Dashboard - Horizontal Bar Row Builders (Stacked Dual-Line & Compact) */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var createSvgEl = H.createSvgEl;
  var estimateTextWidth = H.estimateTextWidth;
  var truncateText = H.truncateText;

  function appendStackedMetaLine(rowG, ctx, item, nameX, line2Y, subAvailW, isActive) {
    if (!item.share && !item.sub) return;
    var tokens = ctx.tokens;
    var metaTextEl = createSvgEl('text', {
      x: nameX.toFixed(1), y: line2Y, 'dominant-baseline': 'central',
      fill: tokens.muted, 'font-size': '11', 'font-family': 'inherit',
      style: 'font-variant-numeric: tabular-nums'
    });
    if (item.share && item.sub) {
      var shareW = Math.ceil(estimateTextWidth(item.share, 11) * 1.08);
      metaTextEl.appendChild(createSvgEl('tspan', {
        fill: isActive ? ctx.accentColor : tokens.numSub, 'font-weight': '600'
      }, item.share));
      var leftForSub = subAvailW - shareW - 10;
      if (leftForSub >= 36) {
        metaTextEl.appendChild(createSvgEl('tspan', { fill: tokens.muted }, ' · ' + truncateText(item.sub, leftForSub / 1.06, 11)));
      }
    } else {
      metaTextEl.textContent = truncateText(item.share || item.sub, subAvailW / 1.06, 11);
    }
    rowG.appendChild(metaTextEl);
  }

  function renderStackedHBarRow(rowG, ctx, item, valText, exactText, y, rankNum, isActive) {
    var tokens = ctx.tokens;
    var nameX = ctx.padX + ctx.rankColW;
    var line1Y = y + 15;
    var line2Y = y + 31;
    var barY = y + 42;
    var barH = 4;
    var barTrackW = Math.max(40, ctx.vbW - ctx.padX - nameX);

    rowG.appendChild(createSvgEl('text', {
      x: (nameX - 8).toFixed(1), y: line1Y, 'text-anchor': 'end', 'dominant-baseline': 'central',
      fill: isActive ? ctx.accentColor : tokens.muted, 'font-size': '11.5', 'font-weight': '600', 'font-family': 'inherit',
      style: 'font-variant-numeric: tabular-nums'
    }, String(rankNum)));

    var topAvailW = Math.max(24, barTrackW - ctx.maxTopValW);
    rowG.appendChild(createSvgEl('text', {
      x: nameX.toFixed(1), y: line1Y, 'dominant-baseline': 'central',
      fill: tokens.text, 'font-size': '12.5', 'font-weight': isActive ? '650' : '600', 'font-family': 'inherit'
    }, truncateText(item.name, topAvailW / 1.06, 12.5)));

    rowG.appendChild(createSvgEl('text', {
      x: ctx.vbW - ctx.padX, y: line1Y, 'text-anchor': 'end', 'dominant-baseline': 'central',
      fill: tokens.text, 'font-size': '12.5', 'font-weight': '700', 'font-family': 'inherit',
      style: 'font-variant-numeric: tabular-nums'
    }, valText));

    appendStackedMetaLine(rowG, ctx, item, nameX, line2Y, Math.max(24, barTrackW - ctx.maxSubValW), isActive);
    if (exactText) {
      rowG.appendChild(createSvgEl('text', {
        x: ctx.vbW - ctx.padX, y: line2Y, 'text-anchor': 'end', 'dominant-baseline': 'central',
        fill: tokens.numSub, 'font-size': '11', 'font-family': 'inherit',
        style: 'font-variant-numeric: tabular-nums'
      }, exactText));
    }

    rowG.appendChild(createSvgEl('rect', {
      x: nameX.toFixed(1), y: barY, width: barTrackW.toFixed(1), height: barH, rx: barH / 2, fill: ctx.trackBg
    }));
    var fillW = item.value > 0 ? Math.max(3, (item.value / ctx.maxVal) * barTrackW) : 0;
    rowG.appendChild(createSvgEl('rect', {
      x: nameX.toFixed(1), y: barY, width: fillW.toFixed(1), height: barH, rx: barH / 2,
      fill: ctx.accentColor, 'fill-opacity': '0.88'
    }));
  }

  function renderCompactHBarRow(rowG, ctx, item, valText, y, rankNum, isActive) {
    var tokens = ctx.tokens;
    var rankPrefix = rankNum + '. ';
    var prefixW = Math.ceil(estimateTextWidth(rankPrefix, 11.5) * 1.1) + 2;
    var textY = y + 13;
    var remAfterPrefix = ctx.availLeftW - prefixW;

    rowG.appendChild(createSvgEl('text', {
      x: ctx.padX, y: textY, 'dominant-baseline': 'central',
      fill: tokens.muted, 'font-size': '11.5', 'font-weight': '600', 'font-family': 'inherit'
    }, rankPrefix));

    if (remAfterPrefix >= 12) {
      var dispName = truncateText(item.name, Math.max(12, remAfterPrefix) / 1.08, 12);
      var nameActualW = Math.ceil(estimateTextWidth(dispName, 12) * 1.08);
      rowG.appendChild(createSvgEl('text', {
        x: (ctx.padX + prefixW).toFixed(1), y: textY, 'dominant-baseline': 'central',
        fill: tokens.text, 'font-size': '12', 'font-weight': isActive ? '600' : '500', 'font-family': 'inherit'
      }, dispName));

      var remSubW = remAfterPrefix - nameActualW - 10;
      if (item.sub && remSubW >= 56) {
        rowG.appendChild(createSvgEl('text', {
          x: (ctx.padX + prefixW + nameActualW + 8).toFixed(1), y: textY, 'dominant-baseline': 'central',
          fill: tokens.muted, 'font-size': '11', 'font-family': 'inherit'
        }, truncateText(item.sub, remSubW / 1.06, 11)));
      }
    }

    rowG.appendChild(createSvgEl('text', {
      x: ctx.vbW - ctx.padX, y: textY, 'text-anchor': 'end', 'dominant-baseline': 'central',
      fill: tokens.text, 'font-size': '12', 'font-weight': '600', 'font-family': 'inherit',
      style: 'font-variant-numeric: tabular-nums'
    }, valText));

    var singleBarY = y + 24;
    var singleBarH = 6;
    rowG.appendChild(createSvgEl('rect', {
      x: ctx.padX, y: singleBarY, width: ctx.trackW, height: singleBarH, rx: singleBarH / 2, fill: ctx.trackBg
    }));
    var singleFillW = item.value > 0 ? Math.max(4, (item.value / ctx.maxVal) * ctx.trackW) : 0;
    rowG.appendChild(createSvgEl('rect', {
      x: ctx.padX, y: singleBarY, width: singleFillW.toFixed(1), height: singleBarH, rx: singleBarH / 2,
      fill: ctx.accentColor, 'fill-opacity': '0.88'
    }));
  }

  H.renderStackedHBarRow = renderStackedHBarRow;
  H.renderCompactHBarRow = renderCompactHBarRow;
})(typeof window !== 'undefined' ? window : globalThis);
