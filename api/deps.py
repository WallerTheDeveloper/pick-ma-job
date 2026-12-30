"""What the routes depend on: the shared objects on `app.state`, and checks of the request."""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

from core.settings import Settings
from services.admin import AdminService

_DEFAULT_PORTS = {"http": 80, "https": 443}


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_admin_service(request: Request) -> AdminService:
    return request.app.state.admin_service


def require_same_origin(
    request: Request, settings: Annotated[Settings, Depends(get_settings)]
) -> None:
    """Refuse a request that a page of another site may have sent with the user's credentials."""
    source = request.headers.get("origin")
    if source is None:  # an empty or `null` one is foreign, whatever the Referer says
        source = request.headers.get("referer", "")
    origin = _origin(source)
    if origin is None or origin != _origin(settings.public_base_url):
        raise HTTPException(403, "The request must come from this site")


def _origin(url: str) -> tuple[str, str, int] | None:
    """Return the scheme, host and port of an HTTP URL, or None if it isn't a valid one."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in _DEFAULT_PORTS or not parts.hostname or "@" in parts.netloc:
        return None
    return parts.scheme, parts.hostname, _DEFAULT_PORTS[parts.scheme] if port is None else port
