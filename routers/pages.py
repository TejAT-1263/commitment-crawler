"""
routers/pages.py — Static HTML pages.

Public:  /privacy  /terms  /security  /support  /static/logo.svg
"""
import os
from datetime import datetime, timezone
from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from config import settings

router = APIRouter(tags=["pages"])

STATIC = os.path.join(os.path.dirname(__file__), "..", "static")
BASE_URL = "https://www.commitmentcrawler.com"

STATIC_ROUTE_FILES = {
    "/privacy": "privacy.html",
    "/subprocessors": "subprocessors.html",
    "/terms": "terms.html",
    "/security": "security.html",
    "/refund": "refund.html",
    "/support": "support.html",
    "/about": "about.html",
    "/changelog": "changelog.html",
    "/slack-admin-review": "slack-admin-review.html",
    "/team-member-guide": "team-member-guide.html",
    "/vs-slack-reminders": "vs-slack-reminders.html",
    "/slack-promises-disappear": "slack-promises-disappear.html",
    "/slack-task-management": "slack-task-management.html",
    "/ai-calendar-slack": "ai-calendar-slack.html",
    "/slack-alternatives-accountability": "slack-alternatives-accountability.html",
    "/chat-responses-commitments": "chat-responses-commitments.html",
    "/slack-remote-teams": "slack-remote-teams.html",
    "/slack-calendar-integration": "slack-calendar-integration.html",
    "/daily-task-list": "daily-task-list.html",
    "/slack-notifications-guide": "slack-notifications-guide.html",
    "/action-items-tracking": "action-items-tracking.html",
    "/slack-workflow-automation": "slack-workflow-automation.html",
    "/slack-survey-feedback": "slack-survey-feedback.html",
    "/slack-startup-guide": "slack-startup-guide.html",
    "/slack-marketplace-apps": "slack-marketplace-apps.html",
    "/chat-platforms-comparison": "chat-platforms-comparison.html",
    "/calendar-todo-list": "calendar-todo-list.html",
    "/slack-meeting-follow-up": "slack-meeting-follow-up.html",
    "/microsoft-teams-vs-slack-tasks": "microsoft-teams-vs-slack-tasks.html",
    "/slack-project-management": "slack-project-management.html",
    "/slack-deadline-tracking": "slack-deadline-tracking.html",
    "/ai-commitment-detection": "ai-commitment-detection.html",
    "/slack-standup-automation": "slack-standup-automation.html",
    "/remote-team-accountability": "remote-team-accountability.html",
    "/slack-email-integration": "slack-email-integration.html",
    "/client-communication-tracking": "client-communication-tracking.html",
    "/slack-productivity-tools-2026": "slack-productivity-tools-2026.html",
    "/commitment-tracker": "commitment-tracker.html",
    "/slack-lists-vs-commitment-crawler": "slack-lists-vs-commitment-crawler.html",
    "/slack-ai-vs-commitment-crawler": "slack-ai-vs-commitment-crawler.html",
    "/sales-follow-up-tracking": "sales-follow-up-tracking.html",
    "/agency-accountability-slack": "agency-accountability-slack.html",
    "/agency-accountability-roi": "agency-accountability-roi.html",
    "/client-deliverables-tracking": "client-deliverables-tracking.html",
    "/meeting-follow-up-accountability": "meeting-follow-up-accountability.html",
    "/slack-action-item-tracker": "slack-action-item-tracker.html",
    "/slack-accountability-bot": "slack-accountability-bot.html",
    "/track-slack-tasks": "track-slack-tasks.html",
    "/blog": "blog.html",
    # Trust layer pages (Aug 2026)
    "/customers": "customers.html",
    "/press": "press.html",
    "/vs-geekbot": "vs-geekbot.html",
    "/vs-threadpatrol": "vs-threadpatrol.html",
}

BLOG_ROUTE_FILES = {
    "/blog/introducing-commitment-crawler": "blog-introducing-commitment-crawler.html",
    "/blog/how-ai-commitment-detection-works": "blog-how-ai-commitment-detection-works.html",
    "/blog/why-slack-teams-drop-the-ball": "blog-why-slack-teams-drop-the-ball.html",
    "/blog/best-slack-accountability-bots-2026": "blog-best-slack-accountability-bots-2026.html",
    "/blog/how-to-track-action-items-in-slack": "blog-how-to-track-action-items-in-slack.html",
    "/blog/slack-follow-up-bot": "blog-slack-follow-up-bot.html",
    "/blog/remote-team-accountability-slack": "blog-remote-team-accountability-slack.html",
    "/blog/slack-commitment-tracking-vs-asana-notion": "blog-slack-commitment-tracking-vs-asana-notion.html",
}

# These pages remain available to visitors and preserve their internal links, but
# they dilute the commercial Slack follow-through cluster in organic search.
NOINDEX_ROUTES = {
    "/calendar-todo-list",
    "/daily-task-list",
    "/slack-survey-feedback",
    "/slack-startup-guide",
    "/chat-platforms-comparison",
    "/microsoft-teams-vs-slack-tasks",
    "/slack-standup-automation",
    "/slack-email-integration",
    "/slack-productivity-tools-2026",
    "/slack-remote-teams",
    "/remote-team-accountability",
    "/slack-project-management",
}
NOINDEX_FILENAMES = {"blog-product-analytics-dashboard.html"} | {
    STATIC_ROUTE_FILES[route] for route in NOINDEX_ROUTES
}

SECONDARY_SITEMAP_ROUTES = {
    "/commitment-tracker": "commitment-tracker.html",
    "/slack-lists-vs-commitment-crawler": "slack-lists-vs-commitment-crawler.html",
    "/slack-ai-vs-commitment-crawler": "slack-ai-vs-commitment-crawler.html",
    "/sales-follow-up-tracking": "sales-follow-up-tracking.html",
    "/agency-accountability-slack": "agency-accountability-slack.html",
    "/agency-accountability-roi": "agency-accountability-roi.html",
    "/client-deliverables-tracking": "client-deliverables-tracking.html",
    "/meeting-follow-up-accountability": "meeting-follow-up-accountability.html",
    "/slack-action-item-tracker": "slack-action-item-tracker.html",
}


def _page(filename: str):
    path = os.path.join(STATIC, filename)
    if os.path.exists(path):
        headers = {"X-Robots-Tag": "noindex, follow"} if filename in NOINDEX_FILENAMES else None
        return FileResponse(path, media_type="text/html", headers=headers)
    return HTMLResponse("<h1>Page not found</h1>", status_code=404)


def _page_lastmod(filename: str) -> str | None:
    path = os.path.join(STATIC, filename)
    if not os.path.exists(path):
        return None
    stamp = datetime.fromtimestamp(os.path.getmtime(path), tz=timezone.utc)
    return stamp.date().isoformat()


def _sitemap_xml(route_files: dict[str, str] | None = None) -> str:
    routes = route_files or public_route_files()
    rows = []
    for route, filename in routes.items():
        lastmod = _page_lastmod(filename)
        parts = [f"    <loc>{BASE_URL}{route}</loc>"]
        if lastmod:
            parts.append(f"    <lastmod>{lastmod}</lastmod>")
        rows.append("  <url>\n" + "\n".join(parts) + "\n  </url>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(rows)
        + "\n</urlset>\n"
    )


def public_route_files() -> dict[str, str]:
    routes = {"/": "index.html", **STATIC_ROUTE_FILES, **BLOG_ROUTE_FILES}
    return {route: filename for route, filename in routes.items() if route not in NOINDEX_ROUTES}


def public_urls() -> list[str]:
    return [f"{BASE_URL}{route}" for route in public_route_files()]


@router.get("/static/logo.svg", include_in_schema=False)
async def logo():
    path = os.path.join(STATIC, "logo.svg")
    if os.path.exists(path):
        return FileResponse(path, media_type="image/svg+xml")
    return HTMLResponse("", status_code=404)

@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap():
    return Response(content=_sitemap_xml(), media_type="application/xml")


@router.get("/sitemap_1.xml", include_in_schema=False)
async def sitemap_1():
    return Response(
        content=_sitemap_xml(SECONDARY_SITEMAP_ROUTES),
        media_type="application/xml",
    )

@router.get("/robots.txt", include_in_schema=False)
async def robots():
    return FileResponse(os.path.join(STATIC, "robots.txt"), media_type="text/plain")


@router.get("/ads.txt", include_in_schema=False)
async def ads_txt():
    return FileResponse(os.path.join(STATIC, "ads.txt"), media_type="text/plain")

@router.get("/{indexnow_key}.txt", include_in_schema=False)
async def indexnow_key_file(indexnow_key: str):
    configured = settings.indexnow_key.strip()
    if not configured or indexnow_key != configured:
        return HTMLResponse("", status_code=404)
    return Response(content=configured, media_type="text/plain")


# ── Root icon paths ───────────────────────────────────────────────────────────
# Browsers and Googlebot request /favicon.ico at the domain root regardless of
# what <link rel="icon"> says. Without these routes that request 404s, and the
# crawler falls back to whatever other icon it can find — which is how the full
# wordmark ended up in search results instead of the spider mark.
# Served from the site root so the URL stays stable even if /static moves.

@router.get("/favicon.ico", include_in_schema=False)
async def favicon_ico():
    for name, mime in (("favicon.ico", "image/x-icon"),
                       ("n_favicon.png", "image/png"),
                       ("favicon-48.png", "image/png"),
                       ("favicon.png", "image/png")):
        path = os.path.join(STATIC, name)
        if os.path.exists(path):
            return FileResponse(path, media_type=mime,
                                headers={"Cache-Control": "public, max-age=86400"})
    return HTMLResponse("", status_code=404)


@router.get("/apple-touch-icon.png", include_in_schema=False)
@router.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
async def apple_touch_icon():
    """iOS probes both of these at the root before reading any link tag."""
    for name in ("apple-touch-icon.png", "favicon-192.png", "n_favicon.png", "favicon.png"):
        path = os.path.join(STATIC, name)
        if os.path.exists(path):
            return FileResponse(path, media_type="image/png",
                                headers={"Cache-Control": "public, max-age=86400"})
    return HTMLResponse("", status_code=404)

@router.get("/llms.txt", include_in_schema=False)
async def llms():
    return FileResponse(os.path.join(STATIC, "llms.txt"), media_type="text/plain")

@router.get("/context", include_in_schema=False)
async def ai_context(): return _page("context.html")

@router.get("/.well-known/security.txt", include_in_schema=False)
async def well_known_security():
    return FileResponse(os.path.join(STATIC, "well-known-security.txt"), media_type="text/plain")

# ── Legal pages — always public ───────────────────────────────────────────────
@router.get("/privacy",  include_in_schema=False)
async def privacy():  return _page("privacy.html")

@router.get("/subprocessors", include_in_schema=False)
async def subprocessors(): return _page("subprocessors.html")

@router.get("/terms",    include_in_schema=False)
async def terms():    return _page("terms.html")

@router.get("/security", include_in_schema=False)
async def security(): return _page("security.html")

@router.get("/refund",   include_in_schema=False)
async def refund():   return _page("refund.html")

@router.get("/support",  include_in_schema=False)
async def support():  return _page("support.html")

@router.get("/slack-admin-review", include_in_schema=False)
async def slack_admin_review(): return _page("slack-admin-review.html")

@router.get("/team-member-guide", include_in_schema=False)
async def team_member_guide(): return _page("team-member-guide.html")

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

@router.get("/slack-lists-vs-commitment-crawler", include_in_schema=False)
async def slack_lists_vs_commitment_crawler(): return _page("slack-lists-vs-commitment-crawler.html")

@router.get("/slack-ai-vs-commitment-crawler", include_in_schema=False)
async def slack_ai_vs_commitment_crawler(): return _page("slack-ai-vs-commitment-crawler.html")

@router.get("/sales-follow-up-tracking", include_in_schema=False)
async def sales_follow_up_tracking(): return _page("sales-follow-up-tracking.html")

@router.get("/agency-accountability-slack", include_in_schema=False)
async def agency_accountability_slack(): return _page("agency-accountability-slack.html")

@router.get("/client-deliverables-tracking", include_in_schema=False)
async def client_deliverables_tracking(): return _page("client-deliverables-tracking.html")

@router.get("/meeting-follow-up-accountability", include_in_schema=False)
async def meeting_follow_up_accountability(): return _page("meeting-follow-up-accountability.html")

@router.get("/slack-action-item-tracker", include_in_schema=False)
async def slack_action_item_tracker(): return _page("slack-action-item-tracker.html")

@router.get("/slack-accountability-bot", include_in_schema=False)
async def slack_accountability_bot(): return _page("slack-accountability-bot.html")

@router.get("/track-slack-tasks", include_in_schema=False)
async def track_slack_tasks(): return _page("track-slack-tasks.html")

# ── Blog ───────────────────────────────────────────────────────────────────────
@router.get("/blog", include_in_schema=False)
async def blog(): return _page("blog.html")

@router.get("/blog/{slug}", include_in_schema=False)
async def blog_post(slug: str):
    return _page(f"blog-{slug}.html")

@router.get("/commitment-tracker", include_in_schema=False)
async def commitment_tracker():
    return _page("commitment-tracker.html")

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
