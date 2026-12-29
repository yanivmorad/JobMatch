# src/db/postgres.py
import asyncio
import logging
import os

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg
from dotenv import load_dotenv

logger = logging.getLogger("JobMatchServer")

load_dotenv()

_pool = None
_pool_lock = None

# כל הערכים של ה-Enum. ערכים חדשים מתווספים כאן בלבד (ADD VALUE IF NOT EXISTS).
JOB_STATUSES = (
    "NEW",
    "PENDING_RESOLVE",
    "RESOLVING",
    "WAITING_FOR_SCRAPE",
    "SCRAPING",
    "WAITING_FOR_AI",
    "ANALYZING",
    "COMPLETED",
    "FAILED_RESOLVE",
    "FAILED_SCRAPE",
    "FAILED_ANALYSIS",
    "NO_DATA",
    "DUPLICATE",
)


# פרמטרים במחרוזת החיבור שאינם של asyncpg: asyncpg שולח פרמטר לא מוכר לשרת כהגדרת
# session ("unrecognized configuration parameter"). Neon מוסיף channel_binding=require כברירת מחדל.
_UNSUPPORTED_DSN_PARAMS = {"channel_binding"}


def _clean_dsn(dsn: str) -> str:
    parts = urlsplit(dsn)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in _UNSUPPORTED_DSN_PARAMS]
    return urlunsplit(parts._replace(query=urlencode(query)))


def _pool_settings(dsn_host: str) -> dict:
    """
    - min_size קטן: ברירת המחדל של asyncpg פותחת 10 חיבורים מראש.
    - max_inactive_connection_lifetime: חיבור רדום נסגר אחרי דקה. Neon (חינמי) נרדם אחרי
      5 דקות בלי פעילות וסוגר את החיבורים; חיבור ישן ב-pool היה נכשל בבקשה הבאה.
    - pooler של Neon (PgBouncer, host עם "-pooler"): בלי מטמון prepared statements.
    """
    try:
        max_size = max(1, int(os.getenv("DB_POOL_MAX") or 5))
    except ValueError:
        max_size = 5
    settings = {"min_size": 1, "max_size": max_size, "max_inactive_connection_lifetime": 60}
    if "-pooler" in (dsn_host or ""):
        settings["statement_cache_size"] = 0
    return settings


def _connect_kwargs() -> dict:
    """
    DATABASE_URL (Neon / Supabase / Render) מקבל עדיפות.
    אחרת - משתני PG_* הישנים, לסביבה מקומית.
    נקרא בזמן יצירת ה-pool (ולא בזמן import) כדי שאפשר יהיה להחליף DB בבדיקות.
    """
    dsn = (os.getenv("DATABASE_URL") or "").strip()
    if dsn:
        return {"dsn": _clean_dsn(dsn), **_pool_settings(urlsplit(dsn).hostname)}
    return {
        **_pool_settings(os.getenv("PG_HOST", "localhost")),
        "user": os.getenv("PG_USER"),
        "password": os.getenv("PG_PASSWORD"),
        "database": os.getenv("PG_DB"),
        "host": os.getenv("PG_HOST", "localhost"),
        "port": int(os.getenv("PG_PORT", 5432)),
    }


async def get_pool():
    global _pool, _pool_lock
    if _pool is not None:
        return _pool

    if _pool_lock is None:
        _pool_lock = asyncio.Lock()

    async with _pool_lock:
        if _pool is None:
            # הערה: asyncpg מחזיר ערכי Enum כ-str כברירת מחדל, ולכן אין צורך ב-set_type_codec.
            # (הקריאה הקודמת ל-set_type_codec נכשלה על DB ריק, כי הטיפוס עוד לא היה קיים)
            pool = await asyncpg.create_pool(**_connect_kwargs())
            try:
                async with pool.acquire() as conn:
                    await init_db(conn)
            except Exception:
                await pool.close()
                raise
            _pool = pool

    return _pool


async def close_pool():
    """סוגר את ה-pool (בכיבוי השרת ובין בדיקות)."""
    global _pool, _pool_lock
    if _pool is not None:
        await _pool.close()
    _pool = None
    _pool_lock = None


# סטטוסים שמשמעותם "הגשתי" (גם אם התקדם לראיון / נדחה / לא חזרו)
APPLIED_STATUSES = ("applied", "phone_screen", "interview", "rejected", "ghosted")

# ה-scopes שטוקן סוכן חדש מקבל (agent_tokens.scopes DEFAULT). jobs:write = שליחת משרות (T43)
AGENT_TOKEN_DEFAULT_SCOPES = ("applications:read", "applications:write", "jobs:write")
AGENT_TOKEN_DEFAULT_SCOPES_SQL = "ARRAY[" + ", ".join(f"'{s}'" for s in AGENT_TOKEN_DEFAULT_SCOPES) + "]"


# מי שינה את סטטוס ההגשה (application_events.source). טריגר לא יודע מי הקורא, ולכן ה-repository מעביר
# סוכן / תחזוקה במשתנה session מקומי לטרנזקציה (_status_change). בלי המשתנה: המשתמש (הדשבורד).
EVENT_SOURCE_SETTING = "jobmatch.event_source"
EVENT_USER, EVENT_AGENT, EVENT_AUTO, EVENT_BACKFILL = "user", "agent", "auto", "backfill"


# המצב של משרה שנמצאה בלוח של חברה במעקב (discovered_postings.state, T61). רק משרות שעברו את הסינון נשמרות:
#   new      - עוד לא הוחלט. skip_reason (over_limit / unranked): דורגה ולא נבחרה, ותתמודד שוב בהרצה הבאה
#   selected - נבחרה ונכנסה לצינור (job_id. NULL = המשתמש מחק אותה, והיא לא תיבחר שוב)
#   skipped  - סופי: skip_reason הוא blocker / low_chance / low_interest / duplicate
DISCOVERY_STATES = ("new", "selected", "skipped")
STATE_NEW, STATE_SELECTED, STATE_SKIPPED = DISCOVERY_STATES

# נעילת ה-migrations: שני שרתים שעולים יחד מחכים זה לזה (T58, T61)
_MIGRATION_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('jobmatch.application_events'))"


def analysis_int_sql(
    key: str, low: int = -(2**31), high: int = 2**31 - 1, column: str = "analysis_result"
) -> str:
    """
    מספר מתוך ניתוח שהוא אובייקט (נתונים ישנים, פגומים או מחוץ לטווח -> NULL). הטווח נבדק ב-CASE נפרד: רק
    אחרי שידוע שזה מספר, וכדי שמספר ענק לא יפיל את השאילתה בהמרה ל-int.
    """
    value = f"({column} ->> '{key}')::numeric"
    return (
        f"(CASE WHEN jsonb_typeof({column}) = 'object' "
        f"AND jsonb_typeof({column} -> '{key}') = 'number' "
        f"THEN CASE WHEN {value} BETWEEN {low} AND {high} THEN round({value})::int END END)"
    )


async def _migrate_applied_at(conn):
    """
    applied_at = מתי הוגשה המועמדות (הארכוב האוטומטי סופר ממנו 30 יום, ולא מ-created_at).
    ב-DB ישן העמודה נוספת וממולאת פעם אחת מ-updated_at: זה קירוב (זמן העדכון האחרון של
    השורה, כלומר לא לפני ההגשה), כך שמשרה לא תסומן ghosted מוקדם מדי.
    """
    exists = await conn.fetchval(
        """
        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = current_schema() AND table_name = 'jobs' AND column_name = 'applied_at'
        )
        """
    )
    if exists:
        return
    await conn.execute(
        "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS applied_at TIMESTAMP WITH TIME ZONE"
    )
    await conn.execute(
        """
        UPDATE jobs SET applied_at = COALESCE(updated_at, created_at)
        WHERE applied_at IS NULL AND application_status = ANY($1::text[])
        """,
        list(APPLIED_STATUSES),
    )


async def _migrate_application_events(conn):
    """
    T58: זיכרון ההגשות - שורה לכל שינוי אמיתי של application_status, עם הציון ברגע המעבר.
    טריגר ולא כתיבה ב-repository: הוא רץ בתוך ה-UPDATE עצמו (אטומי, וה-from נכון גם במקביל), ואף מסלול,
    קיים או עתידי, לא יכול לשכוח אותו. עדכון לאותו סטטוס (NULL = pending) לא יוצר אירוע.

    הגשות מלפני הטבלה נרשמות פעם אחת, כשהטבלה נוצרת: applied ב-applied_at, ואם מאז השתנה הסטטוס, הסטטוס
    הנוכחי ב-updated_at (זמן משוער), עם הציון הנוכחי. הכל בטרנזקציה אחת: נפילה באמצע לא משאירה טבלה בלי
    ה-backfill, והנעילה של jobs (מה-FK והטריגר) מונעת שינוי סטטוס שנופל בין ה-backfill לטריגר.
    """
    async with conn.transaction():
        # שני שרתים שעולים יחד: השני מחכה, ואז רואה שהטבלה כבר קיימת
        await conn.execute(_MIGRATION_LOCK_SQL)
        exists = await conn.fetchval("SELECT to_regclass('application_events') IS NOT NULL")
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS application_events (
                id BIGSERIAL PRIMARY KEY,
                job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                from_status TEXT NOT NULL,
                to_status TEXT NOT NULL,
                score INTEGER,
                source TEXT NOT NULL,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_application_events_job_id ON application_events(job_id)"
        )
        # clock_timestamp ולא NOW(): טרנזקציה שחיכתה לנעילה של השורה התחילה לפני האירוע שקדם לה
        await conn.execute(
            f"""
            CREATE OR REPLACE FUNCTION log_application_event()
            RETURNS TRIGGER AS $$
            BEGIN
                INSERT INTO application_events (job_id, from_status, to_status, score, source, created_at)
                VALUES (
                    NEW.id,
                    COALESCE(OLD.application_status, 'pending'),
                    COALESCE(NEW.application_status, 'pending'),
                    {analysis_int_sql("suitability_score", 0, 100, "NEW.analysis_result")},
                    COALESCE(NULLIF(current_setting('{EVENT_SOURCE_SETTING}', TRUE), ''), '{EVENT_USER}'),
                    clock_timestamp()
                );
                RETURN NULL;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        await conn.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_trigger
                    WHERE tgname = 'log_jobs_application_event' AND tgrelid = 'jobs'::regclass
                ) THEN
                    CREATE TRIGGER log_jobs_application_event
                    AFTER UPDATE OF application_status ON jobs
                    FOR EACH ROW
                    WHEN (COALESCE(OLD.application_status, 'pending')
                          IS DISTINCT FROM COALESCE(NEW.application_status, 'pending'))
                    EXECUTE FUNCTION log_application_event();
                END IF;
            END $$;
            """
        )
        if exists:
            return
        score = analysis_int_sql("suitability_score", 0, 100)
        # applied_at חסר = דחייה / ללא מענה שסומנה בלי "הגשתי" לפניה: אין זמן הגשה, ולא ממציאים אירוע
        await conn.execute(
            f"""
            INSERT INTO application_events (job_id, from_status, to_status, score, source, created_at)
            SELECT job_id, from_status, to_status, score, '{EVENT_BACKFILL}', created_at
            FROM (
                SELECT id AS job_id, 1 AS step, 'pending' AS from_status, 'applied' AS to_status,
                       {score} AS score, COALESCE(applied_at, updated_at, created_at, NOW()) AS created_at
                FROM jobs
                WHERE application_status = 'applied'
                   OR (application_status = ANY($1::text[]) AND applied_at IS NOT NULL)
                UNION ALL
                SELECT id, 2, CASE WHEN applied_at IS NULL THEN 'pending' ELSE 'applied' END, application_status,
                       {score}, COALESCE(GREATEST(updated_at, applied_at), created_at, NOW())
                FROM jobs
                WHERE application_status = ANY($1::text[]) AND application_status <> 'applied'
            ) AS past
            ORDER BY job_id, step
            """,
            list(APPLIED_STATUSES),
        )


async def _migrate_discovery(conn):
    """
    T61: משרות נבחרות. חברות במעקב, המשרות שנמצאו אצלן, והגדרות (שורה אחת, id = 1, עם מצב ההרצה).
    - tracked_companies.ref: BoardRef כ-JSON, כולל הטוקן הציבורי של Comeet. לא יוצא ב-API.
    - discovered_postings.description: רק עד ההחלטה (state = new), כדי לא להוריד שוב את התיאור.
    - discovery_settings.run_*: ההרצה הנוכחית או האחרונה. run_lock_at = סימן החיים שלה (NULL = לא רצה),
      run_claim עולה בכל תפיסה, כך שהרצה שאיבדה את הנעילה לא כותבת על זו שהחליפה אותה.
    - jobs.is_discovery: המערכת מצאה את המשרה. לא נשענים על source, כי עריכה ידנית הופכת אותו ל-manual,
      והסוכן היה יכול להגיש בלי אישור (agent_apply_approved).
    """
    async with conn.transaction():
        await conn.execute(_MIGRATION_LOCK_SQL)
        await conn.execute(
            "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS agent_apply_approved BOOLEAN NOT NULL DEFAULT FALSE"
        )
        await conn.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS is_discovery BOOLEAN NOT NULL DEFAULT FALSE")
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tracked_companies (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                platform TEXT NOT NULL,
                board_key TEXT UNIQUE NOT NULL,
                ref JSONB NOT NULL,
                active BOOLEAN NOT NULL DEFAULT TRUE,
                open_count INTEGER,
                matched_count INTEGER,
                last_scan_at TIMESTAMP WITH TIME ZONE,
                last_ok_at TIMESTAMP WITH TIME ZONE,
                last_error TEXT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """
        )
        await conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS discovered_postings (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES tracked_companies(id) ON DELETE CASCADE,
                external_id TEXT NOT NULL,
                title TEXT NOT NULL,
                location TEXT,
                url TEXT NOT NULL,
                published_at TIMESTAMP WITH TIME ZONE,
                first_seen_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                last_seen_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                description TEXT,
                state TEXT NOT NULL DEFAULT '{STATE_NEW}',
                skip_reason TEXT,
                chance INTEGER,
                interest INTEGER,
                career_step TEXT,
                reason TEXT,
                decided_at TIMESTAMP WITH TIME ZONE,
                job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
                UNIQUE (company_id, external_id)
            )
            """
        )
        # job_id: בלי אינדקס כל מחיקת משרה סורקת את הטבלה (ON DELETE SET NULL)
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_discovered_postings_job_id ON discovered_postings(job_id)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_discovered_postings_state ON discovered_postings(state)")
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS discovery_settings (
                id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
                enabled BOOLEAN NOT NULL DEFAULT FALSE,
                include TEXT[] NOT NULL DEFAULT '{}',
                exclude TEXT[] NOT NULL DEFAULT '{}',
                locations TEXT[] NOT NULL DEFAULT ARRAY['ישראל'],
                allow_remote BOOLEAN NOT NULL DEFAULT FALSE,
                daily_limit INTEGER NOT NULL DEFAULT 5,
                roles TEXT[] NOT NULL DEFAULT '{}',
                role_suggestions JSONB NOT NULL DEFAULT '[]',
                roles_model TEXT,
                roles_suggested_at TIMESTAMP WITH TIME ZONE,
                changed_at TIMESTAMP WITH TIME ZONE,
                run_claim INTEGER NOT NULL DEFAULT 0,
                run_requested_at TIMESTAMP WITH TIME ZONE,
                run_started_at TIMESTAMP WITH TIME ZONE,
                run_finished_at TIMESTAMP WITH TIME ZONE,
                run_lock_at TIMESTAMP WITH TIME ZONE,
                run_scanned INTEGER NOT NULL DEFAULT 0,
                run_new INTEGER NOT NULL DEFAULT 0,
                run_matched INTEGER NOT NULL DEFAULT 0,
                run_selected INTEGER NOT NULL DEFAULT 0,
                run_error TEXT,
                run_note TEXT,
                last_triage_at TIMESTAMP WITH TIME ZONE
            )
            """
        )
        await conn.execute("INSERT INTO discovery_settings (id) VALUES (1) ON CONFLICT DO NOTHING")


async def init_db(conn):
    """
    יוצר / מעדכן את הסכמה. כל הפעולות idempotent, כך שבטוח להריץ שוב ושוב:
    על DB ריק (Docker / Neon) ועל DB קיים שנוצר בגרסה ישנה.
    """
    # 1. טיפוס הסטטוס
    await conn.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'job_status') THEN
                CREATE TYPE job_status AS ENUM ('NEW');
            END IF;
        END $$;
        """
    )
    # כל ערך בנפרד: ADD VALUE IF NOT EXISTS (Postgres 12+)
    for status in JOB_STATUSES:
        await conn.execute(f"ALTER TYPE job_status ADD VALUE IF NOT EXISTS '{status}'")

    # 2. הטבלה (נוצרת רק אם לא קיימת)
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id SERIAL PRIMARY KEY,
            url TEXT UNIQUE NOT NULL,
            source_url TEXT,
            status job_status DEFAULT 'NEW',
            company TEXT DEFAULT 'Identifying...',
            job_title TEXT DEFAULT 'Identifying...',
            source TEXT,
            full_description TEXT,
            analysis_result JSONB,
            user_action TEXT DEFAULT 'none',
            application_status TEXT DEFAULT 'pending',
            applied_at TIMESTAMP WITH TIME ZONE,
            is_archived BOOLEAN DEFAULT FALSE,
            error_log TEXT,
            retry_count INTEGER NOT NULL DEFAULT 0,
            not_before TIMESTAMP WITH TIME ZONE,
            agent_note TEXT,
            agent_updated_at TIMESTAMP WITH TIME ZONE,
            agent_reason TEXT,
            agent_apply_approved BOOLEAN NOT NULL DEFAULT FALSE,
            is_discovery BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            scraped_at TIMESTAMP WITH TIME ZONE,
            analyzed_at TIMESTAMP WITH TIME ZONE
        );
        """
    )

    # 3. Migrations לטבלאות שנוצרו בגרסאות קודמות
    await conn.execute(
        "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()"
    )
    await conn.execute(
        "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS application_status TEXT DEFAULT 'pending'"
    )
    await _migrate_applied_at(conn)
    # source_url = הקישור כפי שהמשתמש שלח אותו. url מוחלף אחרי פענוח (HireMeTech -> אתר החברה),
    # ובלי source_url אותה משרה שנשלחה שוב לא זוהתה ככפולה עד אחרי פענוח נוסף בדפדפן.
    await conn.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS source_url TEXT")
    await conn.execute("UPDATE jobs SET source_url = url WHERE source_url IS NULL")
    # retry_count: כמה ניסיונות כושלים (תקלה זמנית / קריסת שרת באמצע) - אחרי MAX_JOB_ATTEMPTS המשרה נכשלת.
    # not_before: ניסיון חוזר מתוזמן (backoff) - ה-worker לא לוקח את המשרה לפני הזמן הזה.
    await conn.execute(
        "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS retry_count INTEGER NOT NULL DEFAULT 0"
    )
    await conn.execute(
        "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS not_before TIMESTAMP WITH TIME ZONE"
    )
    # T37: מה סוכן חיצוני (Manus) כתב בעדכון הסטטוס האחרון שלו (למשל "מייל דחייה מ-1.12"), ומתי.
    # NULL = הסוכן לא עדכן את המשרה. מוצג בדשבורד ליד סטטוס ההגשה.
    await conn.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS agent_note TEXT")
    await conn.execute(
        "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS agent_updated_at TIMESTAMP WITH TIME ZONE"
    )
    # T44: למה הסוכן שלח את המשרה (POST /agent/v1/jobs). בניגוד ל-agent_note, פעולה ידנית לא מאפסת אותו.
    await conn.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS agent_reason TEXT")

    # הפרופיל (קורות חיים + הקשר אישי). קודם נשמר רק בקבצים ב-data/, שנמחקים בכל דיפלוי
    # ב-Render (דיסק זמני) - עריכה בלשונית הפרופיל הייתה נעלמת.
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS profile (
            key TEXT PRIMARY KEY,
            content TEXT NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
        )
        """
    )
    # updated_at = מתי התוכן נשמר לאחרונה ("עודכן לאחרונה" במסך הפרופיל). DB חדש מקבל אותו מה-CREATE
    # למעלה, עם DEFAULT NOW(). ה-ALTER הזה רק לטבלה ישנה שנוצרה בלעדיו: שם בלי DEFAULT בכוונה, כדי
    # שהשורות הקיימות יישארו NULL ("לא ידוע") ולא יקבלו את זמן הדיפלוי כאילו נשמרו עכשיו.
    # profile_service כותב updated_at במפורש בכל INSERT / UPDATE, כך שהוא לא תלוי ב-DEFAULT.
    await conn.execute(
        "ALTER TABLE profile ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE"
    )

    # שימוש יומי ב-API של ה-AI (לפי יום פסיפיק - כמו איפוס המכסה של Gemini), שורד הפעלה מחדש
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS api_usage (
            day DATE NOT NULL,
            model TEXT NOT NULL,
            requests INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, model)
        )
        """
    )

    # בוטים (וואטסאפ, ובהמשך טלגרם): הודעה נכנסת נרשמת לפי ה-id שלה, כי Meta שולחת
    # webhook שוב (עד 7 ימים) כשהשרת לא ענה בזמן, למשל כשהוא ישן ב-Render החינמי.
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS inbound_messages (
            channel TEXT NOT NULL,
            message_id TEXT NOT NULL,
            received_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            PRIMARY KEY (channel, message_id)
        )
        """
    )
    # למי לשלוח את הציון כשהמשרה מסתיימת. נמחק יחד עם המשרה.
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS job_notifications (
            job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
            channel TEXT NOT NULL,
            recipient TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            notified_at TIMESTAMP WITH TIME ZONE,
            PRIMARY KEY (job_id, channel, recipient)
        )
        """
    )

    # T37: טוקנים מוגבלים לסוכנים חיצוניים (/agent/v1). הטוקן עצמו לא נשמר, רק ה-sha256 שלו.
    # token_prefix = תחילת הטוקן, לזיהוי ברשימה. ביטול = revoked_at (לא מוחקים, כדי שיישאר תיעוד).
    await conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS agent_tokens (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            token_hash TEXT UNIQUE NOT NULL,
            token_prefix TEXT NOT NULL,
            scopes TEXT[] NOT NULL DEFAULT {AGENT_TOKEN_DEFAULT_SCOPES_SQL},
            created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            last_used_at TIMESTAMP WITH TIME ZONE,
            revoked_at TIMESTAMP WITH TIME ZONE
        )
        """
    )
    # T43: jobs:write (POST /agent/v1/jobs) נכנס לברירת המחדל גם בטבלה שכבר קיימת. רק טוקן חדש מקבל
    # אותו: טוקנים קיימים לא משתנים (החלטת המשתמש: יוצרים טוקן חדש). SET DEFAULT אידמפוטנטי.
    await conn.execute(
        f"ALTER TABLE agent_tokens ALTER COLUMN scopes SET DEFAULT {AGENT_TOKEN_DEFAULT_SCOPES_SQL}"
    )

    # 4. טריגר updated_at
    await conn.execute(
        """
        CREATE OR REPLACE FUNCTION update_updated_at_column()
        RETURNS TRIGGER AS $$
        BEGIN
            NEW.updated_at = NOW();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    await conn.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'update_jobs_updated_at') THEN
                CREATE TRIGGER update_jobs_updated_at
                BEFORE UPDATE ON jobs
                FOR EACH ROW
                EXECUTE FUNCTION update_updated_at_column();
            END IF;
        END $$;
        """
    )

    # T58: application_events (טבלה, טריגר, והגשות קיימות). אחרי כל העמודות של jobs שהיא קוראת
    await _migrate_application_events(conn)
    # T61: חברות במעקב, המשרות שלהן, הגדרות, והאישור לסוכן על jobs
    await _migrate_discovery(conn)

    # 5. אינדקסים
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status)")
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_jobs_source_url ON jobs(source_url)"
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_jobs_updated_at ON jobs(updated_at)"
    )
    logger.info("✅ Database schema is ready")
