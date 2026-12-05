// Registered first so buttons keep working even if later code throws
// (function declarations below are hoisted). See actions.js.
window.CC_ACTIONS = window.CC_ACTIONS || {};
Object.assign(window.CC_ACTIONS, { openSlack: function(el, e){ if (e) e.preventDefault(); openSlack(); } });

function openSlack(){
  window.location.href='slack://open';
  setTimeout(function(){window.location.href='https://app.slack.com'},1500);
}
window.addEventListener('load',function(){
  setTimeout(function(){window.location.href='slack://open'},800);
});
