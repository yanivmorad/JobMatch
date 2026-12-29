# src/routes/jobs_routes.py
import logging
import uuid

from fastapi import APIRouter, Body, HTTPException

from db.jobs_repository import (
    ApplicationStatus,
    add_new_job,
    claim_for_user,
    clear_archived_jobs,
    delete_job_by_url,
    find_existing_job,
    get_all_jobs,
    get_job_by_id,
    list_application_events,
    manual_update_job_content,
    queue_snapshot,
    retry_job,
    update_application_status,
    update_manual_job,
    update_user_action,
)
from models.job_models import (
    ActionRequest,
    ApplicationStatusUpdateRequest,
    JobId,
    JobSubmission,
    ManualUpdate,
    RawTextSubmission,
    TextSubmission,
)
from services.intake import duplicate_info, ingest_text, ingest_urls
from services.link_extractor import extract_job_links, normalize_job_url
from workers.queue_signal import notify
from workers.worker_manager import ai_availability

logger = logging.getLogger("JobMatchServer")
router = APIRouter(tags=["jobs"])


def _job_not_found() -> HTTPException:
    """משרה שלא קיימת (נמחקה, או url/id שגוי): 404 ולא 200 שקט."""
    return HTTPException(status_code=404, detail="Job not found")


async def _raise_if_duplicate(url: str, source: str) -> None:
    """
    קישור שכבר קיים (url או source_url) -> 409. הדשבורד מציג "נסרק בעבר" עם אפשרות לסריקה מחדש.
    source: מי שלח. משרה שהמערכת מצאה הופכת לבקשה של המשתמש, כמו ב-ingest_urls (claim_for_user).
    """
    existing = await find_existing_job(url)
    if existing:
        await claim_for_user(existing["id"], source)
        info = duplicate_info(url, existing)
        raise HTTPException(
            status_code=409,
            detail={
                "message": f"קישור זה נסרק בעבר בתאריך {info['date']}",
                "url": url,
                "date": info["date"],
            },
        )


@router.get("/results")
async def get_jobs():
    """
    כל המשרות, לרשימות בדשבורד. קלה: בלי full_description, בלי analysis_result הגולמי ובלי
    formatted_message / job_summary_hebrew. אותם טוענים לפי id ב-GET /jobs/{id} (get_all_jobs).
    """
    return await get_all_jobs()


@router.get("/jobs/{job_id:int}")
async def get_job(job_id: JobId):
    """
    משרה אחת, מלאה: סטטוס, ציון, התיאור והניתוח המלא. הדשבורד טוען כאן את פרטי המשרה כשפותחים
    אותה (מה ש-/results לא מחזיר). לערוצים כמו בוט: שולחים הודעה ל-/jobs/raw, מקבלים added_jobs
    עם id, ושואלים כאן עד ש-status הוא COMPLETED (או סטטוס כישלון).
    events: ההיסטוריה של סטטוס ההגשה, מהישן לחדש (T58). רק כאן, לא ב-/results.
    לא קיימת -> 404. id מחוץ לטווח של int32 (או 0) -> 422 (JobId).
    """
    job = await get_job_by_id(job_id)
    if not job:
        raise _job_not_found()
    return {**job, "events": await list_application_events(job_id)}


@router.get("/jobs/queue")
async def get_queue_snapshot():
    """
    מצב התור בבקשה קטנה: ספירה לפי סטטוס + version. הדשבורד בודק את זה בזמן עיבוד
    ומושך את /results (כל המשרות, בלי התיאורים) רק כש-version השתנה.
    ai.paused_until: כל מודלי ה-AI בהפסקה (למשל המכסה היומית נוצלה) - עד מתי.
    """
    snapshot = await queue_snapshot()
    snapshot["ai"] = ai_availability()
    return snapshot


@router.post("/jobs/url")
async def add_url_jobs(submission: JobSubmission):
    """Intake: רשימת קישורים מוכנה. רק מכניס ל-DB, הוורקרים יעשו את השאר."""
    # בדיקת כפילות ללינק בודד - מחזירה 409 (הדשבורד מציג "נסרק בעבר")
    if len(submission.urls) == 1:
        await _raise_if_duplicate(normalize_job_url(submission.urls[0]), "extension")

    return await ingest_urls(submission.urls, source="extension")


@router.post("/jobs/raw")
async def add_raw_text(submission: RawTextSubmission):
    """
    Intake מטקסט גולמי (הודעות וואטסאפ וכו'): השרת מחלץ את קישורי המשרות,
    מסנן קישורים שאינם משרות (מוחזרים ב-ignored עם סיבה) ומכניס את השאר לתור.
    """
    return await ingest_text(submission.text, source="web")


@router.post("/jobs/extract-links")
async def preview_links(submission: RawTextSubmission):
    """תצוגה מקדימה: אילו קישורים יוכנסו ואילו יסוננו - בלי לשמור כלום."""
    links = extract_job_links(submission.text)
    return {"jobs": links.jobs, "ignored": links.ignored, "titles": links.titles}


@router.post("/jobs/text")
async def add_text_job(submission: TextSubmission):
    """
    Intake ידני: מדלג ישר ל-AI.
    לכל משרה ידנית מזהה ייחודי: קודם ה-URL נבנה מהשם בלבד, ומשרות עם אותו שם
    (למשל כל המשרות בלי כותרת) נבלעו בשקט ב-ON CONFLICT DO NOTHING.

    url (לא חובה): הקישור למשרה. מנורמל כמו ב-/jobs/url (כבר באימות של TextSubmission, כך שקישור
    שאי אפשר לנרמל הוא 422 ולא 500) ונשמר כ-url וכ-source_url של המשרה,
    כך שהדשבורד מציג אותו כקישור, ומשרה שנשלחת אחר כך עם אותו קישור (ידנית או כקישור) מזוהה
    ככפולה. קישור שכבר קיים -> 409, כמו ב-/jobs/url (ולא שורה נוספת). המשרה לא נסרקת: הטקסט
    שהמשתמש הדביק הוא התיאור, והיא הולכת ישר ל-AI.
    """
    if submission.url:
        job_url = submission.url  # מנורמל ב-TextSubmission
        # web ולא manual: הטקסט שנשלח לא נשמר במשרה הקיימת, ו-manual היה מונע ממנה סריקה חוזרת
        await _raise_if_duplicate(job_url, "web")
    else:
        job_url = f"manual://{uuid.uuid4().hex}"
    manual_meta = {"title": submission.title, "company": submission.company}

    job_id = await add_new_job(
        url=job_url,
        source="manual",
        manual_text=submission.text,
        manual_meta=manual_meta,
    )
    if not job_id:
        if submission.url:
            # נוסף במקביל עם אותו קישור, בין הבדיקה להכנסה
            await _raise_if_duplicate(job_url, "web")
        raise HTTPException(status_code=500, detail="Failed to add manual job")
    notify("WAITING_FOR_AI")
    return {"message": "Manual job added to AI queue", "url": job_url, "id": job_id}


@router.delete("/jobs")
async def delete_job(url: str):
    """
    מחיקה לפי קישור: url הנוכחי של המשרה, או source_url - הקישור המקורי שנשלח (מקוצר / HireMeTech
    שכבר פוענח לאתר החברה). זה אותו תנאי של בדיקת הכפילות, ולכן "סריקה מחדש" (מחיקה ואז הוספה)
    עובדת גם לקישור שכבר פוענח. deleted = כמה משרות נמחקו (בדרך כלל 1). אין משרה כזו -> 404.
    """
    deleted = await delete_job_by_url(url)
    if not deleted:
        raise _job_not_found()
    return {"message": "Job deleted", "deleted": deleted}


@router.post("/jobs/action")
async def update_action(req: ActionRequest):
    """המשתמש סימן: הוגש / התעלם / ארכב / שחזר. ערך action לא מוכר -> 422 (ActionRequest)."""
    logger.info(f"🔄 Updating action for: {req.url} to {req.action}")
    if not await update_user_action(req.url, req.action):
        raise _job_not_found()
    return {"message": "Status updated successfully"}


@router.delete("/history")
async def clear_history():
    """
    ניקוי הארכיון: מוחק את המשרות שבארכיון, חוץ מהגשות (הוגש, שיחה, ראיון, דחייה, ללא מענה), שנשארות
    בזיכרון (T58). אין מה למחוק אינו שגיאה: 200 עם deleted=0.
    """
    deleted = await clear_archived_jobs()
    return {"message": "History cleared from SQL", "deleted": deleted}


@router.post("/jobs/manual-update")
async def manual_update(req: ManualUpdate):
    """עדכון ידני של משרה שכשלה בסריקה"""
    logger.info(f"✍️ Manual update for: {req.url}")
    if not await update_manual_job(req.url, req.company, req.title, req.description):
        raise _job_not_found()
    notify("WAITING_FOR_AI")
    return {"message": "Job updated and re-queued for AI"}


@router.post("/jobs/retry")
async def retry_endpoint(url: str):
    """ניסיון מחדש מהשלב שנכשל. משרה שלא קיימת -> 404 (קודם: 200 עם status: null)."""
    status = await retry_job(url)
    if status is None:
        raise _job_not_found()
    notify(status)
    return {"message": "Job queued for retry", "status": status}


@router.post("/jobs/application-status")
async def update_job_status(req: ApplicationStatusUpdateRequest):
    """עדכון סטטוס אפליקציה (pending, applied, וכו'). סטטוס לא מוכר -> 422 (המודל)."""
    logger.info(
        f"📋 Updating application status for: {req.url} to {req.status} (archived: {req.is_archived})"
    )
    if not await update_application_status(
        req.url, ApplicationStatus(req.status), req.is_archived
    ):
        raise _job_not_found()
    return {"message": "Application status updated"}


@router.post("/jobs/{job_id}/manual-content")
async def update_job_manually(job_id: JobId, content: str = Body(..., embed=True)):
    """
    תוכן שהמשתמש הדביק למשרה קיימת -> ישר ל-AI. משרה שלא קיימת -> 404. id מחוץ לטווח -> 422.
    (קודם except כללי הפך כל תקלה ל-500 עם טקסט השגיאה; עכשיו תקלה לא צפויה מגיעה ל-handler הרגיל.)
    """
    if not await manual_update_job_content(job_id, content):
        raise _job_not_found()
    notify("WAITING_FOR_AI")
    return {"status": "success", "message": "Job moved to AI analysis"}
