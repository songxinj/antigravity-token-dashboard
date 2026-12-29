/* Antigravity Token Dashboard - Clipboard Helpers */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  function copyText(text, btn) {
    if (!text) return;
    function onCopied() {
      if (btn) {
        btn.textContent = '已复制 ✓';
        if (state.copyTimer) clearTimeout(state.copyTimer);
        state.copyTimer = setTimeout(function () { btn.textContent = '复制 ID'; }, 1800);
      }
      App.showToast('会话 ID 已复制到剪贴板');
    }
    function fallbackCopy() {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand('copy') === true; } catch (e) { ok = false; }
      document.body.removeChild(ta);
      if (ok) onCopied();
      else App.showToast('复制失败，请手动选择复制', true);
    }
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(text).then(onCopied, fallbackCopy);
    } else {
      fallbackCopy();
    }
  }

  App.copyText = copyText;
})(typeof window !== 'undefined' ? window : globalThis);
