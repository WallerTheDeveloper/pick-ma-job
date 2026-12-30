"""Operational commands.

Usage: python -m cli seed-boards [--crawls 2]
"""

import argparse
import asyncio
import logging
import sys

import asyncpg

from core.settings import Settings
from repositories.boards import BoardsRepo
from services.seed_boards import SeedReport, seed_boards
from sources.commoncrawl import CommonCrawlError, CommonCrawlIndex
from sources.http import SourceClient
from sources.robots import RobotsClient

logger = logging.getLogger(__name__)


async def run_seed_boards(settings: Settings, crawl_count: int) -> SeedReport:
    """Seed the database in `settings` from the newest `crawl_count` crawls."""
    async with (
        asyncpg.create_pool(settings.database_url, min_size=1, max_size=1) as pool,
        CommonCrawlIndex(settings.user_agent) as index,
        SourceClient(settings.user_agent, settings.fetch_rate_per_sec) as http,
    ):
        client = RobotsClient(http, settings.user_agent)
        return await seed_boards(index, client, BoardsRepo(pool), crawl_count)


def main(argv: list[str] | None = None) -> None:
    """Run the command named on the command line."""
    args = _build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs every request at INFO
    try:
        report = asyncio.run(run_seed_boards(Settings(), args.crawls))
    except CommonCrawlError as error:
        logger.error("Seeding stopped: %s", error)
        sys.exit(1)
    _log_report(report)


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
