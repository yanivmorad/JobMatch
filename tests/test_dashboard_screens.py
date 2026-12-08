"""
T31b: שיפורי מסכים מסקר העיצוב בטלפון: ארכיון, הגשות, כשלונות בקליטה, שגיאת חיבור.

- ארכיון: לכל שורה סיבת סגירה וזמן, וכפתור שחזור עם aria-label ומטרת לחיצה 44px.
- הגשות: שלב ריק לא תופס מקום במובייל.
- קליטה: כשלונות מקופלים עם מונה.
- שגיאת חיבור: בלי `python src/server.py` למשתמש בענן (רק ב-import.meta.env.DEV).
- משרה שנכשלה: הטופס לא מוסתר מתחת לפס התחתון.
הלוגיקה ב-dashboard/src/utils/screenView.js (Node: tests/js/screen_view.test.mjs).
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "dashboard" / "src"
JS_TEST = Path(__file__).resolve().parent / "js" / "screen_view.test.mjs"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def _read(rel: str) -> str:
    return (SRC / rel).read_text(encoding="utf-8")


@needs_node
def test_screen_view_logic_in_node():
    res = subprocess.run(["node", "--test", str(JS_TEST)], capture_output=True, text=True, encoding="utf-8")
    assert res.returncode == 0, res.stdout + res.stderr


def test_archive_row_shows_close_reason_and_accessible_restore():
    src = _read("components/screens/ArchiveScreen.jsx")
    assert "closeReason(" in src and "sortByClosed(" in src
    restore = re.search(r"onRestore\(j, 'none'\).{0,400}", src, re.S)
    assert restore and "aria-label" in restore.group(0)
    assert "החזרה לבדיקה" in src
    assert "min-w-11" in src and "touch:h-11" in src


def test_applications_empty_stage_does_not_take_room_on_mobile():
    src = _read("components/screens/ApplicationsScreen.jsx")
    box = re.search(r"c\.items\.length === 0 &&.{0,300}", src, re.S)
    assert box and "max-md:hidden" in box.group(0)


def test_intake_failures_are_collapsed_with_counter():
    src = _read("components/screens/IntakeScreen.jsx")
    assert "failedToggleLabel(" in src and "aria-expanded" in src
    assert "failedOpen" in src


def test_connection_error_has_no_dev_command_in_production():
    dash = _read("components/JobDashboard.jsx")
    assert "connectionErrorHint(" in dash
    assert "import.meta.env.DEV" in dash
    for path in SRC.rglob("*.jsx"):
        text = path.read_text(encoding="utf-8")
        assert "python src/server.py" not in text, f"{path.name}: the dev command must not be user-facing text"
    assert "השרת פועל" not in _read("components/screens/IntakeScreen.jsx")


def test_failed_job_form_clears_bottom_bar():
    src = _read("components/job/JobDetail.jsx")
    m = re.search(r"const FailedState = .*?return \(\s*<div className=\"([^\"]*)\"", src, re.S)
    assert m and "pb-[" in m.group(1) and "--sticky-bottom" in m.group(1)
