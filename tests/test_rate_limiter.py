"""קצב הבקשות ל-Gemini: מרווח RPM, תקרה יומית, והמתנה אחרי 429 (שעון מזויף, בלי המתנות אמיתיות)."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from workers.rate_limiter import (
    MAX_BACKOFF_SECONDS,
    AIRateLimiter,
    next_pacific_midnight,
    pacific_day,
)


class FakeClock:
    def __init__(self, start: datetime):
        self.now = start
        self.sleeps = []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.sleeps.append(round(seconds, 3))
        self.now += timedelta(seconds=seconds)


START = datetime(2026, 11, 22, 10, 0, 0, tzinfo=timezone.utc)  # 02:00 שעון פסיפיק (PST)


def _limiter(clock, **kw):
    return AIRateLimiter("gemini-test", now=clock, sleep=clock.sleep, **kw)


def test_pacific_midnight():
    assert pacific_day(START) == date(2026, 11, 22)
    # חצות PST = 08:00 UTC
    assert next_pacific_midnight(START) == datetime(2026, 11, 23, 8, 0, 5, tzinfo=timezone.utc)
    # שעון קיץ (PDT, UTC-7): חצות = 07:00 UTC
    summer = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    assert next_pacific_midnight(summer) == datetime(2026, 7, 2, 7, 0, 5, tzinfo=timezone.utc)


async def test_rpm_spacing():
    clock = FakeClock(START)
    limiter = _limiter(clock, rpm=10, rpd=0)
    for _ in range(3):
        await limiter.wait_until_allowed()
        await limiter.record_request()
    assert clock.sleeps == [6.0, 6.0]  # 60/10 שניות בין בקשות
    assert clock.now - START == timedelta(seconds=12)


async def test_no_wait_when_requests_are_already_spaced():
    clock = FakeClock(START)
    limiter = _limiter(clock, rpm=10, rpd=0)
    await limiter.wait_until_allowed()
    await limiter.record_request()
    clock.now += timedelta(seconds=30)  # הניתוח עצמו לקח 30 שניות
    await limiter.wait_until_allowed()
    assert clock.sleeps == []


async def test_daily_cap_counts_from_the_db_and_pauses_until_pacific_midnight():
    clock = FakeClock(START)
    store = {}

    async def get_usage(day, model):
        return store.get((day, model), 0)

    async def add_usage(day, model):
        store[(day, model)] = store.get((day, model), 0) + 1
        return store[(day, model)]

    store[(date(2026, 11, 22), "gemini-test")] = 4  # 4 בקשות היום, לפני הפעלה מחדש
    limiter = _limiter(clock, rpm=0, rpd=5, get_usage=get_usage, add_usage=add_usage)

    await limiter.wait_until_allowed()
    await limiter.record_request()  # הבקשה ה-5
    assert limiter.status()["requests_today"] == 5

    await limiter.wait_until_allowed()  # השישית מחכה ליום הבא
    assert clock.now >= datetime(2026, 11, 23, 8, 0, 5, tzinfo=timezone.utc)
    assert limiter.status()["requests_today"] == 0 or limiter._day == date(2026, 11, 23)


def _err(per_day=False, retry_after=None):
    return SimpleNamespace(per_day=per_day, retry_after=retry_after, quota_ids=["q"], quota_values=["20"])


def test_429_daily_quota_pauses_until_midnight():
    clock = FakeClock(START)
    limiter = _limiter(clock, rpm=10, rpd=0)
    until = limiter.on_rate_limited(_err(per_day=True, retry_after=30))
    assert until == next_pacific_midnight(START)
    assert limiter.status()["last_rate_limit"]["quota_values"] == ["20"]


def test_429_backoff_respects_retry_after_and_grows_exponentially():
    clock = FakeClock(START)
    limiter = _limiter(clock, rpm=10, rpd=0)
    assert limiter.on_rate_limited(_err(retry_after=45)) == START + timedelta(seconds=45)
    limiter.paused_until = None
    # בלי retry_after: 10, 20, 40...
    assert limiter.on_rate_limited(_err()) == START + timedelta(seconds=20)
    limiter.paused_until = None
    assert limiter.on_rate_limited(_err()) == START + timedelta(seconds=40)
    limiter.on_success()
    limiter.paused_until = None
    assert limiter.on_rate_limited(_err()) == START + timedelta(seconds=10)


def test_429_backoff_is_capped():
    clock = FakeClock(START)
    limiter = _limiter(clock, rpm=10, rpd=0)
    for _ in range(20):
        limiter.paused_until = None
        until = limiter.on_rate_limited(_err(retry_after=10_000))
    assert until == START + timedelta(seconds=MAX_BACKOFF_SECONDS)


async def test_wait_until_allowed_sleeps_through_a_pause():
    clock = FakeClock(START)
    limiter = _limiter(clock, rpm=0, rpd=0)
    limiter.on_rate_limited(_err(retry_after=90))
    await limiter.wait_until_allowed()
    assert clock.now == START + timedelta(seconds=90)
    assert limiter.status()["paused_until"] is None


# --- שרשרת מודלים ---

from workers.rate_limiter import ModelPool  # noqa: E402


def _pool(clock, *names):
    members = [(SimpleNamespace(model_name=n), _limiter(clock, rpm=0, rpd=0)) for n in names]
    for (analyzer, limiter) in members:
        limiter.model = analyzer.model_name
    return ModelPool(members, now=clock, sleep=clock.sleep)


async def test_pool_uses_the_first_model_while_it_is_available():
    clock = FakeClock(START)
    pool = _pool(clock, "a", "b")
    analyzer, _ = await pool.acquire()
    assert analyzer.model_name == "a"


HOUR = timedelta(hours=1)


async def test_pool_waits_an_hour_for_the_primary_model_before_the_fallback():
    """T50: מודל גיבוי נותן ציונים אחרים, ולכן מחכים למודל הראשי שעה לפני שעוברים אליו."""
    clock = FakeClock(START)
    pool = _pool(clock, "a", "b")
    pool.members[0][1].on_rate_limited(_err(per_day=True))

    analyzer, limiter = await pool.acquire()
    assert analyzer.model_name == "b"
    assert clock.now - START == HOUR
    assert not pool.is_primary(limiter)
    assert max(clock.sleeps) <= pool.max_idle_check  # בודק מחדש, לא שינה אחת ארוכה

    clock.now = next_pacific_midnight(START)  # אחרי האיפוס - חוזרים למודל הראשון
    analyzer, limiter = await pool.acquire()
    assert analyzer.model_name == "a" and pool.is_primary(limiter)


async def test_pool_waits_for_a_short_pause_of_the_primary_even_if_the_next_model_is_free():
    clock = FakeClock(START)
    pool = _pool(clock, "a", "b")
    pool.members[0][1].on_overloaded()
    analyzer, _ = await pool.acquire()
    assert analyzer.model_name == "a"
    assert clock.now - START == timedelta(seconds=120)


async def _outage(clock, pool, seconds):
    """המודל הראשי מחזיר 503 בכל ניסיון, למשך seconds. מחזיר את המודלים שנבחרו."""
    end, used = clock.now + timedelta(seconds=seconds), []
    while clock.now < end:
        analyzer, limiter = await pool.acquire()
        used.append((analyzer.model_name, clock.now - START))
        if analyzer.model_name == "a":
            limiter.on_overloaded()
        else:
            clock.now += timedelta(seconds=30)
    return used


async def test_repeated_503_reaches_the_fallback_only_after_an_hour():
    clock = FakeClock(START)
    pool = _pool(clock, "a", "b")
    used = await _outage(clock, pool, 3700)
    assert min(t for name, t in used if name == "b") >= HOUR
    # המרווח בין הניסיונות גדל: לא שורפים מכסה על עשרות 503 בשעה
    assert len([1 for name, t in used if name == "a" and t < HOUR]) <= 10


async def test_a_success_of_the_primary_resets_the_hour():
    clock = FakeClock(START)
    pool = _pool(clock, "a", "b")
    primary = pool.members[0][1]
    await _outage(clock, pool, 3000)
    await primary.wait_until_allowed()
    primary.on_success()
    back = clock.now
    primary.on_rate_limited(_err(per_day=True))
    analyzer, _ = await pool.acquire()
    assert analyzer.model_name == "b" and clock.now - back == HOUR


async def test_an_old_outage_nobody_followed_up_is_not_continuous():
    """503 בבוקר, התור ריק עד הערב, ושוב 503: השעה נספרת מהערב."""
    clock = FakeClock(START)
    pool = _pool(clock, "a", "b")
    primary = pool.members[0][1]
    primary.on_overloaded()
    clock.now += timedelta(hours=8)
    assert (await pool.acquire())[1] is primary
    primary.on_overloaded()
    assert primary.unavailable_since == clock.now
    assert (await pool.acquire())[1] is primary


async def test_a_missing_primary_is_skipped_at_once_but_the_next_model_is_still_a_backup(caplog):
    """404 לא הופך את המודל הבא לראשי: אחרת גיבוי שנותן ציונים גבוהים היה מסמן משרות כמוכנות להגשה."""
    clock = FakeClock(START)
    pool = _pool(clock, "a", "b", "c")
    pool.members[0][1].on_missing(6 * 3600, "404")
    with caplog.at_level("WARNING"):
        analyzer, limiter = await pool.acquire()
    assert analyzer.model_name == "b" and clock.now == START
    assert not pool.is_primary(limiter)
    assert "GEMINI_MODELS" in caplog.text  # כתוב מה לעדכן
    limiter.on_rate_limited(_err(per_day=True))
    analyzer, _ = await pool.acquire()
    assert analyzer.model_name == "c" and clock.now == START  # אין ראשי לחכות לו


@pytest.mark.parametrize("fail", [
    lambda limiter: limiter.on_overloaded(),
    lambda limiter: limiter.on_rate_limited(_err(per_day=True)),
])
async def test_after_an_old_404_an_outage_of_the_primary_waits_the_full_hour(fail):
    """המודל חזר אחרי 404, ואז 503 / 429: זו תקלה רגילה, לא דילוג מיידי ולא שעה שכבר עברה."""
    clock = FakeClock(START)
    pool = _pool(clock, "a", "b")
    primary = pool.members[0][1]
    primary.on_missing(6 * 3600, "404")
    clock.now += timedelta(hours=6, seconds=1)
    assert (await pool.acquire())[1] is primary
    fail(primary)
    failed_at = clock.now
    assert not primary.missing
    assert pool.next_available_at() == min(primary.available_at(), failed_at + HOUR)
    analyzer, _ = await pool.acquire()
    assert clock.now > failed_at
    assert analyzer.model_name == "a" or clock.now - failed_at == HOUR


async def test_a_single_model_chain_just_waits():
    clock = FakeClock(START)
    pool = _pool(clock, "a")
    pool.members[0][1].on_rate_limited(_err(per_day=True))
    await pool.acquire()
    assert clock.now == next_pacific_midnight(START)


async def test_local_daily_cap_starts_the_hour_too():
    clock = FakeClock(START)
    pool = _pool(clock, "a", "b")
    pool.members[0][1].rpd = 1
    first, limiter = await pool.acquire()
    await limiter.record_request()
    second, _ = await pool.acquire()
    assert (first.model_name, second.model_name) == ("a", "b")
    assert clock.now - START == HOUR


class TickingClock(FakeClock):
    """כמו השעון האמיתי: כל קריאה מאוחרת מהקודמת. FakeClock עומד במקום, ולכן הסתיר את F32."""

    def __call__(self):
        self.now += timedelta(microseconds=1)
        return self.now

    async def sleep(self, seconds):
        await super().sleep(seconds)
        assert len(self.sleeps) < 10, "התור מחכה במקום לעבור לגיבוי"


async def test_missing_primary_moves_to_the_backup_without_waiting_on_a_real_clock():
    """F32: המודל הראשי הוסר (404) -> הגיבוי מיד, גם כשהזמן מתקדם בין שתי קריאות לשעון."""
    clock = TickingClock(START)
    pool = _pool(clock, "a", "b")
    pool.members[0][1].on_missing(6 * 3600, "404")
    assert pool.next_available_at() is None  # התור לא מדווח על המתנה
    analyzer, _ = await pool.acquire()
    assert analyzer.model_name == "b"
    assert clock.sleeps == []


def test_next_available_at_is_what_the_queue_really_waits_for():
    clock = FakeClock(START)
    pool = _pool(clock, "a", "b")
    assert pool.next_available_at() is None
    pool.members[0][1].on_rate_limited(_err(per_day=True))
    assert pool.next_available_at() == START + HOUR  # b פנוי, אבל רק אחרי שעה
    pool.members[1][1].on_rate_limited(_err(per_day=True))
    assert pool.next_available_at() == next_pacific_midnight(START)
    clock.now = next_pacific_midnight(START)
    assert pool.next_available_at() is None


@pytest.mark.parametrize("value, expected", [("", 10), ("abc", 10), ("30", 30)])
def test_rpm_from_env(monkeypatch, value, expected):
    monkeypatch.setenv("GEMINI_RPM", value)
    assert AIRateLimiter("m").rpm == expected
