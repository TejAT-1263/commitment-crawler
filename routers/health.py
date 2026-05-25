"""
routers/health.py — Liveness + readiness endpoints
Used by Railway / Render health checks and for quick manual verification.
Returns 200 if everything is healthy, 503 if DB or scheduler is down.
"""
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from datetime import datetime, timezone

router = APIRouter(tags=["health"])


@router.get("/health", summary="Health check")
async def health():
    checks: dict[str, str] = {}
    healthy = True

    # ── Scheduler liveness ────────────────────────────────────────────────────
    try:
        from services.scheduler import scheduler
        checks["scheduler"] = "ok" if scheduler.running else "stopped"
        if not scheduler.running:
            healthy = False
    except Exception as exc:
        checks["scheduler"] = f"error: {exc}"
        healthy = False

    # ── Database ping ─────────────────────────────────────────────────────────
    try:
        from db.client import _get_client
        client = _get_client()
        # Lightweight query — just check we can connect
        client.table("organizations").select("id").limit(1).execute()
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {exc}"
        healthy = False

    status_code = 200 if healthy else 503
    return JSONResponse(
        {
            "status": "healthy" if healthy else "degraded",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "checks": checks,
        },
        status_code=status_code,
    )
