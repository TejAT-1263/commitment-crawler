"""
routers/oauth.py — Three endpoints that handle identity and monitoring.

GET  /oauth/callback              Admin installs the Slack app → org registered
GET  /connect-calendar            Employee links Google Calendar via OAuth
GET  /connect-calendar/callback   Google redirects here after user authorises
GET  /dashboard/{team_id}         Admin monitoring dashboard (HTML)
"""
import asyncio
import html
import httpx
import logfire
from urllib.parse import urlencode
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse

from config import settings
from security import verify_calendar_token, decode_calendar_token
from db.client import (
    upsert_organization,
    get_org_by_team_id,
    get_user,
    mark_calendar_connected,
    save_google_tokens,
    get_org_weekly_stats,
    get_all_org_user_ids,
    get_unblocked_confirmed_commitments,
    count_calendar_blocks_this_month,
    link_org_to_auth_user,
    get_app_user_by_id,
    get_effective_plan,
    PLAN_CONFIG,
)
from services.onboarder import send_admin_welcome_dm, send_calendar_connected_dm

router = APIRouter(tags=["oauth"])


# ── Slack app install ──────────────────────────────────────────────────────────

@router.get("/oauth/callback", summary="Slack OAuth install callback")
async def slack_oauth_callback(request: Request):
    """
    Slack redirects here after an admin clicks "Add to Slack" and authorises.
    We exchange the code for a bot token and register the organisation.
    Requires a valid logged-in user ID in the `state` param — installs
    from unknown/unauthenticated sources are rejected.
    """
    code  = request.query_params.get("code")
    error = request.query_params.get("error")
    state = request.query_params.get("state", "")   # must be a valid app_users UUID

    if error or not code:
        raise HTTPException(status_code=400, detail=f"Slack OAuth error: {error or 'no code'}")

    # Verify state is a valid UUID belonging to a real logged-in user
    import re as _re
    _UUID_RE = _re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', _re.I)
    if not state or not _UUID_RE.match(state):
        return HTMLResponse(_install_rejected_page("You must be signed in to add Commitment Crawler to Slack. Please sign in at commitmentcrawler.com/auth first."), status_code=401)

    auth_user = await get_app_user_by_id(state)
    if not auth_user:
        return HTMLResponse(_install_rejected_page("Your session is invalid or expired. Please sign in again at commitmentcrawler.com/auth."), status_code=401)

    # Exchange code for token
    async with httpx.AsyncClient() as http:
        resp = await http.post(
            "https://slack.com/api/oauth.v2.access",
            data={
                "client_id": settings.slack_client_id,
                "client_secret": settings.slack_client_secret,
                "code": code,
                "redirect_uri": f"{settings.app_base_url}/oauth/callback",
            },
        )
    data = resp.json()

    if not data.get("ok"):
        logfire.error("Slack OAuth token exchange failed", error=data.get("error"))
        raise HTTPException(status_code=400, detail=f"Slack error: {data.get('error')}")

    team_id   = data["team"]["id"]
    team_name = data["team"]["name"]
    bot_token = data["access_token"]
    admin_id  = data.get("authed_user", {}).get("id", "")

    with logfire.span("register_org", team=team_name):
        org_id = await upsert_organization(
            slack_team_id=team_id,
            slack_team_name=team_name,
            bot_token=bot_token,
            admin_slack_user_id=admin_id,
        )

    if org_id:
        # Fetch org plan so the welcome DM is honest about what's available
        fresh_org = await get_org_by_team_id(team_id)
        org_plan = fresh_org.get("plan", "sandbox") if fresh_org else "sandbox"
        await send_admin_welcome_dm(
            admin_user_id=admin_id,
            team_name=team_name,
            bot_token=bot_token,
            team_id=team_id,
            plan=org_plan,
        )
        logfire.info("Org registered", team=team_name, org_id=org_id)

        # auth_user is guaranteed valid at this point (checked at top of handler)
        await link_org_to_auth_user(org_id, state, admin_email=auth_user.get("email", ""))
        logfire.info("Org linked to auth user", org_id=org_id, user_id=state)

    return HTMLResponse(content=_success_page(team_name, plan=org_plan), status_code=200)


# ── Employee Google Calendar connect ─────────────────────────────────────────

def _google_oauth_url(state: str, redirect_uri: str) -> str:
    """Build the Google OAuth consent URL."""
    params = {
        "client_id":     settings.google_client_id,
        "redirect_uri":  redirect_uri,
        "response_type": "code",
        "scope":         "https://www.googleapis.com/auth/calendar.events",
        "access_type":   "offline",
        "prompt":        "consent",  # always ask so we get a refresh_token
        "state":         state,
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)


def _base_url() -> str:
    """Return app base URL with https:// prefix."""
    base = settings.app_base_url
    if not base.startswith("http"):
        base = "https://" + base
    return base.rstrip("/")


@router.get("/connect-calendar", summary="Employee Google Calendar OAuth")
async def connect_calendar(token: str, user: str = "", org: str = ""):
    """
    Employee clicks "Connect Google Calendar" in their Slack DM.
    URL: /connect-calendar?token=TOKEN  (token encodes user+org+expiry, no & needed)
    Redirects to Google's OAuth consent screen.
    """
    decoded = decode_calendar_token(token)
    if decoded:
        user, org = decoded
    elif not user or not org:
        raise HTTPException(status_code=400, detail="Missing or invalid token")

    if not verify_calendar_token(token, user, org):
        raise HTTPException(status_code=403, detail="Invalid or expired calendar link. Please request a new one from Slack.")

    org_record = await get_org_by_team_id(org)
    if not org_record:
        raise HTTPException(status_code=404, detail="Organisation not found")

    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(status_code=503, detail="Calendar integration not configured yet.")

    redirect_uri = f"{_base_url()}/connect-calendar/callback"
    auth_url = _google_oauth_url(state=token, redirect_uri=redirect_uri)
    logfire.info("Calendar OAuth initiated", user=user, org=org)
    return RedirectResponse(url=auth_url)


@router.get("/connect-calendar/callback", summary="Google Calendar OAuth callback")
async def connect_calendar_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    """
    Google redirects here after the employee authorises Calendar access.
    Exchanges code for tokens, stores them, marks user as connected.
    """
    if error:
        raise HTTPException(status_code=400, detail=f"Google OAuth error: {error}")
    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing code or state")

    # Recover user + org from the signed state token
    decoded = decode_calendar_token(state)
    if not decoded:
        raise HTTPException(status_code=403, detail="Invalid or expired state token")
    user, org = decoded

    org_record = await get_org_by_team_id(org)
    if not org_record:
        raise HTTPException(status_code=404, detail="Organisation not found")

    redirect_uri = f"{_base_url()}/connect-calendar/callback"

    # Exchange auth code for access + refresh tokens
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code":          code,
                    "client_id":     settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                    "redirect_uri":  redirect_uri,
                    "grant_type":    "authorization_code",
                },
            )
            resp.raise_for_status()
            tokens = resp.json()
    except Exception as exc:
        print(f"[calendar-callback] token exchange failed: {exc}")
        logfire.error("Google token exchange failed", user=user, error=str(exc))
        raise HTTPException(status_code=500, detail="Could not exchange auth code. Please try again.")

    access_token  = tokens.get("access_token", "")
    refresh_token = tokens.get("refresh_token", "")
    if not access_token or not refresh_token:
        raise HTTPException(status_code=500, detail="Google did not return a refresh token. Please try connecting again.")

    from datetime import datetime, timezone, timedelta
    expiry = datetime.now(timezone.utc) + timedelta(seconds=tokens.get("expires_in", 3600))

    await save_google_tokens(
        user_id=user,
        org_id=org_record["id"],
        access_token=access_token,
        refresh_token=refresh_token,
        token_expiry=expiry,
    )
    await mark_calendar_connected(slack_user_id=user, org_id=org_record["id"])
    logfire.info("Calendar connected via Google OAuth", user=user, org=org)

    bot_token = org_record.get("bot_token", "")

    # Retroactively block any commitments confirmed before calendar was connected.
    # Applies to paid plans AND sandbox users who still have free slots.
    plan_key = get_effective_plan(org_record)
    plan_cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])
    _FREE = 10
    blocks_used = 0
    if not plan_cfg["calendar_blocking"]:
        blocks_used = await count_calendar_blocks_this_month(user, org_record["id"])

    # On paid plan → always block; on sandbox → only if free slots remain
    should_retroblock = plan_cfg["calendar_blocking"] or blocks_used < _FREE
    blocked_tasks: list[str] = []

    if should_retroblock and bot_token:
        pending = await get_unblocked_confirmed_commitments(user, org_record["id"])
        if pending:
            from services.calendar import schedule_commitment_block
            # Sandbox: cap at remaining free slots so we don't exceed the 10-block limit
            if not plan_cfg["calendar_blocking"]:
                pending = pending[: _FREE - blocks_used]
            print(f"[calendar-callback] Blocking {len(pending)} pending commitment(s) for {user}")
            for record in pending:
                if record.id:
                    event_id = await schedule_commitment_block(
                        record_id=record.id,
                        user_id=user,
                        bot_token=bot_token,
                    )
                    if event_id and record.task_summary:
                        blocked_tasks.append(record.task_summary)

    if bot_token:
        await send_calendar_connected_dm(
            user_id=user, bot_token=bot_token, blocked_tasks=blocked_tasks
        )

    return HTMLResponse(content=_calendar_success_page(), status_code=200)


# ── Admin dashboard ────────────────────────────────────────────────────────────

@router.get("/dashboard/{team_id}", response_class=HTMLResponse, summary="Admin monitoring dashboard")
async def admin_dashboard(request: Request, team_id: str):
    """
    HTML dashboard for org admins. Protected by the admin session cookie
    (same login as /admin). Only platform owners listed in SUPERADMIN_EMAILS
    (or legacy ADMIN_EMAILS) can access.
    """
    from routers.admin import _check_admin_cookie
    if not _check_admin_cookie(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    org = await get_org_by_team_id(team_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organisation not found")

    rows = await get_org_weekly_stats(org["id"])
    html = _render_dashboard(org, rows)
    return HTMLResponse(content=html)


# ── HTML helpers ──────────────────────────────────────────────────────────────

def _install_rejected_page(reason: str) -> str:
    return f"""<!DOCTYPE html><html lang="en"><head>
<meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Sign in required — Commitment Crawler</title>
<link rel="icon" href="/favicon.ico" sizes="any"/>
<link rel="icon" type="image/png" sizes="48x48" href="/static/favicon-48.png"/>
<link rel="icon" type="image/png" sizes="96x96" href="/static/favicon-96.png"/>
<link rel="icon" type="image/png" sizes="192x192" href="/static/favicon-192.png"/>
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png"/>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#f8faff;font-family:'Inter',system-ui,sans-serif;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;color:#0f172a;-webkit-font-smoothing:antialiased;text-align:center}}
.card{{background:#fff;border:1px solid #e2e8f0;border-radius:20px;padding:48px 40px;max-width:420px;width:100%;box-shadow:0 20px 60px rgba(79,70,229,.08)}}
.icon{{font-size:2.5rem;margin-bottom:16px}}
h1{{font-size:1.3rem;font-weight:800;margin-bottom:10px;letter-spacing:-.03em}}
p{{font-size:.88rem;color:#64748b;line-height:1.6;margin-bottom:28px}}
a{{display:inline-block;padding:12px 28px;background:#4f46e5;color:#fff;border-radius:10px;text-decoration:none;font-weight:700;font-size:.92rem}}
a:hover{{background:#4338ca}}
</style></head><body>
<div class="card">
  <div class="icon">🔒</div>
  <h1>Sign in required</h1>
  <p>{reason}</p>
  <a href="/auth">Sign in to Commitment Crawler →</a>
</div></body></html>"""


def _success_page(team_name: str, plan: str = "sandbox") -> str:
    import html as html_lib
    safe_name = html_lib.escape(team_name)
    is_paid = plan not in ("sandbox", "")
    step3 = (
        "<span>Every Sunday your team gets a personal integrity score. You get the full org view in your dashboard.</span>"
        if is_paid else
        "<span>Upgrade your plan to unlock calendar blocking, integrity scores, and admin insights — <a href='/app' style='color:#4f46e5'>open your dashboard →</a></span>"
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Commitment Crawler — Installation complete</title>
<link rel="icon" href="/favicon.ico" sizes="any"/>
<link rel="icon" type="image/png" sizes="48x48" href="/static/favicon-48.png"/>
<link rel="icon" type="image/png" sizes="96x96" href="/static/favicon-96.png"/>
<link rel="icon" type="image/png" sizes="192x192" href="/static/favicon-192.png"/>
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png"/>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&display=swap" rel="stylesheet"/>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:'Inter',system-ui,sans-serif;background:#f8faff;color:#0f172a;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;-webkit-font-smoothing:antialiased}}
.card{{background:#fff;border:1px solid #e2e8f0;border-radius:20px;padding:52px 48px;text-align:center;max-width:480px;width:100%;box-shadow:0 20px 60px rgba(79,70,229,.08)}}
h1{{font-size:1.7rem;font-weight:800;letter-spacing:-.03em;margin-bottom:12px}}
p{{color:#64748b;font-size:.97rem;line-height:1.7;margin-bottom:20px}}
.steps{{text-align:left;background:#f8faff;border:1px solid #e2e8f0;border-radius:12px;padding:20px 24px;margin:24px 0}}
.step{{display:flex;gap:12px;margin-bottom:14px;font-size:.9rem;color:#475569}}
.step:last-child{{margin-bottom:0}}
.step-num{{width:22px;height:22px;border-radius:50%;background:#eef2ff;border:1px solid #c7d2fe;color:#4f46e5;font-size:.75rem;font-weight:700;display:flex;align-items:center;justify-content:center;flex-shrink:0;margin-top:1px}}
.btn-row{{display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:20px}}
.btn{{display:inline-block;background:#4f46e5;color:#fff;font-weight:700;font-size:.9rem;padding:11px 24px;border-radius:8px;text-decoration:none;cursor:pointer;border:none;font-family:inherit}}
.btn:hover{{background:#4338ca}}
.btn-outline{{background:#fff;border:1.5px solid #e2e8f0;color:#475569;text-decoration:none;display:inline-block;font-weight:600;font-size:.9rem;padding:11px 24px;border-radius:8px}}
.btn-outline:hover{{border-color:#4f46e5;color:#4f46e5}}
</style></head>
<body><div class="card">
<img src="/static/logo.png" alt="Commitment Crawler" style="height:52px;margin:0 auto 24px;display:block"/>
<h1>You're all set, {safe_name}!</h1>
<p>Commitment Crawler is live in your workspace. Check your Slack DMs — I've sent you the setup guide.</p>
<div class="steps">
  <div class="step"><span class="step-num">1</span><span>Go to each channel you want monitored → type <strong style="color:#0f172a">/invite @CommitmentCrawler</strong></span></div>
  <div class="step"><span class="step-num">2</span><span>Your team gets a private DM the first time the bot detects their commitment — they can connect Google Calendar then.</span></div>
  <div class="step"><span class="step-num">3</span>{step3}</div>
</div>
<div class="btn-row">
  <button onclick="openSlack()" class="btn">Open Slack</button>
  <a href="{settings.app_base_url}/app" class="btn-outline">Your Dashboard →</a>
</div>
<p style="margin-top:14px;font-size:.82rem;color:#94a3b8">
  If Slack doesn't open, <a href="https://app.slack.com" style="color:#4f46e5">open it in your browser →</a>
</p>
</div>
<script>
function openSlack(){{window.location.href='slack://open';setTimeout(function(){{window.location.href='https://app.slack.com'}},1500);}}
window.addEventListener('load',function(){{setTimeout(function(){{window.location.href='slack://open'}},800);}});
</script>
</body></html>"""


def _calendar_success_page() -> str:
    return """<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Calendar Connected — Commitment Crawler</title>
<link rel="icon" href="/favicon.ico" sizes="any"/>
<link rel="icon" type="image/png" sizes="48x48" href="/static/favicon-48.png"/>
<link rel="icon" type="image/png" sizes="96x96" href="/static/favicon-96.png"/>
<link rel="icon" type="image/png" sizes="192x192" href="/static/favicon-192.png"/>
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png"/>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&display=swap" rel="stylesheet"/>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'Inter',system-ui,sans-serif;background:#f8faff;color:#0f172a;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;-webkit-font-smoothing:antialiased}
.card{background:#fff;border:1px solid #e2e8f0;border-radius:20px;padding:52px 48px;text-align:center;max-width:440px;width:100%;box-shadow:0 20px 60px rgba(79,70,229,.08)}
.logo{height:48px;margin:0 auto 20px;display:block}
.check{width:56px;height:56px;border-radius:50%;background:#dcfce7;border:1px solid #bbf7d0;display:flex;align-items:center;justify-content:center;margin:0 auto 24px}
h1{font-size:1.7rem;font-weight:800;letter-spacing:-.03em;margin-bottom:12px}
p{color:#64748b;font-size:.97rem;line-height:1.7;margin-bottom:20px}
.detail{background:#f0fdf4;border:1px solid #bbf7d0;border-radius:10px;padding:14px 18px;margin:20px 0;font-size:.87rem;color:#059669;text-align:left}
.btn{display:inline-block;background:#4f46e5;color:#fff;font-weight:700;font-size:.9rem;padding:11px 24px;border-radius:8px;text-decoration:none;margin-top:8px}
.btn:hover{background:#4338ca}
</style></head>
<body><div class="card">
<img src="/static/logo.png" alt="Commitment Crawler" class="logo"/>
<div class="check"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#10b981" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg></div>
<h1>Google Calendar connected!</h1>
<p>Every commitment you confirm in Slack will now automatically get a focus block on your calendar.</p>
<div class="detail">
  Any commitments you've already confirmed have been retroactively scheduled too.<br/>
  Check your Slack DMs for a confirmation.
</div>
<button onclick="openSlack()" class="btn">Open Slack</button>
<p style="margin-top:14px;font-size:.82rem;color:#94a3b8">
  If Slack doesn't open, <a href="https://app.slack.com" style="color:#4f46e5">open it in your browser →</a>
</p>
</div>
<script>
function openSlack(){
  window.location.href='slack://open';
  setTimeout(function(){window.location.href='https://app.slack.com'},1500);
}
window.addEventListener('load',function(){
  setTimeout(function(){window.location.href='slack://open'},800);
});
</script>
</body></html>"""


def _render_dashboard(org: dict, rows: list[dict]) -> str:
    """Render the admin monitoring dashboard as a self-contained HTML page."""
    from collections import defaultdict
    from datetime import datetime, timezone

    # Aggregate per-user stats
    user_stats: dict = defaultdict(lambda: {"total": 0, "completed": 0, "open": []})
    for row in rows:
        uid = row["user_id"]
        user_stats[uid]["total"] += 1
        if row.get("completed"):
            user_stats[uid]["completed"] += 1
        else:
            user_stats[uid]["open"].append(row.get("task_summary", ""))

    total_all = sum(u["total"] for u in user_stats.values())
    completed_all = sum(u["completed"] for u in user_stats.values())
    score_all = round((completed_all / total_all * 100) if total_all else 100)
    open_all = total_all - completed_all

    rows_html = ""
    for uid, stats in sorted(user_stats.items(), key=lambda x: -x[1]["total"]):
        t = stats["total"]
        c = stats["completed"]
        pct = round((c / t * 100) if t else 100)
        color = "#15803d" if pct >= 90 else "#92400e" if pct >= 70 else "#dc2626"
        bg = "#dcfce7" if pct >= 90 else "#fef9c3" if pct >= 70 else "#fee2e2"
        open_list = html.escape(", ".join(stats["open"][:3]) or "—")
        rows_html += f"""<tr>
            <td>{html.escape(uid)}</td><td>{t}</td><td>{c}</td>
            <td><span style="background:{bg};color:{color};padding:2px 10px;border-radius:20px;font-weight:700;font-size:12px;">{pct}%</span></td>
            <td style="color:#6b7280;font-size:12px;">{open_list}</td></tr>"""

    week = datetime.now(timezone.utc).strftime("Week of %b %d, %Y")
    team_name = html.escape(org["slack_team_name"])

    return f"""<!DOCTYPE html><html><head><title>{team_name} — Commitment Crawler</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{{box-sizing:border-box;margin:0;padding:0;}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#f8fafc;color:#111;}}
.header{{background:#1e293b;color:white;padding:20px 32px;display:flex;justify-content:space-between;align-items:center;}}
.header h1{{font-size:18px;font-weight:700;}}
.header span{{font-size:12px;color:#94a3b8;}}
.body{{padding:24px 32px;max-width:1000px;margin:0 auto;}}
.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-bottom:24px;}}
.stat{{background:white;border:1px solid #e5e7eb;border-radius:10px;padding:16px;text-align:center;}}
.stat .num{{font-size:28px;font-weight:700;color:#111;}}
.stat .lbl{{font-size:11px;color:#6b7280;margin-top:4px;text-transform:uppercase;letter-spacing:.05em;}}
.stat.g .num{{color:#059669;}} .stat.y .num{{color:#d97706;}} .stat.r .num{{color:#dc2626;}}
table{{width:100%;border-collapse:collapse;background:white;border:1px solid #e5e7eb;border-radius:10px;overflow:hidden;}}
th{{background:#f3f4f6;padding:10px 14px;text-align:left;font-size:11px;font-weight:700;color:#374151;text-transform:uppercase;letter-spacing:.05em;}}
td{{padding:10px 14px;border-top:1px solid #f3f4f6;font-size:13px;}}
tr:hover td{{background:#fafafa;}}
h2{{font-size:15px;font-weight:700;margin-bottom:12px;color:#374151;}}
</style></head>
<body>
<div class="header">
  <h1>⚙️ Commitment Crawler — {team_name}</h1>
  <span>{week}</span>
</div>
<div class="body">
  <div class="stats">
    <div class="stat"><div class="num">{total_all}</div><div class="lbl">Commitments detected</div></div>
    <div class="stat g"><div class="num">{score_all}%</div><div class="lbl">Team integrity score</div></div>
    <div class="stat y"><div class="num">{open_all}</div><div class="lbl">Open loops</div></div>
    <div class="stat r"><div class="num">{len(user_stats)}</div><div class="lbl">Active members</div></div>
  </div>
  <h2>Member breakdown</h2>
  <table>
    <tr><th>Slack User ID</th><th>Commitments</th><th>Completed</th><th>Integrity</th><th>Open loops</th></tr>
    {rows_html}
  </table>
</div></body></html>"""
