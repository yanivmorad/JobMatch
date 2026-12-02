import logging

from fastapi import APIRouter, HTTPException

from models.profile_models import ProfileContent, ProfileEntry, ProfileSaved
from services.profile_service import (
    get_profile_entry,
    update_context_content,
    update_resume_content,
)

logger = logging.getLogger("JobMatchServer")

router = APIRouter(tags=["profile"])


@router.get("/resume", response_model=ProfileEntry)
async def get_resume():
    """קריאת קורות החיים (מה-DB), עם updated_at"""
    return await get_profile_entry("resume")


@router.post("/resume", response_model=ProfileSaved)
async def update_resume(data: ProfileContent):
    """עדכון קורות החיים (נשמר ב-DB - שורד דיפלוי)"""
    try:
        updated_at = await update_resume_content(data.content)
        return {"message": "Resume updated successfully", "updated_at": updated_at}
    except Exception:
        # הטקסט המלא (עלול לכלול פרטי DB) רק בלוג, ללקוח הודעה קבועה
        logger.exception("profile save failed")
        raise HTTPException(status_code=500, detail="שמירת הפרופיל נכשלה")


@router.get("/context", response_model=ProfileEntry)
async def get_context():
    """קריאת ההקשר האישי (מה-DB), עם updated_at"""
    return await get_profile_entry("context")


@router.post("/context", response_model=ProfileSaved)
async def update_context(data: ProfileContent):
    """עדכון ההקשר האישי (נשמר ב-DB - שורד דיפלוי)"""
    try:
        updated_at = await update_context_content(data.content)
        return {"message": "Context updated successfully", "updated_at": updated_at}
    except Exception:
        # הטקסט המלא (עלול לכלול פרטי DB) רק בלוג, ללקוח הודעה קבועה
        logger.exception("profile save failed")
        raise HTTPException(status_code=500, detail="שמירת הפרופיל נכשלה")
