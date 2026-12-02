"""
הפרופיל (קורות חיים + הקשר) נשמר ב-DB.
באג (שלב 6): עריכה בלשונית הפרופיל נכתבה לקובץ ב-data/, שנמחק בכל דיפלוי ב-Render.
"""
from datetime import datetime, timezone

import httpx
import pytest

import server
from db.postgres import get_pool
from services import profile_service

pytestmark = pytest.mark.db


@pytest.fixture
def files(tmp_path, monkeypatch):
    resume = tmp_path / "resume.txt"
    context = tmp_path / "context.txt"
    resume.write_text("קורות חיים מקובץ", encoding="utf-8")
    context.write_text("הקשר מקובץ", encoding="utf-8")
    monkeypatch.setattr(profile_service, "RESUME_PATH", str(resume))
    monkeypatch.setattr(profile_service, "CONTEXT_PATH", str(context))
    monkeypatch.setattr(profile_service, "SECRETS_DIR", str(tmp_path / "no-secrets"))
    for var in ("RESUME_TEXT", "RESUME_FILE", "PERSONAL_CONTEXT_TEXT", "PERSONAL_CONTEXT_FILE"):
        monkeypatch.delenv(var, raising=False)
    return resume, context


def _client():
    # ASGITransport לא מריץ lifespan (workers)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test")


async def test_profile_routes_are_mounted_under_api_profile(db, files):
    """באג: profile_routes לא היה מחובר, והדשבורד קיבל 404 על /api/profile/*."""
    async with _client() as client:
        assert (await client.get("/api/profile/resume")).json()["content"] == "קורות חיים מקובץ"
        assert (await client.get("/api/profile/context")).json()["content"] == "הקשר מקובץ"


async def test_first_read_seeds_the_db_and_edits_stay_in_the_db(db, files):
    resume_file, _ = files
    async with _client() as client:
        await client.get("/api/profile/resume")  # seed מהקובץ
        r = await client.post("/api/profile/resume", json={"content": "קורות חיים חדשים"})
        assert r.status_code == 200
        assert (await client.get("/api/profile/resume")).json()["content"] == "קורות חיים חדשים"

    pool = await get_pool()
    assert await pool.fetchval("SELECT content FROM profile WHERE key = 'resume'") == "קורות חיים חדשים"
    # הקובץ לא נגע (בענן הוא בכלל לא קיים / נמחק בדיפלוי)
    assert resume_file.read_text(encoding="utf-8") == "קורות חיים מקובץ"


async def test_edit_survives_a_deploy_without_the_file(db, files):
    resume_file, _ = files
    await profile_service.set_profile("resume", "נשמר ב-DB")
    resume_file.unlink()  # "דיפלוי": הדיסק המקומי נמחק
    assert await profile_service.get_profile("resume") == "נשמר ב-DB"


async def test_seed_order_env_text_then_env_file_then_secret_file(db, files, tmp_path, monkeypatch):
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    (secrets / "personal_context.txt").write_text("הקשר מ-secret file", encoding="utf-8")
    monkeypatch.setattr(profile_service, "SECRETS_DIR", str(secrets))
    assert await profile_service.get_profile("context") == "הקשר מ-secret file"

    other = tmp_path / "cv.txt"
    other.write_text("קורות חיים מ-RESUME_FILE", encoding="utf-8")
    monkeypatch.setenv("RESUME_FILE", str(other))
    monkeypatch.setenv("RESUME_TEXT", "קורות חיים מ-RESUME_TEXT")
    assert await profile_service.get_profile("resume") == "קורות חיים מ-RESUME_TEXT"


async def test_missing_profile_returns_empty(db, files):
    for f in files:
        f.unlink()
    assert await profile_service.get_profile("resume") == ""


# T10: "עודכן לאחרונה" במסך הפרופיל. ה-API מחזיר updated_at (ISO 8601 עם אזור זמן), או null כשאין שורה.

def _parse_iso(value: str) -> datetime:
    # Pydantic כותב UTC עם "Z" (ISO 8601 תקני, ו-Date ב-JS מבין). fromisoformat של Python 3.10 לא מכיר "Z".
    parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    assert parsed.tzinfo is not None, f"updated_at without a time zone: {value}"
    return parsed


async def test_get_returns_null_updated_at_when_nothing_was_saved(db, files):
    for f in files:
        f.unlink()
    async with _client() as client:
        for path in ("/api/profile/resume", "/api/profile/context"):
            assert (await client.get(path)).json() == {"content": "", "updated_at": None}


async def test_get_returns_updated_at_as_iso(db, files):
    async with _client() as client:
        body = (await client.get("/api/profile/context")).json()  # seed מהקובץ = השמירה הראשונה ב-DB
    assert body["content"] == "הקשר מקובץ"
    stored = await (await get_pool()).fetchval("SELECT updated_at FROM profile WHERE key = 'context'")
    assert _parse_iso(body["updated_at"]) == stored


@pytest.mark.parametrize("key", ["resume", "context"])
async def test_save_updates_updated_at_and_returns_it(db, files, key):
    pool = await get_pool()
    await profile_service.set_profile(key, "גרסה ישנה")
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    await pool.execute("UPDATE profile SET updated_at = $1 WHERE key = $2", old, key)

    async with _client() as client:
        r = await client.post(f"/api/profile/{key}", json={"content": "גרסה חדשה"})
        assert r.status_code == 200
        saved_at = _parse_iso(r.json()["updated_at"])
        got = (await client.get(f"/api/profile/{key}")).json()

    assert saved_at > old
    assert got["content"] == "גרסה חדשה"
    assert _parse_iso(got["updated_at"]) == saved_at
    assert await pool.fetchval("SELECT updated_at FROM profile WHERE key = $1", key) == saved_at


async def test_saving_the_same_content_still_updates_updated_at(db, files):
    """כל שמירה מעדכנת, גם בלי שינוי בתוכן (המשתמש רואה מתי לחץ "שמירה" לאחרונה)."""
    pool = await get_pool()
    await profile_service.set_profile("resume", "זהה")
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    await pool.execute("UPDATE profile SET updated_at = $1 WHERE key = 'resume'", old)
    await profile_service.set_profile("resume", "זהה")
    assert await pool.fetchval("SELECT updated_at FROM profile WHERE key = 'resume'") > old


@pytest.mark.parametrize("path,func", [("resume", "update_resume_content"), ("context", "update_context_content")])
async def test_save_error_does_not_leak_exception_text(db, files, monkeypatch, path, func):
    """F25: detail=str(e) שלח ללקוח טקסט של שגיאת DB. עכשיו הודעה קבועה, והפרטים רק בלוג."""
    secret = "password=hunter2 host=db.internal.example"

    async def boom(_content):
        raise RuntimeError(secret)

    from routes import profile_routes

    monkeypatch.setattr(profile_routes, func, boom)
    async with _client() as client:
        r = await client.post(f"/api/profile/{path}", json={"content": "x"})
    assert r.status_code == 500
    assert secret not in r.text
    assert r.json()["detail"] == "שמירת הפרופיל נכשלה"