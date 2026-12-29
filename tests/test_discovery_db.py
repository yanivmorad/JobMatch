"""T61: הסכמה של משרות נבחרות, והשאילתות שלה. DB בלבד, בלי רשת."""
import asyncio

import asyncpg
import pytest

from db import postgres

pytestmark = pytest.mark.db

TABLES = ("discovered_postings", "tracked_companies", "discovery_settings")


async def _tables(conn) -> set:
    rows = await conn.fetch("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
    return {r["table_name"] for r in rows}


async def _legacy(raw_conn) -> None:
    """DB של הגרסה הקודמת: בלי הטבלאות, בלי העמודות ב-jobs, עם משרה קיימת."""
    await postgres.get_pool()
    await postgres.close_pool()
    await raw_conn.execute(
        f"""
        DROP TABLE {', '.join(TABLES)};
        ALTER TABLE jobs DROP COLUMN agent_apply_approved, DROP COLUMN is_discovery;
        INSERT INTO jobs (url, source_url, status) VALUES ('https://old.test/1', 'https://old.test/1', 'COMPLETED');
        """
    )


async def test_migration_on_an_existing_db_keeps_jobs_and_runs_again(empty_db, raw_conn):
    await _legacy(raw_conn)
    pool = await postgres.get_pool()
    assert set(TABLES) <= await _tables(raw_conn)
    job = await raw_conn.fetchrow("SELECT agent_apply_approved, is_discovery FROM jobs")
    assert tuple(job) == (False, False)
    # כבוי עד שהמשתמש מדליק: פריסה לבדה לא מפעילה סריקה
    settings = await raw_conn.fetchrow("SELECT * FROM discovery_settings")
    assert (settings["enabled"], settings["daily_limit"], settings["locations"]) == (False, 5, ["ישראל"])

    await raw_conn.execute("UPDATE discovery_settings SET enabled = TRUE, include = ARRAY['CSM']")
    async with pool.acquire() as conn:
        await postgres.init_db(conn)  # הפעלה נוספת לא מאפסת את ההגדרות
    assert [tuple(r) for r in await raw_conn.fetch("SELECT id, enabled, include FROM discovery_settings")] == [
        (1, True, ["CSM"])
    ]


async def test_two_servers_starting_together_create_one_settings_row(empty_db, raw_conn):
    await _legacy(raw_conn)
    conns = [await asyncpg.connect(empty_db) for _ in range(3)]
    try:
        await asyncio.gather(*(postgres._migrate_discovery(c) for c in conns))
    finally:
        for c in conns:
            await c.close()
    assert await raw_conn.fetchval("SELECT COUNT(*) FROM discovery_settings") == 1
