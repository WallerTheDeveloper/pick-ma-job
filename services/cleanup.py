"""The daily cleanup: removes dead and stale jobs, and never adds or changes one."""

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import asyncpg

from core.models import FetchResult
from repositories.boards import Board, BoardsRepo
from repositories.jobs import JobsRepo
from repositories.runs import RunsRepo
from services.pipeline import (
    ABANDONED,
    PROGRESS_EVERY,
    UNVERIFIED_RETRY_AFTER,
    RunRefused,
    record_failed_fetch,
)
from sources import ashby, greenhouse
from sources.robots import RobotsClient

logger = logging.getLogger(__name__)

STALE_ATTEMPTS = 60
STALE_RETRY_SECONDS = 1.0
ALREADY_RUNNING = "a cleanup is already in progress"


@dataclass(slots=True)
class CleanupCounts:
    """What a cleanup has done so far."""

    boards_ok: int = 0
    boards_failed: int = 0
    dead: int = 0
    stale: int = 0
    seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """The report to store in `pipeline_runs.counts`."""
        return {
            "boards_ok": self.boards_ok,
            "boards_failed": self.boards_failed,
            "removed": {"dead": self.dead, "stale": self.stale},
            "seconds": round(self.seconds, 2),
        }


class CleanupService:
    """Does cleanups, one at a time per database.

    Their lock isn't the manual runs' one, so a manual run can work at the same time.
    """

    def __init__(
        self,
        pool: asyncpg.Pool,  # of at least 2 connections: one holds the lock
        client: RobotsClient,
        *,
        stale_days: int,
    ) -> None:
        self._pool = pool
        self._client = client
        self._max_age = timedelta(days=stale_days)
        self._runs = RunsRepo(pool)
        self._boards = BoardsRepo(pool)
        self._jobs = JobsRepo(pool)

    async def run(self) -> CleanupCounts:
        """Do a cleanup and store its report.

        Raises `RunRefused` if another one is in progress. Any other error fails the run and
        propagates.
        """
        run_id = (await self._runs.create("cleanup")).id
        await self._runs.start(run_id)
        logger.info("Cleanup run %d", run_id)
        counts = CleanupCounts()
        start = time.monotonic()
        try:
            async with self._pool.acquire() as lock_connection:
                if not await RunsRepo(lock_connection).try_lock_cleanup():
                    raise RunRefused(ALREADY_RUNNING)
                if abandoned := await self._runs.fail_abandoned("cleanup", run_id, ABANDONED):
                    logger.warning("Marked %d cleanups as failed that never finished", abandoned)
                await self._remove_dead(counts)
                counts.stale = await self._remove_stale()
                counts.seconds = time.monotonic() - start
                await self._runs.finish(run_id, "done", counts.to_dict())
        except RunRefused as refusal:
            await self._runs.finish(run_id, "failed", counts.to_dict(), str(refusal))
            raise
        except BaseException as error:  # a cancelled run has failed too
            counts.seconds = time.monotonic() - start
            await self._record_crash(run_id, counts, error)
            raise
        return counts

    async def _record_crash(self, run_id: int, counts: CleanupCounts, error: BaseException) -> None:
        try:
            await self._runs.finish(
                run_id, "failed", counts.to_dict(), f"{type(error).__name__}: {error}"
            )
        except Exception:  # the crash itself matters more; the next cleanup marks it as failed
            logger.exception("Storing the outcome of run %d failed", run_id)

    async def _remove_dead(self, counts: CleanupCounts) -> None:
        boards = await self._boards.list_due(UNVERIFIED_RETRY_AFTER)
        logger.info("Fetching %d boards", len(boards))
        for done, board in enumerate(boards, start=1):
            await self._clean_board(board, counts)
            if done % PROGRESS_EVERY == 0:
                logger.info("Fetched %d of %d boards", done, len(boards))

    async def _remove_stale(self) -> int:
        """Delete the stale jobs, starting over if a manual run is using one of them.

        The statement locks many jobs. Waiting for another one while it holds them could be a
        deadlock, which PostgreSQL ends after a second by failing either side. Giving up well
        before that keeps the manual run out of it.
        """
        for attempt in range(1, STALE_ATTEMPTS + 1):
            try:
                async with self._pool.acquire() as connection, connection.transaction():
                    await connection.execute("SET LOCAL lock_timeout = '100ms'")
                    return await JobsRepo(connection).delete_stale(self._max_age)
            except asyncpg.LockNotAvailableError:
                if attempt == STALE_ATTEMPTS:
                    raise
            await asyncio.sleep(STALE_RETRY_SECONDS)
        raise AssertionError("unreachable")

    async def _clean_board(self, board: Board, counts: CleanupCounts) -> None:
        """Fetch a board, record its health and delete the jobs it no longer lists."""
        # Read before the fetch: a job that a manual run adds after it would look dead.
        stored = await self._jobs.stored_postings(board.id)
        result = await _fetch(self._client, board)
        if not result.ok:
            await record_failed_fetch(self._boards, result)
            counts.boards_failed += 1
            return
        listed = {job.external_id for job in result.jobs if job.is_listed}
        for external_id in stored.keys() - listed:
            # One at a time: holding several row locks could deadlock with a manual run.
            counts.dead += await self._jobs.delete(board.id, [external_id])
        await self._boards.record_success(board.id, result.http_status)
        counts.boards_ok += 1


async def _fetch(client: RobotsClient, board: Board) -> FetchResult:
    if board.ats == "greenhouse":
        return await greenhouse.fetch_jobs(client, board.id, board.slug, light=True)
    return await ashby.fetch_jobs(client, board.id, board.slug)
