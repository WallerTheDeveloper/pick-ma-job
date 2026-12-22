"""Liveness endpoint."""

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/healthz")
async def healthz(request: Request) -> dict[str, str]:
    """Report that the process is up. Doesn't query the database."""
    return {"status": "ok", "version": request.app.version}
