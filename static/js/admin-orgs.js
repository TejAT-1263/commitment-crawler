// Registered first so buttons keep working even if later code throws
// (function declarations below are hoisted). See actions.js.
window.CC_ACTIONS = window.CC_ACTIONS || {};
Object.assign(window.CC_ACTIONS, {
  toggleOrg:  function(el){ toggle(el.dataset.target); },
  filterRows: function(el){ filterRows(el.value); },
});

function toggle(id) {
  const el = document.getElementById(id);
  const arr = document.getElementById('arr-' + id);
  const open = el.style.display === 'table-row';
  el.style.display = open ? 'none' : 'table-row';
  if (arr) arr.textContent = open ? '▶' : '▼';
}

function filterRows(q) {
  q = q.toLowerCase().trim();
  const rows = document.querySelectorAll('#orgs-tbody tr.org-row');
  rows.forEach(row => {
    const text = row.textContent.toLowerCase();
    const show = !q || text.includes(q);
    row.style.display = show ? '' : 'none';
    // also hide the user-detail row
    const next = row.nextElementSibling;
    if (next && !next.classList.contains('org-row')) {
      next.style.display = 'none'; // always collapse on filter
    }
  });
}

