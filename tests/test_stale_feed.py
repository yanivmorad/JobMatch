"""
T27: משרה בפיד שלא נגעו בה 7 ימים עוברת לארכיון עם user_action = 'stale'.
הגיל: GREATEST(COALESCE(analyzed_at, created_at), updated_at), כך שחזרה מהארכיון (updated_at = NOW) מאפסת אותו.
"""
import asyncio

import pytest

from db.jobs_repository import (
    ApplicationStatus,
    auto_archive_stale_feed_jobs,
    delete_archived_older_than,
    get_job_by_url,
    retry_job,
    update_manual_job,
    update_application_status,
    update_user_action,
)
from workers import worker_manager


async def _insert(raw_conn, url, *, days=8, status="COMPLETED", archived=False,
                  app_status="pending", user_action="none", use_analyzed=True):
    """INSERT: הטריגר (BEFORE UPDATE) לא רץ, אז updated_at נשמר כמו שהוא."""
    await raw_conn.execute(
        """
        INSERT INTO jobs (url, source_url, status, is_archived, application_status, user_action,
                          created_at, analyzed_at, updated_at)
        VALUES ($1, $1, $2::job_status, $3, $4, $5,
                NOW() - make_interval(days => $6),
                CASE WHEN $7 THEN NOW() - make_interval(days => $6) END,
                NOW() - make_interval(days => $6))
        """,
        url, status, archived, app_status, user_action, days, use_analyzed,
    )


@pytest.mark.db
async def test_stale_feed_job_archived_with_stale_marker(db, raw_conn):
    await _insert(raw_conn, "https://x/old")
    await _insert(raw_conn, "https://x/fresh", days=6)
    assert await auto_archive_stale_feed_jobs(7) == 1

    old = await get_job_by_url("https://x/old")
    assert old["is_archived"] is True and old["user_action"] == "stale"
    # updated_at = עכשיו: מחיקת הארכיון (T17) סופרת 90 יום מכאן
    assert await delete_archived_older_than(1) == 0
    fresh = await get_job_by_url("https://x/fresh")
    assert fresh["is_archived"] is False and fresh["user_action"] == "none"


@pytest.mark.db
async def test_stale_feed_falls_back_to_created_at_without_analyzed_at(db, raw_conn):
    await _insert(raw_conn, "https://x/noanalyzed", use_analyzed=False)
    assert await auto_archive_stale_feed_jobs(7) == 1


@pytest.mark.db
async def test_stale_feed_skips_jobs_user_touched_or_not_in_feed(db, raw_conn):
    await _insert(raw_conn, "https://x/applied", app_status="applied", user_action="applied")
    await _insert(raw_conn, "https://x/interview", app_status="interview", user_action="none")
    await _insert(raw_conn, "https://x/ignored", app_status="not_relevant", user_action="ignored")
    await _insert(raw_conn, "https://x/marked", user_action="archive")
    await _insert(raw_conn, "https://x/archived", archived=True)
    await _insert(raw_conn, "https://x/pending-status", status="WAITING_FOR_AI")
    await _insert(raw_conn, "https://x/new", status="NEW")
    assert await auto_archive_stale_feed_jobs(7) == 0
    assert (await get_job_by_url("https://x/applied"))["user_action"] == "applied"
    assert (await get_job_by_url("https://x/archived"))["user_action"] == "none"


@pytest.mark.db
async def test_stale_feed_null_columns_count_as_feed(db, raw_conn):
    # INSERT ולא UPDATE: הטריגר היה מאפס את updated_at
    await _insert(raw_conn, "https://x/nulls", app_status=None, user_action=None)
    assert await auto_archive_stale_feed_jobs(7) == 1


@pytest.mark.db
async def test_restore_from_stale_clears_marker_and_is_not_rearchived(db, raw_conn):
    url = "https://x/restore"
    await _insert(raw_conn, url)
    assert await auto_archive_stale_feed_jobs(7) == 1

    assert await update_user_action(url, "none") is True
    job = await get_job_by_url(url)
    assert job["is_archived"] is False and job["user_action"] == "none"  # 'stale' אופס
    # analyzed_at עדיין בן 8 ימים, אבל updated_at חדש -> לא מתארכבת שוב
    assert await auto_archive_stale_feed_jobs(7) == 0


@pytest.mark.db
async def test_application_status_change_on_stale_job_leaves_stale(db, raw_conn):
    url = "https://x/stale-then-applied"
    await _insert(raw_conn, url)
    await auto_archive_stale_feed_jobs(7)
    await update_application_status(url, ApplicationStatus.APPLIED)
    job = await get_job_by_url(url)
    assert job["user_action"] == "applied"  # 'stale' לא "נדבק"


@pytest.mark.db
@pytest.mark.parametrize("how", ["retry", "manual"])
async def test_retry_or_manual_update_clears_stale_marker(db, raw_conn, how):
    url = "https://x/back-" + how
    await _insert(raw_conn, url)
    await auto_archive_stale_feed_jobs(7)
    if how == "retry":
        assert await retry_job(url) is not None
    else:
        assert await update_manual_job(url, "c", "t", "d") is True
    job = await get_job_by_url(url)
    assert job["is_archived"] is False and job["user_action"] == "none"


async def test_maintenance_worker_calls_stale_before_retention(monkeypatch):
    order = []

    async def fake_ghost():
        return 0

    async def fake_stale(days):
        order.append(("stale", days))
        return 3

    async def fake_delete(_days):
        order.append(("delete",))
        return 0

    async def fake_prune():
        return 0

    async def fake_sleep(_s):
        raise asyncio.CancelledError

    monkeypatch.setattr(worker_manager, "auto_archive_old_applications", fake_ghost)
    monkeypatch.setattr(worker_manager, "auto_archive_stale_feed_jobs", fake_stale)
    monkeypatch.setattr(worker_manager, "delete_archived_older_than", fake_delete)
    monkeypatch.setattr(worker_manager, "prune_inbound_messages", fake_prune)
    monkeypatch.setattr(worker_manager.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        await worker_manager.maintenance_worker(interval_seconds=1)
    assert order == [("stale", worker_manager.FEED_STALE_DAYS), ("delete",)]
    assert worker_manager.FEED_STALE_DAYS == 7


async def test_maintenance_stale_failure_does_not_skip_retention(monkeypatch):
    deleted = []

    async def ok():
        return 0

    async def boom(_days):
        raise RuntimeError("db")

    async def fake_delete(_days):
        deleted.append(1)
        return 0

    async def fake_sleep(_s):
        raise asyncio.CancelledError

    monkeypatch.setattr(worker_manager, "auto_archive_old_applications", ok)
    monkeypatch.setattr(worker_manager, "auto_archive_stale_feed_jobs", boom)
    monkeypatch.setattr(worker_manager, "delete_archived_older_than", fake_delete)
    monkeypatch.setattr(worker_manager, "prune_inbound_messages", ok)
    monkeypatch.setattr(worker_manager.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        await worker_manager.maintenance_worker(interval_seconds=1)
    assert deleted == [1]
