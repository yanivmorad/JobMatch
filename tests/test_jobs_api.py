from typing import get_args

import httpx
import pytest

import server
from db.jobs_repository import (
    ApplicationStatus,
    add_new_job,
    get_all_jobs,
    get_job_by_url,
    mark_failed,
    retry_job,
)
from models.job_models import ActionRequest, ApplicationStatusUpdateRequest


@pytest.fixture(autouse=True)
def _open_api(monkeypatch):
    """
    API_TOKEN מהסביבה היה גורם לכל /api/* לענות 401. conftest כבר מוחק אותו (_hermetic_env, ו-.env לא נטען),
    וזה נשאר כאן כדי שהקובץ לא יהיה תלוי בזה.
    """
    monkeypatch.delenv("API_TOKEN", raising=False)


def _client():
    # ASGITransport לא מריץ lifespan, כך שה-workers לא עולים בבדיקות
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server.app), base_url="http://test"
    )


@pytest.mark.db
async def test_manual_jobs_with_same_title_are_not_dropped(db):
    """באג: URL מזויף מהשם בלבד -> משרה ידנית שנייה עם אותו שם נבלעה בשקט."""
    payload = {"text": "תיאור משרה", "title": "משרה ידנית"}
    async with _client() as client:
        r1 = await client.post("/api/jobs/text", json=payload)
        r2 = await client.post("/api/jobs/text", json=payload)

    assert r1.status_code == r2.status_code == 200
    url1, url2 = r1.json()["url"], r2.json()["url"]
    assert url1 != url2
    assert url1.startswith("manual://")

    manual = [j for j in await get_all_jobs() if j["source"] == "manual"]
    assert len(manual) == 2
    assert all(j["status"] == "WAITING_FOR_AI" for j in manual)


@pytest.mark.db
async def test_invalid_application_status_returns_422(db):
    """
    באג: הוחזר tuple, ו-FastAPI ענה 200 עם רשימה. אחר כך 400 ידני; עכשיו השדה הוא Literal
    והאימות של FastAPI עונה 422 לפני שה-route רץ (כמו לכל שדה לא תקין אחר).
    """
    async with _client() as client:
        r = await client.post(
            "/api/jobs/application-status", json={"url": "x", "status": "bogus"}
        )
    assert r.status_code == 422


# --- retry לפי שלב הכישלון ---


@pytest.mark.db
async def test_retry_manual_job_goes_to_ai(db):
    """באג: retry שלח הכל לסריקה, כולל משרה ידנית עם URL שאי אפשר לסרוק."""
    await add_new_job("manual://1", source="manual", manual_text="t")
    job = await get_job_by_url("manual://1")
    await mark_failed(job["id"], "FAILED_ANALYSIS", "boom")

    await retry_job("manual://1")
    assert (await get_job_by_url("manual://1"))["status"] == "WAITING_FOR_AI"


@pytest.mark.db
async def test_retry_failed_resolve_goes_back_to_resolver(db):
    url = "https://hiremetech.com/job/1"
    await add_new_job(url)
    job = await get_job_by_url(url)
    await mark_failed(job["id"], "FAILED_RESOLVE", "boom")

    await retry_job(url)
    row = await get_job_by_url(url)
    assert row["status"] == "PENDING_RESOLVE"
    assert row["error_log"] is None


@pytest.mark.db
async def test_retry_failed_analysis_with_description_goes_to_ai(db, raw_conn):
    url = "https://jobs.example.com/a"
    await add_new_job(url)
    await raw_conn.execute(
        "UPDATE jobs SET full_description = 'desc', status = 'FAILED_ANALYSIS' WHERE url = $1",
        url,
    )

    await retry_job(url)
    assert (await get_job_by_url(url))["status"] == "WAITING_FOR_AI"


@pytest.mark.db
async def test_retry_failed_scrape_goes_to_scrape(db):
    url = "https://jobs.example.com/b"
    await add_new_job(url)
    job = await get_job_by_url(url)
    await mark_failed(job["id"], "FAILED_SCRAPE", "boom")

    await retry_job(url)
    assert (await get_job_by_url(url))["status"] == "WAITING_FOR_SCRAPE"


# --- 404 על משרה שלא קיימת, 422 על ערך לא מוכר (T4: F2, F3, F9) ---
# כל הבדיקות כאן עם fixture db: לפני התיקון ה-route רץ עד ה-repository, ובלי db ה-pool
# היה מתחבר ל-DATABASE_URL מה-.env (ה-DB האמיתי).

MISSING_URL = "https://jobs.example.com/missing"


async def _add(url: str, **fields) -> dict:
    """משרה חדשה בתור, ועדכון ישיר של עמודות לבדיקה (למשל is_archived)."""
    await add_new_job(url)
    if fields:
        from db.postgres import get_pool

        pool = await get_pool()
        sets = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(fields))
        await pool.execute(f"UPDATE jobs SET {sets} WHERE url = $1", url, *fields.values())
    return await get_job_by_url(url)


# DELETE /jobs


@pytest.mark.db
async def test_delete_job_removes_it(db):
    url = "https://jobs.example.com/del"
    await _add(url)
    async with _client() as client:
        r = await client.delete("/api/jobs", params={"url": url})
    assert r.status_code == 200
    assert await get_job_by_url(url) is None


@pytest.mark.db
async def test_delete_missing_job_returns_404(db):
    """באג F2: מחיקה של משרה שלא קיימת ענתה 200."""
    async with _client() as client:
        r = await client.delete("/api/jobs", params={"url": MISSING_URL})
    assert r.status_code == 404


# POST /jobs/action


@pytest.mark.db
async def test_action_applied_updates_job(db):
    url = "https://jobs.example.com/act"
    await _add(url)
    async with _client() as client:
        r = await client.post("/api/jobs/action", json={"url": url, "action": "applied"})
    assert r.status_code == 200
    job = await get_job_by_url(url)
    assert job["user_action"] == "applied"
    assert job["application_status"] == "applied"
    assert job["is_archived"] is True


@pytest.mark.db
async def test_action_none_restores_job(db):
    """'none' הוא הערך שהדשבורד שולח בפועל (החזרה מהארכיון ללוח)."""
    url = "https://jobs.example.com/restore"
    await _add(url, is_archived=True, user_action="ignored", application_status="not_relevant")
    async with _client() as client:
        r = await client.post("/api/jobs/action", json={"url": url, "action": "none"})
    assert r.status_code == 200
    job = await get_job_by_url(url)
    assert job["is_archived"] is False
    assert job["application_status"] == "pending"


@pytest.mark.db
async def test_action_on_missing_job_returns_404(db):
    """באג F2."""
    async with _client() as client:
        r = await client.post("/api/jobs/action", json={"url": MISSING_URL, "action": "applied"})
    assert r.status_code == 404


@pytest.mark.db
async def test_unknown_action_returns_422_and_does_not_archive(db):
    """באג F3: action היה מחרוזת חופשית, וכל ערך שאינו 'none' (גם שגיאת כתיב) העביר לארכיון."""
    url = "https://jobs.example.com/typo"
    await _add(url)
    async with _client() as client:
        r = await client.post("/api/jobs/action", json={"url": url, "action": "aplied"})
    assert r.status_code == 422
    assert (await get_job_by_url(url))["is_archived"] is False


def test_action_literal_covers_every_value_the_repository_handles():
    """הערכים ש-update_user_action מכיר; ערך חדש מוסיפים בשני המקומות."""
    assert set(get_args(ActionRequest.model_fields["action"].annotation)) == {
        "applied",
        "ignored",
        "archive",
        "none",
    }


def test_application_status_literal_matches_enum():
    """ה-Literal במודל וה-Enum ב-repository חייבים להישאר זהים."""
    assert set(get_args(ApplicationStatusUpdateRequest.model_fields["status"].annotation)) == {
        s.value for s in ApplicationStatus
    }


# POST /jobs/application-status


@pytest.mark.db
async def test_application_status_updates_job(db):
    url = "https://jobs.example.com/status"
    await _add(url)
    async with _client() as client:
        r = await client.post(
            "/api/jobs/application-status", json={"url": url, "status": "interview"}
        )
    assert r.status_code == 200
    job = await get_job_by_url(url)
    assert job["application_status"] == "interview"
    assert job["applied_at"] is not None


@pytest.mark.db
async def test_application_status_on_missing_job_returns_404(db):
    """באג F2."""
    async with _client() as client:
        r = await client.post(
            "/api/jobs/application-status", json={"url": MISSING_URL, "status": "applied"}
        )
    assert r.status_code == 404


# DELETE /history


@pytest.mark.db
async def test_clear_history_deletes_only_archived(db):
    """מוחק את כל הארכיון (החלטה 2026-11-25) ומחזיר כמה נמחקו."""
    await _add("https://jobs.example.com/arch1", is_archived=True)
    await _add("https://jobs.example.com/arch2", is_archived=True)
    await _add("https://jobs.example.com/live")
    async with _client() as client:
        r = await client.delete("/api/history")
    assert r.status_code == 200
    assert r.json()["deleted"] == 2
    assert [j["url"] for j in await get_all_jobs()] == ["https://jobs.example.com/live"]


@pytest.mark.db
async def test_clear_empty_history_is_200(db):
    """ארכיון ריק אינו שגיאה: 200 עם 0."""
    async with _client() as client:
        r = await client.delete("/api/history")
    assert r.status_code == 200
    assert r.json()["deleted"] == 0


# POST /jobs/manual-update


@pytest.mark.db
async def test_manual_update_requeues_for_ai(db):
    url = "https://jobs.example.com/manual"
    job = await _add(url)
    await mark_failed(job["id"], "FAILED_SCRAPE", "boom")
    payload = {"url": url, "company": "Acme", "title": "Dev", "description": "full text"}
    async with _client() as client:
        r = await client.post("/api/jobs/manual-update", json=payload)
    assert r.status_code == 200
    job = await get_job_by_url(url)
    assert job["status"] == "WAITING_FOR_AI"
    assert (job["company"], job["job_title"], job["full_description"]) == (
        "Acme",
        "Dev",
        "full text",
    )


@pytest.mark.db
async def test_manual_update_on_missing_job_returns_404(db):
    """באג F2."""
    payload = {"url": MISSING_URL, "company": "Acme", "title": "Dev", "description": "x"}
    async with _client() as client:
        r = await client.post("/api/jobs/manual-update", json=payload)
    assert r.status_code == 404


# POST /jobs/{id}/manual-content


@pytest.mark.db
async def test_manual_content_moves_job_to_ai(db):
    url = "https://jobs.example.com/content"
    job = await _add(url)
    await mark_failed(job["id"], "FAILED_SCRAPE", "boom")
    async with _client() as client:
        r = await client.post(f"/api/jobs/{job['id']}/manual-content", json={"content": "pasted"})
    assert r.status_code == 200
    job = await get_job_by_url(url)
    assert job["status"] == "WAITING_FOR_AI"
    assert job["full_description"] == "pasted"
    assert job["error_log"] is None


@pytest.mark.db
async def test_manual_content_on_missing_job_returns_404(db):
    """באג F2."""
    async with _client() as client:
        r = await client.post("/api/jobs/999999/manual-content", json={"content": "x"})
    assert r.status_code == 404


@pytest.mark.db
async def test_manual_content_without_content_returns_422(db):
    async with _client() as client:
        r = await client.post("/api/jobs/1/manual-content", json={})
    assert r.status_code == 422


# POST /jobs/retry


@pytest.mark.db
async def test_retry_endpoint_returns_new_status(db):
    url = "https://jobs.example.com/retry"
    job = await _add(url)
    await mark_failed(job["id"], "FAILED_SCRAPE", "boom")
    async with _client() as client:
        r = await client.post("/api/jobs/retry", params={"url": url})
    assert r.status_code == 200
    assert r.json()["status"] == "WAITING_FOR_SCRAPE"
    assert (await get_job_by_url(url))["status"] == "WAITING_FOR_SCRAPE"


@pytest.mark.db
async def test_retry_missing_job_returns_404(db):
    """באג F2: ענה 200 עם status: null."""
    async with _client() as client:
        r = await client.post("/api/jobs/retry", params={"url": MISSING_URL})
    assert r.status_code == 404
