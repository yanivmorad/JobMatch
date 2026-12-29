"""
T59: מסך "הגשות" הוא הזיכרון הקבוע של כל מה שהוגש.

הבאג: רשימת ההגשות סיננה is_archived, ודחייה ו"ללא מענה" עוברות לארכיון אוטומטית, ולכן נעלמו ממנה.
הארכיון אמר שהניקוי מוחק גם אותן (לא נכון מאז T58), והציע "החזרה לבדיקה", שמוחקת את זמן ההגשה.
"סריקה מחדש" של קישור כפול היא מחיקה ואז הוספה, ולכן מחקה הגשה עם כל ההיסטוריה שלה.

הלוגיקה ב-dashboard/src/utils/{applications,applicationStats}.js ונבדקת ב-Node. כאן: הרצה שלה,
התאמה לשרת, ובדיקות מבניות שהמסכים באמת משתמשים בה.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from db.postgres import APPLIED_STATUSES

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_SRC = ROOT / "dashboard" / "src"
JS_DIR = Path(__file__).resolve().parent / "js"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def _read(rel: str) -> str:
    return (DASHBOARD_SRC / rel).read_text(encoding="utf-8")


@needs_node
@pytest.mark.parametrize("test_file, min_passed", [("applications.test.mjs", 19), ("application_stats.test.mjs", 8)])
def test_logic_in_node(test_file, min_passed):
    proc = subprocess.run(
        ["node", "--test", str(JS_DIR / test_file)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert int(re.search(r"# pass (\d+)", proc.stdout).group(1)) >= min_passed, proc.stdout


# --- התאמה לשרת ---


def test_application_statuses_match_the_server():
    """הסטטוסים שהשרת לא מוחק בניקוי הארכיון (APPLIED_STATUSES) הם אלה שהדשבורד מציג כהגשות."""
    src = _read("constants/statusConfig.js")
    body = re.search(r"APPLICATION_STATUSES = \[([^\]]*)\]", src).group(1)
    assert "...PIPELINE_STAGES" in body
    stages = re.findall(r"^  (\w+): \{[^}]*stage: \d", src, re.M)
    assert sorted(stages + re.findall(r"'(\w+)'", body)) == sorted(APPLIED_STATUSES)


def test_every_source_the_server_writes_has_a_hebrew_label():
    labels = re.search(r"SOURCE_LABELS = \{(.*?)\};", _read("utils/applicationStats.js"), re.S).group(1)
    known = set(re.findall(r"^\s*(\w+):", labels, re.M))
    routes = (ROOT / "src" / "routes" / "jobs_routes.py").read_text(encoding="utf-8")
    written = set(re.findall(r"source=\"(\w+)\"", routes)) | {"agent", "whatsapp", "telegram", "unknown"}
    assert written <= known, written - known


# --- המסכים משתמשים בכלל אחד ---


def test_dashboard_has_one_definition_of_an_application():
    dash = _read("components/JobDashboard.jsx")
    for name in ("isApplication", "isOnBoard", "isInArchive"):
        assert name in dash, name
    # הכלל הישן, שהעלים דחיות: !is_archived ורשימת סטטוסים מקומית
    assert "['pending', 'not_relevant']" not in dash
    for rel in ("utils/jobRoute.js", "components/job/ApplicationStatus.jsx"):
        assert "isApplication(" in _read(rel), rel


def test_applications_screen_shows_everything_with_outcome_filters_and_summary():
    src = _read("components/screens/ApplicationsScreen.jsx")
    assert "matchesOutcome(" in src and "OUTCOMES" in src
    assert "<ApplicationsSummary" in src
    summary = _read("components/screens/ApplicationsSummary.jsx")
    assert "aria-expanded" in summary and "SMALL_SAMPLE_TEXT" in summary


def test_an_application_is_not_offered_a_return_to_review():
    """'החזרה לבדיקה' שולחת pending, והשרת מאפס applied_at: להגשות היא לא מוצעת."""
    menu = _read("components/job/ApplicationStatus.jsx")
    close_menu = menu[menu.index("export const CloseMenu"):menu.index("const ApplicationStepper")]
    assert re.search(r"\{!submitted && \(\s*<MenuItem[^>]*icon=\{Inbox\}", close_menu)
    assert "'none'" not in _read("components/screens/ApplicationsScreen.jsx")


def test_archive_text_says_applications_are_kept():
    src = _read("components/screens/ArchiveScreen.jsx")
    assert 'כולל "ללא מענה" ו"דחייה"' not in src
    assert "ההגשות" in src and "נשמרות" in src
    assert "'ghosted'" not in src and "'rejected'" not in src


def test_job_page_shows_the_application_timeline():
    assert "<ApplicationTimeline" in _read("components/job/JobDetail.jsx")
    timeline = _read("components/job/ApplicationTimeline.jsx")
    assert "timelineItems(" in timeline and "תאריך משוער" in timeline
    assert "return null" in timeline


def test_overview_links_stale_applications_only_when_there_are_any():
    src = _read("components/screens/OverviewScreen.jsx")
    assert re.search(r"stale > 0 && \(?.{0,400}onNavigate\('applied'\)", src, re.S)


# --- "סריקה מחדש" לא מוחקת הגשה ---


def test_rescan_goes_through_the_plan_in_both_places():
    intake = _read("components/screens/IntakeScreen.jsx")
    assert "rescanPlan(jobs" in intake
    assert "onRescan={handleRescan}" not in intake  # לא עוקפים את הבדיקה
    assert re.search(r"plan\.kind === 'unknown'.{0,400}confirm\(", intake, re.S)
    row = _read("components/run/RunRow.jsx")
    assert "כבר הגשת" in row
    assert row.count("<AppliedActions") == 2  # כפילות מהשליחה, ומשרה שנכשלה כ-DUPLICATE
