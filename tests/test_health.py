"""
T2 / T12b: השרת לא חשוף ברשת המקומית, ו-/health הציבורי מצומצם.

F1:  השרת האזין על 0.0.0.0 כברירת מחדל, כך שכל מי שברשת המקומית הגיע ל-API (ולקורות החיים).
F17: /health פתוח לכולם והחזיר את טקסט השגיאה של ה-DB, את last_error של ה-workers, פרטי מודלים
     ואת תוקף הטוקן של HireMeTech. הפירוט המלא עבר ל-/api/health (דורש טוקן).
"""
import os
import runpy

import httpx
import pytest
import uvicorn

import server

TOKEN = "s3cret-token-for-tests"
# מחרוזת "סודית" בתוך שגיאת DB מדומה: אסור שתופיע ב-/health הציבורי
DB_SECRET = "password=hunter2 host=db.internal.example"


def _client(headers=None):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server.app), base_url="http://test", headers=headers or {}
    )


class _OkPool:
    async def fetchval(self, query):
        return 1


def _workers_detailed():
    """כמו workers_status() אמיתי: מונים, זמנים, שגיאה אחרונה ומצב המודלים."""
    return {
        "resolver_worker": {"running": True, "jobs": 3, "last_job_at": 1.0, "last_error": "Boom: secret-x"},
        "scrape_worker": {"running": True, "jobs": 0, "last_job_at": None, "last_error": None},
        "ai_worker": {
            "running": True, "jobs": 1, "last_job_at": 2.0, "last_error": None,
            "models": [{"model": "gemini-x", "paused_until": None}],
        },
        "maintenance_worker": {"running": True, "jobs": 0, "last_job_at": None, "last_error": None},
    }


@pytest.fixture
def fake_health(monkeypatch):
    """בלי DB אמיתי ובלי workers אמיתיים: מחליפים את מקורות המידע של /health."""
    monkeypatch.setattr(server, "workers_status", _workers_detailed)
    monkeypatch.setattr(
        server, "hiremetech_token_status",
        lambda: {"configured": True, "expires_at": "2026-12-08T00:00:00+00:00", "expired": False},
    )

    def use_db(ok: bool):
        async def get_pool():
            if not ok:
                raise ConnectionError(DB_SECRET)
            return _OkPool()

        monkeypatch.setattr(server, "get_pool", get_pool)

    return use_db


def _all_keys(obj) -> set:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in _all_keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _all_keys(v)}
    return set()


# --- /health הציבורי ---


async def test_public_health_hides_details_when_the_db_fails(monkeypatch, fake_health):
    monkeypatch.setenv("API_TOKEN", TOKEN)
    fake_health(ok=False)
    async with _client() as client:
        r = await client.get("/health")
    assert r.status_code == 503  # כמו קודם: ה-DB נפל = degraded
    body = r.json()
    assert body["status"] == "degraded"
    assert body["db"] == {"ok": False}
    assert not {"hiremetech_token", "last_error", "error", "models", "jobs"} & _all_keys(body)
    assert "hunter2" not in r.text and "db.internal" not in r.text and "secret-x" not in r.text


async def test_public_health_keeps_what_the_deployer_checks(monkeypatch, fake_health):
    monkeypatch.setenv("API_TOKEN", TOKEN)
    fake_health(ok=True)
    async with _client() as client:
        r = await client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"status", "uptime_seconds", "db", "workers"}
    assert body["status"] == "ok"
    assert isinstance(body["uptime_seconds"], int)
    assert body["db"]["ok"] is True
    assert set(body["db"]) <= {"ok", "latency_ms"}
    assert set(body["workers"]) == set(_workers_detailed())
    assert all(w == {"running": True} for w in body["workers"].values())


async def test_public_health_is_degraded_when_a_worker_died(monkeypatch, fake_health):
    fake_health(ok=True)
    dead = _workers_detailed()
    dead["scrape_worker"]["running"] = False
    monkeypatch.setattr(server, "workers_status", lambda: dead)
    async with _client() as client:
        r = await client.get("/health")
    assert r.status_code == 503
    assert r.json()["workers"]["scrape_worker"] == {"running": False}


# --- /api/health: הפירוט המלא, מאחורי הטוקן ---


async def test_detailed_health_requires_the_token(monkeypatch, fake_health):
    monkeypatch.setenv("API_TOKEN", TOKEN)
    fake_health(ok=True)
    async with _client() as client:
        assert (await client.get("/api/health")).status_code == 401
        r = await client.get("/api/health", headers={"Authorization": "Bearer wrong"})
        assert r.status_code == 401


async def test_detailed_health_with_the_token_has_everything(monkeypatch, fake_health):
    monkeypatch.setenv("API_TOKEN", TOKEN)
    fake_health(ok=False)
    async with _client({"Authorization": f"Bearer {TOKEN}"}) as client:
        r = await client.get("/api/health")
    assert r.status_code == 503  # אותו קוד כמו /health: degraded
    body = r.json()
    assert body["hiremetech_token"]["configured"] is True
    assert body["db"]["ok"] is False and "hunter2" in body["db"]["error"]
    assert body["workers"]["resolver_worker"]["last_error"] == "Boom: secret-x"
    assert body["workers"]["ai_worker"]["models"]
    assert "uptime_seconds" in body and body["status"] == "degraded"


async def test_detailed_health_ok(monkeypatch, fake_health):
    monkeypatch.setenv("API_TOKEN", TOKEN)
    fake_health(ok=True)
    async with _client({"X-API-Key": TOKEN}) as client:
        r = await client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["db"]["ok"] is True and "latency_ms" in body["db"]
    assert "hiremetech_token" in body


# --- F1: על איזו כתובת השרת מאזין ---


@pytest.mark.parametrize(
    "value, expected",
    [(None, "127.0.0.1"), ("", "127.0.0.1"), ("  ", "127.0.0.1"), ("0.0.0.0", "0.0.0.0"), (" ::1 ", "::1")],
)
def test_server_host_defaults_to_localhost(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("HOST", raising=False)
    else:
        monkeypatch.setenv("HOST", value)
    assert server.server_host() == expected


@pytest.mark.parametrize("value, expected", [(None, "127.0.0.1"), ("0.0.0.0", "0.0.0.0")])
def test_running_server_py_directly_uses_the_host(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("HOST", raising=False)
    else:
        monkeypatch.setenv("HOST", value)
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: calls.append(k))
    runpy.run_path(server.__file__, run_name="__main__")
    assert len(calls) == 1 and calls[0]["host"] == expected


def test_run_server_bat_listens_on_localhost_by_default():
    bat_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run_server.bat")
    with open(bat_path, encoding="utf-8") as f:
        bat = f.read()
    assert "--host 0.0.0.0" not in bat
    assert 'set "HOST=127.0.0.1"' in bat  # ברירת המחדל
    assert "--host %HOST%" in bat  # ו-HOST דורס אותה
