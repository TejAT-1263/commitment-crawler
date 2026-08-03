"""
routers/pages.py — Static HTML pages.

Public:  /privacy  /terms  /security  /support  /static/logo.svg
"""
import os
from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

router = APIRouter(tags=["pages"])

STATIC = os.path.join(os.path.dirname(__file__), "..", "static")


def _page(filename: str):
    path = os.path.join(STATIC, filename)
    if os.path.exists(path):
        return FileResponse(path, media_type="text/html")
    return HTMLResponse("<h1>Page not found</h1>", status_code=404)


@router.get("/static/logo.svg", include_in_schema=False)
async def logo():
    path = os.path.join(STATIC, "logo.svg")
    if os.path.exists(path):
        return FileResponse(path, media_type="image/svg+xml")
    return HTMLResponse("", status_code=404)

@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap():
    return FileResponse(os.path.join(STATIC, "sitemap.xml"), media_type="application/xml")

@router.get("/robots.txt", include_in_schema=False)
async def robots():
    return FileResponse(os.path.join(STATIC, "robots.txt"), media_type="text/plain")

@router.get("/llms.txt", include_in_schema=False)
async def llms():
    return FileResponse(os.path.join(STATIC, "llms.txt"), media_type="text/plain")

@router.get("/.well-known/security.txt", include_in_schema=False)
async def well_known_security():
    return FileResponse(os.path.join(STATIC, "well-known-security.txt"), media_type="text/plain")

# ── Legal pages — always public ───────────────────────────────────────────────
@router.get("/privacy",  include_in_schema=False)
async def privacy():  return _page("privacy.html")

@router.get("/terms",    include_in_schema=False)
async def terms():    return _page("terms.html")

@router.get("/security", include_in_schema=False)
async def security(): return _page("security.html")

@router.get("/refund",   include_in_schema=False)
async def refund():   return _page("refund.html")

@router.get("/support",  include_in_schema=False)
async def support():  return _page("support.html")

# ── SEO / comparison pages ────────────────────────────────────────────────────
@router.get("/vs-slack-reminders", include_in_schema=False)
async def vs_slack(): return _page("vs-slack-reminders.html")

@router.get("/slack-promises-disappear", include_in_schema=False)
async def slack_promises(): return _page("slack-promises-disappear.html")

@router.get("/slack-task-management", include_in_schema=False)
async def slack_task_management(): return _page("slack-task-management.html")

@router.get("/ai-calendar-slack", include_in_schema=False)
async def ai_calendar_slack(): return _page("ai-calendar-slack.html")

@router.get("/slack-alternatives-accountability", include_in_schema=False)
async def slack_alternatives_accountability(): return _page("slack-alternatives-accountability.html")

@router.get("/chat-responses-commitments", include_in_schema=False)
async def chat_responses_commitments(): return _page("chat-responses-commitments.html")

@router.get("/slack-remote-teams", include_in_schema=False)
async def slack_remote_teams(): return _page("slack-remote-teams.html")

@router.get("/slack-calendar-integration", include_in_schema=False)
async def slack_calendar_integration(): return _page("slack-calendar-integration.html")

@router.get("/daily-task-list", include_in_schema=False)
async def daily_task_list(): return _page("daily-task-list.html")

@router.get("/slack-notifications-guide", include_in_schema=False)
async def slack_notifications_guide(): return _page("slack-notifications-guide.html")

@router.get("/action-items-tracking", include_in_schema=False)
async def action_items_tracking(): return _page("action-items-tracking.html")

@router.get("/slack-workflow-automation", include_in_schema=False)
async def slack_workflow_automation(): return _page("slack-workflow-automation.html")

@router.get("/slack-survey-feedback", include_in_schema=False)
async def slack_survey_feedback(): return _page("slack-survey-feedback.html")

@router.get("/slack-startup-guide", include_in_schema=False)
async def slack_startup_guide(): return _page("slack-startup-guide.html")

@router.get("/slack-marketplace-apps", include_in_schema=False)
async def slack_marketplace_apps(): return _page("slack-marketplace-apps.html")

@router.get("/chat-platforms-comparison", include_in_schema=False)
async def chat_platforms_comparison(): return _page("chat-platforms-comparison.html")

@router.get("/calendar-todo-list", include_in_schema=False)
async def calendar_todo_list(): return _page("calendar-todo-list.html")

@router.get("/slack-meeting-follow-up", include_in_schema=False)
async def slack_meeting_follow_up(): return _page("slack-meeting-follow-up.html")

@router.get("/microsoft-teams-vs-slack-tasks", include_in_schema=False)
async def microsoft_teams_vs_slack_tasks(): return _page("microsoft-teams-vs-slack-tasks.html")

@router.get("/slack-project-management", include_in_schema=False)
async def slack_project_management(): return _page("slack-project-management.html")

@router.get("/slack-deadline-tracking", include_in_schema=False)
async def slack_deadline_tracking(): return _page("slack-deadline-tracking.html")

@router.get("/ai-commitment-detection", include_in_schema=False)
async def ai_commitment_detection(): return _page("ai-commitment-detection.html")

@router.get("/slack-standup-automation", include_in_schema=False)
async def slack_standup_automation(): return _page("slack-standup-automation.html")

@router.get("/remote-team-accountability", include_in_schema=False)
async def remote_team_accountability(): return _page("remote-team-accountability.html")

@router.get("/slack-email-integration", include_in_schema=False)
async def slack_email_integration(): return _page("slack-email-integration.html")

@router.get("/client-communication-tracking", include_in_schema=False)
async def client_communication_tracking(): return _page("client-communication-tracking.html")

@router.get("/slack-productivity-tools-2026", include_in_schema=False)
async def slack_productivity_tools_2026(): return _page("slack-productivity-tools-2026.html")

# ── Blog ───────────────────────────────────────────────────────────────────────
@router.get("/blog", include_in_schema=False)
async def blog(): return _page("blog.html")

@router.get("/blog/{slug}", include_in_schema=False)
async def blog_post(slug: str):
    return _page(f"blog-{slug}.html")

# ── Waitlist redirect (waitlist phase is over — send to signup) ──────────────
@router.get("/waitlist", include_in_schema=False)
async def waitlist_redirect():
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/auth?mode=signup", status_code=301)

# ── About and changelog — serve actual pages ─────────────────────────────────
@router.get("/about",     include_in_schema=False)
async def about():     return _page("about.html")

@router.get("/changelog", include_in_schema=False)
async def changelog(): return _page("changelog.html")
