"""The ingestion checks, with the real language detector and a subset of GeoNames."""

import dataclasses
import unicodedata
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from core.checks import (
    RULES_VERSION,
    Accept,
    BoardChecks,
    JobChecker,
    Reject,
    RejectedJob,
    build_detector,
    content_hash,
    duplicate_key,
    source_date,
)
from core.location import LocationParser
from core.models import Place, RawJob
from repositories.jobs import NewJob, StoredPosting
from repositories.rejections import Rejection

GEONAMES = Path(__file__).parents[1] / "location" / "geonames"
NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
ENGLISH = "We are looking for an experienced colleague who enjoys working with our customers."
SPANISH = "Buscamos una persona con experiencia para trabajar con nuestros clientes en Madrid."


@pytest.fixture(scope="module")
def parts() -> dict[str, Any]:
    return {
        "parser": LocationParser(GEONAMES),
        "detector": build_detector(),
        "stale_days": 60,
    }


@pytest.fixture(scope="module")
def checker(parts: dict[str, Any]) -> JobChecker:
    return JobChecker(**parts)


def job(**fields: Any) -> RawJob:
    values: dict[str, Any] = {
        "external_id": "1",
        "url": "https://example.com/1",
        "apply_url": None,
        "title": "Software Engineer",
        "location_text": "Berlin, Germany",
        "work_mode": None,
        "countries": (),
        "employment_type": None,
        "source_posted_at": None,
        "description": ENGLISH,
        "is_listed": True,
    }
    return RawJob(**values | fields)


def check(checker: JobChecker, raw: RawJob, **context: Any) -> Accept | Reject:
    values: dict[str, Any] = {
        "board_id": 7,
        "company_name": "Acme GmbH",
        "now": NOW,
        "first_seen_at": None,
        "other_board_keys": frozenset(),
    }
    return checker.check(raw, **values | context)


def accepted(checker: JobChecker, raw: RawJob, **context: Any) -> NewJob:
    result = check(checker, raw, **context)
    assert isinstance(result, Accept), result
    return result.job


def check_board(checker: JobChecker, raws: list[RawJob], **context: Any) -> BoardChecks:
    values: dict[str, Any] = {
        "board_id": 7,
        "company_name": "Acme GmbH",
        "now": NOW,
        "first_seen": {},
        "other_board_keys": frozenset(),
        "earlier_rejections": {},
    }
    return checker.check_board(raws, **values | context)


def rejection(raw: RawJob, date: datetime | None, reason: str = "freelance") -> Rejection:
    """As the pipeline records it with the current rules."""
    hashed = content_hash(raw, "Acme GmbH")
    return Rejection(7, raw.external_id, raw.url, reason, date, hashed, RULES_VERSION, NOW)


def days_ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def test_every_field_is_filled(checker: JobChecker) -> None:
    raw = job(
        apply_url="https://example.com/1/apply",
        title="Senior  Software Engineer",
        work_mode="Hybrid",
        employment_type="FullTime",
        source_posted_at=days_ago(3),
    )
    assert accepted(checker, raw) == NewJob(
        board_id=7,
        external_id="1",
        url="https://example.com/1",
        apply_url="https://example.com/1/apply",
        title="Senior  Software Engineer",
        title_norm="senior software engineer",
        company_name="Acme GmbH",
        company_name_norm="acme",
        location_text="Berlin, Germany",
        work_mode="hybrid",
        country_codes=("DE",),
        remote_countries=None,
        employment_type="full_time",
        language="en",
        source_posted_at=days_ago(3),
        description_short=ENGLISH,
        content_hash=content_hash(raw, "Acme GmbH"),
        rules_version=RULES_VERSION,
    )


def test_unlisted(checker: JobChecker) -> None:
    assert check(checker, job(is_listed=False)) == Reject("unlisted")


@pytest.mark.parametrize(
    "title",
    [
        "Freelance Designer",
        "Designer (Freelancer)",
        "Freiberuflicher Texter (m/w/d)",
        "AUTÓNOMO",
        unicodedata.normalize("NFD", "AUTÓNOMO"),
        "Conductor autonomo",
        "Consultant indépendant",
        "Gig-Worker",
    ],
)
def test_freelance(checker: JobChecker, title: str) -> None:
    assert check(checker, job(title=title)) == Reject("freelance")


@pytest.mark.parametrize("title", ["Gigabit Network Engineer", "Gigafactory Technician"])
def test_not_freelance(checker: JobChecker, title: str) -> None:
    accepted(checker, job(title=title))


@pytest.mark.parametrize("keywords", [("gig",), (), ("",)])
def test_custom_freelance_keywords(parts: dict[str, Any], keywords: tuple[str, ...]) -> None:
    accepted(JobChecker(**parts, freelance_keywords=keywords), job(title="Freelance Designer"))


def test_keyword_with_punctuation_at_its_ends(parts: dict[str, Any]) -> None:
    checker = JobChecker(**parts, freelance_keywords=("(freelance)",))
    assert check(checker, job(title="Designer (Freelance)")) == Reject("freelance")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("FullTime", "full_time"),
        ("PartTime", "part_time"),
        ("Intern", "intern"),
        ("Contract", "contract"),
        ("Temporary", "temporary"),
        ("Seasonal", "unknown"),
    ],
)
def test_ashby_employment_type(checker: JobChecker, value: str, expected: str) -> None:
    raw = job(title="Marketing Internship", employment_type=value)
    assert accepted(checker, raw).employment_type == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Marketing Intern", "intern"),
        ("Marketing Internship", "intern"),
        ("Praktikum Marketing", "intern"),
        ("Werkstudent Marketing", "intern"),
        ("Werkstudentin Marketing", "intern"),
        ("Part-Time Barista", "part_time"),
        ("Barista, part time", "part_time"),
        ("Barista in Teilzeit", "part_time"),
        ("Data Analyst (Contract)", "contract"),
        ("Temporary Office Assistant", "temporary"),
        ("Internal Auditor", "unknown"),
        ("International Sales", "unknown"),
        ("Temporary Contract Part-Time Intern", "intern"),
        ("Temporary Contract, Part-Time", "part_time"),
        ("Temporary Contract Recruiter", "contract"),
    ],
)
def test_employment_type_from_title(checker: JobChecker, title: str, expected: str) -> None:
    assert accepted(checker, job(title=title)).employment_type == expected


@pytest.mark.parametrize(
    ("posted", "first_seen", "stale"),
    [
        (61, None, True),
        (59, None, False),
        (60, None, False),
        (1, 61, True),
        (61, 1, True),
        (None, 61, True),
        (None, 59, False),
        (None, None, False),
    ],
)
def test_stale(
    checker: JobChecker, posted: int | None, first_seen: int | None, stale: bool
) -> None:
    raw = job(source_posted_at=None if posted is None else days_ago(posted))
    first_seen_at = None if first_seen is None else days_ago(first_seen)
    result = check(checker, raw, first_seen_at=first_seen_at)
    assert result == Reject("stale") if stale else isinstance(result, Accept)


@pytest.mark.parametrize(
    "company",
    [
        "ACME",
        "Acme Inc.",
        "Acme, Inc",
        "Acme,Inc.",
        "acme  S.A.",
        "Acme B.V.",
        "Acme SAS",
        "Acme Ltd, LLC",
    ],
)
def test_duplicate_on_another_board(checker: JobChecker, company: str) -> None:
    keys = {duplicate_key(company, "software  ENGINEER", "berlin, germany")}
    assert check(checker, job(), other_board_keys=keys) == Reject("duplicate")


def test_not_a_duplicate(checker: JobChecker) -> None:
    keys = {
        duplicate_key("Acme", "Software Engineer", "Munich, Germany"),
        duplicate_key("Acme", "Data Engineer", "Berlin, Germany"),
        duplicate_key("Acme AG Partners", "Software Engineer", "Berlin, Germany"),
    }
    accepted(checker, job(), other_board_keys=keys)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("SA", "sa"),
        (", Inc", ", inc"),
        ("AG Inc", "ag"),
        ("Visa", "visa"),
        ("SA Power", "sa power"),
    ],
)
def test_company_name_keeps_its_core(checker: JobChecker, name: str, expected: str) -> None:
    assert accepted(checker, job(), company_name=name).company_name_norm == expected


def test_language(checker: JobChecker) -> None:
    raw = job(title="Ingeniero de software", description=SPANISH)
    assert accepted(checker, raw).language == "es"


def test_undetected_language(checker: JobChecker) -> None:
    raw = job(title="123 🙂", description="")
    assert check(checker, raw) == Reject("language_undetected")


@pytest.mark.parametrize("work_mode", ["OnSite", "Hybrid"])
def test_unknown_country(checker: JobChecker, work_mode: str) -> None:
    raw = job(location_text="Headquarters", work_mode=work_mode)
    assert check(checker, raw) == Reject("country_unknown")


@pytest.mark.parametrize("work_mode", ["OnSite", "Hybrid"])
@pytest.mark.parametrize("text", ["Barcelona", "Hybrid - Vancouver"])
def test_a_city_without_a_country_is_kept(checker: JobChecker, text: str, work_mode: str) -> None:
    new = accepted(checker, job(location_text=text, work_mode=work_mode))
    assert (new.country_codes, new.remote_countries, new.location_text) == ((), None, text)


@pytest.mark.parametrize("text", ["Hybrid", "N/A"])
@pytest.mark.parametrize("office_names", [(), ("Headquarters",), ("Barcelona",)])
def test_no_country_and_no_city(
    checker: JobChecker, text: str, office_names: tuple[str, ...]
) -> None:
    raw = job(location_text=text, office_names=office_names)
    assert check(checker, raw) == Reject("country_unknown")


def test_country_from_an_office_name(checker: JobChecker) -> None:
    new = accepted(checker, job(location_text="Hybrid", office_names=("Engineering", "Spain")))
    assert (new.country_codes, new.location_text) == (("ES",), "Hybrid")


def test_remote_without_countries_is_kept(checker: JobChecker) -> None:
    new = accepted(checker, job(location_text="Remote"))
    assert (new.work_mode, new.country_codes, new.remote_countries) == ("remote", (), None)


@pytest.mark.parametrize(
    ("description", "length"),
    [
        ("word " * 799 + "words", 4000),  # exactly the limit
        ("word " * 799 + "words and more", 4000),  # the last word just fits
        ("word " * 799 + "longer and more", 3994),  # the last word does not fit
        ("x" * 5000, 4000),
        ("\n" + "x" * 5000, 4000),
        ("Intro\n" + "x" * 5000, 4000),  # no gap near the limit
    ],
)
def test_description_is_cut(checker: JobChecker, description: str, length: int) -> None:
    short = accepted(checker, job(description=description)).description_short
    assert len(short) == length
    assert description.strip().startswith(short)


def test_light_mode_job_cannot_be_checked(checker: JobChecker) -> None:
    with pytest.raises(ValueError, match="description"):
        check(checker, job(description=None))


def test_first_failure_gives_the_reason(checker: JobChecker) -> None:
    raw = job(
        is_listed=False,
        title="Freelance 🙂",
        source_posted_at=days_ago(90),
        location_text="Headquarters",
        description="",
    )
    fixes: list[tuple[str, dict[str, Any]]] = [
        ("unlisted", {"is_listed": True}),
        ("freelance", {"title": "123 🙂"}),
        ("stale", {"source_posted_at": days_ago(1)}),
        ("duplicate", {"apply_url": "https://example.com"}),  # fixed by the empty keys below
        ("language_undetected", {"title": "Engineer", "description": ENGLISH}),
        ("country_unknown", {"location_text": "Berlin"}),
    ]
    keys = {duplicate_key("Acme", "123 🙂", "Headquarters")}
    for reason, fix in fixes:
        assert check(checker, raw, other_board_keys=keys) == Reject(reason)
        raw = dataclasses.replace(raw, **fix)
        if reason == "duplicate":
            keys = set()
    accepted(checker, raw)


def test_board(checker: JobChecker) -> None:
    good = job(external_id="good")
    unlisted = job(external_id="unlisted", is_listed=False)
    gigs = [job(external_id=f"gig-{n}", title="Gig Worker") for n in range(2)]
    old = job(external_id="old")
    result = check_board(
        checker, [good, unlisted, *gigs, old], first_seen={"old": days_ago(61), "good": NOW}
    )
    assert [new.external_id for new in result.accepted] == ["good"]
    assert result.rejected == [
        RejectedJob(unlisted, "unlisted"),
        RejectedJob(gigs[0], "freelance"),
        RejectedJob(gigs[1], "freelance"),
        RejectedJob(old, "stale"),
    ]
    assert result.skipped == 0
    assert result.rejections_by_reason == {"unlisted": 1, "freelance": 2, "stale": 1}


@pytest.mark.parametrize(
    "dates",
    [
        {"source_posted_at": days_ago(2)},
        {"source_posted_at": days_ago(9), "source_updated_at": days_ago(2)},
    ],
)
def test_board_skips_an_unchanged_rejection(
    checker: JobChecker, dates: dict[str, datetime]
) -> None:
    first = check_board(checker, [job(title="Freelancer", **dates)])
    earlier = {r.job.external_id: rejection(r.job, source_date(r.job)) for r in first.rejected}
    again = job(title="Freelancer", **dates)
    second = check_board(checker, [again], earlier_rejections=earlier)
    assert second == BoardChecks(accepted=[], rejected=[], skipped=1)
    assert not second.rejections_by_reason


@pytest.mark.parametrize(
    ("dates", "recorded"),
    [
        ({"source_posted_at": days_ago(9), "source_updated_at": days_ago(1)}, days_ago(2)),
        ({"source_posted_at": days_ago(1)}, None),
        ({}, None),
        ({}, days_ago(2)),
    ],
)
def test_board_checks_a_changed_or_undated_rejection(
    checker: JobChecker, dates: dict[str, datetime], recorded: datetime | None
) -> None:
    raw = job(**dates)
    result = check_board(checker, [raw], earlier_rejections={"1": rejection(raw, recorded)})
    assert (len(result.accepted), result.skipped) == (1, 0)


@pytest.mark.parametrize("copy_remains", [True, False])
def test_board_checks_a_duplicate_again(checker: JobChecker, copy_remains: bool) -> None:
    raw = job(source_posted_at=days_ago(2))
    keys = {duplicate_key("Acme", raw.title, raw.location_text)} if copy_remains else set()
    earlier = {"1": rejection(raw, source_date(raw), "duplicate")}
    result = check_board(checker, [raw], other_board_keys=keys, earlier_rejections=earlier)
    assert result.rejected == ([RejectedJob(raw, "duplicate")] if copy_remains else [])
    assert (len(result.accepted), result.skipped) == (0 if copy_remains else 1, 0)


@pytest.mark.parametrize("is_listed", [True, False])
def test_board_checks_an_unlisted_job_again_once_listed(
    checker: JobChecker, is_listed: bool
) -> None:
    raw = job(source_posted_at=days_ago(2), is_listed=is_listed)
    unlisted = dataclasses.replace(raw, is_listed=False)
    earlier = {"1": rejection(unlisted, source_date(raw), "unlisted")}
    result = check_board(checker, [raw], earlier_rejections=earlier)
    assert not result.rejected
    assert (len(result.accepted), result.skipped) == ((1, 0) if is_listed else (0, 1))


@pytest.mark.parametrize(
    "reason", ["freelance", "stale", "language_undetected", "country_unknown"]
)
def test_board_skips_other_reasons_while_the_date_is_unchanged(
    checker: JobChecker, reason: str
) -> None:
    raw = job(source_posted_at=days_ago(2))
    earlier = {"1": rejection(raw, source_date(raw), reason)}
    result = check_board(checker, [raw], earlier_rejections=earlier)
    assert result == BoardChecks(accepted=[], rejected=[], skipped=1)


def test_board_checks_an_edited_job_with_the_same_date_again(checker: JobChecker) -> None:
    before = job(title="Freelance Designer", source_posted_at=days_ago(2))
    earlier = {"1": rejection(before, source_date(before))}
    edited = dataclasses.replace(before, title="Designer")
    result = check_board(checker, [edited], earlier_rejections=earlier)
    assert (len(result.accepted), result.skipped) == (1, 0)


@pytest.mark.parametrize(
    "recorded",
    [
        {"rules_version": RULES_VERSION - 1},
        {"rules_version": None},
        {"content_hash": None},
    ],
)
def test_board_checks_a_rejection_by_other_rules_again(
    checker: JobChecker, recorded: dict[str, None | int]
) -> None:
    raw = job(source_posted_at=days_ago(2))
    earlier = {"1": dataclasses.replace(rejection(raw, source_date(raw)), **recorded)}
    result = check_board(checker, [raw], earlier_rejections=earlier)
    assert (len(result.accepted), result.skipped) == (1, 0)


@pytest.mark.parametrize(
    ("title", "version", "current"),
    [
        ("Software Engineer", RULES_VERSION, True),
        ("Designer", RULES_VERSION, False),
        ("Software Engineer", RULES_VERSION - 1, False),
        ("Software Engineer", None, False),
    ],
)
def test_stored_job_is_current(
    checker: JobChecker, title: str, version: int | None, current: bool
) -> None:
    stored = StoredPosting(content_hash(job(), "Acme"), NOW, version)
    assert checker.is_current(job(title=title), "Acme", stored) == current


def test_content_hash_of_a_job_without_office_names_is_stable() -> None:
    # Recorded before the field was added; a new hash embeds every stored job again
    expected = "0188aa50f4f3fe57955ccf52da5b79fab7c351b28ad4e6fcc7a6e074f40f6823"
    assert content_hash(job(), "Acme") == expected


def test_content_hash_ignores_only_the_dates() -> None:
    raw = job()
    original = content_hash(raw, "Acme")
    dates = {"source_posted_at": NOW, "source_updated_at": NOW}
    assert content_hash(dataclasses.replace(raw, **dates), "Acme") == original
    changes: dict[str, Any] = {
        "external_id": "2",
        "url": "https://example.com/2",
        "apply_url": "https://example.com/apply",
        "title": "Engineer",
        "location_text": "Munich",
        "work_mode": "Remote",
        "countries": (Place("Berlin", "DE"),),
        "employment_type": "Intern",
        "description": ENGLISH + " " * 5000 + "More.",
        "is_listed": False,
        "office_names": ("Spain",),
    }
    assert changes.keys() | dates.keys() == {field.name for field in dataclasses.fields(RawJob)}
    hashes = {content_hash(dataclasses.replace(raw, **{k: v}), "Acme") for k, v in changes.items()}
    assert len(hashes | {original, content_hash(raw, "Other")}) == len(changes) + 2
