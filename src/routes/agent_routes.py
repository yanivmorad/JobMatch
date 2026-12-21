# src/routes/agent_routes.py
"""
נתיבים לסוכן חיצוני (T37), למשל Manus שמחובר לג'ימייל של המשתמש: קורא את ההגשות, מוצא במייל
תשובות של חברות ומעדכן את סטטוס ההגשה. נרשם ב-server.py תחת /agent/v1, עם require_agent_token.
אין כאן מחיקה, intake, פרופיל או תיאור משרה. הדוקסטרינגים באנגלית: הם התיאור ש-Manus מקבל ב-OpenAPI.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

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
from services.auth import require_agent_scope

router = APIRouter(tags=["agent"])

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
