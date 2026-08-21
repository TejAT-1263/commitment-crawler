"""
routers/admin.py — Unified admin dashboard.

GET  /admin/login          — owner login form (email + password)
POST /admin/login          — verify credentials, set HttpOnly session cookie
GET  /admin                — traffic + waitlist overview (cookie auth)
GET  /admin/users          — all workspaces + users + plan breakdown (cookie auth)
GET  /admin/logout         — clear session cookie

Platform owner access is controlled by SUPERADMIN_EMAILS. ADMIN_EMAILS
continues to work as a legacy fallback.
No shared token — uses the same app_users credentials as the main app.
"""
import hmac
import hmac as _hmac
import hashlib as _hashlib
import html as _html
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

# Shorthand for HTML-escaping any user-supplied value before injection into HTML
def _h(v: object) -> str:
    return _html.escape(str(v or ""))


_ADMIN_COOKIE = "cc_admin_session"


def _make_session_value(email: str) -> str:
    """Derive a deterministic session token from email + JWT_SECRET so we never
    store a plaintext credential in the cookie, and the value changes if the
    secret rotates."""
    from config import settings
    return _hmac.new(
        settings.jwt_secret.encode(),
        f"admin:{email}".encode(),
        _hashlib.sha256,
    ).hexdigest()


def _check_admin_cookie(request: Request) -> bool:
    """Return True if the cookie matches a valid platform-owner session."""
    from config import settings
    cookie = request.cookies.get(_ADMIN_COOKIE, "")
    if not cookie:
        return False
    # Cookie is HMAC(jwt_secret, "admin:<email>") for each owner email
    return any(
        _hmac.compare_digest(cookie, _make_session_value(email))
        for email in settings.superadmin_email_set
    )


def _set_admin_cookie(response: Response, email: str) -> None:
    response.set_cookie(
        key=_ADMIN_COOKIE,
        value=_make_session_value(email),
        httponly=True,
        secure=True,
        samesite="strict",
        max_age=60 * 60 * 8,  # 8-hour session
        path="/admin",
    )

from db.client import (
    get_page_view_stats,
    get_waitlist_signups,
    get_referrer_breakdown,
    get_all_organizations_admin,
    get_all_slack_users_admin,
    get_commitment_counts_by_org,
    get_commitment_funnel_by_org,
    get_commitment_activity_admin,
    get_effective_plan,
    get_analytics_summary,
    create_promo_code,
    get_all_promo_codes,
    PLAN_CONFIG,
)
from config import settings

router = APIRouter()


def _parse_iso_dt(raw: object) -> datetime | None:
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    except ValueError:
        return None


def _build_monitor_metrics(
    orgs: list[dict],
    users: list[dict],
    commitments: list[dict],
    *,
    now: datetime | None = None,
) -> dict:
    """Derive app-wide monitoring numbers from raw org, user, and commitment rows."""
    now = now or datetime.now(timezone.utc)
    since_7d = now - timedelta(days=7)
    since_30d = now - timedelta(days=30)

    users_by_org: dict[str, list[dict]] = {}
    for user in users:
        oid = str(user.get("org_id") or "")
        users_by_org.setdefault(oid, []).append(user)

    commitment_metrics: dict[str, dict] = {}
    followups_7d = 0
    followups_30d = 0
    commitments_7d = 0
    commitments_30d = 0
    active_orgs_7d: set[str] = set()
    active_orgs_30d: set[str] = set()

    for row in commitments:
        oid = str(row.get("org_id") or "")
        if not oid:
            continue

        created_at = _parse_iso_dt(row.get("created_at"))
        followup_at = _parse_iso_dt(row.get("last_followup_at")) or _parse_iso_dt(row.get("reminder_sent_at"))

        item = commitment_metrics.setdefault(
            oid,
            {
                "commit_count": 0,
                "first_commitment_at": None,
                "latest_commitment_at": None,
                "had_followup": False,
            },
        )
        item["commit_count"] += 1
        if created_at and (item["first_commitment_at"] is None or created_at < item["first_commitment_at"]):
            item["first_commitment_at"] = created_at
        if created_at and (item["latest_commitment_at"] is None or created_at > item["latest_commitment_at"]):
            item["latest_commitment_at"] = created_at
        if followup_at:
            item["had_followup"] = True

        if created_at and created_at >= since_7d:
            commitments_7d += 1
            active_orgs_7d.add(oid)
        if created_at and created_at >= since_30d:
            commitments_30d += 1
            active_orgs_30d.add(oid)

        if followup_at and followup_at >= since_7d:
            followups_7d += 1
            active_orgs_7d.add(oid)
        if followup_at and followup_at >= since_30d:
            followups_30d += 1
            active_orgs_30d.add(oid)

    plan_counts: dict[str, int] = {"sandbox": 0, "professional": 0, "workspace": 0, "growth": 0}
    total_installs_7d = 0
    total_installs_30d = 0
    paid_orgs = 0
    calendar_connected_orgs = 0
    calendar_connected_users = 0
    captured_orgs = 0
    followed_up_orgs = 0
    retained_orgs = 0
    retention_eligible_orgs = 0

    for org in orgs:
        oid = str(org.get("id") or "")
        plan_key = get_effective_plan(org)
        plan_counts[plan_key] = plan_counts.get(plan_key, 0) + 1
        if plan_key != "sandbox":
            paid_orgs += 1

        installed_at = _parse_iso_dt(org.get("created_at"))
        if installed_at and installed_at >= since_7d:
            total_installs_7d += 1
        if installed_at and installed_at >= since_30d:
            total_installs_30d += 1

        org_users = users_by_org.get(oid, [])
        connected_here = sum(1 for user in org_users if user.get("calendar_connected"))
        if connected_here:
            calendar_connected_orgs += 1
            calendar_connected_users += connected_here

        funnel = commitment_metrics.get(oid, {})
        if funnel.get("commit_count", 0) > 0:
            captured_orgs += 1
        if funnel.get("had_followup"):
            followed_up_orgs += 1

        latest_commitment_at = funnel.get("latest_commitment_at")
        if installed_at and (now - installed_at).days >= 14:
            retention_eligible_orgs += 1
            if latest_commitment_at and latest_commitment_at >= (installed_at + timedelta(days=14)):
                retained_orgs += 1

    total_users = len(users)
    users_7d = sum(1 for user in users if (_parse_iso_dt(user.get("created_at")) or now) >= since_7d)
    users_30d = sum(1 for user in users if (_parse_iso_dt(user.get("created_at")) or now) >= since_30d)
    total_orgs = len(orgs)

    return {
        "total_orgs": total_orgs,
        "total_users": total_users,
        "total_commitments": len(commitments),
        "paid_orgs": paid_orgs,
        "paid_org_pct": int((paid_orgs / total_orgs) * 100) if total_orgs else 0,
        "plan_counts": plan_counts,
        "calendar_connected_orgs": calendar_connected_orgs,
        "calendar_connected_users": calendar_connected_users,
        "calendar_org_pct": int((calendar_connected_orgs / total_orgs) * 100) if total_orgs else 0,
        "captured_orgs": captured_orgs,
        "captured_org_pct": int((captured_orgs / total_orgs) * 100) if total_orgs else 0,
        "followed_up_orgs": followed_up_orgs,
        "followed_up_org_pct": int((followed_up_orgs / total_orgs) * 100) if total_orgs else 0,
        "retained_orgs": retained_orgs,
        "retention_eligible_orgs": retention_eligible_orgs,
        "retained_org_pct": int((retained_orgs / retention_eligible_orgs) * 100) if retention_eligible_orgs else 0,
        "installs_7d": total_installs_7d,
        "installs_30d": total_installs_30d,
        "users_7d": users_7d,
        "users_30d": users_30d,
        "commitments_7d": commitments_7d,
        "commitments_30d": commitments_30d,
        "followups_7d": followups_7d,
        "followups_30d": followups_30d,
        "active_orgs_7d": len(active_orgs_7d),
        "active_orgs_30d": len(active_orgs_30d),
    }

_LOGIN_HTML = """<!DOCTYPE html><html lang="en"><head>
<meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Admin Login — Commitment Crawler</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#05050f;font-family:'Inter',system-ui,sans-serif;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;color:#f8fafc;-webkit-font-smoothing:antialiased}}
.card{{background:#0f172a;border:1px solid rgba(255,255,255,.07);border-radius:20px;padding:40px;max-width:380px;width:100%}}
h1{{font-size:1.3rem;font-weight:800;margin-bottom:6px;letter-spacing:-.03em}}
p{{font-size:.85rem;color:#475569;margin-bottom:28px}}
label{{display:block;font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.08em;color:#475569;margin-bottom:6px}}
input{{width:100%;padding:12px 14px;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.1);border-radius:10px;color:#f8fafc;font-size:.95rem;font-family:inherit;outline:none;margin-bottom:18px}}
input:focus{{border-color:#6366f1;background:rgba(99,102,241,.07)}}
button{{width:100%;padding:13px;background:linear-gradient(135deg,#6366f1,#7c3aed);color:#fff;border:none;border-radius:10px;font-size:.95rem;font-weight:700;cursor:pointer;font-family:inherit}}
button:hover{{opacity:.9}}
.err{{color:#f87171;font-size:.82rem;margin-top:12px}}
</style></head><body>
<div class="card">
  <h1>Owner Access</h1>
  <p>Sign in with your platform owner account.</p>
  <form method="POST" action="/admin/login">
    <input type="hidden" name="csrf_token" value="{csrf_token}"/>
    <label for="e">Email</label>
    <input type="email" id="e" name="email" placeholder="you@example.com" autocomplete="email" required/>
    <label for="pw">Password</label>
    <input type="password" id="pw" name="password" placeholder="Your password" autocomplete="current-password" required/>
    <button type="submit">Sign in →</button>
  </form>
  {error}
</div></body></html>"""


def _generate_csrf() -> str:
    import secrets
    return secrets.token_urlsafe(32)


@router.get("/admin/login", include_in_schema=False)
async def admin_login_page(request: Request):
    token = _generate_csrf()
    response = HTMLResponse(_LOGIN_HTML.format(csrf_token=token, error=""))
    response.set_cookie("admin_csrf", token, httponly=True, samesite="strict", max_age=3600)
    return response


@router.post("/admin/login", include_in_schema=False)
async def admin_login_submit(request: Request):
    from routers.auth_api import _verify_password
    from db.client import get_app_user_by_email

    form = await request.form()
    email      = (form.get("email") or "").strip().lower()
    password   = (form.get("password") or "").strip()
    csrf_form  = (form.get("csrf_token") or "").strip()
    csrf_cookie = request.cookies.get("admin_csrf", "")

    err = HTMLResponse(
        _LOGIN_HTML.format(csrf_token=_generate_csrf(),
                           error='<p class="err">Incorrect credentials or not a platform owner account.</p>'),
        status_code=401,
    )

    client_ip = request.headers.get("X-Forwarded-For", request.client.host if request.client else "unknown")

    # CSRF check — form token must match the cookie set on GET
    if not csrf_form or not csrf_cookie or not hmac.compare_digest(csrf_form, csrf_cookie):
        print(f"[admin-login] CSRF_FAIL ip={client_ip} email={email!r}")
        return err

    # Must be in the platform owner email list
    if email not in settings.superadmin_email_set:
        print(f"[admin-login] NOT_OWNER ip={client_ip} email={email!r}")
        return err

    # Must have a valid app_users account with correct password
    user = await get_app_user_by_email(email)
    if not user or not _verify_password(password, user["hashed_password"]):
        print(f"[admin-login] BAD_PASSWORD ip={client_ip} email={email!r}")
        return err

    print(f"[admin-login] SUCCESS ip={client_ip} email={email!r} at={datetime.now(timezone.utc).isoformat()}")
    resp = RedirectResponse(url="/admin", status_code=303)
    _set_admin_cookie(resp, email)
    resp.delete_cookie("admin_csrf")   # consume the CSRF token
    return resp


@router.get("/admin/logout", include_in_schema=False)
async def admin_logout():
    resp = RedirectResponse(url="/admin/login", status_code=303)
    resp.delete_cookie(_ADMIN_COOKIE, path="/admin")
    return resp


@router.get("/admin", include_in_schema=False)
async def admin_dashboard(request: Request):
    if not _check_admin_cookie(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    stats    = await get_page_view_stats()
    signups  = await get_waitlist_signups()
    referrers = await get_referrer_breakdown()
    engagement = await get_analytics_summary(days=14)

    total_views = stats["total"]
    today_views = stats["today"]
    week_views  = stats["week"]
    daily       = stats["daily"]  # dict {date: count}

    total_signups = len(signups)
    today_signups = sum(
        1 for s in signups
        if s.get("created_at", "")[:10] == datetime.now(timezone.utc).strftime("%Y-%m-%d")
    )
    conversion = f"{(total_signups / total_views * 100):.1f}%" if total_views else "—"

    # Source breakdown
    src_counts: dict[str, int] = {}
    for s in signups:
        k = s.get("source", "unknown")
        src_counts[k] = src_counts.get(k, 0) + 1

    # Bar chart — last 14 days (sorted oldest → newest)
    sorted_days = sorted(daily.items())
    max_count   = max((v for _, v in sorted_days), default=1) or 1

    def bar(count: int) -> str:
        pct = int(count / max_count * 100)
        color = "#6366f1" if count > 0 else "rgba(255,255,255,.06)"
        return (
            f'<div class="bar-col" title="{count} views">'
            f'<div class="bar-fill" style="height:{max(pct,2)}%;background:{color}"></div>'
            f'</div>'
        )

    bars_html = "".join(bar(v) for _, v in sorted_days)
    bar_labels = "".join(
        f'<span class="bar-label">{d[5:]}</span>'  # MM-DD
        for d, _ in sorted_days[::3]               # every 3rd label to avoid clutter
    )

    def src_badge(src: str) -> str:
        palette = {"hero": "#6366f1", "mid": "#7c3aed", "bottom": "#06b6d4", "landing": "#10b981"}
        safe_src = _html.escape(str(src or ""))   # always escape, regardless of call-site
        c = palette.get(safe_src, "#475569")
        return (f'<span style="background:{c}22;color:{c};border:1px solid {c}44;'
                f'padding:2px 10px;border-radius:100px;font-size:.72rem;font-weight:700">{safe_src}</span>')

    signups_rows = "".join(
        f'<tr>'
        f'<td class="td">{_h(s.get("email",""))}</td>'
        f'<td class="td">{src_badge(_h(s.get("source","")))}</td>'
        f'<td class="td tgray">{(s.get("created_at","")[:19] or "").replace("T"," ")}</td>'
        f'</tr>'
        for s in signups
    ) or '<tr><td class="td" colspan="3" style="text-align:center;color:#475569">No signups yet.</td></tr>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Admin — CommitmentCrawler</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet"/>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#05050f;color:#f8fafc;font-family:'Inter',sans-serif;min-height:100vh;-webkit-font-smoothing:antialiased}}
.page{{max-width:1100px;margin:0 auto;padding:40px 32px}}

/* Header */
.hd{{display:flex;align-items:center;justify-content:space-between;margin-bottom:40px;flex-wrap:wrap;gap:16px}}
.hd-left h1{{font-size:1.5rem;font-weight:800;letter-spacing:-.03em}}
.hd-left p{{font-size:.82rem;color:#475569;margin-top:3px}}
.hd-right{{display:flex;gap:10px}}
.btn-sm{{padding:7px 16px;border-radius:8px;font-size:.78rem;font-weight:600;text-decoration:none;border:1px solid rgba(255,255,255,.1);color:#94a3b8;background:rgba(255,255,255,.04);transition:background .15s}}
.btn-sm:hover{{background:rgba(255,255,255,.08)}}

/* Stat cards */
.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-bottom:32px}}
@media(max-width:768px){{.stats{{grid-template-columns:repeat(2,1fr)}}}}
.stat{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:14px;padding:22px 20px}}
.stat-label{{font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#475569;margin-bottom:10px}}
.stat-val{{font-size:2.2rem;font-weight:900;letter-spacing:-.04em;line-height:1}}
.stat-sub{{font-size:.75rem;color:#475569;margin-top:6px}}
.c-blue{{color:#818cf8}}.c-green{{color:#34d399}}.c-violet{{color:#a78bfa}}.c-amber{{color:#fbbf24}}

/* Chart */
.chart-card{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:14px;padding:24px;margin-bottom:32px}}
.card-title{{font-size:.8rem;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#475569;margin-bottom:20px}}
.chart{{display:flex;align-items:flex-end;gap:4px;height:120px;padding-bottom:4px}}
.bar-col{{flex:1;display:flex;align-items:flex-end;height:100%}}
.bar-fill{{width:100%;border-radius:3px 3px 0 0;min-height:3px;transition:height .3s}}
.bar-labels{{display:flex;justify-content:space-between;margin-top:8px}}
.bar-label{{font-size:.65rem;color:#334155}}

/* Source pills row */
.sources{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:32px}}
.source-pill{{background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.08);border-radius:10px;padding:10px 16px;font-size:.82rem;display:flex;align-items:center;gap:8px}}
.source-pill strong{{color:#f8fafc;font-size:1rem;font-weight:800}}

/* Table */
.table-card{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:14px;overflow:hidden;margin-bottom:24px}}
.table-head{{display:flex;align-items:center;justify-content:space-between;padding:16px 20px;border-bottom:1px solid rgba(255,255,255,.06)}}
.table-head span{{font-size:.8rem;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#475569}}
.table-head .count{{background:rgba(99,102,241,.15);color:#818cf8;font-size:.75rem;font-weight:700;padding:3px 10px;border-radius:100px;letter-spacing:.04em;border:1px solid rgba(99,102,241,.2)}}
table{{width:100%;border-collapse:collapse}}
th{{padding:12px 20px;text-align:left;font-size:.7rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#334155;border-bottom:1px solid rgba(255,255,255,.05)}}
.td{{padding:13px 20px;font-size:.86rem;border-bottom:1px solid rgba(255,255,255,.04)}}
tr:last-child .td{{border-bottom:none}}
tr:hover .td{{background:rgba(255,255,255,.015)}}
.tgray{{color:#475569}}

/* Export */
.export{{display:flex;gap:10px;margin-top:8px}}
.export a{{font-size:.78rem;color:#6366f1;text-decoration:none;padding:7px 14px;border:1px solid rgba(99,102,241,.25);border-radius:8px;background:rgba(99,102,241,.07);transition:background .15s}}
.export a:hover{{background:rgba(99,102,241,.15)}}

.divider{{border:none;border-top:1px solid rgba(255,255,255,.06);margin:32px 0}}
</style>
</head>
<body>
<div class="page">

  <!-- Header -->
  <div class="hd">
    <div class="hd-left">
      <h1>CommitmentCrawler Admin</h1>
      <p>commitmentcrawler.com · Last refreshed {datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M")} UTC</p>
    </div>
    <div class="hd-right">
      <a class="btn-sm" href="/admin">Refresh</a>
      <a class="btn-sm" href="/admin/monitor">Monitor</a>
      <a class="btn-sm" href="/admin/users">Users</a>
      <a class="btn-sm" href="/admin/waitlist/csv">Export CSV</a>
    </div>
  </div>

  <!-- Stat cards -->
  <div class="stats">
    <div class="stat">
      <div class="stat-label">Total page views</div>
      <div class="stat-val c-blue">{total_views:,}</div>
      <div class="stat-sub">all time</div>
    </div>
    <div class="stat">
      <div class="stat-label">Views today</div>
      <div class="stat-val c-violet">{today_views:,}</div>
      <div class="stat-sub">since midnight UTC</div>
    </div>
    <div class="stat">
      <div class="stat-label">Waitlist signups</div>
      <div class="stat-val c-green">{total_signups:,}</div>
      <div class="stat-sub">{today_signups} today</div>
    </div>
    <div class="stat">
      <div class="stat-label">Conversion rate</div>
      <div class="stat-val c-amber">{conversion}</div>
      <div class="stat-sub">visits → signups</div>
    </div>
  </div>

  <!-- Engagement metrics -->
  <div class="stats" style="margin-bottom:32px">
    <div class="stat">
      <div class="stat-label">Avg scroll depth</div>
      <div class="stat-val c-blue">{engagement["avg_scroll_pct"]}%</div>
      <div class="stat-sub">last 14 days</div>
    </div>
    <div class="stat">
      <div class="stat-label">Avg session</div>
      <div class="stat-val c-green">{engagement["avg_session_sec"]}s</div>
      <div class="stat-sub">time on page</div>
    </div>
    <div class="stat">
      <div class="stat-label">CTA click rate</div>
      <div class="stat-val c-violet">{engagement["cta_click_rate"]}</div>
      <div class="stat-sub">sessions that clicked</div>
    </div>
    <div class="stat">
      <div class="stat-label">Unique sessions</div>
      <div class="stat-val c-amber">{engagement["total_sessions"]:,}</div>
      <div class="stat-sub">last 14 days (JS)</div>
    </div>
  </div>
  {'<div class="sources" style="margin-bottom:32px">' + ''.join(
      f'<div class="source-pill"><strong>{item["count"]}</strong>&nbsp;{_h(item["name"])}</div>'
      for item in engagement["top_ctas"]
  ) + '</div>' if engagement["top_ctas"] else ''}

  <!-- Traffic chart -->
  <div class="chart-card">
    <div class="card-title">Page views — last 14 days</div>
    <div class="chart">{bars_html}</div>
    <div class="bar-labels">{bar_labels}</div>
  </div>

  <!-- Signup source breakdown -->
  {'<div class="sources">' + ''.join(
      f'<div class="source-pill"><strong>{v}</strong>{k} signups</div>'
      for k, v in src_counts.items()
  ) + '</div>' if src_counts else ''}

  <hr class="divider"/>

  <!-- Traffic sources -->
  <div class="table-card" style="margin-bottom:24px">
    <div class="table-head">
      <span>Where your traffic came from</span>
      <span class="count">{total_views} total views</span>
    </div>
    <table>
      <thead>
        <tr>
          <th>Source</th>
          <th>Visits</th>
          <th>Share</th>
        </tr>
      </thead>
      <tbody>
        {''.join(
          f'<tr>'
          f'<td class="td">{_h(r["source"])}</td>'
          f'<td class="td"><strong style="color:#818cf8">{r["count"]}</strong></td>'
          f'<td class="td tgray">'
          f'<div style="display:flex;align-items:center;gap:8px">'
          f'<div style="width:80px;height:5px;background:rgba(255,255,255,.06);border-radius:3px">'
          f'<div style="width:{int(r["count"]/total_views*100) if total_views else 0}%;height:100%;background:#6366f1;border-radius:3px"></div>'
          f'</div>'
          f'{int(r["count"]/total_views*100) if total_views else 0}%'
          f'</div>'
          f'</td>'
          f'</tr>'
          for r in referrers
        ) if referrers else '<tr><td class="td" colspan="3" style="text-align:center;color:#475569">No traffic data yet.</td></tr>'}
      </tbody>
    </table>
  </div>

  <hr class="divider"/>

  <!-- Waitlist table -->
  <div class="table-card">
    <div class="table-head">
      <span>Waitlist signups</span>
      <span class="count">{total_signups} total</span>
    </div>
    <table>
      <thead>
        <tr>
          <th>Email</th>
          <th>Source</th>
          <th>Signed up</th>
        </tr>
      </thead>
      <tbody>{signups_rows}</tbody>
    </table>
  </div>

  <div class="export">
    <a href="/admin/waitlist/csv">Download CSV</a>
    <a href="/admin/monitor" style="background:rgba(16,185,129,.12);border-color:rgba(16,185,129,.28);color:#34d399">View app monitor →</a>
    <a href="/admin/users" style="background:rgba(99,102,241,.12);border-color:rgba(99,102,241,.3);color:#818cf8">View installs & users →</a>
  </div>

</div>
</body>
</html>"""

    return HTMLResponse(html)


@router.get("/admin/monitor", include_in_schema=False)
async def admin_monitor(request: Request):
    """Single-pane owner dashboard for app-wide operating metrics."""
    if not _check_admin_cookie(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    stats, signups, referrers, engagement, orgs, users, commitments = (
        await get_page_view_stats(),
        await get_waitlist_signups(),
        await get_referrer_breakdown(),
        await get_analytics_summary(days=14),
        await get_all_organizations_admin(),
        await get_all_slack_users_admin(),
        await get_commitment_activity_admin(),
    )
    monitor = _build_monitor_metrics(orgs, users, commitments)
    now = datetime.now(timezone.utc)

    total_views = stats["total"]
    week_views = stats["week"]
    total_signups = len(signups)
    conversion = f"{(total_signups / total_views * 100):.1f}%" if total_views else "—"
    now_str = now.strftime("%d %b %Y, %H:%M UTC")

    plan_pills = "".join(
        f'<div class="pill"><strong>{count}</strong>{_h(PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])["display_name"])}</div>'
        for plan_key, count in monitor["plan_counts"].items()
        if count
    )

    referrer_rows = "".join(
        f'<tr>'
        f'<td class="td">{_h(item["source"])}</td>'
        f'<td class="td"><strong style="color:#818cf8">{item["count"]}</strong></td>'
        f'<td class="td tgray">{int(item["count"] / total_views * 100) if total_views else 0}%</td>'
        f'</tr>'
        for item in referrers[:8]
    ) or '<tr><td class="td" colspan="3" style="text-align:center;color:#475569">No traffic data yet.</td></tr>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>App Monitor — CommitmentCrawler</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet"/>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#05050f;color:#f8fafc;font-family:'Inter',sans-serif;min-height:100vh;-webkit-font-smoothing:antialiased}}
.page{{max-width:1220px;margin:0 auto;padding:40px 32px}}
.hd{{display:flex;align-items:center;justify-content:space-between;margin-bottom:32px;flex-wrap:wrap;gap:16px}}
.hd-left h1{{font-size:1.65rem;font-weight:800;letter-spacing:-.04em}}
.hd-left p{{font-size:.84rem;color:#64748b;margin-top:4px}}
.hd-right{{display:flex;gap:10px;flex-wrap:wrap}}
.btn-sm{{padding:7px 16px;border-radius:8px;font-size:.78rem;font-weight:600;text-decoration:none;border:1px solid rgba(255,255,255,.1);color:#94a3b8;background:rgba(255,255,255,.04)}}
.btn-sm:hover{{background:rgba(255,255,255,.08)}}
.section{{margin-bottom:28px}}
.section-title{{font-size:.76rem;font-weight:800;text-transform:uppercase;letter-spacing:.13em;color:#64748b;margin-bottom:12px}}
.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}}
@media(max-width:980px){{.stats{{grid-template-columns:repeat(2,1fr)}}}}
@media(max-width:560px){{.stats{{grid-template-columns:1fr}}}}
.stat{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:14px;padding:18px 18px}}
.stat-label{{font-size:.69rem;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#64748b;margin-bottom:10px}}
.stat-val{{font-size:2rem;font-weight:900;letter-spacing:-.05em;line-height:1}}
.stat-sub{{font-size:.74rem;color:#94a3b8;margin-top:6px;line-height:1.45}}
.funnel{{display:grid;grid-template-columns:repeat(5,1fr);gap:14px}}
@media(max-width:980px){{.funnel{{grid-template-columns:repeat(2,1fr)}}}}
@media(max-width:560px){{.funnel{{grid-template-columns:1fr}}}}
.funnel-card{{background:linear-gradient(180deg,rgba(99,102,241,.08),rgba(15,23,42,.55));border:1px solid rgba(99,102,241,.18);border-radius:14px;padding:18px}}
.step{{font-size:.68rem;font-weight:800;text-transform:uppercase;letter-spacing:.13em;color:#818cf8;margin-bottom:10px}}
.num{{font-size:1.9rem;font-weight:900;letter-spacing:-.05em;line-height:1}}
.meta{{font-size:.75rem;color:#94a3b8;margin-top:6px;line-height:1.45}}
.two-col{{display:grid;grid-template-columns:1.3fr .9fr;gap:14px}}
@media(max-width:980px){{.two-col{{grid-template-columns:1fr}}}}
.card{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:14px;padding:18px}}
.pill-row{{display:flex;gap:10px;flex-wrap:wrap}}
.pill{{background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.08);border-radius:10px;padding:10px 14px;font-size:.82rem;display:flex;align-items:center;gap:8px}}
.pill strong{{font-size:1rem;color:#f8fafc}}
table{{width:100%;border-collapse:collapse}}
th{{padding:11px 0;text-align:left;font-size:.68rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#475569;border-bottom:1px solid rgba(255,255,255,.05)}}
.td{{padding:12px 0;font-size:.85rem;border-bottom:1px solid rgba(255,255,255,.04)}}
tr:last-child .td{{border-bottom:none}}
.tgray{{color:#64748b}}
.c-blue{{color:#818cf8}}.c-green{{color:#34d399}}.c-violet{{color:#a78bfa}}.c-amber{{color:#fbbf24}}.c-sky{{color:#60a5fa}}.c-slate{{color:#94a3b8}}
.note{{font-size:.78rem;color:#64748b;line-height:1.5}}
</style>
</head>
<body>
<div class="page">
  <div class="hd">
    <div class="hd-left">
      <h1>App Monitor</h1>
      <p>Whole-product operating view · {now_str}</p>
    </div>
    <div class="hd-right">
      <a class="btn-sm" href="/admin/monitor">Refresh</a>
      <a class="btn-sm" href="/admin">Traffic</a>
      <a class="btn-sm" href="/admin/users">Users</a>
      <a class="btn-sm" href="/admin/promo">Promo</a>
    </div>
  </div>

  <div class="section">
    <div class="section-title">Scale Right Now</div>
    <div class="stats">
      <div class="stat">
        <div class="stat-label">Workspaces</div>
        <div class="stat-val c-blue">{monitor["total_orgs"]}</div>
        <div class="stat-sub">{monitor["installs_30d"]} installs in the last 30 days</div>
      </div>
      <div class="stat">
        <div class="stat-label">Paid workspaces</div>
        <div class="stat-val c-green">{monitor["paid_orgs"]}</div>
        <div class="stat-sub">{monitor["paid_org_pct"]}% of all workspaces are on paid plans</div>
      </div>
      <div class="stat">
        <div class="stat-label">Slack users</div>
        <div class="stat-val c-violet">{monitor["total_users"]}</div>
        <div class="stat-sub">{monitor["users_30d"]} new users joined in the last 30 days</div>
      </div>
      <div class="stat">
        <div class="stat-label">Commitments</div>
        <div class="stat-val c-amber">{monitor["total_commitments"]:,}</div>
        <div class="stat-sub">{monitor["commitments_30d"]} commitments captured in the last 30 days</div>
      </div>
    </div>
  </div>

  <div class="section">
    <div class="section-title">Product Funnel</div>
    <div class="funnel">
      <div class="funnel-card">
        <div class="step">Install</div>
        <div class="num c-blue">{monitor["total_orgs"]}</div>
        <div class="meta">Slack workspaces that installed the app.</div>
      </div>
      <div class="funnel-card">
        <div class="step">Calendar Connect</div>
        <div class="num c-green">{monitor["calendar_connected_orgs"]}</div>
        <div class="meta">{monitor["calendar_org_pct"]}% of installs have at least one connected calendar.</div>
      </div>
      <div class="funnel-card">
        <div class="step">First Commitment</div>
        <div class="num c-violet">{monitor["captured_orgs"]}</div>
        <div class="meta">{monitor["captured_org_pct"]}% of installs have captured at least one commitment.</div>
      </div>
      <div class="funnel-card">
        <div class="step">First Follow-up</div>
        <div class="num c-amber">{monitor["followed_up_orgs"]}</div>
        <div class="meta">{monitor["followed_up_org_pct"]}% of installs reached accountability follow-up.</div>
      </div>
      <div class="funnel-card">
        <div class="step">Retained Org</div>
        <div class="num c-sky">{monitor["retained_orgs"]}</div>
        <div class="meta">{monitor["retained_org_pct"]}% of eligible installs were still active 14+ days later.</div>
      </div>
    </div>
  </div>

  <div class="section">
    <div class="section-title">Recent Operating Windows</div>
    <div class="stats">
      <div class="stat">
        <div class="stat-label">Last 7 days</div>
        <div class="stat-val c-blue">{monitor["installs_7d"]}</div>
        <div class="stat-sub">new installs · {monitor["users_7d"]} new Slack users · {monitor["active_orgs_7d"]} active orgs</div>
      </div>
      <div class="stat">
        <div class="stat-label">7-day execution</div>
        <div class="stat-val c-green">{monitor["commitments_7d"]}</div>
        <div class="stat-sub">commitments captured · {monitor["followups_7d"]} reminders or follow-ups sent</div>
      </div>
      <div class="stat">
        <div class="stat-label">Last 30 days</div>
        <div class="stat-val c-violet">{monitor["installs_30d"]}</div>
        <div class="stat-sub">new installs · {monitor["users_30d"]} new Slack users · {monitor["active_orgs_30d"]} active orgs</div>
      </div>
      <div class="stat">
        <div class="stat-label">30-day execution</div>
        <div class="stat-val c-amber">{monitor["commitments_30d"]}</div>
        <div class="stat-sub">commitments captured · {monitor["followups_30d"]} reminders or follow-ups sent</div>
      </div>
    </div>
  </div>

  <div class="section two-col">
    <div class="card">
      <div class="section-title">Acquisition And Engagement</div>
      <div class="stats" style="grid-template-columns:repeat(2,1fr);margin-bottom:14px">
        <div class="stat">
          <div class="stat-label">Page views</div>
          <div class="stat-val c-blue">{total_views:,}</div>
          <div class="stat-sub">{week_views} views in the last 7 days</div>
        </div>
        <div class="stat">
          <div class="stat-label">Sessions</div>
          <div class="stat-val c-violet">{engagement["total_sessions"]:,}</div>
          <div class="stat-sub">JavaScript-tracked sessions in the last 14 days</div>
        </div>
        <div class="stat">
          <div class="stat-label">CTA click rate</div>
          <div class="stat-val c-green">{engagement["cta_click_rate"]}</div>
          <div class="stat-sub">share of tracked sessions that clicked a CTA</div>
        </div>
        <div class="stat">
          <div class="stat-label">Legacy waitlist conv.</div>
          <div class="stat-val c-amber">{conversion}</div>
          <div class="stat-sub">{total_signups} historical waitlist signups from {total_views:,} page views</div>
        </div>
      </div>
      <div class="pill-row">
        {''.join(f'<div class="pill"><strong>{item["count"]}</strong>{_h(item["name"])}</div>' for item in engagement["top_ctas"]) or '<div class="note">No CTA click events captured yet.</div>'}
      </div>
    </div>

    <div class="card">
      <div class="section-title">Plan Mix</div>
      <div class="pill-row">{plan_pills or '<div class="note">No installed workspaces yet.</div>'}</div>
      <div class="section-title" style="margin-top:18px">Connected Calendars</div>
      <div class="note">{monitor["calendar_connected_users"]} Slack users currently have Google Calendar connected across {monitor["calendar_connected_orgs"]} workspaces.</div>
      <div class="section-title" style="margin-top:18px">Retention Definition</div>
      <div class="note">A retained org is one installed at least 14 days ago that still shows commitment activity on or after day 14. Eligible pool: {monitor["retention_eligible_orgs"]} orgs.</div>
    </div>
  </div>

  <div class="section card">
    <div class="section-title">Top Traffic Sources</div>
    <table>
      <thead>
        <tr><th>Source</th><th>Visits</th><th>Share</th></tr>
      </thead>
      <tbody>{referrer_rows}</tbody>
    </table>
  </div>
</div>
</body>
</html>"""

    return HTMLResponse(html)


# ── Promo code admin endpoints ─────────────────────────────────────────────────

@router.post("/admin/api/promo/generate")
async def admin_generate_promo(request: Request):
    """
    Generate a new promo code.
    Body: { code?, description?, max_uses?, trial_days?, expires_in_days? }
    Returns the created row as JSON.
    """
    from fastapi.responses import JSONResponse as _JSONResponse
    import secrets as _secrets

    if not _check_admin_cookie(request):
        return _JSONResponse({"error": "Unauthorized"}, status_code=401)

    try:
        body = await request.json()
    except Exception:
        return _JSONResponse({"error": "Invalid JSON"}, status_code=400)

    # Auto-generate a code if not provided
    raw_code = (body.get("code") or "").strip().upper()
    if not raw_code:
        # e.g. "CC-A3F7B2"
        raw_code = "CC-" + _secrets.token_hex(3).upper()

    description   = (body.get("description") or "").strip()[:200]
    max_uses_raw  = body.get("max_uses")
    trial_days    = int(body.get("trial_days") or 30)
    expires_days  = body.get("expires_in_days")

    max_uses: int | None = None
    if max_uses_raw is not None:
        try:
            max_uses = int(max_uses_raw)
        except (TypeError, ValueError):
            return _JSONResponse({"error": "max_uses must be an integer."}, status_code=400)

    expires_at = None
    if expires_days:
        try:
            expires_at = datetime.now(timezone.utc) + timedelta(days=int(expires_days))
        except (TypeError, ValueError):
            return _JSONResponse({"error": "expires_in_days must be an integer."}, status_code=400)

    # Determine which admin is generating this (from cookie → email match)
    admin_email = "admin"
    for email in settings.superadmin_email_set:
        if _hmac.compare_digest(
            request.cookies.get(_ADMIN_COOKIE, ""),
            _make_session_value(email),
        ):
            admin_email = email
            break

    row = await create_promo_code(
        code=raw_code,
        created_by=admin_email,
        description=description,
        max_uses=max_uses,
        trial_days=trial_days,
        expires_at=expires_at,
    )
    if row is None:
        return _JSONResponse({"error": f"Code '{raw_code}' already exists."}, status_code=409)

    return _JSONResponse({"ok": True, "promo_code": row})


@router.get("/admin/api/promo/codes")
async def admin_list_promo_codes(request: Request):
    """Return all promo codes as JSON. Cookie-auth required."""
    from fastapi.responses import JSONResponse as _JSONResponse

    if not _check_admin_cookie(request):
        return _JSONResponse({"error": "Unauthorized"}, status_code=401)

    codes = await get_all_promo_codes()
    return _JSONResponse({"codes": codes})


@router.get("/admin/promo", include_in_schema=False)
async def admin_promo_page(request: Request):
    """Simple HTML page for managing promo codes."""
    if not _check_admin_cookie(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    codes = await get_all_promo_codes()

    def _fmt(v):
        return _h(str(v)) if v is not None else "—"

    rows_html = ""
    for c in codes:
        uses = c.get("uses_count", 0)
        mx   = c.get("max_uses")
        uses_str = f"{uses} / {mx}" if mx is not None else f"{uses} / ∞"
        active_badge = (
            '<span style="color:#34d399;font-weight:700">✓ active</span>'
            if c.get("is_active") else
            '<span style="color:#f87171;font-weight:600">inactive</span>'
        )
        rows_html += f"""<tr>
          <td class="td" style="font-family:monospace;color:#818cf8;font-weight:700">{_fmt(c.get('code'))}</td>
          <td class="td">{_fmt(c.get('description'))}</td>
          <td class="td" style="color:#a78bfa">{_fmt(c.get('trial_days'))}d</td>
          <td class="td">{uses_str}</td>
          <td class="td">{(c.get('expires_at') or '—')[:10]}</td>
          <td class="td">{active_badge}</td>
          <td class="td tgray" style="font-size:.75rem">{_fmt(c.get('created_by'))}</td>
          <td class="td tgray" style="font-size:.75rem">{(c.get('created_at') or '')[:10]}</td>
        </tr>"""

    now_str = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")

    html = f"""<!DOCTYPE html>
<html lang="en"><head>
<meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Promo Codes — CC Admin</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet"/>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#05050f;color:#f8fafc;font-family:'Inter',sans-serif;min-height:100vh;-webkit-font-smoothing:antialiased}}
.page{{max-width:1100px;margin:0 auto;padding:40px 32px}}
.hd{{display:flex;align-items:center;justify-content:space-between;margin-bottom:32px;flex-wrap:wrap;gap:16px}}
.hd h1{{font-size:1.5rem;font-weight:800;letter-spacing:-.03em}}
.hd p{{font-size:.82rem;color:#475569;margin-top:3px}}
.btn-sm{{padding:7px 16px;border-radius:8px;font-size:.78rem;font-weight:600;text-decoration:none;border:1px solid rgba(255,255,255,.1);color:#94a3b8;background:rgba(255,255,255,.04);cursor:pointer}}
.btn-sm:hover{{background:rgba(255,255,255,.08)}}
.card{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:14px;overflow:hidden;margin-bottom:28px}}
.card-head{{padding:16px 20px;border-bottom:1px solid rgba(255,255,255,.06);display:flex;align-items:center;justify-content:space-between}}
.card-head span{{font-size:.8rem;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#475569}}
table{{width:100%;border-collapse:collapse}}
th{{padding:10px 16px;text-align:left;font-size:.68rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#334155;border-bottom:1px solid rgba(255,255,255,.05)}}
.td{{padding:12px 16px;font-size:.85rem;border-bottom:1px solid rgba(255,255,255,.04)}}
tr:last-child .td{{border-bottom:none}}
.tgray{{color:#475569}}
.gen-form{{padding:20px;display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px}}
@media(max-width:700px){{.gen-form{{grid-template-columns:1fr}}}}
label{{display:block;font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:#475569;margin-bottom:5px}}
input,select{{width:100%;padding:10px 13px;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.1);border-radius:9px;color:#f8fafc;font-size:.9rem;font-family:'Inter',sans-serif;outline:none}}
input:focus,select:focus{{border-color:#6366f1;background:rgba(99,102,241,.07)}}
input::placeholder{{color:#334155}}
.gen-submit{{grid-column:1/-1;display:flex;gap:10px;align-items:center}}
.btn-primary{{padding:11px 24px;background:linear-gradient(135deg,#6366f1,#7c3aed);color:#fff;border:none;border-radius:10px;font-size:.9rem;font-weight:700;cursor:pointer;font-family:'Inter',sans-serif}}
.btn-primary:hover{{opacity:.9}}
.msg{{font-size:.85rem;padding:8px 14px;border-radius:8px;display:none}}
.msg.ok{{background:rgba(52,211,153,.1);color:#34d399;border:1px solid rgba(52,211,153,.2)}}
.msg.err{{background:rgba(248,113,113,.1);color:#f87171;border:1px solid rgba(248,113,113,.2)}}
</style></head>
<body>
<div class="page">
  <div class="hd">
    <div>
      <h1>Promo Codes</h1>
      <p>CommitmentCrawler · {now_str}</p>
    </div>
    <div style="display:flex;gap:10px">
      <a class="btn-sm" href="/admin/promo">Refresh</a>
      <a class="btn-sm" href="/admin">← Traffic</a>
      <a class="btn-sm" href="/admin/monitor">Monitor</a>
      <a class="btn-sm" href="/admin/users">Users</a>
    </div>
  </div>

  <!-- Generate form -->
  <div class="card">
    <div class="card-head"><span>Generate New Code</span></div>
    <div class="gen-form">
      <div>
        <label for="code">Code (blank = auto)</label>
        <input type="text" id="code" placeholder="e.g. BETACC01" style="text-transform:uppercase"/>
      </div>
      <div>
        <label for="desc">Description (internal)</label>
        <input type="text" id="desc" placeholder="e.g. YC W26 founders"/>
      </div>
      <div>
        <label for="trial_days">Trial days</label>
        <input type="number" id="trial_days" value="30" min="1" max="365"/>
      </div>
      <div>
        <label for="max_uses">Max uses (blank = unlimited)</label>
        <input type="number" id="max_uses" placeholder="1" min="1"/>
      </div>
      <div>
        <label for="expires_days">Code expires in days (blank = never)</label>
        <input type="number" id="expires_days" placeholder="30" min="1"/>
      </div>
      <div class="gen-submit">
        <button class="btn-primary" onclick="generate()">Generate Code</button>
        <div class="msg" id="gen-msg"></div>
      </div>
    </div>
  </div>

  <!-- Codes table -->
  <div class="card">
    <div class="card-head">
      <span>All Codes</span>
      <span style="background:rgba(99,102,241,.15);color:#818cf8;font-size:.75rem;font-weight:700;padding:3px 10px;border-radius:100px;border:1px solid rgba(99,102,241,.2)">{len(codes)}</span>
    </div>
    <table>
      <thead>
        <tr>
          <th>Code</th><th>Description</th><th>Trial</th><th>Uses</th>
          <th>Expires</th><th>Status</th><th>Created by</th><th>Date</th>
        </tr>
      </thead>
      <tbody>
        {rows_html if rows_html else '<tr><td colspan="8" class="td tgray">No codes yet — generate one above.</td></tr>'}
      </tbody>
    </table>
  </div>
</div>

<script>
async function generate() {{
  const btn = document.querySelector('.btn-primary');
  const msg = document.getElementById('gen-msg');
  msg.style.display = 'none';
  btn.disabled = true; btn.textContent = 'Generating…';

  const body = {{
    code:        document.getElementById('code').value.trim(),
    description: document.getElementById('desc').value.trim(),
    trial_days:  parseInt(document.getElementById('trial_days').value) || 30,
  }};
  const mu = document.getElementById('max_uses').value.trim();
  if (mu) body.max_uses = parseInt(mu);
  const ed = document.getElementById('expires_days').value.trim();
  if (ed) body.expires_in_days = parseInt(ed);

  try {{
    const r = await fetch('/admin/api/promo/generate', {{
      method: 'POST',
      headers: {{'Content-Type': 'application/json'}},
      body: JSON.stringify(body),
    }});
    const d = await r.json();
    if (r.ok) {{
      msg.className = 'msg ok';
      msg.textContent = '✓ Code created: ' + d.promo_code.code;
      msg.style.display = 'block';
      setTimeout(() => window.location.reload(), 1200);
    }} else {{
      msg.className = 'msg err';
      msg.textContent = d.error || 'Something went wrong.';
      msg.style.display = 'block';
    }}
  }} catch(e) {{
    msg.className = 'msg err';
    msg.textContent = 'Network error — try again.';
    msg.style.display = 'block';
  }}
  btn.disabled = false; btn.textContent = 'Generate Code';
}}
</script>
</body></html>"""

    return HTMLResponse(html)


# ── /admin/users — all workspaces + users + plan breakdown ────────────────────

@router.get("/admin/users", include_in_schema=False)
async def admin_users(request: Request):
    if not _check_admin_cookie(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    orgs, users, commit_counts, commit_funnel = (
        await get_all_organizations_admin(),
        await get_all_slack_users_admin(),
        await get_commitment_counts_by_org(),
        await get_commitment_funnel_by_org(),
    )

    # Build lookup: org_id → list of users
    users_by_org: dict[str, list[dict]] = {}
    for u in users:
        oid = str(u.get("org_id") or "")
        users_by_org.setdefault(oid, []).append(u)

    # Plan breakdown counts
    plan_counts: dict[str, int] = {"sandbox": 0, "professional": 0, "workspace": 0, "growth": 0}
    for o in orgs:
        pk = get_effective_plan(o)
        plan_counts[pk] = plan_counts.get(pk, 0) + 1

    total_orgs  = len(orgs)
    total_users = len(users)
    total_commits = sum(commit_counts.values())

    def parse_dt(raw: str):
        if not raw:
            return None
        try:
            return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return None

    now = datetime.now(timezone.utc)
    calendar_connected_orgs = 0
    captured_orgs = 0
    followed_up_orgs = 0
    retained_orgs = 0
    retention_eligible_orgs = 0

    for o in orgs:
        oid = str(o.get("id") or "")
        user_list = users_by_org.get(oid, [])
        funnel = commit_funnel.get(oid, {})
        if any(u.get("calendar_connected") for u in user_list):
            calendar_connected_orgs += 1
        if funnel.get("commit_count", 0) > 0:
            captured_orgs += 1
        if funnel.get("had_followup"):
            followed_up_orgs += 1

        installed_at = parse_dt(str(o.get("created_at") or ""))
        latest_commitment_at = parse_dt(str(funnel.get("latest_commitment_at") or ""))
        if installed_at and (now - installed_at).days >= 14:
            retention_eligible_orgs += 1
            if latest_commitment_at and latest_commitment_at >= (installed_at + timedelta(days=14)):
                retained_orgs += 1

    PLAN_COLORS = {
        "sandbox":      ("#475569", "#1e293b", "#334155"),   # (text, bg, border)
        "professional": ("#60a5fa", "#1e3a5f", "#2563eb"),
        "workspace":    ("#a78bfa", "#2d1b69", "#7c3aed"),
        "growth":       ("#34d399", "#052e16", "#059669"),
    }
    STATUS_COLORS = {
        "active":    ("#34d399", "#052e16"),
        "canceled":  ("#f87171", "#2d0a0a"),
        "past_due":  ("#fbbf24", "#2d1b00"),
        "trialing":  ("#60a5fa", "#1e3a5f"),
    }

    def plan_badge(plan_key: str) -> str:
        cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])
        tc, bg, bd = PLAN_COLORS.get(plan_key, PLAN_COLORS["sandbox"])
        return (
            f'<span style="background:{bg};color:{tc};border:1px solid {bd};'
            f'padding:2px 10px;border-radius:100px;font-size:.72rem;font-weight:700;'
            f'white-space:nowrap">{cfg["display_name"]}</span>'
        )

    def status_badge(status: str) -> str:
        status = (status or "active").lower()
        tc, bg = STATUS_COLORS.get(status, ("#94a3b8", "#1e293b"))
        return (
            f'<span style="background:{bg};color:{tc};border:1px solid {tc}44;'
            f'padding:2px 9px;border-radius:100px;font-size:.7rem;font-weight:600">{status}</span>'
        )

    def cal_badge(connected: bool) -> str:
        if connected:
            return '<span style="color:#34d399;font-size:.75rem;font-weight:600">✓ connected</span>'
        return '<span style="color:#475569;font-size:.75rem">— not connected</span>'

    def fmt_date(raw: str) -> str:
        try:
            return raw[:10] if raw else "—"
        except Exception:
            return "—"

    # Build org rows
    org_rows_html = ""
    for idx, o in enumerate(orgs):
        oid        = str(o.get("id") or "")
        name       = o.get("slack_team_name") or o.get("slack_team_id") or "Unknown"
        plan_key   = get_effective_plan(o)
        status     = o.get("plan_status") or "active"
        admin_em   = o.get("admin_email") or "—"
        created    = fmt_date(o.get("created_at", ""))
        user_list  = users_by_org.get(oid, [])
        ucount     = len(user_list)
        ccount     = commit_counts.get(oid, 0)
        cal_count  = sum(1 for u in user_list if u.get("calendar_connected"))

        user_rows = ""
        for u in user_list:
            uid   = u.get("slack_user_id", "")
            dname = u.get("display_name") or uid
            cal   = bool(u.get("calendar_connected"))
            joined = fmt_date(u.get("created_at", ""))
            user_rows += f"""
              <tr style="background:rgba(255,255,255,.012)">
                <td class="td" style="padding:10px 20px 10px 44px;font-size:.82rem;color:#94a3b8">
                  <span style="color:#f8fafc;font-weight:500">{_h(dname)}</span>
                  <span style="color:#334155;margin-left:8px;font-size:.72rem">{_h(uid)}</span>
                </td>
                <td class="td" style="font-size:.82rem">{cal_badge(cal)}</td>
                <td class="td tgray" style="font-size:.78rem">{joined}</td>
                <td class="td" colspan="3"></td>
              </tr>"""

        toggle_id = f"org-{idx}"
        org_rows_html += f"""
        <tr class="org-row" onclick="toggle('{toggle_id}')" style="cursor:pointer">
          <td class="td">
            <span style="color:#475569;font-size:.75rem;margin-right:6px" id="arr-{toggle_id}">▶</span>
            <strong style="color:#f8fafc">{_h(name)}</strong>
            <span style="color:#334155;font-size:.72rem;margin-left:6px">{_h(o.get('slack_team_id',''))}</span>
          </td>
          <td class="td">{plan_badge(plan_key)}</td>
          <td class="td">{status_badge(status)}</td>
          <td class="td"><strong style="color:#f8fafc">{ucount}</strong>
            {'<span style="color:#34d399;font-size:.75rem;margin-left:4px">(' + str(cal_count) + ' cal)</span>' if cal_count else ''}
          </td>
          <td class="td"><strong style="color:#818cf8">{ccount}</strong></td>
          <td class="td tgray" style="font-size:.8rem">{_h(admin_em)}</td>
          <td class="td tgray" style="font-size:.8rem">{created}</td>
        </tr>
        <tr id="{toggle_id}" style="display:none">
          <td colspan="7" style="padding:0;border-bottom:1px solid rgba(255,255,255,.06)">
            <table style="width:100%;border-collapse:collapse">
              <thead>
                <tr style="background:rgba(255,255,255,.02)">
                  <th style="padding:8px 44px;font-size:.68rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#334155;text-align:left">User</th>
                  <th style="padding:8px 20px;font-size:.68rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#334155;text-align:left">Calendar</th>
                  <th style="padding:8px 20px;font-size:.68rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#334155;text-align:left">Joined</th>
                  <th colspan="3"></th>
                </tr>
              </thead>
              <tbody>
                {user_rows if user_rows else '<tr><td colspan="6" style="padding:12px 44px;color:#334155;font-size:.82rem">No users yet</td></tr>'}
              </tbody>
            </table>
          </td>
        </tr>"""

    now_str = now.strftime("%d %b %Y, %H:%M UTC")
    calendar_pct = f"{(calendar_connected_orgs / total_orgs * 100):.0f}%" if total_orgs else "—"
    captured_pct = f"{(captured_orgs / total_orgs * 100):.0f}%" if total_orgs else "—"
    followup_pct = f"{(followed_up_orgs / total_orgs * 100):.0f}%" if total_orgs else "—"
    retained_pct = f"{(retained_orgs / retention_eligible_orgs * 100):.0f}%" if retention_eligible_orgs else "—"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Installs & Users — CC Admin</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet"/>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#05050f;color:#f8fafc;font-family:'Inter',sans-serif;min-height:100vh;-webkit-font-smoothing:antialiased}}
.page{{max-width:1200px;margin:0 auto;padding:40px 32px}}
.hd{{display:flex;align-items:center;justify-content:space-between;margin-bottom:40px;flex-wrap:wrap;gap:16px}}
.hd-left h1{{font-size:1.5rem;font-weight:800;letter-spacing:-.03em}}
.hd-left p{{font-size:.82rem;color:#475569;margin-top:3px}}
.hd-right{{display:flex;gap:10px}}
.btn-sm{{padding:7px 16px;border-radius:8px;font-size:.78rem;font-weight:600;text-decoration:none;border:1px solid rgba(255,255,255,.1);color:#94a3b8;background:rgba(255,255,255,.04)}}
.btn-sm:hover{{background:rgba(255,255,255,.08)}}
.stats{{display:grid;grid-template-columns:repeat(7,1fr);gap:12px;margin-bottom:32px}}
@media(max-width:900px){{.stats{{grid-template-columns:repeat(3,1fr)}}}}
@media(max-width:500px){{.stats{{grid-template-columns:repeat(2,1fr)}}}}
.stat{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:12px;padding:18px 16px}}
.stat-label{{font-size:.68rem;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#475569;margin-bottom:8px}}
.stat-val{{font-size:1.9rem;font-weight:900;letter-spacing:-.04em;line-height:1}}
.stat-sub{{font-size:.72rem;color:#475569;margin-top:4px}}
.funnel{{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin:-6px 0 32px}}
@media(max-width:900px){{.funnel{{grid-template-columns:repeat(2,1fr)}}}}
.funnel-card{{background:linear-gradient(180deg,rgba(99,102,241,.08),rgba(15,23,42,.55));border:1px solid rgba(99,102,241,.16);border-radius:12px;padding:18px 16px}}
.funnel-card .step{{font-size:.68rem;font-weight:700;text-transform:uppercase;letter-spacing:.12em;color:#818cf8;margin-bottom:8px}}
.funnel-card .num{{font-size:1.75rem;font-weight:900;letter-spacing:-.04em;line-height:1}}
.funnel-card .meta{{font-size:.74rem;color:#94a3b8;margin-top:6px;line-height:1.45}}
.c-blue{{color:#818cf8}}.c-green{{color:#34d399}}.c-violet{{color:#a78bfa}}.c-amber{{color:#fbbf24}}
.c-slate{{color:#94a3b8}}.c-sky{{color:#60a5fa}}.c-emerald{{color:#34d399}}
.table-card{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:14px;overflow:hidden}}
.table-head{{display:flex;align-items:center;justify-content:space-between;padding:16px 20px;border-bottom:1px solid rgba(255,255,255,.06)}}
.table-head span{{font-size:.8rem;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#475569}}
.table-head .count{{background:rgba(99,102,241,.15);color:#818cf8;font-size:.75rem;font-weight:700;padding:3px 10px;border-radius:100px;border:1px solid rgba(99,102,241,.2)}}
table{{width:100%;border-collapse:collapse}}
th{{padding:11px 20px;text-align:left;font-size:.68rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#334155;border-bottom:1px solid rgba(255,255,255,.05)}}
.td{{padding:13px 20px;font-size:.86rem;border-bottom:1px solid rgba(255,255,255,.04)}}
tr:last-child .td{{border-bottom:none}}
.org-row:hover .td{{background:rgba(255,255,255,.015)}}
.tgray{{color:#475569}}
.search-row{{display:flex;gap:10px;padding:12px 20px;border-bottom:1px solid rgba(255,255,255,.05)}}
#search{{flex:1;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.1);border-radius:8px;padding:8px 14px;color:#f8fafc;font-size:.86rem;font-family:'Inter',sans-serif;outline:none}}
#search:focus{{border-color:rgba(99,102,241,.5);background:rgba(99,102,241,.05)}}
#search::placeholder{{color:#334155}}
</style>
</head>
<body>
<div class="page">

  <div class="hd">
    <div class="hd-left">
      <h1>Installs &amp; Users</h1>
      <p>CommitmentCrawler · {now_str}</p>
    </div>
    <div class="hd-right">
      <a class="btn-sm" href="/admin/users">Refresh</a>
      <a class="btn-sm" href="/admin">← Traffic</a>
      <a class="btn-sm" href="/admin/monitor">Monitor</a>
    </div>
  </div>

  <!-- Summary stats -->
  <div class="stats">
    <div class="stat">
      <div class="stat-label">Workspaces</div>
      <div class="stat-val c-blue">{total_orgs}</div>
      <div class="stat-sub">total installs</div>
    </div>
    <div class="stat">
      <div class="stat-label">Slack users</div>
      <div class="stat-val c-green">{total_users}</div>
      <div class="stat-sub">across all orgs</div>
    </div>
    <div class="stat">
      <div class="stat-label">Commitments</div>
      <div class="stat-val c-violet">{total_commits:,}</div>
      <div class="stat-sub">all time</div>
    </div>
    <div class="stat">
      <div class="stat-label">Sandbox</div>
      <div class="stat-val c-slate">{plan_counts.get('sandbox', 0)}</div>
      <div class="stat-sub">workspaces</div>
    </div>
    <div class="stat">
      <div class="stat-label">Professional</div>
      <div class="stat-val c-sky">{plan_counts.get('professional', 0)}</div>
      <div class="stat-sub">workspaces</div>
    </div>
    <div class="stat">
      <div class="stat-label">Workspace</div>
      <div class="stat-val c-violet">{plan_counts.get('workspace', 0)}</div>
      <div class="stat-sub">workspaces</div>
    </div>
    <div class="stat">
      <div class="stat-label">Growth</div>
      <div class="stat-val c-emerald">{plan_counts.get('growth', 0)}</div>
      <div class="stat-sub">workspaces</div>
    </div>
  </div>

  <div class="funnel">
    <div class="funnel-card">
      <div class="step">Install</div>
      <div class="num c-blue">{total_orgs}</div>
      <div class="meta">Total Slack workspace installs.</div>
    </div>
    <div class="funnel-card">
      <div class="step">Calendar Connect</div>
      <div class="num c-green">{calendar_connected_orgs}</div>
      <div class="meta">{calendar_pct} of installs have at least one connected Google Calendar.</div>
    </div>
    <div class="funnel-card">
      <div class="step">First Commitment</div>
      <div class="num c-violet">{captured_orgs}</div>
      <div class="meta">{captured_pct} of installs have captured at least one commitment.</div>
    </div>
    <div class="funnel-card">
      <div class="step">First Follow-up</div>
      <div class="num c-amber">{followed_up_orgs}</div>
      <div class="meta">{followup_pct} of installs have reached at least one reminder or accountability nudge.</div>
    </div>
    <div class="funnel-card">
      <div class="step">Retained Org</div>
      <div class="num c-sky">{retained_orgs}</div>
      <div class="meta">{retained_pct} of eligible orgs reused the product 14+ days after install.</div>
    </div>
  </div>

  <!-- Org table -->
  <div class="table-card">
    <div class="table-head">
      <span>All workspaces</span>
      <span class="count">{total_orgs} total</span>
    </div>
    <div class="search-row">
      <input id="search" type="text" placeholder="Search workspace name, email, plan…" oninput="filterRows(this.value)"/>
    </div>
    <table id="orgs-table">
      <thead>
        <tr>
          <th>Workspace</th>
          <th>Plan</th>
          <th>Status</th>
          <th>Users</th>
          <th>Commits</th>
          <th>Admin email</th>
          <th>Installed</th>
        </tr>
      </thead>
      <tbody id="orgs-tbody">
        {org_rows_html if org_rows_html else '<tr><td class="td" colspan="7" style="text-align:center;color:#475569;padding:40px">No workspaces yet.</td></tr>'}
      </tbody>
    </table>
  </div>

</div>
<script>
function toggle(id) {{
  const el = document.getElementById(id);
  const arr = document.getElementById('arr-' + id);
  const open = el.style.display === 'table-row';
  el.style.display = open ? 'none' : 'table-row';
  if (arr) arr.textContent = open ? '▶' : '▼';
}}

function filterRows(q) {{
  q = q.toLowerCase().trim();
  const rows = document.querySelectorAll('#orgs-tbody tr.org-row');
  rows.forEach(row => {{
    const text = row.textContent.toLowerCase();
    const show = !q || text.includes(q);
    row.style.display = show ? '' : 'none';
    // also hide the user-detail row
    const next = row.nextElementSibling;
    if (next && !next.classList.contains('org-row')) {{
      next.style.display = 'none'; // always collapse on filter
    }}
  }});
}}
</script>
</body>
</html>"""

    return HTMLResponse(html)
