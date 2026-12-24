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

  function bindSvgRootLeave(svg) {
    if (!svg || svg._agyLeaveBound) return;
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
      if (getActiveHoverOwner() && getActiveHoverOwner() !== target) invokeActiveHoverReset();
      hovering = true;
      setActiveHover(target, reset);
      if (onEnter) onEnter();
      showTooltip(e, tokens, buildTip);
    });
    target.addEventListener('pointermove', function (e) {
      if (hovering) positionTooltip(e.clientX, e.clientY);
    });
    target.addEventListener('pointerleave', reset);
    bindSvgRootLeave(svg);
  }

  function makeClickable(target, onActivate, ariaLabel, pressed, focusable) {
    target.style.cursor = 'pointer';
    if (focusable !== false) {
      target.setAttribute('role', 'button');
      target.setAttribute('tabindex', '0');
      if (ariaLabel) target.setAttribute('aria-label', ariaLabel);
      target.setAttribute('aria-pressed', pressed ? 'true' : 'false');
    }
    target.addEventListener('click', function (e) { onActivate(e); });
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

  function createSvgRectTracker(svg) {
    var state = { rect: null, epoch: -1, stable: false, lastReadTs: 0 };
    return {
      prime: function () {
        state.rect = svg.getBoundingClientRect();
        state.epoch = getRectEpoch();
        state.stable = false;
        state.lastReadTs = nowMs();
      },
      clear: function () {
        state.rect = null;
        state.epoch = -1;
        state.stable = false;
      },
      ensure: function () {
        var curEpoch = getRectEpoch();
        if (!state.rect || state.epoch !== curEpoch) {
          this.prime();
          return state.rect;
        }
        if (!state.stable && nowMs() - state.lastReadTs >= 16) {
          var fresh = svg.getBoundingClientRect();
          state.lastReadTs = nowMs();
          if (rectsEqual(state.rect, fresh)) state.stable = true;
          else state.rect = fresh;
        }
        return state.rect;
      }
    };
  }

  function projectPointerToSvg(e, rect, vbW, vbH) {
    if (!rect || rect.width <= 0 || rect.height <= 0) return null;
    var scale = Math.min(rect.width / vbW, rect.height / vbH);
    if (!(scale > 0)) return null;
    return {
      x: (e.clientX - rect.left - (rect.width - vbW * scale) / 2) / scale,
      y: (e.clientY - rect.top - (rect.height - vbH * scale) / 2) / scale
    };
  }

  function attachPlotHover(svg, vbW, vbH, getIndexAt, onActiveChange, buildTipForIndex, tokens) {
    ensureGlobalListeners();
    var tracker = createSvgRectTracker(svg);
    var activeIdx = -1;
    var cursorActive = false;

    function clearActivePlotItem() {
      if (activeIdx !== -1) {
        var prev = activeIdx;
        activeIdx = -1;
        onActiveChange(-1, prev);
      }
      if (cursorActive) { cursorActive = false; svg.style.cursor = ''; }
    }

    function reset() {
      tracker.clear();
      clearActivePlotItem();
      clearActiveHoverIfOwner(svg);
      hideTooltip();
    }

    function handleMove(e) {
      var pt = projectPointerToSvg(e, tracker.ensure(), vbW, vbH);
      if (!pt) return;
      var idx = getIndexAt(pt.x, pt.y);
      if (idx < 0) {
        if (activeIdx !== -1) hideTooltip();
        clearActivePlotItem();
        return;
      }
      if (!cursorActive) { cursorActive = true; svg.style.cursor = 'pointer'; }
      if (getActiveHoverOwner() && getActiveHoverOwner() !== svg) invokeActiveHoverReset();
      setActiveHover(svg, reset);

      if (idx !== activeIdx) {
        var oldIdx = activeIdx;
        activeIdx = idx;
        onActiveChange(idx, oldIdx);
        showTooltip(e, tokens, function (tip) { buildTipForIndex(tip, idx); });
      } else {
        positionTooltip(e.clientX, e.clientY);
      }
    }

    svg.addEventListener('pointerenter', function (e) { tracker.prime(); handleMove(e); });
    svg.addEventListener('pointermove', handleMove);
    svg.addEventListener('pointerleave', reset);
  }

  H.bindHover = bindHover;
  H.makeClickable = makeClickable;
  H.hasActiveKey = hasActiveKey;
  H.attachPlotHover = attachPlotHover;
})(typeof window !== 'undefined' ? window : globalThis);
