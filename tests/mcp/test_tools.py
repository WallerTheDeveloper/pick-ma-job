"""The tools, called by an SDK client in-process."""

import dataclasses
import json
import logging
from typing import Any
from uuid import uuid4

import asyncpg
import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp_types import CallToolResult, Tool
from starlette.datastructures import State

from core.models import SearchProfile, WorkMode
from mcp_server.server import CRASHED, JOB_GONE, NEXT_STEP, RULES, UNAVAILABLE, create_mcp_server
from repositories.jobs import JobsRepo
from services.search import SearchService
from tests.mcp.conftest import JOB_ID, PROFILE, RECORD, FakeRepo, text_of
from tests.search.conftest import FakeEmbedder
from tests.search.test_search import AddJob, remote

ASK = "Ask the user for them, then call the tool again."
CORRECT = "Correct them as their descriptions say, then call the tool again."
MARKER = "zq-marker-7731"


class OneShotClient:
    """Connects an SDK client for each request: a connection can't outlive its task, which a
    fixture's setup and teardown don't share.
    """

    def __init__(self, server: MCPServer) -> None:
        self._server = server

    async def tools(self) -> list[Tool]:
        async with Client(self._server) as client:
            return (await client.list_tools()).tools

    async def instructions(self) -> str | None:
        async with Client(self._server) as client:
            return client.instructions

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
        async with Client(self._server) as client:
            return await client.call_tool(name, arguments)


@pytest.fixture
def client(state: State) -> OneShotClient:
    return OneShotClient(create_mcp_server(state))


async def failure(client: OneShotClient, tool: str, arguments: dict[str, Any]) -> str:
    """Call a tool that must fail and return its message."""
    result = await client.call_tool(tool, arguments)
    assert result.is_error
    return text_of(result)


async def test_exactly_two_read_only_tools(client: OneShotClient) -> None:
    tools = await client.tools()
    assert [tool.name for tool in tools] == ["search_jobs", "get_job"]
    assert all(tool.annotations and tool.annotations.read_only_hint for tool in tools)


async def test_rules_are_in_the_instructions_and_descriptions(client: OneShotClient) -> None:
    assert RULES in (await client.instructions() or "")
    for tool in await client.tools():
        assert RULES in (tool.description or "")


def test_rule_for_a_job_whose_country_is_not_confirmed() -> None:
    [rule] = [line for line in RULES.splitlines() if "`country_check_needed`" in line]
    assert "`country_check_needed` true, call `get_job`" in rule
    assert "If the user may work in that country, show the job as usual." in rule
    assert "If it is another country, drop the job." in rule
    assert "If you can't tell, show the job and say that its country isn't confirmed." in rule


def test_rule_for_a_remote_job_that_does_not_say_from_where() -> None:
    assert (
        "\n5. For each job with `remote_check_needed` true, call `get_job`. Drop the job unless "
        "the posting explicitly says it is open to the user's country of residence.\n"
    ) in RULES


async def test_search_arguments_are_the_described_profile_fields(client: OneShotClient) -> None:
    schema = (await client.tools())[0].input_schema
    assert list(schema["properties"]) == [f.name for f in dataclasses.fields(SearchProfile)]
    assert all(value["description"] for value in schema["properties"].values())
    assert schema["required"] == ["languages", "work_rights_countries", "residence_country"]


@pytest.mark.parametrize(
    ("field", "limit"),
    [
        ("seniority", "At most 100 characters."),
        ("target_titles", "each at most 200 characters."),
        ("blacklist", "each at most 200 characters."),
    ],
)
async def test_descriptions_state_the_text_limits(
    client: OneShotClient, field: str, limit: str
) -> None:
    schema = (await client.tools())[0].input_schema
    assert limit in schema["properties"][field]["description"]


async def test_search_returns_at_most_limit_candidates_and_the_next_step(
    client: OneShotClient,
) -> None:
    result = await client.call_tool("search_jobs", PROFILE | {"limit": 3})
    assert not result.is_error
    assert result.structured_content is None
    body = json.loads(text_of(result))
    assert set(body) == {"candidates", "next_step"}
    assert len(body["candidates"]) == 3
    assert body["candidates"][0]["job_id"] == str(JOB_ID)
    assert all(job["country_check_needed"] is False for job in body["candidates"])
    assert body["next_step"] == NEXT_STEP
    assert RULES in NEXT_STEP


async def test_every_argument_reaches_the_search(client: OneShotClient, repo: FakeRepo) -> None:
    optional = {
        "target_titles": ["Cook"],
        "seniority": "junior",
        "cv_summary": "Cooks",
        "work_modes": ["hybrid"],
        "preferred_countries": ["AT"],
        "employment_types": ["intern"],
        "blacklist": ["Evil"],
        "seen_job_ids": [str(JOB_ID)],
        "limit": 4,
    }
    await client.call_tool("search_jobs", PROFILE | optional)
    assert repo.profiles == [
        SearchProfile(
            languages=("en",),
            work_rights_countries=("DE",),
            residence_country="DE",
            target_titles=("Cook",),
            seniority="junior",
            cv_summary="Cooks",
            work_modes=("hybrid",),
            preferred_countries=("AT",),
            employment_types=("intern",),
            blacklist=("evil",),
            seen_job_ids=(JOB_ID,),
            limit=4,
        )
    ]


@pytest.mark.parametrize("value", ["absent", None, "", " "])
async def test_missing_residence_country(client: OneShotClient, value: str | None) -> None:
    arguments = PROFILE | {"residence_country": value}
    if value == "absent":
        del arguments["residence_country"]
    message = await failure(client, "search_jobs", arguments)
    assert message == f"Missing fields: residence_country. {ASK}"


async def test_all_missing_fields_are_named_however_they_are_missing(client: OneShotClient) -> None:
    expected = f"Missing fields: languages, residence_country, work_rights_countries. {ASK}"
    for blank in ([" "], [], ""):
        arguments = {"languages": blank, "residence_country": None, "cv_summary": MARKER}
        assert await failure(client, "search_jobs", arguments) == expected


@pytest.mark.parametrize(
    ("changes", "fields"),
    [
        ({"languages": ["xx"]}, "languages"),
        ({"seen_job_ids": [MARKER]}, "seen_job_ids"),
        ({"cv_summary": {MARKER: MARKER}}, "cv_summary"),
        ({"cv_summary": MARKER * 200}, "cv_summary"),
        ({"limit": MARKER, "blacklist": MARKER}, "blacklist, limit"),
        ({"languages": [None]}, "languages"),
    ],
)
async def test_invalid_fields(client: OneShotClient, changes: dict[str, Any], fields: str) -> None:
    message = await failure(client, "search_jobs", PROFILE | changes)
    assert message == f"Invalid fields: {fields}. {CORRECT}"


async def test_missing_and_invalid_fields_together(client: OneShotClient) -> None:
    message = await failure(client, "search_jobs", PROFILE | {"languages": [], "limit": MARKER})
    assert message == f"Missing fields: languages. {ASK} Invalid fields: limit. {CORRECT}"


@pytest.mark.parametrize("arguments", [{}, {"job_id": None}, {"job_id": ""}])
async def test_missing_job_id(client: OneShotClient, arguments: dict[str, Any]) -> None:
    message = await failure(client, "get_job", arguments)
    assert message == (
        "Missing fields: job_id. Take it from a `search_jobs` candidate, then call the tool again."
    )


async def test_invalid_job_id(client: OneShotClient) -> None:
    message = await failure(client, "get_job", {"job_id": MARKER})
    assert message == f"Invalid fields: job_id. {CORRECT}"


async def test_unknown_tool(client: OneShotClient) -> None:
    assert await failure(client, "apply", {}) == "Unknown tool."


async def test_null_optional_arguments_are_omitted(client: OneShotClient, repo: FakeRepo) -> None:
    optional = {field.name: None for field in dataclasses.fields(SearchProfile)}
    await client.call_tool("search_jobs", PROFILE)
    result = await client.call_tool("search_jobs", optional | PROFILE)
    assert not result.is_error
    assert repo.profiles[0] == repo.profiles[1]


async def test_get_job(client: OneShotClient) -> None:
    result = await client.call_tool("get_job", {"job_id": str(JOB_ID)})
    assert not result.is_error
    assert json.loads(text_of(result)) == RECORD


@pytest.mark.parametrize(
    ("work_mode", "country_codes", "marked"),
    [
        ("onsite", (), True),
        ("hybrid", (), True),
        ("remote", (), False),
        ("onsite", ("DE",), False),
        ("hybrid", ("DE",), False),
        ("remote", ("DE",), False),
    ],
)
async def test_get_job_marks_a_job_whose_country_is_not_confirmed(
    client: OneShotClient,
    repo: FakeRepo,
    work_mode: WorkMode,
    country_codes: tuple[str, ...],
    marked: bool,
) -> None:
    repo.job = dataclasses.replace(repo.job, work_mode=work_mode, country_codes=country_codes)
    record = json.loads(text_of(await client.call_tool("get_job", {"job_id": str(JOB_ID)})))
    assert record["country_check_needed"] is marked


async def test_get_job_that_is_gone(client: OneShotClient) -> None:
    result = await client.call_tool("get_job", {"job_id": str(uuid4())})
    assert not result.is_error
    assert text_of(result) == JOB_GONE == "This job is no longer available."


async def test_crash_is_logged_without_its_text(
    client: OneShotClient, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    repo.crash_text = f"invalid input for query argument $1: {MARKER}"
    arguments = PROFILE | {"cv_summary": MARKER}
    assert await failure(client, "search_jobs", arguments) == CRASHED
    [record] = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert "RuntimeError" in record.getMessage()
    assert "conftest.py" in record.getMessage()  # where it was raised
    assert MARKER not in caplog.text


async def test_marker_leaves_no_trace(
    client: OneShotClient, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    valid = PROFILE | {"cv_summary": MARKER}
    answers = [text_of(await client.call_tool("search_jobs", valid))]
    for changes in ({"residence_country": ""}, {"limit": "x"}, {"languages": ["xx"]}):
        answers.append(await failure(client, "search_jobs", valid | changes))
    repo.crash_text = MARKER
    answers.append(await failure(client, "search_jobs", valid))
    assert caplog.records
    assert MARKER not in caplog.text
    assert not any(MARKER in str(vars(record)) for record in caplog.records)
    assert not any(MARKER in answer for answer in answers)


async def test_search_without_its_files(client: OneShotClient, state: State) -> None:
    state.search_service = None
    assert await failure(client, "search_jobs", PROFILE) == UNAVAILABLE
    assert UNAVAILABLE == "Search is unavailable right now. Try again later."
    assert not (await client.call_tool("get_job", {"job_id": str(JOB_ID)})).is_error


async def test_with_the_database(
    conn: asyncpg.Connection,
    add_job: AddJob,
    embedder: FakeEmbedder,
    country_codes: frozenset[str],
) -> None:
    stored = {await add_job(**remote()) for _ in range(3)}
    repo = JobsRepo(conn)
    service = SearchService(repo, embedder, country_codes, default_limit=30, max_limit=50)
    server = create_mcp_server(State({"jobs_repo": repo, "search_service": service}))
    async with Client(server) as client:
        arguments = PROFILE | {"limit": 2, "cv_summary": "Cooks"}
        found = json.loads(text_of(await client.call_tool("search_jobs", arguments)))
        candidates = found["candidates"]
        assert len(candidates) == 2
        assert {job["job_id"] for job in candidates} < {str(job_id) for job_id in stored}

        candidate = candidates[0]
        job_id = {"job_id": candidate["job_id"]}
        record = json.loads(text_of(await client.call_tool("get_job", job_id)))
        shared = {k: v for k, v in candidate.items() if k not in ("snippet", "similarity")}
        assert record == shared | {"apply_url": None, "description_short": "Cook things."}

        await conn.execute("DELETE FROM jobs")
        assert text_of(await client.call_tool("get_job", job_id)) == JOB_GONE
