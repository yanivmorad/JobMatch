"""
F16 (T12a): ה-interceptors ב-dashboard/src/services/taskService.js כתבו ל-console כל בקשה ותשובה,
כולל גוף הבקשה (קורות חיים, הודעות גולמיות) וגוף התשובה, גם ב-build ייצור.
אחרי התיקון: הלוגים המפורטים רק כש-import.meta.env.DEV, ובייצור נשארת רק שורת שגיאה
עם method, url ו-status, בלי גוף.

הבדיקה בונה את הדשבורד (vite build, כמה שניות) לתיקייה זמנית, בלי לגעת ב-dashboard/dist,
וסורקת את ה-JS שנבנה. מדולגת אם אין Node או שלא הותקנו התלויות (cd dashboard && npm ci).
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

DASHBOARD = Path(__file__).resolve().parent.parent / "dashboard"
TASK_SERVICE = DASHBOARD / "src" / "services" / "taskService.js"

# הלוגים המפורטים (בקשה, תשובה וגוף השגיאה) שאסור שיגיעו לייצור. התוויות נבדקות כמחרוזת
# שלמה במרכאות, כדי לא להיתפס על שמות כמו URLSearchParams: בתוך axios.
DEV_ONLY_MARKERS = (
    re.compile(r"console\.groupCollapsed"),
    re.compile(r"Request: \$\{"),
    re.compile(r"Response: \$\{"),
    re.compile(r"[`'\"](Payload|Params|Status|Data|Message|Response):[`'\"]"),
)


@pytest.fixture(scope="module")
def prod_bundle(tmp_path_factory) -> str:
    if shutil.which("npx") is None:
        pytest.skip("Node.js / npx not installed")
    if not (DASHBOARD / "node_modules" / "vite").exists():
        pytest.skip("dashboard deps not installed (cd dashboard && npm ci)")
    out = tmp_path_factory.mktemp("dashboard_dist")
    proc = subprocess.run(
        f'npx vite build --outDir "{out}" --emptyOutDir --logLevel error',
        cwd=DASHBOARD,
        shell=True,  # npx הוא npx.cmd ב-Windows
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    js_files = sorted((out / "assets").glob("*.js"))
    assert js_files, "vite build did not produce any JS"
    return "\n".join(p.read_text(encoding="utf-8") for p in js_files)


def test_production_bundle_has_no_request_or_response_logging(prod_bundle):
    found = [m.group(0) for p in DEV_ONLY_MARKERS for m in p.finditer(prod_bundle)]
    assert not found, f"detailed API logging leaked into the production build: {found}"


def test_production_bundle_still_reports_failed_requests(prod_bundle):
    # שגיאה אמיתית עדיין מדווחת בייצור, בשורה אחת: method, url, status
    assert "API error:" in prod_bundle


def test_detailed_logging_is_kept_for_dev():
    # ההתנהגות ב-DEV לא משתנה: הלוגים המפורטים עדיין בקוד, מאחורי import.meta.env.DEV
    src = TASK_SERVICE.read_text(encoding="utf-8")
    assert "import.meta.env.DEV" in src
    for marker in ("console.groupCollapsed", "Payload:", "Params:", "Data:"):
        assert marker in src, marker
