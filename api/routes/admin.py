"""The data of the admin page and its button. The web server in front does the authentication."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_admin_service, require_same_origin
from services.admin import AdminService, AdminStats, RunActive, RunNotStarted, RunReport

router = APIRouter(prefix="/api/admin")

Admin = Annotated[AdminService, Depends(get_admin_service)]


@router.get("/stats")
async def stats(admin: Admin) -> AdminStats:
    """Report what the corpus holds and what the last runs did."""
    return await admin.stats()


@router.post("/run", status_code=202, dependencies=[Depends(require_same_origin)])
async def start_run(admin: Admin) -> RunReport:
    """Start a manual pipeline run in the background."""
    try:
        return await admin.start_run()
    except RunActive as error:
        raise HTTPException(409, "A manual run is already in progress") from error
    except RunNotStarted as error:
        raise HTTPException(500, "The run couldn't be started") from error
