"""
T55: GET /agent/v1/queue - הסוכן יודע אם הניתוח הסתיים ומתי לבדוק שוב, בלי לקבל ציונים או שגיאות פנימיות.
"""
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import server
from db import postgres
from db.jobs_repository import AGENT_IN_PROGRESS_STATUSES, add_new_job, finish_analysis
from routes import agent_routes
from routes.agent_routes import (
    AFTER_LONG_PAUSE_SECONDS,
    ESTIMATED_SECONDS_PER_JOB,
    MAX_CHECK_SECONDS,
    MIN_CHECK_SECONDS,
    next_check_seconds,
)
from workers.rate_limiter import FALLBACK_AFTER_SECONDS

NOW = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
QUEUE_FIELDS = {
    "all_done", "in_progress", "final", "provisional", "failed", "duplicate", "in_progress_ids", "missing_ids",
    "jobs_ahead", "ai_paused_until", "next_check_in_seconds", "next_check_at",
}
SECRET = "SECRET-INTERNAL-TEXT"


# --- next_check_seconds (בלי DB) ---


def _pause(seconds):
    return NOW + timedelta(seconds=seconds)


@pytest.mark.parametrize("jobs, expected", [
    (0, MIN_CHECK_SECONDS), (1, MIN_CHECK_SECONDS), (2, 120), (3, 180), (9, 540), (10, 600), (11, MAX_CHECK_SECONDS),
    (500, MAX_CHECK_SECONDS),
])
def test_estimate_by_queue_length_within_limits(jobs, expected):
    assert next_check_seconds(jobs, None, False, NOW) == expected
    assert next_check_seconds(jobs, None, True, NOW) == expected


def test_limits_keep_the_free_service_awake():
    assert ESTIMATED_SECONDS_PER_JOB == 60 and MIN_CHECK_SECONDS == 120 and MAX_CHECK_SECONDS == 600
    assert MAX_CHECK_SECONDS < 15 * 60  # Render Free נרדם אחרי 15 דקות בלי בקשות


@pytest.mark.parametrize("all_waiting", [True, False])
@pytest.mark.parametrize("pause, expected", [
    (1, 120), (100, 160), (540, 600), (900, 600), (FALLBACK_AFTER_SECONDS - 1, 600), (FALLBACK_AFTER_SECONDS, 600),
])
def test_short_ai_pause_never_exceeds_the_cap(pause, expected, all_waiting):
    """עד שעה: גם כשהכל מחכה ל-AI לא נותנים לשירות להירדם (שעון המעבר למודל הגיבוי בזיכרון)."""
    assert next_check_seconds(1, _pause(pause), all_waiting, NOW) == expected


@pytest.mark.parametrize("pause", [FALLBACK_AFTER_SECONDS + 1, 5 * 3600, 23 * 3600])
def test_long_ai_pause(pause):
    # כל המשרות מחכות ל-AI: חוזרים מעט אחרי סוף ההמתנה, בלי קשר לאורך התור
    assert next_check_seconds(1, _pause(pause), True, NOW) == pause + AFTER_LONG_PAUSE_SECONDS
    assert next_check_seconds(300, _pause(pause), True, NOW) == pause + AFTER_LONG_PAUSE_SECONDS
    # חלק עוד לפני ה-AI: הפענוח והסריקה צריכים שירות ער
    assert next_check_seconds(1, _pause(pause), False, NOW) == MAX_CHECK_SECONDS


@pytest.mark.parametrize("pause", [-86400, -1, 0])
def test_pause_that_already_ended_is_ignored(pause):
    assert next_check_seconds(1, _pause(pause), True, NOW) == MIN_CHECK_SECONDS
    assert next_check_seconds(4, _pause(pause), True, NOW) == 240


def test_fraction_of_a_second_is_rounded_up():
    pause = NOW + timedelta(hours=2, milliseconds=1)
    assert next_check_seconds(1, pause, True, NOW) == 7201 + AFTER_LONG_PAUSE_SECONDS


# --- HTTP (דורש DB) ---


@pytest.fixture
def ai(monkeypatch):
    """מצב ה-AI. ברירת מחדל: אין המתנה."""
    state = {"paused_until": None, "reason": None}
    monkeypatch.setattr(agent_routes, "ai_availability", lambda: dict(state))
    monkeypatch.delenv("API_TOKEN", raising=False)
    return state


@pytest.fixture
async def client(db, ai):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test") as c:
        token = (await c.post("/api/agent-tokens", json={"name": "Manus"})).json()["token"]
        c.headers["Authorization"] = f"Bearer {token}"
        yield c


async def _job(name, status="WAITING_FOR_AI", age_minutes=0, score=None, provisional=False):
    """משרה בסטטוס נתון, שנוצרה לפני age_minutes. score: יש לה ניתוח שמור."""
    job_id = await add_new_job(f"https://jobs.example.com/q/{name}", source="agent")
    pool = await postgres.get_pool()
    if score is not None:
        await pool.execute("UPDATE jobs SET status = 'ANALYZING' WHERE id = $1", job_id)
        await finish_analysis(job_id, {
            "suitability_score": score, "provisional": provisional, "job_summary_hebrew": SECRET,
            "company": SECRET, "job_title": SECRET,
        })
    await pool.execute(
        "UPDATE jobs SET status = $2, created_at = NOW() - make_interval(mins => $3), error_log = $4, "
        "full_description = $4 WHERE id = $1", job_id, status, age_minutes, SECRET,
    )
    return job_id


async def _queue(client, *ids):
    r = await client.get("/agent/v1/queue", params={"ids": ",".join(map(str, ids))} if ids else {})
    assert r.status_code == 200, r.text
    assert set(r.json()) == QUEUE_FIELDS
    assert SECRET not in r.text
    return r.json()


@pytest.mark.db
async def test_queue_auth(client, monkeypatch):
    assert (await client.get("/agent/v1/queue", headers={"Authorization": ""})).status_code == 401
    assert (await client.get("/agent/v1/queue", headers={"Authorization": "Bearer jmag_wrong"})).status_code == 401
    pool = await postgres.get_pool()
    await pool.execute("UPDATE agent_tokens SET scopes = ARRAY['applications:read', 'applications:write']")
    r = await client.get("/agent/v1/queue")
    assert r.status_code == 403 and "jobs:write" in r.json()["detail"]


@pytest.mark.db
@pytest.mark.parametrize("ids", ["", "abc", "1,,2", "0", "-3", "2147483648", ",".join(map(str, range(1, 52)))])
async def test_queue_invalid_ids_is_422(client, ids):
    assert (await client.get("/agent/v1/queue", params={"ids": ids})).status_code == 422


@pytest.mark.db
async def test_everything_done(client):
    """provisional, failed ו-duplicate לא ישתנו לבד: נחשבים גמורים. משרות אחרות בתור לא משנות."""
    ids = [
        await _job("final", "COMPLETED", score=80), await _job("prov", "COMPLETED", score=90, provisional=True),
        await _job("noscore", "COMPLETED"), await _job("scrape", "FAILED_SCRAPE"), await _job("nodata", "NO_DATA"),
        await _job("dup", "DUPLICATE"),
    ]
    await _job("other", age_minutes=60)
    q = await _queue(client, *ids)
    assert q == {
        "all_done": True, "in_progress": 0, "final": 1, "provisional": 1, "failed": 3, "duplicate": 1,
        "in_progress_ids": [], "missing_ids": [], "jobs_ahead": 0, "ai_paused_until": None,
        "next_check_in_seconds": None, "next_check_at": None,
    }


@pytest.mark.db
@pytest.mark.parametrize("status", AGENT_IN_PROGRESS_STATUSES)
async def test_job_in_any_stage_is_not_done(client, status):
    """כולל ניתוח חוזר, כשציון ישן עוד שמור."""
    done = await _job("done", "COMPLETED", score=70)
    again = await _job("again", status, score=95)
    before = datetime.now(timezone.utc)
    q = await _queue(client, done, again)
    assert q["all_done"] is False and q["in_progress"] == 1 and q["in_progress_ids"] == [again]
    assert q["final"] == 1 and q["next_check_in_seconds"] == MIN_CHECK_SECONDS
    at = datetime.fromisoformat(q["next_check_at"])
    assert before + timedelta(seconds=119) <= at <= datetime.now(timezone.utc) + timedelta(seconds=121)


@pytest.mark.db
async def test_missing_ids(client):
    job = await _job("exists")
    q = await _queue(client, 999999, job, 888888, 999999)
    assert q["missing_ids"] == [999999, 888888] and q["in_progress"] == 1 and q["all_done"] is False
    only_missing = await _queue(client, 999999)  # משרה שנמחקה לא משאירה את הסוכן מחכה לנצח
    assert only_missing["all_done"] is True and only_missing["missing_ids"] == [999999]


@pytest.mark.db
async def test_jobs_ahead_counts_only_older_jobs_in_progress(client):
    for i in range(3):
        await _job(f"older{i}", ["PENDING_RESOLVE", "SCRAPING", "WAITING_FOR_AI"][i], age_minutes=60 + i)
    await _job("older_done", "COMPLETED", age_minutes=70, score=50)
    await _job("older_failed", "FAILED_RESOLVE", age_minutes=70)
    first = await _job("first", age_minutes=30)
    await _job("between", age_minutes=20)
    last = await _job("last", age_minutes=10)
    mine_done = await _job("mine_done", "COMPLETED", age_minutes=1, score=50)
    await _job("newer", age_minutes=5)

    q = await _queue(client, last, first, mine_done)
    assert q["jobs_ahead"] == 4  # 3 ישנות, ו-between שלפני האחרונה המבוקשת. לא newer
    assert q["in_progress_ids"] == [first, last]
    assert q["next_check_in_seconds"] == (4 + 2) * ESTIMATED_SECONDS_PER_JOB
    assert (await _queue(client, first))["jobs_ahead"] == 3


@pytest.mark.db
async def test_whole_queue_without_ids(client):
    assert (await _queue(client))["all_done"] is True
    await _job("done", "COMPLETED", score=80)
    ids = [await _job(f"w{i}", age_minutes=100 - i) for i in range(55)]
    q = await _queue(client)
    assert q["all_done"] is False and q["in_progress"] == 55 and q["in_progress_ids"] == ids[:50]
    assert q["final"] is None and q["provisional"] is None and q["failed"] is None and q["duplicate"] is None
    assert q["jobs_ahead"] == 0 and q["missing_ids"] == [] and q["next_check_in_seconds"] == MAX_CHECK_SECONDS


@pytest.mark.db
async def test_short_and_long_ai_pause(client, ai):
    waiting, scraping = await _job("waiting"), await _job("scraping", "WAITING_FOR_SCRAPE")
    done = await _job("done", "COMPLETED", score=80)
    ai["reason"] = SECRET  # שגיאה פנימית: _queue בודק שהיא לא בתשובה

    short = datetime.now(timezone.utc) + timedelta(minutes=40)
    ai["paused_until"] = short.isoformat()
    q = await _queue(client, waiting, done)
    assert datetime.fromisoformat(q["ai_paused_until"]) == short
    assert q["next_check_in_seconds"] == MAX_CHECK_SECONDS

    long = datetime.now(timezone.utc) + timedelta(hours=9)
    ai["paused_until"] = long.isoformat()
    q = await _queue(client, waiting, done)
    after = (datetime.fromisoformat(q["next_check_at"]) - long).total_seconds()
    assert AFTER_LONG_PAUSE_SECONDS <= after <= AFTER_LONG_PAUSE_SECONDS + 1
    assert (await _queue(client, waiting, scraping))["next_check_in_seconds"] == MAX_CHECK_SECONDS

    q = await _queue(client, done)
    assert q["all_done"] is True and q["next_check_in_seconds"] is None and q["next_check_at"] is None
