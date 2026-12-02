"""
T13 (F14): /results לא מחזיר יותר את התיאור המלא, את analysis_result ואת הטקסטים הארוכים של ה-AI
(formatted_message, job_summary_hebrew). מסך הפרטים בדשבורד טוען אותם ב-GET /api/jobs/{id} כשפותחים
משרה: מצב טעינה קצר, ו-404 (isNotFound, T22) = "המשרה כבר לא קיימת".

הלוגיקה ב-dashboard/src/utils/jobDetails.js ונבדקת ב-Node (tests/js/job_details.test.mjs).
כאן: הרצת הבדיקות האלה, ובדיקות מבניות על החיווט (הקומפוננטה, ה-hook ו-taskService).
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_SRC = ROOT / "dashboard" / "src"
JS_TESTS = Path(__file__).resolve().parent / "js" / "job_details.test.mjs"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")

# השדות ש-/results כבר לא מחזיר (get_all_jobs). רק מסך הפרטים משתמש בהם.
OMITTED_FIELDS = ("full_description", "formatted_message", "job_summary_hebrew", "analysis_result")


def _read(rel: str) -> str:
    return (DASHBOARD_SRC / rel).read_text(encoding="utf-8")


@needs_node
def test_job_details_logic_in_node():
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


def test_task_service_gets_one_job_by_id():
    src = _read("services/taskService.js")
    m = re.search(r"getJob: async \((\w+)\) => \{(.*?)\n  \}", src, re.S)
    assert m, "taskService.getJob(id) not found"
    assert re.search(r"apiClient\.get\(`/jobs/\$\{" + m.group(1) + r"\}`\)", m.group(2)), m.group(2)


def test_details_hook_loads_by_id_with_the_shared_logic():
    src = _read("hooks/useJobDetails.js")
    assert "loadJobDetails(taskService," in src
    assert "detailsKey(" in src


def test_job_detail_screen_loads_details_and_handles_gone():
    src = _read("components/job/JobDetail.jsx")
    assert "useJobDetails(job)" in src
    assert "mergeJobDetails(" in src
    # מצב טעינה, משרה שנמחקה (404) ושגיאה עם ניסיון חוזר
    for state in ("'loading'", "'gone'", "'error'"):
        assert state in src, state


def test_only_the_detail_screen_reads_the_omitted_fields():
    """
    באג אפשרי אחרי T13: קומפוננטה שקוראת שדה שהוסר מ-/results מקבלת undefined בשקט.
    מותר רק במסך הפרטים (שמקבל אותם מ-useJobDetails) וב-utils/jobDetails.js.
    """
    allowed = {"components/job/JobDetail.jsx", "utils/jobDetails.js"}
    offenders = []
    for path in DASHBOARD_SRC.rglob("*.js*"):
        rel = path.relative_to(DASHBOARD_SRC).as_posix()
        if rel in allowed:
            continue
        # בלי הערות: מותר לתעד את השדות (למשל ב-taskService.js), רק לא לקרוא אותם
        text = re.sub(r"//[^\n]*|/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        offenders += [f"{rel}: {f}" for f in OMITTED_FIELDS if f in text]
    assert not offenders, offenders
