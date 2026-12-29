import json
import logging
from contextlib import asynccontextmanager
from enum import Enum
from typing import List, Optional

from db.postgres import (
    APPLIED_STATUSES,
    EVENT_AGENT,
    EVENT_AUTO,
    EVENT_BACKFILL,
    EVENT_SOURCE_SETTING,
    JOB_STATUSES,
    STATE_SELECTED,
    analysis_int_sql,
    get_pool,
)
from services.job_fields import PLACEHOLDER_VALUES, clean_field

logger = logging.getLogger("Repository")

# שדות שה-DB הוא המקור הקובע עבורם; ה-JSON של הניתוח לא דורס אותם בתצוגה
_PROTECTED_FIELDS = {"id", "url", "status", "company", "job_title"}

# SQL: האם הערך הנוכחי בעמודה הוא placeholder (ואז מותר לדרוס אותו בערך שחולץ)
_IS_PLACEHOLDER_SQL = (
    "({col} IS NULL OR lower(btrim({col})) = ANY($5::text[]) "
    "OR {col} ~* '^(https?://|manual)')"
)

# הערת "ניסיון N/3, מנסה שוב" (fail_or_retry) נמחקת כשהשלב מצליח; הערות אחרות
# (למשל "HireMeTech: הטוקן פג - נותח לפי הדף הציבורי") נשארות
_RETRY_NOTE_SUFFIX = "מנסה שוב)"
_CLEAR_RETRY_NOTE_SQL = f"CASE WHEN error_log LIKE '%{_RETRY_NOTE_SUFFIX}' THEN NULL ELSE error_log END"

# --- הגדרות וסטטוסים ---


class ApplicationStatus(str, Enum):
    """מייצג את מצב התקדמות הגשת המועמדות של המשתמש מול החברה"""

    PENDING = "pending"  # משרה חדשה במערכת
    NOT_RELEVANT = "not_relevant"  # החלטה לא להגיש
    APPLIED = "applied"  # הוגשה מועמדות בפועל
    PHONE_SCREEN = "phone_screen"  # שיחת טלפון ראשונית
    INTERVIEW = "interview"  # שלב ראיונות
    REJECTED = "rejected"  # התקבלה דחייה
    GHOSTED = "ghosted"  # ארכיון אוטומטי (ללא מענה מעל 30 יום)


# applied_at: מתי הוגשה המועמדות. מתמלא במעבר לאחד משלבי ההגשה (ונשמר אם כבר קיים -
# מעבר מ-applied לראיון לא מאפס אותו), ומתאפס בחזרה ל-pending.
_APPLIED_STAGES = (
    ApplicationStatus.APPLIED.value,
    ApplicationStatus.PHONE_SCREEN.value,
    ApplicationStatus.INTERVIEW.value,
)


def _applied_at_sql(status_param: str, stages_param: str = "$5") -> str:
    """ביטוי SQL ל-applied_at. status_param = הפרמטר עם הסטטוס החדש, stages_param = _APPLIED_STAGES."""
    return (
        f"CASE WHEN {status_param} = ANY({stages_param}::text[]) THEN COALESCE(applied_at, NOW()) "
        f"WHEN {status_param} = 'pending' THEN NULL ELSE applied_at END"
    )


# שינוי סטטוס ידני מהדשבורד מאפס את ההערה של הסוכן החיצוני (T37): היא שייכת לסטטוס שהסוכן קבע,
# ולא צריכה להופיע ליד סטטוס אחר שהמשתמש בחר. agent_reason (למה הסוכן שלח את המשרה, T44) לא מתאפס.
_CLEAR_AGENT_NOTE_SQL = "agent_note = NULL, agent_updated_at = NULL"


@asynccontextmanager
async def _status_change(source: str):
    """
    חיבור בתוך טרנזקציה לשינוי application_status שלא המשתמש עשה (EVENT_AGENT / EVENT_AUTO): הטריגר
    log_application_event רושם את source באירוע. SET LOCAL (is_local), כך שהערך לא נשאר על החיבור ב-pool.
    המשתמש הוא ברירת המחדל, ולכן המסלולים של הדשבורד לא צריכים את זה.
    """
    pool = await get_pool()
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT set_config($1, $2, TRUE)", EVENT_SOURCE_SETTING, source)
        yield conn


def _affected(result: str) -> int:
    """מספר השורות מתשובת execute של asyncpg (למשל 'UPDATE 1', 'DELETE 0')."""
    return int(result.split()[-1])


# --- פונקציות יצירה וניהול תור (Pipeline) ---

DISCOVERY_SOURCE = "discovery"  # jobs.source של משרה שהמערכת מצאה בעצמה (T61)
# סוף התור. לפי source ולא לפי is_discovery: משרה שהמשתמש ערך (source = manual) היא כבר בקשה שלו
_QUEUE_LAST_SQL = f"(source IS NOT DISTINCT FROM '{DISCOVERY_SOURCE}')"


def _host_sql(link: str) -> str:
    return rf"substring(lower({link}) FROM '^[a-z]+://(?:www\.)?([^/?#]+)')"


def same_posting_sql(link: str) -> str:
    """
    האם הקישור link (ביטוי SQL) מוביל למודעה p של החברה c: אותו קישור, או קישור אחר שיש בו מזהה המודעה.
    - Greenhouse, Lever, Ashby, SmartRecruiters: המזהה ייחודי בין כל החברות, ולכן בכל אתר (אותה משרה מגיעה גם
      מאתר החברה, עם gh_jid=...).
    - Comeet: המזהה קצר (7A.674, ובכתובות גם 7a-674), ולכן רק באתר של אותה חברה, או בדף שלה ב-Comeet. כך פרמטר
      שמשתנה בכל קריאה ללוח (?t=...) לא יוצר כפילות.
    - Workday: באתר של אותה חברה, המזהה סוגר את הנתיב (..._R1234, גם עם /en-US לפניו או /apply אחריו).
      R1234-1 היא מודעה אחרת של אותה דרישה.
    המזהה נבדק לפני האתר: השוואת האתרים יקרה פי כמה, והבדיקה רצה על כל משרה מול כל מודעה חדשה.
    """
    same_host = f"{_host_sql(link)} = {_host_sql('p.url')}"
    return rf"""({link} = p.url OR (CASE
        WHEN c.platform IN ('greenhouse', 'lever', 'ashby', 'smartrecruiters') THEN
            p.external_id ~ '^[0-9A-Za-z-]{{7,}}$' AND {link} ~* ('\m' || p.external_id || '\M')
        WHEN c.platform = 'comeet' THEN
            p.external_id ~ '^[0-9A-Za-z]+\.[0-9A-Za-z]+$'
            AND {link} ~* ('(^|[^0-9a-z])' || replace(p.external_id, '.', '[^0-9a-z]?') || '([^0-9a-z]|$)')
            AND CASE WHEN {_host_sql(link)} IN ('comeet.com', 'comeet.co')
                THEN strpos(upper({link}), '/' || upper(c.ref -> 'extra' ->> 'uid') || '/') > 0 ELSE {same_host} END
        WHEN c.platform = 'workday' THEN
            p.external_id ~ '^[0-9A-Za-z-]+$' AND split_part({link}, '?', 1) ~* ('_' || p.external_id || '(/|$)') AND {same_host}
        ELSE FALSE END))"""


# המודעה (T61) שהקישור $1 מוביל אליה: כזו שיש לה משרה, ואם אין - כזו שנבחרה והמשרה שלה נמחקה.
# $2 = המשרה שנבדקת, אם היא כבר בטבלה: משרה שנכנסה ממודעה אחרת של אותה חברה היא משרה אחרת, גם כשהדף משותף
_POSTING_OF_LINK_SQL = f"""
    SELECT p.id, p.job_id FROM discovered_postings p JOIN tracked_companies c ON c.id = p.company_id
    WHERE (p.job_id IS NOT NULL OR p.state = '{STATE_SELECTED}') AND {same_posting_sql('$1::text')}
      AND NOT EXISTS (SELECT 1 FROM discovered_postings o WHERE o.job_id = $2::int AND o.company_id = p.company_id)
    ORDER BY (p.job_id IS NOT NULL) DESC, (p.url = $1) DESC, p.id DESC LIMIT 1
"""


async def _match_link(conn, url: str, job_id: Optional[int] = None):
    """
    מה כבר ידוע על הקישור: (משרה קיימת, id של מודעה שנבחרה והמשרה שלה נמחקה). לכל היותר אחד מהם, והשני None.
    job_id: המשרה שנבדקת, אם היא כבר בטבלה. היא עצמה לא נחשבת.
    """
    row = await conn.fetchrow(
        """
        SELECT * FROM jobs
        WHERE (url = $1 OR source_url = $1) AND ($2::int IS NULL OR id <> $2)
        ORDER BY id LIMIT 1
        """,
        url,
        job_id,
    )
    if row:
        return dict(row), None
    posting = await conn.fetchrow(_POSTING_OF_LINK_SQL, url, job_id)
    if not posting:
        return None, None
    row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", posting["job_id"])
    return (dict(row), None) if row else (None, posting["id"])


@asynccontextmanager
async def _link_change():
    """
    טרנזקציה שמחליטה מה לעשות עם קישור לפי _match_link. ממתינה לשמירה של ההרצה (_run_write נועל את אותה שורה):
    אחרת משרה של הסוכן ומשרה נבחרת מאותה מודעה, שנכנסות באותו רגע, לא רואות זו את זו.
    """
    pool = await get_pool()
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT 1 FROM discovery_settings WHERE id = 1 FOR SHARE")
        yield conn


async def _attach_posting(conn, posting_id: int, job_id: int) -> None:
    """המשרה החדשה של מודעה שנבחרה: הכרטיס בנבחרות מצביע עליה, וקישור נוסף לאותה מודעה הוא כפילות שלה."""
    await conn.execute("UPDATE discovered_postings SET job_id = $2 WHERE id = $1 AND job_id IS NULL", posting_id, job_id)


async def insert_job(
    conn, url: str, source: str, text: Optional[str] = None, company: Optional[str] = None, title: Optional[str] = None,
    is_pick: bool = False,
) -> Optional[int]:
    """
    משרה חדשה, על חיבור או pool קיים: משרות נבחרות (T61) נכנסות באותה טרנזקציה עם הרישום שלהן.
    עם text היא נכנסת ישר לתור ה-AI, ובלי - לפענוח הקישור. None = הקישור כבר קיים.
    is_pick: המערכת מצאה את המשרה (is_discovery) גם אם source אחר. source='discovery' הוא תמיד כזה.
    """
    return await conn.fetchval(
        """
        INSERT INTO jobs (url, source_url, status, source, full_description, company, job_title, is_discovery)
        VALUES ($1, $1, $2, $3, $4, $5, $6, $7)
        ON CONFLICT (url) DO NOTHING
        RETURNING id
        """,
        url,
        "WAITING_FOR_AI" if text else "PENDING_RESOLVE",
        source,
        text,
        company,
        title,
        is_pick or source == DISCOVERY_SOURCE,
    )


_DUPLICATE_NOTE = "Exists as ID: "  # error_log של משרה בסטטוס DUPLICATE: של מי היא כפילות


async def _claim_for_user(conn, job_id: int, source: Optional[str]) -> None:
    if not source or source in (AGENT_SOURCE, DISCOVERY_SOURCE):
        return
    await conn.execute(
        rf"""
        UPDATE jobs SET is_discovery = FALSE,
            source = CASE WHEN source IN ('{DISCOVERY_SOURCE}', '{AGENT_SOURCE}') THEN $2 ELSE source END
        WHERE is_discovery AND id IN ($1, (
            SELECT substring(error_log FROM '^{_DUPLICATE_NOTE}(\d+)$')::int FROM jobs WHERE id = $1 AND status = 'DUPLICATE'))
        """,
        job_id,
        source,
    )


async def claim_for_user(job_id: int, source: Optional[str]) -> None:
    """
    המשתמש שלח קישור של משרה קיימת. אם המערכת מצאה אותה (T61), מעכשיו היא בקשה שלו: לא מחכה לאישור עבור הסוכן,
    ויוצאת מסוף התור. שום דבר אחר לא משתנה, והכרטיס בנבחרות נשאר. במשרה אחרת, או כשהמקור הוא הסוכן: לא קורה כלום.
    משרה בסטטוס DUPLICATE (קישור מקוצר שכבר נשלח): הכוונה למשרה שהיא כפילות שלה.
    """
    await _claim_for_user(await get_pool(), job_id, source)


async def add_new_job(
    url: str, source: str = "web", manual_text: str = None, manual_meta: dict = None
) -> Optional[int]:
    """
    נקודת הכניסה הראשית למשרה במערכת.
    יכולת: מחליטה אם לשלוח את המשרה לפיענוח לינק (PENDING_RESOLVE)
    או ישירות לניתוח AI (WAITING_FOR_AI) אם הטקסט כבר קיים.
    מחזיר את ה-id של המשרה החדשה, או None אם כבר קיימת (כך שאפשר להמשיך להשתמש בו כ-bool).

    הסוכן שולח משרה שהמערכת בחרה ונמחקה מהרשימה (T61): היא עדיין לא בקשה של המשתמש, ולכן היא נכנסת עם
    is_discovery ומחכה לאישור שלו. כשהמשתמש שולח אותה, היא משרה רגילה.
    """
    meta = manual_meta or {}
    async with _link_change() as conn:
        existing, posting_id = await _match_link(conn, url)
        if existing:
            return None
        job_id = await insert_job(
            conn, url, source, manual_text, meta.get("company", url), meta.get("title", url),
            is_pick=posting_id is not None and source == AGENT_SOURCE,
        )
        if job_id and posting_id:
            await _attach_posting(conn, posting_id, job_id)
    return job_id


async def fetch_next_job(current_status: str, next_status: str) -> Optional[dict]:
    """
    יכולת קריטית: ניהול תור העבודה של ה-Workers.
    זרימה: מוצאת משרה בסטטוס המבוקש, נועלת אותה כדי שוורקר אחר לא יקח אותה (SKIP LOCKED),
    ומעדכנת אותה מיד לסטטוס הבא כדי לסמן שהיא בטיפול.
    הסדר: משרות שהמשתמש או הסוכן שלחו קודם, ומשרות שהמערכת מצאה (T61) רק אחריהן. בתוך כל קבוצה לפי created_at.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                UPDATE jobs
                SET status = $1, updated_at = NOW(), not_before = NULL
                WHERE id = (
                    SELECT id FROM jobs
                    WHERE status = $2 AND (not_before IS NULL OR not_before <= NOW())
                    ORDER BY {_QUEUE_LAST_SQL}, created_at ASC
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                )
                RETURNING *
                """,
                next_status,
                current_status,
            )
            return dict(row) if row else None


async def update_job_after_resolution(
    job_id: int, new_url: str, status: str, note: Optional[str] = None
):
    """
    מעדכן את הלינק הסופי (למשל אחרי מעבר דרך לינקים מקוצרים) ומעביר לשלב הסריקה.
    note: הערה למשתמש (נשמרת ב-error_log), למשל "הטוקן פג - נותח לפי הדף הציבורי".
    """
    pool = await get_pool()
    await pool.execute(
        "UPDATE jobs SET url = $1, status = $2, error_log = $4, updated_at = NOW() WHERE id = $3",
        new_url,
        status,
        job_id,
        note,
    )


async def save_resolved_link(job_id: int, url: str) -> Optional[int]:
    """
    הפענוח הוביל לקישור אחר. None = המשרה ממשיכה לסריקה עם הקישור החדש. אחרת - המזהה של המשרה הקיימת שהיא
    כפילות שלה: היא מסומנת DUPLICATE, ומי שחיכה לציון מבוט יקבל את הציון של הקיימת ולא "נכשל". אם המשתמש שלח
    את הקישור, הקיימת היא מעכשיו בקשה שלו (claim_for_user).
    רק כאן מתגלה שקישור מקוצר מהסוכן הוא משרה שהמערכת בחרה ונמחקה: כמו ב-add_new_job, היא מחכה לאישור.
    """
    async with _link_change() as conn:
        existing, posting_id = await _match_link(conn, url, job_id)
        if existing:
            job = await conn.fetchrow(
                "UPDATE jobs SET status = 'DUPLICATE', error_log = $2, updated_at = NOW() WHERE id = $1 RETURNING source, is_discovery",
                job_id,
                f"{_DUPLICATE_NOTE}{existing['id']}",
            )
            if job and not job["is_discovery"]:
                await _claim_for_user(conn, existing["id"], job["source"])
            await _move_notifications(conn, job_id, existing["id"])
            return existing["id"]
        await conn.execute(
            f"""
            UPDATE jobs SET url = $2, status = 'WAITING_FOR_SCRAPE', error_log = NULL, updated_at = NOW(),
                is_discovery = is_discovery OR ($3 AND source = '{AGENT_SOURCE}')
            WHERE id = $1
            """,
            job_id,
            url,
            posting_id is not None,
        )
        if posting_id:
            await _attach_posting(conn, posting_id, job_id)
    return None


async def finish_scrape(
    job_id: int,
    description: str,
    company: Optional[str] = None,
    title: Optional[str] = None,
):
    """
    שומר את המידע שחולץ מהאתר (Scraping) ומעביר את המשרה לתור ה-AI.
    company/title נשמרים רק אם הסורק באמת מצא אותם (אחרת ה-AI יחלץ אותם בשלב הבא).
    """
    pool = await get_pool()
    await pool.execute(
        f"""
        UPDATE jobs SET
            status = 'WAITING_FOR_AI',
            company = COALESCE($2, company),
            job_title = COALESCE($3, job_title),
            full_description = $4, scraped_at = NOW(), updated_at = NOW(),
            error_log = {_CLEAR_RETRY_NOTE_SQL}
        WHERE id = $1
        """,
        job_id,
        clean_field(company),
        clean_field(title),
        description,
    )


async def finish_analysis(job_id: int, result: dict) -> bool:
    """
    שומר את תוצאות הניתוח הסופיות של ה-LLM ומסמן את התהליך כהושלם (COMPLETED).
    company שה-AI חילץ נכתב רק במקום placeholder.
    job_title שה-AI חילץ נכתב במקום placeholder, וגם במקום כותרת שנוחשה מההודעה או מהסורק
    (source שאינו 'manual'): היא רק רמז, וה-AI קרא את שם המשרה מהדף עצמו.
    ערכים שהמשתמש הקליד (משרה ידנית, או עריכה ב-update_manual_job) לא נדרסים.
    רק משרה שעדיין ANALYZING מתעדכנת: אם היא נערכה או נשלחה לניתוח מחדש באמצע, התוצאה שייכת לתיאור הישן
    ונזרקת (T51). מחזיר אם המשרה עודכנה.
    """
    pool = await get_pool()
    if isinstance(result, dict):
        company = clean_field(result.get("company"))
        title = clean_field(result.get("job_title"))
        json_result = json.dumps(result)
    else:
        company = title = None
        json_result = result

    company_cond = _IS_PLACEHOLDER_SQL.format(col="company")
    title_cond = _IS_PLACEHOLDER_SQL.format(col="job_title")
    updated = await pool.execute(
        f"""
        UPDATE jobs SET
            status = 'COMPLETED', analysis_result = $2, analyzed_at = NOW(),
            error_log = {_CLEAR_RETRY_NOTE_SQL},
            company = CASE WHEN $3::text IS NOT NULL AND {company_cond} THEN $3
                           WHEN {company_cond} THEN 'לא צוין' ELSE company END,
            job_title = CASE WHEN $4::text IS NOT NULL AND ({title_cond} OR source IS DISTINCT FROM 'manual') THEN $4
                             WHEN {title_cond} THEN 'לא צוין' ELSE job_title END
        WHERE id = $1 AND status = 'ANALYZING'
        """,
        job_id,
        json_result,
        company,
        title,
        list(PLACEHOLDER_VALUES),
    )
    return _affected(updated) > 0


async def requeue_job(job_id: int, status: str, note: Optional[str] = None):
    """
    מחזיר משרה לתור בלי לספור ניסיון כושל (למשל 429: המכסה נגמרה - זו לא תקלה של המשרה).
    """
    pool = await get_pool()
    await pool.execute(
        """
        UPDATE jobs SET status = $2, error_log = COALESCE($3, error_log),
            not_before = NULL, updated_at = NOW()
        WHERE id = $1
        """,
        job_id,
        status,
        note,
    )


async def requeue_in_progress() -> int:
    """כיבוי מסודר: משרות "בטיפול" חוזרות לתור בלי להיספר כניסיון. מחזיר כמה."""
    pool = await get_pool()
    total = 0
    for stuck, (retry_status, _failed) in _IN_PROGRESS.items():
        result = await pool.execute(
            "UPDATE jobs SET status = $2::job_status WHERE status = $1::job_status",
            stuck,
            retry_status,
        )
        total += int(result.split()[-1])
    return total


async def fail_or_retry(
    job_id: int,
    retry_status: str,
    failed_status: str,
    error_msg: str,
    max_attempts: int = 3,
    base_delay_seconds: int = 30,
):
    """
    תקלה זמנית (timeout / 5xx / רשת): retry_count++. כל עוד לא עברנו max_attempts המשרה
    חוזרת לתור עם backoff (30s, 60s, 120s...) דרך not_before; אחרת - failed_status.
    מחזיר (הסטטוס החדש, not_before) - not_before כדי לתזמן את ה-worker להתעורר בזמן.
    """
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        UPDATE jobs SET
            retry_count = retry_count + 1,
            status = (CASE WHEN retry_count + 1 < $5 THEN $2 ELSE $3 END)::job_status,
            not_before = CASE WHEN retry_count + 1 < $5
                              THEN NOW() + make_interval(secs => $6 * power(2, retry_count))
                              ELSE NULL END,
            error_log = CASE WHEN retry_count + 1 < $5
                             THEN $4 || ' (ניסיון ' || (retry_count + 1) || '/' || $5 || ', מנסה שוב)'
                             ELSE $4 END,
            updated_at = NOW()
        WHERE id = $1
        RETURNING status::text AS status, not_before
        """,
        job_id,
        retry_status,
        failed_status,
        error_msg,
        max_attempts,
        base_delay_seconds,
    )
    return (row["status"], row["not_before"]) if row else (None, None)


async def pending_retry_times() -> dict:
    """{סטטוס: מתי הניסיון החוזר הקרוב} - בהפעלה, כדי לתזמן את ה-workers להתעורר בזמן."""
    pool = await get_pool()
    rows = await pool.fetch(
        "SELECT status::text AS status, MIN(not_before) AS due FROM jobs "
        "WHERE not_before IS NOT NULL GROUP BY status"
    )
    return {r["status"]: r["due"] for r in rows}


async def increment_api_usage(day, model: str) -> int:
    """סופר בקשה ל-API של ה-AI ביום הנתון. מחזיר את המספר המעודכן."""
    pool = await get_pool()
    return await pool.fetchval(
        """
        INSERT INTO api_usage (day, model, requests) VALUES ($1, $2, 1)
        ON CONFLICT (day, model) DO UPDATE SET requests = api_usage.requests + 1
        RETURNING requests
        """,
        day,
        model,
    )


async def get_api_usage(day, model: str) -> int:
    pool = await get_pool()
    return await pool.fetchval(
        "SELECT COALESCE((SELECT requests FROM api_usage WHERE day = $1 AND model = $2), 0)",
        day,
        model,
    )


async def queue_snapshot() -> dict:
    """
    מצב התור בבקשה קטנה אחת: ספירה לפי סטטוס + "גרסה" (העדכון האחרון).
    הדשבורד בודק את זה בזמן עיבוד, ומושך את כל הרשימה רק כשהגרסה השתנתה.
    """
    pool = await get_pool()
    rows = await pool.fetch("SELECT status::text AS status, COUNT(*) AS n FROM jobs GROUP BY status")
    version = await pool.fetchval(
        "SELECT COALESCE(EXTRACT(EPOCH FROM MAX(updated_at)), 0)::text || ':' || COUNT(*) FROM jobs"
    )
    return {"counts": {r["status"]: r["n"] for r in rows}, "version": version}


async def mark_failed(job_id: int, status: str, error_msg: str):
    """מתעד שגיאה שקרתה במהלך הצינור (סריקה/AI) כדי לאפשר דיבאגינג מה-UI."""
    pool = await get_pool()
    await pool.execute(
        "UPDATE jobs SET status = $2, error_log = $3, updated_at = NOW() WHERE id = $1",
        job_id,
        status,
        error_msg,
    )


async def manual_update_job_content(job_id: int, manual_description: str) -> bool:
    """
    לוקח משרה קיימת, מזריק לה תוכן ידני ומקפיץ אותה ישר לניתוח AI.
    מדלג על שלב ה-Resolve וה-Scrape. מחזיר False אם אין משרה כזו (ה-route עונה 404).
    """
    pool = await get_pool()
    result = await pool.execute(
        """
        UPDATE jobs 
        SET full_description = $1, 
            status = 'WAITING_FOR_AI', 
            error_log = NULL,
            updated_at = NOW()
        WHERE id = $2
        """,
        manual_description,
        job_id,
    )
    return _affected(result) > 0


# --- פונקציות קריאה (API & UI) ---


# הרשימה (/results) קלה (T13, F14): בלי התיאור המלא ובלי הטקסטים הארוכים של ה-AI. מסך הפרטים טוען
# אותם לפי id (get_job_by_id). עמודה חדשה ב-jobs מתווספת כאן, אחרת היא לא תגיע לדשבורד
# (test_results_list_keeps_every_light_column נכשלת).
_LIST_COLUMNS = (
    "id, url, source_url, status, company, job_title, source, user_action, application_status, "
    "applied_at, is_archived, error_log, retry_count, not_before, created_at, updated_at, "
    "scraped_at, analyzed_at, agent_note, agent_updated_at, agent_reason, agent_apply_approved, is_discovery"
)
# מפתחות ב-analysis_result שלא נשלחים ברשימה. נשארים: ציון, סיכוי, המלצה, חוסמים ופערים (שורת הרשימה והספירות)
_LIST_OMITTED_ANALYSIS_KEYS = ["formatted_message", "job_summary_hebrew"]


async def get_all_jobs() -> List[dict]:
    """
    יכולת: שליפת כל המשרות לרשימות בממשק (GET /results).
    לוגיקה: הופכת את ה-JSON של הניתוח לשדות שטוחים (כמו score, summary) כדי להקל על ה-Frontend.
    בלי full_description, בלי analysis_result הגולמי (השדות שלו כבר שטוחים) ובלי הטקסטים הארוכים של
    ה-AI: הם נטענים במסך הפרטים דרך get_job_by_id. ה-JSON מקוצר כבר ב-DB, כך שגם לא עובר ברשת מ-Neon.
    analysis_result שאינו אובייקט (נתונים ישנים) -> NULL, כמו ש-_flatten מתעלם ממנו.
    """
    pool = await get_pool()
    rows = await pool.fetch(
        f"""
        SELECT {_LIST_COLUMNS},
               CASE WHEN jsonb_typeof(analysis_result) = 'object'
                    THEN analysis_result - $1::text[] END AS analysis_result
        FROM jobs ORDER BY created_at DESC
        """,
        _LIST_OMITTED_ANALYSIS_KEYS,
    )
    jobs = [_flatten(row) for row in rows]
    for job in jobs:
        job.pop("analysis_result", None)
    return jobs


def _flatten(row) -> dict:
    """שורת jobs -> dict, כשהשדות של analysis_result שטוחים (score, summary...) - כמו ב-get_all_jobs."""
    job = dict(row)
    analysis = job.get("analysis_result")
    if isinstance(analysis, str):
        try:
            analysis = json.loads(analysis)
        except ValueError:
            analysis = None
    if isinstance(analysis, dict):
        job.update({k: v for k, v in analysis.items() if k not in _PROTECTED_FIELDS})
    return job


async def get_job_by_id(job_id: int) -> Optional[dict]:
    """
    משרה אחת, מלאה: התיאור, הניתוח המלא והשדות השטוחים שלו. למסך הפרטים בדשבורד (מה שהוסר מהרשימה
    ב-get_all_jobs), ולבוט (מעקב אחרי משרה שנשלחה עד שיש ציון).
    """
    pool = await get_pool()
    row = await pool.fetchrow("SELECT * FROM jobs WHERE id = $1", job_id)
    return _flatten(row) if row else None


async def get_job_by_url(url: str) -> Optional[dict]:
    """שליפת מידע מלא על משרה בודדת לפי כתובת ה-URL שלה."""
    pool = await get_pool()
    row = await pool.fetchrow("SELECT * FROM jobs WHERE url = $1", url)
    return dict(row) if row else None


async def find_existing_job(url: str) -> Optional[dict]:
    """
    משרה קיימת עם אותו קישור: הנוכחי (url) או המקורי שהמשתמש שלח (source_url). וגם קישור אחר לאותה מודעה,
    כשהמשרה נמצאה בחברות שבמעקב (same_posting_sql).
    """
    return (await _match_link(await get_pool(), url))[0]


# --- עדכוני סטטוס ופעולות משתמש ---


async def update_user_action(url: str, action: str) -> bool:
    """
    עדכון מהיר של פעולת משתמש וסנכרון הארכיון. הערכים (ActionRequest.action):
    applied -> הוגש, ignored -> לא רלוונטי, archive -> ארכיון (pending), none -> חזרה ללוח (pending).
    archive על הגשה (APPLIED_STATUSES) רק מעביר אותה לארכיון (T58): הסטטוס, user_action, applied_at והערת
    הסוכן נשארים, ואין אירוע. התנאי בתוך ה-UPDATE, כך שגם הגשה שנשמרה במקביל לא נדרסת.
    מחזיר False אם אין משרה עם ה-url הזה.
    """
    pool = await get_pool()
    is_archived = action != "none"
    app_status = "pending"
    if action == "applied":
        app_status = "applied"
    elif action == "ignored":
        app_status = "not_relevant"

    keep = "$1::text = 'archive' AND application_status = ANY($6::text[])"  # NULL (= pending) -> ELSE
    result = await pool.execute(
        f"""
        UPDATE jobs
        SET is_archived = $2,
            user_action = CASE WHEN {keep} THEN user_action ELSE $1 END,
            application_status = CASE WHEN {keep} THEN application_status ELSE $3 END,
            applied_at = CASE WHEN {keep} THEN applied_at ELSE {_applied_at_sql("$3")} END,
            agent_note = CASE WHEN {keep} THEN agent_note END,
            agent_updated_at = CASE WHEN {keep} THEN agent_updated_at END,
            updated_at = NOW()  -- זמן הכניסה לארכיון (T17), לא רק דרך הטריגר
        WHERE url = $4
        """,
        action,
        is_archived,
        app_status,
        url,
        list(_APPLIED_STAGES),
        list(APPLIED_STATUSES),
    )
    return _affected(result) > 0


def _application_status_effects(
    status: ApplicationStatus, is_archived: Optional[bool] = None
) -> tuple:
    """
    מה עוד משתנה עם סטטוס ההגשה: (user_action, is_archived). משותף לעדכון מהדשבורד ולעדכון של
    סוכן חיצוני (agent_update_application_status), כדי שהארכוב האוטומטי יהיה זהה בשניהם.
    is_archived=None -> ארכיון אוטומטי בסטטוס סגור (לא רלוונטי, דחייה, ללא מענה).
    """
    if is_archived is None:
        is_archived = status in [
            ApplicationStatus.NOT_RELEVANT,
            ApplicationStatus.REJECTED,
            ApplicationStatus.GHOSTED,
        ]

    user_action = "none"
    if status == ApplicationStatus.APPLIED:
        user_action = "applied"
    elif status in [ApplicationStatus.NOT_RELEVANT, ApplicationStatus.REJECTED]:
        user_action = "ignored"
    return user_action, is_archived


async def update_application_status(
    url: str, status: ApplicationStatus, is_archived: Optional[bool] = None
) -> bool:
    """
    עדכון סטטוס מפורט (ראיון, דחייה וכו') וניהול אוטומטי של העברה לארכיון.
    מחזיר False אם אין משרה עם ה-url הזה.
    """
    pool = await get_pool()
    user_action, is_archived = _application_status_effects(status, is_archived)

    result = await pool.execute(
        f"""
        UPDATE jobs
        SET application_status = $1, user_action = $2, is_archived = $3,
            applied_at = {_applied_at_sql("$1")},
            {_CLEAR_AGENT_NOTE_SQL},
            updated_at = NOW()  -- זמן הכניסה לארכיון (T17), לא רק דרך הטריגר
        WHERE url = $4
        """,
        status.value,
        user_action,
        is_archived,
        url,
        list(_APPLIED_STAGES),
    )
    return _affected(result) > 0


# --- זיכרון ההגשות (application_events, T58) ---


async def list_application_events(job_id: int) -> List[dict]:
    """ההיסטוריה של סטטוס ההגשה של משרה אחת, מהישן לחדש. [] = הסטטוס אף פעם לא השתנה (או שאין משרה כזו)."""
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT from_status, to_status, score, source, created_at FROM application_events
        WHERE job_id = $1 ORDER BY id  -- ה-id נקבע תחת הנעילה של השורה, ולכן הוא סדר ההתרחשות
        """,
        job_id,
    )
    return [dict(r) for r in rows]


SCORE_BANDS = ("80+", "60-79", "<60", "unknown")
UNKNOWN_SOURCE = "unknown"  # jobs.source ריק


async def application_stats() -> dict:
    """
    סיכום ההגשות (GET /api/applications/stats). שאילתה אחת, עם GROUPING SETS: סך הכל, לפי ציון ולפי מקור.
    נספרות רק משרות שעכשיו ב-APPLIED_STATUSES. ההגשה הנוכחית = האירועים מאז החזרה האחרונה ל-pending, כמו
    applied_at: ביטול של "הגשתי" מוחק גם את מה שנרשם לפניו.
    - reached_*: הגיעה אי פעם לשלב בהגשה הזו, או נמצאת בו עכשיו. כל שלב נספר לבד: ראיון בלי שיחת טלפון
      לא נספר ב-reached_phone_screen. סטטוס שתוקן אחורה (interview -> applied) עדיין נספר; רק חזרה
      ל-pending מאפסת. responded_positive = הגיעה לאחד מהם, גם אם נדחתה אחר כך.
    - הציון: ברגע ההגשה (האירוע הראשון). משרה שהוגשה בלי ציון -> unknown.
    - median_days_to_response: רק הגשה שהתחילה ב-applied אמיתי. backfill לא נספר, כי הזמנים שלו משוערים, וגם לא
      משרה שסומנה ישר כדחייה / ראיון, כי לא ידוע מתי הוגשה.
    - last_30_days: לפי applied_at.
    """
    pool = await get_pool()
    rows = await pool.fetch(
        f"""
        WITH applications AS (
            SELECT id, application_status AS status, applied_at,
                   COALESCE(NULLIF(btrim(source), ''), '{UNKNOWN_SOURCE}') AS source
            FROM jobs WHERE application_status = ANY($1::text[])
        ),
        history AS (
            SELECT e.job_id,
                   (ARRAY_AGG(e.score ORDER BY e.id))[1] AS score,
                   (ARRAY_AGG(e.to_status ORDER BY e.id))[1] AS first_status,
                   (ARRAY_AGG(e.source ORDER BY e.id))[1] AS first_source,
                   MIN(e.created_at) AS submitted_at,
                   MIN(e.created_at) FILTER (WHERE e.to_status IN ('phone_screen', 'interview', 'rejected'))
                       AS responded_at,
                   BOOL_OR(e.to_status = 'phone_screen') AS phone_screen,
                   BOOL_OR(e.to_status = 'interview') AS interview
            FROM application_events e JOIN applications a ON a.id = e.job_id
            WHERE e.to_status = ANY($1::text[])
              AND NOT EXISTS (
                  SELECT 1 FROM application_events undo
                  WHERE undo.job_id = e.job_id AND undo.to_status = 'pending' AND undo.id > e.id
              )
            GROUP BY e.job_id
        ),
        facts AS (
            SELECT a.status, a.applied_at, a.source,
                   CASE WHEN h.score >= 80 THEN '80+' WHEN h.score >= 60 THEN '60-79'
                        WHEN h.score IS NOT NULL THEN '<60' ELSE 'unknown' END AS band,
                   COALESCE(h.phone_screen, FALSE) OR a.status = 'phone_screen' AS phone_screen,
                   COALESCE(h.interview, FALSE) OR a.status = 'interview' AS interview,
                   CASE WHEN h.first_status = 'applied' AND h.first_source <> '{EVENT_BACKFILL}'
                        THEN EXTRACT(EPOCH FROM h.responded_at - h.submitted_at) / 86400.0
                   END::double precision AS response_days
            FROM applications a LEFT JOIN history h ON h.job_id = a.id
        )
        SELECT GROUPING(band) = 0 AS is_band, GROUPING(source) = 0 AS is_source, band, source,
               COUNT(*) AS total,
               COUNT(*) FILTER (WHERE status = 'ghosted') AS no_response,
               COUNT(*) FILTER (WHERE status = 'rejected') AS rejected,
               COUNT(*) FILTER (WHERE phone_screen) AS reached_phone_screen,
               COUNT(*) FILTER (WHERE interview) AS reached_interview,
               COUNT(*) FILTER (WHERE phone_screen OR interview) AS responded_positive,
               COUNT(*) FILTER (WHERE applied_at >= NOW() - INTERVAL '30 days') AS last_30_days,
               ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY response_days))::numeric, 1)::float8
                   AS median_days_to_response
        FROM facts
        GROUP BY GROUPING SETS ((), (band), (source))
        ORDER BY total DESC, source
        """,
        list(APPLIED_STATUSES),
    )

    def group(row) -> dict:
        return {k: row[k] if row else 0 for k in ("total", "responded_positive", "rejected", "no_response")}

    overall = next(r for r in rows if not r["is_band"] and not r["is_source"])  # () מחזיר שורה גם בלי הגשות
    bands = {r["band"]: r for r in rows if r["is_band"]}
    return {
        "total": overall["total"],
        "open": overall["total"] - overall["no_response"] - overall["rejected"],
        "no_response": overall["no_response"],
        "rejected": overall["rejected"],
        "reached_phone_screen": overall["reached_phone_screen"],
        "reached_interview": overall["reached_interview"],
        "last_30_days": overall["last_30_days"],
        "median_days_to_response": overall["median_days_to_response"],
        "by_score": [{"band": band, **group(bands.get(band))} for band in SCORE_BANDS],
        "by_source": [{"source": r["source"], **group(r)} for r in rows if r["is_source"]],
    }


# --- סוכן חיצוני (/agent/v1, T37): רק ההגשות, ורק השדות שהסוכן צריך ---

# השדות שהסוכן רואה. בלי תיאור, ניתוח, קורות חיים או פרופיל. agent_reason: למה הסוכן שלח את המשרה (T44).
_AGENT_APPLICATION_COLUMNS = (
    "id, job_title AS title, company, url, applied_at, application_status, agent_note, agent_updated_at, "
    "agent_reason"
)


async def list_agent_applications(status: Optional[str] = None) -> List[dict]:
    """
    המשרות שהמשתמש הגיש (APPLIED_STATUSES: הוגש, שיחה, ראיון, דחייה, ללא מענה), כולל ארכיון.
    status: רק משרות בסטטוס הזה (None = כולן). החדשות קודם.
    """
    pool = await get_pool()
    rows = await pool.fetch(
        f"""
        SELECT {_AGENT_APPLICATION_COLUMNS} FROM jobs
        WHERE application_status = ANY($1::text[]) AND ($2::text IS NULL OR application_status = $2)
        ORDER BY applied_at DESC NULLS LAST, id DESC
        """,
        list(APPLIED_STATUSES),
        status,
    )
    return [dict(r) for r in rows]


async def agent_update_application_status(
    job_id: int, status: ApplicationStatus, note: Optional[str] = None
) -> Optional[dict]:
    """
    סוכן חיצוני מעדכן סטטוס הגשה (למשל דחייה שמצא במייל). אותן השלכות כמו מהדשבורד
    (_application_status_effects: ארכוב אוטומטי, user_action, applied_at), ובנוסף agent_note
    (מחליף את ההערה הקודמת. note=None שומר אותה) ו-agent_updated_at.
    רק משרה שכבר הוגשה: אחרת (או משרה שלא קיימת) מחזיר None, וה-route עונה 404.
    מחזיר את המשרה המעודכנת בשדות של הסוכן.
    """
    user_action, is_archived = _application_status_effects(status)
    async with _status_change(EVENT_AGENT) as conn:
        row = await conn.fetchrow(
            f"""
            UPDATE jobs
            SET application_status = $1, user_action = $2, is_archived = $3,
                applied_at = {_applied_at_sql("$1")},
                agent_note = COALESCE($6, agent_note), agent_updated_at = NOW(), updated_at = NOW()
            WHERE id = $4 AND application_status = ANY($7::text[])
            RETURNING {_AGENT_APPLICATION_COLUMNS}
            """,
            status.value,
            user_action,
            is_archived,
            job_id,
            list(_APPLIED_STAGES),
            note,
            list(APPLIED_STATUSES),
        )
    return dict(row) if row else None


async def agent_mark_applied(job_id: int, note: Optional[str] = None) -> Optional[dict]:
    """
    סוכן חיצוני מסמן "הוגש" אחרי שהמשתמש אמר לו ששלח (T46). רק משרה שעוד לא הוחלט עליה (pending, ולא
    user_action='ignored'), עם אותן השלכות כמו "הגשתי" מהדשבורד, ובנוסף agent_note (אם נשלח) ו-agent_updated_at.
    התנאי בתוך ה-UPDATE עצמו: החלטה של המשתמש שנשמרה במקביל לא נדרסת.
    מחזיר את המשרה בשדות של הסוכן, או None אם אינה קיימת. לא התאים לתנאי -> המשרה כמו שהיא, בלי שינוי:
    application_status ב-APPLIED_STATUSES = הוגשה (עכשיו או קודם), אחרת = החלטה של המשתמש וה-route עונה 409.
    """
    user_action, is_archived = _application_status_effects(ApplicationStatus.APPLIED)
    async with _status_change(EVENT_AGENT) as conn:
        row = await conn.fetchrow(
            f"""
            UPDATE jobs
            SET application_status = $1, user_action = $2, is_archived = $3,
                applied_at = {_applied_at_sql("$1")},
                agent_note = COALESCE($6, agent_note), agent_updated_at = NOW(), updated_at = NOW()
            WHERE id = $4
              AND COALESCE(application_status, 'pending') = 'pending'
              AND COALESCE(user_action, 'none') <> 'ignored'
            RETURNING {_AGENT_APPLICATION_COLUMNS}
            """,
            ApplicationStatus.APPLIED.value,
            user_action,
            is_archived,
            job_id,
            list(_APPLIED_STAGES),
            note,
        )
        if row is None:
            row = await conn.fetchrow(
                f"SELECT {_AGENT_APPLICATION_COLUMNS} FROM jobs WHERE id = $1", job_id
            )
    return dict(row) if row else None


# GET /agent/v1/jobs (T45): מה קרה עם המשרות (שלב בצינור, ציון, המלצה), כדי שהסוכן יענה למשתמש.
# רשימה קבועה: בלי תיאור, בלי הניתוח המלא (פערים, ההודעה המעוצבת), בלי manual_text, בלי error_log ובלי
# agent_note. מתוך analysis_result: ציון, סיכוי, המלצה וסיכום (מקוצרים ב-SQL), חוסמים (_agent_job_row),
# provisional ו-ready_to_apply (T51). תוצאות הניתוח נשלחות רק עם ציון סופי (T54, _when_final_sql): בניתוח
# חוזר, ובכישלון אחריו, analysis_result הישן עוד שמור ב-DB (הדשבורד מציג אותו), ואסור שיגיע לסוכן. גם ציון זמני לא.
AGENT_ANALYSIS_TEXT_MAX = 300
AGENT_BLOCKERS_MAX = 5  # חוסמים למשרה בתשובה לסוכן (T51)
AGENT_BLOCKER_TEXT_MAX = 200
AGENT_SOURCE = "agent"  # jobs.source של משרה שסוכן שלח (POST /agent/v1/jobs)


def _agent_short_text_sql(key: str) -> str:
    """טקסט מ-analysis_result, עד AGENT_ANALYSIS_TEXT_MAX תווים (ארוך יותר: נחתך ומסתיים ב-…)."""
    value = f"(CASE WHEN jsonb_typeof(analysis_result) = 'object' THEN analysis_result ->> '{key}' END)"
    return (
        f"CASE WHEN length({value}) > {AGENT_ANALYSIS_TEXT_MAX} "
        f"THEN left({value}, {AGENT_ANALYSIS_TEXT_MAX - 1}) || '…' ELSE {value} END"
    )


_AGENT_SCORE_SQL = analysis_int_sql("suitability_score", 0, 100)
_AGENT_CHANCE_SQL = analysis_int_sql("acceptance_probability", 0, 100)
# provisional: NULL לפני ניתוח. בניתוח ישן השדה חסר -> FALSE
_AGENT_PROVISIONAL_SQL = (
    "(CASE WHEN jsonb_typeof(analysis_result) = 'object' "
    "THEN COALESCE(analysis_result -> 'provisional' = 'true'::jsonb, FALSE) END)"
)

# score_status (T54): מה אפשר לומר על הציון של המשרה. המקור היחיד להגדרה, גם ל-GET /jobs וגם ל-GET /queue (T55).
#   final       - COMPLETED עם ציון של המודל הראשי. רק כאן הסוכן מקבל ציון ותוצאות ניתוח.
#   provisional - COMPLETED עם ציון זמני. לא ישתנה לבד, רק בניתוח מחדש. הסוכן יודע שיש כזה, בלי המספר.
#   failed      - הצינור נעצר בלי ציון. גם COMPLETED בלי ציון תקין (נתונים ישנים או פגומים).
#   duplicate   - אותה משרה כבר קיימת תחת id אחר.
#   in_progress - כל סטטוס אחר. סטטוס חדש ב-JOB_STATUSES חייב להתווסף גם לבדיקה test_score_status_of_every_job_status.
AGENT_FAILED_STATUSES = ("FAILED_RESOLVE", "FAILED_SCRAPE", "FAILED_ANALYSIS", "NO_DATA")
AGENT_IN_PROGRESS_STATUSES = tuple(
    s for s in JOB_STATUSES if s not in ("COMPLETED", "DUPLICATE", *AGENT_FAILED_STATUSES)
)
_AGENT_SCORE_STATUS_SQL = (
    "(CASE WHEN status = 'COMPLETED' THEN "
    f"CASE WHEN {_AGENT_SCORE_SQL} IS NULL THEN 'failed' WHEN {_AGENT_PROVISIONAL_SQL} THEN 'provisional' ELSE 'final' END "
    f"WHEN status IN ({', '.join(repr(s) for s in AGENT_FAILED_STATUSES)}) THEN 'failed' "
    "WHEN status = 'DUPLICATE' THEN 'duplicate' ELSE 'in_progress' END)"
)


def _when_completed_sql(value: str) -> str:
    """פרט על הניתוח (מתי, האם זמני), רק כשהוא הסתיים. בכל סטטוס אחר NULL: הערך השמור שייך לניתוח קודם."""
    return f"(CASE WHEN status = 'COMPLETED' THEN {value} END)"


def _when_final_sql(value: str) -> str:
    """תוצאה של הניתוח (ציון, המלצה, חוסמים), רק עם ציון סופי. אחרת NULL, גם בציון זמני."""
    return f"(CASE WHEN {_AGENT_SCORE_STATUS_SQL} = 'final' THEN {value} END)"


# מוכן להגשה (T51): הסוכן מגיש לבד רק לפי השדה הזה, ולכן הוא נכשל בצד הבטוח. TRUE רק כשהניתוח אמר true
# בוליאני, הציון סופי (score_status: COMPLETED ולא בניתוח חוזר, ציון תקין), ואין שום החלטה או ארכיון.
# הגנה בעומק: גם שאר הניתוח חייב להסכים (לא זמני, בלי חוסם קשיח, ההמלצה "להגיש"). provisional ו-hard_filter_hits
# יכולים להיות חסרים, אבל ערך מטיפוס אחר (גם null) -> FALSE. סף הציון נקבע רק בניתוח.
# הניתוח חייב להיות מאוחר מהשמירה האחרונה של קורות החיים וההעדפות: אישור שניתן מול פרופיל ישן לא תקף.
# שורת profile חסרה, או בלי updated_at (נוצרה לפני העמודה), לא חוסמת.
_AGENT_READY_SQL = (
    f"COALESCE({_AGENT_SCORE_STATUS_SQL} = 'final' AND jsonb_typeof(analysis_result) = 'object' "
    "AND analysis_result -> 'ready_to_apply' = 'true'::jsonb "
    "AND COALESCE(analysis_result -> 'provisional', 'false'::jsonb) = 'false'::jsonb "
    "AND COALESCE(analysis_result -> 'hard_filter_hits', '[]'::jsonb) = '[]'::jsonb "
    "AND analysis_result -> 'recommendation' = to_jsonb('להגיש'::text) "
    "AND COALESCE(application_status, 'pending') = 'pending' "
    "AND COALESCE(user_action, 'none') = 'none' AND NOT COALESCE(is_archived, FALSE) "
    "AND jobs.analyzed_at IS NOT NULL AND NOT EXISTS (SELECT 1 FROM profile p "
    "WHERE p.key IN ('resume', 'context') AND p.updated_at >= jobs.analyzed_at) "
    # משרה שהמערכת מצאה לבד: המשתמש עוד לא ראה אותה, ולכן הסוכן לא מגיש בלי אישור שלו (T61)
    "AND (NOT is_discovery OR agent_apply_approved), FALSE)"
)
# מאיפה המשרה (T61): discovery = המערכת מצאה, agent = הסוכן שלח, user = כל השאר
_AGENT_ORIGIN_SQL = f"(CASE WHEN is_discovery THEN 'discovery' WHEN source = '{AGENT_SOURCE}' THEN 'agent' ELSE 'user' END)"
_AGENT_JOB_COLUMNS = (
    "id, job_title AS title, company, url, status::text AS status, "
    f"{_AGENT_SCORE_STATUS_SQL} AS score_status, "
    f"{_when_final_sql(_AGENT_SCORE_SQL)} AS score, "
    f"{_when_final_sql(_agent_short_text_sql('recommendation'))} AS recommendation, "
    f"{_when_final_sql(_agent_short_text_sql('job_summary_hebrew'))} AS summary, "
    f"{_when_final_sql(_AGENT_CHANCE_SQL)} AS acceptance_probability, "
    f"""{_when_final_sql("analysis_result -> 'showstoppers'")} AS showstoppers, """
    f"""{_when_final_sql("analysis_result -> 'hard_filter_hits'")} AS hard_filter_hits, """
    f"{_when_completed_sql(_AGENT_PROVISIONAL_SQL)} AS provisional, {_AGENT_READY_SQL} AS ready_to_apply, "
    "COALESCE(application_status = ANY($1::text[]), FALSE) AS applied, "
    "application_status, user_action, "
    f"(source IS NOT DISTINCT FROM '{AGENT_SOURCE}') AS sent_by_agent, "
    f"{_AGENT_ORIGIN_SQL} AS origin, CASE WHEN is_discovery THEN agent_apply_approved END AS approved_by_user, "
    f"agent_reason, created_at, {_when_completed_sql('analyzed_at')} AS analyzed_at"
)


def _agent_job_row(row) -> dict:
    """
    שורה של _AGENT_JOB_COLUMNS -> התשובה לסוכן. showstoppers ו-hard_filter_hits (JSONB גולמי) הופכים ל-blockers:
    בלי כפילויות, עד AGENT_BLOCKERS_MAX פריטים של עד AGENT_BLOCKER_TEXT_MAX תווים. מה שאינו רשימה של טקסטים מדולג.
    """
    job = dict(row)
    blockers = []
    for key in ("showstoppers", "hard_filter_hits"):
        raw = job.pop(key)
        items = json.loads(raw) if raw else None
        for item in items if isinstance(items, list) else []:
            text = " ".join(item.split()) if isinstance(item, str) else ""
            if len(text) > AGENT_BLOCKER_TEXT_MAX:
                text = text[: AGENT_BLOCKER_TEXT_MAX - 1] + "…"
            if text and text not in blockers:
                blockers.append(text)
    job["blockers"] = blockers[:AGENT_BLOCKERS_MAX]
    return job


async def list_agent_jobs(
    ids: Optional[List[int]] = None,
    sent_by_agent: Optional[bool] = None,
    since=None,
    min_score: Optional[int] = None,
    not_applied: bool = False,
    ready_to_apply: bool = False,
    origin: Optional[str] = None,
    limit: int = 50,
) -> List[dict]:
    """
    המשרות בשדות שהסוכן רשאי לראות (_AGENT_JOB_COLUMNS), החדשות קודם (created_at). כל הסינונים מצטברים:
    ids: רק המשרות האלה. sent_by_agent: True = רק משרות שסוכן שלח, False = רק משרות אחרות.
    since: נוצרו מהזמן הזה. min_score: ציון סופי (score_status = final) לפחות כזה.
    not_applied: רק משרות שלא הוגשו וגם לא סומנו "לא רלוונטי". ready_to_apply: רק משרות מוכנות להגשה
    (_AGENT_READY_SQL). origin: discovery / agent / user (_AGENT_ORIGIN_SQL).
    המערכת של משתמש יחיד: אין סינון לפי משתמש.
    """
    pool = await get_pool()
    rows = await pool.fetch(
        f"""
        SELECT {_AGENT_JOB_COLUMNS} FROM jobs
        WHERE ($2::int[] IS NULL OR id = ANY($2::int[]))
          AND ($3::bool IS NULL OR (source IS NOT DISTINCT FROM '{AGENT_SOURCE}') = $3)
          AND ($4::timestamptz IS NULL OR created_at >= $4)
          AND ($5::int IS NULL OR ({_AGENT_SCORE_STATUS_SQL} = 'final' AND {_AGENT_SCORE_SQL} >= $5))
          AND (NOT $6::bool OR (
                COALESCE(application_status, 'pending') <> ALL($1::text[] || ARRAY['not_relevant'])
                AND COALESCE(user_action, 'none') <> 'ignored'))
          AND (NOT $7::bool OR {_AGENT_READY_SQL})
          AND ($8::text IS NULL OR {_AGENT_ORIGIN_SQL} = $8)
        ORDER BY created_at DESC NULLS LAST, id DESC
        LIMIT $9
        """,
        list(APPLIED_STATUSES),
        ids,
        sent_by_agent,
        since,
        min_score,
        not_applied,
        ready_to_apply,
        origin,
        limit,
    )
    return [_agent_job_row(r) for r in rows]


async def agent_queue(ids: Optional[List[int]] = None) -> dict:
    """
    מצב התור לסוכן (GET /agent/v1/queue, T55), בהגדרות של score_status (_AGENT_SCORE_STATUS_SQL).
    עם ids: counts לפי score_status, in_progress_ids לפי סדר התור, missing_ids (לא קיימות), all_waiting_for_ai
    (כל המשרות שבתהליך כבר ב-WAITING_FOR_AI), ו-jobs_ahead: כמה משרות אחרות בתהליך לפני האחרונה מהמבוקשות
    שעוד בתהליך. זו הערכה: הסדר (כמו ב-fetch_next_job) הוא בתוך כל שלב, ולא בין השלבים.
    בלי ids: כל התור, ו-counts כולל רק in_progress. ספירת כל המשרות שהסתיימו אי פעם לא עוזרת לסוכן, ומחייבת
    לקרוא את analysis_result של כל הטבלה.
    המשרות שבתהליך נשלפות לפי status (idx_jobs_status), והמבוקשות לפי המפתח הראשי: לא צריך אינדקס נוסף.
    """
    pool = await get_pool()
    pending_statuses = list(AGENT_IN_PROGRESS_STATUSES)
    if ids is None:
        rows = await pool.fetch(
            f"""
            SELECT id, status::text AS status, 'in_progress' AS score_status FROM jobs
            WHERE status = ANY($1::text[]::job_status[]) ORDER BY {_QUEUE_LAST_SQL}, created_at, id
            """,
            pending_statuses,
        )
    else:
        rows = await pool.fetch(
            f"""
            SELECT id, status::text AS status, {_AGENT_SCORE_STATUS_SQL} AS score_status FROM jobs
            WHERE id = ANY($1::int[]) ORDER BY {_QUEUE_LAST_SQL}, created_at, id
            """,
            ids,
        )
    counts = {}
    for r in rows:
        counts[r["score_status"]] = counts.get(r["score_status"], 0) + 1
    pending = [r for r in rows if r["score_status"] == "in_progress"]
    jobs_ahead = 0
    if ids is not None and pending:
        jobs_ahead = await pool.fetchval(
            f"""
            SELECT COUNT(*) FROM jobs
            WHERE status = ANY($2::text[]::job_status[]) AND id <> ALL($3::int[])
              AND ({_QUEUE_LAST_SQL}, created_at, id)
                  < (SELECT {_QUEUE_LAST_SQL}, created_at, id FROM jobs WHERE id = $1)
            """,
            pending[-1]["id"],
            pending_statuses,
            ids,
        )
    found = {r["id"] for r in rows}
    return {
        "counts": counts,
        "in_progress_ids": [r["id"] for r in pending],
        "missing_ids": [i for i in dict.fromkeys(ids or []) if i not in found],
        "jobs_ahead": jobs_ahead,
        "all_waiting_for_ai": bool(pending) and all(r["status"] == "WAITING_FOR_AI" for r in pending),
    }


async def agent_set_job_status(
    job_id: int, status: ApplicationStatus, note: Optional[str] = None
) -> Optional[dict]:
    """
    סוכן חיצוני מעביר משרה כלשהי לכל סטטוס (T47), גם אם המשתמש סימן אותה בעצמו. אותן השלכות כמו מהדשבורד
    (_application_status_effects, _applied_at_sql). מחזיר את המשרה בשדות של list_agent_jobs, עם previous_status,
    applied_at, agent_note ו-agent_updated_at, או None אם אינה קיימת.
    - הסטטוס השתנה: agent_note = note. בלי note ההערה מתאפסת, כי היא שייכת לסטטוס הקודם.
    - אותו סטטוס: שום עמודה לא משתנה (גם לא בחירת ארכיון ידנית). note שנשלח נשמר לבד.
    - pending על משרה שכבר pending אבל לא בפיד (stale, ארכיון, ignored): חוזרת לפיד. NULL נחשב pending.
    FOR UPDATE: previous_status נכון גם כשהמשתמש משנה את המשרה במקביל.
    """
    async with _status_change(EVENT_AGENT) as conn:
        current = await conn.fetchrow(
            """
            SELECT COALESCE(application_status, 'pending') AS application_status,
                   COALESCE(user_action, 'none') = 'none' AND NOT COALESCE(is_archived, FALSE) AS in_feed
            FROM jobs WHERE id = $1 FOR UPDATE
            """,
            job_id,
        )
        if current is None:
            return None
        previous = current["application_status"]
        status_changed = previous != status.value
        if status_changed or (status == ApplicationStatus.PENDING and not current["in_feed"]):
            user_action, is_archived = _application_status_effects(status)
            await conn.execute(
                f"""
                UPDATE jobs
                SET application_status = $1, user_action = $2, is_archived = $3,
                    applied_at = {_applied_at_sql("$1")},
                    agent_note = CASE WHEN $7::bool THEN $6 ELSE COALESCE($6, agent_note) END,
                    agent_updated_at = NOW(), updated_at = NOW()
                WHERE id = $4
                """,
                status.value,
                user_action,
                is_archived,
                job_id,
                list(_APPLIED_STAGES),
                note,
                status_changed,
            )
        elif note:
            await conn.execute(
                "UPDATE jobs SET agent_note = $2, agent_updated_at = NOW() WHERE id = $1", job_id, note
            )
        row = await conn.fetchrow(
            f"SELECT {_AGENT_JOB_COLUMNS}, applied_at, agent_note, agent_updated_at FROM jobs WHERE id = $2",
            list(APPLIED_STATUSES),
            job_id,
        )
    return {**_agent_job_row(row), "application_status": status.value, "previous_status": previous}


async def count_recent_jobs_by_source(source: str, hours: int = 24) -> int:
    """
    כמה משרות נוצרו מהמקור הזה ב-hours השעות האחרונות (חלון מתגלגל לפי created_at).
    משמש את המכסה היומית של משרות מסוכן (POST /agent/v1/jobs, T43). משרה שנמחקה לא נספרת.
    """
    pool = await get_pool()
    return await pool.fetchval(
        "SELECT COUNT(*) FROM jobs WHERE source = $1 AND created_at > NOW() - make_interval(hours => $2)",
        source,
        hours,
    )


async def set_agent_reason(job_ids: List[int], reason: str) -> int:
    """
    ההסבר של הסוכן למה שלח את המשרות (T43, T44): agent_reason. הקורא מעביר רק משרות שנוספו בבקשה
    הזו, כך שמשרה קיימת (כפולה) לא מקבלת הסבר. בניגוד ל-agent_note, אף פעולה ידנית לא מאפסת אותו.
    מחזיר כמה שורות עודכנו.
    """
    if not job_ids:
        return 0
    pool = await get_pool()
    result = await pool.execute(
        "UPDATE jobs SET agent_reason = $2 WHERE id = ANY($1::int[])",
        list(job_ids),
        reason,
    )
    return _affected(result)


async def set_agent_approval(job_id: int, approved: bool) -> bool:
    """אישור המשתמש לסוכן להגיש למשרה שהמערכת מצאה (T61), או ביטולו. False = אין משרה כזו."""
    pool = await get_pool()
    result = await pool.execute("UPDATE jobs SET agent_apply_approved = $2 WHERE id = $1", job_id, approved)
    return _affected(result) > 0


_APPLIED_SQL = "(application_status = ANY($1::text[]) OR applied_at IS NOT NULL)"


async def list_application_history(limit: int) -> List[dict]:
    """ההגשות האחרונות, לכיווני התפקיד (T61): title, score ו-outcome (application_status, באנגלית)."""
    pool = await get_pool()
    rows = await pool.fetch(
        f"""
        SELECT job_title AS title, {_AGENT_SCORE_SQL} AS score, application_status AS outcome FROM jobs
        WHERE {_APPLIED_SQL} AND job_title IS DISTINCT FROM url AND job_title IS NOT NULL
        ORDER BY applied_at DESC NULLS LAST, id DESC LIMIT $2
        """,
        list(APPLIED_STATUSES),
        limit,
    )
    return [dict(r) for r in rows]


async def list_job_links() -> List[dict]:
    """הקישורים של כל המשרות, להצעת חברות למעקב (T61): url, source_url, company, score, applied."""
    pool = await get_pool()
    rows = await pool.fetch(
        f"SELECT url, source_url, company, {_AGENT_SCORE_SQL} AS score, {_APPLIED_SQL} AS applied FROM jobs ORDER BY id DESC",
        list(APPLIED_STATUSES),
    )
    return [dict(r) for r in rows]


async def update_manual_job(url: str, company: str, title: str, description: str) -> bool:
    """
    מאפשר למשתמש לערוך פרטי משרה ב-UI ולשלוח אותה לניתוח AI מחדש.
    source = 'manual': מעכשיו החברה, הכותרת והתיאור הם של המשתמש. finish_analysis לא דורס אותם,
    ו-retry_job מחזיר אותה ל-AI ולא לסריקה (שהייתה דורסת את התיאור שהודבק).
    מחזיר False אם אין משרה עם ה-url הזה.
    """
    pool = await get_pool()
    result = await pool.execute(
        """
        UPDATE jobs SET
            status = 'WAITING_FOR_AI', source = 'manual', company = $2, job_title = $3,
            full_description = $4, scraped_at = NOW(), is_archived = FALSE, error_log = NULL,
            user_action = CASE WHEN user_action = 'stale' THEN 'none' ELSE user_action END  -- חזרה מ-'stale' (T27)
        WHERE url = $1
        """,
        url,
        company,
        title,
        description,
    )
    return _affected(result) > 0


# --- תחזוקה, מחיקה ושיקום ---


async def retry_job(url: str) -> Optional[str]:
    """
    מחזיר משרה לתור, לשלב שבו היא נכשלה:
    - משרה ידנית, או כישלון AI כשיש כבר תיאור -> WAITING_FOR_AI
    - כישלון בפענוח הלינק -> PENDING_RESOLVE
    - כל השאר -> WAITING_FOR_SCRAPE
    (קודם הכל הלך לסריקה: משרה ידנית ניסתה לסרוק URL מזויף, וכישלון resolve דילג על הפענוח)
    מחזיר את הסטטוס החדש, או None אם אין משרה עם ה-url הזה.
    """
    pool = await get_pool()
    return await pool.fetchval(
        """
        UPDATE jobs SET
            status = (CASE
                WHEN source = 'manual' THEN 'WAITING_FOR_AI'
                WHEN status = 'FAILED_ANALYSIS'
                     AND COALESCE(full_description, '') <> '' THEN 'WAITING_FOR_AI'
                WHEN status IN ('FAILED_RESOLVE', 'DUPLICATE') THEN 'PENDING_RESOLVE'
                ELSE 'WAITING_FOR_SCRAPE'
            END)::job_status,
            error_log = NULL, is_archived = FALSE,
            user_action = CASE WHEN user_action = 'stale' THEN 'none' ELSE user_action END,  -- חזרה מ-'stale' (T27)
            retry_count = 0, not_before = NULL  -- ניסיון ידני מתחיל ספירה מחדש
        WHERE url = $1
        RETURNING status::text
        """,
        url,
    )


# סטטוס "בטיפול" -> (חזרה לתור, כישלון סופי)
_IN_PROGRESS = {
    "RESOLVING": ("PENDING_RESOLVE", "FAILED_RESOLVE"),
    "SCRAPING": ("WAITING_FOR_SCRAPE", "FAILED_SCRAPE"),
    "ANALYZING": ("WAITING_FOR_AI", "FAILED_ANALYSIS"),
}


async def reset_stuck_jobs(max_attempts: int = 3) -> dict:
    """
    מנגנון בטיחות בהפעלה: משרות שנשארו "בטיפול" (השרת קרס / הופעל מחדש באמצע) חוזרות לתור.
    כל קריסה נספרת כניסיון: משרה שמפילה את השרת שוב ושוב (למשל Playwright שחורג
    מהזיכרון בשרת של 512MB) נכשלת אחרי max_attempts, במקום לולאה אינסופית של קריסות.
    מחזיר {סטטוס: כמה משרות טופלו}.
    """
    pool = await get_pool()
    counts = {}
    for stuck, (retry_status, failed_status) in _IN_PROGRESS.items():
        rows = await pool.fetch(
            """
            UPDATE jobs SET
                retry_count = retry_count + 1,
                status = (CASE WHEN retry_count + 1 < $4 THEN $2 ELSE $3 END)::job_status,
                error_log = CASE WHEN retry_count + 1 < $4 THEN error_log
                                 ELSE 'העיבוד נקטע ' || (retry_count + 1) || ' פעמים (השרת הופעל מחדש באמצע) - נעצר'
                            END,
                not_before = NULL
            WHERE status = $1
            RETURNING status::text
            """,
            stuck,
            retry_status,
            failed_status,
            max_attempts,
        )
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
    return counts


async def auto_archive_old_applications(days: int = 30) -> int:
    """
    הגשות שלא קיבלו מענה מעל `days` יום -> ghosted + ארכיון (כמו בעדכון ידני ל-ghosted).
    נספר מ-applied_at (מתי הוגשה המועמדות). קודם נספר מ-created_at, כך שמשרה שנוספה
    לפני חודש והוגשה אתמול סומנה מיד "ללא מענה".
    מחזיר את מספר המשרות שעודכנו.
    """
    async with _status_change(EVENT_AUTO) as conn:
        result = await conn.execute(
            """
            UPDATE jobs SET application_status = 'ghosted', is_archived = TRUE,
                updated_at = NOW()  -- זמן הכניסה לארכיון (T17), לא רק דרך הטריגר
            WHERE application_status = 'applied'
              AND applied_at < NOW() - make_interval(days => $1)
            """,
            days,
        )
    return int(result.split()[-1])


async def auto_archive_stale_feed_jobs(days: int = 7) -> int:
    """
    משרה בפיד שלא נגעו בה `days` ימים (T27) -> ארכיון עם user_action = 'stale' (הדשבורד מציג "ירדה מהפיד").
    "בפיד" = COMPLETED, לא בארכיון, application_status NULL/'pending' ו-user_action NULL/'none'.
    משרה שסומנה, הוגשה או התקדמה בשלב לא נוגעים בה.
    הגיל נמדד מ-GREATEST(COALESCE(analyzed_at, created_at), updated_at): updated_at (הטריגר
    update_jobs_updated_at, ו-update_user_action במפורש) מתעדכן בכל נגיעה, ובפרט בחזרה מהארכיון
    (action=none), כך שמשרה שהוחזרה לא תחזור לארכיון באותו סבב אלא רק אחרי `days` ימים נוספים.
    updated_at = NOW() מפורש: מחיקת הארכיון (T17) סופרת מכאן. מחזיר את מספר המשרות שהועברו.
    """
    pool = await get_pool()
    result = await pool.execute(
        """
        UPDATE jobs SET is_archived = TRUE, user_action = 'stale',
            updated_at = NOW()  -- זמן הכניסה לארכיון (T17), לא רק דרך הטריגר
        WHERE status = 'COMPLETED'
          AND is_archived = FALSE
          AND COALESCE(application_status, 'pending') = 'pending'
          AND COALESCE(user_action, 'none') = 'none'
          AND GREATEST(COALESCE(analyzed_at, created_at), updated_at)
              < NOW() - make_interval(days => $1)
        """,
        days,
    )
    return int(result.split()[-1])


# T58: ניקוי הארכיון (ידני ואוטומטי) לא מוחק הגשה: דחייה וללא מענה נכנסות לארכיון, והן הזיכרון של מה
# שהוגש. applied_at: גם משרה שהוגשה ואחר כך סומנה not_relevant נשארת ("הגשתי" שבוטל מאפס אותו, ונמחק).
# NULL נחשב pending ונמחק. הגשה נמחקת רק במחיקה מפורשת של המשרה (delete_job_by_url).
_NOT_APPLIED_SQL = (
    f"COALESCE(application_status, 'pending') NOT IN ({', '.join(repr(s) for s in APPLIED_STATUSES)}) "
    "AND applied_at IS NULL"
)


async def clear_archived_jobs() -> int:
    """
    מחיקה פיזית של המשרות שבארכיון, חוץ מהגשות (_NOT_APPLIED_SQL). מחזיר כמה נמחקו (0 כשאין מה למחוק).
    """
    pool = await get_pool()
    return _affected(
        await pool.execute(f"DELETE FROM jobs WHERE is_archived = TRUE AND {_NOT_APPLIED_SQL}")
    )


async def delete_archived_older_than(days: int) -> int:
    """
    מחיקה אוטומטית מהארכיון (T17): משרות בארכיון יותר מ-`days` ימים. מחזיר כמה נמחקו.
    אין עמודה של "מתי נכנסה לארכיון", ולכן נמדד לפי updated_at: שלושת ה-UPDATE-ים שמעבירים לארכיון
    (update_user_action, update_application_status, auto_archive_old_applications,
    auto_archive_stale_feed_jobs) כותבים
    updated_at = NOW() במפורש, והטריגר update_jobs_updated_at מעדכן אותו בכל UPDATE אחר, כך
    ש-updated_at >= זמן הכניסה לארכיון. נגיעה מאוחרת בשורה (למשל שינוי סטטוס בתוך הארכיון) רק
    דוחה את המחיקה, אף פעם לא מקדימה אותה.
    לא נמחקות לעולם: הגשות, בכל שלב (T58, _NOT_APPLIED_SQL), ומשרות שאינן בארכיון (is_archived = FALSE).
    """
    pool = await get_pool()
    return _affected(
        await pool.execute(
            f"""
            DELETE FROM jobs
            WHERE is_archived = TRUE
              AND updated_at < NOW() - make_interval(days => $1)
              AND {_NOT_APPLIED_SQL}
            """,
            days,
        )
    )


async def delete_job_by_url(url: str) -> int:
    """
    מחיקת משרה לפי קישור: url הנוכחי או source_url (הקישור המקורי שנשלח).
    קודם רק url = $1: קישור שכבר פוענח (מקוצר / HireMeTech) לא נמחק, ובדיקת הכפילות עדיין מצאה אותו, כך
    ש"סריקה מחדש" שלו לא עשתה כלום.
    קישור אחר לאותה מודעה (find_existing_job כן מזהה אותו) לא מוחק: מחיקה כפולה הייתה מוחקת משרה שנייה.
    קישור שתואם ליותר משורה אחת (רק בנתונים ישנים - ה-intake וה-resolver בודקים כפילות): כולן
    נמחקות, כדי שאחרי המחיקה הקישור באמת לא יהיה במערכת. מחזיר כמה נמחקו (0 = לא הייתה משרה כזו).
    """
    pool = await get_pool()
    return _affected(
        await pool.execute("DELETE FROM jobs WHERE url = $1 OR source_url = $1", url)
    )


async def delete_job_by_id(job_id: int):
    """מחיקת משרה לפי מזהה פנימי (ID)."""
    pool = await get_pool()
    await pool.execute("DELETE FROM jobs WHERE id = $1", job_id)

# --- בוטים: הודעות נכנסות והתראות על ציון ---

# משרה במצב סופי: אין עוד שלב בצינור שיעבוד עליה מעצמו (FAILED_* נקבע רק אחרי כל הניסיונות)
NOTIFY_FINAL_STATUSES = (
    "COMPLETED", "FAILED_RESOLVE", "FAILED_SCRAPE", "FAILED_ANALYSIS", "NO_DATA", "DUPLICATE",
)


async def claim_inbound_message(channel: str, message_id: str) -> bool:
    """True בפעם הראשונה שההודעה מגיעה, False אם כבר טופלה (webhook שנשלח שוב)."""
    pool = await get_pool()
    inserted = await pool.fetchval(
        """
        INSERT INTO inbound_messages (channel, message_id) VALUES ($1, $2)
        ON CONFLICT DO NOTHING RETURNING 1
        """,
        channel,
        message_id,
    )
    return inserted is not None


async def prune_inbound_messages(days: int = 8) -> int:
    """Meta שולחת שוב עד 7 ימים; מעבר לזה אין צורך לזכור את ה-id."""
    pool = await get_pool()
    result = await pool.execute(
        "DELETE FROM inbound_messages WHERE received_at < NOW() - make_interval(days => $1)", days
    )
    return int(result.split()[-1])


# כמה זמן אחרי ההודעה של המשתמש עוד שולחים לו את הציון (לכל ערוץ: notifier.CHANNEL_WINDOW_HOURS).
# אחרי זה ההתראה לא נשלחת ולא מנוסה שוב בכל צעד של הצינור.
NOTIFY_WINDOW_HOURS = 24


async def add_job_notification(job_id: int, channel: str, recipient: str) -> None:
    """
    קישור שנשלח שוב (גם אחרי שכבר קיבל ציון) מקבל את התוצאה שוב: השורה מתאפסת ונספרת
    מעכשיו (חלון 24 השעות נפתח מחדש עם ההודעה החדשה).
    """
    pool = await get_pool()
    await pool.execute(
        """
        INSERT INTO job_notifications (job_id, channel, recipient) VALUES ($1, $2, $3)
        ON CONFLICT (job_id, channel, recipient)
        DO UPDATE SET notified_at = NULL, created_at = NOW()
        """,
        job_id,
        channel,
        recipient,
    )


async def _move_notifications(conn, from_job_id: int, to_job_id: int) -> None:
    """משרה שהתבררה ככפולה (DUPLICATE אחרי פענוח): מי שחיכה לה יקבל את הציון של המשרה המקורית."""
    await conn.execute(
        """
        INSERT INTO job_notifications (job_id, channel, recipient, created_at)
        SELECT $2, channel, recipient, created_at FROM job_notifications
        WHERE job_id = $1 AND notified_at IS NULL
        ON CONFLICT (job_id, channel, recipient)
        DO UPDATE SET notified_at = NULL, created_at = EXCLUDED.created_at
        """,
        from_job_id,
        to_job_id,
    )
    await conn.execute("DELETE FROM job_notifications WHERE job_id = $1", from_job_id)


async def pending_job_notifications(
    channels: List[str], window_hours: int = NOTIFY_WINDOW_HOURS
) -> List[dict]:
    """התראות שעוד לא נשלחו, על משרות שהגיעו למצב סופי, בתוך החלון (שעות מההודעה)."""
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT n.job_id, n.channel, n.recipient, j.status::text AS status, j.company, j.job_title,
               j.source_url, j.url, j.error_log, j.analysis_result
        FROM job_notifications n JOIN jobs j ON j.id = n.job_id
        WHERE n.notified_at IS NULL AND n.channel = ANY($1::text[])
          AND j.status::text = ANY($2::text[])
          AND n.created_at > NOW() - make_interval(hours => $3)
        ORDER BY n.created_at
        """,
        list(channels),
        list(NOTIFY_FINAL_STATUSES),
        window_hours,
    )
    jobs = []
    for row in rows:
        job = dict(row)
        analysis = job.pop("analysis_result")
        if isinstance(analysis, str):
            try:
                analysis = json.loads(analysis)
            except ValueError:
                analysis = None
        job["analysis"] = analysis if isinstance(analysis, dict) else {}
        jobs.append(job)
    return jobs


async def mark_job_notified(job_id: int, channel: str, recipient: str) -> None:
    pool = await get_pool()
    await pool.execute(
        """
        UPDATE job_notifications SET notified_at = NOW()
        WHERE job_id = $1 AND channel = $2 AND recipient = $3
        """,
        job_id,
        channel,
        recipient,
    )


# --- טוקנים של סוכנים חיצוניים (agent_tokens, T37) ---

# מה שמוחזר לניהול הטוקנים. בלי token_hash: גם ה-hash לא יוצא מהשרת.
_AGENT_TOKEN_COLUMNS = "id, name, token_prefix, scopes, created_at, last_used_at, revoked_at"


async def create_agent_token(name: str, token_hash: str, token_prefix: str) -> dict:
    """שומר טוקן חדש (רק ה-hash והתחילית). ה-scopes מברירת המחדל של הטבלה."""
    pool = await get_pool()
    row = await pool.fetchrow(
        f"""
        INSERT INTO agent_tokens (name, token_hash, token_prefix) VALUES ($1, $2, $3)
        RETURNING {_AGENT_TOKEN_COLUMNS}
        """,
        name,
        token_hash,
        token_prefix,
    )
    return dict(row)


async def list_agent_tokens() -> List[dict]:
    """כל הטוקנים, כולל מבוטלים (revoked_at), החדשים קודם."""
    pool = await get_pool()
    rows = await pool.fetch(f"SELECT {_AGENT_TOKEN_COLUMNS} FROM agent_tokens ORDER BY id DESC")
    return [dict(r) for r in rows]


async def revoke_agent_token(token_id: int) -> bool:
    """ביטול רך (revoked_at). ביטול חוזר לא משנה את הזמן המקורי. False = אין טוקן עם ה-id הזה."""
    pool = await get_pool()
    result = await pool.execute(
        "UPDATE agent_tokens SET revoked_at = COALESCE(revoked_at, NOW()) WHERE id = $1",
        token_id,
    )
    return _affected(result) > 0


async def use_agent_token(token_hash: str) -> Optional[dict]:
    """
    אימות בקשה של סוכן: טוקן פעיל (לא מבוטל) עם ה-hash הזה, ועדכון last_used_at באותה שאילתה.
    None = אין טוקן כזה או שבוטל.
    """
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        UPDATE agent_tokens SET last_used_at = NOW()
        WHERE token_hash = $1 AND revoked_at IS NULL
        RETURNING id, name, scopes
        """,
        token_hash,
    )
    return dict(row) if row else None
