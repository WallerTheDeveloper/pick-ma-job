# The first real `seed-boards` runs

On 2027-01-01, `python -m cli seed-boards` ran twice against the real Common Crawl index, into a local test database. Both runs read the two newest crawls, CC-MAIN-2026-51 and CC-MAIN-2026-47, and neither stopped reading the index early. Run 2 had the fix described below. Times are CET.

Before the runs, one request for `collinfo.json` at 16:29:37 returned HTTP 200.

## Results

| | Run 1 | Run 2 |
|---|---|---|
| Started | 16:29:43 | 19:26:19 |
| Duration | 2 h 57 min | 1 h 39 min |
| of which reading the index | 59 min | 1 h 33 min |
| Index pages read | 64 of 70 | 66 of 70 |
| Failed index pages | 6 | 4 |
| New boards | 7,112 | 379 |
| Active | 5,397 | 279 |
| Rejected | 1,715 | 100 |
| Failed | 0 | 0 |

Slugs found per host. Run 2 counts the boards stored by run 1 again:

| Host | Run 1 | Run 2 |
|---|---|---|
| boards.greenhouse.io | 2,515 | 2,483 |
| job-boards.greenhouse.io | 5,390 | 5,420 |
| boards.eu.greenhouse.io | 61 | 61 |
| job-boards.eu.greenhouse.io | 262 | 465 |
| jobs.ashbyhq.com | 1,489 | 1,644 |

Of the 1,815 rejected boards, 1,363 answered 404 and 452 had no jobs.

## The test database afterwards

| | Active | Rejected | Total |
|---|---|---|---|
| Greenhouse | 4,215 | 1,632 | 5,847 |
| Ashby | 1,461 | 183 | 1,644 |
| Total | 5,676 | 1,815 | 7,491 |

## Defect found and fixed

The index sometimes fails in two ways that run 1 didn't retry, which cost it all 6 of its failed pages:

- **Cut-off pages (4):** the answer is a normal HTTP 200, but its body stops in the middle of a line.
- **HTTP 400 for a valid query (2).**

`sources/commoncrawl.py` now retries both, like a 5xx. Run 2 met three cut-off pages and three 400s, and lost no page to either.

## What to expect when seeding the droplet

- **Time:** about 3 to 4 hours for an empty database: 1 to 1.5 hours for the index, then about 2 hours for the boards at 1 request a second.
- **Missing boards:** run 2 lost 4 pages to HTTP 504 after all retries, so a few boards may still be missing. Running the command again reads the index again but checks only the boards that aren't stored yet.
- **A page cut off exactly at the end of a line** can't be told from a complete one, so its missing URLs aren't reported.
