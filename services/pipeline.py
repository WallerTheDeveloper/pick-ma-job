"""The manual pipeline run: fills the job corpus from the boards and prunes it."""

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractAsyncContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

import asyncpg

from core.checks import BoardChecks, JobChecker, content_hash, duplicate_key, source_date
from core.embedding import Embedder, passage_text
from core.models import FetchResult, RawJob
from repositories.boards import Board, BoardsRepo
from repositories.jobs import JobsRepo
from repositories.rejections import RejectionsRepo
from repositories.runs import RunsRepo
from sources import ashby, greenhouse
from sources.robots import RobotsClient

logger = logging.getLogger(__name__)

FAILURE_LIMIT = 3  # failed fetches in a row until a board is unverified
UNVERIFIED_RETRY_AFTER = timedelta(days=7)  # since an unverified board's last fetch
EMBED_PAGE_SIZE = 64  # jobs whose embeddings are stored together
PROGRESS_EVERY = 100  # boards
ALREADY_RUNNING = "a manual run is already in progress"
ABANDONED = "the run stopped without finishing"

# What PostgreSQL or its driver raises about a board's data, such as a NUL character, a lone
# surrogate or an ID too long for an index. The language detection refuses surrogates as well.
_BAD_DATA_ERRORS = (asyncpg.DataError, asyncpg.ProgramLimitExceededError, UnicodeError)

Step = Literal["fetch", "store", "embed", "remove_dead", "remove_stale", "cap"]
Removal = Literal["dead", "stale", "over_cap", "rejected"]


class RunRefused(Exception):
    """The run can't start."""


@dataclass(frozen=True, slots=True)
class Ingestion:
    """What fetching and checking the boards need."""

    client: RobotsClient
    checker: JobChecker


@dataclass(frozen=True, slots=True, kw_only=True)
class _StoredBoard:
    """What storing one board's jobs did."""

    fetched: int
    added: int
    updated: int
    unchanged: int
    checks: BoardChecks
    removed: int


@dataclass(slots=True)
class RunCounts:
    """What a run has done so far."""

    boards_ok: int = 0
    boards_failed: int = 0
    fetched: int = 0  # = added + updated + unchanged + skipped + all rejected
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    embedded: int = 0
    rejected: dict[str, int] = field(default_factory=dict)  # by reason
    removed: dict[Removal, int] = field(
        default_factory=lambda: {"dead": 0, "stale": 0, "over_cap": 0, "rejected": 0}
    )
    seconds: dict[Step, float] = field(
        default_factory=lambda: {
            "fetch": 0.0,
            "store": 0.0,
            "embed": 0.0,
            "remove_dead": 0.0,
            "remove_stale": 0.0,
            "cap": 0.0,
        }
    )

    def add_board(self, stored: _StoredBoard) -> None:
        self.boards_ok += 1
        self.fetched += stored.fetched
        self.added += stored.added
        self.updated += stored.updated
        self.unchanged += stored.unchanged
        self.skipped += stored.checks.skipped
        for reason, count in stored.checks.rejections_by_reason.items():
            self.rejected[reason] = self.rejected.get(reason, 0) + count
        self.removed["rejected"] += stored.removed

    @contextmanager
    def timed(self, step: Step) -> Iterator[None]:
        """Add the time the block takes to the step's, also if it raises."""
        start = time.monotonic()
        try:
            yield
        finally:
            self.seconds[step] += time.monotonic() - start

    def to_dict(self) -> dict[str, Any]:
        """The report to store in `pipeline_runs.counts`."""
        return {
            "boards_ok": self.boards_ok,
            "boards_failed": self.boards_failed,
            "fetched": self.fetched,
            "added": self.added,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "skipped": self.skipped,
            "rejected": dict(self.rejected),
            "removed": dict(self.removed),
            "embedded": self.embedded,
            "seconds": {step: round(seconds, 2) for step, seconds in self.seconds.items()},
        }


class PipelineService:
    """Does manual pipeline runs, one at a time per database.

    `open_ingestion` and `build_embedder` are called during the run, and the first is closed
    before the second is called: the server's memory is too small for both.
    """

    def __init__(
        self,
        pool: asyncpg.Pool,  # of at least 2 connections: one holds the lock
        open_ingestion: Callable[[], AbstractAsyncContextManager[Ingestion]],
        build_embedder: Callable[[], Embedder],
        *,
        corpus_cap: int,
        stale_days: int,
    ) -> None:
        self._pool = pool
        self._open_ingestion = open_ingestion
        self._build_embedder = build_embedder
        self._corpus_cap = corpus_cap
        self._max_age = timedelta(days=stale_days)
        self._runs = RunsRepo(pool)
        self._boards = BoardsRepo(pool)
        self._jobs = JobsRepo(pool)

    async def run(self, run_id: int) -> RunCounts:
        """Do the queued manual run and store its report.

        Raises `RunRefused` if there is no such run or another one is in progress. Any other
        error fails the run and propagates; the next run goes on with what is stored.
        """
        run = await self._runs.get(run_id)
        # Starting it claims it: of two processes with the same run, one is refused here.
        if (
            run is None
            or run.kind != "manual"
            or not (started_at := await self._runs.start(run_id))
        ):
            raise RunRefused(f"run {run_id} is not a queued manual run")
        counts = RunCounts()
        try:
            async with self._pool.acquire() as lock_connection:
                if not await RunsRepo(lock_connection).try_lock_manual():
                    raise RunRefused(ALREADY_RUNNING)
                if abandoned := await self._runs.fail_abandoned("manual", run_id, ABANDONED):
                    logger.warning("Marked %d runs as failed that never finished", abandoned)
                await self._run_steps(started_at, counts)
                await self._runs.finish(run_id, "done", counts.to_dict())
        except RunRefused as refusal:
            await self._runs.finish(run_id, "failed", counts.to_dict(), str(refusal))
            raise
        except BaseException as error:  # a cancelled run has failed too
            await self._record_crash(run_id, counts, error)
            raise
        return counts

    async def _record_crash(self, run_id: int, counts: RunCounts, error: BaseException) -> None:
        try:
            await self._runs.finish(
                run_id, "failed", counts.to_dict(), f"{type(error).__name__}: {error}"
            )
        except Exception:  # the crash itself matters more; the next run marks this one as failed
            logger.exception("Storing the outcome of run %d failed", run_id)

    async def _run_steps(self, started_at: datetime, counts: RunCounts) -> None:
        ok_board_ids = await self._ingest(started_at, counts)
        with counts.timed("embed"):
            await self._embed(counts)
        with counts.timed("remove_dead"):
            # Every job seen in this run has been marked since it started.
            counts.removed["dead"] = await self._jobs.delete_dead(ok_board_ids, started_at)
        with counts.timed("remove_stale"):
            counts.removed["stale"] = await self._jobs.delete_stale(self._max_age)
        with counts.timed("cap"):
            counts.removed["over_cap"] = await self._jobs.delete_over_cap(self._corpus_cap)

    async def _ingest(self, now: datetime, counts: RunCounts) -> list[int]:
        """Fetch and store board by board; return the IDs of the boards that worked."""
        boards = await self._boards.list_due(UNVERIFIED_RETRY_AFTER)
        logger.info("Fetching %d boards", len(boards))
        ok_board_ids: list[int] = []
        async with self._open_ingestion() as ingestion:
            for done, board in enumerate(boards, start=1):
                if await self._ingest_board(ingestion, board, now, counts):
                    ok_board_ids.append(board.id)
                if done % PROGRESS_EVERY == 0:
                    logger.info("Fetched %d of %d boards", done, len(boards))
        return ok_board_ids

    async def _ingest_board(
        self, ingestion: Ingestion, board: Board, now: datetime, counts: RunCounts
    ) -> bool:
        """Fetch and store one board, and return whether that worked."""
        new_name: str | None = None
        with counts.timed("fetch"):
            result = await _fetch(ingestion.client, board)
            if result.ok and board.company_name is None and board.ats == "greenhouse":
                new_name = await greenhouse.fetch_company_name(ingestion.client, board.slug)
        with counts.timed("store"):
            if result.ok:
                try:
                    stored = await self._store_board(
                        ingestion.checker, board, new_name, result, now
                    )
                except _BAD_DATA_ERRORS as error:
                    logger.warning(
                        "Storing board %d failed: %s: %s", board.id, type(error).__name__, error
                    )
                else:
                    counts.add_board(stored)
                    return True
            await record_failed_fetch(self._boards, result)
            counts.boards_failed += 1
            return False

    async def _store_board(
        self,
        checker: JobChecker,
        board: Board,
        new_name: str | None,
        result: FetchResult,
        now: datetime,
    ) -> _StoredBoard:
        """Check a board's jobs and store the outcome, all in one transaction."""
        company_name = new_name or board.company_name or board.slug
        raws: dict[str, RawJob] = {}
        for raw in result.jobs:
            raws.setdefault(raw.external_id, raw)  # a source can list a job twice

        async with self._pool.acquire() as connection, connection.transaction():
            jobs = JobsRepo(connection)
            rejections = RejectionsRepo(connection)
            known = await jobs.stored_postings(board.id)
            unchanged = {
                external_id
                for external_id, raw in raws.items()
                if external_id in known
                and checker.is_current(raw, company_name, known[external_id])
            }
            company_norm = duplicate_key(company_name, "", "").company
            checks = checker.check_board(
                [raw for external_id, raw in raws.items() if external_id not in unchanged],
                board_id=board.id,
                company_name=company_name,
                now=now,
                first_seen={
                    external_id: posting.first_seen_at for external_id, posting in known.items()
                },
                other_board_keys={
                    duplicate_key(posting.company_name, posting.title, posting.location_text)
                    for posting in await jobs.postings_on_other_boards(company_norm, board.id)
                },
                earlier_rejections=await rejections.of_board(board.id),
            )

            await jobs.mark_seen(board.id, list(unchanged))
            for job in checks.accepted:
                await jobs.upsert(job)
            await rejections.delete(board.id, [job.external_id for job in checks.accepted])
            for rejected in checks.rejected:
                raw = rejected.job
                await rejections.record(
                    board.id,
                    raw.external_id,
                    raw.url,
                    rejected.reason,
                    source_date(raw),
                    content_hash(raw, company_name),
                    checker.rules_version,
                )
            removed = await jobs.delete(
                board.id, [rejected.job.external_id for rejected in checks.rejected]
            )
            await BoardsRepo(connection).record_success(board.id, result.http_status, new_name)

        updated = sum(job.external_id in known for job in checks.accepted)
        return _StoredBoard(
            fetched=len(raws),
            added=len(checks.accepted) - updated,
            updated=updated,
            unchanged=len(unchanged),
            checks=checks,
            removed=removed,
        )

    async def _embed(self, counts: RunCounts) -> None:
        """Embed every job that has no embedding, also those an earlier run left."""
        page = await self._jobs.list_without_embedding(EMBED_PAGE_SIZE)
        if not page:
            return
        embedder = self._build_embedder()
        while page:
            vectors = await embedder.embed_passages(
                [
                    passage_text(
                        job.title, job.company_name, job.location_text, job.description_short
                    )
                    for job in page
                ]
            )
            await self._jobs.set_embeddings(
                {job.id: vector for job, vector in zip(page, vectors, strict=True)}
            )
            counts.embedded += len(page)
            logger.info("Embedded %d jobs", counts.embedded)
            page = await self._jobs.list_without_embedding(EMBED_PAGE_SIZE, after=page[-1].id)


async def record_failed_fetch(boards: BoardsRepo, result: FetchResult) -> None:
    """Record that a board's fetch failed, or that its data could not be stored."""
    if result.outage:
        await boards.record_outage(result.board_id, result.http_status)
    else:
        await boards.record_failure(result.board_id, result.http_status, FAILURE_LIMIT)


async def _fetch(client: RobotsClient, board: Board) -> FetchResult:
    if board.ats == "greenhouse":
        return await greenhouse.fetch_jobs(client, board.id, board.slug)
    return await ashby.fetch_jobs(client, board.id, board.slug)
