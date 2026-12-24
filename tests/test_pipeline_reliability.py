"""
שלב 5: אמינות הצינור מול DB אמיתי - משרה לא מטופלת פעמיים, ניסיונות חוזרים מוגבלים,
קריסה באמצע נספרת, 429 מחזיר לתור בלי כישלון, ו-worker שורד שגיאת DB.
"""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from db.jobs_repository import (
    add_new_job,
    fail_or_retry,
    fetch_next_job,
    get_job_by_url,
    queue_snapshot,
    requeue_in_progress,
    reset_stuck_jobs,
    retry_job,
)
from db.postgres import get_pool
from engine import RateLimitError, TransientAIError
from workers import worker_manager
from workers.rate_limiter import AIRateLimiter, ModelPool

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def _no_pending_second_checks():
    """ה-id של המשרות מתחיל מ-1 בכל בדיקה, והניתוחים שמחכים לבדיקה שנייה נשמרים בזיכרון."""
    getattr(worker_manager, "_awaiting_second_check", {}).clear()

VALID = {
    "company": "Acme", "job_title": "Analyst", "suitability_score": 65, "acceptance_probability": 60,
    "job_summary_hebrew": "x", "showstoppers": [], "gap_analysis": [], "recommendation": "להגיש",
    "formatted_message": "x", "url": None,
}


async def _set(url, **fields):
    pool = await get_pool()
    sets = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(fields))
    await pool.execute(f"UPDATE jobs SET {sets} WHERE url = $1", url, *fields.values())


async def test_no_job_is_taken_twice_under_concurrency(db):
    """30 משרות, 10 'workers' במקביל: כל משרה נלקחת בדיוק פעם אחת (FOR UPDATE SKIP LOCKED)."""
    for i in range(30):
        await add_new_job(f"https://jobs.example/{i}")

    async def worker():
        taken = []
        while job := await fetch_next_job("PENDING_RESOLVE", "RESOLVING"):
            taken.append(job["id"])
        return taken

    results = await asyncio.gather(*(worker() for _ in range(10)))
    ids = [i for r in results for i in r]
    assert len(ids) == 30 and len(set(ids)) == 30


async def test_transient_failure_is_retried_with_backoff_then_fails(db):
    url = "https://jobs.example/flaky"
    await add_new_job(url)
    job = await get_job_by_url(url)

    assert (await fail_or_retry(job["id"], "PENDING_RESOLVE", "FAILED_RESOLVE", "boom", max_attempts=3))[0] == "PENDING_RESOLVE"
    row = await get_job_by_url(url)
    assert row["retry_count"] == 1 and "ניסיון 1/3" in row["error_log"]
    assert row["not_before"] > datetime.now(timezone.utc)  # backoff
    assert await fetch_next_job("PENDING_RESOLVE", "RESOLVING") is None  # לא נלקחת לפני הזמן

    assert (await fail_or_retry(job["id"], "PENDING_RESOLVE", "FAILED_RESOLVE", "boom", max_attempts=3))[0] == "PENDING_RESOLVE"
    assert (await fail_or_retry(job["id"], "PENDING_RESOLVE", "FAILED_RESOLVE", "boom", max_attempts=3)) == ("FAILED_RESOLVE", None)
    row = await get_job_by_url(url)
    assert row["retry_count"] == 3 and row["error_log"] == "boom" and row["not_before"] is None


async def test_manual_retry_resets_the_attempt_counter(db):
    url = "https://jobs.example/failed"
    await add_new_job(url)
    await _set(url, status="FAILED_SCRAPE", retry_count=3)
    assert await retry_job(url) == "WAITING_FOR_SCRAPE"
    row = await get_job_by_url(url)
    assert row["retry_count"] == 0 and row["not_before"] is None


async def test_restart_mid_work_requeues_and_counts_the_crash(db):
    """reset_stuck_jobs אחרי הפעלה מחדש: חוזרות לתור; משרה שהפילה את השרת 3 פעמים - נכשלת."""
    for name, status, count in (("a", "RESOLVING", 0), ("b", "SCRAPING", 1), ("c", "ANALYZING", 2)):
        await add_new_job(f"https://jobs.example/{name}")
        await _set(f"https://jobs.example/{name}", status=status, retry_count=count)

    counts = await reset_stuck_jobs(max_attempts=3)

    assert (await get_job_by_url("https://jobs.example/a"))["status"] == "PENDING_RESOLVE"
    assert (await get_job_by_url("https://jobs.example/b"))["status"] == "WAITING_FOR_SCRAPE"
    crashed = await get_job_by_url("https://jobs.example/c")
    assert crashed["status"] == "FAILED_ANALYSIS" and "השרת הופעל מחדש" in crashed["error_log"]
    assert counts == {"PENDING_RESOLVE": 1, "WAITING_FOR_SCRAPE": 1, "FAILED_ANALYSIS": 1}


async def test_graceful_shutdown_requeues_without_counting(db):
    await add_new_job("https://jobs.example/s")
    await _set("https://jobs.example/s", status="SCRAPING")
    assert await requeue_in_progress() == 1
    row = await get_job_by_url("https://jobs.example/s")
    assert row["status"] == "WAITING_FOR_SCRAPE" and row["retry_count"] == 0


# --- ai worker ---


class _Analyzer:
    model_name = "gemini-test"

    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = 0

    def analyze(self, resume, context, job):
        self.calls += 1
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return {**self.outcome, "url": job["url"]}


def _limiter():
    return AIRateLimiter("gemini-test", rpm=0, rpd=0)


def _pool(analyzer, limiter=None):
    return ModelPool([(analyzer, limiter or _limiter())])


async def _ai_job(url="https://jobs.example/ai"):
    from services.profile_service import set_profile

    await set_profile("resume", "Full Stack Developer: React, Python, SQL")
    await add_new_job(url, manual_text="Requirements: SQL. Experience: 2 years.")
    return url


async def test_429_puts_the_job_back_without_failing_it(db):
    url = await _ai_job()
    limiter = _limiter()
    err = RateLimitError("429", retry_after=30, quota_ids=["GenerateRequestsPerMinutePerProjectPerModel-FreeTier"])

    assert await worker_manager.analyze_next(_pool(_Analyzer(err), limiter)) is True

    row = await get_job_by_url(url)
    assert row["status"] == "WAITING_FOR_AI"  # לא FAILED_ANALYSIS
    assert row["retry_count"] == 0  # 429 לא נספר כניסיון
    assert limiter.paused_until is not None


async def test_transient_ai_error_is_retried_then_success_clears_the_note(db):
    url = await _ai_job()
    await worker_manager.analyze_next(_pool(_Analyzer(TransientAIError("Gemini HTTP 503"))))
    row = await get_job_by_url(url)
    assert row["status"] == "WAITING_FOR_AI" and row["retry_count"] == 1
    assert "מנסה שוב" in row["error_log"]

    await _set(url, not_before=None)  # בלי לחכות ל-backoff
    await worker_manager.analyze_next(_pool(_Analyzer(VALID)))
    row = await get_job_by_url(url)
    assert row["status"] == "COMPLETED" and row["error_log"] is None


async def test_other_notes_survive_a_successful_analysis(db):
    url = await _ai_job()
    await _set(url, error_log="HireMeTech: הטוקן פג (נותח לפי הדף הציבורי, בלי שם החברה)")
    await worker_manager.analyze_next(_pool(_Analyzer(VALID)))
    assert "הטוקן פג" in (await get_job_by_url(url))["error_log"]


async def test_ai_requests_are_counted_per_pacific_day(db):
    await _ai_job()
    from db.jobs_repository import get_api_usage, increment_api_usage

    limiter = AIRateLimiter("gemini-test", rpm=0, rpd=0, get_usage=get_api_usage, add_usage=increment_api_usage)
    await worker_manager.analyze_next(_pool(_Analyzer(VALID), limiter))
    assert limiter.status()["requests_today"] == 1
    assert await get_api_usage(limiter._day, "gemini-test") == 1


async def test_loop_survives_a_db_error(monkeypatch):
    calls = []

    async def step():
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionError("db down")
        raise asyncio.CancelledError

    async def no_sleep(_):
        pass

    monkeypatch.setattr(worker_manager.asyncio, "sleep", no_sleep)
    with pytest.raises(asyncio.CancelledError):
        await worker_manager._run_loop("test_worker", "NEW", step)
    assert len(calls) == 2  # המשיך אחרי השגיאה
    assert "db down" in worker_manager._state["test_worker"]["last_error"]


async def test_queue_snapshot_version_changes_on_updates(db):
    url = await _ai_job()
    first = await queue_snapshot()
    assert first["counts"] == {"WAITING_FOR_AI": 1}
    await asyncio.sleep(0.01)
    await _set(url, status="COMPLETED")
    second = await queue_snapshot()
    assert second["counts"] == {"COMPLETED": 1}
    assert second["version"] != first["version"]


async def test_missing_resume_fails_with_a_clear_message_without_calling_the_ai(db, monkeypatch):
    from services import profile_service

    monkeypatch.setattr(profile_service, "_initial_content", lambda key: None)  # אין קובץ / env
    url = "https://jobs.example/no-cv"
    await add_new_job(url, manual_text="Requirements: SQL. Experience: 2 years.")
    analyzer = _Analyzer(VALID)
    await worker_manager.analyze_next(_pool(analyzer))
    row = await get_job_by_url(url)
    assert analyzer.calls == 0
    assert "אין קורות חיים" in row["error_log"]


async def test_removed_model_is_disabled_and_the_next_model_takes_the_job(db):
    from engine import ModelUnavailableError

    url = await _ai_job()
    gone = _Analyzer(ModelUnavailableError("gemini-old: HTTP 404"))
    gone.model_name = "gemini-old"
    good = _Analyzer(VALID)
    pool = ModelPool([(gone, AIRateLimiter("gemini-old", rpm=0, rpd=0)), (good, _limiter())])

    await worker_manager.analyze_next(pool)  # המודל הראשון מחזיר 404
    row = await get_job_by_url(url)
    assert row["status"] == "WAITING_FOR_AI" and row["retry_count"] == 0  # לא נספר ככישלון
    assert pool.members[0][1].available_at() is not None  # המודל מושבת

    await worker_manager.analyze_next(pool)  # עובר למודל הבא
    assert (await get_job_by_url(url))["status"] == "COMPLETED"
    assert gone.calls == 1 and good.calls == 1


def test_ai_availability_reports_what_the_queue_waits_for(monkeypatch):
    a, b = _limiter(), _limiter()
    monkeypatch.setattr(worker_manager, "ai_pool", ModelPool([(_Analyzer(VALID), a), (_Analyzer(VALID), b)]))
    assert worker_manager.ai_availability()["paused_until"] is None

    a.on_overloaded()  # b פנוי, אבל התור מחכה למודל הראשי
    status = worker_manager.ai_availability()
    assert status["paused_until"] == a.paused_until.isoformat()
    assert "503" in status["reason"]

    a.on_success()
    a.paused_until = None
    b.on_overloaded()  # מודל גיבוי בהפסקה לא עוצר כלום
    assert worker_manager.ai_availability() == {"paused_until": None, "reason": None}


async def test_retry_wakes_the_worker_when_the_backoff_ends(db, monkeypatch):
    """ניסיון חוזר מתוזמן מעיר את ה-worker בזמן - בלי לחכות לבדיקה התקופתית (שעה)."""
    scheduled = []
    monkeypatch.setattr(worker_manager, "notify_at", lambda status, when: scheduled.append((status, when)))
    url = await _ai_job()
    await worker_manager.analyze_next(_pool(_Analyzer(TransientAIError("Gemini HTTP 503"))))
    row = await get_job_by_url(url)
    assert scheduled == [("WAITING_FOR_AI", row["not_before"])]


async def test_pending_retries_are_rescheduled_after_a_restart(db):
    from db.jobs_repository import pending_retry_times

    await add_new_job("https://jobs.example/r1")
    job = await get_job_by_url("https://jobs.example/r1")
    _, due = await fail_or_retry(job["id"], "PENDING_RESOLVE", "FAILED_RESOLVE", "boom", max_attempts=3)
    assert await pending_retry_times() == {"PENDING_RESOLVE": due}


# --- סריקה: תקלה רגעית אצל Jina היא לא "אין מידע" ---


class _FailingScraper:
    def __init__(self, reasons):
        self.reasons = reasons

    def scrape(self, url, job_id=None, trace=None):
        trace.extend({"method": "jina", "reason": r} for r in self.reasons)
        return None


async def _scrape_job(url):
    await add_new_job(url)
    await _set(url, status="WAITING_FOR_SCRAPE")


async def test_jina_timeout_is_retried_not_marked_no_data(db):
    """באג (E2E): Jina ReadTimeout רגעי -> NO_DATA סופי, ואותו קישור עבר בשנייה בניסיון הבא."""
    url = "https://careers.example.com/jobs/1"
    await _scrape_job(url)
    await worker_manager.scrape_next(_FailingScraper(["jina_error: ReadTimeout"]))
    row = await get_job_by_url(url)
    assert row["status"] == "WAITING_FOR_SCRAPE" and row["retry_count"] == 1
    assert row["not_before"] is not None


async def test_a_real_answer_is_still_no_data(db):
    url = "https://careers.example.com/jobs/2"
    await _scrape_job(url)
    await worker_manager.scrape_next(_FailingScraper(["jina_error: ReadTimeout", "job_unavailable"]))
    row = await get_job_by_url(url)
    assert row["status"] == "NO_DATA" and "סגורה" in row["error_log"]


# --- T50: המודל הראשי לא זמין - המשרה מחכה לו בתור, וגיבוי רק אחרי שעה ---


class _Clock:
    def __init__(self):
        self.now = datetime.now(timezone.utc)
        self.on_sleep = None

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        if self.on_sleep:
            await self.on_sleep()
        self.now += timedelta(seconds=seconds)


def _named(name, outcome):
    analyzer = _Analyzer(outcome)
    analyzer.model_name = name
    return analyzer


def _clock_pool(clock, *analyzers):
    return ModelPool(
        [(a, AIRateLimiter(a.model_name, rpm=0, rpd=0, now=clock, sleep=clock.sleep)) for a in analyzers],
        now=clock, sleep=clock.sleep,
    )


async def _analysis(url):
    return json.loads((await get_job_by_url(url))["analysis_result"])


async def test_overloaded_model_keeps_the_job_waiting_for_it(db):
    from engine import ModelOverloadedError

    url = await _ai_job()
    clock = _Clock()
    main, backup = _named("main", ModelOverloadedError("Gemini HTTP 503")), _named("backup", VALID)
    pool = _clock_pool(clock, main, backup)

    await worker_manager.analyze_next(pool)
    row = await get_job_by_url(url)
    assert row["status"] == "WAITING_FOR_AI" and row["retry_count"] == 0  # לא נספר ככישלון

    seen = []

    async def record_status():
        seen.append((await get_job_by_url(url))["status"])

    clock.on_sleep = record_status
    main.outcome = VALID  # המודל חזר
    await worker_manager.analyze_next(pool)
    assert set(seen) == {"WAITING_FOR_AI"}  # בזמן ההמתנה המשרה לא תפוסה ב-ANALYZING
    assert backup.calls == 0 and main.calls == 2
    assert (await _analysis(url))["provisional"] is False


async def test_after_an_hour_the_backup_model_gives_a_provisional_result(db):
    from engine import ModelOverloadedError

    url = await _ai_job()
    clock = _Clock()
    start = clock.now
    main = _named("main", ModelOverloadedError("Gemini HTTP 503"))
    backup = _named("backup", {**VALID, "suitability_score": 95})
    pool = _clock_pool(clock, main, backup)

    for _ in range(30):
        if (await get_job_by_url(url))["status"] == "COMPLETED":
            break
        await worker_manager.analyze_next(pool)

    assert clock.now - start >= timedelta(hours=1)
    result = await _analysis(url)
    assert result["provisional"] is True
    assert result["ready_to_apply"] is False and result["second_check"] is None
    assert backup.calls == 1  # תוצאה זמנית לא מקבלת בדיקה שנייה
    assert (await get_job_by_url(url))["retry_count"] == 0


# --- T52: בדיקה שנייה לציון גבוה ---


def _scored(score, **extra):
    return {**VALID, "suitability_score": score, "hard_filter_hits": [], "model": "main", **extra}


class _Script(_Analyzer):
    """מחזיר תוצאה אחרת בכל קריאה (Exception = נזרק)."""

    def __init__(self, name, *outcomes):
        super().__init__(None)
        self.model_name, self.outcomes = name, list(outcomes)

    def analyze(self, resume, context, job):
        self.outcome = self.outcomes[min(self.calls, len(self.outcomes) - 1)]
        return super().analyze(resume, context, job)


async def _run_until_done(url, pool, rounds=40):
    for _ in range(rounds):
        if (await get_job_by_url(url))["status"] == "COMPLETED":
            return await _analysis(url)
        await _set(url, not_before=None)
        await worker_manager.analyze_next(pool)
    raise AssertionError((await get_job_by_url(url))["status"])


async def test_high_score_gets_a_second_check_and_the_lower_one_wins(db):
    url = await _ai_job()
    main = _Script("main", _scored(90, gap_analysis=["first"]), _scored(84, gap_analysis=["second"]))
    pool = _clock_pool(_Clock(), main)
    await worker_manager.analyze_next(pool)
    result = await _analysis(url)
    assert result["suitability_score"] == 84 and result["gap_analysis"] == ["second"]
    assert result["second_check"] == {"model": "main", "score": 84, "gap": 6}
    assert result["provisional"] is False and result["ready_to_apply"] is True


async def test_second_check_that_disagrees_blocks_ready_to_apply(db):
    url = await _ai_job()
    main = _Script("main", _scored(82), _scored(95))
    await worker_manager.analyze_next(_clock_pool(_Clock(), main))
    result = await _analysis(url)
    assert result["suitability_score"] == 82 and result["second_check"]["gap"] == 13
    assert result["ready_to_apply"] is False


@pytest.mark.parametrize("score, calls", [(69, 1), (70, 2)])
async def test_only_scores_from_70_are_checked_twice(db, score, calls):
    url = await _ai_job()
    main = _Script("main", _scored(score))
    await worker_manager.analyze_next(_clock_pool(_Clock(), main))
    assert main.calls == calls
    assert bool((await _analysis(url))["second_check"]) is (calls == 2)


async def test_second_check_is_counted_by_the_limiter(db):
    await _ai_job()
    pool = _clock_pool(_Clock(), _Script("main", _scored(90)))
    await worker_manager.analyze_next(pool)
    assert pool.members[0][1].status()["requests_today"] == 2


async def test_503_in_the_second_check_waits_and_does_not_repeat_the_first(db):
    from engine import ModelOverloadedError

    url = await _ai_job()
    main = _Script("main", _scored(90), ModelOverloadedError("503"), _scored(88))
    pool = _clock_pool(_Clock(), main)
    await worker_manager.analyze_next(pool)
    row = await get_job_by_url(url)
    assert row["status"] == "WAITING_FOR_AI" and row["retry_count"] == 0
    await worker_manager.analyze_next(pool)
    result = await _analysis(url)
    assert main.calls == 3  # הניתוח הראשון נשמר בזיכרון ולא נשלח שוב
    assert result["suitability_score"] == 88 and result["second_check"]["gap"] == 2


async def test_second_check_unavailable_for_an_hour_saves_the_first_as_provisional(db):
    from engine import ModelOverloadedError

    url = await _ai_job()
    clock = _Clock()
    start = clock.now
    main, backup = _Script("main", _scored(90), ModelOverloadedError("503")), _named("backup", _scored(99))
    result = await _run_until_done(url, _clock_pool(clock, main, backup))
    assert clock.now - start >= timedelta(hours=1)
    assert result["suitability_score"] == 90 and result["model"] == "main"
    assert result["provisional"] is True and result["ready_to_apply"] is False
    assert backup.calls == 0


async def test_broken_second_check_keeps_the_first_result_after_all_attempts(db):
    """הבדיקה השנייה נכשלת שוב ושוב (לא עומס): לא FAILED_ANALYSIS, יש כבר ניתוח תקין."""
    from engine import InvalidAIResponse

    url = await _ai_job()
    main = _Script("main", _scored(90), InvalidAIResponse("bad json"))
    result = await _run_until_done(url, _clock_pool(_Clock(), main))
    assert result["suitability_score"] == 90 and result["provisional"] is True
    assert main.calls == 1 + worker_manager.max_attempts()


async def test_an_edited_job_is_analyzed_again_from_the_start(db):
    from engine import ModelOverloadedError

    url = await _ai_job()
    main = _Script("main", _scored(90), ModelOverloadedError("503"), _scored(40))
    pool = _clock_pool(_Clock(), main)
    await worker_manager.analyze_next(pool)
    await _set(url, full_description="Different job. Requirements: COBOL.")
    await worker_manager.analyze_next(pool)
    result = await _analysis(url)
    assert result["suitability_score"] == 40 and result["second_check"] is None


async def test_a_dedicated_second_model_checks_and_the_primary_covers_for_it(db, monkeypatch):
    from engine import ModelOverloadedError

    monkeypatch.setattr(worker_manager, "SECOND_CHECK_MODEL", "strong")
    url = await _ai_job()
    main, strong = _Script("main", _scored(90)), _named("strong", _scored(85, model="strong"))
    await worker_manager.analyze_next(_clock_pool(_Clock(), main, strong))
    result = await _analysis(url)
    assert result["second_check"] == {"model": "strong", "score": 85, "gap": 5}
    assert main.calls == 1

    url = await _ai_job("https://jobs.example/ai2")
    strong.outcome = ModelOverloadedError("503")
    await worker_manager.analyze_next(_clock_pool(_Clock(), main, strong))
    assert (await _analysis(url))["second_check"]["model"] == "main"


# --- 404 של הראשי: כל תוצאה שמודל אחר השתתף בה היא provisional ---


async def test_a_backup_after_404_of_the_primary_is_never_ready_to_apply(db):
    from engine import ModelUnavailableError

    url = await _ai_job()
    clock = _Clock()
    start = clock.now
    main, backup = _Script("main", ModelUnavailableError("404")), _Script("backup", _scored(95))
    result = await _run_until_done(url, _clock_pool(clock, main, backup))
    assert clock.now == start  # הדילוג עצמו מיידי
    assert result["suitability_score"] == 95
    assert result["provisional"] is True and result["ready_to_apply"] is False
    assert backup.calls == 1


async def test_404_of_the_primary_before_the_second_check_is_provisional(db):
    from engine import ModelUnavailableError

    url = await _ai_job()
    main = _Script("main", _scored(90), ModelUnavailableError("404"))
    backup = _Script("backup", _scored(92))
    result = await _run_until_done(url, _clock_pool(_Clock(), main, backup))
    assert result["suitability_score"] == 90 and result["model"] == "main"
    assert result["provisional"] is True and result["ready_to_apply"] is False


# --- הפרופיל השתנה באמצע הניתוח ---


class _ProfileEditor(_Script):
    """המשתמש שומר פרופיל חדש בזמן הקריאה מספר edit_at למודל."""

    def __init__(self, key, edit_at, *outcomes):
        super().__init__("main", *outcomes)
        self.key, self.edit_at, self.seen = key, edit_at, []
        self.loop = asyncio.get_running_loop()

    def analyze(self, resume, context, job):
        from services.profile_service import set_profile

        self.seen.append((resume, context))
        result = super().analyze(resume, context, job)
        if self.calls == self.edit_at:
            asyncio.run_coroutine_threadsafe(set_profile(self.key, "new text"), self.loop).result(10)
        return result


@pytest.mark.parametrize("key", ["resume", "context"])
@pytest.mark.parametrize("edit_at", [1, 2])  # בזמן הניתוח הראשון / בזמן הבדיקה השנייה
async def test_profile_change_during_the_analysis_starts_over_with_the_new_profile(db, key, edit_at):
    url = await _ai_job()
    main = _ProfileEditor(key, edit_at, _scored(90))
    pool = _clock_pool(_Clock(), main)

    await worker_manager.analyze_next(pool)
    row = await get_job_by_url(url)
    assert row["status"] == "WAITING_FOR_AI" and row["retry_count"] == 0
    assert row["analysis_result"] is None
    assert worker_manager._awaiting_second_check == {}

    await worker_manager.analyze_next(pool)  # הפרופיל לא השתנה שוב: נגמר, בלי לולאה
    assert (await _analysis(url))["ready_to_apply"] is True
    assert main.calls == 4  # שני ניתוחים מחדש
    index = 0 if key == "resume" else 1
    assert [seen[index] for seen in main.seen[2:]] == ["new text", "new text"]
    assert await worker_manager.analyze_next(pool) is False
