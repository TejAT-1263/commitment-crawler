// Registered first so buttons keep working even if later code throws
// (function declarations below are hoisted). See actions.js.
window.CC_ACTIONS = window.CC_ACTIONS || {};
Object.assign(window.CC_ACTIONS, {
  checkReqs: function(){ checkReqs(); },
  submitReset: function(){ submit(); },
});

// Reset token comes from the page URL (?token=…), not from inline script.
const TOKEN = new URLSearchParams(window.location.search).get('token') || '';
function checkReqs() {
  const pw = document.getElementById('pw').value;
  toggle('req-len',   pw.length >= 8);
  toggle('req-upper', /[A-Z]/.test(pw));
  toggle('req-lower', /[a-z]/.test(pw));
  toggle('req-num',   /[0-9]/.test(pw));
}
function toggle(id, met) {
  document.getElementById(id).classList.toggle('met', met);
}
function valid(pw) {
  return pw.length >= 8 && /[A-Z]/.test(pw) && /[a-z]/.test(pw) && /[0-9]/.test(pw);
}
async function submit() {
  const pw  = document.getElementById('pw').value;
  const pw2 = document.getElementById('pw2').value;
  const btn = document.getElementById('btn');
  const msg = document.getElementById('msg');
  msg.style.display = 'none';
  if (!valid(pw)) { showMsg('Password does not meet all requirements above.', 'error'); return; }
  if (pw !== pw2) { showMsg('Passwords do not match.', 'error'); return; }
  btn.disabled = true; btn.textContent = 'Setting password…';
  try {
    const r = await fetch('/api/auth/reset-password', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({token: TOKEN, new_password: pw}),
    });
    const d = await r.json();
    if (r.ok) {
      showMsg('✅ Password updated! Redirecting to sign in…', 'success');
      setTimeout(() => window.location='/auth', 2000);
    } else {
      showMsg(d.error || 'Something went wrong. Please try again.', 'error');
      btn.disabled = false; btn.textContent = 'Set Password';
    }
  } catch(e) {
    showMsg('Network error — please try again.', 'error');
    btn.disabled = false; btn.textContent = 'Set Password';
  }
}
function showMsg(text, type) {
  const el = document.getElementById('msg');
  el.textContent = text; el.className = 'msg ' + type; el.style.display = 'block';
}

