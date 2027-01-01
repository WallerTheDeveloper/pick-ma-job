# GeoNames test subset

Source: [GeoNames](https://www.geonames.org) dump files
(<https://download.geonames.org/export/dump/>), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Rows are unchanged; most are left out.

- `countryInfo.txt`: the full file.
- `admin1CodesASCII.txt`: the US, Canadian and Australian rows, and every region that shares a
  name with words in `../cases.py`.
- `cities15000.txt`: every city that shares a name with words in `../cases.py`, so that an
  ambiguous name is as ambiguous here as in the full file.

Regenerate it from the repository root after you add a string to `../cases.py`:

```bash
scripts/fetch_geonames.sh
python -m tests.location.build_geonames data/geonames
```
