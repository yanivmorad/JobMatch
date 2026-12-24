"""
באג (T53): באנר ההשהיה של ה-AI אמר תמיד "המכסה היומית נוצלה", גם כשההמתנה היא בגלל עומס (503)
או 429 רגעי. הנוסח נבחר לפי ai.reason ב-dashboard/src/utils/aiPause.js.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS_TESTS = ROOT / "tests" / "js" / "ai_pause.test.mjs"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_pause_text_by_reason():
    proc = subprocess.run(
        ["node", "--test", str(JS_TESTS)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_daily_quota_reasons_match_server():
    limiter = (ROOT / "src" / "workers" / "rate_limiter.py").read_text(encoding="utf-8")
    assert '"Gemini daily quota exhausted"' in limiter
    assert 'f"GEMINI_RPD={self.rpd} reached"' in limiter


def test_dashboard_passes_reason_to_banner():
    src = (ROOT / "dashboard" / "src" / "components" / "JobDashboard.jsx").read_text(encoding="utf-8")
    assert "snapshot.ai?.reason" in src
    assert "aiPauseText(" in src
