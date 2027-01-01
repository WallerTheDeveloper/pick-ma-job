"""Reads a job's work mode and countries from its location text, offline.

Place names come from GeoNames (https://www.geonames.org, CC BY 4.0); the files are
downloaded by `scripts/fetch_geonames.sh`. A place that can't be read for certain gives
no country: a wrong country misleads the user more than a missing one.

A change to this file needs a higher `RULES_VERSION` in `core/checks.py`.
"""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NamedTuple

from core.models import Place, RawJob

WorkMode = Literal["onsite", "hybrid", "remote"]

WORLDWIDE = ("*",)

_DOMINANCE = 10  # how many times larger the largest city of a shared name must be

# Hand list, by country: native and short names that GeoNames has no column for
_ALIASES = {
    "AE": "UAE, Emirates",
    "AT": "Österreich",
    "BA": "Bosnia, Bosnia-Herzegovina",
    "BE": "België, Belgique, Belgien",
    "BR": "Brasil",
    "CH": "Schweiz, Suisse, Svizzera",
    "CI": "Côte d'Ivoire",
    "CN": "PRC, People's Republic of China",
    "CV": "Cape Verde",
    "CZ": "Czech Republic, Česko, Česká republika",
    "DE": "Deutschland, Allemagne, Alemania",
    "DK": "Danmark",
    "EE": "Eesti",
    "ES": "España, Espagne",
    "FI": "Suomi",
    "FR": "Frankreich, Francia",
    "GB": "UK, Great Britain, Britain, England, Scotland, Wales, Northern Ireland",
    "GR": "Hellas",
    "HR": "Hrvatska",
    "HU": "Magyarország",
    "IE": "Éire",
    "IT": "Italia, Italie, Italien",
    "KR": "Korea, Republic of Korea",
    "LT": "Lietuva",
    "LV": "Latvija",
    "MK": "Macedonia",
    "MM": "Burma",
    "MO": "Macau",
    "NL": "Nederland, Holland, Pays-Bas, Niederlande",
    "NO": "Norge",
    "PL": "Polska",
    "PS": "Palestine",
    "RS": "Srbija",
    "RU": "Russian Federation",
    "SA": "KSA",
    "SE": "Sverige",
    "SI": "Slovenija",
    "SK": "Slovensko",
    "TL": "East Timor",
    "TR": "Türkiye",
    # "New England" is here because its last word is a name of the United Kingdom
    "US": "USA, United States of America, Estados Unidos, États-Unis, New England",
    "VN": "Viet Nam",
}
_CITY_ALIASES = {"sf": "san francisco", "nyc": "new york city", "cdmx": "mexico city"}

_DEFUNCT = frozenset({"AN", "CS"})
_NOT_A_CODE = frozenset({"NA"})  # written for North America or "not available", not Namibia

# Postal code -> GeoNames admin1 code. For the US the two are the same.
_STATE_CODES = {
    "CA": "AB:01 BC:02 MB:03 NB:04 NL:05 NS:07 ON:08 PE:09 QC:10 SK:11 YT:12 NT:13 NU:14",
    "AU": "ACT:01 NSW:02 NT:03 QLD:04 SA:05 TAS:06 VIC:07 WA:08",
}
_STATE_COUNTRIES = ("US", "CA", "AU")
_NEEDS_CITY = frozenset({"victoria"})  # a state, but also a city in many countries
_CITY_STATES = frozenset({"new york", "washington", "quebec"})  # `London, New York` is a list
_CITY_STATE_CODES = frozenset({"NY", "DC"})  # so is `London, NY`


def _listed(names: str) -> frozenset[str]:
    return frozenset(names.split(", "))


_EU = _listed(
    "AT, BE, BG, CY, CZ, DE, DK, EE, ES, FI, FR, GR, HR, HU, "
    "IE, IT, LT, LU, LV, MT, NL, PL, PT, RO, SE, SI, SK"
)
_EEA = _EU | {"IS", "LI", "NO"}
_GROUPS = {
    "eu": _EU,
    "european union": _EU,
    "eea": _EEA,
    "european economic area": _EEA,
    "dach": frozenset({"AT", "CH", "DE"}),
    "nordics": frozenset({"DK", "FI", "IS", "NO", "SE"}),
}
_WORLDWIDE_WORDS = frozenset({"worldwide", "anywhere", "global"})
# What may stand beside a worldwide word without limiting it, as in `Anywhere in the world`
_WORLDWIDE_REST = _WORLDWIDE_WORDS | {"world", "in", "the", "within", "from", "work"}
_MIDDLE_EAST = _listed("AE, BH, CY, EG, IL, IQ, IR, JO, KW, LB, OM, PS, QA, SA, SY, TR, YE")
_CAUCASUS = _listed("AM, AZ, GE")
_CENTRAL_AMERICA = _listed("BS, BZ, CR, CU, DO, GT, HN, HT, JM, MX, NI, PA, PR, SV, TT")
_LATAM = (_listed("SA"), _CENTRAL_AMERICA)
_NONE: frozenset[str] = frozenset()
# Broad word -> the GeoNames continents and the further countries it may cover. Where its
# edges are disputed, the country is in: `Istanbul, Europe` is one place, not a list.
_BROAD_AREAS = {
    "emea": (_listed("EU, AF"), _MIDDLE_EAST | _CAUCASUS),
    "apac": (_listed("AS, OC"), _NONE),
    "latam": _LATAM,
    "latin america": _LATAM,
    "amer": (_listed("NA, SA"), _NONE),
    "americas": (_listed("NA, SA"), _NONE),
    "samer": (_listed("SA"), _NONE),
    "south america": (_listed("SA"), _NONE),
    "na": (_listed("NA"), _NONE),
    "north america": (_listed("NA"), _NONE),
    "central america": (_NONE, _CENTRAL_AMERICA),
    "mena": (_listed("AF"), _MIDDLE_EAST),
    "middle east": (_NONE, _MIDDLE_EAST),
    "europe": (_listed("EU"), _CAUCASUS | {"CY", "TR"}),
    "asia": (_listed("AS"), _NONE),
    "africa": (_listed("AF"), _NONE),
    "oceania": (_listed("OC"), _NONE),
    "anz": (_NONE, _listed("AU, NZ")),
    "benelux": (_NONE, _listed("BE, LU, NL")),
    "scandinavia": (_NONE, _GROUPS["nordics"]),
}
# `Hong Kong, China` is one place: these have their own code, but are written with their state
_PART_OF = {"HK": "CN", "MO": "CN"}
_EXCLUSION = re.compile(r"\b(?:except|excluding|outside)\b")

_REMOTE = r"\b(?<!not )(?<!non )(?:remote|anywhere|home ?office|teletravail|remoto"
_HYBRID = r"\bh[iy]brid[eo]?\b"
_TEXT_MODES: tuple[tuple[WorkMode, re.Pattern[str]], ...] = (
    ("remote", re.compile(_REMOTE + r"|home based|distributed)\b")),
    ("hybrid", re.compile(_HYBRID)),
)
# In a title these words can also describe the product, not the job
_TITLE_MODES: tuple[tuple[WorkMode, re.Pattern[str]], ...] = (
    (
        "remote",
        re.compile(
            _REMOTE + r")\b(?! (?:sens|control|access|monitor|desktop|patient|diagnos|vehicle))"
        ),
    ),
    (
        "hybrid",
        re.compile(_HYBRID + r"(?! (?:cloud|infra|vehicle|electric|powertrain|mobile|app|search))"),
    ),
)

_PIECE_SPLIT = re.compile(r"[;|/•·\n]")
_CONJUNCTION = re.compile(r"(?<!,)\s+(?:or|OR|Or)\s+|,\s+or\s+|,?\s+(?:and|AND|And|&)\s+")
_ELEMENT_SPLIT = re.compile(r"[,:()\[\]]|\s*[–—]\s*|\s+-+\s*|-+\s+")
_FILLER = re.compile(
    r"\b(?:fully|distributed|remote(?:ly)?|anywhere|h[iy]brid[eo]?|teletravail|remoto|on-?site"
    r"|home[ -]?office|home[ -]based|offices?|hq|headquarters|based|friendly|first|only"
    r"|travel[ -]required|warehouse|greater|bay area|area|metro(?:politan)?"
    r"|(?:east|west) coast|\d+)\b",
    re.IGNORECASE,
)
_REMOTE_ITEM = re.compile(r"\bremote\b", re.IGNORECASE)
_LEADING_WORDS = re.compile(r"^(?:(?:in|within|from|the)\s+)+", re.IGNORECASE)
_LETTERS = str.maketrans(
    {"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ı": "i", "æ": "ae", "Æ": "AE"}
    | {"œ": "oe", "Œ": "OE", "‐": "-", ".": None, "'": None, "’": None, "ʼ": None, "`": None}
)


@dataclass(frozen=True, slots=True)
class ParsedLocation:
    """Where a job can be done, as sorted ISO alpha-2 codes.

    `country_codes` is for on-site and hybrid jobs; `()` means unknown. `remote_countries`
    is for remote jobs; `("*",)` means worldwide and None means unknown.
    """

    work_mode: WorkMode
    country_codes: tuple[str, ...]
    remote_countries: tuple[str, ...] | None


class _Reading(NamedTuple):
    """One meaning of a name or code: a state, or a whole country if `admin1` is None."""

    country: str
    admin1: str | None = None


class _City(NamedTuple):
    country: str
    admin1: str
    population: int
    is_main_name: bool  # false for an alternate name


class _Element(NamedTuple):
    text: str
    leads: bool = False  # a code written before its place, as in `US-SF`
    is_remote_item: bool = False  # written together with "remote", as in `UK-Remote`


@dataclass(slots=True)
class _Outcome:
    country: str
    source: Literal["country", "state", "city"]
    qualifies: bool = False  # belongs to the element beside it


class LocationParser:
    """Holds the GeoNames index; build one and reuse it."""

    def __init__(self, geonames_dir: Path) -> None:
        """Load the index. Raises FileNotFoundError if a GeoNames file is missing."""
        self._names: dict[str, tuple[_Reading, ...]] = {}
        self._codes: dict[str, tuple[_Reading, ...]] = {}
        self._cities: dict[str, tuple[_City, ...]] = {}
        self._regions: dict[str, frozenset[str]] = {}  # first-level region -> its countries
        self._continents: dict[str, str] = {}
        # States first: where a code has a state and a country reading, the state is preferred
        self._load_states(geonames_dir / "admin1CodesASCII.txt")
        self._load_countries(geonames_dir / "countryInfo.txt")
        self._load_cities(geonames_dir / "cities15000.txt")

    def parse(self, job: RawJob) -> ParsedLocation:
        """Read the work mode, then the countries that matter for it."""
        mode = _work_mode(job)
        remote = mode == "remote"
        countries = self._place_countries(job.countries, remote)
        if not remote:
            if not countries:
                countries = self._named_countries(job.location_text)
            if not countries:
                countries = self._office_countries(job)
            return ParsedLocation(mode, tuple(sorted(countries)), None)
        if countries:
            is_worldwide = countries.issuperset(WORLDWIDE)
            return ParsedLocation(mode, (), WORLDWIDE if is_worldwide else tuple(sorted(countries)))
        return ParsedLocation(mode, (), self._remote_countries(job.location_text))

    def names_city(self, text: str) -> bool:
        """Whether a location names a city in GeoNames, even one that several countries have."""
        return bool(self._named_cities(text))

    def _named_countries(self, text: str) -> set[str]:
        return {country for piece in self._pieces(text) for country in self._resolve(piece)[0]}

    def _named_cities(self, text: str) -> list[_City]:
        return [
            city
            for piece in self._pieces(text)
            if not _EXCLUSION.search(piece.casefold())
            for element in self._elements(piece)
            if not _is_region(element.text)
            and (_normalize(element.text) in _NEEDS_CITY or not self._readings(element.text))
            for city in self._find_cities(element.text)
        ]

    def _office_countries(self, job: RawJob) -> set[str]:
        """The countries in the office names that don't contradict a city in the location."""
        found = {code for name in job.office_names for code in self._named_countries(name)}
        cities = self._named_cities(job.location_text) if found else []
        return found & {city.country for city in cities} if cities else found

    def _load_states(self, path: Path) -> None:
        for code, name, *_ in _rows(path):
            country, admin1 = code.split(".", 1)
            key = _normalize(name)
            self._regions[key] = self._regions.get(key, frozenset()) | {country}
            if country in _STATE_COUNTRIES:
                self._names[_normalize(name)] = (_Reading(country, admin1),)
                if country == "US":
                    _add(self._codes, admin1, _Reading(country, admin1))
        for country, codes in _STATE_CODES.items():
            for code, admin1 in (pair.split(":") for pair in codes.split()):
                _add(self._codes, code, _Reading(country, admin1))

    def _load_countries(self, path: Path) -> None:
        for alpha2, alpha3, _, _, name, _, _, _, continent, *_ in _rows(path):
            if alpha2 in _DEFUNCT:
                continue
            self._continents[alpha2] = continent
            reading = _Reading(alpha2)
            for code in {alpha2, alpha3} - _NOT_A_CODE:
                _add(self._codes, code, reading)
            for alias in (name, *_ALIASES.get(alpha2, "").split(", ")):
                key = _normalize(alias).removeprefix("the ")
                if key:
                    _add(self._names, key, reading)
                if alias.isupper():
                    _add(self._codes, alias, reading)

    def _load_cities(self, path: Path) -> None:
        for row in _rows(path):
            country = row[8]
            admin1 = row[10] if country in _STATE_COUNTRIES else ""
            population = int(row[14] or 0)
            # One tuple for all the names of a kind
            main = (_City(country, admin1, population, True),)
            alternate = (_City(country, admin1, population, False),)
            keys = {key: alternate for key in map(_normalize, row[3].split(",")) if len(key) >= 4}
            keys |= {_normalize(row[1]): main, _normalize(row[2]): main}
            for key, city in keys.items():
                # Latin script only, and no `of` or `to`, which are cities too
                if key.isascii() and len(key) >= 3:
                    self._cities[key] = self._cities.get(key, ()) + city

    def _place_countries(self, places: tuple[Place, ...], remote: bool) -> set[str]:
        """Read each place's country field, or its text if the field gives no country.

        Empty if no field gives a country: the location text is then read as a whole.
        """
        fields = [self._read_country_field(place.country or "", remote) for place in places]
        found = {country for countries in fields for country in countries}
        if not found:
            return found
        for place, countries in zip(places, fields, strict=True):
            if not countries:
                found.update(
                    self._remote_countries(place.text) or ()
                    if remote
                    else self._named_countries(place.text)
                )
        return found

    def _read_country_field(self, value: str, with_groups: bool) -> set[str]:
        """Read an Ashby `addressCountry`, where a code is always a country."""
        found: set[str] = set()
        for piece in self._pieces(value):
            for part in piece.split(","):
                key = _normalize(part)
                readings = self._codes.get(key.upper()) or self._lookup_name(key)
                found.update(r.country for r in readings if r.admin1 is None)
                if with_groups:
                    found |= _GROUPS.get(key, frozenset())
        return found

    def _remote_countries(self, text: str) -> tuple[str, ...] | None:
        found: set[str] = set()
        possible: set[str] = set()
        incomplete = False
        for piece in self._pieces(text):
            words = f" {re.sub(r'[^a-z0-9]+', ' ', _normalize(piece))} "
            if _EXCLUSION.search(words):
                incomplete = True
                continue
            named, unsettled = self._resolve(piece)
            possible |= unsettled
            countries = set(named)
            for name, members in _GROUPS.items():
                # `Berlin, Germany, EU` is one country; `EU, UK` is all of them
                if f" {name} " in words and not (named and named <= members):
                    countries |= members
            areas = self._broad_areas(piece)
            if countries:
                found |= countries
                # `London, EMEA` is one place; `Toronto, EMEA` is a list with an open end
                incomplete |= not all(self._covers(area, countries) for area in areas)
            elif any(f" {word} " in words for word in _WORLDWIDE_WORDS):
                rest = " ".join(_normalize(element.text) for element in self._elements(piece))
                if _WORLDWIDE_REST.issuperset(re.findall(r"\w+", rest)):
                    return WORLDWIDE
                incomplete = True  # `Anywhere in Europe`
            elif areas:
                incomplete = True
        if incomplete or not found or not possible <= found:
            return None
        return tuple(sorted(found))

    def _broad_areas(self, piece: str) -> list[tuple[frozenset[str], frozenset[str]]]:
        # Without the country names, because South Africa is not all of Africa
        texts = [e.text for e in self._elements(piece) if not self._readings(e.text)]
        words = f" {' / '.join(re.sub(r'[^a-z0-9]+', ' ', _normalize(text)) for text in texts)} "
        return [area for word, area in _BROAD_AREAS.items() if f" {word} " in words]

    def _covers(self, area: tuple[frozenset[str], frozenset[str]], countries: set[str]) -> bool:
        continents, members = area
        return all(c in members or self._continents.get(c) in continents for c in countries)

    def _pieces(self, text: str) -> Iterator[str]:
        """Split a text into parts that are each read on their own."""
        for part in _PIECE_SPLIT.split(_plain(text)):
            start = 0
            for match in _CONJUNCTION.finditer(part):
                if not self._inside_name(part[start : match.start()], part[match.end() :]):
                    yield part[start : match.start()]
                    start = match.end()
            yield part[start:]

    def _inside_name(self, left: str, right: str) -> bool:
        """Whether an "and" belongs to a name, as in Trinidad and Tobago."""
        before, after = _normalize(left).split(), _normalize(right.split(",")[0]).split()
        return any(
            " ".join([*before[-i:], "and", *after[:j]]) in self._names
            for i in range(1, min(len(before), 6) + 1)
            for j in range(1, min(len(after), 6) + 1)
        )

    def _elements(self, piece: str) -> list[_Element]:
        parts = [
            (part, bool(_REMOTE_ITEM.search(item)))
            for item in _ELEMENT_SPLIT.split(piece)
            for part in map(_clean, _ELEMENT_SPLIT.split(_FILLER.sub(" ", item)))
            if part
        ]
        elements: list[_Element] = []
        following_texts = [*(text for text, _ in parts[1:]), ""]
        for (part, is_remote), following in zip(parts, following_texts, strict=False):
            # In `Jamaica Plain, MA` the state says that Jamaica is not the country
            in_state = _normalize(following) not in _CITY_STATES and any(
                reading.admin1 for reading in self._readings(following)
            )
            elements += [
                element._replace(is_remote_item=is_remote)
                for element in self._break_up(part, codes_only=in_state)
            ]
        return elements

    def _break_up(self, text: str, codes_only: bool) -> list[_Element]:
        """Separate the codes and names at the start or end of an element from the rest."""
        words = re.split(r"[\s-]+", text)
        if len(words) == 1 or self._readings(text) or _normalize(text) in self._cities:
            return [_Element(text)]
        first, last = words[0], words[-1]
        if len(first) == 2 and first in self._codes:
            return [_Element(first, True), *self._break_up(" ".join(words[1:]), codes_only)]
        if last in self._codes:
            return [*self._break_up(" ".join(words[:-1]), codes_only), _Element(last)]
        for size in range(0 if codes_only else len(words) - 1, 0, -1):
            head, tail = " ".join(words[:size]), " ".join(words[-size:])
            if self._lookup_name(_normalize(tail)):
                return [*self._break_up(" ".join(words[:-size]), codes_only), _Element(tail)]
            if self._lookup_name(_normalize(head)):
                return [_Element(head), *self._break_up(" ".join(words[size:]), codes_only)]
        return [_Element(text)]

    def _lookup_name(self, key: str) -> tuple[_Reading, ...]:
        return self._names.get(key.removeprefix("the "), ())

    def _readings(self, text: str) -> tuple[_Reading, ...]:
        """The state and country meanings of an element; codes count only in upper case."""
        return self._codes.get(text) or self._lookup_name(_normalize(text))

    def _resolve(self, piece: str) -> tuple[set[str], set[str]]:
        """Find the countries of one piece; explicit countries beat states and cities.

        The second set holds every country that an unsettled code or name could mean.
        """
        if _EXCLUSION.search(piece.casefold()):
            return set(), set()
        elements = self._elements(piece)
        outcomes: list[_Outcome | None] = []
        for element in elements:
            readings = self._readings(element.text)
            country = readings[0].country if readings else self._city_country(element.text)
            source: Literal["country", "city"] = "country" if readings else "city"
            outcomes.append(_Outcome(country, source) if country else None)
        unsettled: set[int] = set()
        for index, element in enumerate(elements):
            if any(reading.admin1 for reading in self._readings(element.text)):
                self._resolve_state(elements, outcomes, unsettled, index)
        possible: set[str] = set()
        for index in unsettled:
            meanings = {reading.country for reading in self._readings(elements[index].text)}
            after = outcomes[index + 1] if index + 1 < len(outcomes) else None
            # The country in `Georgia, USA` settles the state before it
            if not (after and after.source == "country" and after.country in meanings):
                possible |= meanings
        self._drop_misreadings(elements, outcomes)
        found = [
            (outcome, element)
            for outcome, element in zip(outcomes, elements, strict=True)
            if outcome
        ]
        explicit = {outcome.country for outcome, _ in found if outcome.source == "country"}
        if not explicit:
            return {outcome.country for outcome, _ in found}, possible
        if all(element.is_remote_item for outcome, element in found if outcome.source == "country"):
            # `Dublin, UK-Remote` is a list, unless the UK has a Dublin
            explicit |= {
                outcome.country
                for outcome, element in found
                if not element.is_remote_item
                and not any(city.country in explicit for city in self._find_cities(element.text))
            }
        return explicit, possible

    def _drop_misreadings(
        self, elements: list[_Element], outcomes: list[_Outcome | None]
    ) -> None:
        """Drop the places that only say where the place before them is."""
        named = {outcome.country for outcome in outcomes if outcome and outcome.source == "country"}
        previous: _Outcome | None = None
        for index, outcome in enumerate(outcomes):
            if outcome and previous and outcome.country != previous.country:
                # Munster, in `Cork, Munster`, is the Irish province and not the German city
                regions = self._regions.get(_normalize(elements[index].text), frozenset())
                is_region = outcome.source == "city" and previous.country in regions
                # `Singapore, Hong Kong, China` is a list of countries
                is_state = (
                    outcome.source == "country"
                    and named == {previous.country, outcome.country}
                    and _PART_OF.get(previous.country) == outcome.country
                )
                if is_region or is_state:
                    outcomes[index] = None
                    continue
            previous = outcome or previous

    def _resolve_state(
        self,
        elements: list[_Element],
        outcomes: list[_Outcome | None],
        unsettled: set[int],
        index: int,
    ) -> None:
        """Settle an element that can be a state, using the place it qualifies.

        `unsettled` collects the elements whose meaning stays open.
        """
        text = elements[index].text
        readings = self._readings(text)
        is_code = text in self._codes
        before = index > 0 and not elements[index].leads
        beside = index - 1 if before else index + 1
        outcomes[index] = None
        unsettled.add(index)
        if beside < len(elements) and (before or not self._readings(elements[beside].text)):
            # `Munich, Bavaria, DE`: the city can stand further back than the region
            earlier = range(index - 2, -1, -1) if is_code and before else ()
            for position in (beside, *earlier):
                place = outcomes[position]
                fits = [r for r in readings if self._confirms(r, elements[position].text, place)]
                if not fits:
                    continue
                outcomes[index] = _outcome(fits[0], qualifies=True)
                unsettled.discard(position)
                # `US, CA` can be two countries; `US-CA` is one state
                is_list = (
                    position == beside
                    and place is not None
                    and place.source == "country"
                    and place.country == fits[0].country
                    and not elements[position].leads
                    and fits[0].admin1 is not None
                    and any(reading.admin1 is None for reading in readings)
                )
                if not is_list:
                    unsettled.discard(index)
                for other in {position, *range(position, index)}:
                    passed = outcomes[other]
                    # The code in `Chennai, TN, IN` is an Indian state, not Tennessee
                    is_misread = elements[other].text in self._codes or (
                        passed is not None and passed.source == "city"
                    )
                    replaceable = passed and (other == position or is_misread)
                    if replaceable and passed.country != fits[0].country:
                        outcomes[other] = None  # Lebanon, in `Lebanon, PA`
                return
            neighbor, place = elements[beside].text, outcomes[beside]
            in_list = text in _CITY_STATE_CODES and place and place.source == "city"
            is_place = neighbor not in self._codes and not _is_region(neighbor)
            if is_code and before and is_place and not in_list:
                states = [r for r in readings if r.admin1]
                # A country name before a code with two readings: `Germany, NL`, `Peru, IN`
                unclear = place and place.source == "country" and len(readings) > 1
                if len(states) == 1 and not unclear:
                    outcomes[index] = _outcome(states[0], qualifies=True)
                    unsettled.discard(index)
                outcomes[beside] = None
                return
            absorbs = not is_code and before and _normalize(text) not in _CITY_STATES | _NEEDS_CITY
            if absorbs and len(readings) == 1 and place and place.source == "city":
                outcomes[beside] = None  # `Paris, Maine` is not in France
        if len(readings) == 1 and _normalize(text) not in _NEEDS_CITY:
            outcomes[index] = _outcome(readings[0])
            unsettled.discard(index)

    def _confirms(self, reading: _Reading, neighbor: str, outcome: _Outcome | None) -> bool:
        """Whether the place beside a code or state name lies in this reading of it."""
        if outcome and outcome.source != "city" and outcome.country == reading.country:
            # A state lies in a country, but says nothing about another state
            return outcome.source == "country" or reading.admin1 is None
        if outcome and outcome.qualifies:  # the Ontario of `Toronto, Ontario` is no city
            return False
        return any(
            city.country == reading.country and reading.admin1 in (None, city.admin1)
            for city in self._find_cities(neighbor)
        )

    def _find_cities(self, text: str) -> tuple[_City, ...]:
        key = _normalize(text)
        return self._cities.get(_CITY_ALIASES.get(key, key), ())

    def _city_country(self, text: str) -> str | None:
        """The country of a city, if no other country has a city of that name near its size."""
        if _is_region(text):
            return None
        cities = self._find_cities(text)
        largest = max(cities, key=lambda city: city.population, default=None)
        if largest is None:
            return None
        # Rome is also an alternate name of a town in Togo, which must not hide the capital
        rivals = [city for city in cities if city.is_main_name or not largest.is_main_name]
        for city in rivals:
            if city.country != largest.country and (
                largest.population < _DOMINANCE * max(city.population, 1)
            ):
                return None
        return largest.country


def _work_mode(job: RawJob) -> WorkMode:
    match _normalize(job.work_mode or "").replace(" ", ""):
        case "onsite" | "hybrid" | "remote" as mode:
            return mode
    for text, modes in ((job.location_text, _TEXT_MODES), (job.title, _TITLE_MODES)):
        for mode, pattern in modes:
            if pattern.search(_normalize(text)):
                return mode
    return "onsite"


def _is_region(text: str) -> bool:
    return _normalize(text) in _BROAD_AREAS.keys() | _WORLDWIDE_WORDS | _GROUPS.keys()


def _outcome(reading: _Reading, qualifies: bool = False) -> _Outcome:
    return _Outcome(reading.country, "state" if reading.admin1 else "country", qualifies)


def _add(index: dict[str, tuple[_Reading, ...]], key: str, reading: _Reading) -> None:
    if reading not in index.get(key, ()):
        index[key] = (*index.get(key, ()), reading)


def _rows(path: Path) -> Iterator[list[str]]:
    with path.open(encoding="utf-8") as file:
        for line in file:
            if line.strip() and not line.startswith("#"):
                yield line.rstrip("\n").split("\t")


def _clean(text: str) -> str:
    return _LEADING_WORDS.sub("", " ".join(text.split()).strip(" -+*"))


def _plain(text: str) -> str:
    """Strip accents, dots and apostrophes, but keep the case: codes depend on it."""
    if text.isascii():
        return text.translate(_LETTERS)
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).translate(_LETTERS)


def _normalize(text: str) -> str:
    words = _plain(text).casefold().replace("-", " ").replace("&", " and ")
    return " ".join(words.split())
