"""What the admin page shows, and the start of a manual pipeline run in a process of its own."""

import asyncio
import logging
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, get_args

import asyncpg

from core.models import WorkMode
from repositories.boards import Ats, BoardsRepo, BoardStatus
from repositories.jobs import JobsRepo
from repositories.runs import PipelineRun, RunKind, RunsRepo, RunStatus

logger = logging.getLogger(__name__)

LANGUAGE_LIMIT = 15
RUN_LIMIT = 10
WATCH_INTERVAL = 1.0  # seconds
EXIT_TIMEOUT = 5.0  # seconds that the process of a finished run gets to exit
_ROOT = Path(__file__).parents[1]


class RunActive(Exception):
    """A manual run is already active."""


class RunNotStarted(Exception):
    """The process of the run couldn't be started."""


class Process(Protocol):
    """The part of `subprocess.Popen` that watching a run needs."""

    def poll(self) -> int | None: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class CorpusStats:
    """The stored jobs, which are all active: dead ones are deleted."""

    total: int
    cap: int
    by_language: dict[str, int]  # the most frequent ones, by count
    by_work_mode: dict[WorkMode, int]
    by_ats: dict[Ats, int]


@dataclass(frozen=True, slots=True, kw_only=True)
class RunReport:
    """A pipeline run and how long it took."""

    id: int
    kind: RunKind
    status: RunStatus
    started_at: datetime | None
    finished_at: datetime | None
    duration_seconds: float | None  # up to now for an unfinished run; None = never started
    counts: Mapping[str, Any]
    error: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class AdminStats:
    """Everything the admin page shows."""

    corpus: CorpusStats
    boards: dict[BoardStatus, int]
    current_run: RunReport | None  # the active manual run
    runs: list[RunReport]  # the newest of both kinds, newest first


def spawn_pipeline(run_id: int) -> subprocess.Popen[bytes]:
    """Start the queued run in a process that outlives this one.

    Not with asyncio, which kills its child processes when the event loop closes. The output is
    inherited, so it reaches the log of the service.
    """
    return subprocess.Popen(
        [sys.executable, "-m", "cli", "run-pipeline", "--run-id", str(run_id)],
        cwd=_ROOT,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )


class AdminService:
    """Reads the numbers of the admin page and starts manual runs, one at a time.

    Relies on being the only one that starts runs for the web app, which has a single worker.
    """

    def __init__(
        self,
        pool: asyncpg.Pool,
        *,
        corpus_cap: int,
        spawn: Callable[[int], Process] = spawn_pipeline,
        watch_interval: float = WATCH_INTERVAL,
        exit_timeout: float = EXIT_TIMEOUT,
    ) -> None:
        self._jobs = JobsRepo(pool)
        self._boards = BoardsRepo(pool)
        self._runs = RunsRepo(pool)
        self._corpus_cap = corpus_cap
        self._spawn = spawn
        self._watch_interval = watch_interval
        self._exit_timeout = exit_timeout
        self._starting = asyncio.Lock()
        self._watcher: asyncio.Task[None] | None = None
        self._watched_run_id = 0  # means something only while there is a watcher

    async def stats(self) -> AdminStats:
        """Read all numbers."""
        jobs = await self._jobs.counts()
        boards = await self._boards.count_by_status()
        current_run = await self._current_run()
        # Read last: a run that is no longer the current one is then listed with its outcome.
        runs = await self._runs.list_recent(RUN_LIMIT)
        by_count = sorted(jobs.by_language.items(), key=lambda item: (-item[1], item[0]))
        now = datetime.now(UTC)
        return AdminStats(
            corpus=CorpusStats(
                total=jobs.total,
                cap=self._corpus_cap,
                by_language=dict(by_count[:LANGUAGE_LIMIT]),
                by_work_mode={mode: jobs.by_work_mode.get(mode, 0) for mode in get_args(WorkMode)},
                by_ats={ats: jobs.by_ats.get(ats, 0) for ats in get_args(Ats)},
            ),
            boards={status: boards.get(status, 0) for status in get_args(BoardStatus)},
            current_run=_report(current_run, now) if current_run else None,
            runs=[_report(run, now) for run in runs],
        )

    async def start_run(self) -> RunReport:
        """Queue a manual run, start its process and return the run.

        Raises `RunActive` if there is a current one, or if the process of the last one doesn't
        exit although its outcome is stored, and `RunNotStarted` if the process can't
        be started; the run has failed then.
        """
        async with self._starting:
            if await self._current_run():
                raise RunActive
            if self._watcher and self._is_watching():
                await asyncio.wait([self._watcher], timeout=self._exit_timeout)
                if self._is_watching():
                    raise RunActive
            run = await self._runs.create("manual")
            try:
                process = self._spawn(run.id)
            except OSError as error:
                logger.exception("Starting the process of run %d failed", run.id)
                await self._runs.fail_unfinished(run.id, f"{type(error).__name__}: {error}")
                raise RunNotStarted from error
            self._watched_run_id = run.id
            self._watcher = asyncio.create_task(self._watch(run.id, process))
        logger.info("Started the process of run %d", run.id)
        return _report(run, datetime.now(UTC))

    async def close(self) -> None:
        """Stop watching the process, which goes on."""
        if self._watcher:
            self._watcher.cancel()
            await asyncio.gather(self._watcher, return_exceptions=True)

    async def _current_run(self) -> PipelineRun | None:
        """Return the manual run that is alive, whoever started it.

        A run stored as running proves nothing, because its process may have been killed. The
        watcher ends only after the outcome is stored, so no one sees the time in between.
        """
        if self._is_watching():
            run = await self._runs.get(self._watched_run_id)
            if run and run.status in ("queued", "running"):
                return run
        if await self._runs.manual_lock_held():
            return await self._runs.latest_unfinished("manual")
        return None

    def _is_watching(self) -> bool:
        return self._watcher is not None and not self._watcher.done()

    async def _watch(self, run_id: int, process: Process) -> None:
        """Wait for the process to end, and fail the run if the process didn't finish it.

        Polls, because a thread that waits for the process would hold up the shutdown.
        """
        while (exit_code := process.poll()) is None:
            await asyncio.sleep(self._watch_interval)
        try:
            if await self._runs.fail_unfinished(
                run_id, f"the process ended with exit code {exit_code}"
            ):
                logger.error("The process of run %d ended with exit code %d", run_id, exit_code)
        except Exception:  # the run is over all the same, and must not block the next one
            logger.exception("Storing the outcome of run %d failed", run_id)


def _report(run: PipelineRun, now: datetime) -> RunReport:
    duration = None
    if run.started_at:
        duration = max(0.0, ((run.finished_at or now) - run.started_at).total_seconds())
    return RunReport(
        id=run.id,
        kind=run.kind,
        status=run.status,
        started_at=run.started_at,
        finished_at=run.finished_at,
        duration_seconds=duration,
        counts=run.counts,
        error=run.error,
    )
