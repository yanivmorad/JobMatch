"""
שרת API מדומה לדשבורד: בלי DB, בלי רשת, בלי Gemini/Jina ובלי מפתחות.

הרצה (מתוך שורש הריפו):
    .venv/Scripts/python.exe scripts/mock_api.py [--port 8765]
ואז הדשבורד מול המוק: ב-`.claude/launch.json` "mock-api" ו-"dashboard-mock"
(VITE_API_URL=http://127.0.0.1:8765, פורט 5180).

- מממש כל נתיב ש-`dashboard/src/services/taskService.js` קורא לו (בדיקה: tests/test_mock_api.py).
- הנתונים בזיכרון בלבד ונטענים מחדש בכל הרצה. כל טוקן מתקבל. כל הנתונים פיקטיביים.
- משרה חדשה (הדבקה / קישור / ידנית) מתקדמת בעצמה: בתור -> פענוח -> סריקה -> ניתוח -> מנותחת, שניה לכל שלב.
- קישור שמכיל "fail" נכשל בסריקה (FAILED_SCRAPE), כדי לראות את הזרימה של משרה שנכשלה.
- לא מייבא כלום מ-src/, כדי שלא יפתח חיבור ל-DB בטעות.
"""
import argparse
import re
import statistics
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

DEFAULT_PORT = 8765
STEP_SECONDS = 1.0  # כמה זמן משרה חדשה נשארת בכל שלב בצינור

# השלבים של משרה חדשה, לפי סדר
PIPELINE = ["NEW", "RESOLVING", "SCRAPING", "ANALYZING", "COMPLETED"]

# קישורים שהמוק מזהה כמשרות (בדומה ל-link_extractor האמיתי, בגרסה פשוטה)
_JOB_HOSTS = ("linkedin.com/jobs", "comeet.com", "greenhouse.io", "lever.co", "hiremetech", "workday", "jobs.", "careers.")
_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")

app = FastAPI(title="JobMatch mock API")
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_methods=["*"],
    allow_headers=["*"],
)

# סטטוסים שמשמעותם "הוגש" (כמו APPLIED_STATUSES בשרת)
APPLIED = ("applied", "phone_screen", "interview", "rejected", "ghosted")

_STARTED = time.time()
JOBS: Dict[int, Dict[str, Any]] = {}
PROFILE: Dict[str, Dict[str, Any]] = {}
AGENT_TOKENS: Dict[int, Dict[str, Any]] = {}  # טוקני סוכן (T37). מנתיבי /agent/v1 המוק מממש את ההוראות, הסכמה ו-/jobs (T43, T45)
_next_id = 1


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def _analysis(score: int, prob: int, rec: str, summary: str, blockers: List[str], gaps: List[str], **market) -> dict:
    """market: השדות של T64 (salary_quote, conditions, career_step, career_step_reason). בלעדיהם: ברירות המחדל."""
    return {
        "suitability_score": score,
        "acceptance_probability": prob,
        "recommendation": rec,
        "showstoppers": blockers,
        "gap_analysis": gaps,
        "job_summary_hebrew": summary,
        "formatted_message": f"*{summary}*\nציון התאמה: {score}\nסיכוי לראיון: {prob}%",
        "salary_quote": None, "conditions": [], "career_step": "unclear", "career_step_reason": None,
        **market,
    }


def _add(url: str, status: str, company: str, title: str, *, days_ago: float = 0, source: str = "mock",
         analysis: Optional[dict] = None, application_status: str = "pending", archived: bool = False,
         user_action: str = "none", applied_days_ago: Optional[float] = None, error_log: Optional[str] = None,
         description: Optional[str] = None, source_url: Optional[str] = None, animate: bool = False) -> dict:
    """מוסיף משרה לזיכרון. animate=True: מתחילה ב-NEW ומתקדמת לבד עד לסטטוס שביקשו."""
    global _next_id
    created = _now() - timedelta(days=days_ago)
    job = {
        "id": _next_id,
        "url": url,
        "source_url": source_url or url,
        "status": status,
        "company": company,
        "job_title": title,
        "source": source,
        "user_action": user_action,
        "application_status": application_status,
        "applied_at": _iso(_now() - timedelta(days=applied_days_ago)) if applied_days_ago is not None else None,
        "is_archived": archived,
        "error_log": error_log,
        "retry_count": 0,
        "not_before": None,
        "agent_note": None,
        "agent_updated_at": None,
        "agent_reason": None,
        "is_discovery": source == "discovery",
        "agent_apply_approved": False,
        "created_at": _iso(created),
        "updated_at": _iso(created),
        "scraped_at": _iso(created) if status not in ("NEW", "PENDING_RESOLVE", "RESOLVING", "FAILED_RESOLVE") else None,
        "analyzed_at": _iso(created) if status == "COMPLETED" else None,
        "full_description": description or f"תיאור משרה פיקטיבי עבור {title} ב-{company}.\nדרישות: ניסיון, עבודת צוות, אנגלית.",
        "_analysis": analysis,
        "_events": [],
        "_final": status,
        "_anim_t0": None,
    }
    if animate:
        job["status"] = "NEW"
        job["_anim_t0"] = time.time()
    JOBS[job["id"]] = job
    _next_id += 1
    return job


def _set_status(job: dict, status: str, source: str = "user", days_ago: float = 0) -> None:
    """משנה את סטטוס ההגשה ורושם אירוע (T58), כמו הטריגר בשרת: אותו סטטוס שוב לא נרשם."""
    if job["application_status"] != status:
        job["_events"].append({
            "from_status": job["application_status"], "to_status": status,
            "score": (job["_analysis"] or {}).get("suitability_score"), "source": source,
            "created_at": _iso(_now() - timedelta(days=days_ago)),
        })
    job["application_status"] = status


def _history(job: dict, *steps) -> dict:
    """ההיסטוריה של הגשה בנתוני הדוגמה: (סטטוס, source, לפני כמה ימים), מהישן לחדש. האחרון = הסטטוס הנוכחי."""
    job["application_status"] = "pending"
    for status, source, days_ago in steps:
        _set_status(job, status, source, days_ago)
    return job


# --- משרות נבחרות (T61): אותו מבנה כמו ב-src/models/discovery_models.py ---

DISCOVERY: Dict[str, Any] = {}
_MOCK_RUN_SECONDS = 5
_MOCK_MAX_COMPANIES = 60
_MOCK_BOARDS = {  # host -> פלטפורמה. המוק לא בודק את הלוח באמת
    "boards.greenhouse.io": "greenhouse", "job-boards.greenhouse.io": "greenhouse", "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby", "jobs.smartrecruiters.com": "smartrecruiters", "careers.smartrecruiters.com": "smartrecruiters",
    "www.comeet.com": "comeet",
}


def _role(title, tier, chance, terms, why, evidence=None, gap=None) -> dict:
    return {"title": title, "search_terms": terms, "evidence": evidence, "why": why, "gap": gap, "tier": tier, "chance": chance}


def _seed_discovery(good: dict, mid: dict) -> None:
    now = _now()

    def company(cid, name, platform, open_count, matched, error=None, active=True, ok_hours=6):
        return {"id": cid, "name": name, "platform": platform, "active": active, "open_count": open_count,
                "matched_count": matched, "last_ok_at": _iso(now - timedelta(hours=ok_hours)) if ok_hours else None, "last_error": error,
                "_key": name.lower()}

    def pick(pid, cid, title, state, chance, interest, reason, *, hours, skip=None, step="parallel", job=None, location="תל אביב, ישראל"):
        name = DISCOVERY["companies"][cid]["name"]
        return {"id": pid, "company_id": cid, "company": name, "title": title, "location": location,
                "url": f"https://example-jobs.test/board/{pid}", "published_at": _iso(now - timedelta(days=2, hours=hours)),
                "first_seen_at": _iso(now - timedelta(hours=hours)), "decided_at": _iso(now - timedelta(hours=hours)),
                "state": state, "skip_reason": skip, "chance": chance, "interest": interest, "career_step": step,
                "reason": reason, "_job": job}

    DISCOVERY.clear()
    DISCOVERY.update({
        "settings": {"enabled": True, "include": ["Customer Success"], "exclude": ["Intern", "סטודנט"], "locations": ["ישראל"],
                     "allow_remote": True, "daily_limit": 5, "roles": ["מנהל/ת הצלחת לקוחות"]},
        "suggested": [
            _role("מנהל/ת הצלחת לקוחות", "core", 65, ["Customer Success Manager", "CSM", "מנהל הצלחת לקוחות"],
                  "עבד/ה מול לקוחות עסקיים וליווה/תה הטמעות.", "ליווי לקוחות בהטמעת המערכת"),
            _role("מהנדס/ת פתרונות", "adjacent", 45, ["Solutions Engineer", "Sales Engineer", "מהנדס פתרונות"],
                  "רקע טכני ועבודה מול לקוחות.", "חיבור API של לקוחות", "ניסיון במכירה טכנית"),
            _role("מנהל/ת מוצר", "stretch", 25, ["Product Manager", "מנהל מוצר"], "מכיר/ה את הלקוחות ואת המוצר.", None,
                  "אין ניסיון בהובלת מוצר"),
        ],
        "suggested_at": _iso(now - timedelta(days=3)),
        "companies": {c["id"]: c for c in (
            company(1, "חברת אלמוג", "greenhouse", 42, 4), company(2, "חברת ברקת", "comeet", 17, 2),
            company(3, "חברת גלעד", "ashby", None, None, "הלוח לא נמצא. ייתכן שהחברה עברה למערכת אחרת.", ok_hours=0),
            company(4, "חברת דולב", "lever", 88, 0, active=False, ok_hours=70))},
        "run_at": time.time() - 6 * 3600, "run_seconds": 90,
        "counts": {"scanned": 59, "new": 6, "matched": 6, "selected": 2}, "error": None,
        "note": "2 משרות מחכות להרצה הבאה.",
    })
    cs = _add("https://example-jobs.test/board/1", "COMPLETED", "חברת אלמוג", "Customer Success Manager", days_ago=0.25,
              source="discovery", analysis=good)
    ob = _add("https://example-jobs.test/board/2", "COMPLETED", "חברת ברקת", "Onboarding Manager", days_ago=1.2,
              source="discovery", analysis=mid)
    ob["agent_apply_approved"] = True
    waiting = _add("https://example-jobs.test/board/3", "WAITING_FOR_AI", "חברת אלמוג", "Technical Account Manager",
                   days_ago=0.24, source="discovery")
    DISCOVERY["picks"] = [
        pick(1, 1, "Customer Success Manager", "selected", 72, 85, "ניסיון ישיר בליווי לקוחות", hours=6, step="upgrade", job=cs["id"]),
        pick(3, 1, "Technical Account Manager", "selected", 61, 70, "רקע טכני ולקוחות", hours=6, job=waiting["id"]),
        pick(2, 2, "Onboarding Manager", "selected", 58, 60, "הטמעות דומות", hours=29, job=ob["id"]),
        pick(4, 2, "Implementation Specialist", "selected", 55, 50, "המשרה נמחקה מהרשימה שלך", hours=100, step="step_down"),
        pick(5, 1, "Director of Customer Success", "skipped", 25, 80, "נדרשות 7 שנות ניהול צוות", hours=6, skip="blocker", step="upgrade"),
        pick(6, 1, "Enterprise CSM, DACH", "skipped", 22, 40, "נדרשת גרמנית ברמת שפת אם", hours=6, skip="low_chance"),
        pick(7, 2, "Customer Support Representative", "skipped", 80, 20, "משמרות, זוטר מהתפקיד הנוכחי", hours=6, skip="low_interest", step="step_down"),
        pick(8, 1, "CS Operations Manager", "new", 52, 55, "מתאימה, היו טובות ממנה", hours=6, skip="over_limit"),
        pick(9, 2, "Customer Success Lead", "new", None, None, "לא דורגה: חסרה בתשובת המודל", hours=6, skip="unranked", step=None, location=None),
        pick(10, 2, "Customer Success Engineer", "skipped", None, None, "כבר נמצאת אצלך", hours=30, skip="duplicate", step=None),
    ]


def _seed() -> None:
    JOBS.clear()
    PROFILE.clear()
    AGENT_TOKENS.clear()
    global _next_id
    _next_id = 1
    good = _analysis(88, 72, "להגיש", "משרת פיתוח Backend בחברת מוצר, התאמה גבוהה לניסיון.", [], ["ניסיון ב-Kubernetes"],
                     salary_quote="28,000-34,000 ₪", conditions=["היברידי, 3 ימים במשרד", "קרן השתלמות", "אופציות"],
                     career_step="upgrade", career_step_reason="אחריות על צוות קטן, לעומת תפקיד בלי ניהול היום.")
    mid = _analysis(61, 40, "להגיש", "תפקיד מעורב: חצי פיתוח וחצי תמיכה.", [], ["ניסיון ניהולי", "Go"],
                    conditions=["משרה מלאה מהמשרד"],
                    career_step="parallel", career_step_reason="אותו דרג ותחומי אחריות דומים.")
    bad = _analysis(32, 8, "לא להגיש", "דורש 8 שנות ניסיון ותואר שני.", ["8 שנות ניסיון"], ["תואר שני", "ניסיון ניהולי"])
    # מנותחות, ממתינות להחלטה
    _add("https://example-jobs.test/jobs/1001", "COMPLETED", "אלפא טק", "מפתח/ת Backend", days_ago=1, analysis=good)
    _add("https://example-jobs.test/jobs/1002", "COMPLETED", "בטא סיסטמס", "מפתח/ת Full Stack", days_ago=2, analysis=mid)
    _add("https://example-jobs.test/jobs/1003", "COMPLETED", "גמא דאטה", "מהנדס/ת נתונים בכיר/ה", days_ago=3, analysis=bad)
    # הוגשו: אחת טרייה, אחת ישנה (מעל 14 יום) ללא עדכון, אחת בראיון
    _history(_add("https://example-jobs.test/jobs/1004", "COMPLETED", "דלתא סופט", "מפתח/ת Python", days_ago=5,
                  analysis=good, user_action="applied", applied_days_ago=3, archived=True), ("applied", "user", 3))
    _history(_add("https://example-jobs.test/jobs/1005", "COMPLETED", "אפסילון", "מפתח/ת Node.js", days_ago=30,
                  analysis=good, user_action="applied", applied_days_ago=21, archived=True), ("applied", "backfill", 21))
    _history(_add("https://example-jobs.test/jobs/1006", "COMPLETED", "זטא לבס", "מהנדס/ת תוכנה", days_ago=12,
                  analysis=good, user_action="applied", applied_days_ago=9, archived=True),
             ("applied", "agent", 9), ("phone_screen", "agent", 5), ("interview", "user", 1))
    rejected = _add("https://example-jobs.test/jobs/1007", "COMPLETED", "אתא רשת", "מפתח/ת Frontend", days_ago=20,
                    analysis=mid, user_action="applied", applied_days_ago=15, archived=True)
    _history(rejected, ("applied", "user", 15), ("rejected", "agent", 2))
    # דחייה שסוכן חיצוני (Manus) מצא במייל ועדכן (T37)
    rejected["agent_note"] = f"{(_now() - timedelta(days=2)).date().isoformat()}: מייל דחייה ממחלקת הגיוס של אתא רשת"
    rejected["agent_updated_at"] = _iso(_now() - timedelta(days=2))
    # ללא מענה: התחזוקה היומית סימנה אחרי 30 יום (T58)
    _history(_add("https://example-jobs.test/jobs/1010", "COMPLETED", "כף נתונים", "מפתח/ת Backend", days_ago=50,
                  analysis=bad, user_action="applied", applied_days_ago=45, archived=True),
             ("applied", "user", 45), ("ghosted", "auto", 15))
    # משרה שהסוכן מצא בעצמו ושלח (T43): עוד לא הוגשה, עם ההסבר שלו (agent_reason, T44)
    found = _add("https://example-jobs.test/jobs/1009", "COMPLETED", "יוד ענן", "מהנדס/ת Platform", days_ago=0.2,
                 analysis=good, source="agent")
    found["agent_reason"] = "נמצאה ע״י הסוכן: Kubernetes ו-Python, היברידי במרכז"
    # הגשה שהסוכן שלח וגם עדכן אחר כך: גם הסבר וגם הערת סטטוס (T44)
    rejected["source"] = "agent"
    rejected["agent_reason"] = "נמצאה ע״י הסוכן: Frontend עם React, עד 3 שנות ניסיון"
    # לא רלוונטית / ארכיון
    _add("https://example-jobs.test/jobs/1008", "COMPLETED", "תטא מערכות", "DevOps", days_ago=8, analysis=bad,
         application_status="not_relevant", user_action="ignored", archived=True)
    # בעיבוד, בכל שלב
    for i, st in enumerate(["NEW", "PENDING_RESOLVE", "RESOLVING", "WAITING_FOR_SCRAPE", "SCRAPING", "WAITING_FOR_AI", "ANALYZING"]):
        _add(f"https://example-jobs.test/jobs/11{i:02d}", st, "Identifying...", "Identifying...", days_ago=0.01)
    # נכשלו
    _add("https://example-jobs.test/jobs/1201", "FAILED_RESOLVE", "Identifying...", "Identifying...", days_ago=1,
         error_log="לא ניתן לפענח את הקישור")
    _add("https://example-jobs.test/jobs/1202", "FAILED_SCRAPE", "יוטא", "מפתח/ת Java", days_ago=1,
         error_log="הדף דורש התחברות")
    _add("https://example-jobs.test/jobs/1203", "FAILED_ANALYSIS", "כפא", "QA Automation", days_ago=1,
         error_log="תשובת ה-AI לא עברה אימות", description="תיאור משרה שנסרק בהצלחה, הניתוח נכשל.")
    _add("https://example-jobs.test/jobs/1204", "NO_DATA", "למדא", "Data Analyst", days_ago=2,
         error_log="הדף ריק אחרי הסריקה")
    dup = _add("https://example-jobs.test/jobs/1001?ref=dup", "DUPLICATE", "אלפא טק", "מפתח/ת Backend", days_ago=0.5,
               error_log="משרה כפולה")
    dup["source_url"] = "https://example-jobs.test/jobs/1001"
    _seed_discovery(good, mid)
    # ידנית
    _add("manual://seed-1", "COMPLETED", "מו חברה", "משרה ידנית", days_ago=4, source="manual", analysis=mid)
    PROFILE["resume"] = {"content": "קורות חיים פיקטיביים.\nמפתח/ת תוכנה, 5 שנות ניסיון ב-Python וב-React.", "updated_at": _iso(_now() - timedelta(days=2))}
    PROFILE["context"] = {"content": "הקשר אישי פיקטי: מחפש/ת עבודה היברידית במרכז.", "updated_at": _iso(_now() - timedelta(days=2))}


_seed()


def _tick(job: dict) -> None:
    """מקדם משרה חדשה בצינור לפי הזמן שעבר (בלי threads: מחושב בכל קריאה)."""
    t0 = job.get("_anim_t0")
    if t0 is None:
        return
    final = job["_final"]
    steps = int((time.time() - t0) / STEP_SECONDS)
    if "fail" in job["url"].lower() and final == "COMPLETED" and not job.get("_retried"):
        final = "FAILED_SCRAPE"
    path = PIPELINE[:3] if final.startswith("FAILED") else PIPELINE
    if steps >= len(path):
        job["status"] = final
        job["_anim_t0"] = None
        if final == "COMPLETED":
            host = urlsplit(job["url"]).hostname or "example"
            job["company"] = host.split(".")[0].capitalize() if job["company"] == "Identifying..." else job["company"]
            if job["job_title"] == "Identifying...":
                job["job_title"] = "משרה שנקלטה"
            job["_analysis"] = job["_analysis"] or _analysis(
                70, 50, "להגיש", "ניתוח פיקטיבי של המוק.", [], ["פער לדוגמה"])
            job["analyzed_at"] = job["scraped_at"] = job["updated_at"] = _iso(_now())
        else:
            job["error_log"] = "הדף דורש התחברות (מוק)"
            job["updated_at"] = _iso(_now())
        return
    job["status"] = path[steps]
    job["updated_at"] = _iso(_now())


def _tick_all() -> None:
    for job in JOBS.values():
        _tick(job)


def _public(job: dict, full: bool) -> dict:
    out = {k: v for k, v in job.items() if not k.startswith("_")}
    analysis = job.get("_analysis")
    if analysis:
        out.update({k: v for k, v in analysis.items() if full or k not in ("formatted_message", "job_summary_hebrew")})
    if not full:
        out.pop("full_description", None)
    return out


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Job not found")


def _by_url(url: str) -> Optional[dict]:
    for job in JOBS.values():
        if url in (job["url"], job["source_url"]):
            return job
    return None


def _is_job_link(url: str) -> bool:
    return any(h in url.lower() for h in _JOB_HOSTS) or "example-jobs.test" in url


def _extract(text: str) -> dict:
    jobs, ignored, titles = [], [], {}
    for raw in _URL_RE.findall(text or ""):
        url = raw.rstrip(".,;:!?")
        if url in jobs or any(i["url"] == url for i in ignored):
            continue
        if _is_job_link(url):
            jobs.append(url)
        else:
            ignored.append({"url": url, "reason": "לא נראה כקישור למשרה"})
    return {"jobs": jobs, "ignored": ignored, "titles": titles}


def _ingest(urls: List[str], source: str) -> dict:
    added, skipped = [], []
    for url in urls:
        existing = _by_url(url)
        if existing:
            skipped.append({"id": existing["id"], "url": url, "date": (existing["created_at"] or "")[:10],
                            "company": existing["company"], "status": existing["status"]})
            continue
        job = _add(url, "COMPLETED", "Identifying...", "Identifying...", source=source, animate=True)
        added.append({"id": job["id"], "url": url})
    return {
        "message": f"Processed {len(added) + len(skipped)} jobs",
        "added": len(added), "added_urls": [j["url"] for j in added], "added_jobs": added,
        "skipped": len(skipped), "skipped_urls": skipped,
    }


# --- בקשות ---

class UrlsBody(BaseModel):
    urls: List[str]


class TextBody(BaseModel):
    text: str


class ManualJobBody(BaseModel):
    text: str
    title: Optional[str] = "משרה ידנית"
    company: Optional[str] = "לא צוין"
    url: Optional[str] = None


class ActionBody(BaseModel):
    url: str
    action: str


class ManualUpdateBody(BaseModel):
    url: str
    company: str
    title: str
    description: str


class StatusBody(BaseModel):
    url: str
    status: str
    is_archived: Optional[bool] = None


class ContentBody(BaseModel):
    content: str


# --- בריאות ---

def _health_body() -> dict:
    return {"status": "ok", "uptime_seconds": round(time.time() - _STARTED), "db": {"ok": True, "latency_ms": 1},
            "workers": {n: {"running": True} for n in ("resolver", "scraper", "ai")}}


@app.get("/ping")
def ping():
    return {"ok": True}


@app.get("/health")
def health():
    return _health_body()


@app.get("/api/health")
def api_health():
    return _health_body()


# --- משרות ---

@app.get("/api/results")
def get_jobs():
    _tick_all()
    return [_public(j, False) for j in sorted(JOBS.values(), key=lambda j: j["created_at"], reverse=True)]


# queue לפני {job_id}: אחרת "queue" ייתפס כ-id (בשרת האמיתי job_id:int)
@app.get("/api/jobs/queue")
def queue_snapshot():
    _tick_all()
    counts: Dict[str, int] = {}
    for j in JOBS.values():
        counts[j["status"]] = counts.get(j["status"], 0) + 1
    version = f"{max((j['updated_at'] for j in JOBS.values()), default='0')}:{len(JOBS)}"
    return {"counts": counts, "version": version, "ai": {"paused_until": None, "reason": None}}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: int):
    job = JOBS.get(job_id)
    if not job:
        raise _not_found()
    _tick(job)
    return {**_public(job, True), "events": job["_events"]}


def _stats_group(jobs: List[dict]) -> dict:
    """השורה של by_score / by_source: כמה הוגשו, כמה הגיעו לשיחה או ראיון, כמה נדחו וכמה בלי מענה."""
    return {
        "total": len(jobs),
        "responded_positive": sum(_reached(j, "phone_screen") or _reached(j, "interview") for j in jobs),
        "rejected": sum(j["application_status"] == "rejected" for j in jobs),
        "no_response": sum(j["application_status"] == "ghosted" for j in jobs),
    }


def _reached(job: dict, status: str) -> bool:
    return any(e["to_status"] == status for e in job["_events"])


def _score_band(job: dict) -> str:
    score = job["_events"][0]["score"] if job["_events"] else None
    return "unknown" if score is None else "80+" if score >= 80 else "60-79" if score >= 60 else "<60"


def _response_days(job: dict) -> Optional[float]:
    """ימים מההגשה עד התגובה הראשונה. backfill = זמן משוער, לא נספר."""
    events = job["_events"]
    answer = next((e for e in events if e["to_status"] in ("phone_screen", "interview", "rejected")), None)
    if not answer or events[0]["to_status"] != "applied" or events[0]["source"] == "backfill":
        return None
    return (datetime.fromisoformat(answer["created_at"]) - datetime.fromisoformat(events[0]["created_at"])).total_seconds() / 86400


# T58: אותו מבנה כמו application_stats בשרת, בחישוב פשוט (בלי הטיפול של השרת בהגשה שבוטלה והוגשה שוב)
@app.get("/api/applications/stats")
def application_stats():
    jobs = [j for j in JOBS.values() if j["application_status"] in APPLIED]
    days = [d for d in map(_response_days, jobs) if d is not None]
    month_ago = _iso(_now() - timedelta(days=30))
    sources = sorted({j["source"] for j in jobs}, key=lambda s: (-sum(j["source"] == s for j in jobs), s))
    totals = _stats_group(jobs)
    return {
        "total": totals["total"],
        "open": totals["total"] - totals["rejected"] - totals["no_response"],
        "no_response": totals["no_response"],
        "rejected": totals["rejected"],
        "reached_phone_screen": sum(_reached(j, "phone_screen") for j in jobs),
        "reached_interview": sum(_reached(j, "interview") for j in jobs),
        "last_30_days": sum(bool(j["applied_at"]) and j["applied_at"] >= month_ago for j in jobs),
        "median_days_to_response": round(statistics.median(days), 1) if days else None,
        "by_score": [{"band": b, **_stats_group([j for j in jobs if _score_band(j) == b])}
                     for b in ("80+", "60-79", "<60", "unknown")],
        "by_source": [{"source": s, **_stats_group([j for j in jobs if j["source"] == s])} for s in sources],
    }


@app.post("/api/jobs/url")
def add_url_jobs(body: UrlsBody):
    if len(body.urls) == 1 and _by_url(body.urls[0]):
        existing = _by_url(body.urls[0])
        date = (existing["created_at"] or "")[:10]
        raise HTTPException(409, detail={"message": f"קישור זה נסרק בעבר בתאריך {date}", "url": body.urls[0], "date": date})
    return _ingest(body.urls, "extension")


@app.post("/api/jobs/raw")
def add_raw_text(body: TextBody):
    links = _extract(body.text)
    result = _ingest(links["jobs"], "web")
    result["ignored"] = links["ignored"]
    return result


@app.post("/api/jobs/extract-links")
def preview_links(body: TextBody):
    return _extract(body.text)


@app.post("/api/jobs/text")
def add_text_job(body: ManualJobBody):
    url = (body.url or "").strip() or f"manual://{uuid.uuid4().hex}"
    if body.url:
        if not re.match(r"https?://[^/\s]+\.[^/\s]+", url):
            raise HTTPException(422, detail="url must be an http(s) link to a job page")
        existing = _by_url(url)
        if existing:
            date = (existing["created_at"] or "")[:10]
            raise HTTPException(409, detail={"message": f"קישור זה נסרק בעבר בתאריך {date}", "url": url, "date": date})
    job = _add(url, "COMPLETED", body.company or "לא צוין", body.title or "משרה ידנית", source="manual",
               animate=True, description=body.text)
    job["_anim_t0"] -= 2 * STEP_SECONDS  # ידנית מדלגת על פענוח וסריקה
    return {"message": "Manual job added to AI queue", "url": url, "id": job["id"]}


@app.delete("/api/jobs")
def delete_job(url: str):
    job = _by_url(url)
    if not job:
        raise _not_found()
    del JOBS[job["id"]]
    return {"message": "Job deleted", "deleted": 1}


@app.post("/api/jobs/action")
def update_action(body: ActionBody):
    job = _by_url(body.url)
    if not job:
        raise _not_found()
    if body.action not in ("applied", "ignored", "archive", "none"):
        raise HTTPException(422, detail="invalid action")
    if body.action == "archive" and job["application_status"] in APPLIED:  # הגשה: רק לארכיון, כמו בשרת (T58)
        job["is_archived"], job["updated_at"] = True, _iso(_now())
        return {"message": "Status updated successfully"}
    job["user_action"] = body.action
    job["is_archived"] = body.action != "none"
    job["agent_note"] = job["agent_updated_at"] = None  # agent_reason נשאר (T44)
    if body.action == "applied":
        _set_status(job, "applied")
        job["applied_at"] = _iso(_now())
    elif body.action == "ignored":
        _set_status(job, "not_relevant")
    elif body.action == "none":
        _set_status(job, "pending")
        job["applied_at"] = None
    job["updated_at"] = _iso(_now())
    return {"message": "Status updated successfully"}


@app.delete("/api/history")
def clear_history():
    # הגשות נשארות, כמו בשרת (T58)
    gone = [i for i, j in JOBS.items() if j["is_archived"] and j["application_status"] not in APPLIED and not j["applied_at"]]
    for i in gone:
        del JOBS[i]
    return {"message": "History cleared from SQL", "deleted": len(gone)}


@app.post("/api/jobs/manual-update")
def manual_update(body: ManualUpdateBody):
    job = _by_url(body.url)
    if not job:
        raise _not_found()
    job.update(company=body.company, job_title=body.title, full_description=body.description, error_log=None)
    _restart(job)
    return {"message": "Job updated and re-queued for AI"}


@app.post("/api/jobs/retry")
def retry_endpoint(url: str):
    job = _by_url(url)
    if not job:
        raise _not_found()
    job["retry_count"] += 1
    job["error_log"] = None
    job["_retried"] = True  # הניסיון החוזר מצליח, גם לקישור שמכיל "fail"
    _restart(job)
    return {"message": "Job queued for retry", "status": "NEW"}


def _restart(job: dict) -> None:
    job["_final"] = "COMPLETED"
    job["_anim_t0"] = time.time()
    job["status"] = "NEW"
    job["updated_at"] = _iso(_now())


@app.post("/api/jobs/application-status")
def update_job_status(body: StatusBody):
    if body.status not in ("pending", "not_relevant", "applied", "phone_screen", "interview", "rejected", "ghosted"):
        raise HTTPException(422, detail="invalid status")
    job = _by_url(body.url)
    if not job:
        raise _not_found()
    _set_status(job, body.status)
    job["agent_note"] = job["agent_updated_at"] = None  # שינוי ידני מאפס את הערת הסוכן, כמו בשרת. agent_reason נשאר
    if body.status == "applied" and not job["applied_at"]:
        job["applied_at"] = _iso(_now())
    elif body.status == "pending":
        job["applied_at"] = None
    if body.is_archived is not None:
        job["is_archived"] = body.is_archived
    job["updated_at"] = _iso(_now())
    return {"message": "Application status updated"}


@app.post("/api/jobs/{job_id}/manual-content")
def update_job_manually(job_id: int, content: str = Body(..., embed=True)):
    job = JOBS.get(job_id)
    if not job:
        raise _not_found()
    job.update(full_description=content, error_log=None)
    _restart(job)
    job["_anim_t0"] -= 2 * STEP_SECONDS
    return {"status": "success", "message": "Job moved to AI analysis"}


# --- משרות נבחרות (T61) ---

class DiscoverySettingsBody(BaseModel):
    enabled: Optional[bool] = None
    include: Optional[List[str]] = Field(None, max_length=30)
    exclude: Optional[List[str]] = Field(None, max_length=30)
    locations: Optional[List[str]] = Field(None, max_length=20)
    allow_remote: Optional[bool] = None
    daily_limit: Optional[int] = Field(None, ge=1, le=10)
    roles: Optional[List[str]] = Field(None, max_length=20)


class CompanyBody(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)
    name: Optional[str] = Field(None, max_length=100)


class ActiveBody(BaseModel):
    active: bool


class ApprovalBody(BaseModel):
    approved: bool


def _hidden(item: dict) -> dict:
    return {k: v for k, v in item.items() if not k.startswith("_")}


def _discovery_roles() -> List[dict]:
    chosen = DISCOVERY["settings"]["roles"]
    return [{**r, "selected": r["title"] in chosen} for r in DISCOVERY["suggested"]]


def _discovery_running() -> bool:
    return time.time() - DISCOVERY["run_at"] < DISCOVERY["run_seconds"]


def _discovery_blocked() -> Optional[str]:
    settings = DISCOVERY["settings"]
    if not settings["enabled"]:
        return "disabled"
    if not settings["include"] and not settings["roles"]:
        return "no_terms"
    return None if any(c["active"] for c in DISCOVERY["companies"].values()) else "no_companies"


@app.get("/api/discovery")
def get_discovery():
    started = datetime.fromtimestamp(DISCOVERY["run_at"], timezone.utc)
    running, blocked = _discovery_running(), _discovery_blocked()
    day_ago = _iso(_now() - timedelta(hours=12))
    return {
        "settings": DISCOVERY["settings"], "roles": _discovery_roles(), "roles_suggested_at": DISCOVERY["suggested_at"],
        "companies": [_hidden(c) for c in DISCOVERY["companies"].values()], "max_companies": _MOCK_MAX_COMPANIES,
        "last_run": {"started_at": _iso(started),
                     "finished_at": None if running else _iso(started + timedelta(seconds=DISCOVERY["run_seconds"])),
                     **DISCOVERY["counts"], "error": DISCOVERY["error"], "note": DISCOVERY["note"]},
        "next_run_at": None if blocked else _iso(max(started + timedelta(hours=20), _now())),
        "running": running, "blocked_by": blocked,
        "selected_today": sum(p["state"] == "selected" and p["decided_at"] > day_ago for p in DISCOVERY["picks"]),
    }


@app.put("/api/discovery/settings")
def update_discovery_settings(body: DiscoverySettingsBody):
    changes = body.model_dump(exclude_unset=True)
    if any(v is None for v in changes.values()):
        raise HTTPException(422, detail="ערך חסר")
    unknown = set(changes.get("roles", [])) - {r["title"] for r in DISCOVERY["suggested"]}
    if unknown:
        raise HTTPException(422, detail=f"כיוון שלא נמצא ברשימת ההצעות: {min(unknown)}")
    DISCOVERY["settings"].update(changes)
    return DISCOVERY["settings"]


@app.post("/api/discovery/companies")
def add_discovery_company(body: CompanyBody):
    parts = urlsplit(body.url if "://" in body.url else f"https://{body.url}")
    platform = _MOCK_BOARDS.get(parts.hostname or "")
    slug = next((p for p in parts.path.split("/") if p and p != "jobs"), None)
    if not platform or not slug:
        raise HTTPException(422, detail="הקישור לא מוכר. צריך קישור ללוח המשרות של החברה ב-Greenhouse, Lever, Ashby, SmartRecruiters, Comeet או Workday.")
    if "missing" in slug:
        raise HTTPException(422, detail="הלוח לא נמצא. ייתכן שהחברה עברה למערכת אחרת.")
    if "fail" in slug:
        raise HTTPException(502, detail="הלוח לא ענה. אפשר לנסות שוב בעוד כמה דקות.")
    companies = DISCOVERY["companies"]
    if any(c["_key"] == slug.lower() for c in companies.values()):
        raise HTTPException(409, detail="החברה כבר במעקב.")
    if len(companies) >= _MOCK_MAX_COMPANIES:
        raise HTTPException(422, detail=f"אפשר לעקוב אחרי עד {_MOCK_MAX_COMPANIES} חברות. צריך להסיר אחת קודם.")
    cid = max(companies, default=0) + 1
    companies[cid] = {"id": cid, "name": (body.name or "").strip() or slug, "platform": platform, "active": True, "open_count": 12,
                      "matched_count": None, "last_ok_at": _iso(_now()), "last_error": None, "_key": slug.lower()}
    return _hidden(companies[cid])


def _discovery_company(company_id: int) -> dict:
    company = DISCOVERY["companies"].get(company_id)
    if not company:
        raise HTTPException(404, detail="החברה לא נמצאה במעקב.")
    return company


@app.patch("/api/discovery/companies/{company_id}")
def update_discovery_company(company_id: int, body: ActiveBody):
    company = _discovery_company(company_id)
    company["active"] = body.active
    return _hidden(company)


@app.delete("/api/discovery/companies/{company_id}")
def delete_discovery_company(company_id: int):
    _discovery_company(company_id)
    del DISCOVERY["companies"][company_id]
    DISCOVERY["picks"] = [p for p in DISCOVERY["picks"] if p["company_id"] != company_id]
    return {"message": "Company removed"}


@app.get("/api/discovery/suggestions")
def discovery_suggestions():
    tracked = {c["_key"] for c in DISCOVERY["companies"].values()}
    from_jobs = [
        {"name": "אלפא טק", "platform": "greenhouse", "url": "https://boards.greenhouse.io/alphatech", "jobs_count": 3, "best_score": 88, "applied": True},
        {"name": "בטא סיסטמס", "platform": "comeet", "url": "https://www.comeet.com/jobs/betasystems/11.111", "jobs_count": 1, "best_score": 61, "applied": False},
        {"name": "גמא דאטה", "platform": "lever", "url": "https://jobs.lever.co/gammadata", "jobs_count": 1, "best_score": None, "applied": False},
    ]
    starter = [
        {"name": "חברה לדוגמה א", "platform": "ashby", "url": "https://jobs.ashbyhq.com/example-a", "note": "SaaS, מגייסת תפקידי לקוחות"},
        {"name": "חברה לדוגמה ב", "platform": "greenhouse", "url": "https://boards.greenhouse.io/example-b", "note": None},
    ]

    def fresh(items):
        return [i for i in items if not tracked & set(i["url"].lower().split("/"))]

    return {"from_jobs": fresh(from_jobs), "starter": fresh(starter)}


@app.post("/api/discovery/roles")
def suggest_discovery_roles():
    if not PROFILE["resume"]["content"].strip():
        raise HTTPException(422, detail="אין קורות חיים בפרופיל. צריך להוסיף אותם קודם.")
    DISCOVERY["suggested_at"] = _iso(_now())
    return {"roles": _discovery_roles(), "roles_suggested_at": DISCOVERY["suggested_at"]}


@app.post("/api/discovery/run", status_code=202)
def run_discovery():
    blocked = _discovery_blocked()
    if blocked:
        raise HTTPException(422, detail={"disabled": "החיפוש כבוי.", "no_terms": "אין מילות חיפוש או כיווני תפקיד.",
                                         "no_companies": "אין חברות פעילות במעקב."}[blocked])
    if _discovery_running():
        raise HTTPException(409, detail="החיפוש כבר רץ.")
    retry_at = datetime.fromtimestamp(DISCOVERY["run_at"], timezone.utc) + timedelta(minutes=10)
    if retry_at > _now():
        raise HTTPException(429, detail={"message": "החיפוש רץ לפני פחות מ-10 דקות.", "retry_at": _iso(retry_at)})
    DISCOVERY.update(run_at=time.time(), run_seconds=_MOCK_RUN_SECONDS, counts={"scanned": 59, "new": 0, "matched": 6, "selected": 0},
                     note="המשרות של היום כבר מוינו. משרות חדשות ימוינו מחר.")
    return {"message": "Discovery run queued"}


def _pick_public(pick: dict) -> dict:
    job = JOBS.get(pick["_job"]) if pick["_job"] else None
    if job:
        _tick(job)
    analysis = (job["_analysis"] or {}) if job else {}
    return {**_hidden(pick), "agent_apply_approved": bool(job and job["agent_apply_approved"]), "job": job and {
        **{k: job[k] for k in ("id", "url", "status", "application_status", "is_archived")},
        "provisional": False, "conditions": analysis.get("conditions", []),
        **{k: analysis.get(k) for k in ("suitability_score", "recommendation", "career_step", "career_step_reason", "salary_quote")},
    }}


@app.get("/api/discovery/picks")
def discovery_picks(days: int = Query(30, ge=1, le=90), include_skipped: bool = False):
    since = _iso(_now() - timedelta(days=days))
    picks = [p for p in DISCOVERY["picks"] if p["decided_at"] >= since and (include_skipped or p["state"] == "selected")]
    return [_pick_public(p) for p in sorted(picks, key=lambda p: (p["decided_at"], p["chance"] or 0), reverse=True)]


@app.post("/api/jobs/{job_id}/agent-approval")
def set_agent_approval(job_id: int, body: ApprovalBody):
    job = JOBS.get(job_id)
    if not job:
        raise _not_found()
    job["agent_apply_approved"] = body.approved
    return {"id": job_id, "agent_apply_approved": body.approved}


# --- טוקני סוכן (T37) ---

class AgentTokenBody(BaseModel):
    name: str


def _token_public(token: dict) -> dict:
    return {k: v for k, v in token.items() if k != "_token"}


@app.get("/api/agent-tokens")
def list_agent_tokens():
    return [_token_public(t) for t in sorted(AGENT_TOKENS.values(), key=lambda t: -t["id"])]


@app.post("/api/agent-tokens")
def create_agent_token(body: AgentTokenBody):
    name = body.name.strip()
    if not name or len(name) > 100:
        raise HTTPException(422, detail="name is required (1-100 characters)")
    token_id = max(AGENT_TOKENS, default=0) + 1
    token = f"jmag_mock{uuid.uuid4().hex}"  # פיקטיבי: לא עובד מול שום שרת
    AGENT_TOKENS[token_id] = {
        "id": token_id, "name": name, "token_prefix": token[:8],
        "scopes": ["applications:read", "applications:write", "jobs:write"],
        "created_at": _iso(_now()), "last_used_at": None, "revoked_at": None, "_token": token,
    }
    return {**_token_public(AGENT_TOKENS[token_id]), "token": token}


@app.delete("/api/agent-tokens/{token_id}")
def revoke_agent_token(token_id: int):
    token = AGENT_TOKENS.get(token_id)
    if not token:
        raise HTTPException(404, detail="Agent token not found")
    token["revoked_at"] = token["revoked_at"] or _iso(_now())
    return {"message": "Agent token revoked"}


# דף ההוראות ל-Manus ו-OpenAPI של /agent/v1 (T40). פתוחים כמו בשרת. ההוראות: אותו קובץ (קריאה כטקסט,
# בלי import מ-src). הסכמה כאן מינימלית. מהנתיבים המוגנים המוק מממש רק את POST /agent/v1/jobs (למטה).
_AGENT_INSTRUCTIONS = Path(__file__).resolve().parent.parent / "src" / "agent_instructions.md"


def _mock_base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


@app.get("/agent/v1/instructions")
def agent_instructions(request: Request):
    text = _AGENT_INSTRUCTIONS.read_text(encoding="utf-8").replace("{{BASE_URL}}", _mock_base(request))
    return Response(content=text, media_type="text/markdown; charset=utf-8")


@app.get("/agent/v1/openapi.json")
def agent_openapi(request: Request):
    return {
        "openapi": "3.1.0",
        "info": {"title": "JobMatch agent API (mock)", "version": "mock"},
        "servers": [{"url": _mock_base(request)}],
        "paths": {
            "/agent/v1/application-statuses": {"get": {"summary": "Allowed status values"}},
            "/agent/v1/applications": {"get": {"summary": "Submitted applications, newest first"}},
            "/agent/v1/applications/{job_id}/status": {"post": {"summary": "Update one application"}},
            "/agent/v1/jobs": {
                "post": {"summary": "Send job links (max 20 per request, 50 per 24 hours)"},
                "get": {"summary": "Status, score and short recommendation of jobs, newest first"},
            },
        },
    }


# POST /agent/v1/jobs (T43): כמו בשרת, בגרסה פשוטה. כל טוקן שנראה כמו טוקן סוכן מתקבל (בלי בדיקת scope).
_MOCK_AGENT_MAX_LINKS = 20
_MOCK_AGENT_MAX_PER_DAY = 50


class AgentJobsBody(BaseModel):
    text: str = Field(..., min_length=1, max_length=20_000)
    found_by: Literal["user", "agent"] = "user"
    note: Optional[str] = Field(None, max_length=500)


def _require_mock_agent_token(request: Request) -> None:
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
    if not token:
        raise HTTPException(401, detail="Missing agent token")


@app.post("/agent/v1/jobs")
def agent_submit_jobs(body: AgentJobsBody, request: Request):
    _require_mock_agent_token(request)
    links = _extract(body.text)
    if len(links["jobs"]) > _MOCK_AGENT_MAX_LINKS:
        raise HTTPException(422, detail=f"Too many job links: {len(links['jobs'])} (max {_MOCK_AGENT_MAX_LINKS} per request)")
    since = _now() - timedelta(hours=24)
    used = sum(1 for j in JOBS.values() if j["source"] == "agent" and datetime.fromisoformat(j["created_at"]) > since)
    new = [u for u in links["jobs"] if not _by_url(u)]
    if new and used + len(new) > _MOCK_AGENT_MAX_PER_DAY:
        raise HTTPException(429, detail=f"Daily limit reached: max {_MOCK_AGENT_MAX_PER_DAY} new jobs per 24 hours")
    result = _ingest(links["jobs"], "agent")
    reason = (body.note or "").strip()
    if body.found_by == "agent":
        reason = f"נמצאה ע״י הסוכן: {reason}" if reason else "נמצאה ע״י הסוכן"
    for ref in result["added_jobs"]:
        if reason:
            JOBS[ref["id"]]["agent_reason"] = reason  # T44: הסבר קבוע, לא agent_note
    return {
        "added": result["added_jobs"],
        "existing": [{"id": d["id"], "url": d["url"]} for d in result["skipped_urls"]],
        "ignored": links["ignored"],
        "remaining_today": max(_MOCK_AGENT_MAX_PER_DAY - used - len(result["added_jobs"]), 0),
    }


# GET /agent/v1/jobs (T45): אותם שדות וסינונים כמו בשרת (list_agent_jobs), בגרסה פשוטה
_MOCK_APPLIED = ("applied", "phone_screen", "interview", "rejected", "ghosted")
_MOCK_AGENT_TEXT_MAX = 300


def _short(text: Optional[str]) -> Optional[str]:
    if text is None or len(text) <= _MOCK_AGENT_TEXT_MAX:
        return text
    return text[: _MOCK_AGENT_TEXT_MAX - 1] + "…"


def _agent_job(job: dict) -> dict:
    analysis = job.get("_analysis") or {}
    return {
        "id": job["id"],
        "title": job["job_title"],
        "company": job["company"],
        "url": job["url"],
        "status": job["status"],
        "score": analysis.get("suitability_score") if job["status"] == "COMPLETED" else None,
        "recommendation": _short(analysis.get("recommendation")) if job["status"] == "COMPLETED" else None,
        "summary": _short(analysis.get("job_summary_hebrew")) if job["status"] == "COMPLETED" else None,
        "applied": job["application_status"] in _MOCK_APPLIED,
        "application_status": job["application_status"],
        "user_action": job["user_action"],
        "sent_by_agent": job["source"] == "agent",
        "origin": "discovery" if job["is_discovery"] else "agent" if job["source"] == "agent" else "user",
        "approved_by_user": job["agent_apply_approved"] if job["is_discovery"] else None,
        "agent_reason": job["agent_reason"],
        "created_at": job["created_at"],
        "analyzed_at": job["analyzed_at"],
    }


@app.get("/agent/v1/jobs")
def agent_list_jobs(request: Request, ids: Optional[str] = None, sent_by_agent: Optional[bool] = None,
                    since: Optional[datetime] = None, min_score: Optional[int] = Query(None, ge=0, le=100),
                    not_applied: bool = False, origin: Optional[Literal["user", "agent", "discovery"]] = None,
                    limit: int = Query(50, ge=1, le=200)):
    _require_mock_agent_token(request)
    wanted = None
    if ids is not None:
        parts = [p.strip() for p in ids.split(",")]
        if not all(p.isascii() and p.isdigit() and len(p) <= 10 for p in parts) or len(parts) > 50:
            raise HTTPException(422, detail="ids must be a comma-separated list of up to 50 job ids")
        wanted = {int(p) for p in parts}
    if since is not None and since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    _tick_all()
    out = []
    for job in sorted(JOBS.values(), key=lambda j: (j["created_at"], j["id"]), reverse=True):
        item = _agent_job(job)
        if wanted is not None and item["id"] not in wanted:
            continue
        if sent_by_agent is not None and item["sent_by_agent"] != sent_by_agent:
            continue
        if origin is not None and item["origin"] != origin:
            continue
        if since is not None and datetime.fromisoformat(item["created_at"]) < since:
            continue
        if min_score is not None and (item["score"] is None or item["score"] < min_score):
            continue
        if not_applied and (item["applied"] or item["application_status"] == "not_relevant"
                            or item["user_action"] == "ignored"):
            continue
        out.append(item)
    return out[:limit]


# --- פרופיל ---

def _profile_get(kind: str) -> dict:
    return PROFILE[kind]


def _profile_save(kind: str, body: ContentBody) -> dict:
    PROFILE[kind] = {"content": body.content, "updated_at": _iso(_now())}
    return {"message": f"{kind} saved", "updated_at": PROFILE[kind]["updated_at"]}


@app.get("/api/profile/resume")
def get_resume():
    return _profile_get("resume")


@app.post("/api/profile/resume")
def save_resume(body: ContentBody):
    return _profile_save("resume", body)


@app.get("/api/profile/context")
def get_context():
    return _profile_get("context")


@app.post("/api/profile/context")
def save_context(body: ContentBody):
    return _profile_save("context", body)


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser(description="JobMatch mock API")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="info")
