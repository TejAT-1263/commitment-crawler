// Registered first so buttons keep working even if later code throws
// (function declarations below are hoisted). See actions.js.
window.CC_ACTIONS = window.CC_ACTIONS || {};
Object.assign(window.CC_ACTIONS, {
  closeUpgradeModal: function(){ closeUpgradeModal(); },
  doPaddleCheckout:  function(){ doPaddleCheckout(); },
  signOut:           function(){ signOut(); },
  scrollToPlans:     function(){ scrollToPlans(); },
  submitSeatChange:  function(){ submitSeatChange(); },
  startSlackInstall: function(el, e){ startSlackInstall(el, e); },
  showUpgradeModal:  function(el){ showUpgradeModal(el.dataset.plan, el.dataset.tier); },
  sendTestEmail:     function(el){ sendTestEmail(el, el.dataset.email); },
  resendVerification: function(el){ resendVerification(el); },
});

// ── Auth ──────────────────────────────────────────────────────────────────────
// The session lives in an HttpOnly cookie (not readable from JavaScript).
// Older logins stored the token in localStorage; swap it for a cookie once.
async function migrateLegacyToken(){
  let legacy = null;
  try{ legacy = localStorage.getItem('cc_token'); }catch(_){}
  if(!legacy) return;
  try{
    await fetch('/api/auth/session', {method:'POST', headers:{'Authorization':'Bearer '+legacy}});
  }catch(_){}
  try{ localStorage.removeItem('cc_token'); }catch(_){}
}

async function signOut(){
  try{ await fetch('/api/auth/logout',{method:'POST'}); }catch(_){}
  try{ localStorage.removeItem('cc_token'); }catch(_){}
  window.location.href='/';
}

// ── Load dashboard data ───────────────────────────────────────────────────────
async function loadDashboard(){
  let data;
  try{
    await migrateLegacyToken();
    const res = await fetch('/api/me');
    if(res.status===401){ window.location.href='/auth'; return; }
    data = await res.json();
  }catch{
    document.getElementById('g-sub').textContent = 'Failed to load dashboard. Please refresh.';
    return;
  }

  const {user, org, plan} = data;
  renderVerifyBanner(user);
  window._userEmail = user.email; // used to pre-fill the upgrade modal
  document.getElementById('loading-state').style.display='none';
  document.getElementById('dashboard-content').style.display='block';

  // Greeting
  const name = user.full_name ? user.full_name.split(' ')[0] : user.email.split('@')[0];
  document.getElementById('g-name').textContent = `Welcome back, ${name} 👋`;
  document.getElementById('g-sub').textContent = org
    ? `Managing ${org.slack_team_name || 'your workspace'} · ${plan.display_name} plan`
    : 'Your dashboard is ready - connect your Slack workspace to get started.';

  // Header
  document.getElementById('h-email').textContent = user.email;
  const badge = document.getElementById('h-plan-badge');
  badge.textContent = plan.display_name;
  badge.className = 'plan-badge ' + plan.key;

  // Stats
  const monthly = org ? (org.monthly_commitments || 0) : 0;
  const monthlyLimit = org ? org.monthly_limit : null;
  const userCount = org ? (org.user_count || 0) : 0;
  const userLimit = org ? org.user_limit : null;

  document.getElementById('stat-commitments').textContent = monthly;
  document.getElementById('stat-commitment-sub').textContent = monthlyLimit
    ? `${monthlyLimit - monthly} remaining this month`
    : 'Unlimited on your plan';
  document.getElementById('stat-users').textContent = userCount;
  document.getElementById('stat-users-sub').textContent = userLimit
    ? `${userLimit - userCount} slots remaining`
    : 'Unlimited on your plan';
  document.getElementById('stat-plan-name').textContent = plan.display_name;
  document.getElementById('stat-plan-sub').textContent = plan.price_display;

  // Plan card
  document.getElementById('pc-name').textContent = plan.display_name;
  document.getElementById('pc-price').textContent = plan.price_display;
  if(plan.key === 'workspace' || plan.key === 'professional'){
    document.getElementById('plan-card').classList.add('workspace-card');
  }

  // Usage meters (sandbox only)
  if(plan.key === 'sandbox' && monthlyLimit){
    const cpct = Math.min((monthly/monthlyLimit)*100, 100);
    const cel = document.getElementById('pc-commit-usage');
    cel.style.display='block';
    document.getElementById('commit-usage-text').textContent = `${monthly} / ${monthlyLimit}`;
    const cfill = document.getElementById('commit-usage-fill');
    cfill.className = 'usage-fill ' + (cpct>=90?'over':cpct>=70?'warn':'ok');
    setTimeout(()=>cfill.style.width=cpct+'%', 100);
  }
  if(plan.key === 'sandbox' && userLimit){
    const upct = Math.min((userCount/userLimit)*100, 100);
    const uel = document.getElementById('pc-user-usage');
    uel.style.display='block';
    document.getElementById('user-usage-text').textContent = `${userCount} / ${userLimit}`;
    const ufill = document.getElementById('user-usage-fill');
    ufill.className = 'usage-fill ' + (upct>=90?'over':upct>=70?'warn':'ok');
    setTimeout(()=>ufill.style.width=upct+'%', 120);
  }

  // Feature list
  const FEATURES = [
    {key:'slack', label:'Slack detection', always:true},
    {key:'calendar_blocking', label:'Calendar blocking'},
    {key:'follow_ups', label:'Accountability follow-ups'},
    {key:'integrity_scores', label:'Weekly integrity scores'},
    {key:'admin_dashboard', label:'Admin dashboard'},
  ];
  const featHtml = FEATURES.map(f=>{
    const on = f.always || plan[f.key];
    return `<div class="plan-feat ${on?'on':'off'}">
      <div class="plan-feat-icon ${on?'on':'off'}">${on?'✓':'-'}</div>
      <span class="plan-feat-label">${f.label}</span>
    </div>`;
  }).join('');
  document.getElementById('pc-features').innerHTML = featHtml;

  // Upgrade btn - show for any plan below the top tier (growth)
  if(plan.key !== 'growth' && plan.key !== 'enterprise'){
    document.getElementById('pc-upgrade-btn').style.display='block';
  }

  // Manage seats - only for per-seat plans (user_min set) with an active subscription
  if(org && org.has_subscription && plan.user_min){
    window._seatsState = {currentUsers: userCount, userMin: plan.user_min};
    const wrap = document.getElementById('pc-seats-wrap');
    wrap.style.display = 'block';
    const paidSeats = org.paid_seats || plan.user_min;
    document.getElementById('seats-current').textContent = paidSeats;
    document.getElementById('seats-active').textContent = userCount;
    const input = document.getElementById('seats-input');
    input.value = paidSeats;
    input.min = Math.max(plan.user_min, userCount);
  }

  // Slack card
  renderSlackCard(org, user);

  // Workspace email section - only when Slack is connected
  if(org && org.slack_team_id){
    loadWorkspaceEmails();
  }

  // Upgrade section - show for any plan below the top tier (growth)
  if(plan.key !== 'growth' && plan.key !== 'enterprise'){
    renderUpgradeSection(plan.key);
  }
}

function renderSlackCard(org, user){
  const card = document.getElementById('slack-card');
  const title = document.getElementById('sc-title');
  const sub   = document.getElementById('sc-sub');
  const action= document.getElementById('sc-action');

  if(org && org.slack_team_id){
    card.className='connect-card connected';
    title.textContent = org.slack_team_name || 'Slack connected';
    sub.textContent = 'Your workspace is active. Invite the bot to any channel you want active.';
    action.innerHTML = `<div class="connected-badge"><span class="connected-dot"></span>Connected</div>
      <p style="margin-top:12px;font-size:.8rem;color:var(--text-3)">In Slack, type <code style="background:rgba(255,255,255,.06);padding:1px 5px;border-radius:3px;color:#818cf8">/invite @CommitmentCrawler</code> in any channel.</p>`;
  } else {
    card.className='connect-card disconnected';
    title.textContent = 'Connect your Slack workspace';
    sub.textContent = 'Add the bot to your Slack in 30 seconds. It starts surfacing action items immediately.';
    // The install URL (with a signed, browser-bound OAuth state) is generated
    // server-side when clicked; see /api/slack/install-url.
    action.innerHTML = `<a class="slack-btn" href="#" data-click="startSlackInstall">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M5.042 15.165a2.528 2.528 0 0 1-2.52 2.523A2.528 2.528 0 0 1 0 15.165a2.527 2.527 0 0 1 2.522-2.52h2.52v2.52zm1.271 0a2.527 2.527 0 0 1 2.521-2.52 2.527 2.527 0 0 1 2.521 2.52v6.313A2.528 2.528 0 0 1 8.834 24a2.528 2.528 0 0 1-2.521-2.522v-6.313zm2.521-10.123a2.528 2.528 0 0 1-2.521-2.52A2.528 2.528 0 0 1 8.834 0a2.528 2.528 0 0 1 2.521 2.522v2.52H8.834zm0 1.271a2.528 2.528 0 0 1 2.521 2.521 2.528 2.528 0 0 1-2.521 2.521H2.522A2.528 2.528 0 0 1 0 8.834a2.528 2.528 0 0 1 2.522-2.521h6.312zm10.122 2.521a2.528 2.528 0 0 1 2.522-2.521A2.528 2.528 0 0 1 24 8.834a2.528 2.528 0 0 1-2.522 2.521h-2.522V8.834zm-1.271 0a2.528 2.528 0 0 1-2.523 2.521 2.527 2.527 0 0 1-2.52-2.521V2.522A2.527 2.527 0 0 1 15.165 0a2.528 2.528 0 0 1 2.523 2.522v6.312zm-2.523 10.122a2.528 2.528 0 0 1 2.523 2.522A2.528 2.528 0 0 1 15.165 24a2.527 2.527 0 0 1-2.52-2.522v-2.522h2.52zm0-1.271a2.527 2.527 0 0 1-2.52-2.523 2.526 2.526 0 0 1 2.52-2.52h6.313A2.527 2.527 0 0 1 24 15.165a2.528 2.528 0 0 1-2.522 2.523h-6.313z"/></svg>
      Add to Slack - Free
    </a>`;
  }
}

function renderUpgradeSection(currentPlan){
  const section = document.getElementById('upgrade-section');
  section.style.display = 'block';
  const grid = document.getElementById('plans-grid');

  const PLANS = [
    {
      key:'professional', tier:'Professional', price:'$9', sub:'/mo flat',
      desc:'Best for one operator or account owner who wants the full follow-through loop.',
      features:['1 user - flat rate','Unlimited commitments','Slack integration','Commitment detection','Calendar blocking','Accountability follow-ups','Weekly integrity score'],
      noFeatures:['Multi-user','Admin dashboard'],
      cta:'Get started', primary:false,
    },
    {
      key:'workspace', tier:'Workspace', price:'$7', sub:'/user/mo',
      desc:'Best for small client-facing teams rolling out accountability across delivery work.',
      features:['2–20 users','Unlimited commitments','Slack integration','Commitment detection','Calendar blocking for all','Accountability follow-ups','Weekly integrity score','Weekly team digest','Admin dashboard'],
      noFeatures:['Priority email support'],
      cta:'Get started', primary:true, badge:'Most popular',
    },
    {
      key:'growth', tier:'Growth', price:'$5', sub:'/user/mo',
      desc:'Best for larger teams that already proved the workflow in a smaller pilot.',
      features:['20–100 users','Unlimited commitments','Slack integration','Commitment detection','Calendar blocking for all','Accountability follow-ups','Weekly integrity score','Weekly team digest','Admin dashboard','Priority email support'],
      noFeatures:[],
      cta:'Get started', primary:false,
    },
    {
      key:'enterprise', tier:'Enterprise', price:'Custom', sub:'',
      desc:'100+ users. Custom contract and dedicated support.',
      features:['100+ users','Everything in Growth','Custom contract','Invoice billing','Dedicated onboarding','Dedicated support'],
      noFeatures:[],
      cta:'Contact us', primary:false, isEnterprise:true,
    },
  ].filter(p=>p.key!==currentPlan);

  grid.innerHTML = PLANS.map(p=>`
    <div class="plan-option ${p.primary?'featured':''}">
      ${p.badge?`<div class="plan-option-badge">${p.badge}</div>`:''}
      <div class="po-tier">${p.tier}</div>
      <div class="po-price">${p.price}<sub>${p.sub}</sub></div>
      <div class="po-desc">${p.desc}</div>
      <ul class="po-features">
        ${p.features.map(f=>`<li>${f}</li>`).join('')}
        ${p.noFeatures.map(f=>`<li class="off">${f}</li>`).join('')}
      </ul>
      ${p.isEnterprise
        ? `<a class="po-cta" href="mailto:commitmentcrawler@gmail.com?subject=Enterprise inquiry" style="display:block;text-align:center;text-decoration:none">${p.cta} →</a>`
        : `<button class="po-cta ${p.primary?'primary':''}" data-click="showUpgradeModal" data-plan="${escHtml(p.key)}" data-tier="${escHtml(p.tier)}">${p.cta} →</button>`
      }
    </div>
  `).join('');
}

function scrollToPlans(){
  document.getElementById('upgrade-section')?.scrollIntoView({behavior:'smooth',block:'start'});
}

async function submitSeatChange(){
  const statusEl = document.getElementById('seats-status');
  const btn      = document.getElementById('seats-submit-btn');
  const input    = document.getElementById('seats-input');
  const seats    = parseInt(input.value, 10);
  const state    = window._seatsState || {};

  statusEl.style.color = 'var(--text-2)';
  statusEl.textContent = '';

  if(!Number.isFinite(seats) || seats < 1){
    statusEl.style.color = '#dc2626';
    statusEl.textContent = 'Enter a valid number of seats.';
    return;
  }
  if(state.userMin && seats < state.userMin){
    statusEl.style.color = '#dc2626';
    statusEl.textContent = `This plan requires at least ${state.userMin} seats.`;
    return;
  }
  if(state.currentUsers && seats < state.currentUsers){
    statusEl.style.color = '#dc2626';
    statusEl.textContent = `You have ${state.currentUsers} active users - can't go below that.`;
    return;
  }

  btn.disabled = true;
  btn.textContent = 'Updating…';

  try{
    const res = await fetch('/api/billing/update-seats', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({seats}),
    });
    const data = await res.json();
    if(!res.ok){
      statusEl.style.color = '#dc2626';
      statusEl.textContent = data.detail || 'Could not update seats - please try again.';
    } else {
      statusEl.style.color = 'var(--emerald)';
      statusEl.textContent = 'Update requested - Paddle will confirm shortly and your cap will refresh automatically.';
    }
  }catch(_){
    statusEl.style.color = '#dc2626';
    statusEl.textContent = 'Network error - please try again.';
  }finally{
    btn.disabled = false;
    btn.textContent = 'Update seats';
  }
}

const PLAN_FEATURES_MAP = {
  professional: ['1 user · $9/mo flat','Calendar blocking','Accountability follow-ups','Weekly integrity score'],
  workspace:    ['2–20 users · $7/user/mo','Calendar blocking for all','Accountability follow-ups','Weekly integrity score','Weekly team digest','Admin dashboard'],
  growth:       ['20–100 users · $5/user/mo','Calendar blocking for all','Accountability follow-ups','Weekly integrity score','Weekly team digest','Admin dashboard','Priority email support'],
  enterprise:   ['100+ users','Everything in Growth','Custom contract','Invoice billing','Dedicated onboarding','Dedicated support'],
};
const PLAN_PRICES = { professional:'$9 / month - 1 user', workspace:'$7 / user / month', growth:'$5 / user / month', enterprise:'Custom pricing' };

let _upgradePlanKey = null;

function showUpgradeModal(planKey, planName){
  _upgradePlanKey = planKey;
  const modal = document.getElementById('upgrade-modal');
  document.getElementById('modal-plan-tag').textContent = planName + ' plan';
  document.getElementById('modal-title').textContent = 'Upgrade to ' + planName;
  document.getElementById('modal-price').textContent = PLAN_PRICES[planKey] || '';
  const feats = (PLAN_FEATURES_MAP[planKey] || []).map(f=>`<div class="modal-feat">${f}</div>`).join('');
  document.getElementById('modal-features').innerHTML = feats;
  document.getElementById('modal-success').style.display='none';
  document.getElementById('modal-error').style.display='none';
  const btn = document.getElementById('modal-submit');
  btn.disabled=false; btn.textContent='Pay securely →';
  modal.classList.add('open');
  document.body.style.overflow='hidden';
}

function closeUpgradeModal(){
  document.getElementById('upgrade-modal').classList.remove('open');
  document.body.style.overflow='';
}

document.getElementById('upgrade-modal').addEventListener('click', e => {
  if(e.target === e.currentTarget) closeUpgradeModal();
});

let _paddleInitialized = false;

async function doPaddleCheckout(){
  if(!_upgradePlanKey) return;
  const btn   = document.getElementById('modal-submit');
  const errEl = document.getElementById('modal-error');
  btn.disabled=true; btn.textContent='Loading checkout…';
  errEl.style.display='none';

  try{
    // Fetch price_id + client_token + org context from backend
    const params = new URLSearchParams({plan: _upgradePlanKey});
    const res    = await fetch('/api/billing/checkout-url?' + params.toString());
    const data = await res.json();

    if(!res.ok){
      errEl.textContent = data.detail || data.error || 'Could not start checkout. Please try again.';
      errEl.style.display='block';
      btn.disabled=false; btn.textContent='Pay securely →';
      return;
    }

    const { price_id, client_token, environment, org_id, email, quantity, paddle_customer_id } = data;

    // Initialise Paddle.js once (idempotent)
    if(!_paddleInitialized){
      Paddle.Environment.set(environment === 'production' ? 'production' : 'sandbox');
      const paddleInitConfig = {
        token: client_token,
        eventCallback: (event) => {
          if(event.name === 'checkout.completed'){
            const successEl = document.getElementById('modal-success');
            if(successEl){
              successEl.textContent = '✓ Payment confirmed! Your plan will activate within a few seconds.';
              successEl.style.display='block';
            }
            // Webhook needs a moment to land - poll the dashboard a few times
            let attempts = 0;
            const poll = setInterval(() => {
              attempts++;
              loadDashboard();
              if(attempts >= 4) clearInterval(poll);
            }, 2500);
            setTimeout(closeUpgradeModal, 2500);
          }
        },
      };
      // Paddle Retain: pass customer ID when available so churn-prevention flows work
      if(paddle_customer_id) paddleInitConfig.retain = { customerId: paddle_customer_id };
      Paddle.Initialize(paddleInitConfig);
      _paddleInitialized = true;
    }

    // Open Paddle overlay checkout
    Paddle.Checkout.open({
      items: [{ priceId: price_id, quantity: quantity || 1 }],
      customData: { org_id: org_id, plan_key: _upgradePlanKey },
      customer:   { email: email || undefined },
      settings: {
        displayMode: 'overlay',
        theme: 'light',
        locale: 'en',
      },
    });

    btn.disabled=false; btn.textContent='Pay securely →';

  }catch(e){
    console.error('Paddle checkout error:', e);
    errEl.textContent='Network error. Please check your connection and try again.';
    errEl.style.display='block';
    btn.disabled=false; btn.textContent='Pay securely →';
  }
}

// ── Workspace email section ───────────────────────────────────────────────────
async function loadWorkspaceEmails(){
  const section = document.getElementById('emails-section');
  section.style.display = 'block';

  let data;
  try{
    const res = await fetch('/api/workspace/members');
    if(!res.ok){ document.getElementById('emails-loading').textContent='Could not load members.'; return; }
    data = await res.json();
  }catch{
    document.getElementById('emails-loading').textContent='Network error loading members.';
    return;
  }

  const {admin_email, members} = data;
  const tbody = document.getElementById('emails-tbody');
  let rows = '';

  // Admin email row
  if(admin_email){
    rows += _memberRow({
      slack_user_id: '',
      display_name: 'Workspace Admin',
      email: admin_email,
      calendar_connected: false,
      is_blocked: false,
      is_admin: true,
    });
  }

  // Tracked Slack members
  for(const m of (members || [])){
    rows += _memberRow(m);
  }

  tbody.innerHTML = rows || '<tr><td colspan="4" style="padding:20px;text-align:center;color:var(--text-3)">No members tracked yet.</td></tr>';
  document.getElementById('emails-loading').style.display='none';
  document.getElementById('emails-table').style.display='table';
}

function _memberRow(m){
  // Display names and emails come from Slack profiles that any workspace
  // member controls, so everything is escaped before it reaches innerHTML.
  const emailDisplay = m.email
    ? `<span class="email-cell">${escHtml(m.email)}</span>`
    : `<span class="email-cell empty">not available</span>`;

  const badges = [];
  if(m.is_admin) badges.push('<span class="badge-admin">Admin</span>');
  if(m.is_blocked) badges.push('<span class="badge-blocked">Blocked</span>');
  if(m.calendar_connected) badges.push('<span class="badge-cal">📅 Cal</span>');
  const badgeHtml = badges.length ? badges.join(' ') : '<span style="color:var(--text-3);font-size:.78rem">-</span>';

  const testBtn = m.email
    ? `<button class="test-btn" data-email="${escHtml(m.email)}" data-click="sendTestEmail">Send test</button>`
    : `<button class="test-btn" disabled title="No email available">Send test</button>`;

  const nameHtml = m.slack_user_id
    ? `<span class="member-name">${escHtml(m.display_name)}</span><span class="member-uid">@${escHtml(m.slack_user_id)}</span>`
    : `<span class="member-name">${escHtml(m.display_name)}</span>`;

  return `<tr>
    <td>${nameHtml}</td>
    <td>${emailDisplay}</td>
    <td>${badgeHtml}</td>
    <td style="text-align:right">${testBtn}</td>
  </tr>`;
}

async function startSlackInstall(btn, ev){
  ev.preventDefault();
  btn.style.pointerEvents = 'none';
  try{
    const res = await fetch('/api/slack/install-url');
    const data = await res.json();
    if(res.ok && data.url){ window.location.href = data.url; return; }
    alertFallback(data.detail || data.error || 'Could not start Slack install. Please refresh and try again.');
  }catch(_){
    alertFallback('Network error. Please try again.');
  }
  btn.style.pointerEvents = '';
}
function renderVerifyBanner(user){
  const banner = document.getElementById('verify-banner');
  const text = document.getElementById('verify-text');
  const resend = document.getElementById('verify-resend');
  const flag = new URLSearchParams(window.location.search).get('verified');
  if(flag === '1' && user.email_verified){
    banner.className = 'verify-banner ok';
    text.textContent = 'Email confirmed. You can now connect Slack and manage billing.';
    banner.style.display = 'flex';
  } else if(!user.email_verified){
    banner.className = 'verify-banner' + (flag === 'invalid' ? ' bad' : '');
    text.textContent = (flag === 'invalid' ? 'That confirmation link is invalid or expired. ' : '') +
      'Please confirm your email (' + user.email + ') to connect Slack and manage billing.';
    resend.style.display = '';
    banner.style.display = 'flex';
  }
  if(flag){ history.replaceState(null, '', window.location.pathname); }
}

async function resendVerification(btn){
  btn.disabled = true;
  try{
    const res = await fetch('/api/auth/resend-verification', {method:'POST'});
    const data = await res.json();
    btn.textContent = res.ok ? 'Sent ✓' : (data.detail || 'Try again later');
  }catch(_){
    btn.textContent = 'Network error';
    btn.disabled = false;
  }
}

function alertFallback(msg){
  const sub = document.getElementById('sc-sub');
  if(sub) sub.textContent = msg;
}

function escHtml(v){
  return String(v == null ? '' : v)
    .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
    .replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}

async function sendTestEmail(btn, email){
  btn.disabled = true;
  btn.textContent = 'Sending…';
  btn.className = 'test-btn';
  try{
    const res = await fetch('/api/workspace/test-email', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({email}),
    });
    const data = await res.json();
    if(data.ok){
      btn.textContent = '✓ Sent';
      btn.className = 'test-btn ok';
    } else {
      btn.textContent = '✗ Failed';
      btn.className = 'test-btn fail';
      btn.title = data.detail || 'Email failed';
    }
  }catch{
    btn.textContent = '✗ Error';
    btn.className = 'test-btn fail';
  }
  // Reset after 4 seconds
  setTimeout(()=>{ btn.disabled=false; btn.textContent='Send test'; btn.className='test-btn'; btn.title=''; }, 4000);
}

loadDashboard();

