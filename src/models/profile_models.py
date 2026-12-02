from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class ProfileContent(BaseModel):
    content: str


class ProfileEntry(BaseModel):
    """תשובת GET: התוכן ומתי נשמר לאחרונה (ISO 8601 עם אזור זמן, null כשלא נשמר עדיין)."""

    content: str
    updated_at: Optional[datetime] = None


class ProfileSaved(BaseModel):
    """תשובת POST: updated_at החדש, כדי שהמסך יציג אותו בלי טעינה נוספת."""

    message: str
    updated_at: datetime
