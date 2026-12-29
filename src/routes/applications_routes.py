# src/routes/applications_routes.py
from fastapi import APIRouter

from db.jobs_repository import application_stats

router = APIRouter(tags=["applications"])


@router.get("/applications/stats")
async def get_application_stats():
    """
    סיכום ההגשות (T58): כמה פתוחות, כמה נדחו או בלי מענה, כמה הגיעו לשיחה או לראיון, ותוך כמה ימים ענו,
    וגם לפי הציון ברגע ההגשה ולפי המקור. רק משרות שעכשיו בסטטוס הגשה. בלי הגשות: 200 עם אפסים.
    ההגדרה של כל שדה: application_stats ב-jobs_repository.
    """
    return await application_stats()
