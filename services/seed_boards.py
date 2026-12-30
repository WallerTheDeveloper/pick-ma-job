"""Fills `boards` with the company boards whose URLs Common Crawl has seen."""

import logging
from dataclasses import dataclass

from core.models import FetchResult
from repositories.boards import Ats, BoardsRepo, BoardStatus
from sources import ashby, greenhouse
from sources.commoncrawl import CommonCrawlError, CommonCrawlIndex, Crawl, board_slug
from sources.robots import RobotsClient

logger = logging.getLogger(__name__)

# These hosts are only looked up in the index, never requested.
BOARD_HOSTS: dict[str, Ats] = {
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "boards.eu.greenhouse.io": "greenhouse",
    "job-boards.eu.greenhouse.io": "greenhouse",
    "jobs.ashbyhq.com": "ashby",
}
PROGRESS_EVERY = 100
MAX_FAILED_PAGES_IN_A_ROW = 3
UNSTORED_BOARD_ID = 0  # the fetchers only echo and log it


@dataclass(frozen=True, slots=True, kw_only=True)
class SeedReport:
    """What one run found; `new` is the sum of `active`, `rejected` and `failed`."""

    slugs_per_host: dict[str, int]
    new: int
    active: int
    rejected: int
    failed: int
    failed_index_pages: int
    index_stopped_early: bool


@dataclass(slots=True)
class _IndexFailures:
    """Counts failed index requests; a page count that fails is one failed page."""

    total: int = 0
    in_a_row: int = 0

    def record_failure(self) -> None:
        self.total += 1
        self.in_a_row += 1

    def record_success(self) -> None:
        self.in_a_row = 0

    @property
    def should_stop(self) -> bool:
        return self.in_a_row >= MAX_FAILED_PAGES_IN_A_ROW


async def seed_boards(
    index: CommonCrawlIndex, client: RobotsClient, repo: BoardsRepo, crawl_count: int
) -> SeedReport:
    """Store every board of the newest crawls that isn't stored yet.

    A board that can't be checked is left out, so the next run tries it again. After
    `MAX_FAILED_PAGES_IN_A_ROW` the rest of the index is skipped and the boards found so far are
    checked. Raises `CommonCrawlError` if the list of crawls can't be read.
    """
    crawls = await index.newest_crawls(crawl_count)
    logger.info("Reading the indexes of %s", ", ".join(crawl.id for crawl in crawls))

    slugs_per_host: dict[str, int] = {}
    found: set[tuple[Ats, str]] = set()
    failures = _IndexFailures()
    for host, ats in BOARD_HOSTS.items():
        slugs: set[str] = set()
        for crawl in crawls:
            if failures.should_stop:
                break
            await _collect_slugs(index, crawl, host, slugs, failures)
        slugs_per_host[host] = len(slugs)
        found.update((ats, slug) for slug in slugs)

    if failures.should_stop:
        logger.warning(
            "Stopped reading the index after %d failed pages in a row", failures.in_a_row
        )

    new = [board for board in sorted(found) if await repo.get(*board) is None]
    logger.info("Checking %d new boards, %d are stored already", len(new), len(found) - len(new))
    counts: dict[BoardStatus | None, int] = {"active": 0, "rejected": 0, None: 0}
    for checked, (ats, slug) in enumerate(new, start=1):
        status = _status_of(await _fetch(client, ats, slug))
        if status is not None:
            await repo.add(ats, slug, None, status)
        counts[status] += 1
        if checked % PROGRESS_EVERY == 0:
            logger.info("Checked %d of %d boards", checked, len(new))

    return SeedReport(
        slugs_per_host=slugs_per_host,
        new=len(new),
        active=counts["active"],
        rejected=counts["rejected"],
        failed=counts[None],
        failed_index_pages=failures.total,
        index_stopped_early=failures.should_stop,
    )


async def _collect_slugs(
    index: CommonCrawlIndex, crawl: Crawl, host: str, slugs: set[str], failures: _IndexFailures
) -> None:
    """Add the host's slugs in one crawl to `slugs`, until `failures` says to stop."""
    try:
        page_count = await index.count_pages(crawl, host)
    except CommonCrawlError as error:
        logger.warning("Counting the index pages for %s failed: %s", host, error)
        failures.record_failure()
        return
    failures.record_success()
    read = 0
    for page in range(page_count):
        try:
            urls = await index.read_page(crawl, host, page)
        except CommonCrawlError as error:
            logger.warning("Reading index page %d for %s failed: %s", page, host, error)
            failures.record_failure()
            if failures.should_stop:
                break
        else:
            failures.record_success()
            read += 1
            slugs.update(slug for url in urls if (slug := board_slug(url)) is not None)
    logger.info("Read %d of %d index pages for %s in %s", read, page_count, host, crawl.id)


async def _fetch(client: RobotsClient, ats: Ats, slug: str) -> FetchResult:
    if ats == "greenhouse":
        return await greenhouse.fetch_jobs(client, UNSTORED_BOARD_ID, slug, light=True)
    return await ashby.fetch_jobs(client, UNSTORED_BOARD_ID, slug)


def _status_of(result: FetchResult) -> BoardStatus | None:
    """Return the status to store, or None if the fetch says nothing about the board."""
    if result.ok:
        return "active" if result.jobs else "rejected"
    return "rejected" if result.http_status == 404 else None
