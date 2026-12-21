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
    assert all("agent_note" in j and "agent_updated_at" in j for j in jobs)
    assert any(j["agent_note"] and j["agent_updated_at"] for j in jobs)
