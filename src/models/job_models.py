# src/models/job_models.py
from typing import List, Literal, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator


class JobSubmission(BaseModel):
    urls: List[str]


class RawTextSubmission(BaseModel):
    """טקסט גולמי (הודעות וואטסאפ / פוסטים) - השרת מחלץ ממנו את קישורי המשרות."""

    text: str = Field(..., max_length=200_000)


class TextSubmission(BaseModel):
    text: str
    title: Optional[str] = "משרה ידנית"
    company: Optional[str] = "לא צוין"
    # הקישור למשרה (לא חובה). נשמר כ-url של המשרה, מוצג בדשבורד כקישור ונבדק לכפילות כמו
    # ב-/jobs/url. ריק / null = אין קישור (מזהה manual://). קישור שאינו http(s) עם דומיין -> 422.
    url: Optional[str] = Field(None, max_length=2048)

    @field_validator("url")
    @classmethod
    def _http_url(cls, value: Optional[str]) -> Optional[str]:
        value = (value or "").strip()
        if not value:
            return None
        if value.lower().startswith("www."):
            value = "https://" + value  # כמו ב-normalize_job_url
        parts = urlsplit(value)  # ValueError (למשל "http://[") -> גם הוא 422
        host = parts.hostname or ""
        if parts.scheme.lower() not in ("http", "https") or "." not in host:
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
