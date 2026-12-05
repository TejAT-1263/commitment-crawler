// Registered first so buttons keep working even if later code throws
// (function declarations below are hoisted). See actions.js.
window.CC_ACTIONS = window.CC_ACTIONS || {};
Object.assign(window.CC_ACTIONS, {
  toggleFaq: function(el){ toggleFaq(el); },
  photoFallback: function(el){
    el.style.display = 'none';
    if (el.nextElementSibling) el.nextElementSibling.style.display = 'flex';
  },
});

/* ── MOBILE NAV ── */
(function(){
  var b=document.getElementById('burger'),m=document.getElementById('navMobile');
  if(!b||!m) return;
  b.addEventListener('click',function(){m.classList.toggle('open')});
  m.addEventListener('click',function(e){if(e.target.tagName==='A')m.classList.remove('open')});
})();

/* ── COUNTERS ── */
function runCounter(el){
  var target=parseFloat(el.dataset.target);
  var suffix=el.dataset.suffix||'';
  var prefix=el.dataset.prefix||'';
  var n=0, step=target/60;
  var t=setInterval(function(){
    n=Math.min(n+step,target);
    el.textContent=prefix+(Number.isInteger(target)?Math.round(n):n.toFixed(1))+suffix;
    if(n>=target)clearInterval(t);
  },16);
}

/* ── SCROLL-IN + COUNTERS ── */
var io=new IntersectionObserver(function(entries){
  entries.forEach(function(e){
    if(!e.isIntersecting) return;
    var el=e.target;
    el.classList.add('in');
    el.querySelectorAll('[data-target]').forEach(function(n){
      if(!n.dataset.done){n.dataset.done='1';runCounter(n);}
    });
    if(el.dataset.target && !el.dataset.done){el.dataset.done='1';runCounter(el);}
    io.unobserve(el);
  });
},{threshold:.2});
document.querySelectorAll('.sc-anim,[data-target]').forEach(function(el){io.observe(el)});

/* ── NARRATIVE REVEAL ── */
(function(){
  var lines=document.querySelectorAll('#reveal p');
  if(!lines.length) return;
  var ro=new IntersectionObserver(function(es){
    es.forEach(function(e){
      if(e.isIntersecting){e.target.classList.add('lit');}
      else if(e.boundingClientRect.top>0){e.target.classList.remove('lit');}
    });
  },{threshold:.9,rootMargin:'-10% 0px -25% 0px'});
  lines.forEach(function(l){ro.observe(l)});
})();

/* ── STEPPER ──
   The section pins in place (position:sticky) and the scroll distance
   inside it advances the steps. Once step 04 is reached the section
   unpins and the page carries on normally. */
(function(){
  var section=document.getElementById('how-it-works');
  var sticky=document.getElementById('hiwSticky');
  var steps=document.querySelectorAll('#steps .sc-step');
  var fill=document.getElementById('stepsFill');
  var cap=document.getElementById('stepsCaption');
  if(!section||!sticky||!steps.length||!fill||!cap) return;

  var current=-1, ticking=false;

  function pinned(){
    return window.getComputedStyle(sticky).position==='sticky';
  }

  function apply(idx,p){
    fill.style.width=(p*100)+'%';
    if(idx===current) return;
    current=idx;
    steps.forEach(function(s,k){s.classList.toggle('on',k<=idx)});
    cap.innerHTML=steps[idx].dataset.cap||'';
  }

  function render(){
    ticking=false;

    /* Mobile / reduced layouts: everything is shown at once. */
    if(!pinned()){ apply(steps.length-1,1); return; }

    var topOffset=parseFloat(window.getComputedStyle(sticky).top)||0;
    var travel=section.offsetHeight-sticky.offsetHeight;
    if(travel<=0){ apply(0,0); return; }

    var p=(topOffset-section.getBoundingClientRect().top)/travel;
    p=Math.max(0,Math.min(1,p));

    /* Hold the final step for the last slice so it doesn't flash past. */
    var idx=Math.min(steps.length-1,Math.floor(p*steps.length));
    apply(idx,p);
  }

  function onScroll(){
    if(ticking) return;
    ticking=true;
    window.requestAnimationFrame(render);
  }

  window.addEventListener('scroll',onScroll,{passive:true});
  window.addEventListener('resize',onScroll,{passive:true});
  render();
})();

/* ── TABS ── */
(function(){
  var root=document.getElementById('tabs');
  if(!root) return;
  root.querySelectorAll('.sc-tab').forEach(function(btn){
    btn.addEventListener('click',function(){
      root.querySelectorAll('.sc-tab').forEach(function(b){b.classList.remove('on')});
      root.querySelectorAll('.sc-tabpanel').forEach(function(p){p.classList.remove('on')});
      btn.classList.add('on');
      var p=document.getElementById(btn.dataset.tab);
      if(p)p.classList.add('on');
    });
  });
})();

/* ── FAQ ── */
function toggleFaq(btn){
  var item=btn.closest('.sc-faq-item'),wasOpen=item.classList.contains('open');
  document.querySelectorAll('.sc-faq-item').forEach(function(i){i.classList.remove('open')});
  if(!wasOpen) item.classList.add('open');
}

/* ── STICKY TOAST ── */
(function(){
  var t=document.getElementById('toast'),x=document.getElementById('toastX');
  if(!t) return;
  var dismissed=false;
  try{dismissed=sessionStorage.getItem('cc_toast')==='1'}catch(e){}
  if(dismissed) return;
  setTimeout(function(){t.classList.add('show')},2600);
  if(x)x.addEventListener('click',function(){
    t.classList.remove('show');
    try{sessionStorage.setItem('cc_toast','1')}catch(e){}
  });
})();

/* ── HERO MOCKUP LOOP ── */
(function(){
  var botMsg=document.getElementById('bot-msg');
  var typing=document.getElementById('m-typing');
  var card=document.getElementById('m-card');
  if(!botMsg||!typing||!card) return;
  function cycle(){
    botMsg.classList.remove('show');
    typing.classList.remove('show');
    card.classList.remove('show');
    setTimeout(function(){botMsg.classList.add('show');typing.classList.add('show');},700);
    setTimeout(function(){typing.classList.remove('show');card.classList.add('show');},1900);
  }
  cycle();
  setInterval(cycle,7500);
})();

/* ── ENGAGEMENT ANALYTICS TRACKER ── */
(function() {
  function getSessionId() {
    try {
      let sid = sessionStorage.getItem('cc_sid');
      if (!sid) {
        sid = 'cc-' + Math.random().toString(36).slice(2, 10) + '-' + Date.now().toString(36);
        sessionStorage.setItem('cc_sid', sid);
      }
      return sid;
    } catch(e) {
      return 'cc-' + Math.random().toString(36).slice(2, 10);
    }
  }

  const SESSION_ID = getSessionId();
  const PAGE_START = Date.now();
  let maxScrollPct = 0;
  const firedScrollMilestones = new Set();
  const firedSections = new Set();

  function sendEvent(eventType, eventValue) {
    try {
      fetch('/analytics/event', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: SESSION_ID,
          event_type: eventType,
          event_value: String(eventValue),
          page: window.location.pathname,
        }),
        keepalive: true,
      }).catch(function(){});
    } catch(e) {}
  }

  function onScroll() {
    var scrolled = window.scrollY + window.innerHeight;
    var total = document.documentElement.scrollHeight;
    var pct = Math.min(100, Math.round((scrolled / total) * 100));
    if (pct > maxScrollPct) maxScrollPct = pct;
    [25, 50, 75, 100].forEach(function(milestone) {
      if (pct >= milestone && !firedScrollMilestones.has(milestone)) {
        firedScrollMilestones.add(milestone);
        sendEvent('scroll_depth', milestone);
      }
    });
  }
  window.addEventListener('scroll', onScroll, { passive: true });

  document.addEventListener('click', function(e) {
    var el = e.target.closest('[data-cta-name]');
    if (el) {
      sendEvent('cta_click', el.getAttribute('data-cta-name'));
    }
  }, true);

  // Section visibility tracking - ids match the anchors used on the page
  var sectionMap = {
    'features': 'features',
    'how-it-works': 'how_it_works',
    'pricing': 'pricing',
    'faq': 'faq',
  };
  var sectionObserver = new IntersectionObserver(function(entries) {
    entries.forEach(function(entry) {
      if (entry.isIntersecting) {
        var name = sectionMap[entry.target.id] || entry.target.id;
        if (name && !firedSections.has(name)) {
          firedSections.add(name);
          sendEvent('section_view', name);
        }
      }
    });
  }, { threshold: 0.15 });
  Object.keys(sectionMap).forEach(function(id) {
    var el = document.getElementById(id);
    if (el) sectionObserver.observe(el);
  });

  function onUnload() {
    var secs = Math.round((Date.now() - PAGE_START) / 1000);
    sendEvent('session_end', secs);
  }
  window.addEventListener('beforeunload', onUnload);
  window.addEventListener('pagehide', onUnload);
})();


// If the founder photo already failed before this script loaded, apply the fallback now.
(function(){
  var img = document.querySelector('img[data-error="photoFallback"]');
  if (img && img.complete && img.naturalWidth === 0) window.CC_ACTIONS.photoFallback(img);
})();
