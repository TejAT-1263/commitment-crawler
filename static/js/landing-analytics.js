(function () {
  var page = window.location.pathname || "/";
  var sessionKey = "cc_landing_session_id";
  var sentScrollDepths = {};
  var sentSections = {};
  var sentEnd = false;
  var sessionId = "";

  try {
    sessionId = sessionStorage.getItem(sessionKey) || "";
    if (!sessionId) {
      sessionId = (crypto.randomUUID && crypto.randomUUID()) || (
        Date.now().toString(36) + Math.random().toString(36).slice(2, 10)
      );
      sessionStorage.setItem(sessionKey, sessionId);
    }
  } catch (err) {
    sessionId = Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  }

  var start = Date.now();

  function sendEvent(eventType, eventValue) {
    try {
      fetch("/analytics/event", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        keepalive: true,
        body: JSON.stringify({
          session_id: sessionId,
          event_type: eventType,
          event_value: String(eventValue || ""),
          page: page
        })
      });
    } catch (err) {
      // Best-effort analytics only.
    }
  }

  function trackScrollDepth() {
    var scrollable = Math.max(
      document.documentElement.scrollHeight - window.innerHeight,
      1
    );
    var pct = Math.min(100, Math.round((window.scrollY / scrollable) * 100));
    [25, 50, 75, 100].forEach(function (milestone) {
      if (pct >= milestone && !sentScrollDepths[milestone]) {
        sentScrollDepths[milestone] = true;
        sendEvent("scroll_depth", milestone);
      }
    });
  }

  function markSectionView(name) {
    if (!name || sentSections[name]) {
      return;
    }
    sentSections[name] = true;
    sendEvent("section_view", name);
  }

  document.addEventListener("click", function (event) {
    var target = event.target.closest("[data-cta-name]");
    if (target) {
      sendEvent("cta_click", target.getAttribute("data-cta-name"));
    }
  });

  window.addEventListener("scroll", trackScrollDepth, { passive: true });
  trackScrollDepth();

  if ("IntersectionObserver" in window) {
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          markSectionView(entry.target.getAttribute("data-section-name"));
        }
      });
    }, { threshold: 0.45 });

    document.querySelectorAll("[data-section-name]").forEach(function (node) {
      observer.observe(node);
    });
  }

  function sendSessionEnd() {
    if (sentEnd) {
      return;
    }
    sentEnd = true;
    var seconds = Math.max(1, Math.round((Date.now() - start) / 1000));
    sendEvent("session_end", seconds);
  }

  window.addEventListener("pagehide", sendSessionEnd);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") {
      sendSessionEnd();
    }
  });
})();
