"""The location parser, on a subset of GeoNames and on the full files if they are present."""

import dataclasses
import socket
from pathlib import Path
from typing import Any, NoReturn

import pytest

from core.location import LocationParser, ParsedLocation
from core.models import Place, RawJob
from tests.location.cases import EU, MATRIX, REAL, RULES, Case

SUBSET = Path(__file__).parent / "geonames"
FULL = Path(__file__).parents[2] / "data" / "geonames"


@pytest.fixture(scope="module")
def parser() -> LocationParser:
    return LocationParser(SUBSET)


@pytest.fixture(scope="module")
def full_parser() -> LocationParser:
    if not (FULL / "cities15000.txt").exists():
        pytest.skip("the full GeoNames files are not downloaded")
    return LocationParser(FULL)


def job(text: str, **fields: Any) -> RawJob:
    values: dict[str, Any] = {
        "external_id": "1",
        "url": "https://example.com/1",
        "apply_url": None,
        "title": "Engineer",
        "location_text": text,
        "work_mode": None,
        "countries": (),
        "employment_type": None,
        "source_posted_at": None,
        "description": None,
        "is_listed": True,
    }
    return RawJob(**values | fields)


def expected(mode: str, countries: str | None) -> ParsedLocation:
    codes = None if countries is None else tuple(sorted(countries.split()))
    if mode == "remote":
        return ParsedLocation("remote", (), codes)
    assert codes is not None
    return ParsedLocation("hybrid" if mode == "hybrid" else "onsite", codes, None)


def test_enough_real_strings_are_checked() -> None:
    assert len({text for text, *_ in REAL}) == len(REAL) >= 60


@pytest.mark.parametrize("case", MATRIX + REAL + RULES, ids=lambda case: case[0])
def test_location_text(parser: LocationParser, case: Case) -> None:
    text, mode, countries = case
    assert parser.parse(job(text)) == expected(mode, countries)


@pytest.mark.parametrize("case", MATRIX + REAL + RULES, ids=lambda case: case[0])
def test_location_text_on_the_full_files(full_parser: LocationParser, case: Case) -> None:
    text, mode, countries = case
    assert full_parser.parse(job(text)) == expected(mode, countries)


@pytest.mark.parametrize(
    ("text", "work_mode", "countries", "mode", "result"),
    [
        ("Berlin", "OnSite", ("Austria",), "onsite", "AT"),
        ("Berlin", "OnSite", ("Atlantis",), "onsite", "DE"),
        ("Berlin", "OnSite", (), "onsite", "DE"),
        ("London; Paris; Remote", "Hybrid", ("France", "USA"), "hybrid", "FR US"),
        ("Remote, Global", "Remote", ("CA",), "remote", "CA"),
        ("Remote", "Remote", ("US | EU",), "remote", EU + " US"),
        ("Remote", "Remote", ("Bosnia", "Czech Republic", "Korea"), "remote", "BA CZ KR"),
        ("Europe; Berlin", "Hybrid", ("European Union",), "hybrid", "DE"),
        ("Remote", "Remote", ("Georgia",), "remote", "GE"),
        ("Remote; Berlin", "OnSite", (), "onsite", "DE"),
        ("Berlin", "Remote", (), "remote", "DE"),
        ("Remote - Spain", "Elsewhere", (), "remote", "ES"),
    ],
)
def test_ashby_fields_come_first(
    parser: LocationParser,
    text: str,
    work_mode: str,
    countries: tuple[str, ...],
    mode: str,
    result: str,
) -> None:
    places = tuple(Place("", country) for country in countries)
    parsed = parser.parse(job(text, work_mode=work_mode, countries=places))
    assert parsed == expected(mode, result)


@pytest.mark.parametrize("work_mode", ["OnSite", "Hybrid", "Remote"])
@pytest.mark.parametrize(
    ("places", "result"),
    [
        ((("Denmark", None), ("Finland", "Finland")), "DK FI"),
        ((("Finland", "Finland"), ("Denmark", None)), "DK FI"),
        # The field wins over the text of its own place
        ((("Denmark", "Sweden"), ("Finland", None)), "FI SE"),
        # A field that can't be read counts as missing
        ((("Denmark", "Atlantis"), ("Finland", "Finland")), "DK FI"),
        ((("Denmark", "Atlantis"), ("Finland", None)), "DK FI"),
        # A place that can't be read changes nothing
        ((("Headquarters", None), ("Finland", "Finland")), "FI"),
        ((("Barcelona", None), ("Finland", "Finland")), "FI"),
        ((("Europe", None), ("Finland", "Finland")), "FI"),
        ((("Remote", None), ("Finland", "Finland")), "FI"),
        ((("", None), ("Finland", "Finland")), "FI"),
        ((("Anywhere except Denmark", None), ("Finland", "Finland")), "FI"),
    ],
)
def test_each_place_has_its_own_country(
    parser: LocationParser,
    places: tuple[tuple[str, str | None], ...],
    result: str,
    work_mode: str,
) -> None:
    text = "; ".join(text for text, _ in places if text)
    raw = job(text, work_mode=work_mode, countries=tuple(Place(*place) for place in places))
    assert parser.parse(raw) == expected(work_mode.lower(), result)


@pytest.mark.parametrize(
    ("other", "result"),
    [("Worldwide", "*"), ("EU", EU), ("Remote - Denmark", "DK FI")],
)
def test_a_remote_place_without_a_country(
    parser: LocationParser, other: str, result: str
) -> None:
    places = (Place("Finland", "Finland"), Place(other, None))
    raw = job(f"Finland; {other}", work_mode="Remote", countries=places)
    assert parser.parse(raw) == expected("remote", result)


@pytest.mark.parametrize(
    ("text", "title", "mode"),
    [
        ("Berlin", "Engineer (Remote)", "remote"),
        ("Berlin", "Engineer - Hybrid", "hybrid"),
        ("Hybrid - Berlin", "Remote Engineer", "hybrid"),
        ("Berlin", "Remote Sensing Engineer", "onsite"),
        ("Berlin", "Remote Sensing Engineer (Remote)", "remote"),
        ("Berlin", "Hybrid Cloud Engineer", "onsite"),
        ("Berlin", "Remoteness Analyst", "onsite"),
        ("Berlin", "Distributed Systems Engineer", "onsite"),
    ],
)
def test_title_is_read_after_the_location(
    parser: LocationParser, text: str, title: str, mode: str
) -> None:
    assert parser.parse(job(text, title=title)) == expected(mode, "DE")


@pytest.mark.parametrize(
    ("text", "office_names", "mode", "result"),
    [
        ("Hybrid", ("Spain",), "hybrid", "ES"),
        ("Hybrid", ("Spain", "London Office", "Sales"), "hybrid", "ES GB"),
        ("Hybrid", ("Headquarters", "EMEA", "Barcelona"), "hybrid", ""),
        ("Berlin", ("Spain",), "onsite", "DE"),
        # The office must not contradict the city
        ("Barcelona", ("Spain", "Germany"), "onsite", "ES"),
        ("Barcelona", ("Germany",), "onsite", ""),
        # An office does not say where a remote job can be done
        ("Remote", ("Spain",), "remote", None),
    ],
)
def test_office_names(
    parser: LocationParser,
    text: str,
    office_names: tuple[str, ...],
    mode: str,
    result: str | None,
) -> None:
    assert parser.parse(job(text, office_names=office_names)) == expected(mode, result)


@pytest.mark.parametrize(
    ("text", "names_city"),
    [
        ("Barcelona", True),
        ("Hybrid - Vancouver", True),
        ("Victoria", True),
        ("Hybrid", False),
        ("N/A", False),
        ("In-Office", False),
        ("Smallville, WA", False),
        ("Georgia", False),
        ("Hybrid (EU)", False),
        ("Anywhere except Barcelona", False),
        ("", False),
    ],
)
def test_names_city(parser: LocationParser, text: str, names_city: bool) -> None:
    assert parser.names_city(text) is names_city


def test_missing_data_fails_at_construction(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        LocationParser(tmp_path / "absent")


def test_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> NoReturn:
        raise AssertionError("the parser opened a socket")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    assert LocationParser(SUBSET).parse(job("Berlin")).country_codes == ("DE",)


def test_result_is_frozen(parser: LocationParser) -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        parser.parse(job("Berlin")).work_mode = "remote"  # type: ignore[misc]
