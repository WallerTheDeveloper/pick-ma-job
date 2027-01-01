"""`JobsRepo` against a real database."""

from dataclasses import asdict, replace
from datetime import timedelta
from uuid import UUID, uuid4

import asyncpg
import pytest

from repositories.boards import Board, BoardsRepo
from repositories.jobs import Job, JobCounts, JobsRepo, JobText, NewJob, Posting, StoredPosting

DAY = timedelta(days=1)


@pytest.fixture
def new_job(board: Board) -> NewJob:
    return NewJob(
        board_id=board.id,
        external_id="42",
        url="https://example.com/jobs/42",
        apply_url="https://example.com/jobs/42/apply",
        title="Senior Engineer (m/f/d)",
        title_norm="senior engineer",
        company_name="Acme GmbH",
        company_name_norm="acme",
        location_text="Berlin or Vienna",
        work_mode="hybrid",
        country_codes=("DE", "AT"),
        remote_countries=("*",),
        employment_type="full_time",
        language="en",
        source_posted_at=board.created_at - 3 * DAY,
        description_short="Build things.",
        content_hash="hash-1",
        rules_version=1,
    )


@pytest.fixture
async def other_board(conn: asyncpg.Connection) -> Board:
    board = await BoardsRepo(conn).add("ashby", "other", None, "active")
    assert board is not None
    return board


async def external_ids(conn: asyncpg.Connection, board: Board) -> set[str]:
    return set(await JobsRepo(conn).stored_postings(board.id))


async def stored(conn: asyncpg.Connection, job_id: UUID) -> Job:
    job = await JobsRepo(conn).get(job_id)
    assert job is not None
    return job


async def embedding(conn: asyncpg.Connection, job_id: UUID) -> str | None:
    return await conn.fetchval("SELECT embedding::text FROM jobs WHERE id = $1", job_id)


async def embed_and_backdate(conn: asyncpg.Connection, job_id: UUID) -> Job:
    """Embed the job and move its times a day back; `now()` is fixed in a transaction."""
    await JobsRepo(conn).set_embeddings({job_id: [0.5] * 384})
    await conn.execute(
        """
        UPDATE jobs SET first_seen_at = first_seen_at - $2::interval,
                        last_seen_at = last_seen_at - $2::interval,
                        updated_at = updated_at - $2::interval
        WHERE id = $1
        """,
        job_id,
        DAY,
    )
    return await stored(conn, job_id)


async def test_upsert_and_get(conn: asyncpg.Connection, new_job: NewJob) -> None:
    job_id = await JobsRepo(conn).upsert(new_job)
    now = await conn.fetchval("SELECT now()")
    assert await stored(conn, job_id) == Job(
        **asdict(new_job),
        id=job_id,
        first_seen_at=now,
        last_seen_at=now,
        effective_posted_at=now - 3 * DAY,
        updated_at=now,
    )
    assert await embedding(conn, job_id) is None


async def test_optional_values_can_be_none(conn: asyncpg.Connection, new_job: NewJob) -> None:
    job = replace(new_job, apply_url=None, remote_countries=None, source_posted_at=None)
    result = await stored(conn, await JobsRepo(conn).upsert(job))
    assert result.apply_url is result.remote_countries is result.source_posted_at is None


async def test_get_missing(conn: asyncpg.Connection) -> None:
    assert await JobsRepo(conn).get(uuid4()) is None


async def test_upsert_unchanged_content(conn: asyncpg.Connection, new_job: NewJob) -> None:
    repo = JobsRepo(conn)
    job_id = await repo.upsert(new_job)
    before = await embed_and_backdate(conn, job_id)
    vector = await embedding(conn, job_id)
    assert await repo.upsert(new_job) == job_id
    assert await stored(conn, job_id) == replace(before, last_seen_at=before.last_seen_at + DAY)
    assert vector is not None
    assert await embedding(conn, job_id) == vector
    assert await conn.fetchval("SELECT count(*) FROM jobs") == 1


async def test_upsert_by_new_rules(conn: asyncpg.Connection, new_job: NewJob) -> None:
    repo = JobsRepo(conn)
    job_id = await repo.upsert(new_job)
    before = await embed_and_backdate(conn, job_id)
    reread = replace(new_job, country_codes=("DE",), rules_version=2)
    await repo.upsert(reread)
    after = await stored(conn, job_id)
    assert (after.country_codes, after.rules_version) == (("DE",), 2)
    assert after.updated_at == before.updated_at
    assert await embedding(conn, job_id) is not None
    # The embedding is made from the shortened description
    await repo.upsert(replace(reread, description_short="Build", rules_version=3))
    assert (await stored(conn, job_id)).updated_at == before.updated_at + DAY
    assert await embedding(conn, job_id) is None


async def test_upsert_changed_content(
    conn: asyncpg.Connection, new_job: NewJob, board: Board
) -> None:
    repo = JobsRepo(conn)
    job_id = await repo.upsert(new_job)
    before = await embed_and_backdate(conn, job_id)
    # Every value but the key differs, so a column left out of the update shows.
    changed = NewJob(
        board_id=board.id,
        external_id="42",
        url="https://example.com/new",
        apply_url=None,
        title="Data Analyst (all)",
        title_norm="data analyst",
        company_name="Acme Labs AG",
        company_name_norm="acme labs",
        location_text="Remote, France",
        work_mode="remote",
        country_codes=("FR",),
        remote_countries=("FR",),
        employment_type="contract",
        language="fr",
        source_posted_at=board.created_at - 5 * DAY,
        description_short="Analyse things.",
        content_hash="hash-2",
        rules_version=2,
    )
    assert await repo.upsert(changed) == job_id
    assert await stored(conn, job_id) == Job(
        **asdict(changed),
        id=job_id,
        first_seen_at=before.first_seen_at,
        last_seen_at=before.last_seen_at + DAY,
        effective_posted_at=board.created_at - 5 * DAY,
        updated_at=before.updated_at + DAY,
    )
    assert await embedding(conn, job_id) is None
    assert await conn.fetchval("SELECT count(*) FROM jobs") == 1


@pytest.mark.parametrize("offset", [None, DAY], ids=["missing", "later"])
async def test_effective_posted_at_falls_back_to_first_seen(
    conn: asyncpg.Connection, new_job: NewJob, board: Board, offset: timedelta | None
) -> None:
    source_posted_at = None if offset is None else board.created_at + offset
    job_id = await JobsRepo(conn).upsert(replace(new_job, source_posted_at=source_posted_at))
    job = await stored(conn, job_id)
    assert job.source_posted_at == source_posted_at
    assert job.effective_posted_at == job.first_seen_at


async def test_set_embeddings(conn: asyncpg.Connection, new_job: NewJob) -> None:
    repo = JobsRepo(conn)
    first = await repo.upsert(new_job)
    second = await repo.upsert(replace(new_job, external_id="43"))
    # 1e-05 checks exponent notation.
    await repo.set_embeddings(
        {first: [0.25] * 384, second: [-0.5] * 383 + [1e-05], uuid4(): [0.0] * 384}
    )
    assert await embedding(conn, first) == f"[{','.join(['0.25'] * 384)}]"
    values = [float(v) for v in (await embedding(conn, second) or "").strip("[]").split(",")]
    assert values[:383] == [-0.5] * 383
    assert values[383] == pytest.approx(1e-05, rel=0.01)


async def test_set_embeddings_empty(conn: asyncpg.Connection) -> None:
    await JobsRepo(conn).set_embeddings({})


async def test_set_embeddings_is_all_or_nothing(
    migrated_database_url: str,
) -> None:
    """Checked without an outer transaction, which would roll back by itself."""
    other = await asyncpg.connect(migrated_database_url)
    try:
        # A temporary table hides `jobs` from this connection and goes away with it.
        await other.execute("CREATE TEMP TABLE jobs (id uuid, embedding halfvec(384))")
        first, second = uuid4(), uuid4()
        await other.execute("INSERT INTO jobs (id) VALUES ($1), ($2)", first, second)
        with pytest.raises(asyncpg.DataError):
            await JobsRepo(other).set_embeddings({first: [0.5] * 384, second: [0.5] * 383})
        assert await embedding(other, first) is None
    finally:
        await other.close()


async def test_stored_postings(
    conn: asyncpg.Connection, new_job: NewJob, board: Board, other_board: Board
) -> None:
    repo = JobsRepo(conn)
    now = await conn.fetchval("SELECT now()")
    await repo.upsert(new_job)
    unversioned = replace(new_job, external_id="43", content_hash="hash-2", rules_version=None)
    await repo.upsert(unversioned)
    assert await repo.stored_postings(board.id) == {
        "42": StoredPosting("hash-1", now, 1),
        "43": StoredPosting("hash-2", now, None),
    }
    assert await repo.stored_postings(other_board.id) == {}


async def test_postings_on_other_boards(
    conn: asyncpg.Connection, new_job: NewJob, board: Board, other_board: Board
) -> None:
    repo = JobsRepo(conn)
    await repo.upsert(new_job)
    await repo.upsert(replace(new_job, board_id=other_board.id, title="Cook"))
    await repo.upsert(
        replace(new_job, board_id=other_board.id, external_id="43", company_name_norm="else")
    )
    assert await repo.postings_on_other_boards("acme", board.id) == [
        Posting("Acme GmbH", "Cook", "Berlin or Vienna")
    ]


async def test_mark_seen(conn: asyncpg.Connection, new_job: NewJob, board: Board) -> None:
    repo = JobsRepo(conn)
    seen = await repo.upsert(new_job)
    unseen = await repo.upsert(replace(new_job, external_id="43"))
    before = [await embed_and_backdate(conn, job_id) for job_id in (seen, unseen)]
    vector = await embedding(conn, seen)
    await repo.mark_seen(board.id, ["42", "missing"])
    now = await conn.fetchval("SELECT now()")
    assert await stored(conn, seen) == replace(before[0], last_seen_at=now)
    assert await embedding(conn, seen) == vector
    assert await stored(conn, unseen) == before[1]


async def test_mark_seen_nothing(conn: asyncpg.Connection, board: Board) -> None:
    await JobsRepo(conn).mark_seen(board.id, [])


async def test_delete(
    conn: asyncpg.Connection, new_job: NewJob, board: Board, other_board: Board
) -> None:
    repo = JobsRepo(conn)
    for job in (
        new_job,
        replace(new_job, external_id="43"),
        replace(new_job, board_id=other_board.id),
    ):
        await repo.upsert(job)
    assert await repo.delete(board.id, ["42", "missing"]) == 1
    assert await repo.delete(board.id, []) == 0
    assert await external_ids(conn, board) == {"43"}
    assert await external_ids(conn, other_board) == {"42"}


async def test_delete_dead_only_on_the_given_boards(
    conn: asyncpg.Connection, new_job: NewJob, board: Board, other_board: Board
) -> None:
    repo = JobsRepo(conn)
    now = await conn.fetchval("SELECT now()")
    for board_id in (board.id, other_board.id):
        await embed_and_backdate(conn, await repo.upsert(replace(new_job, board_id=board_id)))
    await repo.upsert(replace(new_job, external_id="43"))
    assert await repo.delete_dead([], now) == 0
    assert await repo.delete_dead([board.id], now) == 1
    assert await external_ids(conn, board) == {"43"}
    assert await external_ids(conn, other_board) == {"42"}


async def test_delete_stale(conn: asyncpg.Connection, new_job: NewJob, board: Board) -> None:
    repo = JobsRepo(conn)
    now = await conn.fetchval("SELECT now()")
    for external_id, age in (("60", 60 * DAY), ("older", 60 * DAY + timedelta(seconds=1))):
        await repo.upsert(replace(new_job, external_id=external_id, source_posted_at=now - age))
    assert await repo.delete_stale(60 * DAY) == 1
    assert await external_ids(conn, board) == {"60"}


async def test_delete_over_cap(conn: asyncpg.Connection, new_job: NewJob, board: Board) -> None:
    repo = JobsRepo(conn)
    now = await conn.fetchval("SELECT now()")
    for days in (3, 1, 4, 2):
        await repo.upsert(
            replace(new_job, external_id=str(days), source_posted_at=now - days * DAY)
        )
    assert await repo.delete_over_cap(4) == 0
    assert await repo.delete_over_cap(2) == 2
    assert await external_ids(conn, board) == {"1", "2"}


async def test_list_without_embedding(conn: asyncpg.Connection, new_job: NewJob) -> None:
    repo = JobsRepo(conn)
    ids = [await repo.upsert(replace(new_job, external_id=str(number))) for number in range(4)]
    await repo.set_embeddings({ids.pop(): [0.5] * 384})
    ids.sort()
    first = await repo.list_without_embedding(2)
    assert [job.id for job in first] == ids[:2]
    assert first[0] == JobText(
        ids[0], "Senior Engineer (m/f/d)", "Acme GmbH", "Berlin or Vienna", "Build things."
    )
    rest = await repo.list_without_embedding(2, after=ids[1])
    assert [job.id for job in rest] == ids[2:]
    assert await repo.list_without_embedding(2, after=ids[2]) == []


async def test_counts(conn: asyncpg.Connection, new_job: NewJob, other_board: Board) -> None:
    repo = JobsRepo(conn)
    assert await repo.counts() == JobCounts(total=0, by_language={}, by_work_mode={}, by_ats={})
    await repo.upsert(new_job)
    await repo.upsert(replace(new_job, external_id="43", language="de"))
    await repo.upsert(replace(new_job, board_id=other_board.id, work_mode="remote"))
    assert await repo.counts() == JobCounts(
        total=3,
        by_language={"en": 2, "de": 1},
        by_work_mode={"hybrid": 2, "remote": 1},
        by_ats={"greenhouse": 2, "ashby": 1},
    )
