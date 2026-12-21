# src/routes/agent_routes.py
"""
נתיבים לסוכן חיצוני (T37), למשל Manus שמחובר לג'ימייל של המשתמש: קורא את ההגשות, מוצא במייל
תשובות של חברות ומעדכן את סטטוס ההגשה. נרשם ב-server.py תחת /agent/v1.
אין כאן מחיקה, intake, פרופיל או תיאור משרה. הדוקסטרינגים באנגלית: הם התיאור ש-Manus מקבל ב-OpenAPI.

שני routers (T40):
- `router`: הנתיבים עצמם. require_agent_token ברמת ה-router, כאן ולא ב-server.py, כך שכל נתיב שיתווסף
  לו מוגן אוטומטית (בדיקה: test_protected_agent_routes_still_need_token).
- `public_router`: דף ההוראות ל-Manus וסכמת OpenAPI של /agent/v1 בלבד. פתוחים בלי טוקן, כי Manus קורא
  אותם לפני שהוגדר לו secret. אין בהם נתונים או סודות, רק תיאור הנתיבים.
"""
import re
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, Response

from db.jobs_repository import (
    ApplicationStatus,
    agent_update_application_status,
    list_agent_applications,
)
from models.job_models import (
    AgentApplication,
    AgentApplicationStatusValue,
    AgentStatusOption,
    AgentStatusUpdate,
    JobId,
)
from services.auth import require_agent_scope, require_agent_token

AGENT_PREFIX = "/agent/v1"

router = APIRouter(tags=["agent"], dependencies=[Depends(require_agent_token)])
public_router = APIRouter(tags=["agent"])

_read = [Depends(require_agent_scope("applications:read"))]
_write = [Depends(require_agent_scope("applications:write"))]

# התוויות זהות ל-STATUS_CONFIG בדשבורד (dashboard/src/constants/statusConfig.js). הסדר = סדר
# AgentApplicationStatusValue (בדיקה ב-tests/test_agent_api.py).
_STATUS_OPTIONS = [
    AgentStatusOption(value="applied", label="הוגש",
                      description="Applied, no reply from the company yet (e.g. only an automatic 'we received your application')."),
    AgentStatusOption(value="phone_screen", label="שיחה טלפונית",
                      description="The company asked for or scheduled a first phone call / HR screening."),
    AgentStatusOption(value="interview", label="ראיון",
                      description="The company invited the user to an interview, home assignment or later interview stage."),
    AgentStatusOption(value="rejected", label="דחייה",
                      description="The company replied that it will not proceed. Moves the application to the archive."),
    AgentStatusOption(value="ghosted", label="ללא מענה",
                      description="No reply for a long time (30+ days) after applying. Moves the application to the archive."),
]


@router.get("/applications", response_model=List[AgentApplication], dependencies=_read)
async def get_applications(
    status: Optional[AgentApplicationStatusValue] = Query(
        None, description="Only applications with this status. Omit for all applications."
    ),
):
    """
    List the jobs the user applied to (including archived ones), newest first.
    Use `company` and `title` to find related emails, then report changes with
    POST /agent/v1/applications/{id}/status.
    """
    return await list_agent_applications(status)


@router.get("/application-statuses", response_model=List[AgentStatusOption], dependencies=_read)
async def get_application_statuses():
    """The allowed values for `status` in POST /agent/v1/applications/{id}/status, with when to use each one."""
    return _STATUS_OPTIONS


@router.post("/applications/{job_id}/status", response_model=AgentApplication, dependencies=_write)
async def update_application_status(job_id: JobId, req: AgentStatusUpdate):
    """
    Update the status of one application, based on an email from the company.
    Returns the updated application. 404 if the id does not exist or the user did not apply to it.
    Only update when an email clearly shows the new status, and put the evidence in `note`.
    """
    note = req.note.strip() if req.note else None
    if req.evidence_date:
        note = f"{req.evidence_date.isoformat()}: {note}" if note else req.evidence_date.isoformat()
    updated = await agent_update_application_status(job_id, ApplicationStatus(req.status), note or None)
    if updated is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return updated


# --- נתיבים פתוחים (T40): הוראות ל-Manus ו-OpenAPI מצומצם ---

INSTRUCTIONS_FILE = Path(__file__).resolve().parent.parent / "agent_instructions.md"
_BASE_URL_PLACEHOLDER = "{{BASE_URL}}"
# host[:port] בלבד: הערך נכנס לדף ולסכמה, ולכן לא מקבלים / , רווחים או תגיות מכותרת שהלקוח שולט בה.
# נבדק ב-fullmatch: עם $ ערך שמסתיים ב-\n היה עובר
_HOST_RE = re.compile(r"[A-Za-z0-9.-]+(:\d{1,5})?|\[[0-9A-Fa-f:.]+\](:\d{1,5})?")
# התוכן תלוי בכותרות האלה. no-store: שכבת cache לא תשמור תשובה עם כתובת של תוקף (X-Forwarded-Host
# מזויף), כי Manus שולח את הטוקן לכתובת שבדף
_NO_CACHE_HEADERS = {"Cache-Control": "no-store", "Vary": "Host, X-Forwarded-Host, X-Forwarded-Proto"}
# כותרות האימות מתוארות ב-securitySchemes, לא כפרמטר בכל נתיב
_AUTH_HEADERS = {"authorization", "x-api-key"}


@lru_cache(maxsize=1)
def _instructions_template() -> str:
    return INSTRUCTIONS_FILE.read_text(encoding="utf-8")


def _valid_host(host: str) -> bool:
    return bool(_HOST_RE.fullmatch(host))


def _first(value: Optional[str]) -> str:
    """בשרשרת proxies הכותרת היא "a, b": הערך הראשון הוא של הלקוח."""
    return (value or "").split(",")[0].strip()


def public_base_url(request: Request) -> str:
    """
    הכתובת שהלקוח רואה, בלי כתובת קבועה בקוד (הריפו ציבורי). ב-Render השירות מאחורי proxy, ו-uvicorn
    לא סומך על X-Forwarded-* מכתובת שאינה 127.0.0.1, לכן request.url הוא http. קוראים את הכותרות כאן,
    ומקבלים רק ערכים תקינים (http/https ו-host[:port]). אחרת: הכתובת של הבקשה עצמה.
    """
    proto = _first(request.headers.get("x-forwarded-proto")).lower()
    if proto not in ("http", "https"):
        proto = request.url.scheme
    host = _first(request.headers.get("x-forwarded-host"))
    if not _valid_host(host):
        host = _first(request.headers.get("host"))
        if not _valid_host(host):
            host = request.url.netloc
    return f"{proto}://{host}"


@public_router.get("/instructions", include_in_schema=False)
async def get_instructions(request: Request):
    """דף ההוראות ל-Manus (src/agent_instructions.md), עם כתובת הבסיס של הבקשה."""
    text = _instructions_template().replace(_BASE_URL_PLACEHOLDER, public_base_url(request))
    return Response(content=text, media_type="text/markdown; charset=utf-8", headers=_NO_CACHE_HEADERS)


@lru_cache(maxsize=8)
def _agent_openapi_schema(app, base_url: str) -> dict:
    """
    OpenAPI של נתיבי /agent/v1 בלבד. ה-/openapi.json הראשי נשאר כבוי כש-API_TOKEN מוגדר (_docs_settings
    ב-server.py), ולכן בונים כאן סכמה רק מה-routes של ה-app שתחת /agent/v1 (עם ה-prefix), בלי /api.
    נשמר לפי (app, כתובת בסיס): הנתיבים קבועים אחרי העלייה, ו-maxsize קטן מגביל כתובות שונות.
    """
    routes = [r for r in app.routes if getattr(r, "path", "").startswith(AGENT_PREFIX + "/")]
    schema = get_openapi(
        title="JobMatch agent API",
        version=app.version,
        description=f"Read {AGENT_PREFIX}/instructions before using this API.",
        routes=routes,
        servers=[{"url": base_url}],
    )
    for ops in schema.get("paths", {}).values():
        for op in ops.values():
            params = [p for p in op.get("parameters", []) if p.get("name", "").lower() not in _AUTH_HEADERS]
            if params:
                op["parameters"] = params
            else:
                op.pop("parameters", None)
    schema.setdefault("components", {})["securitySchemes"] = {
        "AgentBearer": {"type": "http", "scheme": "bearer", "description": "Authorization: Bearer <agent token>"},
        "AgentApiKey": {"type": "apiKey", "in": "header", "name": "X-API-Key"},
    }
    schema["security"] = [{"AgentBearer": []}, {"AgentApiKey": []}]
    return schema


@public_router.get("/openapi.json", include_in_schema=False)
async def get_agent_openapi(request: Request):
    """הסכמה של /agent/v1 בלבד (_agent_openapi_schema), עם כתובת הבסיס של הבקשה."""
    return JSONResponse(_agent_openapi_schema(request.app, public_base_url(request)), headers=_NO_CACHE_HEADERS)
