"""
בדיקות ישירות לפונקציות ה-repository שה-API קורא להן (T4, F9).
פונקציה שמעדכנת משרה לפי url/id מחזירה אם נמצאה שורה, וה-route מתרגם False/None ל-404.
"""
import json

import pytest

from db.jobs_repository import (
    ApplicationStatus,
    add_new_job,
    clear_archived_jobs,
    delete_job_by_url,
    finish_analysis,
    get_job_by_id,
    get_job_by_url,
    manual_update_job_content,
    mark_failed,
    requeue_job,
    retry_job,
    update_application_status,
    update_manual_job,
    update_user_action,
)

pytestmark = pytest.mark.db

URL = "https://jobs.example.com/repo"
MISSING_URL = "https://jobs.example.com/missing"


async def _job(url: str = URL) -> dict:
    await add_new_job(url)
    return await get_job_by_url(url)


# --- get_job_by_id ---


async def test_get_job_by_id_flattens_analysis(db, raw_conn):
    job = await _job()
    analysis = {"suitability_score": 87, "summary": "good fit", "status": "ignored-by-flatten"}
    await raw_conn.execute(
        "UPDATE jobs SET analysis_result = $2, status = 'COMPLETED' WHERE id = $1",
        job["id"],
        json.dumps(analysis),
    )

    got = await get_job_by_id(job["id"])
    assert got["url"] == URL
    assert got["suitability_score"] == 87
    assert got["summary"] == "good fit"
    # שדה מוגן: ה-DB קובע, לא ה-JSON של הניתוח
    assert got["status"] == "COMPLETED"


async def test_get_job_by_id_missing_returns_none(db):
    assert await get_job_by_id(999999) is None


# --- finish_analysis: תוצאה ישנה לא דורסת שינוי שקרה באמצע הניתוח (T51) ---

RESULT = {"company": "Old Co", "job_title": "Old Title", "suitability_score": 95}


async def test_finish_analysis_completes_a_job_in_analysis(db):
    job = await _job()
    await requeue_job(job["id"], "ANALYZING")
    assert await finish_analysis(job["id"], RESULT) is True
    got = await get_job_by_id(job["id"])
    assert got["status"] == "COMPLETED" and got["suitability_score"] == 95 and got["analyzed_at"]


async def test_finish_analysis_does_not_override_manual_edit(db):
    """באג: המשתמש ערך את התיאור בזמן הניתוח, והציון של התיאור הישן סימן את המשרה COMPLETED."""
    job = await _job()
    await requeue_job(job["id"], "ANALYZING")
    await update_manual_job(URL, "Acme", "QA", "תיאור חדש")
    assert await finish_analysis(job["id"], RESULT) is False
    got = await get_job_by_url(URL)
    assert got["status"] == "WAITING_FOR_AI" and got["full_description"] == "תיאור חדש"
    assert got["analysis_result"] is None and got["analyzed_at"] is None


@pytest.mark.parametrize("status", ["WAITING_FOR_SCRAPE", "WAITING_FOR_AI", "COMPLETED", "FAILED_ANALYSIS"])
async def test_finish_analysis_ignores_a_job_that_left_analysis(db, status):
    job = await _job()
    await requeue_job(job["id"], status)
    assert await finish_analysis(job["id"], RESULT) is False
    got = await get_job_by_url(URL)
    assert got["status"] == status and got["analysis_result"] is None and got["company"] != "Old Co"


async def test_finish_analysis_of_a_deleted_job_returns_false(db):
    assert await finish_analysis(999999, RESULT) is False


# --- update_manual_job ---


async def test_update_manual_job_sets_fields_and_requeues_for_ai(db):
    job = await _job()
    await mark_failed(job["id"], "FAILED_SCRAPE", "boom")

    assert await update_manual_job(URL, "Acme", "Dev", "desc") is True
    row = await get_job_by_url(URL)
    assert row["status"] == "WAITING_FOR_AI"
    assert row["source"] == "manual"
    assert (row["company"], row["job_title"], row["full_description"]) == ("Acme", "Dev", "desc")
    assert row["error_log"] is None
    assert row["is_archived"] is False


async def test_update_manual_job_missing_returns_false(db):
    assert await update_manual_job(MISSING_URL, "Acme", "Dev", "desc") is False


# --- manual_update_job_content ---


async def test_manual_update_job_content_moves_to_ai(db):
    job = await _job()
    await mark_failed(job["id"], "FAILED_SCRAPE", "boom")

    assert await manual_update_job_content(job["id"], "pasted text") is True
    row = await get_job_by_url(URL)
    assert row["status"] == "WAITING_FOR_AI"
    assert row["full_description"] == "pasted text"
    assert row["error_log"] is None


async def test_manual_update_job_content_missing_returns_false(db):
    assert await manual_update_job_content(999999, "x") is False


# --- clear_archived_jobs ---


async def test_clear_archived_jobs_deletes_only_archived_and_counts(db, raw_conn):
    for url in ("https://jobs.example.com/a1", "https://jobs.example.com/a2"):
        await add_new_job(url)
    await add_new_job(URL)
    await raw_conn.execute("UPDATE jobs SET is_archived = TRUE WHERE url <> $1", URL)

    assert await clear_archived_jobs() == 2
    assert await get_job_by_url(URL) is not None
    assert await clear_archived_jobs() == 0


# --- requeue_job ---


async def test_requeue_job_does_not_count_an_attempt(db, raw_conn):
    job = await _job()
    await raw_conn.execute(
        "UPDATE jobs SET status = 'ANALYZING', retry_count = 1, error_log = 'old',"
        " not_before = NOW() + interval '1 hour' WHERE id = $1",
        job["id"],
    )

    await requeue_job(job["id"], "WAITING_FOR_AI")
    row = await get_job_by_url(URL)
    assert row["status"] == "WAITING_FOR_AI"
    assert row["retry_count"] == 1  # לא נספר כניסיון
    assert row["not_before"] is None
    assert row["error_log"] == "old"  # בלי note: ההערה הקודמת נשארת

    await requeue_job(job["id"], "WAITING_FOR_AI", note="quota")
    assert (await get_job_by_url(URL))["error_log"] == "quota"


# --- סימן "לא נמצא" בשאר הפונקציות שה-API קורא להן ---


async def test_update_user_action_reports_whether_found(db):
    await _job()
    assert await update_user_action(URL, "ignored") is True
    assert (await get_job_by_url(URL))["application_status"] == "not_relevant"
    assert await update_user_action(MISSING_URL, "ignored") is False


async def test_update_application_status_reports_whether_found(db):
    await _job()
    assert await update_application_status(URL, ApplicationStatus.REJECTED) is True
    assert (await get_job_by_url(URL))["is_archived"] is True
    assert await update_application_status(MISSING_URL, ApplicationStatus.REJECTED) is False


async def test_delete_job_by_url_reports_whether_found(db):
    """מחזיר כמה נמחקו (T5: int במקום bool, כי קישור יכול להתאים גם לפי source_url)."""
    await _job()
    assert await delete_job_by_url(URL) == 1
    assert await get_job_by_url(URL) is None
    assert await delete_job_by_url(URL) == 0


async def test_retry_job_missing_returns_none(db):
    assert await retry_job(MISSING_URL) is None
