"""
T37: טוקנים מוגבלים לסוכן חיצוני (Manus) ונתיבי /agent/v1.
הסוכן רואה רק את ההגשות (בלי תיאור, ניתוח, קורות חיים או פרופיל) ומעדכן רק את סטטוס ההגשה.
הטוקן הראשי (API_TOKEN) לא מתקבל ב-/agent/v1, וטוקן סוכן לא מתקבל ב-/api.
"""
import hashlib
from typing import get_args

import httpx
import pytest

import server
from db import postgres
from db.jobs_repository import add_new_job, get_job_by_url, update_application_status, ApplicationStatus
from models.job_models import AgentApplicationStatusValue

pytestmark = pytest.mark.db

MAIN_TOKEN = "main-token-for-tests-only"


@pytest.fixture(autouse=True)
def _open_api(monkeypatch):
    """ברירת מחדל: API_TOKEN לא מוגדר (פיתוח מקומי). בדיקה שצריכה אותו מגדירה בעצמה."""
    monkeypatch.delenv("API_TOKEN", raising=False)


def _client():
    # ASGITransport לא מריץ lifespan, כך שה-workers לא עולים בבדיקות
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test")


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def _create_token(client, name="Manus", headers=None):
    r = await client.post("/api/agent-tokens", json={"name": name}, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


async def _applied_job(url, status=ApplicationStatus.APPLIED):
    await add_new_job(url, source="test")
    await update_application_status(url, status)
    return (await get_job_by_url(url))["id"]


# --- ניהול הטוקנים (/api/agent-tokens) ---


async def test_create_returns_token_once_and_list_hides_it(db):
    async with _client() as client:
        created = await _create_token(client)
        listed = (await client.get("/api/agent-tokens")).json()

    token = created["token"]
    assert token.startswith("jmag_") and len(token) > 40
    assert created["token_prefix"] == token[:8]
    assert {"id", "name", "created_at"} <= created.keys()

    assert len(listed) == 1
    item = listed[0]
    assert item["id"] == created["id"] and item["name"] == "Manus"
    assert item["token_prefix"] == token[:8]
    assert "token" not in item and "token_hash" not in item
    assert token not in str(listed)


async def test_token_is_stored_only_as_sha256(db):
    async with _client() as client:
        token = (await _create_token(client))["token"]

    pool = await postgres.get_pool()
    row = await pool.fetchrow("SELECT * FROM agent_tokens")
    assert row["token_hash"] == hashlib.sha256(token.encode()).hexdigest()
    assert token not in [str(v) for v in dict(row).values()]


async def test_create_requires_name(db):
    async with _client() as client:
        assert (await client.post("/api/agent-tokens", json={})).status_code == 422
        assert (await client.post("/api/agent-tokens", json={"name": ""})).status_code == 422


async def test_revoke_missing_token_returns_404(db):
    async with _client() as client:
        assert (await client.delete("/api/agent-tokens/999")).status_code == 404


async def test_token_management_requires_main_token(db, monkeypatch):
    monkeypatch.setenv("API_TOKEN", MAIN_TOKEN)
    async with _client() as client:
        assert (await client.get("/api/agent-tokens")).status_code == 401
        assert (await client.get("/api/agent-tokens", headers=_bearer(MAIN_TOKEN))).status_code == 200


# --- אימות ב-/agent/v1 ---


async def test_agent_routes_reject_missing_wrong_and_revoked_tokens(db):
    async with _client() as client:
        created = await _create_token(client)
        assert (await client.get("/agent/v1/applications")).status_code == 401
        assert (await client.get("/agent/v1/applications", headers=_bearer("jmag_wrong"))).status_code == 401

        token = created["token"]
        assert (await client.get("/agent/v1/applications", headers=_bearer(token))).status_code == 200
        assert (await client.get("/agent/v1/applications", headers={"X-API-Key": token})).status_code == 200

        assert (await client.delete(f"/api/agent-tokens/{created['id']}")).status_code == 200
        assert (await client.get("/agent/v1/applications", headers=_bearer(token))).status_code == 401
        listed = (await client.get("/api/agent-tokens")).json()
    assert listed[0]["revoked_at"]


async def test_agent_token_required_even_when_api_token_unset(db):
    """בלי API_TOKEN כל /api פתוח (פיתוח מקומי), אבל /agent/v1 לעולם לא פתוח."""
    async with _client() as client:
        for path in ("/agent/v1/applications", "/agent/v1/application-statuses"):
            assert (await client.get(path)).status_code == 401
        r = await client.post("/agent/v1/applications/1/status", json={"status": "rejected"})
        assert r.status_code == 401


async def test_main_token_is_not_accepted_on_agent_routes(db, monkeypatch):
    monkeypatch.setenv("API_TOKEN", MAIN_TOKEN)
    async with _client() as client:
        r = await client.get("/agent/v1/applications", headers=_bearer(MAIN_TOKEN))
        assert r.status_code == 401
        r = await client.get("/agent/v1/applications", headers={"X-API-Key": MAIN_TOKEN})
        assert r.status_code == 401


async def test_agent_token_is_not_accepted_on_api_routes(db, monkeypatch):
    monkeypatch.setenv("API_TOKEN", MAIN_TOKEN)
    async with _client() as client:
        token = (await _create_token(client, headers=_bearer(MAIN_TOKEN)))["token"]
        for path in ("/api/results", "/api/agent-tokens", "/api/profile/resume"):
            assert (await client.get(path, headers=_bearer(token))).status_code == 401, path
        assert (await client.get("/agent/v1/applications", headers=_bearer(token))).status_code == 200


async def test_last_used_at_is_updated(db):
    async with _client() as client:
        created = await _create_token(client)
        before = (await client.get("/api/agent-tokens")).json()[0]
        await client.get("/agent/v1/applications", headers=_bearer(created["token"]))
        after = (await client.get("/api/agent-tokens")).json()[0]
    assert before["last_used_at"] is None
    assert after["last_used_at"]


# --- /agent/v1/applications ---


async def test_applications_lists_only_applied_jobs_without_sensitive_fields(db):
    applied_id = await _applied_job("https://jobs.example/applied")
    interview_id = await _applied_job("https://jobs.example/interview", ApplicationStatus.INTERVIEW)
    await add_new_job("https://jobs.example/feed", source="test")  # pending: לא הוגש
    await add_new_job("https://jobs.example/skip", source="test")
    await update_application_status("https://jobs.example/skip", ApplicationStatus.NOT_RELEVANT)

    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await client.get("/agent/v1/applications", headers=_bearer(token))
        only_interview = await client.get(
            "/agent/v1/applications", params={"status": "interview"}, headers=_bearer(token)
        )
        bad_filter = await client.get(
            "/agent/v1/applications", params={"status": "bogus"}, headers=_bearer(token)
        )

    assert r.status_code == 200
    apps = r.json()
    assert {a["id"] for a in apps} == {applied_id, interview_id}
    expected = {"id", "title", "company", "url", "applied_at", "application_status",
                "agent_note", "agent_updated_at"}
    for app in apps:
        assert set(app.keys()) == expected
        assert app["applied_at"]
    assert [a["id"] for a in only_interview.json()] == [interview_id]
    assert bad_filter.status_code == 422


async def test_application_statuses_lists_allowed_values(db):
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await client.get("/agent/v1/application-statuses", headers=_bearer(token))
    assert r.status_code == 200
    values = [s["value"] for s in r.json()]
    assert values == list(get_args(AgentApplicationStatusValue))
    assert all(s["label"] and s["description"] for s in r.json())


def test_agent_statuses_match_applied_statuses():
    """הסוכן מעדכן רק לשלבי הגשה, כדי שמשרה לא "תיעלם" לו מהרשימה."""
    assert set(get_args(AgentApplicationStatusValue)) == set(postgres.APPLIED_STATUSES)


# --- POST /agent/v1/applications/{id}/status ---


async def test_update_status_archives_on_rejection_and_writes_note(db):
    job_id = await _applied_job("https://jobs.example/a")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await client.post(
            f"/agent/v1/applications/{job_id}/status",
            json={"status": "rejected", "note": "מייל דחייה מהחברה", "evidence_date": "2026-12-01"},
            headers=_bearer(token),
        )
        dashboard_jobs = (await client.get("/api/results")).json()

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["application_status"] == "rejected"
    assert "מייל דחייה מהחברה" in body["agent_note"] and "2026-12-01" in body["agent_note"]
    assert body["agent_updated_at"]

    job = await get_job_by_url("https://jobs.example/a")
    assert job["application_status"] == "rejected"
    assert job["is_archived"] is True  # ארכוב אוטומטי, כמו בעדכון מהדשבורד
    assert job["applied_at"]  # לא מתאפס
    # הדשבורד מקבל את ההערה ברשימה
    listed = next(j for j in dashboard_jobs if j["id"] == job_id)
    assert listed["agent_note"] == body["agent_note"] and listed["agent_updated_at"]


async def test_update_status_to_interview_unarchives(db):
    job_id = await _applied_job("https://jobs.example/b")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await client.post(
            f"/agent/v1/applications/{job_id}/status", json={"status": "interview"}, headers=_bearer(token)
        )
    assert r.status_code == 200
    job = await get_job_by_url("https://jobs.example/b")
    assert job["application_status"] == "interview" and job["is_archived"] is False
    assert job["agent_note"] is None and job["agent_updated_at"]


async def test_update_status_404_for_missing_or_not_applied_job(db):
    await add_new_job("https://jobs.example/feed", source="test")
    feed_id = (await get_job_by_url("https://jobs.example/feed"))["id"]
    async with _client() as client:
        token = (await _create_token(client))["token"]
        for job_id in (feed_id, 99999):
            r = await client.post(
                f"/agent/v1/applications/{job_id}/status", json={"status": "rejected"}, headers=_bearer(token)
            )
            assert r.status_code == 404, job_id
    job = await get_job_by_url("https://jobs.example/feed")
    assert job["application_status"] == "pending" and job["agent_note"] is None


async def test_update_status_validation(db):
    job_id = await _applied_job("https://jobs.example/c")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        url = f"/agent/v1/applications/{job_id}/status"
        for payload in (
            {"status": "bogus"},
            {"status": "pending"},  # לא שלב הגשה: הסוכן לא מחזיר משרה לפיד
            {"status": "not_relevant"},
            {"status": "rejected", "note": "x" * 501},
            {"status": "rejected", "evidence_date": "not-a-date"},
        ):
            r = await client.post(url, json=payload, headers=_bearer(token))
            assert r.status_code == 422, payload
    assert (await get_job_by_url("https://jobs.example/c"))["application_status"] == "applied"


async def test_agent_has_no_other_routes(db):
    """אין delete, אין intake ואין גישה לפרופיל דרך /agent/v1."""
    agent_paths = {
        (m, r.path) for r in server.app.routes if getattr(r, "path", "").startswith("/agent/")
        for m in getattr(r, "methods", ())
    }
    assert agent_paths == {
        ("GET", "/agent/v1/applications"),
        ("GET", "/agent/v1/application-statuses"),
        ("POST", "/agent/v1/applications/{job_id}/status"),
    }


def test_agent_routes_are_documented():
    """Manus מקבל את התיאור מה-OpenAPI: לכל נתיב תיאור, ולשדות הקלט תיאור."""
    schema = server.app.openapi()
    for path, ops in schema["paths"].items():
        if path.startswith("/agent/v1"):
            for op in ops.values():
                assert op.get("description") or op.get("summary"), path
    body = schema["components"]["schemas"]["AgentStatusUpdate"]["properties"]
    assert all(field.get("description") for field in body.values())


# --- סבב ביקורת ---


async def test_token_without_scope_gets_403(db):
    job_id = await _applied_job("https://jobs.example/scope")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        pool = await postgres.get_pool()
        await pool.execute("UPDATE agent_tokens SET scopes = ARRAY['applications:read']")
        assert (await client.get("/agent/v1/applications", headers=_bearer(token))).status_code == 200
        r = await client.post(
            f"/agent/v1/applications/{job_id}/status", json={"status": "rejected"}, headers=_bearer(token)
        )
        assert r.status_code == 403
        await pool.execute("UPDATE agent_tokens SET scopes = ARRAY[]::text[]")
        assert (await client.get("/agent/v1/applications", headers=_bearer(token))).status_code == 403
    assert (await get_job_by_url("https://jobs.example/scope"))["application_status"] == "applied"


async def test_main_bearer_with_agent_api_key_is_rejected(db, monkeypatch):
    """Bearer גובר על X-API-Key: הטוקן הראשי ב-Bearer לא "מוכשר" ע"י טוקן סוכן תקין לצידו."""
    monkeypatch.setenv("API_TOKEN", MAIN_TOKEN)
    async with _client() as client:
        token = (await _create_token(client, headers=_bearer(MAIN_TOKEN)))["token"]
        r = await client.get(
            "/agent/v1/applications", headers={**_bearer(MAIN_TOKEN), "X-API-Key": token}
        )
    assert r.status_code == 401


async def test_empty_bearer_is_rejected(db):
    async with _client() as client:
        await _create_token(client)
        for value in ("Bearer ", "Bearer", "bearer    "):
            r = await client.get("/agent/v1/applications", headers={"Authorization": value})
            assert r.status_code == 401, value


async def test_update_without_note_keeps_previous_note(db):
    job_id = await _applied_job("https://jobs.example/keep")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        url = f"/agent/v1/applications/{job_id}/status"
        await client.post(url, json={"status": "phone_screen", "note": "HR asked for a call"}, headers=_bearer(token))
        r = await client.post(url, json={"status": "interview"}, headers=_bearer(token))
        assert r.json()["agent_note"] == "HR asked for a call"
        r = await client.post(url, json={"status": "interview", "evidence_date": "2026-12-03"}, headers=_bearer(token))
    assert r.json()["agent_note"] == "2026-12-03"


async def test_manual_dashboard_update_clears_agent_note(db):
    """ההערה של הסוכן שייכת לסטטוס שהוא קבע. שינוי ידני מהדשבורד מאפס אותה."""
    url = "https://jobs.example/manual"
    job_id = await _applied_job(url)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        await client.post(
            f"/agent/v1/applications/{job_id}/status",
            json={"status": "rejected", "note": "Rejection email"},
            headers=_bearer(token),
        )
        assert (await get_job_by_url(url))["agent_note"] == "Rejection email"
        r = await client.post("/api/jobs/application-status", json={"url": url, "status": "interview"})
    assert r.status_code == 200
    job = await get_job_by_url(url)
    assert job["application_status"] == "interview"
    assert job["agent_note"] is None and job["agent_updated_at"] is None
