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
      if (scrollbarW > 0) {
        body.style.paddingRight = scrollbarW + 'px';
      }
      docEl.classList.add('is-overlay-open');
      body.classList.add('is-overlay-open');
    } else {
      docEl.classList.remove('is-overlay-open');
      body.classList.remove('is-overlay-open');
      body.style.paddingRight = '';
    }
  }

  function updateQuickNavIndicator(instant) {
    if (!dom.quickNavIndicator || !dom.quickNavDock || dom.quickNavDock.hidden) return;
    var activeBtn = dom.quickNavDock.querySelector('.qnav-btn[data-nav-target="' + state.qnavActiveId + '"]')
      || dom.quickNavDock.querySelector('.qnav-btn.is-active');
    if (!activeBtn) return;
    var x = activeBtn.offsetLeft;
    var w = activeBtn.offsetWidth;
    if (!(w > 0)) return;
    var ind = dom.quickNavIndicator;
    if (instant) {
      ind.classList.add('is-instant');
    } else {
      ind.classList.remove('is-instant');
    }
    ind.style.height = '';
    ind.style.width = w + 'px';
    ind.style.transform = 'translate3d(' + x + 'px, 0, 0)';
    ind.style.opacity = '1';
    if (instant) {
      // 强制下一帧移除 instant 类，确保后续切换恢复丝滑过渡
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

    // 主动点击底部导览条时始终执行轻柔缓慢滚动（620–980ms，不因 Windows 系统动画开关而瞬间跳变）
    var duration = Math.round(Math.min(980, Math.max(620, 480 + Math.abs(dist) * 0.25)));
    state.qnavLockUntil = Date.now() + duration + 140;
    var startTime = null;

    function step(now) {
      var curTime = (typeof now === 'number' && isFinite(now))
        ? now
        : ((typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now());
      if (startTime === null) startTime = curTime;
      var elapsed = Math.max(0, curTime - startTime);
      var t = Math.min(1, elapsed / duration);
      // easeInOutCubic：轻柔起步、平稳滑行、缓慢落停
      var eased = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
      var nextY = Math.round(startY + dist * eased);
      window.scrollTo({ top: nextY, left: 0, behavior: 'auto' });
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
    } else {
      dom.quickNavDock.removeAttribute('inert');
      if (hasData) {
        requestAnimationFrame(function () {
          updateQuickNavIndicator(true);
        });
      }
    }
  }

  function setActiveQuickNav(targetId, instant) {
    if (!dom.quickNavButtons || !dom.quickNavButtons.length) return;
    // 早退：滚动帧未跨区时不重复写入按钮属性与读取 offsetLeft/offsetWidth，消除高频强制同步回流
    if (state.qnavActiveId === targetId && !instant) return;
    state.qnavActiveId = targetId;
    for (var i = 0; i < dom.quickNavButtons.length; i++) {
      var btn = dom.quickNavButtons[i];
      var on = btn.getAttribute('data-nav-target') === targetId;
      btn.classList.toggle('is-active', on);
      if (on) {
        btn.setAttribute('aria-current', 'location');
      } else {
        btn.removeAttribute('aria-current');
      }
    }
    updateQuickNavIndicator(Boolean(instant));
  }

  function updateQuickNavScrollSpy() {
    if (!state.raw || !dom.quickNavDock || dom.quickNavDock.hidden) return;
    if (state.qnavLockUntil > Date.now()) return;

    var scrollY = window.scrollY || window.pageYOffset || 0;
    var docEl = document.documentElement;
    var atBottom = scrollY > 40 && (window.innerHeight + scrollY >= docEl.scrollHeight - 24);
    if (atBottom) {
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
      if (!el || el.hidden) continue;
      if (el.getBoundingClientRect().top <= anchorY) {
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
      var rect = el.getBoundingClientRect();
      var curY = window.scrollY || window.pageYOffset || 0;
      smoothScrollToY(rect.top + curY - 16);
    }
  }

  function bindQuickNav() {
    if (!dom.quickNavDock) return;

    // 用户手动滚轮 / 触控 / 拖拽滚动条 / 翻页键时立即中断程序滚动，绝不和用户抢控制权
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

    dom.quickNavDock.addEventListener('click', function (e) {
      var topBtn = e.target.closest('#quickNavTopBtn');
      if (topBtn) {
        scrollToSection('kpiGrid');
        return;
      }
      var btn = e.target.closest('.qnav-btn[data-nav-target]');
      if (!btn) return;
      scrollToSection(btn.getAttribute('data-nav-target'));
    });

    if (dom.kpiCardSpeed) {
      dom.kpiCardSpeed.addEventListener('click', function () {
        scrollToSection('speedSection');
      });
      dom.kpiCardSpeed.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          scrollToSection('speedSection');
        }
      });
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
  App.cancelSmoothScroll = cancelSmoothScroll;
  App.smoothScrollToY = smoothScrollToY;
  App.scrollToSection = scrollToSection;
  App.syncQuickNavVisibility = syncQuickNavVisibility;
  App.setActiveQuickNav = setActiveQuickNav;
  App.updateQuickNavScrollSpy = updateQuickNavScrollSpy;
  App.bindQuickNav = bindQuickNav;
})(typeof window !== 'undefined' ? window : globalThis);
