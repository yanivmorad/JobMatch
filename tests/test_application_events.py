"""
T58: זיכרון ההגשות. כל שינוי של application_status נשמר ב-application_events (מכל מסלול, פעם אחת, באותה
טרנזקציה עם ה-UPDATE), והגשה לא נמחקת בניקוי הארכיון ("נקה היסטוריה" מנקה את השולחן, לא את מה שהוגש).
"""
import asyncio
import json

import asyncpg
import httpx
import pytest

import server
from db import jobs_repository as repo
from db import postgres
from db.jobs_repository import ApplicationStatus as S
from db.postgres import APPLIED_STATUSES

pytestmark = pytest.mark.db

URL = "https://jobs.example.com/t58"


async def _job(url: str = URL) -> int:
    return await repo.add_new_job(url)


async def _set_score(raw_conn, job_id: int, analysis) -> None:
    await raw_conn.execute("UPDATE jobs SET analysis_result = $2::jsonb WHERE id = $1", job_id, json.dumps(analysis))


async def _events(raw_conn, job_id: int) -> list:
    """(from, to, score, source) לפי הסדר."""
    rows = await raw_conn.fetch(
        "SELECT from_status, to_status, score, source FROM application_events WHERE job_id = $1 ORDER BY id", job_id
    )
    return [tuple(r) for r in rows]


async def _archived(raw_conn, name: str, application_status, days_ago: int = 200) -> str:
    """משרה בארכיון עם updated_at בעבר (ב-INSERT הטריגרים לא רצים)."""
    url = f"https://jobs.example.com/{name}"
    await raw_conn.execute(
        """
        INSERT INTO jobs (url, source_url, is_archived, application_status, created_at, updated_at)
        VALUES ($1, $1, TRUE, $2, NOW() - make_interval(days => $3), NOW() - make_interval(days => $3))
        """,
        url, application_status, days_ago,
    )
    return url


async def _urls(raw_conn) -> set:
    return {r["url"] for r in await raw_conn.fetch("SELECT url FROM jobs")}


# --- הגשה לא נמחקת בניקוי הארכיון ---


@pytest.mark.parametrize(
    "clear", [repo.clear_archived_jobs, lambda: repo.delete_archived_older_than(90)], ids=["clear", "retention"]
)
async def test_archive_cleanup_never_deletes_an_application(db, raw_conn, clear):
    """באג: דחייה / ללא מענה עוברות לארכיון, ו"נקה היסטוריה" (או 90 יום) מחק אותן ואת הזיכרון של ההגשה."""
    kept = {await _archived(raw_conn, f"kept-{s}", s) for s in APPLIED_STATUSES}
    for name, status in (("pending", "pending"), ("not-relevant", "not_relevant"), ("null", None)):
        await _archived(raw_conn, name, status)

    assert await clear() == 3  # NULL נחשב pending ונמחק כרגיל
    assert await _urls(raw_conn) == kept
    assert await clear() == 0


@pytest.mark.parametrize(
    "clear", [repo.clear_archived_jobs, lambda: repo.delete_archived_older_than(90)], ids=["clear", "retention"]
)
async def test_archive_cleanup_keeps_an_application_marked_not_relevant(db, raw_conn, clear):
    """באג: הגשה שסומנה אחר כך "לא רלוונטי" נמחקה, למרות שהוגשה (applied_at). הגשה שבוטלה נמחקת כרגיל."""
    submitted, undone, skipped = (f"https://jobs.example.com/{n}" for n in ("submitted", "undone", "skipped"))
    for url, actions in (
        (submitted, ("applied", "ignored")), (undone, ("applied", "none", "ignored")), (skipped, ("ignored",))
    ):
        await _job(url)
        for action in actions:
            await repo.update_user_action(url, action)
    # 200 יום בארכיון. בלי הטריגר, שמעדכן את updated_at לעכשיו
    await raw_conn.execute("ALTER TABLE jobs DISABLE TRIGGER update_jobs_updated_at")
    await raw_conn.execute("UPDATE jobs SET updated_at = NOW() - INTERVAL '200 days'")

    assert await clear() == 2
    assert await _urls(raw_conn) == {submitted}


async def test_rejected_job_survives_clear_history_over_http(db, raw_conn):
    await _job()
    await repo.update_user_action(URL, "applied")
    await repo.update_application_status(URL, S.REJECTED)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test") as client:
        r = await client.delete("/api/history")
        assert r.status_code == 200 and r.json()["deleted"] == 0
        assert await _urls(raw_conn) == {URL}
        # מחיקה מפורשת של משרה אחת נשארת כמו שהיא
        assert (await client.delete("/api/jobs", params={"url": URL})).json()["deleted"] == 1
    assert await raw_conn.fetchval("SELECT COUNT(*) FROM application_events") == 0  # ON DELETE CASCADE


# --- action=archive על הגשה: רק מעביר לארכיון ---


@pytest.mark.parametrize("status", APPLIED_STATUSES)
async def test_archive_action_keeps_the_application(db, raw_conn, status):
    """באג: action=archive החזיר הגשה ל-pending ואיפס את applied_at, ומשם היא נמחקה בניקוי הארכיון."""
    job_id = await _job()
    await repo.update_user_action(URL, "applied")
    await repo.agent_set_job_status(job_id, S(status), "הערה מהמייל")
    await raw_conn.execute("UPDATE jobs SET is_archived = FALSE WHERE id = $1", job_id)
    before, events = await repo.get_job_by_url(URL), await _events(raw_conn, job_id)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test") as client:
        r = await client.post("/api/jobs/action", json={"url": URL, "action": "archive"})
    assert r.status_code == 200

    after = await repo.get_job_by_url(URL)
    assert {k for k in after if after[k] != before[k]} == {"is_archived", "updated_at"}
    assert after["is_archived"] is True and after["applied_at"] is not None
    assert await _events(raw_conn, job_id) == events
    assert await repo.clear_archived_jobs() == 0


@pytest.mark.parametrize("status", ["pending", "not_relevant", None])
async def test_archive_action_on_other_jobs_is_unchanged(db, raw_conn, status):
    job_id = await _job()
    await raw_conn.execute("UPDATE jobs SET application_status = $2 WHERE id = $1", job_id, status)
    assert await repo.update_user_action(URL, "archive") is True
    job = await repo.get_job_by_url(URL)
    assert (job["application_status"], job["user_action"], job["is_archived"]) == ("pending", "archive", True)


async def test_archive_action_sees_an_application_saved_meanwhile(db, raw_conn):
    """התנאי בתוך ה-UPDATE: הסוכן סימן "הוגש" בזמן שהארכוב חיכה לשורה, וההגשה לא נדרסת."""
    job_id = await _job()
    async with raw_conn.transaction():
        await raw_conn.execute("UPDATE jobs SET application_status = 'applied', applied_at = NOW() WHERE id = $1", job_id)
        archive = asyncio.create_task(repo.update_user_action(URL, "archive"))
        await asyncio.sleep(0.2)
        assert not archive.done()  # מחכה לנעילה
    assert await archive is True
    job = await repo.get_job_by_url(URL)
    assert (job["application_status"], job["is_archived"]) == ("applied", True) and job["applied_at"]


# --- אירוע לכל שינוי ---


async def test_transitions_are_not_overwritten(db, raw_conn):
    """באג: application_status נדרס, ואחרי דחייה לא היה אפשר לדעת שהמשרה הגיעה לראיון."""
    job_id = await _job()
    await repo.update_user_action(URL, "applied")
    await repo.update_application_status(URL, S.INTERVIEW)
    await repo.update_application_status(URL, S.REJECTED)
    assert await _events(raw_conn, job_id) == [
        ("pending", "applied", None, "user"),
        ("applied", "interview", None, "user"),
        ("interview", "rejected", None, "user"),
    ]


# כל מסלול שמשנה application_status: (סטטוס התחלתי, הקריאה, הסטטוס אחריה, source)
WRITE_PATHS = {
    "update_user_action": ("pending", lambda _id: repo.update_user_action(URL, "applied"), "applied", "user"),
    "update_application_status": (
        "applied", lambda _id: repo.update_application_status(URL, S.PHONE_SCREEN), "phone_screen", "user"),
    "agent_update_application_status": (
        "applied", lambda job_id: repo.agent_update_application_status(job_id, S.REJECTED), "rejected", "agent"),
    "agent_mark_applied": ("pending", lambda job_id: repo.agent_mark_applied(job_id), "applied", "agent"),
    "agent_set_job_status": (
        "not_relevant", lambda job_id: repo.agent_set_job_status(job_id, S.INTERVIEW), "interview", "agent"),
    "auto_archive_old_applications": (
        "applied", lambda _id: repo.auto_archive_old_applications(30), "ghosted", "auto"),
}


@pytest.mark.parametrize("path", WRITE_PATHS)
async def test_every_write_path_logs_one_event_and_repeating_it_logs_none(db, raw_conn, path):
    before, call, after, source = WRITE_PATHS[path]
    job_id = await _job()
    await _set_score(raw_conn, job_id, {"suitability_score": 84.4})
    await raw_conn.execute(
        "UPDATE jobs SET application_status = $2, applied_at = NOW() - INTERVAL '40 days' WHERE id = $1", job_id, before
    )
    await raw_conn.execute("DELETE FROM application_events")

    await call(job_id)
    await call(job_id)  # אותו סטטוס שוב: בלי אירוע נוסף
    assert await raw_conn.fetchval("SELECT application_status FROM jobs WHERE id = $1", job_id) == after
    assert await _events(raw_conn, job_id) == [(before, after, 84, source)]


async def test_event_source_does_not_leak_to_the_next_user_of_the_connection(db, raw_conn):
    """source של הסוכן מקומי לטרנזקציה: ה-pool מחזיר את אותו חיבור לדשבורד, והאירוע הבא הוא של המשתמש."""
    job_id = await _job()
    pool = await postgres.get_pool()
    await repo.agent_mark_applied(job_id)
    for _ in range(pool.get_size() + 1):
        await repo.update_user_action(URL, "none")
        await repo.update_user_action(URL, "applied")
    sources = [e[3] for e in await _events(raw_conn, job_id)]
    assert sources[0] == "agent" and set(sources[1:]) == {"user"}


async def test_null_status_counts_as_pending(db, raw_conn):
    job_id = await _job()
    await raw_conn.execute("UPDATE jobs SET application_status = NULL WHERE id = $1", job_id)
    await repo.update_user_action(URL, "none")  # NULL -> pending: לא שינוי אמיתי
    assert await _events(raw_conn, job_id) == []
    await raw_conn.execute("UPDATE jobs SET application_status = NULL WHERE id = $1", job_id)
    await repo.update_user_action(URL, "applied")
    assert await _events(raw_conn, job_id) == [("pending", "applied", None, "user")]


@pytest.mark.parametrize(
    "analysis", [None, "טקסט", [1], {}, {"suitability_score": "88"}, {"suitability_score": 1e30}, {"suitability_score": -1}]
)
async def test_unusable_score_is_null_and_does_not_block_the_change(db, raw_conn, analysis):
    """הטריגר רץ בתוך ה-UPDATE: ניתוח ישן או פגום לא מפיל את שינוי הסטטוס."""
    job_id = await _job()
    await _set_score(raw_conn, job_id, analysis)
    assert await repo.update_application_status(URL, S.APPLIED) is True
    assert await _events(raw_conn, job_id) == [("pending", "applied", None, "user")]


async def test_event_and_update_are_atomic(db, raw_conn):
    """האירוע נכשל -> גם שינוי הסטטוס לא נשמר, ולהפך: rollback של השינוי מוחק את האירוע."""
    job_id = await _job()
    with pytest.raises(RuntimeError):
        async with raw_conn.transaction():
            await raw_conn.execute("UPDATE jobs SET application_status = 'applied' WHERE id = $1", job_id)
            raise RuntimeError
    assert await _events(raw_conn, job_id) == []

    await raw_conn.execute("ALTER TABLE application_events ADD CONSTRAINT no_rows CHECK (FALSE) NOT VALID")
    with pytest.raises(Exception, match="no_rows"):
        await repo.update_user_action(URL, "applied")
    assert (await repo.get_job_by_url(URL))["application_status"] == "pending"


async def test_concurrent_changes_keep_a_consistent_chain(db, raw_conn):
    """משתמש וסוכן במקביל: ה-from של כל אירוע הוא ה-to של הקודם, והזמנים לא הולכים אחורה."""
    job_id = await _job()
    await repo.update_user_action(URL, "applied")
    await asyncio.gather(*(
        repo.update_application_status(URL, status) if i % 2 else repo.agent_set_job_status(job_id, status)
        for i, status in enumerate([S.PHONE_SCREEN, S.INTERVIEW, S.REJECTED, S.APPLIED, S.GHOSTED] * 3)
    ))
    events = await repo.list_application_events(job_id)
    assert all(a["to_status"] == b["from_status"] and a["created_at"] <= b["created_at"]
               for a, b in zip(events, events[1:]))
    assert events[-1]["to_status"] == (await repo.get_job_by_url(URL))["application_status"]


# --- הגשות מלפני הטבלה ---


async def _legacy_db(raw_conn, rows) -> None:
    """DB של גרסה קודמת: הסכמה הנוכחית בלי application_events, הפונקציה והטריגר, עם משרות קיימות."""
    await postgres.get_pool()
    await postgres.close_pool()
    await raw_conn.execute("DROP TABLE application_events; DROP FUNCTION log_application_event() CASCADE;")
    for name, status, applied_days, updated_days in rows:
        await raw_conn.execute(
            """
            INSERT INTO jobs (url, source_url, application_status, applied_at, updated_at, analysis_result)
            VALUES ($1, $1, $2, NOW() - make_interval(days => $3), NOW() - make_interval(days => $4), $5::jsonb)
            """,
            f"https://jobs.example.com/{name}", status, applied_days, updated_days, '{"suitability_score": 71}',
        )


async def test_existing_applications_are_backfilled_once(empty_db, raw_conn):
    await _legacy_db(raw_conn, [
        ("applied", "applied", 5, 1),
        ("rejected", "rejected", 20, 10),
        ("rejected-directly", "rejected", None, 7),  # סומנה ישר כדחייה: לא ידוע מתי הוגשה
        ("pending", "pending", None, 3),
        ("not-relevant", "not_relevant", 9, 3),
        ("null", None, None, 3),
    ])
    query = """
        SELECT substring(j.url from '[^/]+$') AS job, e.from_status, e.to_status, e.score, e.source,
               round(extract(epoch from NOW() - e.created_at) / 86400)::int AS days_ago
        FROM application_events e JOIN jobs j ON j.id = e.job_id ORDER BY e.id
    """
    expected = [
        ("applied", "pending", "applied", 71, "backfill", 5),
        ("rejected", "pending", "applied", 71, "backfill", 20),
        ("rejected", "applied", "rejected", 71, "backfill", 10),
        ("rejected-directly", "pending", "rejected", 71, "backfill", 7),
    ]
    pool = await postgres.get_pool()
    assert [tuple(r) for r in await raw_conn.fetch(query)] == expected

    # משרה שהוגשה אחרי ה-migration לא מקבלת backfill בהפעלה הבאה, והקיימות לא מוכפלות
    await _job()
    await repo.update_user_action(URL, "applied")
    async with pool.acquire() as conn:
        await postgres.init_db(conn)
    await postgres.close_pool()
    await postgres.get_pool()
    assert [tuple(r) for r in await raw_conn.fetch(query)] == [
        *expected, ("t58", "pending", "applied", None, "user", 0)
    ]


async def test_two_servers_starting_together_backfill_once(empty_db, raw_conn):
    await _legacy_db(raw_conn, [("applied", "applied", 5, 1)])
    conns = [await asyncpg.connect(empty_db) for _ in range(3)]
    try:
        await asyncio.gather(*(postgres._migrate_application_events(c) for c in conns))
    finally:
        for c in conns:
            await c.close()
    assert await raw_conn.fetchval("SELECT COUNT(*) FROM application_events") == 1


# --- GET /api/jobs/{id} ---


async def test_job_details_include_events_and_results_do_not(db, raw_conn):
    job_id = await _job()
    await _set_score(raw_conn, job_id, {"suitability_score": 82})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test") as client:
        assert (await client.get(f"/api/jobs/{job_id}")).json()["events"] == []
        await repo.update_user_action(URL, "applied")
        await repo.agent_set_job_status(job_id, S.REJECTED, "מייל דחייה")
        events = (await client.get(f"/api/jobs/{job_id}")).json()["events"]
        [listed] = (await client.get("/api/results")).json()
    assert [(e["from_status"], e["to_status"], e["score"], e["source"]) for e in events] == [
        ("pending", "applied", 82, "user"), ("applied", "rejected", 82, "agent"),
    ]
    assert set(events[0]) == {"from_status", "to_status", "score", "source", "created_at"}
    assert events[0]["created_at"] < events[1]["created_at"]
    assert "events" not in listed
