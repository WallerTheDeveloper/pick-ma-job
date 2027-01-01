"""Cuts the GeoNames subset in `geonames/` out of the full files; see README.md there."""

import shutil
import sys
from pathlib import Path

from core.location import _CITY_ALIASES, _normalize
from tests.location.cases import MATRIX, REAL, RULES

SUBSET = Path(__file__).parent / "geonames"
MAX_WORDS = 5


def _phrases(text: str) -> set[str]:
    """Every run of words in a text, which is more than the parser can look up."""
    words = _normalize("".join(c if c.isalnum() or c in "'’.-" else " " for c in text)).split()
    return {
        " ".join(words[start:end])
        for start in range(len(words))
        for end in range(start + 1, min(start + MAX_WORDS, len(words)) + 1)
    }


def main(full: Path) -> None:
    keys = set(_CITY_ALIASES.values())
    for text, *_ in MATRIX + REAL + RULES:
        keys |= _phrases(text)
    SUBSET.mkdir(exist_ok=True)
    shutil.copyfile(full / "countryInfo.txt", SUBSET / "countryInfo.txt")
    with (full / "admin1CodesASCII.txt").open(encoding="utf-8") as file:
        states = [
            line
            for line in file
            if line.startswith(("US.", "CA.", "AU.")) or _normalize(line.split("\t")[1]) in keys
        ]
    (SUBSET / "admin1CodesASCII.txt").write_text("".join(states), encoding="utf-8")
    with (full / "cities15000.txt").open(encoding="utf-8") as file:
        cities = [line for line in file if keys & _names(line)]
    (SUBSET / "cities15000.txt").write_text("".join(cities), encoding="utf-8")


def _names(line: str) -> set[str]:
    _, name, ascii_name, alternates, *_ = line.split("\t")
    return {_normalize(value) for value in (name, ascii_name, *alternates.split(","))}


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "data/geonames"))
