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
    """אין delete ואין גישה לפרופיל דרך /agent/v1. instructions ו-openapi.json פתוחים (T40). intake: רק POST /jobs (T43)."""
    agent_paths = {
        (m, r.path) for r in server.app.routes if getattr(r, "path", "").startswith("/agent/")
        for m in getattr(r, "methods", ())
    }
    assert agent_paths == {
        ("GET", "/agent/v1/applications"),
        ("GET", "/agent/v1/application-statuses"),
        ("POST", "/agent/v1/applications/{job_id}/status"),
        ("POST", "/agent/v1/jobs"),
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
    for model in ("AgentStatusUpdate", "AgentJobsSubmit"):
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
        "found_by",
        "applied_at",
        "401",
        "403",
        "404",
        "422",
        "429",
    ):
        assert needle in body, needle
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
        assert len(protected) == 4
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
