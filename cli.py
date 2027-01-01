"""Operational commands.

Usage: python -m cli seed-boards [--crawls 2]
       python -m cli run-pipeline [--run-id N]
       python -m cli cleanup
"""

import argparse
import asyncio
import json
import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg

from core.checks import JobChecker, build_detector
from core.embedding import Embedder
from core.location import LocationParser
from core.settings import Settings
from repositories.boards import BoardsRepo
from repositories.runs import RunsRepo
from services.cleanup import CleanupCounts, CleanupService
from services.pipeline import Ingestion, PipelineService, RunCounts, RunRefused
from services.seed_boards import SeedReport, seed_boards
from sources.commoncrawl import CommonCrawlError, CommonCrawlIndex
from sources.http import SourceClient
from sources.robots import RobotsClient

logger = logging.getLogger(__name__)

PIPELINE_NICENESS = 10  # also the cleanup's; the API and PostgreSQL share the CPU and go first


async def run_seed_boards(settings: Settings, crawl_count: int) -> SeedReport:
    """Seed the database in `settings` from the newest `crawl_count` crawls."""
    async with (
        asyncpg.create_pool(settings.database_url, min_size=1, max_size=1) as pool,
        CommonCrawlIndex(settings.user_agent) as index,
        SourceClient(settings.user_agent, settings.fetch_rate_per_sec) as http,
    ):
        client = RobotsClient(http, settings.user_agent)
        return await seed_boards(index, client, BoardsRepo(pool), crawl_count)


async def run_pipeline(settings: Settings, run_id: int | None) -> RunCounts:
    """Do the queued run `run_id`, or a new one, on the database in `settings`."""
    # One connection holds the run's lock, the other one does the work.
    async with asyncpg.create_pool(settings.database_url, min_size=1, max_size=2) as pool:
        if run_id is None:
            run_id = (await RunsRepo(pool).create("manual")).id
        logger.info("Pipeline run %d", run_id)
        service = PipelineService(
            pool,
            lambda: open_ingestion(settings),
            lambda: Embedder(settings.model_dir),
            corpus_cap=settings.corpus_cap,
            stale_days=settings.stale_days,
        )
        return await service.run(run_id)


@asynccontextmanager
async def open_ingestion(settings: Settings) -> AsyncIterator[Ingestion]:
    """Build what fetching and checking need, and free it all afterwards."""
    detector = build_detector()
    try:
        checker = JobChecker(
            LocationParser(settings.geonames_dir), detector, stale_days=settings.stale_days
        )
        async with SourceClient(settings.user_agent, settings.fetch_rate_per_sec) as http:
            yield Ingestion(RobotsClient(http, settings.user_agent), checker)
    finally:
        detector.unload_language_models()  # they outlive the detector otherwise


async def run_cleanup(settings: Settings) -> CleanupCounts:
    """Remove the dead and stale jobs from the database in `settings`."""
    async with (
        # One connection holds the cleanup's lock, the other one does the work.
        asyncpg.create_pool(settings.database_url, min_size=1, max_size=2) as pool,
        SourceClient(settings.user_agent, settings.fetch_rate_per_sec) as http,
    ):
        client = RobotsClient(http, settings.user_agent)
        return await CleanupService(pool, client, stale_days=settings.stale_days).run()


def main(argv: list[str] | None = None) -> None:
    """Run the command named on the command line."""
    args = _build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs every request at INFO
    if args.command == "seed-boards":
        _seed_boards(args.crawls)
    elif args.command == "cleanup":
        _run_cleanup()
    else:
        _run_pipeline(args.run_id)


def _seed_boards(crawl_count: int) -> None:
    try:
        report = asyncio.run(run_seed_boards(Settings(), crawl_count))
    except CommonCrawlError as error:
        logger.error("Seeding stopped: %s", error)
        sys.exit(1)
    _log_report(report)


def _run_pipeline(run_id: int | None) -> None:
    """Exit with 1 if the run is refused; any other error propagates, which does the same."""
    os.nice(PIPELINE_NICENESS)
    try:
        counts = asyncio.run(run_pipeline(Settings(), run_id))
    except RunRefused as error:
        logger.error("The run was refused: %s", error)
        sys.exit(1)
    logger.info("The run is done: %s", json.dumps(counts.to_dict()))


def _run_cleanup() -> None:
    """Exit with 1 if the cleanup is refused; any other error propagates, which does the same."""
    os.nice(PIPELINE_NICENESS)
    try:
        counts = asyncio.run(run_cleanup(Settings()))
    except RunRefused as error:
        logger.error("The cleanup was refused: %s", error)
        sys.exit(1)
    logger.info("Peak memory (RSS): %.0f MiB", _peak_memory_mib())
    logger.info("The cleanup is done: %s", json.dumps(counts.to_dict()))


def _peak_memory_mib() -> float:
    # Not from getrusage, which can report the peak of the process that started this one.
    status = Path("/proc/self/status").read_text()
    [line] = [line for line in status.splitlines() if line.startswith("VmHWM:")]
    return int(line.split()[1]) / 1024


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m cli")
    commands = parser.add_subparsers(dest="command", required=True)
    seed = commands.add_parser(
        "seed-boards", help="add the company boards found in the Common Crawl URL indexes"
    )
    seed.add_argument(
        "--crawls",
        type=_positive_int,
        default=2,
        help="how many of the newest crawls to read (default: %(default)s)",
    )
    pipeline = commands.add_parser(
        "run-pipeline", help="fetch, check, embed and prune the job corpus once"
    )
    pipeline.add_argument(
        "--run-id",
        type=_positive_int,
        help="the queued manual run to do (default: a new one)",
    )
    commands.add_parser("cleanup", help="remove the dead and stale jobs once, adding none")
    return parser


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _log_report(report: SeedReport) -> None:
    for host, count in report.slugs_per_host.items():
        logger.info("Slugs found on %s: %d", host, count)
    logger.info(
        "New slugs: %d (active: %d, rejected: %d, failed: %d)",
        report.new,
        report.active,
        report.rejected,
        report.failed,
    )
    logger.info("Failed index pages: %d", report.failed_index_pages)
    if report.index_stopped_early:
        logger.warning("The index was not read to the end, so boards are missing; run again later")


if __name__ == "__main__":
    main()
