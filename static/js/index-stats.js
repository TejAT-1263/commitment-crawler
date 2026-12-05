// Live stats counter
(function() {
  function animateCount(el, target) {
    if (!el || target === 0) { if (el) el.textContent = '0'; return; }
    var start = 0;
    var duration = 1400;
    var startTime = null;
    function easeOut(t) { return 1 - Math.pow(1 - t, 3); }
    function step(ts) {
      if (!startTime) startTime = ts;
      var progress = Math.min((ts - startTime) / duration, 1);
      var val = Math.floor(easeOut(progress) * target);
      el.textContent = val.toLocaleString();
      if (progress < 1) requestAnimationFrame(step);
      else el.textContent = target.toLocaleString();
    }
    requestAnimationFrame(step);
  }

  fetch('/api/stats')
    .then(function(r) { return r.json(); })
    .then(function(data) {
      animateCount(document.getElementById('stat-commitments'), data.commitments || 0);
      animateCount(document.getElementById('stat-workspaces'), data.workspaces || 0);
    })
    .catch(function() {
      var c = document.getElementById('stat-commitments');
      var w = document.getElementById('stat-workspaces');
      if (c) c.textContent = '—';
      if (w) w.textContent = '—';
    });
})();
