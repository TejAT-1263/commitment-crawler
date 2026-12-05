// Registered first so buttons keep working even if later code throws
// (function declarations below are hoisted). See actions.js.
window.CC_ACTIONS = window.CC_ACTIONS || {};
Object.assign(window.CC_ACTIONS, {
  switchTab:     function(el){ switchTab(el.dataset.tab); },
  togglePwd:     function(el){ togglePwd(el.dataset.target, el); },
  showForgot:    function(el, e){ e.preventDefault(); showForgot(); },
  doSignIn:      function(){ doSignIn(); },
  doSignUp:      function(){ doSignUp(); },
  doForgot:      function(){ doForgot(); },
  strengthCheck: function(el){ strengthCheck(el.value); },
  upperCase:     function(el){ el.value = el.value.toUpperCase(); },
});

// ── URL params ────────────────────────────────────────────────────────────────
const P = new URLSearchParams(location.search);
const PLAN = P.get('plan') || '';
const MODE = P.get('mode') || 'signin';
const PROMO = (P.get('promo') || '').trim().toUpperCase();

// ── Plan banner ───────────────────────────────────────────────────────────────
const PLAN_INFO = {
  sandbox:      {title:'Sandbox - Free',           desc:'1 user · 10 commitments/month · No credit card'},
  professional: {title:'Professional - $9/mo flat', desc:'1 user · Calendar blocking · Unlimited commitments'},
  workspace:    {title:'Workspace - $7/user/mo',     desc:'2–20 users · All features included'},
  growth:       {title:'Growth - $5/user/mo',      desc:'20–100 users · All features + priority support'},
};
if(PLAN && PLAN_INFO[PLAN]){
  const b=document.getElementById('plan-banner');
  b.classList.add('visible');
  document.getElementById('plan-title').textContent = PLAN_INFO[PLAN].title;
  document.getElementById('plan-desc').textContent  = PLAN_INFO[PLAN].desc;
}
if(PROMO){
  const promoInput=document.getElementById('su-promo-code');
  if(promoInput) promoInput.value = PROMO;
}
if(MODE==='signup') switchTab('signup');

// ── Session ───────────────────────────────────────────────────────────────────
// The session is an HttpOnly cookie set by the server; JavaScript never sees it.
// Already signed in (cookie, or a legacy localStorage token the dashboard will
// migrate)? Go straight to the dashboard.
(function(){
  const dest = '/app' + (PLAN ? '?plan='+encodeURIComponent(PLAN) : '');
  let legacy = null;
  try{ legacy = localStorage.getItem('cc_token'); }catch(_){}
  if(legacy){ window.location.href = dest; return; }
  fetch('/api/me').then(r => { if(r.ok) window.location.href = dest; }).catch(()=>{});
})();

// ── Ripple ────────────────────────────────────────────────────────────────────
document.addEventListener('click',e=>{
  const btn=e.target.closest('.auth-btn'); if(!btn) return;
  const rc=btn.getBoundingClientRect();
  const rip=document.createElement('span'); rip.className='ripple';
  const sz=Math.max(rc.width,rc.height);
  rip.style.cssText=`width:${sz}px;height:${sz}px;left:${e.clientX-rc.left-sz/2}px;top:${e.clientY-rc.top-sz/2}px`;
  btn.appendChild(rip); setTimeout(()=>rip.remove(),700);
});

// ── UI helpers ────────────────────────────────────────────────────────────────
function switchTab(t){
  ['signin','signup'].forEach(x=>{
    document.getElementById('tab-'+x).classList.toggle('active',x===t);
    document.getElementById('form-'+x).style.display=x===t?'block':'none';
  });
  document.getElementById('form-forgot').style.display='none';
  clearMsg();
}

function showForgot(){
  ['signin','signup'].forEach(x=>document.getElementById('form-'+x).style.display='none');
  document.getElementById('form-forgot').style.display='block';
  clearMsg();
}

function showMsg(txt,type='error'){
  const el=document.getElementById('auth-msg');
  el.textContent=txt;   // never innerHTML: messages can contain server/user text
  el.className='auth-msg '+type;
}
function clearMsg(){
  const el=document.getElementById('auth-msg');
  el.textContent=''; el.className='auth-msg';
}

function setLoading(id,loading,original){
  const btn=document.getElementById(id);
  btn.disabled=loading;
  btn.textContent=loading?'Please wait…':original;
}

function togglePwd(id,btn){
  const inp=document.getElementById(id);
  const show=inp.type==='text';
  inp.type=show?'password':'text';
  btn.querySelector('svg').innerHTML=show
    ?'<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>'
    :'<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/>';
}

function strengthCheck(pwd){
  const fill=document.getElementById('pwd-fill');
  if(!fill) return;
  let s=0;
  if(pwd.length>=8)s++; if(pwd.length>=12)s++;
  if(/[A-Z]/.test(pwd))s++; if(/[0-9]/.test(pwd))s++; if(/[^A-Za-z0-9]/.test(pwd))s++;
  fill.style.width=[0,22,40,60,80,100][Math.min(s,5)]+'%';
  fill.style.background=s<=1?'#ef4444':s<=2?'#f59e0b':s<=3?'#eab308':'#10b981';
}

function shakeInput(id){
  const el=document.getElementById(id);
  el.classList.add('error-field');
  el.addEventListener('animationend',()=>el.classList.remove('error-field'),{once:true});
}

// ── Auth actions ──────────────────────────────────────────────────────────────
const EMAIL_RE=/^[^\s@]+@[^\s@]+\.[^\s@]+$/;

async function doSignIn(){
  const email=(document.getElementById('si-email').value||'').trim().toLowerCase();
  const password=document.getElementById('si-password').value;
  if(!EMAIL_RE.test(email)){showMsg('Please enter a valid email.');shakeInput('si-email');return;}
  if(!password){showMsg('Password is required.');shakeInput('si-password');return;}
  setLoading('si-btn',true,'Sign in →'); clearMsg();
  try{
    const res=await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,password})});
    const data=await res.json();
    if(!res.ok){showMsg(data.error||'Incorrect email or password.');setLoading('si-btn',false,'Sign in →');return;}
    showMsg('Welcome back! Redirecting…','success');
    setTimeout(()=>window.location.href='/app'+(PLAN?'?plan='+encodeURIComponent(PLAN):''),600);
  }catch{showMsg('Network error - please try again.');setLoading('si-btn',false,'Sign in →');}
}

async function doSignUp(){
  const name=(document.getElementById('su-name').value||'').trim();
  const email=(document.getElementById('su-email').value||'').trim().toLowerCase();
  const password=document.getElementById('su-password').value;
  const promoCode=(document.getElementById('su-promo-code').value||'').trim().toUpperCase();
  if(!name){showMsg('Please enter your name.');shakeInput('su-name');return;}
  if(!EMAIL_RE.test(email)){showMsg('Please enter a valid email.');shakeInput('su-email');return;}
  if(password.length<8){showMsg('Password must be at least 8 characters.');shakeInput('su-password');return;}
  setLoading('su-btn',true,'Create account →'); clearMsg();
  try{
    const res=await fetch('/api/auth/signup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({full_name:name,email,password,promo_code:promoCode})});
    const data=await res.json();
    if(!res.ok){showMsg(data.error||'Something went wrong.');setLoading('su-btn',false,'Create account →');return;}
    showMsg('Account created! Check your inbox to confirm your email. Opening your dashboard…','success');
    setTimeout(()=>window.location.href='/app'+(PLAN?'?plan='+encodeURIComponent(PLAN):''),1400);
  }catch{showMsg('Network error - please try again.');setLoading('su-btn',false,'Create account →');}
}

async function doForgot(){
  const email=(document.getElementById('fp-email').value||'').trim().toLowerCase();
  if(!EMAIL_RE.test(email)){showMsg('Please enter a valid email.');shakeInput('fp-email');return;}
  try{
    const res  = await fetch('/api/auth/forgot-password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email})});
    const data = await res.json();
    if(!res.ok){
      showMsg(data.message || 'Something went wrong. Please try again.');
      return;
    }
  }catch{}
  showMsg('If an account exists for that email, a reset link is on its way. Check your inbox (and spam folder).','success');
}

// Enter key support
document.addEventListener('keydown',e=>{
  if(e.key!=='Enter') return;
  const active=document.querySelector('.auth-tab.active');
  if(!active) return;
  if(active.id==='tab-signin') doSignIn();
  else if(active.id==='tab-signup') doSignUp();
});

