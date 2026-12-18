/* Antigravity Token Dashboard - Synchronous Pre-Paint Theme Initializer */
(function () {
  'use strict';
  try {
    var saved = localStorage.getItem('agy_token_dashboard_theme');
    if (saved === 'light' || saved === 'dark') {
      document.documentElement.setAttribute('data-theme', saved);
    }
  } catch (e) {}
})();
