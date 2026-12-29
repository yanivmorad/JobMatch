# src/db/discovery_repository.py
"""
כל השאילתות של משרות נבחרות (T61): חברות במעקב, המשרות שנמצאו אצלן, הגדרות ומצב ההרצה.
הסכמה והמשמעות של כל עמודה: postgres._migrate_discovery. הכנסה לתור עצמו: jobs_repository.insert_job.

הרצה אחת בכל רגע: claim_run תופס, ומחזיר run_claim. כל כתיבה של ההרצה מקבלת אותו ונכשלת עם RunLost אם
המשתמש כיבה את החיפוש, או שהנעילה פגה והרצה אחרת תפסה. כל כתיבה כזו היא גם סימן חיים (run_lock_at).
"""
import json
from contextlib import asynccontextmanager
from typing import List, Optional
from urllib.parse import urlencode

from db.jobs_repository import DISCOVERY_SOURCE, _affected, _AGENT_PROVISIONAL_SQL, _AGENT_SCORE_SQL, insert_job
from db.postgres import STATE_NEW, STATE_SELECTED, STATE_SKIPPED, get_pool

RUN_INTERVAL = "INTERVAL '20 hours'"
LOCK_EXPIRES = "INTERVAL '30 minutes'"  # הרצה בלי סימן חיים (השרת נפל) משחררת את הנעילה אחרי זה
# אחרי שינוי בהגדרות או חברה חדשה (changed_at) מחכים, כדי שכמה שינויים ברצף ייכנסו להרצה אחת. המיון הוא פעם
# ביום, ובלי זה ההרצה הראשונה הייתה סוגרת את היום על המילה או החברה הראשונה בלבד. הרצה ידנית לא מחכה
SETTLE = "INTERVAL '10 minutes'"
MANUAL_INTERVAL = "INTERVAL '10 minutes'"
FORGET_DAYS = 60  # משרה שלא נראתה בלוח כל כך הרבה זמן נמחקת

# "יממה" של המיון ושל daily_limit: יום לוח בישראל
_TODAY_SQL = "(({col}) AT TIME ZONE 'Asia/Jerusalem')::date = (NOW() AT TIME ZONE 'Asia/Jerusalem')::date"
_SELECTED_TODAY_SQL = (
    f"(SELECT COUNT(*) FROM discovered_postings WHERE state = '{STATE_SELECTED}' AND {_TODAY_SQL.format(col='decided_at')})"
)

_HAS_TERMS_SQL = "(cardinality(s.include) > 0 OR cardinality(s.roles) > 0)"
_HAS_COMPANIES_SQL = "EXISTS (SELECT 1 FROM tracked_companies WHERE active)"
_READY_SQL = f"(s.enabled AND {_HAS_TERMS_SQL} AND {_HAS_COMPANIES_SQL})"
_LOCKED_SQL = f"(s.run_lock_at IS NOT NULL AND s.run_lock_at > NOW() - {LOCK_EXPIRES})"
# הרצה שהתחילה ולא הסתיימה (השרת נרדם או נפל) נמשכת מאותה נקודה. אחרי 20 שעות מתחילים מחדש
_UNFINISHED_SQL = (
    f"(s.run_started_at IS NOT NULL AND s.run_finished_at IS NULL AND s.run_started_at > NOW() - {RUN_INTERVAL})"
)
# מתי ההרצה הבאה אמורה לקרות, גם אם היא כבר באיחור. NULL = לעולם לא (כבוי, או חסר משהו)
_DUE_AT_SQL = f"""(CASE
    WHEN NOT {_READY_SQL} THEN NULL
    WHEN s.run_requested_at IS NOT NULL THEN s.run_requested_at
    WHEN {_UNFINISHED_SQL} THEN s.run_started_at
    ELSE GREATEST('-infinity', s.run_started_at + {RUN_INTERVAL}, s.changed_at + {SETTLE})  -- מתעלם מ-NULL
END)"""


class RunLost(Exception):
    """ההרצה כבר לא מחזיקה בנעילה (פגה ונתפסה), או שהמשתמש כיבה את החיפוש. עוצרים בלי לכתוב."""


# --- הגדרות ---


async def get_settings() -> dict:
    """
    שורת ההגדרות ומצב ההרצה, ועוד: running, next_run_at (None = לא תהיה), blocked_by, retry_at (מתי מותרת הרצה
    ידנית נוספת. None = עכשיו), selected_today, triaged_today.
    """
    pool = await get_pool()
    row = await pool.fetchrow(
        f"""
        SELECT s.*, {_LOCKED_SQL} AS running,
               CASE WHEN NOT s.enabled THEN 'disabled' WHEN NOT {_HAS_TERMS_SQL} THEN 'no_terms'
                    WHEN NOT {_HAS_COMPANIES_SQL} THEN 'no_companies' END AS blocked_by,
               CASE WHEN NOT {_READY_SQL} THEN NULL
                    -- בזמן הרצה: ההרצה שאחריה. נעולה בלי סימן חיים: כשהנעילה תפוג היא תימשך
                    WHEN {_LOCKED_SQL} THEN s.run_started_at + {RUN_INTERVAL}
                    ELSE GREATEST({_DUE_AT_SQL}, NOW()) END AS next_run_at,
               CASE WHEN s.run_started_at + {MANUAL_INTERVAL} > NOW()
                    THEN s.run_started_at + {MANUAL_INTERVAL} END AS retry_at,
               {_SELECTED_TODAY_SQL} AS selected_today,
               COALESCE({_TODAY_SQL.format(col='s.last_triage_at')}, FALSE) AS triaged_today
        FROM discovery_settings s WHERE s.id = 1
        """
    )
    return _settings(row)


def _settings(row) -> dict:
    return {**dict(row), "role_suggestions": json.loads(row["role_suggestions"])}


_SETTING_COLUMNS = ("enabled", "include", "exclude", "locations", "allow_remote", "daily_limit", "roles")


async def update_settings(changes: dict) -> Optional[str]:
    """
    שינוי הגדרות. מחזיר None, או את הכותרת הראשונה ב-roles שלא נמצאת בהצעות השמורות (ואז שום דבר לא משתנה).
    FOR UPDATE: הצעות חדשות שנשמרות במקביל לא משאירות תפקיד שנבחר בלי ביטויי החיפוש שלו.
    """
    changes = {k: changes[k] for k in _SETTING_COLUMNS if k in changes}
    if not changes:
        return None
    pool = await get_pool()
    async with pool.acquire() as conn, conn.transaction():
        saved = json.loads(await conn.fetchval("SELECT role_suggestions FROM discovery_settings WHERE id = 1 FOR UPDATE"))
        known = {role["title"] for role in saved}
        unknown = next((t for t in changes.get("roles", ()) if t not in known), None)
        if unknown is not None:
            return unknown
        assignments = ", ".join(f"{column} = ${i}" for i, column in enumerate(changes, 1))
        await conn.execute(
            f"UPDATE discovery_settings SET changed_at = NOW(), {assignments} WHERE id = 1", *changes.values()
        )
    return None


async def save_role_suggestions(roles: List[dict], model: str) -> None:
    """הצעות חדשות מחליפות את הקודמות. כיוון שהמשתמש כבר בחר ולא חזר בהן נשאר בסוף, כדי שהחיפוש לא ישתנה לבד."""
    pool = await get_pool()
    async with pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow("SELECT role_suggestions, roles FROM discovery_settings WHERE id = 1 FOR UPDATE")
        titles = {role["title"] for role in roles}
        kept = [r for r in json.loads(row["role_suggestions"]) if r["title"] in row["roles"] and r["title"] not in titles]
        await conn.execute(
            """
            UPDATE discovery_settings SET role_suggestions = $1::jsonb, roles_model = $2, roles_suggested_at = NOW()
            WHERE id = 1
            """,
            json.dumps([*roles, *kept]), model,
        )


# --- חברות ---

_COMPANY_COLUMNS = "id, name, platform, active, open_count, matched_count, last_ok_at, last_error"  # בלי ref: יש בו טוקן


async def list_companies() -> List[dict]:
    pool = await get_pool()
    rows = await pool.fetch(f"SELECT {_COMPANY_COLUMNS}, board_key FROM tracked_companies ORDER BY lower(name), id")
    return [dict(r) for r in rows]


async def add_company(name: str, ref: dict, board_key: str, open_count: int, note: Optional[str], limit: int) -> dict:
    """
    חברה חדשה, אחרי שהלוח שלה נקרא בהצלחה. מחזיר {"company": ...}, {"duplicate": id} או {"full": True}.
    נעילת ההגדרות: שתי הוספות במקביל לא עוברות יחד את התקרה.
    """
    pool = await get_pool()
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT 1 FROM discovery_settings WHERE id = 1 FOR UPDATE")
        existing = await conn.fetchval("SELECT id FROM tracked_companies WHERE board_key = $1", board_key)
        if existing:
            return {"duplicate": existing}
        if await conn.fetchval("SELECT COUNT(*) FROM tracked_companies") >= limit:
            return {"full": True}
        row = await conn.fetchrow(
            f"""
            INSERT INTO tracked_companies (name, platform, board_key, ref, open_count, last_ok_at, last_error)
            VALUES ($1, $2, $3, $4::jsonb, $5, NOW(), $6) RETURNING {_COMPANY_COLUMNS}
            """,
            name, ref["platform"], board_key, json.dumps(ref), open_count, note,
        )
        await conn.execute("UPDATE discovery_settings SET changed_at = NOW() WHERE id = 1")
    return {"company": dict(row)}


async def set_company_active(company_id: int, active: bool) -> Optional[dict]:
    pool = await get_pool()
    row = await pool.fetchrow(
        f"UPDATE tracked_companies SET active = $2 WHERE id = $1 RETURNING {_COMPANY_COLUMNS}", company_id, active
    )
    return dict(row) if row else None


async def delete_company(company_id: int) -> bool:
    pool = await get_pool()
    return _affected(await pool.execute("DELETE FROM tracked_companies WHERE id = $1", company_id)) > 0


# --- הרצה ---


async def request_run() -> Optional[str]:
    """
    בקשה להרצה עכשיו. None = נרשמה. אחרת למה לא: blocked / running (גם בקשה קודמת שעוד לא התחילה) / too_soon.
    הכול ב-UPDATE אחד: שתי לחיצות במקביל לא נרשמות שתיהן.
    """
    pool = await get_pool()
    queued = await pool.fetchval(
        f"""
        UPDATE discovery_settings s SET run_requested_at = NOW()
        WHERE s.id = 1 AND {_READY_SQL} AND NOT {_LOCKED_SQL} AND s.run_requested_at IS NULL
          AND (s.run_started_at IS NULL OR s.run_started_at <= NOW() - {MANUAL_INTERVAL})
        RETURNING s.id
        """
    )
    if queued:
        return None
    settings = await get_settings()
    if settings["blocked_by"]:
        return "blocked"
    return "too_soon" if settings["retry_at"] and not settings["running"] and not settings["run_requested_at"] else "running"


async def claim_run() -> Optional[dict]:
    """
    תפיסה אטומית של ההרצה, אם הגיע הזמן: בקשה ידנית, הרצה שנקטעה, או 20 שעות מהקודמת. מחזיר את ההגדרות עם
    run_claim, או None. הרצה שנקטעה שומרת על run_started_at, ולכן חברות שכבר נסרקו בה לא נסרקות שוב.
    """
    def kept(column: str) -> str:
        return f"{column} = CASE WHEN {_UNFINISHED_SQL} THEN s.{column} ELSE 0 END"

    pool = await get_pool()
    row = await pool.fetchrow(
        f"""
        UPDATE discovery_settings s SET
            run_claim = s.run_claim + 1, run_lock_at = NOW(), run_requested_at = NULL, run_finished_at = NULL,
            run_error = NULL, run_note = NULL,
            run_started_at = CASE WHEN {_UNFINISHED_SQL} THEN s.run_started_at ELSE NOW() END,
            {", ".join(kept(c) for c in ("run_scanned", "run_new", "run_matched", "run_selected"))}
        WHERE s.id = 1 AND NOT {_LOCKED_SQL} AND {_DUE_AT_SQL} <= NOW()
        RETURNING s.*
        """
    )
    return _settings(row) if row else None


async def seconds_until_due() -> Optional[float]:
    """
    כמה זמן ה-worker יכול לישון. None = אין מה לעשות עד שינוי של המשתמש. כשהנעילה תפוסה (הרצה קודמת שנפלה בלי
    לשחרר): עד שהיא פגה.
    """
    pool = await get_pool()
    seconds = await pool.fetchval(
        f"""
        SELECT EXTRACT(EPOCH FROM GREATEST({_DUE_AT_SQL},
               CASE WHEN {_LOCKED_SQL} THEN s.run_lock_at + {LOCK_EXPIRES} END) - NOW())
        FROM discovery_settings s WHERE s.id = 1 AND {_DUE_AT_SQL} IS NOT NULL
        """
    )
    return None if seconds is None else max(float(seconds), 0.0)


@asynccontextmanager
async def _run_write(claim: int):
    """טרנזקציה של ההרצה: נועלת את שורת ההגדרות, בודקת שהנעילה עוד שלנו ומרעננת אותה. אחרת RunLost."""
    pool = await get_pool()
    async with pool.acquire() as conn, conn.transaction():
        alive = await conn.fetchval(
            """
            UPDATE discovery_settings SET run_lock_at = NOW()
            WHERE id = 1 AND run_claim = $1 AND run_lock_at IS NOT NULL AND enabled RETURNING id
            """,
            claim,
        )
        if not alive:
            raise RunLost
        yield conn


async def next_company(claim: int) -> Optional[dict]:
    """החברה הבאה שעוד לא נסרקה בהרצה הזו: id, name, ref. None = כולן נסרקו. גם חברה שנוספה באמצע."""
    async with _run_write(claim) as conn:
        row = await conn.fetchrow(
            """
            SELECT c.id, c.name, c.ref FROM tracked_companies c, discovery_settings s
            WHERE c.active AND (c.last_scan_at IS NULL OR c.last_scan_at < s.run_started_at) ORDER BY c.id LIMIT 1
            """
        )
    return {**dict(row), "ref": json.loads(row["ref"])} if row else None


async def save_scan(
    claim: int, company_id: int, ref: dict, open_count: int, postings: List[dict], note: Optional[str] = None
) -> None:
    """
    סריקה תקינה של חברה אחת: המשרות המתאימות, המונים, וה-ref (טוקן מעודכן של Comeet), הכול יחד.
    משרה מוכרת מזוהה רק לפי (company_id, external_id): הקישור שלה יכול להשתנות, ואז הוא מתעדכן בלי ליצור חדשה.
    postings: [{external_id, title, location, url, published_at, description}].
    """
    async with _run_write(claim) as conn:
        found = await conn.fetchval(
            """
            UPDATE tracked_companies SET ref = $2::jsonb, open_count = $3, matched_count = $4,
                last_scan_at = NOW(), last_ok_at = NOW(), last_error = $5
            WHERE id = $1 RETURNING id
            """,
            company_id, json.dumps(ref), open_count, len(postings), note,
        )
        if not found:
            return  # החברה הוסרה באמצע
        added = 0
        if postings:
            columns = [[p[k] for p in postings] for k in ("external_id", "title", "location", "url", "published_at", "description")]
            rows = await conn.fetch(
                f"""
                INSERT INTO discovered_postings (company_id, external_id, title, location, url, published_at, description)
                SELECT $1, * FROM unnest($2::text[], $3::text[], $4::text[], $5::text[], $6::timestamptz[], $7::text[])
                ON CONFLICT (company_id, external_id) DO UPDATE SET
                    title = EXCLUDED.title, location = EXCLUDED.location, url = EXCLUDED.url,
                    published_at = EXCLUDED.published_at, last_seen_at = NOW(),
                    description = CASE WHEN discovered_postings.state = '{STATE_NEW}'
                                       THEN COALESCE(EXCLUDED.description, discovered_postings.description) END
                RETURNING xmax = 0 AS added
                """,
                company_id, *columns,
            )
            added = sum(r["added"] for r in rows)
        await conn.execute(
            """
            UPDATE discovery_settings SET run_scanned = run_scanned + $1, run_matched = run_matched + $2, run_new = run_new + $3
            WHERE id = 1
            """,
            open_count, len(postings), added,
        )


async def save_scan_failure(claim: int, company_id: int, ref: dict, error: str) -> None:
    """חברה שלא נקראה: השגיאה נשמרת, והמשרות מהסריקה התקינה האחרונה נשארות מועמדות."""
    async with _run_write(claim) as conn:
        await conn.execute(
            "UPDATE tracked_companies SET ref = $2::jsonb, last_scan_at = NOW(), last_error = $3 WHERE id = $1",
            company_id, json.dumps(ref), error,
        )


# משרה קיימת אצל המשתמש: אותו קישור, או קישור אחר שיש בו מזהה המודעה (אותה משרה מגיעה גם מאתר החברה, עם
# gh_jid=...). המזהה נבדק רק בפלטפורמות שבהן הוא ייחודי בין כל החברות.
# לא נחשבת: משרה שנכנסה ממודעה *אחרת* של אותה חברה. יש חברות שכל המודעות שלהן חולקות דף אחד, והסיומת
# שמבדילה ביניהן (posting_id) יורדת כשנשארת רק אחת.
_DUPLICATE_SQL = r"""(
    SELECT j.id FROM jobs j
    WHERE (j.url = p.url OR j.source_url = p.url OR (
            c.platform IN ('greenhouse', 'lever', 'ashby', 'smartrecruiters') AND p.external_id ~ '^[0-9A-Za-z-]{7,}$'
            AND concat_ws(' ', j.url, j.source_url) ~ ('\m' || p.external_id || '\M')))
      AND NOT EXISTS (
        SELECT 1 FROM discovered_postings o WHERE o.job_id = j.id AND o.company_id = p.company_id AND o.id <> p.id)
    ORDER BY j.id LIMIT 1)"""
DUPLICATE_REASON = "כבר נמצאת אצלך"


async def mark_duplicates(claim: int) -> int:
    """משרות חדשות שהקישור שלהן כבר קיים אצל המשתמש: סופי, עם קישור למשרה הקיימת. בלי לבזבז עליהן מיון."""
    async with _run_write(claim) as conn:
        return await _mark_duplicates(conn)


async def _mark_duplicates(conn) -> int:
    return _affected(await conn.execute(
        f"""
        UPDATE discovered_postings t SET state = '{STATE_SKIPPED}', skip_reason = 'duplicate', reason = $1,
            job_id = d.job_id, decided_at = NOW(), description = NULL
        FROM (SELECT p.id, {_DUPLICATE_SQL} AS job_id FROM discovered_postings p
              JOIN tracked_companies c ON c.id = p.company_id WHERE p.state = '{STATE_NEW}') d
        WHERE t.id = d.id AND d.job_id IS NOT NULL
        """,
        DUPLICATE_REASON,
    ))


async def list_candidates(claim: int, limit: int) -> List[dict]:
    """
    המשרות למיון: חדשות, של חברה פעילה, שהופיעו בסריקה התקינה האחרונה שלה (ולכן עוד פתוחות ומתאימות לחיפוש
    הנוכחי). מפוזרות בין החברות: קודם החדשה ביותר של כל חברה, אחר כך השנייה, וכן הלאה.
    """
    async with _run_write(claim) as conn:
        rows = await conn.fetch(
            f"""
            SELECT * FROM (
                SELECT p.id, p.external_id, p.title, p.location, p.url, p.published_at, p.description,
                       c.name AS company, c.ref, COALESCE(p.published_at, p.first_seen_at) AS fresh,
                       row_number() OVER (PARTITION BY p.company_id
                                          ORDER BY COALESCE(p.published_at, p.first_seen_at) DESC, p.id DESC) AS turn
                FROM discovered_postings p JOIN tracked_companies c ON c.id = p.company_id
                WHERE p.state = '{STATE_NEW}' AND c.active AND p.last_seen_at >= c.last_ok_at
            ) ranked ORDER BY turn, fresh DESC, id DESC LIMIT $1
            """,
            limit,
        )
    return [{**dict(r), "ref": json.loads(r["ref"])} for r in rows]


async def save_description(claim: int, posting_id: int, description: Optional[str]) -> None:
    """תיאור שהורד בנפרד, כדי שהרצה שנקטעת לא תוריד שוב. None = לא נמצא: רק סימן חיים."""
    async with _run_write(claim) as conn:
        if description:
            await conn.execute("UPDATE discovered_postings SET description = $2 WHERE id = $1", posting_id, description)


async def apply_triage(claim: int, results: List[dict]) -> List[str]:
    """
    תוצאות המיון, בטרנזקציה אחת: או שהכול נשמר (המשרות בתור, הקישור אליהן, והיום מסומן כממוין), או כלום.
    results: [{id, selected, skip_reason, chance, interest, career_step, reason}], הנבחרות מהטובה לפחות טובה.
    over_limit ו-unranked נשארות new ויתמודדו שוב. מחזיר את הסטטוסים של המשרות שנכנסו לתור, כדי להעיר את ה-workers.
    """
    queued = []
    async with _run_write(claim) as conn:
        await _mark_duplicates(conn)  # המשתמש אולי הוסיף משרה בזמן שהמיון רץ
        # נספר כאן, תחת הנעילה: daily_limit הוא לכל היום, וגם אם המשתמש הקטין אותו באמצע
        room = await conn.fetchval(f"SELECT daily_limit - {_SELECTED_TODAY_SQL} FROM discovery_settings WHERE id = 1")
        for r in results:
            posting = await conn.fetchrow(
                f"""
                SELECT p.id, p.external_id, p.title, p.url, p.description, c.name AS company
                FROM discovered_postings p JOIN tracked_companies c ON c.id = p.company_id
                WHERE p.id = $1 AND p.state = '{STATE_NEW}' FOR UPDATE OF p
                """,
                r["id"],
            )
            if not posting:
                continue  # החברה הוסרה, או כפילות שסומנה עכשיו
            skip, job_id = r["skip_reason"], None
            if r["selected"] and len(queued) < room:
                job_id = await _insert_pick(conn, posting)
                if job_id:
                    queued.append("WAITING_FOR_AI" if posting["description"] else "PENDING_RESOLVE")
                else:
                    skip = "duplicate"
            elif r["selected"]:
                skip = "over_limit"
            state = STATE_SELECTED if job_id else STATE_NEW if skip in ("over_limit", "unranked") else STATE_SKIPPED
            await conn.execute(
                f"""
                UPDATE discovered_postings SET state = $2, skip_reason = $3, chance = $4, interest = $5, career_step = $6,
                    reason = $7, job_id = $8, decided_at = NOW(),
                    description = CASE WHEN $2 = '{STATE_NEW}' THEN description END
                WHERE id = $1
                """,
                r["id"], state, None if job_id else skip, r["chance"], r["interest"], r["career_step"], r["reason"], job_id,
            )
        await conn.execute(
            "UPDATE discovery_settings SET run_selected = run_selected + $1, last_triage_at = NOW() WHERE id = 1", len(queued)
        )
    return queued


async def _insert_pick(conn, posting) -> Optional[int]:
    """המשרה בתור. הקישור תפוס למרות בדיקת הכפילות = מודעה אחרת של אותה חברה (_DUPLICATE_SQL): מוסיפים מזהה."""
    details = (DISCOVERY_SOURCE, posting["description"], posting["company"], posting["title"])
    job_id = await insert_job(conn, posting["url"], *details)
    if job_id is None:
        suffix = urlencode({"posting_id": posting["external_id"]})
        job_id = await insert_job(conn, f"{posting['url']}{'&' if '?' in posting['url'] else '?'}{suffix}", *details)
    return job_id


async def finish_run(claim: int, error: Optional[str] = None, note: Optional[str] = None) -> None:
    """סוף ההרצה. אם הנעילה כבר לא שלנו: לא כותבים כלום."""
    pool = await get_pool()
    await pool.execute(
        """
        UPDATE discovery_settings SET run_finished_at = NOW(), run_lock_at = NULL, run_error = $2, run_note = $3
        WHERE id = 1 AND run_claim = $1
        """,
        claim, error, note,
    )


async def release_run(claim: int) -> None:
    """עצירה באמצע (השרת נכבה, או שהמשתמש כיבה): משחררים בלי לסיים, וההרצה הבאה ממשיכה מאותה נקודה."""
    pool = await get_pool()
    await pool.execute("UPDATE discovery_settings SET run_lock_at = NULL WHERE id = 1 AND run_claim = $1", claim)


async def prune_postings(days: int = FORGET_DAYS) -> int:
    """מודעות שלא נראו בלוח כל כך הרבה ימים נמחקות. המשרות שלהן בצינור נשארות."""
    pool = await get_pool()
    return _affected(await pool.execute(
        "DELETE FROM discovered_postings WHERE last_seen_at < NOW() - make_interval(days => $1)", days
    ))


# --- תצוגה ---

_ANALYSIS_SQL = "(CASE WHEN jsonb_typeof(analysis_result) = 'object' THEN analysis_result END)"


async def list_picks(days: int, include_skipped: bool) -> List[dict]:
    """מה שנבחר (ועם include_skipped גם מה שדורג ולא נבחר) ב-days הימים האחרונים, עם המשרה אם עוד קיימת."""
    pool = await get_pool()
    rows = await pool.fetch(
        f"""
        SELECT p.id, p.company_id, c.name AS company, p.title, p.location, p.url, p.published_at, p.first_seen_at,
               p.decided_at, p.state, p.skip_reason, p.chance, p.interest, p.career_step, p.reason,
               COALESCE(j.agent_apply_approved, FALSE) AS agent_apply_approved, to_json(j) AS job
        FROM discovered_postings p
        JOIN tracked_companies c ON c.id = p.company_id
        LEFT JOIN LATERAL (
            SELECT id, url, status::text AS status, application_status, COALESCE(is_archived, FALSE) AS is_archived,
                   agent_apply_approved, {_AGENT_SCORE_SQL} AS suitability_score,
                   COALESCE({_AGENT_PROVISIONAL_SQL}, FALSE) AS provisional, {_ANALYSIS_SQL} AS analysis
            FROM jobs WHERE jobs.id = p.job_id
        ) j ON TRUE
        WHERE p.decided_at > NOW() - make_interval(days => $1)
          AND (p.state = '{STATE_SELECTED}' OR ($2::bool AND p.skip_reason IS NOT NULL))
        ORDER BY p.decided_at DESC, (p.state = '{STATE_SELECTED}') DESC, p.chance DESC NULLS LAST, p.id
        """,
        days, include_skipped,
    )
    return [{**dict(r), "job": _pick_job(json.loads(r["job"])) if r["job"] else None} for r in rows]


def _pick_job(job: dict) -> dict:
    """המשרה של נבחרת. שדות שחסרים בניתוח ישן, או מטיפוס אחר (נתונים פגומים): None / []."""
    analysis = job.pop("analysis") or {}
    for key in ("recommendation", "career_step", "career_step_reason", "salary_quote"):
        job[key] = analysis.get(key) if isinstance(analysis.get(key), str) else None
    conditions = analysis.get("conditions")
    job["conditions"] = [c for c in conditions if isinstance(c, str)] if isinstance(conditions, list) else []
    return job
