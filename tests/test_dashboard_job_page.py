"""
T28: דף משרה אחד, מכל מסך. באג: הסקירה והקליטה פתחו משרה דרך הבחירה של מסך "לבדיקה"
(openInReview), שמחפש רק במשרות שמחכות להחלטה. משרה בהגשות, בארכיון או שלא הושלמה לא נפתחה
(בדסקטופ נפתחה במקומה המשרה הראשונה ברשימה). ההגשות והארכיון החזיקו כל אחד עותק משלו של JobDetail.
עכשיו: מצב אחד ב-JobDashboard (useNavigation מ-T30, hash #/job/<id>), וכל מסך קורא ל-onOpenJob(job).

T27 (צד הדשבורד): משרה שסומנה "הגשתי" / "לא רלוונטי" או שירדה מהפיד (stale) לא מופיעה ברשימות של
משרות חדשות. כלל אחד: isInFeed ב-dashboard/src/utils/feed.js.

הלוגיקה נבדקת ב-Node (tests/js/feed.test.mjs, tests/js/job_route.test.mjs). כאן: הרצה שלהן ובדיקות מבניות.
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

# המסכים שמציגים משרות: כולם פותחים את אותו דף משרה
JOB_SCREENS = ("OverviewScreen", "ReviewScreen", "IntakeScreen", "ApplicationsScreen", "ArchiveScreen")


def _read(rel: str) -> str:
    return (DASHBOARD_SRC / rel).read_text(encoding="utf-8")


def _run_node(test_file: str, min_passed: int):
    proc = subprocess.run(
        ["node", "--test", str(JS_DIR / test_file)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert re.search(r"# fail 0", proc.stdout), proc.stdout
    passed = int(re.search(r"# pass (\d+)", proc.stdout).group(1))
    assert passed >= min_passed, proc.stdout


@needs_node
def test_feed_logic_in_node():
    _run_node("feed.test.mjs", 10)


@needs_node
def test_job_route_logic_in_node():
    _run_node("job_route.test.mjs", 3)


# --- T28: דף משרה אחד ---


def test_job_detail_is_rendered_only_by_the_job_page():
    """אין מסך שמחזיק עותק משלו של JobDetail (שנפתח רק מתוכו)."""
    users = [
        p.relative_to(DASHBOARD_SRC).as_posix()
        for p in DASHBOARD_SRC.rglob("*.jsx")
        if re.search(r"import\s+JobDetail\b", p.read_text(encoding="utf-8"))
    ]
    assert users == ["components/job/JobPage.jsx"], users


@pytest.mark.parametrize("screen", JOB_SCREENS)
def test_every_job_screen_opens_jobs_through_the_dashboard(screen):
    src = _read(f"components/screens/{screen}.jsx")
    assert "onOpenJob" in src, screen
    # בלי מצב "פתוח" מקומי ובלי גיליון משלו
    for local in ("openKey", "setOpenKey", "sheetOpen", "setSheetOpen"):
        assert local not in src, f"{screen}: {local}"
    assert not re.search(r"<Dialog[^>]*variant=\"sheet\"", src), screen


def test_dashboard_has_one_open_job_state_for_all_screens():
    src = _read("components/JobDashboard.jsx")
    assert "openInReview" not in src  # הבאג: פתיחה דרך הבחירה של מסך "לבדיקה"
    assert "reviewSelection" not in src
    assert "useNavigation(" in src
    assert "<JobPage" in src
    for screen in JOB_SCREENS:
        m = re.search(rf"<{screen}\b(.*?)/>", src, re.S)
        assert m, screen
        assert "onOpenJob={openJob}" in m.group(1), screen


def test_open_job_hook_syncs_with_the_hash_and_back_button():
    # T30: הניווט (מסך + משרה) עבר ל-useNavigation / navRoute
    src = _read("hooks/useNavigation.js")
    assert "createNavRouter(" in src
    assert "popstate" in src and "hashchange" in src


def test_job_page_has_a_back_button_on_mobile():
    src = _read("components/job/JobPage.jsx")
    assert "חזרה" in src
    assert "jobContext(" in src


def test_intake_run_rows_open_any_job():
    """בקליטה: כל שורה בריצה נפתחת (גם בעיבוד), וגם משרה שנכשלה."""
    src = _read("components/run/RunRow.jsx")
    assert "done && onOpen" not in src


# --- T27: פיד נקי ---


def test_dashboard_lists_use_the_feed_rule():
    src = _read("components/JobDashboard.jsx")
    assert "isInFeed" in src
    # הכלל הישן, שכפול ב-2 מקומות: pending + COMPLETED בלי user_action
    assert not re.search(r"application_status === 'pending' \|\| !j\.application_status\) && j\.status === 'COMPLETED'", src)


def test_run_rows_mark_handled_jobs():
    assert "feedExclusion(" in _read("components/run/RunRow.jsx")
    assert "feedRunCounts(" in _read("components/run/RunMini.jsx")
    assert "feedRunCounts(" in _read("components/screens/OverviewScreen.jsx")


def test_archive_explains_stale_jobs():
    src = _read("components/screens/ArchiveScreen.jsx")
    assert "STALE_REASON" in src
    assert "'stale'" in src
