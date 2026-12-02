"""
T22: הדשבורד מול 404 על משרה שכבר לא קיימת.

השרת (T4) מחזיר 404 כשהמשרה לא קיימת ב-DELETE /api/jobs, /jobs/action, /jobs/application-status,
/jobs/manual-update, /jobs/{id}/manual-content ו-/jobs/retry. לפני התיקון הדשבורד:
- מחיקה: "המחיקה נכשלה", והכרטיס של משרה שלא קיימת נשאר.
- סריקה מחדש (delete ואז add): ה-404 במחיקה עצר את ההוספה.
- עדכון פעולה / סטטוס: "בדוק שהשרת פועל" - הודעה מטעה.
- ניסיון חוזר: הודעת כישלון בלי רענון (ובמסך הקליטה רק console.error).

הלוגיקה ב-dashboard/src/utils/apiErrors.js ונבדקת ב-Node (tests/js/api_errors.test.mjs).
כאן: הרצת הבדיקות האלה, ובדיקות מבניות שהמסכים באמת משתמשים בה (הבאג היה בחיווט).
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_SRC = ROOT / "dashboard" / "src"
JS_TESTS = Path(__file__).resolve().parent / "js" / "api_errors.test.mjs"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def _read(rel: str) -> str:
    return (DASHBOARD_SRC / rel).read_text(encoding="utf-8")


def _function_body(src: str, name: str) -> str:
    """גוף הפונקציה `const name = ...` עד ההגדרה הבאה ברמה של const (מספיק לבדיקה מבנית)."""
    m = re.search(rf"const {name} = .*?(?=\n  const |\n  return \{{|\Z)", src, re.S)
    assert m, f"{name} not found"
    return m.group(0)


@needs_node
def test_api_errors_logic_in_node():
    proc = subprocess.run(
        ["node", "--test", str(JS_TESTS)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert re.search(r"# fail 0", proc.stdout), proc.stdout
    passed = int(re.search(r"# pass (\d+)", proc.stdout).group(1))
    assert passed >= 8, proc.stdout


def test_dashboard_delete_treats_404_as_success():
    body = _function_body(_read("components/JobDashboard.jsx"), "handleDeleteJob")
    assert "deleteAllowingNotFound(" in body
    assert "taskService.deleteJob(" in body


def test_dashboard_actions_show_job_gone_message_on_404():
    src = _read("components/JobDashboard.jsx")
    for name in ("handleCardAction", "handleUpdateApplicationStatus", "handleRetryJob"):
        body = _function_body(src, name)
        assert "actionErrorMessage(" in body, name
        assert "fetchJobs()" in body.split("catch", 1)[1], f"{name}: no refresh after an error"


def test_intake_hook_delete_and_rescan_tolerate_404():
    src = _read("hooks/useJobActions.js")
    rescan = _function_body(src, "handleRescan")
    assert "deleteAllowingNotFound(" in rescan
    # ההוספה אחרי המחיקה, לא בתוך ה-catch שלה
    assert rescan.index("deleteAllowingNotFound(") < rescan.index("taskService.addJobUrls(")
    cancel = _function_body(src, "handleCancel")
    assert "deleteAllowingNotFound(" in cancel


def test_intake_hook_retry_refreshes_and_explains_on_404():
    src = _read("hooks/useJobActions.js")
    body = _function_body(src, "handleRetry")
    after_catch = body.split("catch", 1)[1]
    assert "isNotFound(" in after_catch
    assert "onJobAdded()" in after_catch
    assert "JOB_GONE_MESSAGE" in after_catch
