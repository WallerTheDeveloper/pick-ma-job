# The first real `run-pipeline` runs

On 2027-01-01, `python -m cli run-pipeline` ran twice on the same local test database, and both runs finished. They used real boards, the model from `scripts/build_model.py` and the full GeoNames files from `scripts/fetch_geonames.sh`. Times are CET.

The 50 boards (37 Greenhouse, 13 Ashby) came from the PMJ-53 seed: 45 picked at random, plus Databricks, HelloFresh, OpenAI and both Ramp boards, to have large ones.

## Results

| | Run 1 | Run 2 |
|---|---|---|
| Started | 21:26:39 | 21:30:10 |
| Duration | 2 min 46 s | 50 s |
| Boards fetched / failed | 50 / 0 | 50 / 0 |
| Jobs fetched | 3,061 | 3,061 |
| Added | 1,397 | 0 |
| Updated | 0 | 0 |
| Unchanged | 0 | 1,397 |
| Skipped (rejected before) | 0 | 1,664 |
| Rejected | 1,664 | 0 |
| Removed | 0 | 0 |
| Embedded | 1,397 | 0 |

- **The counts of both runs add up:** fetched = added + updated + unchanged + skipped + rejected. The database holds the same 1,397 jobs, all with an embedding.
- **Run 2 embedded no unchanged job.** A trigger on the table saw no embedding written during run 2, and every vector was the same afterwards. No posting changed between the runs, so embedding a changed job again was not tested.
- **Rejected in run 1:** 1,657 stale, 6 freelance, 1 without a readable country.

## Duration of each step

| Step | Run 1 | Run 2 |
|---|---|---|
| Fetch | 82.5 s | 51.6 s |
| Check and store | 14.5 s | 0.3 s |
| Embed | 74.8 s | 0.0 s |
| Remove dead | 0.01 s | 0.01 s |
| Remove stale | 0.0 s | 0.0 s |
| Cap | 0.0 s | 0.0 s |

- Run 1 made a second request for each of the 37 Greenhouse boards, for the company name. The limit is 1 request a second.
- Embedding took about 54 ms a job, on one thread of a Ryzen 5 7600X.
- The steps add up to slightly more than the duration, because the clock that times them ran about 4% fast on this PC (WSL).

## Peak memory of the pipeline process

| | Run 1 | Run 2 |
|---|---|---|
| While fetching, checking and storing | 356 MiB | 189 MiB |
| While embedding | 537 MiB | nothing to embed |

This is the highest resident memory that the kernel recorded for the process (`VmHWM`). PostgreSQL is not included.

## Faults found

All four are in the backlog. None stopped a run.

1. **Fetching doesn't give its memory back before the embedding model loads.** That is why embedding peaks at 537 MiB; in a separate test, embedding alone peaked at 294 MiB. The memory budget in the [prototype plan](https://app.notion.com/p/43a012c7399b811ba3b4cdc596385595) gives the process about 320 MB on the 1 GB droplet, so a run there would probably use swap. Fixing this fault isn't enough to meet that budget: fetching alone already peaks at 356 MiB.
2. **4 jobs got a wrong second country**, such as Brazil for "Americana, Glendale; Glendale, California, United States".
3. **Company names are not always the company's name.** Ashby jobs show the board's slug ("colibri-group"), and some Greenhouse boards have names like "Sony Music Global Job Board". Blacklist entries can miss them.
4. **128 job titles are stored with a space at the start or end.**

## What to expect on the droplet

These are rough estimates for the 5,676 active boards of the PMJ-53 seed:

- **Fetching:** about 2 h 45 min in the first run and 1 h 35 min in later ones, at 1 request a second.
- **Embedding:** about 60,000 jobs in the first run, from the 10.6 jobs stored per random board. That is about 55 minutes at this PC's speed, and longer on the droplet.
- **Memory while fetching** can be higher than here if a board is larger than these.
