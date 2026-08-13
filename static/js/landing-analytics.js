(function () {
  var page = window.location.pathname || "/";
  var sessionKey = "cc_landing_session_id";
  var sentScrollDepths = {};
  var sentSections = {};
  var sentEnd = false;
  var sessionId = "";
  var sharedFooterHtml = [
    '<footer class="sc-footer" data-shared-footer="true">',
    '  <div class="sc-container">',
    '    <div class="sc-footer-grid">',
    '      <div class="sc-footer-brand">',
    '        <div class="sc-footer-logo"><img src="/static/logo.png" alt="Commitment Crawler"/></div>',
    '        <p>The real-time follow-through layer for teams that run on Slack.</p>',
    '      </div>',
    '      <div class="sc-footer-col">',
    '        <h4>Product</h4>',
    '        <a href="/#how-it-works">How it works</a>',
    '        <a href="/#features">Features</a>',
    '        <a href="/#pricing">Pricing</a>',
    '        <a href="/#faq">FAQ</a>',
    '        <a href="/auth?mode=signup">Get started</a>',
    '      </div>',
    '      <div class="sc-footer-col">',
    '        <h4>Use cases</h4>',
    '        <a href="/agency-accountability-slack">Agencies</a>',
    '        <a href="/client-deliverables-tracking">Client deliverables</a>',
    '        <a href="/sales-follow-up-tracking">Sales follow-up</a>',
    '        <a href="/meeting-follow-up-accountability">Meeting follow-up</a>',
    '      </div>',
    '      <div class="sc-footer-col">',
    '        <h4>Compare</h4>',
    '        <a href="/slack-ai-vs-commitment-crawler">Slack AI comparison</a>',
    '        <a href="/slack-lists-vs-commitment-crawler">Slack Lists comparison</a>',
    '        <a href="/vs-slack-reminders">Slack reminders comparison</a>',
    '        <a href="/chat-platforms-comparison">Slack vs other chat platforms</a>',
    '        <a href="/slack-task-management">Slack task management</a>',
    '      </div>',
    '      <div class="sc-footer-col">',
    '        <h4>Company</h4>',
    '        <a href="/about">About</a>',
    '        <a href="/blog">Blog</a>',
    '        <a href="/changelog">Changelog</a>',
    '        <a href="/support">Support</a>',
    '      </div>',
    '      <div class="sc-footer-col">',
    '        <h4>Legal</h4>',
    '        <a href="/security">Security</a>',
    '        <a href="/privacy">Privacy Policy</a>',
    '        <a href="/terms">Terms of Service</a>',
    '        <a href="/refund">Refund Policy</a>',
    '      </div>',
    '    </div>',
    '    <div class="sc-footer-bottom">',
    '      <span>&copy; 2026 Commitment Crawler AI. All rights reserved.</span>',
    '      <span>Built for teams that keep their word.</span>',
    '    </div>',
    '  </div>',
    '</footer>'
  ].join("");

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

  function normalizeFooter() {
    var footer = document.querySelector("footer");
    if (!footer || footer.classList.contains("sc-footer")) {
      return;
    }

    footer.outerHTML = sharedFooterHtml;
  }

  document.addEventListener("click", function (event) {
    var target = event.target.closest("[data-cta-name]");
    if (target) {
      sendEvent("cta_click", target.getAttribute("data-cta-name"));
    }
  });

  normalizeFooter();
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
