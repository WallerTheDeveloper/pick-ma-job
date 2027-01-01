#!/usr/bin/env bash
# Downloads the GeoNames files that core/location.py reads. Run it at deploy time.
#
#   scripts/fetch_geonames.sh [target-dir]   # default: $GEONAMES_DIR, then data/geonames
#
# A change to this script, or new place files, needs a higher RULES_VERSION in core/checks.py.
#
# Data (c) GeoNames, https://www.geonames.org, licensed under CC BY 4.0.
set -euo pipefail

target="${1:-${GEONAMES_DIR:-data/geonames}}"
base_url="https://download.geonames.org/export/dump"
files=(countryInfo.txt admin1CodesASCII.txt cities15000.txt)

mkdir -p "$target"
# Beside the target, so that the final moves stay on one file system
work="$(mktemp -d "${target%/}.XXXXXX")"
trap 'rm -rf "$work"' EXIT

for name in countryInfo.txt admin1CodesASCII.txt cities15000.zip; do
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --retry 3 --connect-timeout 20 --output "$work/$name" "$base_url/$name"
done
python3 -m zipfile -e "$work/cities15000.zip" "$work"

for name in "${files[@]}"; do
  if [[ ! -s "$work/$name" ]]; then
    echo "fetch_geonames: $name is missing or empty; $target is unchanged" >&2
    exit 1
  fi
done
for name in "${files[@]}"; do
  mv -f "$work/$name" "$target/$name"
done
echo "GeoNames files are in $target"
