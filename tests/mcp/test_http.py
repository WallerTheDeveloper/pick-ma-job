"""The MCP server inside the app, over HTTP. Needs no database."""

import dataclasses
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import asyncpg
import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import State

from main import create_app
from mcp_server.server import CRASHED, MAX_BODY_BYTES, UNAVAILABLE
from tests.mcp.conftest import JOB, JOB_ID, PROFILE, FakeRepo, as_result, text_of

MARKER = "zq-marker-7731"
HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def pool(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> AsyncMock:
    """Replace the pool, and start in a folder without `.env`, model and GeoNames files."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/unused")
    mock = AsyncMock()
    monkeypatch.setattr(asyncpg, "create_pool", AsyncMock(return_value=mock))
    return mock


@pytest.fixture
def client(pool: AsyncMock) -> Iterator[TestClient]:
    """A client on a public host name; it doesn't follow redirects."""
    app = create_app()
    with TestClient(
        app, base_url="https://abc.trycloudflare.com", headers=HEADERS, follow_redirects=False
    ) as connected:
        yield connected


@pytest.fixture
def working_search(client: TestClient, state: State) -> None:
    """Give the running app the search service on the fake repository."""
    client.app.state.search_service = state.search_service


def rpc(client: TestClient, method: str, params: dict[str, Any]) -> dict[str, Any]:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    response = client.post("/mcp", json=body)
    assert response.status_code == 200
    return response.json()


def call(client: TestClient, tool: str, arguments: dict[str, Any]) -> Any:
    return as_result(rpc(client, "tools/call", {"name": tool, "arguments": arguments}))


def test_public_host_is_served_without_redirect_or_session(client: TestClient) -> None:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    response = client.post("/mcp", json=body)
    assert response.request.headers["host"] == "abc.trycloudflare.com"
    assert response.status_code == 200
    assert "mcp-session-id" not in response.headers
    names = [tool["name"] for tool in response.json()["result"]["tools"]]
    assert names == ["search_jobs", "get_job"]


def test_other_routes_still_work(client: TestClient) -> None:
    assert client.get("/healthz").status_code == 200
    assert client.post("/healthz").status_code == 405
    assert client.get("/unknown").json() == {"detail": "Not Found"}


def test_no_stream_can_be_held_open(client: TestClient) -> None:
    """The server never publishes events, so it refuses to subscribe a client to them."""
    handlers = client.app.state.mcp_server._lowlevel_server
    assert handlers.get_request_handler("subscriptions/listen") is None


def test_too_large_body_is_refused(client: TestClient) -> None:
    assert client.post("/mcp", content=b" " * (MAX_BODY_BYTES + 1)).status_code == 413


def test_app_starts_without_the_search_files(
    client: TestClient, pool: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    errors = [r.getMessage() for r in caplog.get_records("setup") if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert errors[0].startswith("Search is unavailable: ")

    result = call(client, "search_jobs", PROFILE)
    assert result.is_error
    assert text_of(result) == UNAVAILABLE

    pool.fetchrow.return_value = dataclasses.asdict(JOB)
    result = call(client, "get_job", {"job_id": str(JOB_ID)})
    assert not result.is_error
    assert str(JOB_ID) in text_of(result)


@pytest.mark.usefixtures("working_search")
def test_marker_leaves_no_trace(
    client: TestClient, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    valid = PROFILE | {"cv_summary": MARKER}
    result = call(client, "search_jobs", valid)
    assert not result.is_error
    answers = [text_of(result)]
    for changes in ({"residence_country": ""}, {"limit": "x"}, {"languages": ["xx"]}):
        result = call(client, "search_jobs", valid | changes)
        assert result.is_error
        answers.append(text_of(result))
    # Not a tool call at all: a wrong type in the protocol's own fields, then broken JSON
    answers.append(str(rpc(client, "tools/call", {"name": "search_jobs", "arguments": MARKER})))
    json_type = {"Content-Type": "application/json"}
    for content in (f'{{"cv_summary": "{MARKER}"}}', f'{{"cv_summary": "{MARKER}'):
        response = client.post("/mcp", content=content, headers=json_type)
        assert response.status_code == 400
        answers.append(response.text)
    repo.crash_text = MARKER
    answers.append(text_of(call(client, "search_jobs", valid)))
    assert answers[-1] == CRASHED

    assert caplog.records
    assert MARKER not in caplog.text
    assert not any(MARKER in str(vars(record)) for record in caplog.records)
    assert not any(MARKER in answer for answer in answers)
