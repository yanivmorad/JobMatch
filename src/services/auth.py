"""
אימות בסיסי ל-API: טוקן משותף ב-header.

    API_TOKEN=<סוד ארוך>   -> כל /api/* דורש  Authorization: Bearer <token>  (או X-API-Key: <token>)
    API_TOKEN לא מוגדר     -> פתוח (פיתוח מקומי בלבד; בהפעלה נרשמת אזהרה)

/health נשאר פתוח (ל-health check של הפלטפורמה ול-ping חיצוני). הדשבורד מבקש את
הטוקן פעם אחת ושומר אותו בדפדפן - הוא *לא* נבנה לתוך ה-JS (אחרת כל מי שפותח את
הדף היה רואה אותו).

טוקני סוכן (T37, /agent/v1): טוקן נפרד ומוגבל לכל סוכן חיצוני (למשל Manus), שנוצר ב-/api/agent-tokens.
    - נדרש תמיד, גם בלי API_TOKEN: /agent/v1 לעולם לא פתוח.
    - נשמר רק כ-sha256, ונבדק לפי ה-hash. מבוטל (revoked_at) -> 401.
    - הטוקן הראשי לא מתקבל ב-/agent/v1, וטוקן סוכן לא מתקבל ב-/api (שם משווים רק ל-API_TOKEN).
"""
import hashlib
import logging
import os
import secrets
from typing import Optional

from fastapi import Depends, Header, HTTPException

from db import jobs_repository

logger = logging.getLogger("JobMatchServer")


def configured_token() -> Optional[str]:
    return (os.getenv("API_TOKEN") or "").strip() or None


def _unauthorized(detail: str = "Missing or invalid API token") -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def _provided_token(authorization: Optional[str], x_api_key: Optional[str]) -> Optional[str]:
    """הטוקן מהבקשה: Authorization: Bearer <token> גובר על X-API-Key."""
    provided = x_api_key
    if authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    return (provided or "").strip() or None


async def require_api_token(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> None:
    expected = configured_token()
    if expected is None:
        return
    provided = _provided_token(authorization, x_api_key)
    if not provided or not secrets.compare_digest(provided.encode(), expected.encode()):
        raise _unauthorized()


# --- טוקני סוכן ---

AGENT_TOKEN_PREFIX = "jmag_"  # מזהה בעין טוקן סוכן (ובסורקי סודות), להבדיל מ-API_TOKEN
AGENT_TOKEN_DISPLAY_CHARS = 8  # כמה תווים מתחילת הטוקן נשמרים לתצוגה ברשימה


def hash_agent_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_agent_token() -> tuple:
    """(הטוקן הגלוי, ה-hash, התחילית לתצוגה). הטוקן הגלוי מוחזר למשתמש פעם אחת ולא נשמר."""
    token = AGENT_TOKEN_PREFIX + secrets.token_urlsafe(32)
    return token, hash_agent_token(token), token[:AGENT_TOKEN_DISPLAY_CHARS]


async def require_agent_token(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> dict:
    """
    אימות ל-/agent/v1: טוקן סוכן פעיל בלבד, גם כש-API_TOKEN לא מוגדר. מחזיר {id, name, scopes}
    ומעדכן last_used_at. ה-lookup לפי sha256, כך שהשוואת הטוקן עצמו לא נעשית בכלל.
    """
    provided = _provided_token(authorization, x_api_key)
    if not provided:
        raise _unauthorized("Missing agent token")
    agent = await jobs_repository.use_agent_token(hash_agent_token(provided))
    if agent is None:
        raise _unauthorized("Invalid or revoked agent token")
    return agent


def require_agent_scope(scope: str):
    """dependency לנתיב סוכן: הטוקן חייב את ה-scope (403 אם לא). require_agent_token נקרא פעם אחת לבקשה."""

    async def _check(agent: dict = Depends(require_agent_token)) -> dict:
        if scope not in (agent.get("scopes") or []):
            raise HTTPException(status_code=403, detail=f"Agent token lacks scope '{scope}'")
        return agent

    return _check
