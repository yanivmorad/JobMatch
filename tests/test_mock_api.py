"""בדיקות ל-scripts/mock_api.py (שרת ה-API המדומה של הדשבורד). הרמטי: בלי DB ובלי רשת."""
import re
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import mock_api  # noqa: E402

TASK_SERVICE = ROOT / "dashboard" / "src" / "services" / "taskService.js"
JOB_STATUS_JS = ROOT / "dashboard" / "src" / "constants" / "jobStatus.js"


@pytest.fixture
def client():
    mock_api._seed()
    return TestClient(mock_api.app)


def _service_calls():
    """(method, path) לכל קריאה ב-taskService.js: apiClient.get('/x'), post(`/jobs/${id}/x`) וכו'."""
    src = TASK_SERVICE.read_text(encoding="utf-8")
    calls = re.findall(r"apiClient\.(get|post|delete|put|patch)\(\s*[`'\"]([^`'\"]+)[`'\"]", src)
    assert calls, "הפרסר לא מצא קריאות ב-taskService.js"
    return [(m.upper(), re.sub(r"\$\{[^}]*\}", "1", p)) for m, p in calls]


def test_every_task_service_route_exists_in_mock(client):
    # נתיב חדש ב-taskService.js בלי מוק -> הבדיקה נכשלת
    served = {(m, r.path) for r in mock_api.app.routes for m in getattr(r, "methods", ())}
    missing = []
    for method, path in _service_calls():
        full = "/api" + path
        if (method, full) not in served and not any(m == method and re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", s), full)
                                                     for m, s in served):
            missing.append((method, full))
    assert not missing, f"נתיבים ב-taskService.js בלי מוק: {missing}"


def test_seed_covers_every_job_status(client):
    from_js = set(re.findall(r"'([A-Z_]+)'", JOB_STATUS_JS.read_text(encoding="utf-8").split("PIPELINE_STATUS_LABELS")[1]))
    seeded = {j["status"] for j in client.get("/api/results").json()}
    assert from_js <= seeded, f"סטטוסים בלי נתוני דוגמה: {from_js - seeded}"


def test_list_is_light_and_detail_is_full(client):
    jobs = client.get("/api/results").json()
    assert all("full_description" not in j and "formatted_message" not in j for j in jobs)
    done = next(j for j in jobs if j["status"] == "COMPLETED")
    full = client.get(f"/api/jobs/{done['id']}").json()
    assert full["full_description"] and full["formatted_message"] and "suitability_score" in full
    assert client.get("/api/jobs/99999").status_code == 404
    assert "counts" in client.get("/api/jobs/queue").json()


def test_paste_to_list_to_mark_flow(client):
    text = "משרה מעניינת https://example-jobs.test/jobs/9001 ועוד https://news.example.org/article"
    preview = client.post("/api/jobs/extract-links", json={"text": text}).json()
    assert preview["jobs"] == ["https://example-jobs.test/jobs/9001"] and len(preview["ignored"]) == 1

    added = client.post("/api/jobs/raw", json={"text": text}).json()
    assert added["added"] == 1 and added["added_jobs"][0]["url"] == "https://example-jobs.test/jobs/9001"
    job_id = added["added_jobs"][0]["id"]
    assert any(j["id"] == job_id for j in client.get("/api/results").json())

    # הדבקה חוזרת של אותו קישור: נספר כדילוג, וקישור בודד -> 409
    assert client.post("/api/jobs/raw", json={"text": text}).json()["skipped"] == 1
    assert client.post("/api/jobs/url", json={"urls": ["https://example-jobs.test/jobs/9001"]}).status_code == 409

    # המשרה מתקדמת לבד עד "מנותחת"
    mock_api.JOBS[job_id]["_anim_t0"] = time.time() - 60
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "COMPLETED"

    url = "https://example-jobs.test/jobs/9001"
    assert client.post("/api/jobs/action", json={"url": url, "action": "applied"}).status_code == 200
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["application_status"] == "applied" and job["is_archived"] and job["applied_at"]
    assert client.post("/api/jobs/application-status", json={"url": url, "status": "interview"}).status_code == 200
    assert client.delete("/api/jobs", params={"url": url}).json()["deleted"] == 1
    assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_failed_job_retry_and_profile(client):
    failed = next(j for j in client.get("/api/results").json() if j["status"] == "FAILED_SCRAPE")
    assert client.post("/api/jobs/retry", params={"url": failed["url"]}).json()["status"] == "NEW"
    mock_api.JOBS[failed["id"]]["_anim_t0"] = time.time() - 60
    assert client.get(f"/api/jobs/{failed['id']}").json()["status"] == "COMPLETED"

    assert client.post("/api/profile/resume", json={"content": "חדש"}).json()["updated_at"]
    assert client.get("/api/profile/resume").json()["content"] == "חדש"
    assert client.get("/health").json()["status"] == "ok"


def test_agent_tokens_and_agent_note(client):
    """T37: ניהול טוקני סוכן במוק, ומשרה אחת בנתוני הדוגמה עם הערה מהסוכן."""
    created = client.post("/api/agent-tokens", json={"name": "Manus"}).json()
    assert created["token"].startswith("jmag_") and created["token_prefix"] == created["token"][:8]
    listed = client.get("/api/agent-tokens").json()
    assert [t["id"] for t in listed] == [created["id"]] and "token" not in listed[0]
    assert client.delete(f"/api/agent-tokens/{created['id']}").status_code == 200
    assert client.get("/api/agent-tokens").json()[0]["revoked_at"]
    assert client.delete("/api/agent-tokens/999").status_code == 404

    jobs = client.get("/api/results").json()
    assert all("agent_note" in j and "agent_updated_at" in j and "agent_reason" in j for j in jobs)
    assert any(j["agent_note"] and j["agent_updated_at"] for j in jobs)
    assert any(j["agent_reason"] for j in jobs)  # T44: משרה שהסוכן שלח, עם ההסבר שלו


def test_agent_submit_jobs(client):
    """T43: POST /agent/v1/jobs במוק: source=agent, הערת סוכן רק על משרות שנוספו, 401 / 422 בלי להוסיף."""
    headers = {"Authorization": "Bearer jmag_mock"}
    text = "https://jobs.example-new.test/a https://example-jobs.test/jobs/1001 https://news.example/x"
    assert client.post("/agent/v1/jobs", json={"text": text}).status_code == 401
    r = client.post("/agent/v1/jobs", json={"text": text, "found_by": "agent", "note": "מתאים"}, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert [j["url"] for j in body["added"]] == ["https://jobs.example-new.test/a"]
    assert [j["url"] for j in body["existing"]] == ["https://example-jobs.test/jobs/1001"]
    assert [i["url"] for i in body["ignored"]] == ["https://news.example/x"]
    assert body["remaining_today"] == 48  # משרה אחת מהסוכן בנתוני הדוגמה + אחת עכשיו
    added = mock_api.JOBS[body["added"][0]["id"]]
    assert added["source"] == "agent" and added["agent_reason"] == "נמצאה ע״י הסוכן: מתאים"
    assert added["agent_note"] is None  # T44: ההסבר לא נכנס להערת עדכון הסטטוס
    assert mock_api.JOBS[body["existing"][0]["id"]]["agent_reason"] is None
    # פעולה ידנית לא מוחקת את ההסבר (T44)
    url = body["added"][0]["url"]
    assert client.post("/api/jobs/action", json={"url": url, "action": "applied"}).status_code == 200
    assert client.post("/api/jobs/application-status", json={"url": url, "status": "interview"}).status_code == 200
    assert mock_api.JOBS[body["added"][0]["id"]]["agent_reason"] == "נמצאה ע״י הסוכן: מתאים"

    many = " ".join(f"https://jobs.example-new.test/{i}" for i in range(21))
    assert client.post("/agent/v1/jobs", json={"text": many}, headers=headers).status_code == 422
    assert "/agent/v1/jobs" in client.get("/agent/v1/openapi.json").json()["paths"]


def test_agent_list_jobs(client):
    """T45: GET /agent/v1/jobs במוק: אותם שדות כמו בשרת, בלי תיאור וניתוח מלא, עם הסינונים."""
    headers = {"Authorization": "Bearer jmag_mock"}
    assert client.get("/agent/v1/jobs").status_code == 401
    r = client.get("/agent/v1/jobs", headers=headers)
    assert r.status_code == 200, r.text
    jobs = r.json()
    assert len(jobs) == len(mock_api.JOBS)
    assert set(jobs[0]) == {
        "id", "title", "company", "url", "status", "score", "recommendation", "summary", "applied",
        "application_status", "user_action", "sent_by_agent", "agent_reason", "created_at", "analyzed_at",
        "origin", "approved_by_user",
    }
    assert "full_description" not in r.text and "gap_analysis" not in r.text and "error_log" not in r.text
    assert [j["created_at"] for j in jobs] == sorted((j["created_at"] for j in jobs), reverse=True)

    worth = client.get(
        "/agent/v1/jobs", params={"sent_by_agent": "true", "min_score": 80, "not_applied": "true"}, headers=headers
    ).json()
    assert [j["url"] for j in worth] == ["https://example-jobs.test/jobs/1009"]
    assert worth[0]["score"] == 88 and worth[0]["recommendation"] == "להגיש" and worth[0]["agent_reason"]

    found = client.get("/agent/v1/jobs", params={"origin": "discovery"}, headers=headers).json()
    assert found and {j["approved_by_user"] for j in found} == {True, False}

    one = client.get("/agent/v1/jobs", params={"ids": f"{worth[0]['id']}"}, headers=headers).json()
    assert [j["id"] for j in one] == [worth[0]["id"]]
    assert client.get("/agent/v1/jobs", params={"ids": "1,x"}, headers=headers).status_code == 422
    assert client.get("/agent/v1/jobs", params={"limit": 201}, headers=headers).status_code == 422
    assert len(client.get("/agent/v1/jobs", params={"limit": 2}, headers=headers).json()) == 2
    assert "get" in client.get("/agent/v1/openapi.json").json()["paths"]["/agent/v1/jobs"]


def test_application_memory_matches_the_server_contract(client):
    """T58: events במשרה בודדת, סיכום ההגשות באותו מבנה כמו בשרת, וניקוי הארכיון ששומר הגשות."""
    jobs = client.get("/api/results").json()
    assert all("events" not in j for j in jobs)
    interview = next(j for j in jobs if j["application_status"] == "interview")
    events = client.get(f"/api/jobs/{interview['id']}").json()["events"]
    assert [e["to_status"] for e in events] == ["applied", "phone_screen", "interview"]
    assert set(events[0]) == {"from_status", "to_status", "score", "source", "created_at"}

    stats = client.get("/api/applications/stats").json()
    assert set(stats) == {
        "total", "open", "no_response", "rejected", "reached_phone_screen", "reached_interview", "last_30_days",
        "median_days_to_response", "by_score", "by_source",
    }
    group = {"total", "responded_positive", "rejected", "no_response"}
    assert [b["band"] for b in stats["by_score"]] == ["80+", "60-79", "<60", "unknown"]
    assert all(set(b) == {"band", *group} for b in stats["by_score"])
    assert stats["by_source"] and all(set(b) == {"source", *group} for b in stats["by_source"])
    # הנתונים הבדויים מכסים כל מצב שהמסך צריך להציג
    assert all(stats[k] for k in ("open", "no_response", "rejected", "reached_interview", "median_days_to_response"))
    assert stats["total"] == stats["open"] + stats["no_response"] + stats["rejected"]
    assert stats["total"] == sum(b["total"] for b in stats["by_score"]) == sum(b["total"] for b in stats["by_source"])

    assert client.delete("/api/history").json()["deleted"] >= 1
    assert client.get("/api/applications/stats").json() == stats


def test_discovery_mock_matches_the_server_contract(client):
    """T61: כל תשובה של המוק מתאימה למודלים של השרת, בלי שדה חסר או מיותר, ומכסה כל מצב שהמסך מציג."""
    from models import discovery_models as m

    def check(model, data):
        assert set(data) == set(model.model_fields), model.__name__
        model.model_validate(data)

    data = client.get("/api/discovery").json()
    check(m.DiscoveryOverview, data)
    check(m.DiscoverySettings, data["settings"])
    check(m.DiscoveryRun, data["last_run"])
    for company in data["companies"]:
        check(m.TrackedCompany, company)
    for role in data["roles"]:
        check(m.DiscoveryRole, role)
    assert {r["tier"] for r in data["roles"]} == {"core", "adjacent", "stretch"}
    assert any(c["last_error"] for c in data["companies"]) and not all(c["active"] for c in data["companies"])

    suggestions = client.get("/api/discovery/suggestions").json()
    check(m.CompanySuggestions, suggestions)
    [check(m.SuggestedCompany, c) for c in suggestions["from_jobs"]]
    [check(m.StarterCompany, c) for c in suggestions["starter"]]

    picks = client.get("/api/discovery/picks", params={"include_skipped": True}).json()
    for pick in picks:
        check(m.DiscoveryPick, pick)
        if pick["job"]:
            check(m.PickJob, pick["job"])
    assert {p["skip_reason"] for p in picks} == {None, *m.SkipReason.__args__}
    selected = client.get("/api/discovery/picks").json()
    assert selected and all(p["state"] == "selected" for p in selected)
    assert any(p["job"] is None for p in selected) and any(p["agent_apply_approved"] for p in selected)


def test_discovery_mock_flow(client):
    settings = client.put("/api/discovery/settings", json={"daily_limit": 3}).json()
    assert settings["daily_limit"] == 3 and settings["include"]
    assert client.put("/api/discovery/settings", json={"roles": ["לא קיים"]}).status_code == 422
    assert client.put("/api/discovery/settings", json={"enabled": None}).status_code == 422

    added = client.post("/api/discovery/companies", json={"url": "https://boards.greenhouse.io/acme/jobs/1"})
    assert added.status_code == 200 and added.json()["name"] == "acme"
    assert client.post("/api/discovery/companies", json={"url": "https://boards.greenhouse.io/acme"}).status_code == 409
    assert client.post("/api/discovery/companies", json={"url": "https://acme.example/careers"}).status_code == 422
    path = f"/api/discovery/companies/{added.json()['id']}"
    assert client.patch(path, json={"active": False}).json()["active"] is False
    assert client.delete(path).status_code == 200 and client.delete(path).status_code == 404

    assert client.post("/api/discovery/run").status_code == 202
    assert client.get("/api/discovery").json()["running"] is True
    assert client.post("/api/discovery/run").status_code == 409
    assert client.post("/api/discovery/roles").json()["roles"]

    job_id = next(p["job"]["id"] for p in client.get("/api/discovery/picks").json() if p["job"])
    assert client.post(f"/api/jobs/{job_id}/agent-approval", json={"approved": True}).json()["agent_apply_approved"] is True
    assert client.post("/api/jobs/99999/agent-approval", json={"approved": True}).status_code == 404
