# src/routes/discovery_routes.py
"""
משרות נבחרות (T61), תחת /api עם API_TOKEN. המנוע עצמו: services/discovery.py.
שגיאות: detail הוא משפט בעברית להצגה למשתמש. ב-429 הוא {message, retry_at}. אימות של Pydantic (422) מחזיר רשימה.
"""
from typing import List

from fastapi import APIRouter, HTTPException, Query

from models.discovery_models import (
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

router = APIRouter(tags=["discovery"])


def _todo():
    raise HTTPException(status_code=501, detail="עוד לא מומש (T61)")


@router.get("/discovery", response_model=DiscoveryOverview)
async def get_discovery():
    """ההגדרות, כיווני התפקיד, החברות שבמעקב, ההרצה האחרונה והבאה. בלי קריאות החוצה."""
    _todo()


@router.put("/discovery/settings", response_model=DiscoverySettings)
async def update_settings(req: DiscoverySettingsUpdate):
    """שינוי הגדרות. שדה שלא נשלח לא משתנה. roles שלא נמצא ברשימת הכיוונים -> 422."""
    _todo()


@router.post("/discovery/companies", response_model=TrackedCompany)
async def add_company(req: CompanyAdd):
    """
    חברה למעקב, מקישור ללוח שלה או לאחת המשרות. הלוח נקרא פעם אחת, לאימות. קישור לא נתמך, לוח שלא נמצא או
    יותר מ-60 חברות -> 422, כבר במעקב -> 409, הלוח לא ענה -> 502.
    """
    _todo()


@router.patch("/discovery/companies/{company_id}", response_model=TrackedCompany)
async def update_company(company_id: RowId, req: CompanyUpdate):
    """השהיה או הפעלה של חברה. לא קיימת -> 404."""
    _todo()


@router.delete("/discovery/companies/{company_id}")
async def delete_company(company_id: RowId):
    """הסרה מהמעקב, עם מה שנרשם על המשרות שלה. משרות שכבר נכנסו לצינור נשארות. לא קיימת -> 404."""
    _todo()


@router.get("/discovery/suggestions", response_model=CompanySuggestions)
async def get_suggestions():
    """חברות שאפשר להוסיף: מתוך קישורי המשרות הקיימות, ורשימת התחלה. בלי מה שכבר במעקב, בלי קריאות החוצה."""
    _todo()


@router.post("/discovery/roles", response_model=DiscoveryRoles)
async def suggest_roles():
    """
    כיווני תפקיד מקורות החיים: קריאה אחת ל-Gemini (עד 2). רק בלחיצה של המשתמש. מה שכבר נבחר נשאר.
    אין קורות חיים -> 422, בקשה כזו כבר רצה -> 409, המכסה נגמרה -> 429 עם retry_at, ה-AI לא ענה -> 502.
    """
    _todo()


@router.post("/discovery/run", status_code=202)
async def run_now():
    """הרצה עכשיו, ברקע. חסר משהו (כבוי, אין מילים, אין חברות) -> 422, כבר רץ -> 409, פחות מ-10 דקות -> 429."""
    _todo()


@router.get("/discovery/picks", response_model=List[DiscoveryPick])
async def get_picks(days: int = Query(30, ge=1, le=MAX_PICKS_DAYS), include_skipped: bool = False):
    """המשרות שנבחרו, החדשות קודם. include_skipped: גם מה שדורג ולא נבחר, עם skip_reason."""
    _todo()


@router.post("/jobs/{job_id}/agent-approval")
async def set_agent_approval(job_id: RowId, req: AgentApprovalRequest):
    """אישור (או ביטול אישור) של המשתמש לסוכן החיצוני להגיש למשרה הזו. לא קיימת -> 404."""
    _todo()
