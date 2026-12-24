"""
T11 / F15: scripts/test_analysis.py קורא את קורות החיים וההקשר מאותו מקור שה-AI worker משתמש בו
(profile_service, טבלת profile ב-DB), ולא מקבצי data/. בלי קורות חיים בפרופיל: יציאה בלי קריאה ל-Gemini.
הסקריפט עצמו לא רץ כאן מול שירות אמיתי: ה-engine וה-rate limiter מוחלפים ב-fake.
"""
import importlib.util
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "test_analysis.py")


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("analysis_script_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeAnalyzer:
    instances = []

    def __init__(self):
        self.model_name = "fake-model"
        self.calls = []
        _FakeAnalyzer.instances.append(self)

    def analyze(self, resume, context, job):
        self.calls.append((resume, context, job["url"]))
        return {"suitability_score": 70, "recommendation": "Apply", "job_title": "Dev",
                "company": "Acme", "showstoppers": []}


class _FakeLimiter:
    def __init__(self, model):
        pass

    async def wait_until_allowed(self):
        pass

    async def record_request(self):
        pass

    def on_success(self):
        pass


@pytest.fixture
def fake_run(script, tmp_path, monkeypatch):
    """main() על דוח סורק קטן, עם engine ו-limiter מזויפים ובלי כתיבה ל-logs/."""
    report = tmp_path / "scraper_report.json"
    report.write_text(json.dumps({"results": [
        {"ok": True, "url": "https://jobs.example/1", "site": "example", "text": "Backend role. Python."},
    ]}), encoding="utf-8")
    _FakeAnalyzer.instances = []
    monkeypatch.setattr(script, "JobAnalyzer", _FakeAnalyzer)
    monkeypatch.setattr(script, "AIRateLimiter", _FakeLimiter)
    written = {}
    monkeypatch.setattr(script, "write_report", lambda results, runs, model: written.update(results=results) or "x")
    monkeypatch.setattr(sys, "argv", ["test_analysis.py", "--report", str(report), "--runs", "1"])
    return written


def _fake_profile(monkeypatch, script, values):
    seen = []

    async def get_profile(key):
        seen.append(key)
        return values[key]

    # raising=True: לפני התיקון לסקריפט אין get_profile, והבדיקה נכשלת כאן
    monkeypatch.setattr(script, "get_profile", get_profile)
    return seen


async def test_profile_is_read_through_profile_service(script, fake_run, monkeypatch):
    seen = _fake_profile(monkeypatch, script, {"resume": "קו״ח מה-DB", "context": "הקשר מה-DB"})

    await script.main()

    assert set(seen) == {"resume", "context"}
    calls = [c for a in _FakeAnalyzer.instances for c in a.calls]
    assert calls == [("קו״ח מה-DB", "הקשר מה-DB", "https://jobs.example/1")]
    assert fake_run["results"][0]["runs"][0]["suitability_score"] == 70


async def test_no_resume_in_profile_exits_without_calling_the_engine(script, fake_run, monkeypatch):
    _fake_profile(monkeypatch, script, {"resume": "", "context": "הקשר"})

    with pytest.raises(SystemExit) as exc:
        await script.main()

    assert "resume" in str(exc.value.code).lower()
    assert _FakeAnalyzer.instances == []  # ה-engine לא נוצר, ובטח שלא נקרא
    assert "results" not in fake_run


def test_script_does_not_read_profile_files_from_data(script):
    assert not hasattr(script, "RESUME_PATH") and not hasattr(script, "read_text_file")


@pytest.mark.db
async def test_profile_comes_from_the_db_table(db, script, fake_run, monkeypatch, tmp_path):
    """מקצה לקצה מול DB הבדיקות: מה ששמור בטבלת profile הוא מה שנשלח ל-engine (ולא data/)."""
    from services import profile_service

    monkeypatch.setattr(profile_service, "RESUME_PATH", str(tmp_path / "missing-resume.txt"))
    monkeypatch.setattr(profile_service, "CONTEXT_PATH", str(tmp_path / "missing-context.txt"))
    await profile_service.set_profile("resume", "קו״ח שנשמרו בלשונית הפרופיל")
    await profile_service.set_profile("context", "הקשר שנשמר בלשונית הפרופיל")

    await script.main()

    calls = [c for a in _FakeAnalyzer.instances for c in a.calls]
    assert calls == [("קו״ח שנשמרו בלשונית הפרופיל", "הקשר שנשמר בלשונית הפרופיל", "https://jobs.example/1")]


# --- compare_scoring.py (T49): מונה הקריאות הקשיח ---


def test_compare_scoring_stops_at_the_call_limit_across_runs(tmp_path):
    spec = importlib.util.spec_from_file_location("compare_scoring_under_test", os.path.join(ROOT, "scripts", "compare_scoring.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path, sent = str(tmp_path / "calls.json"), []

    def failing_post(*args, **kwargs):
        sent.append(1)
        raise module.requests.ConnectionError("down")

    def counter():  # כל הרצה של הסקריפט יוצרת מונה חדש על אותו קובץ
        return module.CountedPost(path, limit=3, post=failing_post, sleep=lambda s: None)

    for _ in range(3):
        with pytest.raises(module.requests.ConnectionError):  # גם בקשה שנכשלה נספרת
            counter()("url")
    with pytest.raises(module.CallLimitReached):
        counter()("url")
    assert len(sent) == 3 and counter().used() == 3
