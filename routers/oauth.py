"""
routers/oauth.py — Three endpoints that handle identity and monitoring.

GET  /oauth/callback              Admin installs the Slack app → org registered
GET  /connect-calendar            Employee links Google Calendar via Composio OAuth
GET  /connect-calendar/callback   Composio redirects here after user authorises
GET  /dashboard/{team_id}         Admin monitoring dashboard (HTML)
"""
import asyncio
import httpx
import logfire
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse

from config import settings
from db.client import (
    upsert_organization,
    get_org_by_team_id,
    get_user,
    mark_calendar_connected,
    get_org_weekly_stats,
    get_all_org_user_ids,
    get_unblocked_confirmed_commitments,
)
from services.onboarder import send_admin_welcome_dm

router = APIRouter(tags=["oauth"])


# ── Slack app install ──────────────────────────────────────────────────────────

@router.get("/oauth/callback", summary="Slack OAuth install callback")
async def slack_oauth_callback(request: Request):
    """
    Slack redirects here after an admin clicks "Add to Slack" and authorises.
    We exchange the code for a bot token and register the organisation.
    """
    code = request.query_params.get("code")
    error = request.query_params.get("error")

    if error or not code:
        raise HTTPException(status_code=400, detail=f"Slack OAuth error: {error or 'no code'}")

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
        await send_admin_welcome_dm(
            admin_user_id=admin_id,
            team_name=team_name,
            bot_token=bot_token,
        )
        logfire.info("Org registered", team=team_name, org_id=org_id)

    return HTMLResponse(content=_success_page(team_name), status_code=200)


# ── Employee Google Calendar connect ─────────────────────────────────────────

@router.get("/connect-calendar", summary="Employee Google Calendar OAuth")
async def connect_calendar(user: str, org: str):
    """
    The employee clicks "Connect Google Calendar" in their onboarding DM.

    Flow:
      1. We build a unique entity_id for this user (slack_USERID_TEAMID)
      2. We ask Composio to initiate a Google Calendar OAuth connection for that entity
      3. Composio gives us a Google OAuth URL — we redirect the employee there
      4. Employee clicks "Allow" on Google's screen (30 seconds)
      5. Google redirects back to Composio, then Composio calls our /callback
      6. We mark the user as calendar_connected=True in the DB
      7. Every future 👍 tap creates a calendar event on THEIR personal calendar
    """
    if not user or not org:
        raise HTTPException(status_code=400, detail="Missing user or org parameter")

    if not settings.composio_api_key:
        raise HTTPException(status_code=503, detail="Calendar integration not configured yet.")

    entity_id = f"slack_{user}_{org}"
    redirect_url = f"{settings.app_base_url}/connect-calendar/callback?user={user}&org={org}"

    try:
        # Composio SDK is synchronous — run in thread pool so we don't block FastAPI
        from composio import Composio

        def _initiate():
            client = Composio(api_key=settings.composio_api_key)

            # Find the Google Calendar auth config
            configs = client.auth_configs.list(toolkit_slug="googlecalendar")
            if not configs.items:
                raise ValueError(
                    "No Google Calendar auth config found. "
                    "Visit app.composio.dev → Integrations → Google Calendar to enable it."
                )
            auth_config_id = configs.items[0].id

            # Create an OAuth link for this user and redirect them to Google
            conn_request = client.connected_accounts.link(
                user_id=entity_id,
                auth_config_id=auth_config_id,
                callback_url=redirect_url,
                allow_multiple=True,
            )
            return conn_request.redirect_url

        oauth_url = await asyncio.get_event_loop().run_in_executor(None, _initiate)
        logfire.info("Calendar OAuth initiated", user=user, org=org, entity=entity_id)
        return RedirectResponse(url=oauth_url)

    except Exception as exc:
        print(f"[calendar-oauth] Composio initiation failed: {exc}")
        logfire.error("Composio OAuth failed", user=user, error=str(exc))
        raise HTTPException(status_code=500, detail="Could not initiate calendar connection. Please try again.")


@router.get("/connect-calendar/callback", summary="Google Calendar OAuth callback")
async def connect_calendar_callback(user: str, org: str):
    """
    Composio calls this after the employee authorises Google Calendar access.
    We mark the user as calendar-connected in the DB.
    """
    org_record = await get_org_by_team_id(org)
    if not org_record:
        raise HTTPException(status_code=404, detail="Organisation not found")

    entity_id = f"slack_{user}_{org}"
    await mark_calendar_connected(
        slack_user_id=user,
        org_id=org_record["id"],
        composio_entity_id=entity_id,
    )
    logfire.info("Calendar connected", user=user, org=org)

    # Retroactively block any commitments confirmed before calendar was connected
    pending = await get_unblocked_confirmed_commitments(user, org_record["id"])
    if pending:
        from services.calendar import schedule_commitment_block
        print(f"[calendar-callback] Blocking {len(pending)} unblocked commitment(s) for {user}")
        for record in pending:
            if record.id:
                await schedule_commitment_block(
                    record_id=record.id,
                    user_id=user,
                    entity_id=entity_id,
                    bot_token=org_record.get("bot_token", ""),
                )

    return HTMLResponse(content=_calendar_success_page(), status_code=200)


# ── Admin dashboard ────────────────────────────────────────────────────────────

@router.get("/dashboard/{team_id}", response_class=HTMLResponse, summary="Admin monitoring dashboard")
async def admin_dashboard(team_id: str, token: str = ""):
    """
    HTML dashboard for org admins. Scoped strictly to their team_id.
    Protected by a simple token param (set DASHBOARD_TOKEN in .env).
    For production, replace with proper auth (e.g. Slack SSO).
    """
    if settings.dashboard_token and token != settings.dashboard_token:
        raise HTTPException(status_code=403, detail="Invalid dashboard token")

    org = await get_org_by_team_id(team_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organisation not found")

    rows = await get_org_weekly_stats(org["id"])
    html = _render_dashboard(org, rows)
    return HTMLResponse(content=html)


# ── HTML helpers ──────────────────────────────────────────────────────────────

def _success_page(team_name: str) -> str:
    return f"""<!DOCTYPE html><html><head><title>Commitment Crawler</title>
<style>body{{font-family:-apple-system,sans-serif;display:flex;align-items:center;
justify-content:center;min-height:100vh;margin:0;background:#f8fafc;}}
.card{{background:white;border-radius:16px;padding:48px;text-align:center;
box-shadow:0 4px 24px rgba(0,0,0,0.08);max-width:440px;}}
h1{{color:#111;font-size:24px;margin-bottom:12px;}}
p{{color:#555;font-size:15px;line-height:1.6;}}
.emoji{{font-size:48px;margin-bottom:16px;}}</style></head>
<body><div class="card"><div class="emoji">🎉</div>
<h1>You're all set, {team_name}!</h1>
<p>Commitment Crawler is now active in your Slack workspace.<br><br>
Check your DMs — I've sent you a quick setup message.<br>
Your team will be onboarded automatically as commitments are detected.</p>
</div></body></html>"""


def _calendar_success_page() -> str:
    return """<!DOCTYPE html><html><head><title>Calendar Connected</title>
<style>body{font-family:-apple-system,sans-serif;display:flex;align-items:center;
justify-content:center;min-height:100vh;margin:0;background:#f0fdf4;}
.card{background:white;border-radius:16px;padding:48px;text-align:center;
box-shadow:0 4px 24px rgba(0,0,0,0.08);max-width:440px;}
h1{color:#111;font-size:24px;margin-bottom:12px;}
p{color:#555;font-size:15px;line-height:1.6;}
.emoji{font-size:48px;margin-bottom:16px;}</style></head>
<body><div class="card"><div class="emoji">📅</div>
<h1>Calendar connected!</h1>
<p>From now on, every commitment you make in Slack will automatically
get a calendar block — no effort needed on your part.<br><br>
You can close this tab and go back to Slack.</p>
</div></body></html>"""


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
        open_list = ", ".join(stats["open"][:3]) or "—"
        rows_html += f"""<tr>
            <td>{uid}</td><td>{t}</td><td>{c}</td>
            <td><span style="background:{bg};color:{color};padding:2px 10px;border-radius:20px;font-weight:700;font-size:12px;">{pct}%</span></td>
            <td style="color:#6b7280;font-size:12px;">{open_list}</td></tr>"""

    week = datetime.now(timezone.utc).strftime("Week of %b %d, %Y")

    return f"""<!DOCTYPE html><html><head><title>{org['slack_team_name']} — Commitment Crawler</title>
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
  <h1>⚙️ Commitment Crawler — {org['slack_team_name']}</h1>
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
