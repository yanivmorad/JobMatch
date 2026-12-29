# src/models/job_models.py
from datetime import date, datetime
from typing import Annotated, List, Literal, Optional
from urllib.parse import urlsplit

from fastapi import Path
from pydantic import BaseModel, ConfigDict, Field, field_validator

from services.link_extractor import normalize_job_url


# מזהה משרה בנתיב (/jobs/{job_id}): העמודה id היא SERIAL (int32). ערך מחוץ לטווח הגיע ל-asyncpg
# (DataError) והחזיר 500; עכשיו האימות של FastAPI עונה 422 לפני השאילתה.
INT32_MAX = 2**31 - 1
JobId = Annotated[int, Path(ge=1, le=INT32_MAX)]


class JobSubmission(BaseModel):
    urls: List[str]

    @field_validator("urls")
    @classmethod
    def _normalizable_urls(cls, urls: List[str]) -> List[str]:
        """
        קישור שאי אפשר לנרמל (פורט מחוץ לטווח, "http://[") -> 422 לכל הבקשה, כמו ב-TextSubmission.
        קודם ה-ValueError של normalize_job_url עלה מ-ingest_urls והפך ל-500. הקישורים נשארים כפי
        שנשלחו: הנרמול עצמו ב-ingest_urls (ובבדיקת הכפילות ב-route), כמו קודם.
        """
        for url in urls:
            try:
                normalize_job_url(url)
            except ValueError as e:
                raise ValueError(f"invalid url {url!r}: {e}") from e
        return urls


class RawTextSubmission(BaseModel):
    """טקסט גולמי (הודעות וואטסאפ / פוסטים) - השרת מחלץ ממנו את קישורי המשרות."""

    text: str = Field(..., max_length=200_000)


class TextSubmission(BaseModel):
    text: str
    title: Optional[str] = "משרה ידנית"
    company: Optional[str] = "לא צוין"
    # הקישור למשרה (לא חובה). מגיע ל-route כבר מנורמל (normalize_job_url, כמו ב-/jobs/url), נשמר כ-url
    # של המשרה, מוצג בדשבורד כקישור ונבדק לכפילות. ריק / null = אין קישור (מזהה manual://).
    # קישור שאינו http(s) עם דומיין, או שאי אפשר לנרמל (פורט לא תקין, "http://[") -> 422.
    url: Optional[str] = Field(None, max_length=2048)

    @field_validator("url")
    @classmethod
    def _normalized_http_url(cls, value: Optional[str]) -> Optional[str]:
        value = (value or "").strip()
        if not value:
            return None
        try:
            # הנרמול כאן ולא ב-route: ValueError שלו (למשל parts.port) הפך שם ל-500
            value = normalize_job_url(value)
            parts = urlsplit(value)
            host = parts.hostname or ""
        except ValueError as e:
            raise ValueError(f"invalid url: {e}") from e
        if parts.scheme not in ("http", "https") or "." not in host:
            raise ValueError("url must be an http(s) link to a job page")
        return value


# הערכים ש-update_user_action מטפל בהם. קודם action היה מחרוזת חופשית, וכל ערך שאינו
# 'none' (גם שגיאת כתיב) העביר את המשרה לארכיון. ערך אחר -> 422 מהאימות של FastAPI.
UserAction = Literal["applied", "ignored", "archive", "none"]

# זהה ל-ApplicationStatus ב-db/jobs_repository.py (בדיקה ב-tests/test_jobs_api.py אוכפת)
ApplicationStatusValue = Literal[
    "pending", "not_relevant", "applied", "phone_screen", "interview", "rejected", "ghosted"
]


class ActionRequest(BaseModel):
    url: str
    action: UserAction


class ManualUpdate(BaseModel):
    url: str
    company: str
    title: str
    description: str


class ApplicationStatusUpdateRequest(BaseModel):
    url: str
    status: ApplicationStatusValue
    is_archived: Optional[bool] = None


# --- טוקני סוכן (/api/agent-tokens, T37) ---


class AgentTokenCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)  # שם מרווחים בלבד -> 422

    name: str = Field(..., min_length=1, max_length=100, description="שם לזיהוי הטוקן, למשל Manus")


# --- נתיבי הסוכן (/agent/v1, T37). התיאורים באנגלית: Manus מקבל אותם ממסמך ה-OpenAPI ---

# הסטטוסים שסוכן חיצוני רשאי לשלוח: רק שלבי הגשה (APPLIED_STATUSES ב-db/postgres.py, בדיקה ב-
# tests/test_agent_api.py אוכפת). pending / not_relevant היו מוציאים את המשרה מרשימת ההגשות של הסוכן.
AgentApplicationStatusValue = Literal["applied", "phone_screen", "interview", "rejected", "ghosted"]


class AgentStatusUpdate(BaseModel):
    status: AgentApplicationStatusValue = Field(
        ...,
        description=(
            "New application status, one of GET /agent/v1/application-statuses: "
            "applied, phone_screen, interview, rejected, ghosted. "
            "rejected and ghosted move the application to the archive."
        ),
    )
    note: Optional[str] = Field(
        None,
        max_length=500,
        description=(
            "Short evidence for the change, e.g. the email subject and sender "
            "('Rejection email from Acme HR'). Max 500 characters. Replaces the previous note; omit it to keep the previous note."
        ),
    )
    evidence_date: Optional[date] = Field(
        None,
        description="Date of the email or event that shows the new status (YYYY-MM-DD). Saved at the start of the note.",
    )


# POST /agent/v1/jobs/{id}/applied (T46). כל הגוף אופציונלי, גם בקשה בלי גוף תקינה
class AgentMarkApplied(BaseModel):
    note: Optional[str] = Field(
        None,
        max_length=500,
        description=(
            "Optional short note the user sees on the application, e.g. 'Sent by email to jobs@acme.example'. "
            "Max 500 characters. Ignored when the job is already marked as applied."
        ),
    )


# POST /agent/v1/jobs/{id}/status (T47): כל הסטטוסים של ApplicationStatus (בדיקה ב-tests/test_agent_api.py אוכפת)
AgentJobStatusValue = Literal[
    "pending", "not_relevant", "applied", "phone_screen", "interview", "rejected", "ghosted"
]


class AgentJobStatusUpdate(BaseModel):
    status: AgentJobStatusValue = Field(
        ...,
        description=(
            "New status of the job. pending: back to the feed without a decision (clears the application date). "
            "not_relevant: the user does not want this job (archived). applied, phone_screen, interview, rejected, "
            "ghosted: as in GET /agent/v1/application-statuses. rejected and ghosted are archived too."
        ),
    )
    note: Optional[str] = Field(
        None,
        max_length=500,
        description=(
            "Short reason or evidence for the change, e.g. 'Rejection email from Acme HR'. Max 500 characters. "
            "Replaces the previous note. If the status changes and no note is sent, the previous note is cleared."
        ),
    )
    evidence_date: Optional[date] = Field(
        None,
        description="Date of the email or event that shows the new status (YYYY-MM-DD). Saved at the start of the note.",
    )


class AgentApplication(BaseModel):
    id: int = Field(..., description="Application id, used in POST /agent/v1/applications/{id}/status")
    title: Optional[str] = Field(None, description="Job title")
    company: Optional[str] = Field(None, description="Company name, to match against email senders")
    url: str = Field(..., description="Link to the job posting")
    applied_at: Optional[datetime] = Field(None, description="When the user applied (ISO 8601)")
    application_status: str = Field(..., description="Current application status")
    agent_note: Optional[str] = Field(None, description="The note from the last agent update, if any")
    agent_updated_at: Optional[datetime] = Field(None, description="When an agent last updated the status")
    agent_reason: Optional[str] = Field(
        None,
        description=(
            "Why an agent sent this job (the 'note' given to POST /agent/v1/jobs, prefixed with "
            "'נמצאה ע״י הסוכן' when found_by='agent'). Kept permanently, also after manual changes; null if none."
        ),
    )


class AgentStatusOption(BaseModel):
    value: str = Field(..., description="The value to send as 'status'")
    label: str = Field(..., description="Hebrew label shown to the user")
    description: str = Field(..., description="When to use this status")


# --- POST /agent/v1/jobs (T43): הסוכן שולח קישורים או הודעה, אותו מסלול כמו ההדבקה בדשבורד ---

AGENT_JOBS_TEXT_MAX = 20_000
AGENT_JOBS_NOTE_MAX = 500


class AgentJobsSubmit(BaseModel):
    text: str = Field(
        ...,
        min_length=1,
        max_length=AGENT_JOBS_TEXT_MAX,
        description=(
            "One job link, several links, or a whole message that contains job links (max 20,000 characters). "
            "The server extracts the job links, filters out links that are not job postings and skips jobs "
            "that already exist. Max 20 job links per request."
        ),
    )
    found_by: Literal["user", "agent"] = Field(
        "user",
        description=(
            "'user': the user sent you this link or message. "
            "'agent': you found the job yourself, by the criteria the user gave you."
        ),
    )
    note: Optional[str] = Field(
        None,
        max_length=AGENT_JOBS_NOTE_MAX,
        description=(
            "Optional short note in Hebrew (max 500 characters), e.g. why the job matches the user's criteria. "
            "Saved only on jobs that were added by this request, not on jobs that already existed. "
            "Kept permanently as the reason the user sees next to the job (agent_reason), also after they act on it."
        ),
    )


class AgentJobRef(BaseModel):
    id: Optional[int] = Field(None, description="Job id in JobMatch")
    url: str = Field(..., description="The job link, normalized (tracking parameters removed)")


class AgentIgnoredLink(BaseModel):
    url: str = Field(..., description="A link from the text that was not added")
    reason: str = Field(..., description="Why it was filtered out (e.g. not a job posting), in Hebrew")


class AgentJobsResult(BaseModel):
    added: List[AgentJobRef] = Field(..., description="Jobs added now. JobMatch scans and scores them on its own.")
    existing: List[AgentJobRef] = Field(..., description="Job links that already exist in JobMatch. Nothing changed for them.")
    ignored: List[AgentIgnoredLink] = Field(..., description="Links that are not job postings, with the reason")
    remaining_today: int = Field(
        ..., description="How many more new jobs agents may add in the current rolling 24 hours"
    )


# --- GET /agent/v1/jobs (T45): מה קרה עם המשרות. רק השדות של list_agent_jobs ב-jobs_repository ---

AGENT_JOBS_MAX_IDS = 50
AGENT_JOBS_DEFAULT_LIMIT = 50
AGENT_JOBS_MAX_LIMIT = 200


# מה אפשר לומר על הציון (T54). ההגדרה: _AGENT_SCORE_STATUS_SQL ב-jobs_repository
AgentScoreStatus = Literal["final", "provisional", "in_progress", "failed", "duplicate"]


AgentJobOrigin = Literal["user", "agent", "discovery"]


class AgentJob(BaseModel):
    id: int = Field(..., description="Job id in JobMatch (the id returned by POST /agent/v1/jobs)")
    title: Optional[str] = Field(None, description="Job title ('Identifying...' until the job is scanned)")
    company: Optional[str] = Field(None, description="Company name ('Identifying...' until the job is scanned)")
    url: str = Field(..., description="Link to the job posting")
    status: str = Field(
        ...,
        description=(
            "Processing stage in JobMatch. COMPLETED: the analysis is done (see score_status for what the score is worth). "
            "FAILED_RESOLVE, FAILED_SCRAPE, FAILED_ANALYSIS, NO_DATA: failed, tell the user. "
            "DUPLICATE: the same job already exists under another id. "
            "Any other value (NEW, PENDING_RESOLVE, RESOLVING, WAITING_FOR_SCRAPE, SCRAPING, WAITING_FOR_AI, "
            "ANALYZING): still in progress. GET /agent/v1/queue says when to check again."
        ),
    )
    score_status: AgentScoreStatus = Field(
        ...,
        description=(
            "Whether there is a score to report. final: the analysis is done, report the score. "
            "provisional: done, but there is only a temporary score, which is not returned. It does "
            "not become final on its own, only if the user re-analyzes the job in JobMatch. "
            "in_progress: not done yet, no score. failed: processing stopped without a score. "
            "duplicate: the same job already exists under another id"
        ),
    )
    score: Optional[int] = Field(
        None,
        description=(
            "Final match score against the user's resume, 0-100. null unless score_status is final, also while a job is "
            "analyzed again"
        ),
    )
    recommendation: Optional[str] = Field(
        None, description="The analysis recommendation in Hebrew: 'להגיש' (apply) or 'לא להגיש' (don't apply). null unless score_status is final"
    )
    summary: Optional[str] = Field(
        None, description="Short Hebrew summary of the job from the analysis (max 300 characters). null unless score_status is final"
    )
    acceptance_probability: Optional[int] = Field(
        None, description="Estimated chance (0-100) that the user gets invited to an interview. null unless score_status is final"
    )
    blockers: List[str] = Field(
        ...,
        description=(
            "Requirements that may rule the user out, from the analysis (max 5, up to 200 characters each). "
            "Empty if none were found, and also when score_status is not final (then the blockers are not known)"
        ),
    )
    provisional: Optional[bool] = Field(
        None,
        description=(
            "True: the job has only a temporary score (not returned), not a basis for applying on your own. "
            "null until analyzed"
        ),
    )
    ready_to_apply: bool = Field(
        ...,
        description=(
            "True only if the analysis cleared the job for applying (recommended, not provisional, no hard blocker), score_status is final, and the user did not apply to it, "
            "mark it as not relevant or archive it. A job with origin discovery also needs approved_by_user. "
            "Without it, never apply on your own by a standing rule: ask the user. "
            "Always false for jobs that were analyzed before this field existed, or before the user's last change to "
            "their resume or preferences"
        ),
    )
    applied: bool = Field(
        ..., description="True if the user applied (application_status is applied, phone_screen, interview, rejected or ghosted)"
    )
    application_status: Optional[str] = Field(
        None,
        description=(
            "pending (no decision yet), not_relevant (marked as not relevant), "
            "applied, phone_screen, interview, rejected, ghosted"
        ),
    )
    user_action: Optional[str] = Field(
        None,
        description=(
            "The last action on the job in JobMatch: none, applied, ignored (not relevant, or rejected), "
            "archive (archived without a decision), stale (left the feed after a long time untouched)"
        ),
    )
    sent_by_agent: bool = Field(..., description="True if an agent sent this job with POST /agent/v1/jobs")
    origin: AgentJobOrigin = Field(
        ...,
        description=(
            "Who brought the job. discovery: JobMatch found it on its own, on the job board of a company the user follows. "
            "agent: an agent sent it. user: everything else"
        ),
    )
    approved_by_user: Optional[bool] = Field(
        None,
        description=(
            "Only for origin discovery: whether the user approved, in JobMatch, that you apply to this job. false: do not apply, "
            "the user may not have seen it yet. You cannot approve it. null for any other origin (no approval needed)"
        ),
    )
    agent_reason: Optional[str] = Field(None, description="Why an agent sent this job (the note from POST /agent/v1/jobs); null if none")
    created_at: Optional[datetime] = Field(None, description="When the job was added to JobMatch (ISO 8601)")
    analyzed_at: Optional[datetime] = Field(None, description="When the analysis finished (ISO 8601); null until analyzed")


# --- GET /agent/v1/queue (T55): האם הכל הסתיים, ומתי לבדוק שוב ---


class AgentQueue(BaseModel):
    all_done: bool = Field(
        ...,
        description=(
            "True when none of the requested jobs is in progress (without ids: when the whole queue is empty). "
            "Then read the results once with GET /agent/v1/jobs?ids=. provisional, failed and duplicate jobs count as "
            "done: they do not change on their own"
        ),
    )
    in_progress: int = Field(
        ..., description="How many of the requested jobs are not done yet (without ids: in the whole queue)"
    )
    final: Optional[int] = Field(
        None, description="How many of the requested jobs have score_status final. null without ids"
    )
    provisional: Optional[int] = Field(
        None, description="How many of the requested jobs have only a temporary score. null without ids"
    )
    failed: Optional[int] = Field(
        None, description="How many of the requested jobs stopped without a score. null without ids"
    )
    duplicate: Optional[int] = Field(
        None, description="How many of the requested jobs already exist under another id. null without ids"
    )
    in_progress_ids: List[int] = Field(
        ..., description="The ids of the jobs in progress, oldest first (max 50)"
    )
    missing_ids: List[int] = Field(
        ..., description="Requested ids that do not exist (for example deleted jobs). They do not keep all_done false"
    )
    jobs_ahead: int = Field(
        ...,
        description=(
            "About how many other jobs in progress will be handled before the last requested job that is in progress "
            "(jobs are handled in order of arrival). 0 without ids"
        ),
    )
    ai_paused_until: Optional[datetime] = Field(
        None,
        description=(
            "When the AI analysis continues, if it is waiting now for its model (ISO 8601). null when it is not waiting"
        ),
    )
    next_check_in_seconds: Optional[int] = Field(
        None, description="Wait this many seconds before you check again. Do not check earlier. null when all_done"
    )
    next_check_at: Optional[datetime] = Field(
        None, description="The same as next_check_in_seconds, as a time (ISO 8601). null when all_done"
    )


class AgentJobStatusResult(AgentJob):
    """התשובה של POST /agent/v1/jobs/{id}/status: שדות AgentJob, והסטטוס שלפני השינוי (כדי שהסוכן יוכל לתקן טעות)."""

    previous_status: str = Field(
        ...,
        description=(
            "The status before this request (pending if there was none). Equal to application_status when the job "
            "already had this status. Send it back to undo a mistake."
        ),
    )
    applied_at: Optional[datetime] = Field(None, description="When the user applied (ISO 8601); null if never applied. Kept when an application moves to not_relevant, so use `applied` to check")
    agent_note: Optional[str] = Field(None, description="The note from the last agent update, if any")
    agent_updated_at: Optional[datetime] = Field(None, description="When an agent last updated the status")
