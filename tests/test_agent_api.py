"""
T37: טוקנים מוגבלים לסוכן חיצוני (Manus) ונתיבי /agent/v1.
הסוכן רואה רק את ההגשות (בלי תיאור, ניתוח, קורות חיים או פרופיל) ומעדכן רק את סטטוס ההגשה.
הטוקן הראשי (API_TOKEN) לא מתקבל ב-/agent/v1, וטוקן סוכן לא מתקבל ב-/api.
"""
import asyncio
import hashlib
import json
from typing import get_args

import httpx
import pytest

import server
from db import postgres
from db.jobs_repository import (
    AGENT_ANALYSIS_TEXT_MAX,
    AGENT_BLOCKER_TEXT_MAX,
    AGENT_BLOCKERS_MAX,
    AGENT_IN_PROGRESS_STATUSES,
    NOTIFY_FINAL_STATUSES,
    ApplicationStatus,
    add_new_job,
    finish_analysis,
    get_job_by_url,
    manual_update_job_content,
    mark_failed,
    requeue_job,
    retry_job,
    update_application_status,
    update_manual_job,
    update_user_action,
)
from db.postgres import APPLIED_STATUSES
from models.job_models import AgentApplicationStatusValue, AgentJobStatusValue
from services.profile_service import set_profile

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
                "agent_note", "agent_updated_at", "agent_reason"}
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
    """אין delete ואין גישה לפרופיל דרך /agent/v1. instructions ו-openapi.json פתוחים (T40). intake: רק POST /jobs (T43).
    מצב התור: GET /queue (T55). סימון "הוגש": POST /jobs/{id}/applied (T46). כל סטטוס לכל משרה: POST /jobs/{id}/status (T47)."""
    agent_paths = {
        (m, r.path) for r in server.app.routes if getattr(r, "path", "").startswith("/agent/")
        for m in getattr(r, "methods", ())
    }
    assert agent_paths == {
        ("GET", "/agent/v1/applications"),
        ("GET", "/agent/v1/application-statuses"),
        ("POST", "/agent/v1/applications/{job_id}/status"),
        ("POST", "/agent/v1/jobs"),
        ("GET", "/agent/v1/jobs"),
        ("GET", "/agent/v1/queue"),
        ("POST", "/agent/v1/jobs/{job_id}/applied"),
        ("POST", "/agent/v1/jobs/{job_id}/status"),
        ("GET", "/agent/v1/instructions"),
        ("GET", "/agent/v1/openapi.json"),
    }


def test_agent_routes_are_documented():
    """Manus מקבל את התיאור מה-OpenAPI: לכל נתיב תיאור, ולשדות הקלט תיאור."""
    schema = server.app.openapi()
    for path, ops in schema["paths"].items():
        if path.startswith("/agent/v1"):
            for op in ops.values():
                assert op.get("description") or op.get("summary"), path
    for model in ("AgentStatusUpdate", "AgentMarkApplied", "AgentJobStatusUpdate", "AgentJobsSubmit", "AgentJob",
                  "AgentJobStatusResult", "AgentQueue"):
        body = schema["components"]["schemas"][model]["properties"]
        assert all(field.get("description") for field in body.values()), model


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


# --- T40: דף הוראות ו-OpenAPI מצומצם, פתוחים בלי טוקן ---

PUBLIC_AGENT_PATHS = {"/agent/v1/instructions", "/agent/v1/openapi.json"}


async def test_instructions_are_public_markdown():
    async with _client() as client:
        r = await client.get("/agent/v1/instructions")
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/markdown; charset=utf-8"
    body = r.text
    assert "{{BASE_URL}}" not in body
    for needle in (
        "Authorization: Bearer",
        "JOBMATCH_AGENT_TOKEN",
        "http://test/agent/v1/application-statuses",
        "http://test/agent/v1/applications",
        "http://test/agent/v1/applications/{id}/status",
        "http://test/agent/v1/openapi.json",
        "http://test/agent/v1/jobs",
        "http://test/agent/v1/jobs/{id}/applied",
        "http://test/agent/v1/jobs/{id}/status",
        "previous_status",
        "not_relevant",
        "found_by",
        "applied_at",
        "acceptance_probability",
        "blockers",
        "provisional",
        "jobs?ready_to_apply=true",
        "http://test/agent/v1/queue",
        "score_status",
        "all_done",
        "next_check_in_seconds",
        "next_check_at",
        "24 hours after",
        "groups of up to 50",
        "401",
        "403",
        "404",
        "409",
        "422",
        "429",
    ):
        assert needle in body, needle
    # T56: כלל התזמון הישן הוחלף ב-queue. שום עותק שלו לא נשאר
    assert "90 minutes" not in body and "every 10 minutes" not in body
    assert "jmag_" + "x" * 10 not in body  # אין טוקן אמיתי בדף (ולא דוגמה שנראית כמו אחד)


@pytest.mark.parametrize(
    "headers, base",
    [
        ({"Host": "jobmatch.example"}, "http://jobmatch.example"),
        ({"Host": "127.0.0.1:8000"}, "http://127.0.0.1:8000"),
        (
            {"Host": "internal:10000", "X-Forwarded-Proto": "https", "X-Forwarded-Host": "public.example"},
            "https://public.example",
        ),
        # כמה proxies: הערך הראשון הוא של הלקוח
        ({"Host": "internal", "X-Forwarded-Proto": "https, http"}, "https://internal"),
        # ערכים לא תקינים לא נכנסים לדף: חוזרים לכתובת של הבקשה
        ({"Host": "ok.example", "X-Forwarded-Host": "evil.example/<script>"}, "http://ok.example"),
        ({"Host": "ok.example", "X-Forwarded-Proto": "javascript"}, "http://ok.example"),
    ],
)
async def test_instructions_base_url_follows_host_and_forwarded_headers(headers, base):
    async with _client() as client:
        text = (await client.get("/agent/v1/instructions", headers=headers)).text
        schema = (await client.get("/agent/v1/openapi.json", headers=headers)).json()
    assert f"{base}/agent/v1/applications" in text
    assert "<script>" not in text and "evil.example" not in text
    assert schema["servers"] == [{"url": base}]


async def test_agent_openapi_is_public_and_only_agent_routes():
    async with _client() as client:
        r = await client.get("/agent/v1/openapi.json")
    assert r.status_code == 200
    schema = r.json()
    paths = set(schema["paths"])
    assert paths == {
        "/agent/v1/applications",
        "/agent/v1/application-statuses",
        "/agent/v1/applications/{job_id}/status",
        "/agent/v1/jobs",
        "/agent/v1/queue",
        "/agent/v1/jobs/{job_id}/applied",
        "/agent/v1/jobs/{job_id}/status",
    }
    assert "/api/" not in r.text and "/webhooks" not in r.text
    # האימות מתואר כ-security scheme, לא כפרמטרים של header בכל נתיב
    assert {"AgentBearer", "AgentApiKey"} <= set(schema["components"]["securitySchemes"])
    for ops in schema["paths"].values():
        for op in ops.values():
            assert op.get("description") or op.get("summary")
            names = {p["name"].lower() for p in op.get("parameters", [])}
            assert not names & {"authorization", "x-api-key"}


async def test_protected_agent_routes_still_need_token():
    """רק instructions ו-openapi.json פתוחים. כל נתיב אחר ב-/agent/v1 (גם עתידי) מחזיר 401 בלי טוקן."""
    async with _client() as client:
        protected = [
            (m, r.path) for r in server.app.routes
            if getattr(r, "path", "").startswith("/agent/v1") and r.path not in PUBLIC_AGENT_PATHS
            for m in getattr(r, "methods", ())
        ]
        assert len(protected) == 8
        for method, path in protected:
            url = path.replace("{job_id}", "1")
            body = {"status": "rejected", "text": "https://jobs.example.com/x"} if method == "POST" else None
            r = await client.request(method, url, json=body)
            assert r.status_code == 401, (method, path)


async def test_main_openapi_stays_closed_with_api_token_but_agent_docs_open(monkeypatch):
    import importlib

    monkeypatch.setenv("API_TOKEN", MAIN_TOKEN)
    importlib.reload(server)  # ה-app נוצר ברמת module, וההחלטה על /docs נלקחת ביצירה
    try:
        async with _client() as client:
            for path in ("/openapi.json", "/docs", "/redoc"):
                assert (await client.get(path)).status_code == 404, path
            assert (await client.get("/agent/v1/openapi.json")).status_code == 200
            assert (await client.get("/agent/v1/instructions")).status_code == 200
            assert (await client.get("/agent/v1/applications")).status_code == 401
    finally:
        monkeypatch.undo()
        importlib.reload(server)


# --- T40, סבב ביקורת ---


@pytest.mark.parametrize("path", sorted(PUBLIC_AGENT_PATHS))
async def test_public_agent_pages_are_not_cached(path):
    """התוכן תלוי ב-Host / X-Forwarded-*: cache משותף לא ישמור תשובה עם כתובת של תוקף."""
    async with _client() as client:
        r = await client.get(path)
    assert r.headers.get("cache-control") == "no-store"
    vary = {v.strip().lower() for v in r.headers.get("vary", "").split(",")}
    assert {"host", "x-forwarded-host", "x-forwarded-proto"} <= vary


@pytest.mark.parametrize(
    "host, ok",
    [
        ("example.com", True),
        ("example.com:8443", True),
        ("[::1]:8000", True),
        ("example.com\n", False),
        ("[::1]\n", False),
        ("example.com/x", False),
        ("", False),
    ],
)
def test_host_validation_rejects_trailing_newline(host, ok):
    from routes import agent_routes

    assert agent_routes._valid_host(host) is ok


# --- T43: POST /agent/v1/jobs (הסוכן שולח משרות) ---

OLD_DEFAULT_SCOPES = "ARRAY['applications:read', 'applications:write']"


async def _submit(client, token, **body):
    return await client.post("/agent/v1/jobs", json=body, headers=_bearer(token))


async def _agent_jobs():
    pool = await postgres.get_pool()
    rows = await pool.fetch(
        "SELECT id, url, source, agent_note, agent_updated_at, agent_reason FROM jobs ORDER BY id"
    )
    return [dict(r) for r in rows]


async def test_submit_jobs_requires_token(db):
    async with _client() as client:
        r = await client.post("/agent/v1/jobs", json={"text": "https://jobs.example.com/good/1"})
    assert r.status_code == 401
    assert await _agent_jobs() == []


async def test_new_token_has_jobs_write_scope(db):
    async with _client() as client:
        created = await _create_token(client)
    assert "jobs:write" in created["scopes"]


async def test_submit_jobs_403_for_token_with_old_scopes(db):
    """טוקן שנוצר לפני T43 (בלי jobs:write) לא שולח משרות. טוקנים קיימים לא משודרגים."""
    async with _client() as client:
        token = (await _create_token(client))["token"]
        pool = await postgres.get_pool()
        await pool.execute(f"UPDATE agent_tokens SET scopes = {OLD_DEFAULT_SCOPES}")
        r = await _submit(client, token, text="https://jobs.example.com/good/1")
        # הטוקן עדיין קורא הגשות
        assert (await client.get("/agent/v1/applications", headers=_bearer(token))).status_code == 200
    assert r.status_code == 403
    assert "jobs:write" in r.json()["detail"]
    assert await _agent_jobs() == []


async def test_submit_jobs_adds_with_source_agent_and_note(db):
    text = (
        "משרה 1: https://jobs.example.com/good/1?utm_source=x\n"
        "משרה 2: https://jobs.example.com/good/2\n"
        "אפליקציה: https://apps.apple.com/il/app/x/id1"
    )
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _submit(client, token, text=text, found_by="agent", note="Python ו-FastAPI, מתאים לקריטריונים")
        dashboard_jobs = (await client.get("/api/results")).json()

    assert r.status_code == 200, r.text
    body = r.json()
    assert [j["url"] for j in body["added"]] == ["https://jobs.example.com/good/1", "https://jobs.example.com/good/2"]
    assert all(isinstance(j["id"], int) for j in body["added"])
    assert body["existing"] == []
    assert [i["url"] for i in body["ignored"]] == ["https://apps.apple.com/il/app/x/id1"]
    assert all(i["reason"] for i in body["ignored"])
    assert body["remaining_today"] == 48

    rows = await _agent_jobs()
    assert {r["source"] for r in rows} == {"agent"}
    for row in rows:
        # T44: ההסבר נשמר ב-agent_reason (קבוע). agent_note שמור להערות של עדכון סטטוס בלבד
        assert row["agent_reason"].startswith("נמצאה ע״י הסוכן")
        assert "Python ו-FastAPI, מתאים לקריטריונים" in row["agent_reason"]
        assert row["agent_note"] is None and row["agent_updated_at"] is None
    listed = {j["id"]: j for j in dashboard_jobs}
    assert listed[body["added"][0]["id"]]["agent_reason"] == rows[0]["agent_reason"]
    assert listed[body["added"][0]["id"]]["agent_note"] is None


async def test_submit_jobs_found_by_user_saves_only_the_note(db):
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r1 = await _submit(client, token, text="https://jobs.example.com/good/1", note="המשתמש ביקש לבדוק")
        r2 = await _submit(client, token, text="https://jobs.example.com/good/2")  # found_by=user, בלי note
    assert r1.status_code == r2.status_code == 200
    rows = {r["url"]: r for r in await _agent_jobs()}
    assert rows["https://jobs.example.com/good/1"]["agent_reason"] == "המשתמש ביקש לבדוק"
    assert rows["https://jobs.example.com/good/1"]["agent_note"] is None
    assert rows["https://jobs.example.com/good/2"]["agent_reason"] is None
    assert rows["https://jobs.example.com/good/2"]["agent_note"] is None
    assert rows["https://jobs.example.com/good/2"]["agent_updated_at"] is None


async def test_submit_duplicate_does_not_touch_existing_job(db):
    await add_new_job("https://jobs.example.com/good/1", source="web")
    existing_id = (await get_job_by_url("https://jobs.example.com/good/1"))["id"]
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _submit(client, token, text="https://jobs.example.com/good/1", found_by="agent", note="רלוונטי")
    assert r.status_code == 200
    body = r.json()
    assert body["added"] == []
    assert body["existing"] == [{"id": existing_id, "url": "https://jobs.example.com/good/1"}]
    assert body["remaining_today"] == 50  # כפולה לא נספרת במכסה
    job = await get_job_by_url("https://jobs.example.com/good/1")
    assert job["source"] == "web" and job["agent_note"] is None and job["agent_updated_at"] is None
    assert job["agent_reason"] is None


# --- T44: ההסבר של הסוכן (agent_reason) שורד כל פעולה ידנית ---

async def _agent_submitted_job(client, token, url, note="Python, היברידי"):
    r = await _submit(client, token, text=url, found_by="agent", note=note)
    assert r.status_code == 200, r.text
    return r.json()["added"][0]["id"]


@pytest.mark.parametrize("action", ["applied", "ignored", "archive", "none"])
async def test_agent_reason_survives_user_action(db, action):
    """הגשתי / לא רלוונטי / ארכיון / ביטול: agent_reason נשאר, וחוזר ב-/api/results וב-/api/jobs/{id}."""
    url = "https://jobs.example.com/good/1"
    async with _client() as client:
        token = (await _create_token(client))["token"]
        job_id = await _agent_submitted_job(client, token, url)
        r = await client.post("/api/jobs/action", json={"url": url, "action": action})
        assert r.status_code == 200, r.text
        listed = {j["id"]: j for j in (await client.get("/api/results")).json()}
        detail = (await client.get(f"/api/jobs/{job_id}")).json()
    expected = "נמצאה ע״י הסוכן: Python, היברידי"
    assert (await get_job_by_url(url))["agent_reason"] == expected
    assert listed[job_id]["agent_reason"] == expected
    assert detail["agent_reason"] == expected


async def test_manual_status_change_clears_agent_note_but_keeps_agent_reason(db):
    """שינוי סטטוס הגשה ידני מאפס את agent_note (כמו ב-T37), ולא נוגע ב-agent_reason."""
    url = "https://jobs.example.com/good/1"
    async with _client() as client:
        token = (await _create_token(client))["token"]
        job_id = await _agent_submitted_job(client, token, url)
        await client.post("/api/jobs/action", json={"url": url, "action": "applied"})
        r = await client.post(
            f"/agent/v1/applications/{job_id}/status",
            json={"status": "phone_screen", "note": "HR asked for a call"},
            headers=_bearer(token),
        )
        assert r.status_code == 200, r.text
        # הסוכן רואה למה שלח את המשרה גם ברשימת ההגשות ובתשובת העדכון
        assert r.json()["agent_reason"] == "נמצאה ע״י הסוכן: Python, היברידי"
        assert r.json()["agent_note"] == "HR asked for a call"
        apps = (await client.get("/agent/v1/applications", headers=_bearer(token))).json()
        assert apps[0]["agent_reason"] == "נמצאה ע״י הסוכן: Python, היברידי"
        r = await client.post("/api/jobs/application-status", json={"url": url, "status": "interview"})
    assert r.status_code == 200
    job = await get_job_by_url(url)
    assert job["agent_note"] is None and job["agent_updated_at"] is None
    assert job["agent_reason"] == "נמצאה ע״י הסוכן: Python, היברידי"


async def test_submit_more_than_20_links_is_422_and_adds_nothing(db):
    text = "\n".join(f"https://jobs.example.com/good/{i}" for i in range(21))
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _submit(client, token, text=text)
        ok = await _submit(client, token, text="\n".join(f"https://jobs.example.com/good/{i}" for i in range(20)))
    assert r.status_code == 422
    assert "20" in r.json()["detail"]
    assert ok.status_code == 200 and len(ok.json()["added"]) == 20


async def test_submit_over_daily_limit_is_429_and_adds_nothing(db):
    pool = await postgres.get_pool()
    for i in range(49):
        await add_new_job(f"https://jobs.example.com/old/{i}", source="agent")
    # משרה ישנה (מעל 24 שעות) ומשרה ממקור אחר לא נספרות
    await add_new_job("https://jobs.example.com/yesterday", source="agent")
    await pool.execute("UPDATE jobs SET created_at = NOW() - INTERVAL '25 hours' WHERE url LIKE '%/yesterday'")
    await add_new_job("https://jobs.example.com/web", source="web")

    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _submit(client, token, text="https://jobs.example.com/new/1 https://jobs.example.com/new/2")
        assert r.status_code == 429
        assert "50" in r.json()["detail"]
        assert await get_job_by_url("https://jobs.example.com/new/1") is None
        assert await get_job_by_url("https://jobs.example.com/new/2") is None

        ok = await _submit(client, token, text="https://jobs.example.com/new/1")
        assert ok.status_code == 200 and ok.json()["remaining_today"] == 0
        # כפולה בלבד עוברת גם כשהמכסה נגמרה: היא לא מוסיפה משרה
        dup = await _submit(client, token, text="https://jobs.example.com/new/1")
        assert dup.status_code == 200 and dup.json()["remaining_today"] == 0
        assert (await _submit(client, token, text="https://jobs.example.com/new/3")).status_code == 429


async def test_submit_jobs_validation(db):
    async with _client() as client:
        token = (await _create_token(client))["token"]
        for payload in (
            {},
            {"text": ""},
            {"text": "x" * 20_001},
            {"text": "https://jobs.example.com/good/1", "found_by": "bot"},
            {"text": "https://jobs.example.com/good/1", "note": "x" * 501},
        ):
            r = await _submit(client, token, **payload)
            assert r.status_code == 422, payload
    assert await _agent_jobs() == []


# --- GET /agent/v1/jobs (T45): הסוכן רואה מה קרה עם המשרות, ציון והמלצה, בלי תיאור וניתוח מלא ---

AGENT_JOB_FIELDS = {
    "id", "title", "company", "url", "status", "score", "recommendation", "summary", "applied",
    "application_status", "user_action", "sent_by_agent", "agent_reason", "created_at", "analyzed_at",
    "acceptance_probability", "blockers", "provisional", "ready_to_apply", "score_status", "origin", "approved_by_user",
}
# ערכים שנשמרים במשרה ואסור שיופיעו בתשובה לסוכן (תיאור, ניתוח מלא, פערים, הודעה מעוצבת, שגיאה פנימית)
SECRET_DESCRIPTION = "SECRET-DESCRIPTION-TEXT"
SECRET_GAP = "SECRET-GAP-ITEM"
BLOCKER = "נדרש סיווג ביטחוני"  # חוסמים כן נשלחים לסוכן (T51)
SECRET_MESSAGE = "SECRET-FORMATTED-MESSAGE"
SECRET_ERROR = "SECRET-INTERNAL-ERROR"


def _analysis(score, recommendation="להגיש", summary="סיכום קצר של המשרה"):
    return {
        "company": "Acme", "job_title": "Backend Developer", "suitability_score": score,
        "acceptance_probability": 55, "job_summary_hebrew": summary, "showstoppers": [BLOCKER],
        "gap_analysis": [SECRET_GAP], "recommendation": recommendation, "formatted_message": SECRET_MESSAGE,
    }


async def _analyzed_job(url, score, source="test", **analysis):
    job_id = await add_new_job(url, source=source)
    pool = await postgres.get_pool()
    # ANALYZING: כמו שה-worker תופס את המשרה. finish_analysis לא כותב על סטטוס אחר
    await pool.execute(
        "UPDATE jobs SET full_description = $2, status = 'ANALYZING' WHERE id = $1", job_id, SECRET_DESCRIPTION
    )
    await finish_analysis(job_id, _analysis(score, **analysis))
    return job_id


async def _get_jobs(client, token, **params):
    return await client.get("/agent/v1/jobs", params=params, headers=_bearer(token))


async def test_get_jobs_requires_token_and_jobs_write_scope(db, monkeypatch):
    monkeypatch.setenv("API_TOKEN", MAIN_TOKEN)
    async with _client() as client:
        assert (await client.get("/agent/v1/jobs")).status_code == 401
        # הטוקן הראשי של הדשבורד לא מתקבל ב-/agent/v1
        assert (await client.get("/agent/v1/jobs", headers=_bearer(MAIN_TOKEN))).status_code == 401
        monkeypatch.delenv("API_TOKEN")
        token = (await _create_token(client))["token"]
        assert (await _get_jobs(client, token)).status_code == 200
        pool = await postgres.get_pool()
        await pool.execute(f"UPDATE agent_tokens SET scopes = {OLD_DEFAULT_SCOPES}")
        r = await _get_jobs(client, token)
    assert r.status_code == 403
    assert "jobs:write" in r.json()["detail"]


async def test_get_jobs_returns_only_allowed_fields(db):
    analyzed = await _analyzed_job("https://jobs.example.com/a", 87, source="agent")
    failed = await add_new_job("https://jobs.example.com/f", source="web", manual_text="SECRET-MANUAL-TEXT")
    await mark_failed(failed, "FAILED_SCRAPE", SECRET_ERROR)
    pool = await postgres.get_pool()
    await pool.execute("UPDATE jobs SET agent_reason = 'נמצאה ע״י הסוכן: Python' WHERE id = $1", analyzed)
    await pool.execute("UPDATE jobs SET agent_note = 'SECRET-AGENT-NOTE' WHERE id = $1", analyzed)

    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _get_jobs(client, token)

    assert r.status_code == 200, r.text
    jobs = {j["id"]: j for j in r.json()}
    assert set(jobs) == {analyzed, failed}
    for job in jobs.values():
        assert set(job) == AGENT_JOB_FIELDS
    for secret in (SECRET_DESCRIPTION, SECRET_GAP, SECRET_MESSAGE, SECRET_ERROR,
                   "SECRET-MANUAL-TEXT", "SECRET-AGENT-NOTE", "showstoppers"):
        assert secret not in r.text, secret

    a = jobs[analyzed]
    assert a["status"] == "COMPLETED" and a["score"] == 87
    assert a["recommendation"] == "להגיש" and a["summary"] == "סיכום קצר של המשרה"
    assert a["sent_by_agent"] is True and a["agent_reason"] == "נמצאה ע״י הסוכן: Python"
    assert a["applied"] is False and a["application_status"] == "pending" and a["user_action"] == "none"
    assert a["created_at"] and a["analyzed_at"]
    f = jobs[failed]
    assert f["status"] == "FAILED_SCRAPE" and f["status"] in postgres.JOB_STATUSES
    assert f["score"] is None and f["recommendation"] is None and f["summary"] is None
    assert f["sent_by_agent"] is False and f["analyzed_at"] is None


async def test_get_jobs_truncates_long_summary_and_recommendation(db):
    job_id = await _analyzed_job("https://jobs.example.com/long", 70, summary="א" * 1000)
    pool = await postgres.get_pool()
    await pool.execute(
        "UPDATE jobs SET analysis_result = jsonb_set(analysis_result, '{recommendation}', to_jsonb($2::text)) "
        "WHERE id = $1", job_id, "ב" * 1000,
    )
    async with _client() as client:
        token = (await _create_token(client))["token"]
        job = (await _get_jobs(client, token)).json()[0]
    assert len(job["summary"]) <= AGENT_ANALYSIS_TEXT_MAX and job["summary"].startswith("אאא")
    assert job["summary"].endswith("…")
    assert len(job["recommendation"]) <= AGENT_ANALYSIS_TEXT_MAX and job["recommendation"].endswith("…")


async def test_get_jobs_newest_first_and_limit(db):
    ids = [await add_new_job(f"https://jobs.example.com/n/{i}", source="web") for i in range(5)]
    pool = await postgres.get_pool()
    for i, job_id in enumerate(ids):
        await pool.execute(
            "UPDATE jobs SET created_at = NOW() - make_interval(hours => $2) WHERE id = $1", job_id, 10 - i
        )
    async with _client() as client:
        token = (await _create_token(client))["token"]
        all_jobs = (await _get_jobs(client, token)).json()
        limited = (await _get_jobs(client, token, limit=2)).json()
        too_big = await _get_jobs(client, token, limit=201)
        zero = await _get_jobs(client, token, limit=0)
        max_ok = await _get_jobs(client, token, limit=200)
    assert [j["id"] for j in all_jobs] == list(reversed(ids))
    assert [j["id"] for j in limited] == [ids[4], ids[3]]
    assert too_big.status_code == 422 and zero.status_code == 422 and max_ok.status_code == 200


async def test_get_jobs_default_limit_is_50(db):
    for i in range(55):
        await add_new_job(f"https://jobs.example.com/many/{i}", source="web")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert len((await _get_jobs(client, token)).json()) == 50
        assert len((await _get_jobs(client, token, limit=200)).json()) == 55


async def test_get_jobs_filter_by_ids(db):
    a = await add_new_job("https://jobs.example.com/i/a", source="web")
    b = await add_new_job("https://jobs.example.com/i/b", source="web")
    await add_new_job("https://jobs.example.com/i/c", source="web")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _get_jobs(client, token, ids=f"{a}, {b},999999")
    assert r.status_code == 200
    assert {j["id"] for j in r.json()} == {a, b}  # id שלא קיים פשוט לא מופיע


@pytest.mark.parametrize(
    "ids",
    ["abc", "1,,2", "1,x", "", "0", "-3", "2147483648", "9" * 5000, "1," + "0" * 5000,
     ",".join(str(i) for i in range(1, 52))],
)
async def test_get_jobs_invalid_ids_is_422(db, ids):
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _get_jobs(client, token, ids=ids)
    assert r.status_code == 422, ids


async def test_get_jobs_50_ids_is_ok(db):
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _get_jobs(client, token, ids=",".join(str(i) for i in range(1, 51)))
    assert r.status_code == 200


async def test_get_jobs_filter_sent_by_agent(db):
    mine = await add_new_job("https://jobs.example.com/s/agent", source="agent")
    other = await add_new_job("https://jobs.example.com/s/web", source="web")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        only_agent = (await _get_jobs(client, token, sent_by_agent="true")).json()
        not_agent = (await _get_jobs(client, token, sent_by_agent="false")).json()
    assert [j["id"] for j in only_agent] == [mine]
    assert [j["id"] for j in not_agent] == [other]


async def test_get_jobs_filter_since(db):
    old = await add_new_job("https://jobs.example.com/t/old", source="web")
    new = await add_new_job("https://jobs.example.com/t/new", source="web")
    pool = await postgres.get_pool()
    await pool.execute("UPDATE jobs SET created_at = '2026-01-01T10:00:00+00:00' WHERE id = $1", old)
    await pool.execute("UPDATE jobs SET created_at = '2026-03-01T10:00:00+00:00' WHERE id = $1", new)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        by_date = (await _get_jobs(client, token, since="2026-02-01")).json()
        by_datetime = (await _get_jobs(client, token, since="2026-03-01T09:00:00+00:00")).json()
        later = (await _get_jobs(client, token, since="2026-03-01T11:00:00Z")).json()
        bad = await _get_jobs(client, token, since="yesterday")
    assert [j["id"] for j in by_date] == [new]
    assert [j["id"] for j in by_datetime] == [new]
    assert later == []
    assert bad.status_code == 422


async def test_get_jobs_filter_min_score(db):
    high = await _analyzed_job("https://jobs.example.com/m/high", 90)
    await _analyzed_job("https://jobs.example.com/m/low", 40)
    await add_new_job("https://jobs.example.com/m/none", source="web")  # בלי ציון: לא עובר סינון ציון
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = (await _get_jobs(client, token, min_score=80)).json()
        exact = (await _get_jobs(client, token, min_score=90)).json()
        for bad in (-1, 101, "x"):
            assert (await _get_jobs(client, token, min_score=bad)).status_code == 422, bad
    assert [j["id"] for j in r] == [high]
    assert [j["id"] for j in exact] == [high]


async def test_get_jobs_filter_not_applied(db):
    open_job = await _analyzed_job("https://jobs.example.com/p/open", 85)
    await _applied_job("https://jobs.example.com/p/applied")
    await _applied_job("https://jobs.example.com/p/rejected", ApplicationStatus.REJECTED)
    await add_new_job("https://jobs.example.com/p/skip", source="web")
    await update_application_status("https://jobs.example.com/p/skip", ApplicationStatus.NOT_RELEVANT)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = (await _get_jobs(client, token, not_applied="true")).json()
        everything = (await _get_jobs(client, token, not_applied="false")).json()
    assert [j["id"] for j in r] == [open_job]
    assert len(everything) == 4
    applied = {j["url"]: j for j in everything}
    assert applied["https://jobs.example.com/p/applied"]["applied"] is True
    assert applied["https://jobs.example.com/p/rejected"]["applied"] is True
    skip = applied["https://jobs.example.com/p/skip"]
    assert skip["applied"] is False and skip["application_status"] == "not_relevant"
    assert skip["user_action"] == "ignored"


async def test_get_jobs_filters_combine(db):
    """משרות ששלח הסוכן, עם ציון גבוה, שלא הוגשו: "שווה להגיש"."""
    target = await _analyzed_job("https://jobs.example.com/c/target", 88, source="agent")
    await _analyzed_job("https://jobs.example.com/c/web", 88, source="web")
    await _analyzed_job("https://jobs.example.com/c/low", 30, source="agent")
    applied = await _analyzed_job("https://jobs.example.com/c/applied", 95, source="agent")
    await update_application_status("https://jobs.example.com/c/applied", ApplicationStatus.APPLIED)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = (await _get_jobs(client, token, sent_by_agent="true", min_score=80, not_applied="true")).json()
        by_ids = (await _get_jobs(client, token, ids=f"{target},{applied}", not_applied="true")).json()
    assert [j["id"] for j in r] == [target]
    assert [j["id"] for j in by_ids] == [target]


async def test_get_jobs_after_submit_shows_pending_status(db):
    """אחרי POST /jobs הסוכן שומר את ה-ids ושואל עליהם: משרה שעוד לא נותחה מופיעה בלי ציון."""
    async with _client() as client:
        token = (await _create_token(client))["token"]
        added = (await _submit(client, token, text="https://jobs.example.com/good/1", found_by="agent")).json()
        ids = ",".join(str(j["id"]) for j in added["added"])
        jobs = (await _get_jobs(client, token, ids=ids)).json()
    assert len(jobs) == 1
    assert jobs[0]["status"] != "COMPLETED" and jobs[0]["score"] is None
    assert jobs[0]["sent_by_agent"] is True and jobs[0]["agent_reason"] == "נמצאה ע״י הסוכן"


# --- T51: סיכוי, חוסמים, provisional ו-ready_to_apply (GET /jobs ו-POST /jobs/{id}/status) ---


async def _job_with_analysis(url, analysis, source="test"):
    """משרה COMPLETED שהניתוח השמור שלה הוא בדיוק analysis (גם מטיפוס לא צפוי)."""
    job_id = await _analyzed_job(url, 90, source=source)
    pool = await postgres.get_pool()
    await pool.execute("UPDATE jobs SET analysis_result = $2::jsonb WHERE id = $1", job_id, json.dumps(analysis))
    return job_id


def _new_analysis(**fields):
    """ניתוח בפורמט החדש (T49/T50): מוכן להגשה, בלי חוסמים."""
    return {
        **_analysis(88), "showstoppers": [], "technical_fit": 90, "acceptance_probability": 72,
        "hard_filter_hits": [], "provisional": False, "second_check": None, "ready_to_apply": True, **fields,
    }


async def _job(client, token, job_id):
    r = await _get_jobs(client, token, ids=str(job_id))
    assert r.status_code == 200, r.text
    return r.json()[0]


async def test_ready_job_in_get_jobs_and_in_status_response(db):
    job_id = await _job_with_analysis("https://jobs.example.com/r/ok", _new_analysis())
    async with _client() as client:
        token = (await _create_token(client))["token"]
        listed = await _job(client, token, job_id)
        applied = (await _set_status(client, token, job_id, "applied")).json()
        undone = (await _set_status(client, token, job_id, "pending")).json()
    for job in (listed, undone):
        assert job["ready_to_apply"] is True and job["provisional"] is False
        assert job["acceptance_probability"] == 72 and job["blockers"] == []
    assert applied["ready_to_apply"] is False and applied["acceptance_probability"] == 72
    assert "technical_fit" not in listed and "second_check" not in listed


@pytest.mark.parametrize("value", [False, None, "true", 1, [True], {"a": 1}])
async def test_ready_to_apply_needs_boolean_true(db, value):
    job_id = await _job_with_analysis("https://jobs.example.com/r/v", _new_analysis(ready_to_apply=value))
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert (await _job(client, token, job_id))["ready_to_apply"] is False
        assert (await _get_jobs(client, token, ready_to_apply="true")).json() == []


@pytest.mark.parametrize(
    "field, value",
    [("provisional", v) for v in (True, "false", 0, None, [])]
    + [("hard_filter_hits", v) for v in (["6+ שנים"], "", "text", {}, None, False)]
    + [("recommendation", v) for v in ("לא להגיש", "", " להגיש", None, True, ["להגיש"])],
)
async def test_ready_to_apply_needs_consistent_analysis(db, field, value):
    """הגנה בעומק: ready_to_apply=true בניתוח לא מספיק כששדה אחר בו סותר אותו או מטיפוס לא צפוי."""
    job_id = await _job_with_analysis("https://jobs.example.com/r/deep", _new_analysis(**{field: value}))
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert (await _job(client, token, job_id))["ready_to_apply"] is False
        assert (await _get_jobs(client, token, ready_to_apply="true")).json() == []


@pytest.mark.parametrize("missing, ready", [("provisional", True), ("hard_filter_hits", True), ("recommendation", False)])
async def test_ready_to_apply_with_missing_analysis_field(db, missing, ready):
    analysis = _new_analysis()
    del analysis[missing]
    job_id = await _job_with_analysis("https://jobs.example.com/r/miss", analysis)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert (await _job(client, token, job_id))["ready_to_apply"] is ready
        assert len((await _get_jobs(client, token, ready_to_apply="true")).json()) == int(ready)


@pytest.mark.parametrize("app_status", [s.value for s in ApplicationStatus if s != ApplicationStatus.PENDING])
async def test_ready_to_apply_is_false_after_any_decision(db, app_status):
    url = "https://jobs.example.com/r/decided"
    job_id = await _job_with_analysis(url, _new_analysis())
    await update_application_status(url, ApplicationStatus(app_status))
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert (await _job(client, token, job_id))["ready_to_apply"] is False
        assert (await _get_jobs(client, token, ready_to_apply="true")).json() == []


@pytest.mark.parametrize(
    "change",
    ["is_archived = TRUE", "user_action = 'archive', is_archived = TRUE", "user_action = 'stale', is_archived = TRUE",
     "user_action = 'ignored'", "status = 'WAITING_FOR_AI'", "status = 'ANALYZING'", "status = 'FAILED_ANALYSIS'",
     "status = 'DUPLICATE'"],
)
async def test_ready_to_apply_is_false_when_archived_or_not_completed(db, change):
    """כולל ניתוח חוזר: analysis_result הישן עוד שמור, אבל הסטטוס כבר לא COMPLETED."""
    job_id = await _job_with_analysis("https://jobs.example.com/r/state", _new_analysis())
    pool = await postgres.get_pool()
    await pool.execute(f"UPDATE jobs SET {change} WHERE id = $1", job_id)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert (await _job(client, token, job_id))["ready_to_apply"] is False
        assert (await _get_jobs(client, token, ready_to_apply="true")).json() == []


async def test_ready_to_apply_treats_null_decision_columns_as_undecided(db):
    job_id = await _job_with_analysis("https://jobs.example.com/r/null", _new_analysis())
    pool = await postgres.get_pool()
    await pool.execute(
        "UPDATE jobs SET application_status = NULL, user_action = NULL, is_archived = NULL WHERE id = $1", job_id
    )
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert (await _job(client, token, job_id))["ready_to_apply"] is True


@pytest.mark.parametrize("key", ["resume", "context"])
async def test_profile_change_revokes_ready_until_new_analysis(db, key):
    """האישור ניתן מול פרופיל מסוים: שינוי בקורות החיים או בהעדפות מבטל אותו, וניתוח חדש מחזיר אותו."""
    await set_profile("resume", "קורות חיים")
    await set_profile("context", "העדפות")
    job_id = await _job_with_analysis("https://jobs.example.com/r/profile", _new_analysis())
    pool = await postgres.get_pool()
    async with _client() as client:
        token = (await _create_token(client))["token"]

        async def ready():
            field = (await _job(client, token, job_id))["ready_to_apply"]
            listed = (await _get_jobs(client, token, ready_to_apply="true")).json()
            assert [j["id"] for j in listed] == ([job_id] if field else [])  # השדה והפילטר תמיד מסכימים
            return field

        assert await ready() is True
        await set_profile(key, "תוכן חדש")
        assert await ready() is False
        await pool.execute("UPDATE jobs SET status = 'ANALYZING' WHERE id = $1", job_id)
        await finish_analysis(job_id, _new_analysis())
        assert await ready() is True


@pytest.mark.parametrize(
    "change, expected",
    [
        ("UPDATE jobs SET analyzed_at = NULL", False),
        ("INSERT INTO profile (key, content, updated_at) SELECT 'resume', 'x', analyzed_at FROM jobs", False),
        ("INSERT INTO profile (key, content, updated_at) VALUES ('resume', 'x', NULL)", True),  # שורה מלפני העמודה
        ("INSERT INTO profile (key, content, updated_at) VALUES ('other', 'x', NOW() + INTERVAL '1 day')", True),
    ],
)
async def test_ready_to_apply_profile_edge_cases(db, change, expected):
    job_id = await _job_with_analysis("https://jobs.example.com/r/edge", _new_analysis())
    await (await postgres.get_pool()).execute(change)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert (await _job(client, token, job_id))["ready_to_apply"] is expected
        assert len((await _get_jobs(client, token, ready_to_apply="true")).json()) == int(expected)


async def test_old_analysis_and_not_analyzed_job(db):
    """ניתוח ישן (בלי השדות החדשים), גם עם ציון גבוה: לא מוכן להגשה. לפני ניתוח: provisional הוא null."""
    old = await _analyzed_job("https://jobs.example.com/r/old", 95)
    new = await add_new_job("https://jobs.example.com/r/new", source="web")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        o, n = await _job(client, token, old), await _job(client, token, new)
    assert o["score"] == 95 and o["acceptance_probability"] == 55 and o["blockers"] == [BLOCKER]
    assert o["provisional"] is False and o["ready_to_apply"] is False
    assert n["acceptance_probability"] is None and n["blockers"] == []
    assert n["provisional"] is None and n["ready_to_apply"] is False


async def test_provisional_is_returned(db):
    job_id = await _job_with_analysis(
        "https://jobs.example.com/r/prov", _new_analysis(provisional=True, ready_to_apply=False)
    )
    async with _client() as client:
        token = (await _create_token(client))["token"]
        job = await _job(client, token, job_id)
    assert job["provisional"] is True and job["ready_to_apply"] is False


async def test_blockers_merged_without_duplicates_and_limited(db):
    job_id = await _job_with_analysis("https://jobs.example.com/r/block", _new_analysis(
        showstoppers=["אנגלית שפת אם", " סיווג  ביטחוני ", "", 7, None, {"a": 1}, "א" * 500],
        hard_filter_hits=["סיווג ביטחוני", "6+ שנים", "רילוקיישן", "מחוץ לרשימה"],
    ))
    async with _client() as client:
        token = (await _create_token(client))["token"]
        listed = (await _job(client, token, job_id))["blockers"]
        from_status = (await _set_status(client, token, job_id, "pending")).json()["blockers"]
    long = "א" * (AGENT_BLOCKER_TEXT_MAX - 1) + "…"
    assert listed == ["אנגלית שפת אם", "סיווג ביטחוני", long, "6+ שנים", "רילוקיישן"]
    assert from_status == listed
    assert len(listed) == AGENT_BLOCKERS_MAX == 5 and AGENT_BLOCKER_TEXT_MAX == 200


@pytest.mark.parametrize(
    "analysis",
    [None, "not an object", 5, True, [], [{"ready_to_apply": True}], {},
     {"showstoppers": "text", "hard_filter_hits": {"a": 1}, "acceptance_probability": "72", "provisional": "yes",
      "suitability_score": "88", "ready_to_apply": "yes"},
     {"showstoppers": None, "hard_filter_hits": 3, "acceptance_probability": 1e30, "suitability_score": 1e30},
     {"acceptance_probability": -5, "suitability_score": None, "showstoppers": [[], {}]}],
)
async def test_unexpected_analysis_does_not_break_agent_routes(db, analysis):
    job_id = await _job_with_analysis("https://jobs.example.com/r/bad", analysis)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        listed = await _job(client, token, job_id)
        for params in ({"min_score": 0}, {"ready_to_apply": "true"}):
            r = await _get_jobs(client, token, **params)
            assert r.status_code == 200 and r.json() == [], r.text
        status = await _set_status(client, token, job_id, "pending")
    assert status.status_code == 200, status.text
    for job in (listed, status.json()):
        assert job["score"] is None and job["acceptance_probability"] is None
        assert job["blockers"] == [] and job["ready_to_apply"] is False
        assert job["provisional"] is (False if isinstance(analysis, dict) else None)


# --- T54: ציון רק כשהוא מוכן. ניתוח חוזר משאיר את analysis_result הישן ב-DB, והסוכן לא רואה אותו ---

NOT_READY = {
    "score": None, "recommendation": None, "summary": None, "acceptance_probability": None,
    "provisional": None, "analyzed_at": None, "blockers": [], "ready_to_apply": False,
}


async def _fail_after_requeue(job_id, url):
    await requeue_job(job_id, "WAITING_FOR_AI")
    await mark_failed(job_id, "FAILED_ANALYSIS", "error")


@pytest.mark.parametrize(
    "send_back",
    [
        lambda job_id, url: retry_job(url),
        lambda job_id, url: update_manual_job(url, "Acme", "Backend", "תיאור חדש"),
        lambda job_id, url: manual_update_job_content(job_id, "תיאור חדש"),
        lambda job_id, url: requeue_job(job_id, "WAITING_FOR_AI"),
        _fail_after_requeue,
    ],
    ids=["retry", "manual_edit", "manual_content", "requeue", "failed_after_requeue"],
)
async def test_old_score_is_hidden_until_new_analysis_is_done(db, send_back):
    url = "https://jobs.example.com/again"
    job_id = await _job_with_analysis(url, _new_analysis(showstoppers=["חוסם ישן"], ready_to_apply=False))
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert (await _job(client, token, job_id))["score"] == 88
        await send_back(job_id, url)
        listed = await _job(client, token, job_id)
        filtered = (await _get_jobs(client, token, min_score=0)).json()
        from_status = (await _set_status(client, token, job_id, "applied")).json()
    assert listed["status"] != "COMPLETED"
    for job in (listed, from_status):
        assert {k: job[k] for k in NOT_READY} == NOT_READY
    assert filtered == []
    # ההסתרה רק בתשובה לסוכן: הדשבורד ממשיך לראות את הניתוח הקודם
    pool = await postgres.get_pool()
    stored = await pool.fetchrow("SELECT analysis_result, analyzed_at FROM jobs WHERE id = $1", job_id)
    assert json.loads(stored["analysis_result"])["suitability_score"] == 88 and stored["analyzed_at"] is not None


EXPECTED_SCORE_STATUS = {
    "NEW": "in_progress", "PENDING_RESOLVE": "in_progress", "RESOLVING": "in_progress",
    "WAITING_FOR_SCRAPE": "in_progress", "SCRAPING": "in_progress", "WAITING_FOR_AI": "in_progress",
    "ANALYZING": "in_progress", "COMPLETED": "final", "FAILED_RESOLVE": "failed", "FAILED_SCRAPE": "failed",
    "FAILED_ANALYSIS": "failed", "NO_DATA": "failed", "DUPLICATE": "duplicate",
}


async def test_score_status_of_every_job_status(db):
    """סטטוס חדש ב-JOB_STATUSES מפיל את הבדיקה עד שמחליטים מה הסוכן אומר עליו. ניתוח שמור לא משנה כלום."""
    assert set(EXPECTED_SCORE_STATUS) == set(postgres.JOB_STATUSES)
    in_progress = {s for s, expected in EXPECTED_SCORE_STATUS.items() if expected == "in_progress"}
    assert set(AGENT_IN_PROGRESS_STATUSES) == in_progress
    assert in_progress.isdisjoint(NOTIFY_FINAL_STATUSES)  # אותה הגדרה של "גמור" כמו בבוטים
    ids = {}
    pool = await postgres.get_pool()
    for status in postgres.JOB_STATUSES:
        ids[status] = await _job_with_analysis(f"https://jobs.example.com/st/{status}", _new_analysis())
        await pool.execute("UPDATE jobs SET status = $2 WHERE id = $1", ids[status], status)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        jobs = {j["id"]: j for j in (await _get_jobs(client, token)).json()}
        filtered = (await _get_jobs(client, token, min_score=0)).json()
    assert {s: jobs[i]["score_status"] for s, i in ids.items()} == EXPECTED_SCORE_STATUS
    for status, job_id in ids.items():
        if status != "COMPLETED":
            assert {k: jobs[job_id][k] for k in NOT_READY} == NOT_READY, status
    assert [j["id"] for j in filtered] == [ids["COMPLETED"]]


# מוחזרים רק עם ציון סופי. provisional ו-analyzed_at תלויים רק ב-COMPLETED
ONLY_WITH_FINAL_SCORE = {
    "score": None, "recommendation": None, "summary": None, "acceptance_probability": None, "blockers": [],
    "ready_to_apply": False,
}


async def test_provisional_score_is_marked_and_not_in_min_score(db):
    """ציון זמני לא נשלח לסוכן: הוא רק יודע שיש כזה."""
    final = await _job_with_analysis("https://jobs.example.com/ps/final", _new_analysis())
    temp = await _job_with_analysis(
        "https://jobs.example.com/ps/temp", _new_analysis(provisional=True, showstoppers=["חוסם זמני"])
    )
    async with _client() as client:
        token = (await _create_token(client))["token"]
        job = await _job(client, token, temp)
        from_status = (await _set_status(client, token, temp, "pending")).json()
        filtered = (await _get_jobs(client, token, min_score=0)).json()
    for j in (job, from_status):
        assert j["status"] == "COMPLETED" and j["score_status"] == "provisional"
        assert j["provisional"] is True and j["analyzed_at"] is not None
        assert {k: j[k] for k in ONLY_WITH_FINAL_SCORE} == ONLY_WITH_FINAL_SCORE
    assert [j["id"] for j in filtered] == [final]


@pytest.mark.parametrize("score", [None, "88", 1e30, -1, 101])
async def test_completed_without_valid_score_is_failed(db, score):
    """גם כששאר הניתוח תקין ואומר "להגיש": בלי ציון תקין אין המלצה, והמשרה לא מוכנה להגשה."""
    job_id = await _job_with_analysis(
        "https://jobs.example.com/ps/bad", _new_analysis(suitability_score=score, showstoppers=["חוסם"])
    )
    async with _client() as client:
        token = (await _create_token(client))["token"]
        listed = await _job(client, token, job_id)
        from_status = (await _set_status(client, token, job_id, "pending")).json()
        ready = (await _get_jobs(client, token, ready_to_apply="true")).json()
    for job in (listed, from_status):
        assert job["status"] == "COMPLETED" and job["score_status"] == "failed"
        assert {k: job[k] for k in ONLY_WITH_FINAL_SCORE} == ONLY_WITH_FINAL_SCORE
    assert ready == []


async def test_get_jobs_filter_ready_to_apply_with_limit(db):
    """הסינון ב-SQL, לפני ה-limit: משרות חדשות שאינן מוכנות לא תופסות את המקום של המוכנות."""
    ready = [await _job_with_analysis(f"https://jobs.example.com/rl/{i}", _new_analysis(), source="agent")
             for i in range(3)]
    for i in range(4):
        await _job_with_analysis(f"https://jobs.example.com/rl/no{i}", _new_analysis(ready_to_apply=False))
    async with _client() as client:
        token = (await _create_token(client))["token"]
        limited = (await _get_jobs(client, token, ready_to_apply="true", limit=2)).json()
        combined = (await _get_jobs(client, token, ready_to_apply="true", min_score=80, sent_by_agent="true")).json()
        everything = (await _get_jobs(client, token, ready_to_apply="false")).json()
        bad = await _get_jobs(client, token, ready_to_apply="maybe")
    assert [j["id"] for j in limited] == [ready[2], ready[1]]
    assert {j["id"] for j in combined} == set(ready)
    assert len(everything) == 7 and bad.status_code == 422


# --- T46: POST /agent/v1/jobs/{id}/applied (הסוכן מסמן "הוגש" אחרי שהמשתמש אמר ששלח) ---


async def _new_job(url):
    await add_new_job(url, source="test")
    return (await get_job_by_url(url))["id"]


async def _mark_applied(client, token, job_id, **kwargs):
    return await client.post(f"/agent/v1/jobs/{job_id}/applied", headers=_bearer(token), **kwargs)


async def test_mark_applied_moves_pending_job_to_applications(db):
    url = "https://jobs.example.com/mark/1"
    async with _client() as client:
        token = (await _create_token(client))["token"]
        job_id = await _agent_submitted_job(client, token, url)
        before = await get_job_by_url(url)
        r = await _mark_applied(client, token, job_id, json={"note": "  המשתמש שלח במייל  "})
        listed = (await client.get("/agent/v1/applications", headers=_bearer(token))).json()

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == job_id and body["application_status"] == "applied"
    assert body["applied_at"] and body["agent_updated_at"]
    assert body["agent_note"] == "המשתמש שלח במייל"
    assert body in listed

    job = await get_job_by_url(url)
    assert job["user_action"] == "applied" and job["is_archived"] is False
    assert job["agent_reason"] == before["agent_reason"] and job["agent_reason"]
    assert job["status"] == before["status"]  # הצינור לא מושפע


async def test_mark_applied_has_same_effects_as_dashboard_status(db):
    """אותן השלכות כמו עדכון ל-applied מהדשבורד, גם למשרה שירדה מהפיד לארכיון בלי החלטה."""
    agent_url, user_url = "https://jobs.example/mark/agent", "https://jobs.example/mark/user"
    job_id = await _new_job(agent_url)
    await _new_job(user_url)
    pool = await postgres.get_pool()
    await pool.execute("UPDATE jobs SET is_archived = TRUE, user_action = 'stale'")
    await update_application_status(user_url, ApplicationStatus.APPLIED)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert (await _mark_applied(client, token, job_id)).status_code == 200
    by_agent, by_user = await get_job_by_url(agent_url), await get_job_by_url(user_url)
    for column in ("application_status", "user_action", "is_archived"):
        assert by_agent[column] == by_user[column], column
    assert by_agent["applied_at"] and by_user["applied_at"]


@pytest.mark.parametrize(
    "kwargs", [{}, {"json": {}}, {"json": {"note": None}}, {"json": {"note": "   "}}, {"content": b"null"}]
)
async def test_mark_applied_body_and_note_are_optional(db, kwargs):
    url = "https://jobs.example/mark/nobody"
    job_id = await _new_job(url)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _mark_applied(client, token, job_id, **kwargs)
    assert r.status_code == 200, r.text
    assert r.json()["application_status"] == "applied"
    assert r.json()["agent_note"] is None and r.json()["agent_updated_at"]


@pytest.mark.parametrize("status", list(APPLIED_STATUSES))
@pytest.mark.parametrize("archived", [True, False])
async def test_mark_applied_is_idempotent_and_changes_nothing(db, status, archived):
    """כבר הוגשה (כולל ראיון / דחייה): 200, ושום עמודה לא משתנה, גם לא updated_at."""
    url = "https://jobs.example/mark/done"
    job_id = await _new_job(url)
    await update_application_status(url, ApplicationStatus(status), archived)
    pool = await postgres.get_pool()
    await pool.execute("UPDATE jobs SET agent_note = 'הערה קודמת', agent_updated_at = NOW() WHERE id = $1", job_id)
    before = await get_job_by_url(url)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _mark_applied(client, token, job_id, json={"note": "הערה חדשה"})
    assert r.status_code == 200, r.text
    assert r.json()["application_status"] == status and r.json()["agent_note"] == "הערה קודמת"
    assert await get_job_by_url(url) == before


async def test_mark_applied_twice_keeps_first_result(db):
    url = "https://jobs.example/mark/twice"
    job_id = await _new_job(url)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        first = await _mark_applied(client, token, job_id, json={"note": "ראשונה"})
        before = await get_job_by_url(url)
        second = await _mark_applied(client, token, job_id, json={"note": "שנייה"})
    assert first.status_code == second.status_code == 200
    assert second.json() == first.json()
    assert await get_job_by_url(url) == before


@pytest.mark.parametrize("how", ["dashboard_action", "dashboard_status", "only_user_action"])
async def test_mark_applied_never_overrides_not_relevant(db, how):
    url = "https://jobs.example/mark/ignored"
    job_id = await _new_job(url)
    if how == "dashboard_action":
        await update_user_action(url, "ignored")
    elif how == "dashboard_status":
        await update_application_status(url, ApplicationStatus.NOT_RELEVANT)
    else:
        pool = await postgres.get_pool()
        await pool.execute("UPDATE jobs SET user_action = 'ignored' WHERE id = $1", job_id)
    before = await get_job_by_url(url)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _mark_applied(client, token, job_id, json={"note": "נשלח"})
    assert r.status_code == 409, r.text
    assert "not relevant" in r.json()["detail"]
    assert await get_job_by_url(url) == before


async def _wait_until_blocked(conn):
    """מחכה עד שבקשה אחרת באמת ממתינה לנעילת השורה שהטרנזקציה של conn מחזיקה."""
    for _ in range(100):
        if await conn.fetchval(
            "SELECT COUNT(*) FROM pg_locks l JOIN pg_stat_activity a USING (pid) "
            "WHERE NOT l.granted AND a.datname = current_database()"
        ):
            return
        await asyncio.sleep(0.02)
    pytest.fail("הבקשה לא הגיעה להמתנה לנעילה")


async def test_mark_applied_does_not_override_concurrent_user_decision(db):
    """המשתמש מסמן "לא רלוונטי" בזמן שהבקשה של הסוכן מחכה לנעילת השורה: ההחלטה של המשתמש נשארת."""
    url = "https://jobs.example/mark/race"
    job_id = await _new_job(url)
    pool = await postgres.get_pool()
    async with _client() as client:
        token = (await _create_token(client))["token"]
        async with pool.acquire() as conn:
            tx = conn.transaction()
            await tx.start()
            await conn.execute(
                "UPDATE jobs SET application_status = 'not_relevant', user_action = 'ignored' WHERE id = $1", job_id
            )
            request = asyncio.create_task(_mark_applied(client, token, job_id))
            await _wait_until_blocked(conn)
            await tx.commit()
        r = await request
    assert r.status_code == 409, r.text
    job = await get_job_by_url(url)
    assert job["application_status"] == "not_relevant" and job["applied_at"] is None


async def test_mark_applied_errors(db, monkeypatch):
    url = "https://jobs.example/mark/errors"
    job_id = await _new_job(url)
    before = await get_job_by_url(url)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        assert (await _mark_applied(client, token, 99999)).status_code == 404
        assert (await _mark_applied(client, token, job_id, json={"note": "x" * 501})).status_code == 422
        for bad_id in (0, 2**31, "abc"):
            assert (await _mark_applied(client, token, bad_id)).status_code == 422, bad_id
        assert (await client.post(f"/agent/v1/jobs/{job_id}/applied")).status_code == 401
        monkeypatch.setenv("API_TOKEN", MAIN_TOKEN)
        assert (await _mark_applied(client, MAIN_TOKEN, job_id)).status_code == 401
        pool = await postgres.get_pool()
        await pool.execute("UPDATE agent_tokens SET scopes = ARRAY['applications:read', 'jobs:write']")
        assert (await _mark_applied(client, token, job_id)).status_code == 403
    assert await get_job_by_url(url) == before


async def test_mark_applied_note_of_500_chars_is_ok(db):
    job_id = await _new_job("https://jobs.example/mark/note")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _mark_applied(client, token, job_id, json={"note": "x" * 500})
    assert r.status_code == 200 and r.json()["agent_note"] == "x" * 500


# --- T47: POST /agent/v1/jobs/{id}/status (הסוכן מעביר כל משרה לכל סטטוס) ---

ALL_STATUSES = [s.value for s in ApplicationStatus]
AGENT_JOB_STATUS_FIELDS = AGENT_JOB_FIELDS | {"previous_status", "applied_at", "agent_note", "agent_updated_at"}


async def _set_status(client, token, job_id, status, **body):
    return await client.post(f"/agent/v1/jobs/{job_id}/status", headers=_bearer(token), json={"status": status, **body})


async def _job_in_status(url, status):
    """משרה שהמשתמש העביר ל-status מהדשבורד. applied_at (כשיש) הוא תאריך קבוע בעבר, כדי לזהות אם השתנה."""
    job_id = await _new_job(url)
    await update_application_status(url, ApplicationStatus(status))
    pool = await postgres.get_pool()
    await pool.execute(
        "UPDATE jobs SET applied_at = '2026-01-02T03:04:05Z' WHERE id = $1 AND application_status = ANY($2::text[])",
        job_id, list(APPLIED_STATUSES),
    )
    return job_id


def test_agent_job_statuses_match_application_status_enum():
    assert set(get_args(AgentJobStatusValue)) == set(ALL_STATUSES)


@pytest.mark.parametrize("target", ALL_STATUSES)
async def test_set_status_from_any_status_has_same_effects_as_dashboard(db, target):
    """כל מעבר מותר, גם על החלטה של המשתמש, ו-user_action / is_archived / applied_at זהים לעדכון מהדשבורד."""
    async with _client() as client:
        token = (await _create_token(client))["token"]
        for source in ALL_STATUSES:
            if source == target:
                continue
            agent_url, user_url = f"https://jobs.example/any/{source}/agent", f"https://jobs.example/any/{source}/user"
            job_id = await _job_in_status(agent_url, source)
            await _job_in_status(user_url, source)
            before = await get_job_by_url(agent_url)
            assert await update_application_status(user_url, ApplicationStatus(target))
            r = await _set_status(client, token, job_id, target)
            assert r.status_code == 200, (source, r.text)
            body = r.json()
            assert set(body) == AGENT_JOB_STATUS_FIELDS
            assert (body["previous_status"], body["application_status"]) == (source, target)
            assert body["applied"] is (target in APPLIED_STATUSES)

            by_agent, by_user = await get_job_by_url(agent_url), await get_job_by_url(user_url)
            for column in ("application_status", "user_action", "is_archived"):
                assert by_agent[column] == by_user[column], (source, column)
            assert (by_agent["applied_at"] is None) == (by_user["applied_at"] is None), source
            if before["applied_at"]:  # תאריך הגשה קיים נשמר או מתאפס, בדיוק כמו בדשבורד
                assert by_agent["applied_at"] == by_user["applied_at"], source
            assert body["user_action"] == by_agent["user_action"]
            assert (body["applied_at"] is None) == (by_agent["applied_at"] is None)
            assert by_agent["agent_updated_at"] and body["agent_updated_at"]
            assert by_agent["status"] == before["status"]  # הצינור לא מושפע


@pytest.mark.parametrize("status", ALL_STATUSES)
async def test_set_same_status_changes_nothing_without_note(db, status):
    url = "https://jobs.example/same"
    job_id = await _job_in_status(url, status)
    pool = await postgres.get_pool()
    await pool.execute(
        "UPDATE jobs SET agent_note = 'הערה קודמת', agent_updated_at = '2026-02-02T00:00:00Z' WHERE id = $1", job_id
    )
    before = await get_job_by_url(url)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        for note in ({}, {"note": None}, {"note": "   "}):
            r = await _set_status(client, token, job_id, status, **note)
            assert r.status_code == 200, r.text
            assert r.json()["previous_status"] == r.json()["application_status"] == status
            assert r.json()["agent_note"] == "הערה קודמת"
        assert await get_job_by_url(url) == before

        r = await _set_status(client, token, job_id, status, note="חדשה", evidence_date="2026-12-01")
    assert r.json()["agent_note"] == "2026-12-01: חדשה"
    after = await get_job_by_url(url)
    assert after["agent_note"] == "2026-12-01: חדשה" and after["agent_updated_at"] > before["agent_updated_at"]
    changed = {k for k in before if before[k] != after[k]}
    assert changed == {"agent_note", "agent_updated_at", "updated_at"}  # updated_at: הטריגר של הטבלה


@pytest.mark.parametrize("archived", [True, False])
async def test_set_same_status_keeps_manual_archive_choice(db, archived):
    """המשתמש בחר בעצמו אם ההגשה בארכיון: סימון חוזר של אותו סטטוס לא הופך את הבחירה."""
    url = "https://jobs.example/same/archive"
    job_id = await _new_job(url)
    for status in (ApplicationStatus.APPLIED, ApplicationStatus.REJECTED):
        await update_application_status(url, status, archived)
        before = await get_job_by_url(url)
        async with _client() as client:
            token = (await _create_token(client))["token"]
            assert (await _set_status(client, token, job_id, status.value)).status_code == 200
        assert await get_job_by_url(url) == before


@pytest.mark.parametrize(
    "user_action, archived", [("stale", True), ("archive", True), ("ignored", True), ("ignored", False), ("none", True)]
)
@pytest.mark.parametrize("app_status", ["pending", None])
async def test_set_pending_returns_undecided_job_to_feed(db, user_action, archived, app_status):
    """application_status כבר pending (או NULL), אבל המשרה לא בפיד: pending מחזיר אותה."""
    url = "https://jobs.example/back"
    job_id = await _new_job(url)
    pool = await postgres.get_pool()
    await pool.execute(
        "UPDATE jobs SET user_action = $2, is_archived = $3, application_status = $4 WHERE id = $1",
        job_id, user_action, archived, app_status,
    )
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _set_status(client, token, job_id, "pending")
        assert r.status_code == 200, r.text
        assert r.json()["previous_status"] == r.json()["application_status"] == "pending"
        assert [j["id"] for j in (await _get_jobs(client, token, not_applied="true")).json()] == [job_id]
    job = await get_job_by_url(url)
    assert (job["application_status"], job["user_action"], job["is_archived"]) == ("pending", "none", False)
    assert job["applied_at"] is None and job["agent_updated_at"]


async def test_set_status_treats_null_status_as_pending(db):
    url = "https://jobs.example/null"
    job_id = await _new_job(url)
    pool = await postgres.get_pool()
    await pool.execute("UPDATE jobs SET application_status = NULL, user_action = NULL WHERE id = $1", job_id)
    before = await get_job_by_url(url)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _set_status(client, token, job_id, "pending")
        assert r.status_code == 200, r.text
        assert r.json()["previous_status"] == r.json()["application_status"] == "pending"
        assert await get_job_by_url(url) == before  # כבר בפיד: שום עמודה לא משתנה
        r = await _set_status(client, token, job_id, "applied")
    assert r.json()["previous_status"] == "pending" and r.json()["application_status"] == "applied"


async def test_set_status_note_belongs_to_its_status(db):
    """מעבר סטטוס בלי הערה מאפס את ההערה של הסטטוס הקודם. עם הערה: מחליף. agent_reason לא משתנה."""
    url = "https://jobs.example.com/note/1"
    async with _client() as client:
        token = (await _create_token(client))["token"]
        job_id = await _agent_submitted_job(client, token, url)
        reason = (await get_job_by_url(url))["agent_reason"]
        r = await _set_status(client, token, job_id, "rejected", note="  מייל דחייה  ", evidence_date="2026-12-01")
        assert r.json()["agent_note"] == "2026-12-01: מייל דחייה"
        r = await _set_status(client, token, job_id, "applied")
        assert r.json()["agent_note"] is None and r.json()["agent_updated_at"]
        assert (await get_job_by_url(url))["agent_note"] is None
        r = await _set_status(client, token, job_id, "interview", evidence_date="2026-12-05")
        assert r.json()["agent_note"] == "2026-12-05"
    assert reason and r.json()["agent_reason"] == reason


async def test_set_status_previous_status_is_correct_under_race(db):
    """המשתמש משנה סטטוס בזמן שהבקשה של הסוכן מחכה לנעילה: previous_status הוא מה שהמשתמש שמר."""
    url = "https://jobs.example/race"
    job_id = await _new_job(url)
    pool = await postgres.get_pool()
    async with _client() as client:
        token = (await _create_token(client))["token"]
        async with pool.acquire() as conn:
            tx = conn.transaction()
            await tx.start()
            await conn.execute("UPDATE jobs SET application_status = 'interview', applied_at = NOW() WHERE id = $1", job_id)
            request = asyncio.create_task(_set_status(client, token, job_id, "rejected"))
            await _wait_until_blocked(conn)
            await tx.commit()
        r = await request
    assert r.status_code == 200, r.text
    assert r.json()["previous_status"] == "interview" and r.json()["application_status"] == "rejected"


async def test_set_status_response_has_no_sensitive_fields(db):
    job_id = await _analyzed_job("https://jobs.example.com/secret", 87)
    pool = await postgres.get_pool()
    await pool.execute("UPDATE jobs SET error_log = $2 WHERE id = $1", job_id, SECRET_ERROR)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        for status in ("not_relevant", "not_relevant", "pending"):
            r = await _set_status(client, token, job_id, status)
            assert r.status_code == 200, r.text
            assert set(r.json()) == AGENT_JOB_STATUS_FIELDS and r.json()["score"] == 87
            for secret in (SECRET_DESCRIPTION, SECRET_GAP, SECRET_MESSAGE, SECRET_ERROR,
                           "showstoppers"):
                assert secret not in r.text, secret


async def test_set_status_errors(db, monkeypatch):
    url = "https://jobs.example/status/errors"
    job_id = await _new_job(url)
    before = await get_job_by_url(url)
    async with _client() as client:
        token = (await _create_token(client))["token"]
        r = await _set_status(client, token, 99999, "applied")
        assert r.status_code == 404 and r.json()["detail"] == "Job not found"
        for bad in ("hired", "", "APPLIED", None, "ignored"):
            assert (await _set_status(client, token, job_id, bad)).status_code == 422, bad
        assert (await _set_status(client, token, job_id, "applied", note="x" * 501)).status_code == 422
        assert (await _set_status(client, token, job_id, "applied", evidence_date="1/12/2026")).status_code == 422
        no_status = await client.post(f"/agent/v1/jobs/{job_id}/status", headers=_bearer(token), json={"note": "x"})
        assert no_status.status_code == 422
        for bad_id in (0, 2**31, "abc"):
            assert (await _set_status(client, token, bad_id, "applied")).status_code == 422, bad_id
        r = await client.post(f"/agent/v1/jobs/{job_id}/status", json={"status": "applied"})
        assert r.status_code == 401
        monkeypatch.setenv("API_TOKEN", MAIN_TOKEN)
        assert (await _set_status(client, MAIN_TOKEN, job_id, "applied")).status_code == 401
        pool = await postgres.get_pool()
        await pool.execute("UPDATE agent_tokens SET scopes = ARRAY['applications:read', 'jobs:write']")
        assert (await _set_status(client, token, job_id, "applied")).status_code == 403
    assert await get_job_by_url(url) == before


async def test_set_status_works_with_tokens_created_before_jobs_write(db):
    """בלי scope חדש: applications:write קיים בכל טוקן, גם ישן."""
    job_id = await _new_job("https://jobs.example/status/old-token")
    async with _client() as client:
        token = (await _create_token(client))["token"]
        pool = await postgres.get_pool()
        await pool.execute(f"UPDATE agent_tokens SET scopes = {OLD_DEFAULT_SCOPES}")
        assert (await _set_status(client, token, job_id, "not_relevant")).status_code == 200


@pytest.mark.parametrize("target", list(APPLIED_STATUSES))
async def test_update_application_status_between_all_five_statuses(db, target):
    """POST /applications/{id}/status: כל מעבר בין חמשת הסטטוסים, קדימה ואחורה."""
    async with _client() as client:
        token = (await _create_token(client))["token"]
        for source in APPLIED_STATUSES:
            url = f"https://jobs.example/five/{source}"
            job_id = await _job_in_status(url, source)
            r = await client.post(
                f"/agent/v1/applications/{job_id}/status", json={"status": target}, headers=_bearer(token)
            )
            assert r.status_code == 200, (source, r.text)
            assert r.json()["application_status"] == target
            job = await get_job_by_url(url)
            assert job["application_status"] == target
            assert job["is_archived"] is (target in ("rejected", "ghosted")), source


async def test_not_relevant_and_undo_scenario(db):
    """תרחיש הקבלה: שתי משרות מסומנות "לא רלוונטי" ויורדות מהרשימה, אחת חוזרת, והשנייה חסומה ב-/applied."""
    first = await _analyzed_job("https://jobs.example.com/q/1", 75)
    second = await _analyzed_job("https://jobs.example.com/q/2", 65)
    ids = f"{first},{second}"
    async with _client() as client:
        token = (await _create_token(client))["token"]

        async def scores(**params):
            return {j["id"]: j["score"] for j in (await _get_jobs(client, token, **params)).json()}

        assert await scores(ids=ids) == {first: 75, second: 65}
        assert set(await scores(not_applied="true")) == {first, second}
        for job_id in (first, second):
            assert (await _set_status(client, token, job_id, "not_relevant")).status_code == 200
        jobs = (await _get_jobs(client, token, ids=ids)).json()
        assert {(j["application_status"], j["user_action"]) for j in jobs} == {("not_relevant", "ignored")}
        assert await scores(not_applied="true") == {}

        r = await _set_status(client, token, first, "pending")
        assert r.json()["previous_status"] == "not_relevant" and r.json()["user_action"] == "none"
        assert await scores(not_applied="true") == {first: 75}
        assert (await _mark_applied(client, token, second)).status_code == 409
        assert (await _mark_applied(client, token, first)).status_code == 200
