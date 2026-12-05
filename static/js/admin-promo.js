// Registered first so buttons keep working even if later code throws
// (function declarations below are hoisted). See actions.js.
window.CC_ACTIONS = window.CC_ACTIONS || {};
Object.assign(window.CC_ACTIONS, { generatePromo: function(){ generate(); } });

async function generate() {
  const btn = document.querySelector('.btn-primary');
  const msg = document.getElementById('gen-msg');
  msg.style.display = 'none';
  btn.disabled = true; btn.textContent = 'Generating…';

  const body = {
    code:        document.getElementById('code').value.trim(),
    description: document.getElementById('desc').value.trim(),
    trial_days:  parseInt(document.getElementById('trial_days').value) || 30,
  };
  const mu = document.getElementById('max_uses').value.trim();
  if (mu) body.max_uses = parseInt(mu);
  const ed = document.getElementById('expires_days').value.trim();
  if (ed) body.expires_in_days = parseInt(ed);

  try {
    const r = await fetch('/admin/api/promo/generate', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body),
    });
    const d = await r.json();
    if (r.ok) {
      msg.className = 'msg ok';
      msg.textContent = '✓ Code created: ' + d.promo_code.code;
      msg.style.display = 'block';
      setTimeout(() => window.location.reload(), 1200);
    } else {
      msg.className = 'msg err';
      msg.textContent = d.error || 'Something went wrong.';
      msg.style.display = 'block';
    }
  } catch(e) {
    msg.className = 'msg err';
    msg.textContent = 'Network error — try again.';
    msg.style.display = 'block';
  }
  btn.disabled = false; btn.textContent = 'Generate Code';
}

