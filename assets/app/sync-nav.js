/* Antigravity Token Dashboard - Overlay Scroll Lock & Floating Bottom Navigation Dock */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function syncOverlayScrollLock() {
    var shouldLock = Boolean(state.drawer || state.syncGuideOpen || state.pricingModalOpen);
    if (shouldLock === state.overlayLocked) return;
    state.overlayLocked = shouldLock;
    var docEl = document.documentElement;
    var body = document.body;
    if (shouldLock) {
      cancelSmoothScroll();
      var scrollbarW = Math.max(0, window.innerWidth - docEl.clientWidth);
      if (scrollbarW > 0) body.style.paddingRight = scrollbarW + 'px';
      docEl.classList.add('is-overlay-open');
      body.classList.add('is-overlay-open');
      return;
    }
    docEl.classList.remove('is-overlay-open');
    body.classList.remove('is-overlay-open');
    body.style.paddingRight = '';
  }

  function updateQuickNavIndicator(instant, preMeasured) {
    if (!dom.quickNavIndicator || !dom.quickNavDock || dom.quickNavDock.hidden) return;
    var x = 0;
    var w = 0;
    if (preMeasured && preMeasured.w > 0) {
      x = preMeasured.x;
      w = preMeasured.w;
    } else {
      var activeBtn = dom.quickNavDock.querySelector('.qnav-btn[data-nav-target="' + state.qnavActiveId + '"]')
        || dom.quickNavDock.querySelector('.qnav-btn.is-active');
      if (!activeBtn) return;
      x = activeBtn.offsetLeft;
      w = activeBtn.offsetWidth;
    }
    if (!(w > 0)) return;
    var ind = dom.quickNavIndicator;
    ind.classList.toggle('is-instant', Boolean(instant));
    ind.style.height = '';
    ind.style.width = w + 'px';
    ind.style.transform = 'translate3d(' + x + 'px, 0, 0)';
    ind.style.opacity = '1';
    if (instant) {
      requestAnimationFrame(function () {
        if (dom.quickNavIndicator) dom.quickNavIndicator.classList.remove('is-instant');
      });
    }
  }

  function cancelSmoothScroll() {
    if (state.qnavAnimRafId) {
      cancelAnimationFrame(state.qnavAnimRafId);
      state.qnavAnimRafId = 0;
    }
  }

  function smoothScrollToY(targetY) {
    cancelSmoothScroll();
    var docEl = document.documentElement;
    var maxY = Math.max(0, docEl.scrollHeight - window.innerHeight);
    var clamped = Math.max(0, Math.min(maxY, Math.round(targetY)));
    var startY = window.scrollY || window.pageYOffset || 0;
    var dist = clamped - startY;

    if (Math.abs(dist) < 2) {
      state.qnavLockUntil = Date.now() + 60;
      window.scrollTo({ top: clamped, left: 0, behavior: 'auto' });
      return;
    }

    var duration = Math.round(Math.min(980, Math.max(620, 480 + Math.abs(dist) * 0.25)));
    state.qnavLockUntil = Date.now() + duration + 140;
    var startTime = null;

    function step(now) {
      var curTime = (typeof now === 'number' && isFinite(now))
        ? now
        : ((typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now());
      if (startTime === null) startTime = curTime;
      var t = Math.min(1, Math.max(0, curTime - startTime) / duration);
      var eased = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
      window.scrollTo({ top: Math.round(startY + dist * eased), left: 0, behavior: 'auto' });
      if (t < 1) {
        state.qnavAnimRafId = requestAnimationFrame(step);
      } else {
        state.qnavAnimRafId = 0;
        state.qnavLockUntil = Date.now() + 80;
      }
    }

    state.qnavAnimRafId = requestAnimationFrame(step);
  }

  function syncQuickNavVisibility() {
    syncOverlayScrollLock();
    if (!dom.quickNavDock) return;
    var hasData = Boolean(state.raw);
    var obscured = Boolean(state.drawer || state.syncGuideOpen || state.pricingModalOpen);
    dom.quickNavDock.hidden = !hasData;
    dom.quickNavDock.classList.toggle('is-obscured', obscured);
    dom.quickNavDock.setAttribute('aria-hidden', (!hasData || obscured) ? 'true' : 'false');
    if (obscured) {
      dom.quickNavDock.setAttribute('inert', '');
      return;
    }
    dom.quickNavDock.removeAttribute('inert');
    if (hasData) {
      requestAnimationFrame(function () { updateQuickNavIndicator(true); });
    }
  }

  function setActiveQuickNav(targetId, instant) {
    if (!dom.quickNavButtons || !dom.quickNavButtons.length) return;
    if (state.qnavActiveId === targetId && !instant) return;
    state.qnavActiveId = targetId;
    // 先集中读取目标按钮几何尺寸再写入 DOM 属性，消除写后立即读导致的强制同步回流
    var targetBtn = null;
    for (var k = 0; k < dom.quickNavButtons.length; k++) {
      if (dom.quickNavButtons[k].getAttribute('data-nav-target') === targetId) {
        targetBtn = dom.quickNavButtons[k];
        break;
      }
    }
    var preMeasured = (targetBtn && dom.quickNavDock && !dom.quickNavDock.hidden)
      ? { x: targetBtn.offsetLeft, w: targetBtn.offsetWidth }
      : null;
    for (var i = 0; i < dom.quickNavButtons.length; i++) {
      var btn = dom.quickNavButtons[i];
      var on = btn === targetBtn;
      btn.classList.toggle('is-active', on);
      if (on) btn.setAttribute('aria-current', 'location');
      else btn.removeAttribute('aria-current');
    }
    updateQuickNavIndicator(Boolean(instant), preMeasured);
  }

  function updateQuickNavScrollSpy() {
    if (!state.raw || !dom.quickNavDock || dom.quickNavDock.hidden) return;
    if (state.qnavLockUntil > Date.now()) return;

    var scrollY = window.scrollY || window.pageYOffset || 0;
    var docEl = document.documentElement;
    if (scrollY > 40 && (window.innerHeight + scrollY >= docEl.scrollHeight - 24)) {
      setActiveQuickNav('tableSection');
      return;
    }
    if (scrollY <= 36) {
      setActiveQuickNav('kpiGrid');
      return;
    }

    var sections = App.QNAV_SECTIONS || [];
    var anchorY = Math.min(180, window.innerHeight * 0.28);
    var active = sections[0] || 'kpiGrid';
    for (var i = 0; i < sections.length; i++) {
      var el = document.getElementById(sections[i]);
      if (el && !el.hidden && el.getBoundingClientRect().top <= anchorY) {
        active = sections[i];
      }
    }
    setActiveQuickNav(active);
  }

  function scrollToSection(targetId) {
    if (!targetId) return;
    setActiveQuickNav(targetId);
    if (targetId === 'kpiGrid') {
      smoothScrollToY(0);
      return;
    }
    var el = document.getElementById(targetId);
    if (el) {
      var curY = window.scrollY || window.pageYOffset || 0;
      smoothScrollToY(el.getBoundingClientRect().top + curY - 16);
    }
  }

  function bindManualScrollInterrupt() {
    function abortOnManualInput() {
      if (!state.qnavAnimRafId) return;
      cancelSmoothScroll();
      state.qnavLockUntil = 0;
    }
    window.addEventListener('wheel', abortOnManualInput, { passive: true });
    window.addEventListener('touchstart', abortOnManualInput, { passive: true });
    window.addEventListener('mousedown', function (e) {
      if (!state.qnavAnimRafId) return;
      if (dom.quickNavDock && dom.quickNavDock.contains(e.target)) return;
      if (dom.kpiCardSpeed && dom.kpiCardSpeed.contains(e.target)) return;
      abortOnManualInput();
    }, { passive: true });
    window.addEventListener('keydown', function (e) {
      if (!state.qnavAnimRafId) return;
      if (e.key === 'ArrowUp' || e.key === 'ArrowDown' || e.key === 'PageUp' || e.key === 'PageDown' || e.key === 'Home' || e.key === 'End' || e.key === ' ') {
        abortOnManualInput();
      }
    });
  }

  function bindQuickNav() {
    if (!dom.quickNavDock) return;
    bindManualScrollInterrupt();

    dom.quickNavDock.addEventListener('click', function (e) {
      if (e.target.closest('#quickNavTopBtn')) {
        scrollToSection('kpiGrid');
        return;
      }
      var btn = e.target.closest('.qnav-btn[data-nav-target]');
      if (btn) scrollToSection(btn.getAttribute('data-nav-target'));
    });

    if (dom.kpiCardSpeed) {
      dom.kpiCardSpeed.addEventListener('click', function () { scrollToSection('speedSection'); });
    }

    window.addEventListener('scroll', function () {
      if (state.qnavScrollRafId) return;
      state.qnavScrollRafId = requestAnimationFrame(function () {
        state.qnavScrollRafId = 0;
        updateQuickNavScrollSpy();
      });
    }, { passive: true });
  }

  App.syncOverlayScrollLock = syncOverlayScrollLock;
  App.updateQuickNavIndicator = updateQuickNavIndicator;
  App.syncQuickNavVisibility = syncQuickNavVisibility;
  App.setActiveQuickNav = setActiveQuickNav;
  App.updateQuickNavScrollSpy = updateQuickNavScrollSpy;
  App.bindQuickNav = bindQuickNav;
})(typeof window !== 'undefined' ? window : globalThis);
