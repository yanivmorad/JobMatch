from typing import get_args

import httpx
import pytest

import server
from db.jobs_repository import (
    ApplicationStatus,
    add_new_job,
    fetch_next_job,
    finish_analysis,
    finish_scrape,
    get_all_jobs,
    get_job_by_url,
    mark_failed,
    retry_job,
    update_job_after_resolution,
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
    """מוחק את הארכיון (חוץ מהגשות, T58: test_application_events.py) ומחזיר כמה נמחקו."""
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


# --- T5: משרה ידנית עם קישור (F4), ומחיקה גם לפי source_url ---

MANUAL_URL = "https://jobs.example.com/manual/1"


async def _jobs_matching(url: str) -> list:
    return [j for j in await get_all_jobs() if url in (j["url"], j["source_url"])]


@pytest.mark.db
async def test_manual_job_url_is_saved_and_returned_in_results(db):
    """באג F4: הדשבורד שולח url ב-POST /jobs/text, ו-TextSubmission זרק אותו בשקט (url = manual://...)."""
    payload = {"text": "תיאור מלא", "title": "Backend", "url": MANUAL_URL + "?utm_source=wa"}
    async with _client() as client:
        r = await client.post("/api/jobs/text", json=payload)
        results = (await client.get("/api/results")).json()
    assert r.status_code == 200
    assert r.json()["url"] == MANUAL_URL  # מנורמל, כמו ב-/jobs/url (בלי utm)

    [job] = [j for j in results if j["source"] == "manual"]
    assert (job["url"], job["source_url"]) == (MANUAL_URL, MANUAL_URL)
    assert job["status"] == "WAITING_FOR_AI"
    assert job["id"] == r.json()["id"]
    # התיאור לא ברשימה (T13): הוא נטען בפרטי המשרה
    async with _client() as client:
        detail = (await client.get(f"/api/jobs/{job['id']}")).json()
    assert detail["full_description"] == "תיאור מלא"


@pytest.mark.db
@pytest.mark.parametrize("empty", [None, "", "   "])
async def test_manual_job_without_url_gets_a_unique_manual_url(db, empty):
    """url ריק (או null - מה שהדשבורד שולח כשאין קישור) = אין קישור, כמו קודם."""
    async with _client() as client:
        r = await client.post("/api/jobs/text", json={"text": "t", "url": empty})
    assert r.status_code == 200
    assert r.json()["url"].startswith("manual://")


@pytest.mark.db
async def test_manual_job_with_existing_url_returns_409(db):
    """כפילות: אותה תשובה כמו ב-/jobs/url לקישור בודד (409 עם url ותאריך), ולא שורה נוספת."""
    await add_new_job(MANUAL_URL)
    async with _client() as client:
        r = await client.post("/api/jobs/text", json={"text": "t", "url": MANUAL_URL})
        r_url = await client.post("/api/jobs/url", json={"urls": [MANUAL_URL]})
    assert r.status_code == r_url.status_code == 409
    assert r.json()["detail"] == r_url.json()["detail"]
    assert len(await _jobs_matching(MANUAL_URL)) == 1


@pytest.mark.db
async def test_second_manual_job_with_same_url_returns_409(db):
    async with _client() as client:
        r1 = await client.post("/api/jobs/text", json={"text": "a", "url": MANUAL_URL})
        r2 = await client.post("/api/jobs/text", json={"text": "b", "url": MANUAL_URL})
        # וגם קישור שנשלח אחר כך דרך /jobs/url מזהה את המשרה הידנית
        r3 = await client.post("/api/jobs/url", json={"urls": [MANUAL_URL]})
    assert r1.status_code == 200
    assert r2.status_code == r3.status_code == 409
    assert len(await _jobs_matching(MANUAL_URL)) == 1


@pytest.mark.db
async def test_manual_job_url_matching_a_resolved_source_url_returns_409(db):
    """הכפילות נבדקת גם מול source_url: קישור HireMeTech שכבר פוענח לאתר החברה."""
    short = "https://hiremetech.com/job/77"
    job_id = await add_new_job(short)
    await update_job_after_resolution(job_id, "https://careers.acme.com/jobs/77", "WAITING_FOR_SCRAPE")
    async with _client() as client:
        r = await client.post("/api/jobs/text", json={"text": "t", "url": short})
    assert r.status_code == 409
    assert r.json()["detail"]["url"] == short
    assert len(await get_all_jobs()) == 1


@pytest.mark.db
@pytest.mark.parametrize(
    "bad",
    [
        "not a url",
        "ftp://jobs.example.com/a",
        "javascript:alert(1)",
        "https://",
        "manual://abc",
        # ביקורת T5, סבב 1: פורט לא תקין עבר את האימות ונפל ב-normalize_job_url בתוך ה-route -> 500
        "https://jobs.example.com:99999/x",
        "https://jobs.example.com:abc/x",
    ],
)
async def test_manual_job_invalid_url_returns_422(db, bad):
    async with _client() as client:
        r = await client.post("/api/jobs/text", json={"text": "t", "url": bad})
    assert r.status_code == 422
    assert await get_all_jobs() == []


@pytest.mark.db
async def test_manual_job_url_from_www_is_saved_with_https(db):
    async with _client() as client:
        r = await client.post("/api/jobs/text", json={"text": "t", "url": "www.jobs.example.com/manual/2"})
    assert r.status_code == 200
    assert r.json()["url"] == "https://www.jobs.example.com/manual/2"


@pytest.mark.db
@pytest.mark.parametrize("failed", ["FAILED_ANALYSIS", "FAILED_SCRAPE"])
async def test_retry_manual_job_with_real_url_goes_to_ai(db, failed):
    """
    משרה ידנית עם קישור אמיתי (http) נשארת source='manual': retry מחזיר אותה ל-AI עם הטקסט שהודבק,
    ולא לסריקה של הקישור (שהייתה דורסת את התיאור).
    """
    async with _client() as client:
        added = await client.post("/api/jobs/text", json={"text": "pasted", "url": MANUAL_URL})
        await mark_failed(added.json()["id"], failed, "boom")
        r = await client.post("/api/jobs/retry", params={"url": MANUAL_URL})
    assert r.status_code == 200
    assert r.json()["status"] == "WAITING_FOR_AI"
    job = await get_job_by_url(MANUAL_URL)
    assert (job["status"], job["full_description"]) == ("WAITING_FOR_AI", "pasted")


@pytest.mark.db
async def test_manual_job_url_added_concurrently_returns_409(db, monkeypatch):
    """
    הכנסה מקבילה: בדיקת הכפילות לא מצאה כלום, ובינתיים משרה אחרת נכנסה עם אותו קישור
    (add_new_job מחזיר None על ON CONFLICT). התשובה 409 כמו בכפילות רגילה, ולא 500.
    """
    import routes.jobs_routes as jobs_routes

    async def _add_lost_race(url, **kwargs):
        await add_new_job(url)  # "הבקשה המקבילה" נכנסה ראשונה
        return await add_new_job(url, **kwargs)  # ההכנסה שלנו: ON CONFLICT -> None

    monkeypatch.setattr(jobs_routes, "add_new_job", _add_lost_race)
    async with _client() as client:
        r = await client.post("/api/jobs/text", json={"text": "t", "url": MANUAL_URL})
    assert r.status_code == 409
    assert r.json()["detail"]["url"] == MANUAL_URL
    assert len(await _jobs_matching(MANUAL_URL)) == 1


@pytest.mark.db
async def test_delete_by_source_url_removes_resolved_job(db):
    """
    ממצא מהביקורת של T22: המחיקה הייתה לפי url בלבד, והכפילות לפי url או source_url. קישור שכבר
    פוענח (מקוצר / HireMeTech) קיבל 404 במחיקה, ו"סריקה מחדש" שלו לא עשתה כלום.
    """
    short = "https://hiremetech.com/job/42"
    job_id = await add_new_job(short)
    await update_job_after_resolution(job_id, "https://careers.acme.com/jobs/42", "WAITING_FOR_SCRAPE")
    async with _client() as client:
        r = await client.delete("/api/jobs", params={"url": short})
        assert r.status_code == 200
        assert r.json()["deleted"] == 1
        assert await get_all_jobs() == []
        # סריקה מחדש (rescanJob בדשבורד) = מחיקה ואז הוספה: עכשיו הקישור באמת נכנס שוב לתור
        added = await client.post("/api/jobs/url", json={"urls": [short]})
    assert added.status_code == 200
    assert added.json()["added"] == 1


@pytest.mark.db
async def test_delete_by_url_still_deletes_resolved_job_by_its_current_url(db):
    short = "https://hiremetech.com/job/43"
    resolved = "https://careers.acme.com/jobs/43"
    job_id = await add_new_job(short)
    await update_job_after_resolution(job_id, resolved, "WAITING_FOR_SCRAPE")
    async with _client() as client:
        r = await client.delete("/api/jobs", params={"url": resolved})
    assert r.status_code == 200
    assert await get_all_jobs() == []


@pytest.mark.db
async def test_delete_removes_every_row_that_came_from_the_link(db, raw_conn):
    """
    קישור אחד שתואם ליותר משורה אחת: שורה שה-url שלה הוא הקישור, ושורה אחרת שהגיעה ממנו ופוענחה.
    הצינור לא יוצר מצב כזה (בדיקת הכפילות ב-intake וב-resolver), אבל נתונים ישנים יכולים.
    כולן נמחקות: אחרי המחיקה הקישור לא תואם לשום משרה (find_existing_job), ולכן הוספה חוזרת שלו
    לא נחסמת ככפולה. משרה שאין לה קשר לקישור לא נמחקת.
    """
    link = "https://jobs.example.com/shared"
    other = "https://careers.acme.com/other"
    await add_new_job(link)
    await add_new_job(other)
    await raw_conn.execute("UPDATE jobs SET source_url = $1 WHERE url = $2", link, other)
    await add_new_job("https://jobs.example.com/unrelated")
    async with _client() as client:
        r = await client.delete("/api/jobs", params={"url": link})
    assert r.status_code == 200
    assert r.json()["deleted"] == 2
    assert [j["url"] for j in await get_all_jobs()] == ["https://jobs.example.com/unrelated"]


# --- T13: /results קל (F14). התיאור והניתוח המלא נטענים לפי id ב-GET /jobs/{id} ---

# השדות הכבדים שלא נשלחים ברשימה: התיאור המלא, ה-JSON הגולמי של הניתוח (כפול: השדות שלו כבר שטוחים),
# והטקסטים הארוכים של ה-AI. הרשימה צריכה רק את מה שמוצג בשורה (ציון, המלצה, חוסמים, error_log...).
HEAVY_FIELDS = {"full_description", "analysis_result", "formatted_message", "job_summary_hebrew"}

LONG_DESCRIPTION = "Senior Backend Engineer. Python, PostgreSQL, Kubernetes, AWS. " * 200
ANALYSIS = {
    "company": "Acme",
    "job_title": "Backend",
    "suitability_score": 82,
    "acceptance_probability": 60,
    "job_summary_hebrew": "סיכום ארוך של המשרה. " * 30,
    "showstoppers": ["דורש 5 שנות ניסיון"],
    "gap_analysis": ["Kubernetes"],
    "recommendation": "להגיש",
    "formatted_message": "הסבר מפורט של ה-AI. " * 40,
}


async def _completed_job(url: str) -> int:
    job_id = await add_new_job(url)
    await finish_scrape(job_id, LONG_DESCRIPTION)
    await fetch_next_job("WAITING_FOR_AI", "ANALYZING")
    await finish_analysis(job_id, dict(ANALYSIS))
    return job_id


@pytest.mark.db
async def test_results_list_omits_heavy_fields(db):
    """באג F14: /results החזיר לכל משרה את התיאור המלא, את ה-JSON של הניתוח ואת הטקסטים של ה-AI."""
    job_id = await _completed_job("https://jobs.example.com/heavy")
    async with _client() as client:
        r = await client.get("/api/results")
    assert r.status_code == 200
    [job] = r.json()
    assert job["id"] == job_id
    assert HEAVY_FIELDS.isdisjoint(job), sorted(HEAVY_FIELDS & set(job))
    # מה שהשורה ברשימה צריכה נשאר
    assert job["status"] == "COMPLETED"
    assert (job["company"], job["job_title"]) == ("Acme", "Backend")
    assert job["suitability_score"] == 82
    assert job["acceptance_probability"] == 60
    assert job["recommendation"] == "להגיש"
    assert job["showstoppers"] == ["דורש 5 שנות ניסיון"]
    assert job["gap_analysis"] == ["Kubernetes"]


@pytest.mark.db
async def test_results_list_keeps_every_light_column(db, raw_conn):
    """
    הרשימה בוחרת עמודות במפורש (בלי full_description). עמודה חדשה שתתווסף לטבלה צריכה להופיע
    ברשימה (ה-skill schema-change), והבדיקה נכשלת אם היא נשכחה.
    """
    await add_new_job("https://jobs.example.com/light")
    columns = {
        r["column_name"]
        for r in await raw_conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'jobs'"
        )
    }
    async with _client() as client:
        [job] = (await client.get("/api/results")).json()
    assert columns - HEAVY_FIELDS <= set(job), sorted(columns - HEAVY_FIELDS - set(job))


@pytest.mark.db
async def test_get_job_by_id_returns_full_details(db):
    """פרטי המשרה (מסך הפרטים): התיאור המלא והניתוח המלא, כולל מה שהוסר מהרשימה."""
    job_id = await _completed_job("https://jobs.example.com/details")
    async with _client() as client:
        r = await client.get(f"/api/jobs/{job_id}")
    assert r.status_code == 200
    job = r.json()
    assert job["id"] == job_id
    assert job["full_description"] == LONG_DESCRIPTION
    assert job["formatted_message"] == ANALYSIS["formatted_message"]
    assert job["job_summary_hebrew"] == ANALYSIS["job_summary_hebrew"]
    assert job["gap_analysis"] == ["Kubernetes"]
    assert job["suitability_score"] == 82
    assert (job["company"], job["url"]) == ("Acme", "https://jobs.example.com/details")


@pytest.mark.db
async def test_get_job_by_id_missing_returns_404(db):
    async with _client() as client:
        r = await client.get("/api/jobs/999999")
    assert r.status_code == 404
    assert r.json()["detail"] == "Job not found"


INT32_MAX = 2**31 - 1
OUT_OF_RANGE_IDS = [0, INT32_MAX + 1, 10**20]


@pytest.mark.db
@pytest.mark.parametrize("bad_id", OUT_OF_RANGE_IDS)
async def test_get_job_with_id_out_of_range_returns_422(db, bad_id):
    """ממצא מהביקורת של T4: id גדול מ-int32 הגיע ל-asyncpg (DataError) -> 500. עכשיו 422 לפני השאילתה."""
    async with _client() as client:
        r = await client.get(f"/api/jobs/{bad_id}")
    assert r.status_code == 422


@pytest.mark.db
@pytest.mark.parametrize("bad_id", OUT_OF_RANGE_IDS)
async def test_manual_content_with_id_out_of_range_returns_422(db, bad_id):
    async with _client() as client:
        r = await client.post(f"/api/jobs/{bad_id}/manual-content", json={"content": "x"})
    assert r.status_code == 422


@pytest.mark.db
async def test_job_id_at_the_int32_limit_is_404_not_500(db):
    """הגבול עצמו תקין: id = 2^31-1 עובר את האימות ומגיע ל-DB, שלא מוצא משרה."""
    async with _client() as client:
        r = await client.get(f"/api/jobs/{INT32_MAX}")
        r2 = await client.post(f"/api/jobs/{INT32_MAX}/manual-content", json={"content": "x"})
    assert (r.status_code, r2.status_code) == (404, 404)


# --- קישור שאי אפשר לנרמל (פורט מחוץ לטווח, "http://[") ב-/jobs/url: 422 ולא 500 ---

UNPARSABLE_URLS = ["http://a.com:99999/x", "http://a.com:abc/x", "http://[/x"]


@pytest.mark.db
@pytest.mark.parametrize("bad_url", UNPARSABLE_URLS)
async def test_add_url_that_cannot_be_normalized_returns_422(db, bad_url):
    """
    באג: normalize_job_url זורק ValueError על parts.port / IPv6 לא תקין, ול-JobSubmission לא היה
    validator (בניגוד ל-TextSubmission אחרי T5) -> 500. לא נוספת אף משרה מהבקשה.
    """
    async with _client() as client:
        single = await client.post("/api/jobs/url", json={"urls": [bad_url]})
        mixed = await client.post(
            "/api/jobs/url", json={"urls": ["https://jobs.example.com/ok", bad_url]}
        )
    assert (single.status_code, mixed.status_code) == (422, 422)
    assert await get_all_jobs() == []
