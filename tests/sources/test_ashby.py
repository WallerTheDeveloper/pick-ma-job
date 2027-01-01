"""Field mapping of the Ashby fetcher."""

from datetime import UTC, datetime
from typing import Any

import pytest
import respx

from core.models import Place, RawJob
from sources import ashby
from sources.robots import RobotsClient

JOB: dict[str, Any] = {
    "id": "0b1c",
    "title": "Product Designer",
    "location": "Berlin",
    "secondaryLocations": [
        {"location": "Paris", "address": {"postalAddress": {"addressCountry": "France"}}},
        {"location": "Vienna", "address": {"addressCountry": "Austria"}},
        {"location": "Berlin", "address": {"postalAddress": {"addressCountry": "Germany"}}},
        {"location": "Remote", "address": None},
    ],
    "employmentType": "FullTime",
    "workplaceType": "OnSite",
    "isListed": False,
    "publishedAt": "2026-10-01T08:00:00.000+00:00",
    "address": {"postalAddress": {"addressLocality": "Berlin", "addressCountry": "Germany"}},
    "jobUrl": "https://jobs.ashbyhq.com/acme/0b1c",
    "applyUrl": "https://jobs.ashbyhq.com/acme/0b1c/application",
    "descriptionPlain": "Design things.\n\nWell.",
}


@pytest.fixture(autouse=True)
def api(respx_mock: respx.MockRouter) -> respx.MockRouter:
    respx_mock.get("https://api.ashbyhq.com/robots.txt").respond(401)
    return respx_mock


async def fetch_one(client: RobotsClient, api: respx.MockRouter, job: dict[str, Any]) -> RawJob:
    api.get("https://api.ashbyhq.com/posting-api/job-board/acme").respond(json={"jobs": [job]})
    result = await ashby.fetch_jobs(client, 7, "acme")
    assert result.ok, result.error
    return result.jobs[0]


async def test_every_field_is_mapped(client: RobotsClient, api: respx.MockRouter) -> None:
    assert await fetch_one(client, api, JOB) == RawJob(
        external_id="https://jobs.ashbyhq.com/acme/0b1c",
        url="https://jobs.ashbyhq.com/acme/0b1c",
        apply_url="https://jobs.ashbyhq.com/acme/0b1c/application",
        title="Product Designer",
        location_text="Berlin; Paris; Vienna; Remote",
        work_mode="OnSite",
        countries=(
            Place("Berlin", "Germany"),
            Place("Paris", "France"),
            Place("Vienna", "Austria"),
            Place("Remote", None),
        ),
        employment_type="FullTime",
        source_posted_at=datetime(2026, 10, 1, 8, tzinfo=UTC),
        description="Design things.\n\nWell.",
        is_listed=False,
    )


async def test_only_the_api_host_is_requested(client: RobotsClient, api: respx.MockRouter) -> None:
    await fetch_one(client, api, JOB)
    assert {call.request.url.host for call in api.calls} == {"api.ashbyhq.com"}


async def test_missing_optional_values(client: RobotsClient, api: respx.MockRouter) -> None:
    url = "https://jobs.ashbyhq.com/acme/1"
    assert await fetch_one(client, api, {"jobUrl": url, "title": "Cook"}) == RawJob(
        external_id=url,
        url=url,
        apply_url=None,
        title="Cook",
        location_text="",
        work_mode=None,
        countries=(),
        employment_type=None,
        source_posted_at=None,
        description="",
        is_listed=True,
    )


@pytest.mark.parametrize(
    "address", [None, {}, {"postalAddress": None}, {"postalAddress": {"addressCountry": None}}]
)
async def test_an_incomplete_address_has_no_country(
    client: RobotsClient, api: respx.MockRouter, address: Any
) -> None:
    changes = {"address": address, "secondaryLocations": None}
    assert (await fetch_one(client, api, JOB | changes)).countries == ()


async def test_a_place_without_a_country_is_kept(
    client: RobotsClient, api: respx.MockRouter
) -> None:
    finland = {"location": "Finland", "address": {"postalAddress": {"addressCountry": "Finland"}}}
    changes = {"location": "Denmark", "address": None, "secondaryLocations": [finland]}
    raw = await fetch_one(client, api, JOB | changes)
    assert raw.countries == (Place("Denmark", None), Place("Finland", "Finland"))
    assert raw.location_text == "Denmark; Finland"
