"""`JobsRepo` against a real database."""

from dataclasses import asdict, replace
from datetime import timedelta
from uuid import UUID, uuid4

import asyncpg
import pytest

from repositories.boards import Board
from repositories.jobs import Job, JobsRepo, NewJob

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
    )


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
