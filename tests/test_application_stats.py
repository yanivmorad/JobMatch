"""T58: GET /api/applications/stats - מה קרה עם כל מה שהוגש (מתוך application_events והסטטוס הנוכחי)."""
import json

import httpx
import pytest

import server
from db import jobs_repository as repo
from db import postgres

pytestmark = pytest.mark.db

ZERO = {"total": 0, "responded_positive": 0, "rejected": 0, "no_response": 0}


async def _stats() -> dict:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test") as client:
        r = await client.get("/api/applications/stats")
    assert r.status_code == 200, r.text
    return r.json()


async def _application(raw_conn, name: str, *steps, score=None, source="web") -> int:
    """
    משרה שעברה את steps לפי הסדר: (סטטוס, לפני כמה ימים). השינויים עצמם דרך ה-repository, ורק הזמנים מוזזים אחורה.
    """
    url = f"https://jobs.example.com/{name}"
    job_id = await repo.add_new_job(url, source=source)
    if score is not None:
        await raw_conn.execute(
            "UPDATE jobs SET analysis_result = $2::jsonb WHERE id = $1", job_id, json.dumps({"suitability_score": score})
        )
    for status, days_ago in steps:
        await repo.update_application_status(url, repo.ApplicationStatus(status))
        await raw_conn.execute(
            """
            UPDATE application_events SET created_at = NOW() - make_interval(days => $2)
            WHERE id = (SELECT MAX(id) FROM application_events WHERE job_id = $1)
            """,
            job_id, days_ago,
        )
        if status == "applied":
            await raw_conn.execute(
                "UPDATE jobs SET applied_at = NOW() - make_interval(days => $2) WHERE id = $1", job_id, days_ago
            )
    return job_id


async def test_no_applications(db):
    await repo.add_new_job("https://jobs.example.com/pending")
    assert await _stats() == {
        "total": 0, "open": 0, "no_response": 0, "rejected": 0, "reached_phone_screen": 0, "reached_interview": 0,
        "last_30_days": 0, "median_days_to_response": None,
        "by_score": [{"band": b, **ZERO} for b in ("80+", "60-79", "<60", "unknown")],
        "by_source": [],
    }


async def test_summary_of_applications(db, raw_conn):
    # דחייה אחרי ראיון: גם "הגיעה לראיון" וגם דחייה. התגובה הראשונה אחרי 4 ימים
    await _application(raw_conn, "a", ("applied", 50), ("phone_screen", 46), ("interview", 40), ("rejected", 30), score=80)
    await _application(raw_conn, "b", ("applied", 10), ("interview", 3), score=79, source="agent")  # 7 ימים
    await _application(raw_conn, "c", ("applied", 60), ("ghosted", 30), score=59)
    await _application(raw_conn, "d", ("applied", 70), ("ghosted", 40), ("rejected", 10), score=95)  # 60 ימים
    await _application(raw_conn, "e", ("applied", 2), source="agent")  # הוגשה בלי ציון
    # לא נספרות: לא הוגשה, "לא רלוונטי", ו"הגשתי" שבוטל
    await _application(raw_conn, "f", score=90)
    await _application(raw_conn, "g", ("not_relevant", 1), score=90)
    await _application(raw_conn, "h", ("applied", 5), ("interview", 4), ("pending", 3), score=90)

    assert await _stats() == {
        "total": 5, "open": 2, "no_response": 1, "rejected": 2, "reached_phone_screen": 1, "reached_interview": 2,
        "last_30_days": 2, "median_days_to_response": 7.0,
        "by_score": [
            {"band": "80+", "total": 2, "responded_positive": 1, "rejected": 2, "no_response": 0},
            {"band": "60-79", "total": 1, "responded_positive": 1, "rejected": 0, "no_response": 0},
            {"band": "<60", "total": 1, "responded_positive": 0, "rejected": 0, "no_response": 1},
            {"band": "unknown", "total": 1, "responded_positive": 0, "rejected": 0, "no_response": 0},
        ],
        "by_source": [
            {"source": "web", "total": 3, "responded_positive": 1, "rejected": 2, "no_response": 1},
            {"source": "agent", "total": 2, "responded_positive": 1, "rejected": 0, "no_response": 0},
        ],
    }


async def test_score_is_the_one_at_submission(db, raw_conn):
    """ניתוח חוזר אחרי ההגשה (או לפני הדחייה) לא מעביר את ההגשה לקבוצת ציון אחרת."""
    job_id = await _application(raw_conn, "a", ("applied", 5), score=85)
    await raw_conn.execute("UPDATE jobs SET analysis_result = '{\"suitability_score\": 40}' WHERE id = $1", job_id)
    await repo.agent_set_job_status(job_id, repo.ApplicationStatus.REJECTED)
    assert {b["band"]: b["total"] for b in (await _stats())["by_score"] if b["total"]} == {"80+": 1}


async def test_reapplying_after_undo_starts_over(db, raw_conn):
    """"הגשתי" שבוטל ואז הגשה אמיתית: הראיון, הציון והזמנים מלפני הביטול לא שייכים להגשה החדשה."""
    await _application(
        raw_conn, "a", ("applied", 40), ("interview", 39), ("pending", 38), ("applied", 6), ("rejected", 4), score=70)
    stats = await _stats()
    assert (stats["reached_interview"], stats["rejected"], stats["median_days_to_response"]) == (0, 1, 2.0)


async def test_median_ignores_estimated_and_unknown_submission_times(db, raw_conn):
    backfilled = await _application(raw_conn, "a", ("applied", 90), ("rejected", 80))
    await raw_conn.execute("UPDATE application_events SET source = 'backfill' WHERE job_id = $1", backfilled)
    # ההגשה מ-backfill והדחייה אמיתית: זמן ההגשה עדיין משוער
    half = await _application(raw_conn, "b", ("applied", 90), ("rejected", 80))
    await raw_conn.execute(
        "UPDATE application_events SET source = 'backfill' WHERE job_id = $1 AND to_status = 'applied'", half)
    await _application(raw_conn, "c", ("rejected", 5))  # סומנה ישר כדחייה: לא ידוע מתי הוגשה
    stats = await _stats()
    assert (stats["total"], stats["rejected"], stats["median_days_to_response"]) == (3, 3, None)

    await _application(raw_conn, "d", ("applied", 9), ("rejected", 6))
    await _application(raw_conn, "e", ("applied", 9), ("rejected", 2))
    assert (await _stats())["median_days_to_response"] == 5.0


async def test_backfilled_applications_count_in_everything_but_the_median(empty_db, raw_conn):
    """מהרגע הראשון אחרי הדיפלוי: ההגשות הקיימות בסיכום, לפי הציון והסטטוס הנוכחיים."""
    await postgres.get_pool()
    await postgres.close_pool()
    await raw_conn.execute("DROP TABLE application_events; DROP FUNCTION log_application_event() CASCADE;")
    await raw_conn.execute(
        """
        INSERT INTO jobs (url, source_url, source, application_status, applied_at, analysis_result) VALUES
            ('u1', 'u1', 'web', 'interview', NOW() - INTERVAL '10 days', '{"suitability_score": 88}'),
            ('u2', 'u2', NULL, 'rejected', NOW() - INTERVAL '40 days', NULL)
        """
    )
    stats = await _stats()
    assert (stats["total"], stats["open"], stats["rejected"], stats["reached_interview"]) == (2, 1, 1, 1)
    assert (stats["last_30_days"], stats["median_days_to_response"]) == (1, None)
    assert [b["total"] for b in stats["by_score"]] == [1, 0, 0, 1]
    assert {s["source"]: s["total"] for s in stats["by_source"]} == {"web": 1, "unknown": 1}


async def test_stats_require_the_api_token(db, monkeypatch):
    monkeypatch.setenv("API_TOKEN", "secret")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test") as client:
        assert (await client.get("/api/applications/stats")).status_code == 401
