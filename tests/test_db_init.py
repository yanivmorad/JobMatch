import pytest

from db import postgres
from db.jobs_repository import (
    ApplicationStatus,
    add_new_job,
    get_job_by_url,
    update_application_status,
    update_user_action,
)

pytestmark = pytest.mark.db


async def _columns(conn) -> set:
    rows = await conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'jobs'"
    )
    return {r["column_name"] for r in rows}


async def test_init_on_empty_database(empty_db, raw_conn):
    """באג: על DB ריק השרת קרס (set_type_codec על טיפוס שלא קיים + ALTER לפני CREATE)."""
    await postgres.get_pool()

    cols = await _columns(raw_conn)
    assert {"id", "url", "status", "application_status", "updated_at", "agent_reason"} <= cols


async def test_init_is_idempotent(empty_db):
    await postgres.get_pool()
    await postgres.close_pool()
    await postgres.get_pool()  # לא אמור לזרוק
    pool = await postgres.get_pool()
    async with pool.acquire() as conn:
        await postgres.init_db(conn)  # ריצה שלישית


async def test_init_migrates_legacy_schema(empty_db, raw_conn):
    """DB שנוצר בגרסה ישנה: Enum חלקי, בלי updated_at ובלי application_status."""
    await raw_conn.execute(
        """
        CREATE TYPE job_status AS ENUM ('NEW', 'PENDING_RESOLVE', 'COMPLETED');
        CREATE TABLE jobs (
            id SERIAL PRIMARY KEY,
            url TEXT UNIQUE NOT NULL,
            status job_status DEFAULT 'NEW',
            company TEXT, job_title TEXT, source TEXT, full_description TEXT,
            analysis_result JSONB, user_action TEXT DEFAULT 'none',
            is_archived BOOLEAN DEFAULT FALSE, error_log TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            scraped_at TIMESTAMPTZ, analyzed_at TIMESTAMPTZ
        );
        INSERT INTO jobs (url, status) VALUES ('https://old.example/job', 'COMPLETED');
        """
    )

    await postgres.get_pool()

    cols = await _columns(raw_conn)
    assert {"application_status", "updated_at", "agent_note", "agent_updated_at", "agent_reason"} <= cols
    assert await raw_conn.fetchval("SELECT to_regclass('agent_tokens') IS NOT NULL")  # T37

    enum_values = {
        r["enumlabel"]
        for r in await raw_conn.fetch(
            "SELECT enumlabel FROM pg_enum e JOIN pg_type t ON t.oid = e.enumtypid WHERE t.typname = 'job_status'"
        )
    }
    assert set(postgres.JOB_STATUSES) <= enum_values

    old = await get_job_by_url("https://old.example/job")
    assert old["application_status"] == "pending"


async def test_status_enum_is_returned_as_str(db):
    await add_new_job("https://example.com/job/1")
    job = await get_job_by_url("https://example.com/job/1")
    assert job["status"] == "PENDING_RESOLVE"
    assert isinstance(job["status"], str)


async def test_update_user_action_writes_application_status(db):
    """באג: update_user_action כתב לעמודה application_status שלא הייתה קיימת."""
    url = "https://example.com/job/2"
    await add_new_job(url)

    await update_user_action(url, "applied")
    job = await get_job_by_url(url)
    assert job["application_status"] == "applied"
    assert job["user_action"] == "applied"
    assert job["is_archived"] is True

    await update_user_action(url, "ignored")
    assert (await get_job_by_url(url))["application_status"] == "not_relevant"


async def test_update_application_status(db):
    url = "https://example.com/job/3"
    await add_new_job(url)

    await update_application_status(url, ApplicationStatus.INTERVIEW)
    job = await get_job_by_url(url)
    assert job["application_status"] == "interview"
    assert job["is_archived"] is False

    await update_application_status(url, ApplicationStatus.REJECTED)
    job = await get_job_by_url(url)
    assert job["application_status"] == "rejected"
    assert job["is_archived"] is True
    assert job["user_action"] == "ignored"


async def _profile_columns(conn) -> dict:
    rows = await conn.fetch(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'profile'"
    )
    return {r["column_name"]: r["data_type"] for r in rows}


async def test_profile_table_has_updated_at_on_empty_db(empty_db, raw_conn):
    await postgres.get_pool()
    cols = await _profile_columns(raw_conn)
    assert cols.get("updated_at") == "timestamp with time zone"


async def test_init_adds_profile_updated_at_to_legacy_table(empty_db, raw_conn):
    """
    T10: טבלת profile שנוצרה בלי updated_at. CREATE TABLE IF NOT EXISTS לא נוגע בטבלה קיימת,
    ולכן בלי ALTER ... ADD COLUMN IF NOT EXISTS השמירה (שכותבת updated_at) נכשלת.
    """
    await raw_conn.execute(
        """
        CREATE TABLE profile (key TEXT PRIMARY KEY, content TEXT NOT NULL);
        INSERT INTO profile (key, content) VALUES ('resume', 'קורות חיים ישנים');
        """
    )

    pool = await postgres.get_pool()
    async with pool.acquire() as conn:
        await postgres.init_db(conn)  # ריצה שנייה על אותה טבלה: idempotent

    cols = await _profile_columns(raw_conn)
    assert cols.get("updated_at") == "timestamp with time zone"
    # השורה הקיימת לא השתנתה, ו-updated_at שלה NULL: לא ידוע מתי נשמרה, ולא ממציאים זמן
    row = await raw_conn.fetchrow("SELECT content, updated_at FROM profile WHERE key = 'resume'")
    assert row["content"] == "קורות חיים ישנים"
    assert row["updated_at"] is None

    from services import profile_service

    await profile_service.set_profile("resume", "קורות חיים חדשים")
    assert await raw_conn.fetchval("SELECT updated_at FROM profile WHERE key = 'resume'") is not None


async def test_agent_tokens_default_scopes_include_jobs_write_existing_unchanged(empty_db, raw_conn):
    """
    T43: טבלת agent_tokens קיימת (מ-T37) עם ברירת המחדל הישנה וטוקן אחד. init_db מעדכן את ברירת
    המחדל (טוקן חדש מקבל jobs:write), והטוקן הקיים לא משתנה (המשתמש יוצר טוקן חדש).
    """
    await raw_conn.execute(
        """
        CREATE TABLE agent_tokens (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            token_hash TEXT UNIQUE NOT NULL,
            token_prefix TEXT NOT NULL,
            scopes TEXT[] NOT NULL DEFAULT ARRAY['applications:read', 'applications:write'],
            created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            last_used_at TIMESTAMP WITH TIME ZONE,
            revoked_at TIMESTAMP WITH TIME ZONE
        );
        INSERT INTO agent_tokens (name, token_hash, token_prefix) VALUES ('old', 'h-old', 'jmag_old');
        """
    )

    pool = await postgres.get_pool()
    async with pool.acquire() as conn:
        await postgres.init_db(conn)  # ריצה שנייה: idempotent

    await raw_conn.execute("INSERT INTO agent_tokens (name, token_hash, token_prefix) VALUES ('new', 'h-new', 'jmag_new')")
    scopes = {r["name"]: list(r["scopes"]) for r in await raw_conn.fetch("SELECT name, scopes FROM agent_tokens")}
    assert scopes["old"] == ["applications:read", "applications:write"]
    assert scopes["new"] == ["applications:read", "applications:write", "jobs:write"]


async def test_agent_tokens_default_scopes_on_empty_db(empty_db, raw_conn):
    await postgres.get_pool()
    await raw_conn.execute("INSERT INTO agent_tokens (name, token_hash, token_prefix) VALUES ('n', 'h', 'p')")
    assert "jobs:write" in await raw_conn.fetchval("SELECT scopes FROM agent_tokens")
