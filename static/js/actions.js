/*
 * actions.js — CSP-safe replacement for inline event handlers.
 *
 * The Content-Security-Policy does not allow inline JavaScript (onclick="…",
 * <script>…</script>), which blocks injected scripts. Instead, elements name
 * an action in a data attribute and pages register those actions:
 *
 *   <button data-click="signOut">Sign out</button>
 *   window.CC_ACTIONS.signOut = function (el, event) { … };
 *
 * Supported attributes: data-click, data-input, data-change, data-error.
 * Only registered actions can run — arbitrary code in attributes never executes.
 */
(function () {
  'use strict';
  var actions = (window.CC_ACTIONS = window.CC_ACTIONS || {});

  function dispatch(attr, event) {
    var start = event.target;
    if (!start || !start.closest) return;
    var el = start.closest('[' + attr + ']');
    if (!el) return;
    var fn = actions[el.getAttribute(attr)];
    if (typeof fn === 'function') fn(el, event);
  }

  ['click', 'input', 'change'].forEach(function (type) {
    document.addEventListener(type, function (e) { dispatch('data-' + type, e); });
  });

  // "error" (e.g. a broken <img>) does not bubble, so listen in the capture phase.
  document.addEventListener('error', function (e) {
    var el = e.target;
    if (!el || !el.getAttribute) return;
    var fn = actions[el.getAttribute('data-error')];
    if (typeof fn === 'function') fn(el, e);
  }, true);
})();
