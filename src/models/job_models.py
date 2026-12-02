# src/models/job_models.py
from typing import Annotated, List, Literal, Optional
from urllib.parse import urlsplit

from fastapi import Path
from pydantic import BaseModel, Field, field_validator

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
