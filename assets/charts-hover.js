/* Antigravity Token Dashboard - Charts Pointer Hover Delegation & Clickable SVG Controls */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var ensureGlobalListeners = H.ensureGlobalListeners;
  var getRectEpoch = H.getRectEpoch;
  var getActiveHoverOwner = H.getActiveHoverOwner;
  var setActiveHover = H.setActiveHover;
  var clearActiveHoverIfOwner = H.clearActiveHoverIfOwner;
  var invokeActiveHoverReset = H.invokeActiveHoverReset;
  var showTooltip = H.showTooltip;
  var positionTooltip = H.positionTooltip;
  var hideTooltip = H.hideTooltip;
  var nowMs = H.nowMs;
  var rectsEqual = H.rectsEqual;

  // Element-level hover (donut slices/legend, hBar rows). Registers as the active hover owner so that
  // scroll / resize / hide also resets the visual highlight, not just the tooltip.
  function bindHover(target, svg, tokens, onEnter, buildTip, onLeave, cursor) {
    ensureGlobalListeners();
    target.style.cursor = cursor || 'pointer';
    var hovering = false;
    function reset() {
      clearActiveHoverIfOwner(target);
      if (hovering) {
        hovering = false;
        if (onLeave) onLeave();
      }
      hideTooltip();
    }
    target.addEventListener('pointerenter', function (e) {
      if (getActiveHoverOwner() && getActiveHoverOwner() !== target) {
        invokeActiveHoverReset();
      }
      hovering = true;
      setActiveHover(target, reset);
      if (onEnter) onEnter();
      showTooltip(e, tokens, buildTip);
    });
    target.addEventListener('pointermove', function (e) {
      if (!hovering) return;
      positionTooltip(e.clientX, e.clientY);
    });
    target.addEventListener('pointerleave', reset);
    if (svg && !svg._agyLeaveBound) {
      svg._agyLeaveBound = true;
      svg.addEventListener('pointerleave', function () {
        var owner = getActiveHoverOwner();
        if (owner && typeof svg.contains === 'function' && svg.contains(owner)) {
          invokeActiveHoverReset();
        } else {
          hideTooltip();
        }
      });
    }
  }

  // Make an SVG element behave like a button (click + Enter/Space). focusable=false keeps it out of Tab order.
  function makeClickable(target, onActivate, ariaLabel, pressed, focusable) {
    target.style.cursor = 'pointer';
    if (focusable !== false) {
      target.setAttribute('role', 'button');
      target.setAttribute('tabindex', '0');
      if (ariaLabel) target.setAttribute('aria-label', ariaLabel);
      target.setAttribute('aria-pressed', pressed ? 'true' : 'false');
    }
    target.addEventListener('click', function (e) {
      onActivate(e);
    });
    target.addEventListener('keydown', function (e) {
      var k = e.key;
      if (k === 'Enter' || k === ' ' || k === 'Spacebar') {
        if (e.preventDefault) e.preventDefault();
        onActivate(e);
      }
    });
  }

  function hasActiveKey(opts) {
    return Boolean(opts) && opts.activeKey !== undefined && opts.activeKey !== null && opts.activeKey !== '';
  }

  // Single SVG-level pointer delegation for bar, stackedBar, line, sparkline, heatmap
  function attachPlotHover(svg, vbW, vbH, getIndexAt, onActiveChange, buildTipForIndex, tokens) {
    ensureGlobalListeners();
    var svgRect = null;
    var svgRectEpoch = -1;
    var rectStable = false;
    var lastRectReadTs = 0;
    var activeIdx = -1;
    var cursorActive = false;

    function ensureRect() {
      var curEpoch = getRectEpoch();
      if (!svgRect || svgRectEpoch !== curEpoch) {
        svgRect = svg.getBoundingClientRect();
        svgRectEpoch = curEpoch;
        rectStable = false;
        lastRectReadTs = nowMs();
        return svgRect;
      }
      // Refresh rect across frames until position stabilizes (e.g., during the 240ms drawer slide transition)
      if (!rectStable) {
        var now = nowMs();
        if (now - lastRectReadTs >= 16) {
          var fresh = svg.getBoundingClientRect();
          lastRectReadTs = now;
          if (rectsEqual(svgRect, fresh)) {
            rectStable = true;
          } else {
            svgRect = fresh;
          }
        }
      }
      return svgRect;
    }

    function reset() {
      svgRect = null;
      svgRectEpoch = -1;
      rectStable = false;
      if (activeIdx !== -1) {
        var prev = activeIdx;
        activeIdx = -1;
        onActiveChange(-1, prev);
      }
      if (cursorActive) {
        cursorActive = false;
        svg.style.cursor = '';
      }
      clearActiveHoverIfOwner(svg);
      hideTooltip();
    }

    function handleMove(e) {
      var rect = ensureRect();
      if (!rect || rect.width <= 0 || rect.height <= 0) return;

      var scale = Math.min(rect.width / vbW, rect.height / vbH);
      if (!(scale > 0)) return;
      var offsetX = (rect.width - vbW * scale) / 2;
      var offsetY = (rect.height - vbH * scale) / 2;
      var svgX = (e.clientX - rect.left - offsetX) / scale;
      var svgY = (e.clientY - rect.top - offsetY) / scale;

      var idx = getIndexAt(svgX, svgY);
      if (idx < 0) {
        if (activeIdx !== -1) {
          var prev = activeIdx;
          activeIdx = -1;
          onActiveChange(-1, prev);
          hideTooltip();
        }
        if (cursorActive) {
          cursorActive = false;
          svg.style.cursor = '';
        }
        return;
      }

      if (!cursorActive) {
        cursorActive = true;
        svg.style.cursor = 'pointer';
      }
      if (getActiveHoverOwner() && getActiveHoverOwner() !== svg) {
        invokeActiveHoverReset();
      }
      setActiveHover(svg, reset);

      if (idx !== activeIdx) {
        var oldIdx = activeIdx;
        activeIdx = idx;
        onActiveChange(idx, oldIdx);
        showTooltip(e, tokens, function (tip) {
          buildTipForIndex(tip, idx);
        });
      } else {
        positionTooltip(e.clientX, e.clientY);
      }
    }

    svg.addEventListener('pointerenter', function (e) {
      svgRect = svg.getBoundingClientRect();
      svgRectEpoch = getRectEpoch();
      rectStable = false;
      lastRectReadTs = nowMs();
      handleMove(e);
    });
    svg.addEventListener('pointermove', handleMove);
    svg.addEventListener('pointerleave', reset);
  }

  H.bindHover = bindHover;
  H.makeClickable = makeClickable;
  H.hasActiveKey = hasActiveKey;
  H.attachPlotHover = attachPlotHover;
})(typeof window !== 'undefined' ? window : globalThis);
