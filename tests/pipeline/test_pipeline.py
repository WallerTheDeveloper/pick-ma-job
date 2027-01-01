"""`PipelineService` against a real database, with fake board APIs."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import httpx
import pytest

from core.checks import RULES_VERSION
from core.embedding import passage_text
from core.models import FetchResult
from repositories.runs import RunsRepo
from services import pipeline as pipeline_module
from services.pipeline import RunRefused
from sources.robots import RobotsClient
from tests.pipeline.conftest import (
    ENGLISH,
    OUTAGES,
    Pipeline,
    ashby_job,
    ashby_url,
    assert_counts_add_up,
    greenhouse_job,
)

NO_REMOVALS = {"dead": 0, "stale": 0, "over_cap": 0, "rejected": 0}


def days_ago(days: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


async def test_first_run_fills_the_corpus(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2, title="Freelance Cook")])
    await pipeline.add_board("beta", [greenhouse_job(3)], ats="greenhouse")
    counts = (await pipeline.run()).to_dict()
    assert counts.pop("seconds").keys() == {
        "fetch",
        "store",
        "embed",
        "remove_dead",
        "remove_stale",
        "cap",
    }
    assert counts == {
        "boards_ok": 2,
        "boards_failed": 0,
        "fetched": 3,
        "added": 2,
        "updated": 0,
        "unchanged": 0,
        "skipped": 0,
        "rejected": {"freelance": 1},
        "removed": NO_REMOVALS,
        "embedded": 2,
    }
    assert await pipeline.titles() == ["Engineer 1", "Engineer 3"]
    assert await pipeline.rejections() == {ashby_url(2): "freelance"}
    assert sorted(pipeline.embedder.texts) == [
        passage_text("Engineer 1", "acme", "Berlin, Germany", ENGLISH),
        passage_text("Engineer 3", "Beta", "Berlin, Germany", ENGLISH),
    ]
    assert all(job["embedding_text"] for job in await pipeline.jobs())
    board = await pipeline.board("acme")
    assert board.last_fetch_at == board.last_success_at is not None
    assert board.last_http_status == 200


async def test_second_run_changes_nothing(pipeline: Pipeline) -> None:
    posted = days_ago(3)
    rejected = ashby_job(3, title="Freelance Cook", publishedAt=posted)
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2, publishedAt=posted), rejected])
    await pipeline.run()
    before = await pipeline.jobs()
    counts = await pipeline.run()
    assert (counts.fetched, counts.unchanged, counts.skipped) == (3, 2, 1)
    assert (counts.added, counts.updated, counts.embedded, counts.rejected) == (0, 0, 0, {})
    assert counts.removed == NO_REMOVALS
    after = await pipeline.jobs()
    assert all(
        new.pop("last_seen_at") > old.pop("last_seen_at")
        for new, old in zip(after, before, strict=True)
    )
    assert after == before
    assert pipeline.events.count("embedder built") == 1  # not needed the second time


async def test_changed_job_is_updated_and_embedded_again(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2)])
    await pipeline.run()
    before = await pipeline.jobs()
    pipeline.apis.boards["acme"] = [ashby_job(1, title="Baker"), ashby_job(2)]
    counts = await pipeline.run()
    assert (counts.updated, counts.unchanged, counts.embedded) == (1, 1, 1)
    after = await pipeline.jobs()
    assert after[0]["title"] == "Baker"
    for column in ("id", "first_seen_at"):
        assert [job[column] for job in after] == [job[column] for job in before]


async def test_new_date_alone_changes_nothing(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1, publishedAt=days_ago(50))])
    await pipeline.run()
    [before] = await pipeline.jobs()
    pipeline.apis.boards["acme"] = [ashby_job(1, publishedAt=days_ago(5))]
    counts = await pipeline.run()
    assert (counts.unchanged, counts.embedded) == (1, 0)
    [after] = await pipeline.jobs()
    assert after == before | {"last_seen_at": after["last_seen_at"]}


async def test_failed_board_keeps_its_jobs(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1)])
    await pipeline.add_board("beta", [ashby_job(2)])
    await pipeline.run()
    pipeline.apis.boards["acme"] = 404
    for failures, status in ((1, "active"), (2, "active"), (3, "unverified")):
        counts = await pipeline.run()
        assert (counts.boards_ok, counts.boards_failed, counts.fetched) == (1, 1, 1)
        assert counts.removed == NO_REMOVALS
        board = await pipeline.board("acme")
        assert (board.consecutive_failures, board.status) == (failures, status)
        assert board.last_http_status == 404
    pipeline.apis.fetched.clear()
    await pipeline.run()
    assert pipeline.apis.fetched == ["beta"]
    assert await pipeline.titles() == ["Engineer 1", "Engineer 2"]


async def test_success_resets_the_failures(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", 404)
    await pipeline.run()
    board = await pipeline.board("acme")
    assert (board.consecutive_failures, board.last_http_status) == (1, 404)
    pipeline.apis.boards["acme"] = []
    await pipeline.run()
    assert (await pipeline.board("acme")).consecutive_failures == 0


@pytest.mark.parametrize(("robots", "answer", "http_status"), OUTAGES)
async def test_outage_does_not_count_against_the_board(
    pipeline: Pipeline, robots: httpx.Response, answer: Any, http_status: int | None
) -> None:
    await pipeline.add_board("acme", 404)
    await pipeline.run()
    before = await pipeline.board("acme")
    assert before.consecutive_failures == 1
    pipeline.apis.boards["acme"] = answer
    pipeline.apis.robots = robots
    for _ in range(3):
        counts = await pipeline.run()
        assert (counts.boards_ok, counts.boards_failed) == (0, 1)
    board = await pipeline.board("acme")
    assert (board.consecutive_failures, board.status) == (1, "active")
    assert board.last_http_status == http_status
    assert board.last_fetch_at > before.last_fetch_at


@pytest.mark.parametrize("answer", [404, [{"id": "x"}]], ids=["404", "unreadable"])
async def test_third_other_failure_in_a_row_unverifies(pipeline: Pipeline, answer: Any) -> None:
    await pipeline.add_board("acme", answer)
    for failures, status in ((1, "active"), (2, "active"), (3, "unverified")):
        assert (await pipeline.run()).boards_failed == 1
        board = await pipeline.board("acme")
        assert (board.consecutive_failures, board.status) == (failures, status)


async def test_unverified_board_is_retried_after_a_week(pipeline: Pipeline) -> None:
    for slug, fetched_ago in (
        ("due", timedelta(days=7)),
        ("recent", timedelta(days=7) - timedelta(minutes=5)),
    ):
        await pipeline.add_board(slug, [])
        await pipeline.unverify(slug, fetched_ago)
    recent = await pipeline.board("recent")
    await pipeline.run()
    assert pipeline.apis.fetched == ["due"]
    board = await pipeline.board("due")
    assert (board.status, board.consecutive_failures) == ("active", 0)
    assert await pipeline.board("recent") == recent


@pytest.mark.parametrize("answer", [404, 500])
async def test_retried_board_that_fails_stays_unverified(pipeline: Pipeline, answer: int) -> None:
    await pipeline.add_board("acme", answer)
    await pipeline.unverify("acme", timedelta(days=8))
    assert (await pipeline.run()).boards_failed == 1
    assert (await pipeline.board("acme")).status == "unverified"
    await pipeline.run()
    assert pipeline.apis.fetched.count("acme") == (4 if answer == 500 else 1)  # with its retries


async def test_gone_job_is_removed(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2)])
    await pipeline.add_board("beta", [ashby_job(3)])
    await pipeline.run()
    pipeline.apis.boards |= {"acme": [ashby_job(2)], "beta": []}
    counts = await pipeline.run()
    assert counts.removed == NO_REMOVALS | {"dead": 2}
    assert await pipeline.titles() == ["Engineer 2"]


async def test_stale_job_is_removed(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2)])
    await pipeline.run()
    await pipeline.pool.execute(
        "UPDATE jobs SET first_seen_at = now() - interval '61 days' WHERE title = 'Engineer 1'"
    )
    counts = await pipeline.run()
    assert counts.unchanged == 2
    assert counts.removed == NO_REMOVALS | {"stale": 1}
    assert await pipeline.titles() == ["Engineer 2"]


async def test_oldest_jobs_over_the_cap_are_removed(pipeline: Pipeline) -> None:
    await pipeline.add_board(
        "acme",
        [ashby_job(day, title=f"Cook {day:02}", publishedAt=days_ago(day)) for day in range(1, 13)],
    )
    counts = await pipeline.run(corpus_cap=10)
    assert counts.removed == NO_REMOVALS | {"over_cap": 2}
    assert await pipeline.titles() == [f"Cook {day:02}" for day in range(1, 11)]


async def test_refused_while_another_run_has_the_lock(
    pipeline: Pipeline, database_url: str
) -> None:
    await pipeline.add_board("acme", [ashby_job(1)])
    run = await pipeline.runs.create("manual")
    other = await asyncpg.connect(database_url)
    try:
        assert await RunsRepo(other).try_lock_manual()
        with pytest.raises(RunRefused, match="a manual run is already in progress"):
            await pipeline.service().run(run.id)
    finally:
        await other.close()
    stored = await pipeline.stored_run(run.id)
    assert (stored.status, stored.error) == ("failed", "a manual run is already in progress")
    assert_counts_add_up(stored)
    assert pipeline.events == pipeline.apis.fetched == []


async def test_two_processes_with_the_same_run(pipeline: Pipeline, database_url: str) -> None:
    """The one that comes second must not mark the first one's run as failed."""
    await pipeline.add_board("acme", [ashby_job(1)])
    run = await pipeline.runs.create("manual")
    async with asyncpg.create_pool(database_url, min_size=2, max_size=2) as pool:
        second = Pipeline(pool, pipeline.checker, pipeline.clock, pipeline.apis)
        results = await asyncio.gather(
            pipeline.service().run(run.id), second.service().run(run.id), return_exceptions=True
        )
    assert sorted(type(result).__name__ for result in results) == ["RunCounts", "RunRefused"]
    stored = await pipeline.stored_run(run.id)
    assert (stored.status, stored.counts["added"]) == ("done", 1)


async def test_crash_while_embedding(pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline_module, "EMBED_PAGE_SIZE", 2)
    await pipeline.add_board("acme", [ashby_job(number) for number in range(5)])
    pipeline.embedder.fail_at = 4
    run = await pipeline.runs.create("manual")
    with pytest.raises(RuntimeError, match="no memory left"):
        await pipeline.service().run(run.id)
    stored = await pipeline.stored_run(run.id)
    assert (stored.status, stored.error) == ("failed", "RuntimeError: no memory left")
    assert (stored.counts["added"], stored.counts["embedded"]) == (5, 2)
    assert_counts_add_up(stored)

    pipeline.embedder.fail_at = None
    counts = await pipeline.run()
    assert (counts.unchanged, counts.embedded) == (5, 3)


async def test_crash_while_fetching_keeps_the_boards_before(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    await pipeline.add_board("acme", [ashby_job(1)])
    beta = await pipeline.add_board("beta", [ashby_job(2)])
    fetch = pipeline_module.ashby.fetch_jobs

    async def crash_on_beta(client: RobotsClient, board_id: int, slug: str) -> FetchResult:
        if slug == "beta":
            raise asyncio.CancelledError
        return await fetch(client, board_id, slug)

    monkeypatch.setattr(pipeline_module.ashby, "fetch_jobs", crash_on_beta)
    run = await pipeline.runs.create("manual")
    with pytest.raises(asyncio.CancelledError):
        await pipeline.service().run(run.id)
    stored = await pipeline.stored_run(run.id)
    assert (stored.status, stored.counts["boards_ok"], stored.counts["added"]) == ("failed", 1, 1)
    assert await pipeline.titles() == ["Engineer 1"]
    assert await pipeline.board("beta") == beta


async def test_stored_job_that_now_fails_a_check(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2)])
    await pipeline.run()
    pipeline.apis.boards["acme"] = [ashby_job(1, isListed=False), ashby_job(2)]
    counts = await pipeline.run()
    assert (counts.rejected, counts.unchanged) == ({"unlisted": 1}, 1)
    assert counts.removed == NO_REMOVALS | {"rejected": 1}
    assert await pipeline.titles() == ["Engineer 2"]
    assert await pipeline.rejections() == {ashby_url(1): "unlisted"}


async def test_accepted_job_loses_its_old_rejection(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1, isListed=False)])
    await pipeline.run()
    pipeline.apis.boards["acme"] = [ashby_job(1)]
    counts = await pipeline.run()
    assert counts.added == 1
    assert await pipeline.rejections() == {}


async def test_changed_date_lifts_a_rejection(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1, publishedAt=days_ago(70))])
    assert (await pipeline.run()).rejected == {"stale": 1}
    assert (await pipeline.run()).skipped == 1
    pipeline.apis.boards["acme"] = [ashby_job(1, publishedAt=days_ago(1))]
    assert (await pipeline.run()).added == 1


async def test_edit_under_the_same_date_lifts_a_rejection(pipeline: Pipeline) -> None:
    posted = days_ago(3)
    await pipeline.add_board("acme", [ashby_job(1, title="Freelance Cook", publishedAt=posted)])
    assert (await pipeline.run()).rejected == {"freelance": 1}
    assert (await pipeline.run()).skipped == 1
    pipeline.apis.boards["acme"] = [ashby_job(1, title="Cook", publishedAt=posted)]
    assert (await pipeline.run()).added == 1
    assert await pipeline.titles() == ["Cook"]
    assert await pipeline.rejections() == {}


@pytest.mark.parametrize("cause", ["new rules", "rows from before versions"])
async def test_every_job_is_checked_again_once(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch, cause: str
) -> None:
    posted = days_ago(3)
    await pipeline.add_board(
        "acme",
        [
            ashby_job(1),
            ashby_job(2, publishedAt=posted),
            ashby_job(3, title="Freelance Cook", publishedAt=posted),
        ],
    )
    await pipeline.run()
    before = await pipeline.jobs()
    # As if the old rules had misread one job and wrongly rejected another
    await pipeline.pool.execute(
        "UPDATE jobs SET country_codes = '{FR}' WHERE title = 'Engineer 1'"
    )
    await pipeline.pool.execute(
        """
        WITH gone AS (DELETE FROM jobs WHERE title = 'Engineer 2' RETURNING *)
        INSERT INTO ingest_rejections (board_id, external_id, url, reason, source_updated_at,
                                       content_hash, rules_version)
        SELECT board_id, external_id, url, 'country_unknown', source_posted_at,
               content_hash, rules_version
        FROM gone
        """
    )
    counts = await pipeline.run()
    assert (counts.unchanged, counts.skipped) == (1, 2)

    if cause == "new rules":
        monkeypatch.setattr(pipeline.checker, "rules_version", RULES_VERSION + 1)
    else:
        await pipeline.pool.execute("UPDATE jobs SET rules_version = NULL")
        await pipeline.pool.execute(
            "UPDATE ingest_rejections SET content_hash = NULL, rules_version = NULL"
        )
    counts = await pipeline.run()
    assert (counts.updated, counts.added, counts.rejected) == (1, 1, {"freelance": 1})
    assert (counts.unchanged, counts.skipped) == (0, 0)
    assert counts.embedded == 1  # only the job that was not stored
    after = await pipeline.jobs()
    assert [job["country_codes"] for job in after] == [["DE"], ["DE"]]
    assert after[0]["id"] == before[0]["id"]
    assert await pipeline.rejections() == {ashby_url(3): "freelance"}

    counts = await pipeline.run()
    assert (counts.unchanged, counts.skipped) == (2, 1)


@pytest.mark.parametrize("text", ["a\0b", "a\ud800b"], ids=["NUL", "lone surrogate"])
@pytest.mark.parametrize("field", ["title", "descriptionPlain", "jobUrl"])
async def test_data_that_postgres_refuses(pipeline: Pipeline, field: str, text: str) -> None:
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2)])
    await pipeline.add_board("beta", [ashby_job(3)])
    await pipeline.run()
    # The good change comes first and must be rolled back with the rest.
    pipeline.apis.boards["acme"] = [ashby_job(1, title="Baker"), ashby_job(4, **{field: text})]
    counts = await pipeline.run()
    assert (counts.boards_ok, counts.boards_failed) == (1, 1)
    assert (counts.fetched, counts.unchanged, counts.updated) == (1, 1, 0)
    assert counts.removed == NO_REMOVALS
    assert await pipeline.titles() == ["Engineer 1", "Engineer 2", "Engineer 3"]
    assert await pipeline.rejections() == {}
    board = await pipeline.board("acme")
    assert (board.consecutive_failures, board.last_http_status) == (1, 200)


async def test_run_that_was_killed_is_marked_as_failed(pipeline: Pipeline) -> None:
    killed = await pipeline.runs.create("manual")
    await pipeline.runs.start(killed.id)
    await pipeline.run()
    stored = await pipeline.stored_run(killed.id)
    assert (stored.status, stored.error) == ("failed", "the run stopped without finishing")


async def test_only_a_queued_manual_run_is_done(pipeline: Pipeline) -> None:
    cleanup = await pipeline.runs.create("cleanup")
    running = await pipeline.runs.create("manual")
    await pipeline.runs.start(running.id)
    before = [await pipeline.stored_run(run.id) for run in (cleanup, running)]
    for run_id in (cleanup.id, running.id, 999):
        with pytest.raises(RunRefused, match=f"run {run_id} is not a queued manual run"):
            await pipeline.service().run(run_id)
    assert [await pipeline.stored_run(run.id) for run in (cleanup, running)] == before
    assert pipeline.events == []


async def test_only_active_boards_least_recently_fetched_first(pipeline: Pipeline) -> None:
    for slug in ("a", "b", "c"):
        await pipeline.add_board(slug, [])
    await pipeline.boards.add("ashby", "rejected", None, "rejected")
    await pipeline.pool.execute(
        "UPDATE boards SET last_fetch_at = now() - interval '1 day' WHERE slug = 'a'"
    )
    await pipeline.pool.execute(
        "UPDATE boards SET last_fetch_at = now() - interval '2 days' WHERE slug = 'b'"
    )
    await pipeline.run()
    assert pipeline.apis.fetched == ["c", "b", "a"]


async def test_ingestion_is_closed_before_the_embedder_is_built(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1)])
    await pipeline.run()
    assert pipeline.events == ["ingestion opened", "ingestion closed", "embedder built"]


async def test_greenhouse_name_is_asked_once(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [greenhouse_job(1)], ats="greenhouse")
    pipeline.apis.names["acme"] = 500
    await pipeline.run()
    assert (await pipeline.jobs())[0]["company_name"] == "acme"
    assert (await pipeline.board("acme", "greenhouse")).company_name is None
    pipeline.apis.names["acme"] = "Acme GmbH"
    await pipeline.run()
    assert (await pipeline.jobs())[0]["company_name"] == "Acme GmbH"
    assert (await pipeline.board("acme", "greenhouse")).company_name == "Acme GmbH"
    pipeline.apis.names_asked.clear()
    assert (await pipeline.run()).unchanged == 1
    assert pipeline.apis.names_asked == []


async def test_job_on_two_boards_of_a_company_is_stored_once(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1)])
    await pipeline.add_board("acme-jobs", [greenhouse_job(1)], ats="greenhouse")
    pipeline.apis.names["acme-jobs"] = "ACME Inc."
    counts = await pipeline.run()
    assert (counts.added, counts.rejected) == (1, {"duplicate": 1})
    assert await pipeline.rejections() == {"1": "duplicate"}


async def test_repeated_external_id_counts_once(pipeline: Pipeline) -> None:
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(1, title="Baker")])
    counts = await pipeline.run()
    assert (counts.fetched, counts.added) == (1, 1)
    assert await pipeline.titles() == ["Engineer 1"]
    assert (await pipeline.run()).unchanged == 1
