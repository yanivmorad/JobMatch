"""
T17: מחיקה אוטומטית מהארכיון אחרי ARCHIVE_RETENTION_DAYS ימים (ברירת מחדל 90, החלטה מ-2026-11-25).

"מתי נכנסה לארכיון" נמדד לפי updated_at: הטריגר update_jobs_updated_at מעדכן אותו בכל UPDATE,
והכניסה לארכיון (is_archived = TRUE) היא UPDATE. לכן updated_at של משרה בארכיון תמיד >= זמן
הכניסה לארכיון, ו-"updated_at לפני N ימים" מבטיח שהיא בארכיון לפחות N ימים. נגיעה מאוחרת בשורה
רק דוחה את המחיקה (הכיוון הבטוח), אף פעם לא מקדימה אותה.
הגשות (APPLIED_STATUSES) לא נמחקות מהארכיון בכלל (T58, ראו גם test_application_events.py).
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

import pytest

from db.jobs_repository import (
    ApplicationStatus,
    add_new_job,
    auto_archive_old_applications,
    delete_archived_older_than,
    get_job_by_url,
    update_application_status,
    update_user_action,
)
from workers import worker_manager


async def _zero():
    return 0


async def _insert(raw_conn, url, *, archived, days_ago, application_status="pending"):
    """שורה עם updated_at בעבר. ב-INSERT הטריגר (BEFORE UPDATE) לא רץ, אז הערך נשמר כמו שהוא."""
    await raw_conn.execute(
        """
        INSERT INTO jobs (url, source_url, is_archived, application_status, created_at, updated_at)
        VALUES ($1, $1, $2, $3, NOW() - make_interval(days => $4), NOW() - make_interval(days => $4))
        """,
        url,
        archived,
        application_status,
        days_ago,
    )


async def _urls(raw_conn):
    return {r["url"] for r in await raw_conn.fetch("SELECT url FROM jobs")}


# --- השאילתה (DB) ---


@pytest.mark.db
async def test_deletes_only_archived_jobs_older_than_retention(db, raw_conn):
    await _insert(raw_conn, "https://x/archived-old", archived=True, days_ago=100,
                  application_status="not_relevant")
    await _insert(raw_conn, "https://x/ghosted-old", archived=True, days_ago=91,
                  application_status="ghosted")
    await _insert(raw_conn, "https://x/archived-new", archived=True, days_ago=10)
    await _insert(raw_conn, "https://x/archived-89", archived=True, days_ago=89)
    # הגשות בארכיון נשמרות, בכל שלב (T58)
    await _insert(raw_conn, "https://x/interview-archived-old", archived=True, days_ago=120,
                  application_status="interview")
    # לא בארכיון: לא נמחקות לעולם, גם אם ישנות מאוד (כולל הגשה / ראיון שלא הועברו לארכיון)
    await _insert(raw_conn, "https://x/active-old", archived=False, days_ago=400)
    await _insert(raw_conn, "https://x/applied-old", archived=False, days_ago=400,
                  application_status="applied")
    await _insert(raw_conn, "https://x/interview-old", archived=False, days_ago=400,
                  application_status="interview")

    assert await delete_archived_older_than(90) == 1

    assert await _urls(raw_conn) == {
        "https://x/ghosted-old",
        "https://x/interview-archived-old",
        "https://x/archived-new",
        "https://x/archived-89",
        "https://x/active-old",
        "https://x/applied-old",
        "https://x/interview-old",
    }


@pytest.mark.db
async def test_retention_days_parameter_is_respected(db, raw_conn):
    await _insert(raw_conn, "https://x/archived-10", archived=True, days_ago=10)
    await _insert(raw_conn, "https://x/archived-3", archived=True, days_ago=3)

    assert await delete_archived_older_than(90) == 0
    assert await delete_archived_older_than(5) == 1
    assert await _urls(raw_conn) == {"https://x/archived-3"}


@pytest.mark.db
async def test_old_job_archived_today_is_not_deleted(db, raw_conn):
    """משרה שנוספה לפני 200 יום ונכנסה לארכיון היום: נספר מהכניסה לארכיון, לא מ-created_at."""
    url = "https://x/old-job-archived-now"
    await _insert(raw_conn, url, archived=False, days_ago=200)

    await update_user_action(url, "archive")
    assert (await get_job_by_url(url))["is_archived"] is True

    assert await delete_archived_older_than(90) == 0
    assert await get_job_by_url(url) is not None


@pytest.mark.db
async def test_max_retention_does_not_break_the_query(db, raw_conn):
    """התקרה של archive_retention_days (36500) עדיין בטווח של timestamp ו-int4."""
    await _insert(raw_conn, "https://x/archived-old", archived=True, days_ago=400)
    assert await delete_archived_older_than(worker_manager.MAX_ARCHIVE_RETENTION_DAYS) == 0


@pytest.mark.db
@pytest.mark.parametrize(
    "archive",
    [
        lambda url: update_user_action(url, "archive"),
        lambda url: update_application_status(url, ApplicationStatus.REJECTED),
        None,  # auto_archive_old_applications
    ],
    ids=["update_user_action", "update_application_status", "auto_archive_old_applications"],
)
async def test_archiving_sets_updated_at_without_the_trigger(db, raw_conn, archive):
    """
    זמן הכניסה לארכיון לא תלוי רק בטריגר: שלושת ה-UPDATE-ים שמעבירים לארכיון כותבים
    updated_at = NOW() במפורש. בלי זה, בלי הטריגר, משרה ישנה שנכנסה היום לארכיון נמחקת מיד.
    """
    url = "https://x/archived-without-trigger"
    status = "applied" if archive is None else "pending"
    await _insert(raw_conn, url, archived=False, days_ago=200, application_status=status)
    await raw_conn.execute("ALTER TABLE jobs DISABLE TRIGGER update_jobs_updated_at")
    await raw_conn.execute("UPDATE jobs SET applied_at = NOW() - INTERVAL '40 days'")

    if archive is None:
        assert await auto_archive_old_applications() == 1
    else:
        await archive(url)

    job = await get_job_by_url(url)
    assert job["is_archived"] is True
    # updated_at ישירות: דחייה / ללא מענה לא נמחקות בכל מקרה (T58)
    assert datetime.now(timezone.utc) - job["updated_at"] < timedelta(hours=1)
    assert await delete_archived_older_than(90) == 0


@pytest.mark.db
async def test_deleting_archived_job_removes_its_notifications(db, raw_conn):
    """job_notifications מפנה ל-jobs עם ON DELETE CASCADE: המחיקה לא נכשלת על מפתח זר."""
    await _insert(raw_conn, "https://x/archived-notified", archived=True, days_ago=120)
    job_id = await raw_conn.fetchval("SELECT id FROM jobs WHERE url = 'https://x/archived-notified'")
    await raw_conn.execute(
        "INSERT INTO job_notifications (job_id, channel, recipient) VALUES ($1, 'telegram', '1')",
        job_id,
    )

    assert await delete_archived_older_than(90) == 1
    assert await raw_conn.fetchval("SELECT COUNT(*) FROM job_notifications") == 0


@pytest.mark.db
async def test_empty_archive_returns_zero(db):
    await add_new_job("https://x/new")
    assert await delete_archived_older_than(90) == 0


# --- ARCHIVE_RETENTION_DAYS (בלי DB) ---


def test_retention_days_default_when_unset(monkeypatch):
    monkeypatch.delenv("ARCHIVE_RETENTION_DAYS", raising=False)
    assert worker_manager.archive_retention_days() == 90


def test_retention_days_default_when_empty(monkeypatch, caplog):
    monkeypatch.setenv("ARCHIVE_RETENTION_DAYS", "  ")
    with caplog.at_level(logging.WARNING):
        assert worker_manager.archive_retention_days() == 90
    assert "ARCHIVE_RETENTION_DAYS" not in caplog.text  # ריק = לא הוגדר, בלי אזהרה


def test_retention_days_read_from_env(monkeypatch):
    monkeypatch.setenv("ARCHIVE_RETENTION_DAYS", " 30 ")
    assert worker_manager.archive_retention_days() == 30


@pytest.mark.parametrize("value", ["abc", "0", "-5", "1.5", "90d"])
def test_retention_days_invalid_falls_back_to_default_with_warning(monkeypatch, caplog, value):
    monkeypatch.setenv("ARCHIVE_RETENTION_DAYS", value)
    with caplog.at_level(logging.WARNING):
        assert worker_manager.archive_retention_days() == 90
    assert "ARCHIVE_RETENTION_DAYS" in caplog.text


@pytest.mark.parametrize("value", ["36501", "9999999", "99999999999"])
def test_retention_days_capped_with_warning(monkeypatch, caplog, value):
    """ערך ענק (למשל כדי "לכבות") שבר את כל סבב התחזוקה: timestamp out of range / int4."""
    monkeypatch.setenv("ARCHIVE_RETENTION_DAYS", value)
    with caplog.at_level(logging.WARNING):
        assert worker_manager.archive_retention_days() == 36500
    assert "ARCHIVE_RETENTION_DAYS" in caplog.text


def test_retention_days_at_cap_is_kept(monkeypatch, caplog):
    monkeypatch.setenv("ARCHIVE_RETENTION_DAYS", "36500")
    with caplog.at_level(logging.WARNING):
        assert worker_manager.archive_retention_days() == 36500
    assert "ARCHIVE_RETENTION_DAYS" not in caplog.text


# --- ה-maintenance_worker (mock לכל קריאת DB) ---


async def test_maintenance_worker_deletes_old_archive_each_round(monkeypatch, caplog):
    monkeypatch.setenv("ARCHIVE_RETENTION_DAYS", "45")
    deleted_with = []

    async def fake_delete(days):
        deleted_with.append(days)
        return 3

    async def zero(*_args):
        return 0

    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(worker_manager, "auto_archive_old_applications", zero)
    monkeypatch.setattr(worker_manager, "prune_inbound_messages", zero)
    monkeypatch.setattr(worker_manager, "auto_archive_stale_feed_jobs", lambda _days: _zero())
    monkeypatch.setattr(worker_manager, "delete_archived_older_than", fake_delete)
    monkeypatch.setattr(worker_manager.asyncio, "sleep", fake_sleep)

    with caplog.at_level(logging.INFO):
        with pytest.raises(asyncio.CancelledError):
            await worker_manager.maintenance_worker(interval_seconds=1)

    assert deleted_with == [45, 45]  # פעם בכל סבב, עם הערך מהסביבה
    assert "3 archived jobs older than 45 days deleted" in caplog.text


async def test_deletion_error_does_not_stop_the_rest_of_the_round(monkeypatch):
    """כישלון במחיקה (למשל ערך שה-DB דוחה) לא מדלג על ניקוי ההודעות ועל עדכון מצב ה-worker."""
    async def zero(*_args):
        return 0

    async def failing_delete(_days):
        raise RuntimeError("timestamp out of range")

    pruned = []

    async def fake_prune():
        pruned.append(1)
        return 0

    async def stop(_seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr(worker_manager, "auto_archive_old_applications", zero)
    monkeypatch.setattr(worker_manager, "auto_archive_stale_feed_jobs", lambda _days: _zero())
    monkeypatch.setattr(worker_manager, "delete_archived_older_than", failing_delete)
    monkeypatch.setattr(worker_manager, "prune_inbound_messages", fake_prune)
    monkeypatch.setattr(worker_manager, "prune_postings", zero)
    monkeypatch.setattr(worker_manager.asyncio, "sleep", stop)
    monkeypatch.setattr(worker_manager, "_state", {})

    with pytest.raises(asyncio.CancelledError):
        await worker_manager.maintenance_worker(interval_seconds=1)

    assert pruned == [1]
    state = worker_manager._state["maintenance_worker"]
    assert state["last_job_at"] is not None  # הסבב הושלם
    assert "timestamp out of range" in state["last_error"]  # והכישלון נרשם
