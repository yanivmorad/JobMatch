# src/routes/discovery_routes.py
"""
משרות נבחרות (T61), תחת /api עם API_TOKEN. המנוע עצמו: services/discovery.py.
שגיאות: detail הוא משפט בעברית להצגה למשתמש. ב-429 הוא {message, retry_at}. אימות של Pydantic (422) מחזיר רשימה.
"""
import asyncio
import math
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query

from db import discovery_repository as repo
from db.jobs_repository import set_agent_approval as save_agent_approval
from models.discovery_models import (
    MAX_COMPANIES,
    MAX_PICKS_DAYS,
    AgentApprovalRequest,
    CompanyAdd,
    CompanySuggestions,
    CompanyUpdate,
    DiscoveryOverview,
    DiscoveryPick,
    DiscoveryRoles,
    DiscoverySettings,
    DiscoverySettingsUpdate,
    RowId,
    TrackedCompany,
)
from services import discovery
from services.job_boards import parse_board_url
from workers.queue_signal import notify
from workers.worker_manager import shared_ai_pool

router = APIRouter(tags=["discovery"])

UNSUPPORTED = (
    "הקישור לא מוכר. צריך קישור ללוח המשרות של החברה ב-Greenhouse, Lever, Ashby, SmartRecruiters, Comeet או Workday."
)
DUPLICATE = "החברה כבר במעקב."
FULL = f"אפשר לעקוב אחרי עד {MAX_COMPANIES} חברות. צריך להסיר אחת קודם."
NO_COMPANY = "החברה לא נמצאה במעקב."
BLOCKED = {
    "disabled": "החיפוש כבוי.", "no_terms": "אין מילות חיפוש או כיווני תפקיד.", "no_companies": "אין חברות פעילות במעקב.",
}


_suggesting = False  # הבקשה לכיווני תפקיד עולה מכסה: לחיצה כפולה לא שולחת שתיים


def _error(status: int, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


def _too_many(message: str, retry_at: Optional[datetime]) -> HTTPException:
    """429 עם retry_at בגוף (null = לא ידוע) ו-Retry-After בשניות."""
    headers = {}
    if retry_at:
        headers["Retry-After"] = str(max(1, math.ceil((retry_at - datetime.now(timezone.utc)).total_seconds())))
    return HTTPException(429, {"message": message, "retry_at": retry_at.isoformat() if retry_at else None}, headers)


def _roles(settings: dict) -> dict:
    return {
        "roles": [{**role, "selected": role["title"] in settings["roles"]} for role in settings["role_suggestions"]],
        "roles_suggested_at": settings["roles_suggested_at"],
    }


@router.get("/discovery", response_model=DiscoveryOverview)
async def get_discovery():
    """ההגדרות, כיווני התפקיד, החברות שבמעקב, ההרצה האחרונה והבאה. בלי קריאות החוצה."""
    settings = await repo.get_settings()
    started = settings["run_started_at"]
    fields = ("started_at", "finished_at", "scanned", "new", "matched", "selected", "error", "note")
    return {
        **_roles(settings),
        "settings": settings,
        "companies": await repo.list_companies(),
        "last_run": {f: settings[f"run_{f}"] for f in fields} if started else None,
        "next_run_at": settings["next_run_at"],
        # גם בקשה שה-worker עוד לא תפס, כדי שהמסך יתחיל לעקוב מיד אחרי הלחיצה
        "running": settings["running"] or bool(settings["run_requested_at"] and not settings["blocked_by"]),
        "blocked_by": settings["blocked_by"],
        "selected_today": settings["selected_today"],
    }


@router.put("/discovery/settings", response_model=DiscoverySettings)
async def update_settings(req: DiscoverySettingsUpdate):
    """שינוי הגדרות. שדה שלא נשלח לא משתנה. roles שלא נמצא ברשימת הכיוונים -> 422."""
    unknown = await repo.update_settings(req.model_dump(exclude_unset=True))
    if unknown is not None:
        raise _error(422, f"כיוון שלא נמצא ברשימת ההצעות: {unknown}")
    notify(discovery.SIGNAL)
    return await repo.get_settings()


@router.post("/discovery/companies", response_model=TrackedCompany)
async def add_company(req: CompanyAdd):
    """
    חברה למעקב, מקישור ללוח שלה או לאחת המשרות. הלוח נקרא פעם אחת, לאימות. קישור לא נתמך, לוח שלא נמצא או
    יותר מ-60 חברות -> 422, כבר במעקב -> 409, הלוח לא ענה -> 502.
    """
    ref = parse_board_url(req.url)
    if not ref:
        raise _error(422, UNSUPPORTED)
    companies = await repo.list_companies()
    # לפני הקריאה ללוח. add_company בודק שוב, למקרה של שתי הוספות במקביל
    if any(c["board_key"] == ref.key for c in companies):
        raise _error(409, DUPLICATE)
    if len(companies) >= MAX_COMPANIES:
        raise _error(422, FULL)
    result, _ = await discovery.read_board(ref, await repo.get_settings())
    message = discovery.board_message(result)
    if not result.ok:
        raise _error(422 if result.reason in discovery.BOARD_NOT_FOUND else 502, message)
    saved = await repo.add_company(
        (req.name or "").replace("\x00", "").strip() or discovery.default_name(ref), ref.to_dict(), ref.key,
        len(result.postings), message, MAX_COMPANIES,
    )
    if "company" not in saved:
        raise _error(409, DUPLICATE) if saved.get("duplicate") else _error(422, FULL)
    notify(discovery.SIGNAL)
    return saved["company"]


@router.patch("/discovery/companies/{company_id}", response_model=TrackedCompany)
async def update_company(company_id: RowId, req: CompanyUpdate):
    """השהיה או הפעלה של חברה. לא קיימת -> 404."""
    company = await repo.set_company_active(company_id, req.active)
    if not company:
        raise _error(404, NO_COMPANY)
    notify(discovery.SIGNAL)
    return company


@router.delete("/discovery/companies/{company_id}")
async def delete_company(company_id: RowId):
    """הסרה מהמעקב, עם מה שנרשם על המשרות שלה. משרות שכבר נכנסו לצינור נשארות. לא קיימת -> 404."""
    if not await repo.delete_company(company_id):
        raise _error(404, NO_COMPANY)
    notify(discovery.SIGNAL)
    return {"message": "Company removed"}


@router.get("/discovery/suggestions", response_model=CompanySuggestions)
async def get_suggestions():
    """חברות שאפשר להוסיף: מתוך קישורי המשרות הקיימות, ורשימת התחלה. בלי מה שכבר במעקב, בלי קריאות החוצה."""
    return await discovery.suggest_companies()


@router.post("/discovery/roles", response_model=DiscoveryRoles)
async def suggest_roles():
    """
    כיווני תפקיד מקורות החיים: קריאה אחת ל-Gemini (עד 2). רק בלחיצה של המשתמש. מה שכבר נבחר נשאר.
    אין קורות חיים -> 422, בקשה כזו כבר רצה -> 409, המכסה נגמרה -> 429 עם retry_at, ה-AI לא ענה -> 502.
    """
    global _suggesting
    if _suggesting:
        raise _error(409, "הבקשה הקודמת עוד רצה.")
    _suggesting = True
    try:
        await discovery.suggest_roles(shared_ai_pool)
    except ValueError as e:
        raise _error(422, str(e)) from None
    except discovery.NoModel as e:
        raise _too_many("המכסה של Gemini נגמרה, או שהשירות עמוס.", e.retry_at) from None
    except (RuntimeError, asyncio.TimeoutError):  # AIError, וגם GEMINI_API_KEY חסר
        raise _error(502, "ה-AI לא ענה כמו שצריך. אפשר לנסות שוב.") from None
    finally:
        _suggesting = False
    return _roles(await repo.get_settings())


@router.post("/discovery/run", status_code=202)
async def run_now():
    """הרצה עכשיו, ברקע. חסר משהו (כבוי, אין מילים, אין חברות) -> 422, כבר רץ -> 409, פחות מ-10 דקות -> 429."""
    refused = await repo.request_run()
    if refused:
        settings = await repo.get_settings()
        if refused == "blocked":
            raise _error(422, BLOCKED.get(settings["blocked_by"], "אי אפשר להריץ עכשיו."))
        if refused == "too_soon" and settings["retry_at"]:
            raise _too_many("החיפוש רץ לפני פחות מ-10 דקות.", settings["retry_at"])
        raise _error(409, "החיפוש כבר רץ.")
    notify(discovery.SIGNAL)
    return {"message": "Discovery run queued"}


@router.get("/discovery/picks", response_model=List[DiscoveryPick])
async def get_picks(days: int = Query(30, ge=1, le=MAX_PICKS_DAYS), include_skipped: bool = False):
    """המשרות שנבחרו, החדשות קודם. include_skipped: גם מה שדורג ולא נבחר, עם skip_reason."""
    return await repo.list_picks(days, include_skipped)


@router.post("/jobs/{job_id}/agent-approval")
async def set_agent_approval(job_id: RowId, req: AgentApprovalRequest):
    """אישור (או ביטול אישור) של המשתמש לסוכן החיצוני להגיש למשרה הזו. לא קיימת -> 404."""
    if not await save_agent_approval(job_id, req.approved):
        raise _error(404, "Job not found")
    return {"id": job_id, "agent_apply_approved": req.approved}
