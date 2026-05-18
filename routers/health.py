"""
routers/health.py — Liveness + readiness endpoints
Used by Railway / Render health checks and for quick manual verification.
"""
from fastapi import APIRouter
from datetime import datetime, timezone

router = APIRouter(tags=["health"])


@router.get("/", summary="Root ping")
async def root():
    return {"status": "ok", "service": "commitment-crawler"}


@router.get("/health", summary="Health check")
async def health():
    return {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
