"""
T58: זיכרון ההגשות. כל שינוי של application_status נשמר ב-application_events (מכל מסלול, פעם אחת, באותה
טרנזקציה עם ה-UPDATE), והגשה לא נמחקת בניקוי הארכיון ("נקה היסטוריה" מנקה את השולחן, לא את מה שהוגש).
"""
import asyncio
import json

import httpx
import pytest

import server
from db import jobs_repository as repo
from db import postgres
from db.jobs_repository import ApplicationStatus as S
from db.postgres import APPLIED_STATUSES

pytestmark = pytest.mark.db

URL = "https://jobs.example.com/t58"


async def _job(url: str = URL) -> int:
    return await repo.add_new_job(url)


async def _set_score(raw_conn, job_id: int, analysis) -> None:
    await raw_conn.execute("UPDATE jobs SET analysis_result = $2::jsonb WHERE id = $1", job_id, json.dumps(analysis))


async def _events(raw_conn, job_id: int) -> list:
    """(from, to, score, source) לפי הסדר."""
    rows = await raw_conn.fetch(
        "SELECT from_status, to_status, score, source FROM application_events WHERE job_id = $1 ORDER BY id", job_id
    )
    return [tuple(r) for r in rows]


async def _archived(raw_conn, name: str, application_status, days_ago: int = 200) -> str:
    """משרה בארכיון עם updated_at בעבר (ב-INSERT הטריגרים לא רצים)."""
    url = f"https://jobs.example.com/{name}"
    await raw_conn.execute(
        """
        INSERT INTO jobs (url, source_url, is_archived, application_status, created_at, updated_at)
        VALUES ($1, $1, TRUE, $2, NOW() - make_interval(days => $3), NOW() - make_interval(days => $3))
        """,
        url, application_status, days_ago,
    )
    return url


async def _urls(raw_conn) -> set:
    return {r["url"] for r in await raw_conn.fetch("SELECT url FROM jobs")}


# --- הגשה לא נמחקת בניקוי הארכיון ---


@pytest.mark.parametrize(
    "clear", [repo.clear_archived_jobs, lambda: repo.delete_archived_older_than(90)], ids=["clear", "retention"]
)
async def test_archive_cleanup_never_deletes_an_application(db, raw_conn, clear):
    """באג: דחייה / ללא מענה עוברות לארכיון, ו"נקה היסטוריה" (או 90 יום) מחק אותן ואת הזיכרון של ההגשה."""
    kept = {await _archived(raw_conn, f"kept-{s}", s) for s in APPLIED_STATUSES}
    for name, status in (("pending", "pending"), ("not-relevant", "not_relevant"), ("null", None)):
        await _archived(raw_conn, name, status)

    assert await clear() == 3  # NULL נחשב pending ונמחק כרגיל
    assert await _urls(raw_conn) == kept
    assert await clear() == 0


async def test_rejected_job_survives_clear_history_over_http(db, raw_conn):
    await _job()
    await repo.update_user_action(URL, "applied")
    await repo.update_application_status(URL, S.REJECTED)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test") as client:
        r = await client.delete("/api/history")
        assert r.status_code == 200 and r.json()["deleted"] == 0
        assert await _urls(raw_conn) == {URL}
        # מחיקה מפורשת של משרה אחת נשארת כמו שהיא
        assert (await client.delete("/api/jobs", params={"url": URL})).json()["deleted"] == 1
    assert await raw_conn.fetchval("SELECT COUNT(*) FROM application_events") == 0  # ON DELETE CASCADE


# --- אירוע לכל שינוי ---


async def test_transitions_are_not_overwritten(db, raw_conn):
    """באג: application_status נדרס, ואחרי דחייה לא היה אפשר לדעת שהמשרה הגיעה לראיון."""
    job_id = await _job()
    await repo.update_user_action(URL, "applied")
    await repo.update_application_status(URL, S.INTERVIEW)
    await repo.update_application_status(URL, S.REJECTED)
    assert await _events(raw_conn, job_id) == [
        ("pending", "applied", None, "user"),
        ("applied", "interview", None, "user"),
        ("interview", "rejected", None, "user"),
    ]
