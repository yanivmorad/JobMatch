import asyncio
import logging
import os
import sys
import time
from contextlib import asynccontextmanager

import uvicorn
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

# הוספת תיקיית src לנתיב
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from db.postgres import close_pool, get_pool
from routes.agent_routes import public_router as agent_public_router
from routes.agent_routes import router as agent_router
from routes.agent_tokens_routes import router as agent_tokens_router
from routes.applications_routes import router as applications_router
from routes.discovery_routes import router as discovery_router
from routes.jobs_routes import router as jobs_router
from routes.profile_routes import router as profile_router
from routes.telegram_routes import router as telegram_router
from routes.whatsapp_routes import router as whatsapp_router
from services import telegram
from scraper_service.resolvers import hiremetech_token_status
from services.auth import configured_token, require_api_token
from workers.worker_manager import (
    start_background_workers,
    stop_background_workers,
    workers_status,
)

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("Server")

STARTED_AT = time.time()

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# הדשבורד הבנוי (npm run build). בענן ה-Dockerfile בונה אותו, והשרת מגיש אותו מאותה
# כתובת כמו ה-API - שירות אחד, בלי CORS. בפיתוח מריצים את Vite בנפרד (npm run dev).
DASHBOARD_DIR = os.getenv("DASHBOARD_DIR") or os.path.join(PROJECT_ROOT, "dashboard", "dist")


def server_host() -> str:
    """
    על איזו כתובת השרת מאזין בהרצה מקומית (python server.py; run_server.bat עושה אותו דבר).
    ברירת מחדל 127.0.0.1: רק המחשב הזה. בלי API_TOKEN ה-API פתוח, ועל 0.0.0.0 כל מי שברשת
    המקומית היה מגיע אליו ולקורות החיים. HOST=0.0.0.0 למי שרוצה גישה מהרשת (ואז כדאי API_TOKEN).
    ב-Docker וב-Render לא משתמשים בזה: ה-CMD ב-Dockerfile מאזין על 0.0.0.0, כי Render חייב.
    """
    return (os.getenv("HOST") or "").strip() or "127.0.0.1"


def _cors_origins() -> list:
    """CORS_ORIGINS="https://a.com,https://b.com" (ברירת מחדל: *). האימות הוא בטוקן ב-header, לא ב-cookies."""
    origins = [o.strip() for o in (os.getenv("CORS_ORIGINS") or "").split(",") if o.strip()]
    return origins or ["*"]


async def _register_telegram_webhook(config) -> None:
    try:
        await asyncio.to_thread(telegram.register_webhook, config)
    except Exception as e:
        logger.error(f"❌ Telegram: webhook registration failed: {type(e).__name__}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🚀 Starting JobMatch Server...")
    if not configured_token():
        logger.warning("⚠️ API_TOKEN is not set - the API is open to anyone who can reach it (OK only locally)")
    await start_background_workers()
    # בוט טלגרם: רושמים את ה-webhook בכל הפעלה (אותם ערכים), ברקע: ההפעלה לא מחכה לטלגרם,
    # וכישלון לא מפיל את השרת. ההפניה נשמרת ב-app.state, אחרת ה-GC יכול לאסוף את המשימה.
    tg = telegram.load_config()
    if tg:
        app.state.telegram_webhook_task = asyncio.create_task(_register_telegram_webhook(tg))
    yield
    logger.info("🛑 Shutting down...")
    await stop_background_workers()
    await close_pool()


def _docs_settings() -> dict:
    """
    /docs, /redoc ו-/openapi.json חושפים את מבנה ה-API ללא טוקן, לכן כשהשירות מוגן ב-API_TOKEN
    (כמו בענן) הם כבויים (404). בלי API_TOKEN (פיתוח מקומי) הם נשארים.
    ההחלטה נלקחת פעם אחת, בזמן יצירת ה-app (ה-.env כבר נטען ב-import של db.postgres), בניגוד ל-auth
    שקורא את הטוקן בכל בקשה: שינוי הטוקן דורש עלייה מחדש של השירות, וב-Render זה קורה ממילא.
    """
    if configured_token():
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {}


app = FastAPI(title="JobMatch Lite", lifespan=lifespan, **_docs_settings())

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)

# כל /api/* דורש את API_TOKEN (כשהוא מוגדר); /health פתוח (מצומצם), /api/health עם טוקן
_auth = [Depends(require_api_token)]
app.include_router(jobs_router, prefix="/api", dependencies=_auth)
app.include_router(applications_router, prefix="/api", dependencies=_auth)
# משרות נבחרות (T61): חברות במעקב, סריקה יומית ובחירה. המנוע: services/discovery.py
app.include_router(discovery_router, prefix="/api", dependencies=_auth)
# הדשבורד קורא ל- /api/profile/resume ו- /api/profile/context
app.include_router(profile_router, prefix="/api/profile", dependencies=_auth)
# ניהול טוקני הסוכנים: עם הטוקן הראשי, כמו שאר הדשבורד
app.include_router(agent_tokens_router, prefix="/api", dependencies=_auth)
# סוכן חיצוני (Manus, T37): מחוץ ל-/api, עם טוקן סוכן בלבד. נדרש תמיד, גם בלי API_TOKEN,
# והטוקן הראשי לא מתקבל כאן. require_agent_token ברמת ה-router וה-scopes לכל נתיב: routes/agent_routes.py.
# public: דף ההוראות ו-OpenAPI של /agent/v1 בלבד (T40), בלי טוקן ובלי נתונים
app.include_router(agent_router, prefix="/agent/v1")
app.include_router(agent_public_router, prefix="/agent/v1")
# בוטים: מחוץ ל-/api, כי Meta ו-Telegram לא שולחות את API_TOKEN. האימות: חתימה (וואטסאפ)
# או סוד בכותרת (טלגרם), ראו routes/whatsapp_routes.py ו-routes/telegram_routes.py
app.include_router(whatsapp_router, prefix="/webhooks")
app.include_router(telegram_router, prefix="/webhooks")


@app.get("/ping")
async def ping():
    """
    בלי DB: ל-health check של Render ול-ping חיצוני ששומר את השירות ער (Render החינמי נרדם
    אחרי 15 דקות בלי תעבורה נכנסת). /health מריץ שאילתה, ושימוש בו לבדיקות התכופות האלה
    היה מונע מ-Neon להירדם ושורף את מכסת ה-CU-hours.
    """
    return {"ok": True}


async def _health_details() -> tuple:
    """
    המצב המלא: DB (כולל טקסט השגיאה), ה-workers (מתי עבדו, שגיאה אחרונה, מכסת Gemini) והטוקן של
    HireMeTech. מחזיר (גוף, קוד): 503 אם ה-DB לא זמין או ש-worker מת.
    """
    db = {"ok": False}
    try:
        t0 = time.time()
        pool = await get_pool()
        await pool.fetchval("SELECT 1")
        db = {"ok": True, "latency_ms": round((time.time() - t0) * 1000)}
    except Exception as e:
        db["error"] = f"{type(e).__name__}: {e}"[:200]

    workers = workers_status()
    all_running = all(w.get("running") for w in workers.values())
    body = {
        "status": "ok" if db["ok"] and all_running else "degraded",
        "uptime_seconds": round(time.time() - STARTED_AT),
        "db": db,
        "workers": workers,
        "hiremetech_token": hiremetech_token_status(),
    }
    return body, (200 if body["status"] == "ok" else 503)


@app.get("/health")
async def health():
    """
    מצב השירות לכל אחד, בלי טוקן: status, uptime, האם ה-DB עונה, ולכל worker רק האם הוא חי.
    503 כשמשהו נפל (DB או worker), כך ש-health check חיצוני יזהה תקלה. בלי טקסט שגיאה, בלי
    last_error, בלי מודלים ובלי תוקף הטוקן של HireMeTech: את אלה רואים ב-/api/health (עם טוקן).
    """
    full, code = await _health_details()
    db = {"ok": full["db"]["ok"]}
    if "latency_ms" in full["db"]:
        db["latency_ms"] = full["db"]["latency_ms"]
    else:
        # הפירוט לא יוצא החוצה, אבל נשאר בלוג של השרת
        logger.warning(f"/health: DB unavailable - {full['db'].get('error')}")
    body = {
        "status": full["status"],
        "uptime_seconds": full["uptime_seconds"],
        "db": db,
        "workers": {name: {"running": bool(w.get("running"))} for name, w in full["workers"].items()},
    }
    return JSONResponse(body, status_code=code)


@app.get("/api/health", dependencies=_auth)
async def health_details():
    """הפירוט המלא של /health (שגיאות, מודלים, הטוקן של HireMeTech). דורש API_TOKEN כמו כל /api/*."""
    body, code = await _health_details()
    return JSONResponse(body, status_code=code)


# אחרון: "/" תופס כל נתיב, ולכן נרשם אחרי /api ו-/health
if os.path.isdir(DASHBOARD_DIR):
    app.mount("/", StaticFiles(directory=DASHBOARD_DIR, html=True), name="dashboard")


if __name__ == "__main__":
    uvicorn.run("server:app", host=server_host(), port=8000, reload=True)
