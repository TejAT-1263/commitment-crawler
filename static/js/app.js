// Registered first so buttons keep working even if later code throws
// (function declarations below are hoisted). See actions.js.
window.CC_ACTIONS = window.CC_ACTIONS || {};
Object.assign(window.CC_ACTIONS, {
  signOut:           function(){ signOut(); },
  startSlackInstall: function(el, e){ startSlackInstall(el, e); },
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

  const {user, org} = data;
  renderVerifyBanner(user);
  document.getElementById('loading-state').style.display='none';
  document.getElementById('dashboard-content').style.display='block';

  // Greeting
  const name = user.full_name ? user.full_name.split(' ')[0] : user.email.split('@')[0];
  document.getElementById('g-name').textContent = `Welcome back, ${name} 👋`;
  document.getElementById('g-sub').textContent = org
    ? `Managing ${org.slack_team_name || 'your workspace'}`
    : 'Your dashboard is ready - connect your Slack workspace to get started.';

  // Header
  document.getElementById('h-email').textContent = user.email;

  // Stats
  const monthly = org ? (org.monthly_commitments || 0) : 0;
  const userCount = org ? (org.user_count || 0) : 0;
  document.getElementById('stat-commitments').textContent = monthly;
  document.getElementById('stat-commitment-sub').textContent = 'Detected since the 1st of this month';
  document.getElementById('stat-users').textContent = userCount;
  document.getElementById('stat-users-sub').textContent = 'People the bot has tracked in your workspace';

  // Slack card
  renderSlackCard(org, user);

  // Workspace email section - only when Slack is connected
  if(org && org.slack_team_id){
    loadWorkspaceEmails();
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
      Add to Slack
    </a>`;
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
    text.textContent = 'Email confirmed. You can now connect Slack.';
    banner.style.display = 'flex';
  } else if(!user.email_verified){
    banner.className = 'verify-banner' + (flag === 'invalid' ? ' bad' : '');
    text.textContent = (flag === 'invalid' ? 'That confirmation link is invalid or expired. ' : '') +
      'Please confirm your email (' + user.email + ') to connect Slack.';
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

