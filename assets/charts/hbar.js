/* Antigravity Token Dashboard - Horizontal Ranked Bar Chart */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var safeNumber = H.safeNumber;
  var safeColor = H.safeColor;
  var fmt = H.fmt;
  var fmtFull = H.fmtFull;
  var getActivePalette = H.getActivePalette;
  var createSvgEl = H.createSvgEl;
  var createResponsiveSvg = H.createResponsiveSvg;
  var resolveWidth = H.resolveWidth;
  var hideTooltip = H.hideTooltip;
  var isTokenUnit = H.isTokenUnit;
  var formatTooltipValue = H.formatTooltipValue;
  var compactFormatter = H.compactFormatter;
  var emptyMessage = H.emptyMessage;
  var addTipRow = H.addTipRow;
  var addTipTitle = H.addTipTitle;
  var clearAndPrepare = H.clearAndPrepare;
  var renderEmpty = H.renderEmpty;
  var estimateTextWidth = H.estimateTextWidth;
  var truncateText = H.truncateText;
  var bindHover = H.bindHover;
  var makeClickable = H.makeClickable;
  var hasActiveKey = H.hasActiveKey;

  function hBar(el, opts) {
    var vbW = resolveWidth(el, opts, 560, 280);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var rawItems = opts && Array.isArray(opts.items) ? opts.items : [];
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var formatFn = rawFormatOpt || fmt;
    var unit = opts && opts.unit ? String(opts.unit) : '';
    var dualValue = Boolean(opts && opts.dualValue === true);
    var topFmt = dualValue ? compactFormatter(rawFormatOpt) : formatFn;
    var dualIsCount = dualValue && topFmt === fmt;
    var onItemClick = opts && typeof opts.onItemClick === 'function' ? opts.onItemClick : null;
    var useActiveKey = hasActiveKey(opts);
    var activeKey = useActiveKey ? opts.activeKey : null;
    var palette = getActivePalette(tokens);
    var defaultColor = palette[0];
    var baseColor = opts && opts.color ? safeColor(opts.color, defaultColor) : null;
    var accentColor = baseColor || defaultColor;
    var tipMetricLabel = opts && typeof opts.metricLabel === 'string' && opts.metricLabel
      ? opts.metricLabel
      : ((isTokenUnit(unit) || !rawFormatOpt || rawFormatOpt === fmt || rawFormatOpt === fmtFull) ? 'Token 用量' : '数值');

    var items = [];
    var maxVal = 0;
    var activeIdx = -1;
    for (var i = 0; i < rawItems.length; i++) {
      var it = rawItems[i] || {};
      var val = Math.max(0, safeNumber(it.value));
      if (val > maxVal) maxVal = val;
      if (useActiveKey && activeIdx < 0 && it.key !== undefined && it.key === activeKey) {
        activeIdx = items.length;
      }
      items.push({
        name: String(it.name || '(未命名)'),
        value: val,
        sub: it.sub ? String(it.sub) : '',
        share: it.share ? String(it.share) : '',
        raw: rawItems[i]
      });
    }

    if (!items.length || maxVal <= 0) {
      renderEmpty(el, tokens, vbW, 200, emptyMessage(opts));
      return;
    }

    // 分栏展示时共享同一刻度（opts.maxValue）并延续排名序号（opts.rankStart）
    var sharedMax = opts && Number(opts.maxValue) > 0 ? Number(opts.maxValue) : 0;
    if (sharedMax > maxVal) maxVal = sharedMax;
    var rankStart = opts && Number(opts.rankStart) > 0 ? Math.floor(Number(opts.rankStart)) : 1;

    // Pre-format right-side values (compact on top; exact below only when it differs, in dualValue mode)
    var valTexts = new Array(items.length);
    var exactTexts = new Array(items.length);
    var anyExact = false;
    var anyShare = false;
    var maxTopValW = 0;
    var maxSubValW = 0;
    for (var vi = 0; vi < items.length; vi++) {
      var vt = String(topFmt(items[vi].value));
      valTexts[vi] = vt;
      var ex = '';
      if (dualIsCount) {
        ex = fmtFull(items[vi].value);
        if (ex === vt) ex = '';
      }
      exactTexts[vi] = ex;
      if (ex) anyExact = true;
      if (items[vi].share) anyShare = true;
      var topFs = dualValue ? 12.5 : 12;
      var vw = Math.ceil(estimateTextWidth(vt, topFs) * 1.12) + 14;
      if (vw > maxTopValW) maxTopValW = vw;
      if (ex) {
        var ew = Math.ceil(estimateTextWidth(ex, 11) * 1.1) + 14;
        if (ew > maxSubValW) maxSubValW = ew;
      }
    }

    // 双行排行榜布局（如工作区排行）：左侧名称与副标题垂直左对齐，右侧紧凑值+精确值，底部纤细 4px 进度条
    var stackedRow = dualValue && (anyExact || anyShare);
    var rowH = stackedRow ? 54 : 38;
    var padX = 8;
    var padT = 4;
    var padB = 4;
    var vbH = padT + items.length * rowH + padB;
    var trackW = Math.max(60, vbW - padX * 2);

    var svg = createResponsiveSvg(vbW, vbH);
    var trackBg = tokens.light ? 'rgba(24, 24, 27, 0.05)' : 'rgba(255, 255, 255, 0.08)';
    var hoverBg = tokens.light ? 'rgba(24, 24, 27, 0.032)' : 'rgba(255, 255, 255, 0.045)';
    var activeBg = tokens.light ? 'rgba(108, 92, 231, 0.08)' : 'rgba(165, 139, 249, 0.13)';
    // Left text may never extend into the right-aligned value column; truncate instead
    var availLeftW = Math.max(0, trackW - maxTopValW);

    // 固定排名列宽，保证双行模式下每一行的名称、副标题与进度条严格左对齐
    var maxRankStr = String(items.length + rankStart - 1);
    var rankColW = stackedRow ? Math.max(20, Math.ceil(estimateTextWidth(maxRankStr, 11.5) * 1.1) + 10) : 0;

    for (var r = 0; r < items.length; r++) {
      var item = items[r];
      var y = padT + r * rowH;
      var valText = valTexts[r];
      var exactText = exactTexts[r];
      var isActive = r === activeIdx;
      var rankNum = r + rankStart;

      var rowG = createSvgEl('g');
      rowG.style.transition = 'opacity 0.15s ease';
      var bg = createSvgEl('rect', {
        x: 1,
        y: y + 1,
        width: vbW - 2,
        height: rowH - 4,
        rx: 8,
        fill: isActive ? activeBg : hoverBg,
        stroke: isActive ? accentColor : null,
        'stroke-opacity': isActive ? '0.45' : null,
        'stroke-width': isActive ? '1' : null,
        opacity: isActive ? '1' : '0'
      });
      rowG.appendChild(bg);

      if (stackedRow) {
        var nameX = padX + rankColW;
        var line1Y = y + 15;
        var line2Y = y + 31;
        var barY = y + 42;
        var barH = 4;
        var barTrackW = Math.max(40, vbW - padX - nameX);

        // 排名数字（定宽右对齐）
        rowG.appendChild(createSvgEl('text', {
          x: (nameX - 8).toFixed(1),
          y: line1Y,
          'text-anchor': 'end',
          'dominant-baseline': 'central',
          fill: isActive ? accentColor : tokens.muted,
          'font-size': '11.5',
          'font-weight': '600',
          'font-family': 'inherit',
          style: 'font-variant-numeric: tabular-nums'
        }, String(rankNum)));

        // 第一行左：工作区名称
        var topAvailW = Math.max(24, barTrackW - maxTopValW);
        rowG.appendChild(createSvgEl('text', {
          x: nameX.toFixed(1),
          y: line1Y,
          'dominant-baseline': 'central',
          fill: tokens.text,
          'font-size': '12.5',
          'font-weight': isActive ? '650' : '600',
          'font-family': 'inherit'
        }, truncateText(item.name, topAvailW / 1.06, 12.5)));

        // 第一行右：简写数值
        rowG.appendChild(createSvgEl('text', {
          x: vbW - padX,
          y: line1Y,
          'text-anchor': 'end',
          'dominant-baseline': 'central',
          fill: tokens.text,
          'font-size': '12.5',
          'font-weight': '700',
          'font-family': 'inherit',
          style: 'font-variant-numeric: tabular-nums'
        }, valText));

        // 第二行左：占比 + 元信息（严格对齐名称左边缘，不与右侧精确数字碰撞）
        var subAvailW = Math.max(24, barTrackW - maxSubValW);
        if (item.share || item.sub) {
          var metaTextEl = createSvgEl('text', {
            x: nameX.toFixed(1),
            y: line2Y,
            'dominant-baseline': 'central',
            fill: tokens.muted,
            'font-size': '11',
            'font-family': 'inherit',
            style: 'font-variant-numeric: tabular-nums'
          });
          if (item.share && item.sub) {
            var shareW = Math.ceil(estimateTextWidth(item.share, 11) * 1.08);
            var shareSpan = createSvgEl('tspan', {
              fill: isActive ? accentColor : tokens.numSub,
              'font-weight': '600'
            }, item.share);
            metaTextEl.appendChild(shareSpan);
            var leftForSub = subAvailW - shareW - 10;
            if (leftForSub >= 36) {
              metaTextEl.appendChild(createSvgEl('tspan', { fill: tokens.muted }, ' · ' + truncateText(item.sub, leftForSub / 1.06, 11)));
            }
          } else {
            metaTextEl.textContent = truncateText(item.share || item.sub, subAvailW / 1.06, 11);
          }
          rowG.appendChild(metaTextEl);
        }

        // 第二行右：完整精确数值（相同时省略）
        if (exactText) {
          rowG.appendChild(createSvgEl('text', {
            x: vbW - padX,
            y: line2Y,
            'text-anchor': 'end',
            'dominant-baseline': 'central',
            fill: tokens.numSub,
            'font-size': '11',
            'font-family': 'inherit',
            style: 'font-variant-numeric: tabular-nums'
          }, exactText));
        }

        // 纤细进度条（左边缘与名称对齐）
        rowG.appendChild(createSvgEl('rect', {
          x: nameX.toFixed(1),
          y: barY,
          width: barTrackW.toFixed(1),
          height: barH,
          rx: barH / 2,
          fill: trackBg
        }));
        var fillW = item.value > 0 ? Math.max(3, (item.value / maxVal) * barTrackW) : 0;
        rowG.appendChild(createSvgEl('rect', {
          x: nameX.toFixed(1),
          y: barY,
          width: fillW.toFixed(1),
          height: barH,
          rx: barH / 2,
          fill: accentColor,
          'fill-opacity': '0.88'
        }));
      } else {
        var rankPrefix = rankNum + '. ';
        var prefixW = Math.ceil(estimateTextWidth(rankPrefix, 11.5) * 1.1) + 2;
        var textY = y + 13;
        var remAfterPrefix = availLeftW - prefixW;

        rowG.appendChild(createSvgEl('text', {
          x: padX,
          y: textY,
          'dominant-baseline': 'central',
          fill: tokens.muted,
          'font-size': '11.5',
          'font-weight': '600',
          'font-family': 'inherit'
        }, rankPrefix));

        if (remAfterPrefix >= 12) {
          // 名称优先占满可用宽度（避免不同模型被截成相同前缀），副标题只使用剩余空间；完整副标题始终在悬浮提示中
          var nameMaxW = Math.max(12, remAfterPrefix);
          var dispName = truncateText(item.name, nameMaxW / 1.08, 12);
          var nameActualW = Math.ceil(estimateTextWidth(dispName, 12) * 1.08);

          rowG.appendChild(createSvgEl('text', {
            x: (padX + prefixW).toFixed(1),
            y: textY,
            'dominant-baseline': 'central',
            fill: tokens.text,
            'font-size': '12',
            'font-weight': isActive ? '600' : '500',
            'font-family': 'inherit'
          }, dispName));

          var remSubW = remAfterPrefix - nameActualW - 10;
          if (item.sub && remSubW >= 56) {
            rowG.appendChild(createSvgEl('text', {
              x: (padX + prefixW + nameActualW + 8).toFixed(1),
              y: textY,
              'dominant-baseline': 'central',
              fill: tokens.muted,
              'font-size': '11',
              'font-family': 'inherit'
            }, truncateText(item.sub, remSubW / 1.06, 11)));
          }
        }

        rowG.appendChild(createSvgEl('text', {
          x: vbW - padX,
          y: textY,
          'text-anchor': 'end',
          'dominant-baseline': 'central',
          fill: tokens.text,
          'font-size': '12',
          'font-weight': '600',
          'font-family': 'inherit',
          style: 'font-variant-numeric: tabular-nums'
        }, valText));

        var singleBarY = y + 24;
        var singleBarH = 6;
        rowG.appendChild(createSvgEl('rect', {
          x: padX,
          y: singleBarY,
          width: trackW,
          height: singleBarH,
          rx: singleBarH / 2,
          fill: trackBg
        }));

        var singleFillW = item.value > 0 ? Math.max(4, (item.value / maxVal) * trackW) : 0;
        rowG.appendChild(createSvgEl('rect', {
          x: padX,
          y: singleBarY,
          width: singleFillW.toFixed(1),
          height: singleBarH,
          rx: singleBarH / 2,
          fill: accentColor,
          'fill-opacity': '0.88'
        }));
      }

      svg.appendChild(rowG);

      (function (rowIdx, dItem, bgEl, rowEl, rowActive) {
        function restore() {
          bgEl.setAttribute('opacity', rowActive ? '1' : '0');
          rowEl.style.opacity = activeIdx < 0 || rowActive ? '1' : '0.6';
        }
        function highlight() {
          bgEl.setAttribute('opacity', '1');
          rowEl.style.opacity = '1';
        }
        restore();
        bindHover(
          rowEl,
          svg,
          tokens,
          highlight,
          function (tip) {
            addTipTitle(tip, '#' + (rowIdx + rankStart) + ' ' + dItem.name, dItem.sub, tokens.muted);
            addTipRow(tip, tipMetricLabel, formatTooltipValue(dItem.value, rawFormatOpt, unit, tooltipFormatOpt), accentColor);
            if (dItem.share) {
              addTipRow(tip, '占比', dItem.share);
            }
          },
          restore,
          onItemClick ? 'pointer' : 'default'
        );
        if (onItemClick) {
          var aria = '#' + (rowIdx + rankStart) + ' ' + dItem.name + ' ' +
            formatTooltipValue(dItem.value, rawFormatOpt, unit, tooltipFormatOpt);
          makeClickable(rowEl, function () {
            hideTooltip();
            onItemClick(dItem.raw, rowIdx);
          }, aria, rowActive, true);
          rowEl.addEventListener('focus', highlight);
          rowEl.addEventListener('blur', restore);
        }
      })(r, item, bg, rowG, isActive);
    }

    el.appendChild(svg);
  }


  Charts.hBar = hBar;
})(typeof window !== 'undefined' ? window : globalThis);
