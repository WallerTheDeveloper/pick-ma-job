"""Field mapping of the Greenhouse fetcher."""

from datetime import datetime
from typing import Any

import pytest
import respx

from core.models import RawJob
from sources import greenhouse
from sources.robots import RobotsClient

BOARD_URL = "https://boards-api.greenhouse.io/v1/boards/acme"
JOB: dict[str, Any] = {
    "id": 4012345,
    "absolute_url": "https://boards.greenhouse.io/acme/jobs/4012345",
    "title": "Data Engineer",
    "first_published": "2026-10-05T08:00:00-04:00",
    "updated_at": "2026-11-02T09:30:00-05:00",
    "location": {"name": "Berlin"},
    "offices": [
        {"id": 1, "name": "HQ", "location": "Berlin"},
        {"id": 2, "name": "Remote", "location": None},
        {"id": 3, "name": "US", "location": "New York, NY"},
    ],
    "content": "&lt;p&gt;Build &amp;amp; run&lt;/p&gt;",
}


@pytest.fixture(autouse=True)
def api(respx_mock: respx.MockRouter) -> respx.MockRouter:
    respx_mock.get("https://boards-api.greenhouse.io/robots.txt").respond(404)
    return respx_mock


async def fetch_one(client: RobotsClient, api: respx.MockRouter, job: dict[str, Any]) -> RawJob:
    api.get(f"{BOARD_URL}/jobs").respond(json={"jobs": [job]})
    result = await greenhouse.fetch_jobs(client, 7, "acme")
    assert result.ok, result.error
    return result.jobs[0]


async def test_every_field_is_mapped(client: RobotsClient, api: respx.MockRouter) -> None:
    assert await fetch_one(client, api, JOB) == RawJob(
        external_id="4012345",
        url="https://boards.greenhouse.io/acme/jobs/4012345",
        apply_url="https://boards.greenhouse.io/acme/jobs/4012345",
        title="Data Engineer",
        location_text="Berlin; New York, NY",
        work_mode=None,
        countries=(),
        employment_type=None,
        source_posted_at=datetime.fromisoformat("2026-10-05T12:00:00+00:00"),
        source_updated_at=datetime.fromisoformat("2026-11-02T14:30:00+00:00"),
        description="Build & run",
        is_listed=True,
        office_names=("HQ", "Remote", "US"),
    )
    assert api.calls.last.request.url.query == b"content=true"


async def test_light_mode_has_no_description(client: RobotsClient, api: respx.MockRouter) -> None:
    light_job = {key: JOB[key] for key in JOB if key not in ("content", "offices")}
    api.get(f"{BOARD_URL}/jobs").respond(json={"jobs": [light_job]})
    result = await greenhouse.fetch_jobs(client, 7, "acme", light=True)
    assert api.calls.last.request.url.query == b""
    assert result.jobs[0].description is None
    assert result.jobs[0].location_text == "Berlin"


@pytest.mark.parametrize("location", [None, {}, {"name": None}, {"name": " "}])
async def test_missing_optional_values(
    client: RobotsClient, api: respx.MockRouter, location: Any
) -> None:
    blanks = dict.fromkeys(("offices", "first_published", "updated_at", "content"))
    job = await fetch_one(client, api, JOB | blanks | {"location": location})
    assert (job.location_text, job.source_posted_at, job.description) == ("", None, "")
    assert job.office_names == ()


async def test_office_names_are_not_part_of_the_location(
    client: RobotsClient, api: respx.MockRouter
) -> None:
    offices = [{"name": " Spain "}, {"name": None}, {"name": "Spain", "location": ""}]
    job = await fetch_one(client, api, JOB | {"location": {"name": "Hybrid"}, "offices": offices})
    assert (job.location_text, job.office_names) == ("Hybrid", ("Spain",))


@pytest.mark.parametrize("missing", [{}, {"first_published": None}], ids=["absent", "null"])
async def test_the_posting_date_falls_back_to_updated_at(
    client: RobotsClient, api: respx.MockRouter, missing: dict[str, Any]
) -> None:
    base = {key: JOB[key] for key in JOB if key != "first_published"}
    job = await fetch_one(client, api, base | missing)
    assert job.source_posted_at == datetime.fromisoformat("2026-11-02T14:30:00+00:00")


@pytest.mark.parametrize(
    ("content", "text"),
    [
        ("&lt;h2&gt;Role&lt;/h2&gt;&lt;li&gt;A&lt;/li&gt;&lt;li&gt;B&lt;/li&gt;", "Role\nA\nB"),
        ("&lt;details&gt;&lt;summary&gt;A&lt;/summary&gt;B&lt;/details&gt;", "A\nB"),
        ("one&lt;br&gt;two&lt;br/&gt;three", "one\ntwo\nthree"),
        ("&lt;p&gt;a\n  b&amp;nbsp; &lt;b&gt;c&lt;/b&gt;d&lt;/p&gt;", "a b cd"),
        ("&lt;style&gt;p {}&lt;/style&gt;x&lt;script&gt;y()&lt;/script&gt;z", "xz"),
        ("&lt;p&gt;C&amp;lt;T&amp;gt; &amp;amp;lt;&lt;/p&gt;", "C<T> &lt;"),
        ("&lt;p&gt;ends with a &lt; b", "ends with a < b"),
    ],
    ids=["blocks", "details", "br", "whitespace", "dropped", "unescaped-once", "stray-bracket"],
)
async def test_the_description_is_plain_text(
    client: RobotsClient, api: respx.MockRouter, content: str, text: str
) -> None:
    assert (await fetch_one(client, api, JOB | {"content": content})).description == text


@pytest.mark.parametrize(
    ("answer", "name"),
    [
        ({"json": {"name": "Acme Inc", "content": ""}}, "Acme Inc"),
        ({"json": {"content": ""}}, "acme"),
        ({"json": {"name": None}}, "acme"),
        ({"json": []}, None),
        ({"status_code": 404}, None),
        ({"status_code": 500}, None),
    ],
)
async def test_company_name(
    client: RobotsClient, api: respx.MockRouter, answer: dict[str, Any], name: str | None
) -> None:
    api.get(BOARD_URL).respond(**answer)
    assert await greenhouse.fetch_company_name(client, "acme") == name
