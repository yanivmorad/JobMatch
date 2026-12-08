"""
T30: ניווט כמו באפליקציה מותקנת (PWA).
1. לחיצה על שם משרה, בכל מסך, פותחת את דף המשרה באפליקציה. הקישור החיצוני רק ככפתור בתוך דף המשרה.
2. מחסנית חזרה: בית -> מסך -> משרה. מהבית למסך push, ממסך למסך replace, משרה push, משרה למשרה replace.
   back מדף משרה חוזר למסך שממנו נפתחה, עוד back לבית, ועוד back יוצא מהאפליקציה.
3. קישור ישיר / רענון: back מוביל לבית ולא יוצא.

הלוגיקה נבדקת ב-Node (tests/js/nav_route.test.mjs). כאן: הרצה שלה ובדיקות מבניות.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_SRC = ROOT / "dashboard" / "src"
JS_DIR = Path(__file__).resolve().parent / "js"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")

# המקום היחיד שמותר בו קישור חיצוני למשרה: דף המשרה עצמו
JOB_PAGE_FILES = {"components/job/JobDetail.jsx"}
# מה שנראה כמו שם / כותרת של משרה בתוך JSX
TITLE_HINTS = re.compile(r"\b(title|runName|jobHeading|job_title|company|cleanTitle|jobDisplayName)\b")


def _read(rel: str) -> str:
    return (DASHBOARD_SRC / rel).read_text(encoding="utf-8")


def _jsx_files():
    for p in sorted(DASHBOARD_SRC.rglob("*.jsx")):
        yield p.relative_to(DASHBOARD_SRC).as_posix(), p.read_text(encoding="utf-8")


@needs_node
def test_nav_model_in_node():
    proc = subprocess.run(
        ["node", "--test", str(JS_DIR / "nav_route.test.mjs")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert re.search(r"# fail 0", proc.stdout), proc.stdout
    passed = int(re.search(r"# pass (\d+)", proc.stdout).group(1))
    assert passed >= 17, proc.stdout


# --- 1. שם משרה = דף משרה ---


def test_no_job_title_links_to_the_external_url():
    """אין <a href={...url}> שהתוכן שלו הוא שם / כותרת של משרה, בשום מקום."""
    offenders = []
    for rel, src in _jsx_files():
        for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", src, re.S):
            attrs, children = m.group(1), m.group(2)
            if not re.search(r"href=\{[^}]*\burl\b", attrs):
                continue
            if TITLE_HINTS.search(children):
                offenders.append(f"{rel}: {children.strip()[:80]}")
    assert offenders == [], offenders


def test_external_job_button_only_inside_the_job_page():
    """כפתור שמוביל לאתר של המשרה (Button href={job.url}) קיים רק בדף המשרה."""
    users = sorted(rel for rel, src in _jsx_files() if re.search(r"<Button\b[^>]*href=\{job\.url\}", src))
    assert set(users) <= JOB_PAGE_FILES, users
    assert users, "הכפתור לאתר המשרה חסר בדף המשרה"


def test_job_page_external_button_is_labelled_clearly():
    """'דף המשרה' הוא עכשיו הדף באפליקציה; הכפתור החיצוני אומר במפורש שהוא פותח את האתר."""
    src = _read("components/job/JobDetail.jsx")
    assert "לפתיחת המשרה באתר" in src
    assert "לדף המשרה" not in src


def test_job_title_in_the_job_page_is_not_a_link():
    src = _read("components/job/JobDetail.jsx")
    m = re.search(r"<h2\b.*?</h2>", src, re.S)
    assert m and "<a " not in m.group(0)


# --- 2-4. מחסנית החזרה ---


def test_every_screen_has_a_hash():
    nav_ids = re.findall(r"\{\s*id:\s*'(\w+)'", _read("constants/navigation.js"))
    route_src = _read("utils/navRoute.js")
    assert nav_ids
    for tab in nav_ids:
        assert re.search(rf"\b{tab}:\s*'", route_src), tab


def test_dashboard_takes_screen_and_job_from_the_navigation_hook():
    src = _read("components/JobDashboard.jsx")
    assert "useNavigation(" in src
    # המסך הפעיל לא נשמר יותר כ-state מקומי שלא מסונכרן עם ההיסטוריה
    assert "useState('dashboard')" not in src
    assert "useOpenJob" not in src


def test_navigation_hook_syncs_with_back():
    src = _read("hooks/useNavigation.js")
    assert "createNavRouter(" in src
    assert "popstate" in src


def test_job_page_back_button_closes_through_the_router():
    """ה'חזרה' / X בדף המשרה = closeJob, שעושה history.back() כשיש לאן."""
    dash = _read("components/JobDashboard.jsx")
    m = re.search(r"<JobPage\b(.*?)/>", dash, re.S)
    assert m and "onClose={closeJob}" in m.group(1)
    assert "back()" in _read("utils/navRoute.js") or "go(-" in _read("utils/navRoute.js")
