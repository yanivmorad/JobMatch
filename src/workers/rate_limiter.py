"""
קצב הבקשות ל-Gemini (תוכנית חינמית).

המגבלות החינמיות לכל מודל לא מפורסמות בתיעוד (הוא מפנה ל-AI Studio), ומשתנות. לכן:
- GEMINI_RPM (ברירת מחדל 10): מרווח מינימלי בין בקשות = 60/RPM שניות.
- GEMINI_RPD (ברירת מחדל 0 = בלי תקרה מקומית): תקרה יומית. נספרת ב-DB (api_usage),
  לפי יום בשעון פסיפיק - בדיוק כמו איפוס המכסה של Gemini - כך ששורדת הפעלה מחדש.
- 429: ה-worker מחזיר את המשרה לתור (לא נכשלת) ומחכה:
    * מכסה יומית (quotaId ...PerDay...) -> עד חצות פסיפיק.
    * אחרת -> max(retryDelay של Gemini, backoff אקספוננציאלי), עד 15 דקות.
  ערכי המכסה שהגיעו ב-429 נשמרים ב-status() (ומוצגים ב-/api/health), כך שרואים את המגבלה האמיתית.
- 503 (עומס): הפסקה של 2, 4, 8 ואז 10 דקות בין ניסיונות.
- בחירת המודל (ModelPool): מחכים למודל הראשי עד שעה של אי-זמינות רצופה, ורק אז עוברים למודל גיבוי.
"""
import asyncio
import logging
import os
from datetime import date, datetime, time, timedelta, timezone
from typing import Awaitable, Callable, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger("RateLimiter")

PACIFIC = ZoneInfo("America/Los_Angeles")
BASE_BACKOFF_SECONDS = 10
MAX_BACKOFF_SECONDS = 15 * 60
OVERLOADED_SECONDS = 120
MAX_OVERLOADED_SECONDS = 10 * 60
# כמה זמן ברצף המודל הראשי לא זמין לפני שמשרה עוברת למודל גיבוי (שנותן ציונים אחרים)
FALLBACK_AFTER_SECONDS = 60 * 60
# הפסקה שנגמרה לפני יותר מזה בלי שניסו שוב (התור היה ריק): הכשל הבא הוא תקלה חדשה, לא המשך
OUTAGE_GAP_SECONDS = 15 * 60


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        logger.warning(f"Invalid {name}={os.getenv(name)!r}, using {default}")
        return default


def pacific_day(now: datetime) -> date:
    return now.astimezone(PACIFIC).date()


def next_pacific_midnight(now: datetime) -> datetime:
    tomorrow = pacific_day(now) + timedelta(days=1)
    # 5 שניות אחרי חצות - שלא נגיע רגע לפני האיפוס
    return datetime.combine(tomorrow, time(0, 0, 5), PACIFIC).astimezone(timezone.utc)


class AIRateLimiter:
    def __init__(
        self,
        model: str,
        rpm: Optional[int] = None,
        rpd: Optional[int] = None,
        get_usage: Optional[Callable[[date, str], Awaitable[int]]] = None,
        add_usage: Optional[Callable[[date, str], Awaitable[int]]] = None,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.model = model
        self.rpm = _env_int("GEMINI_RPM", 10) if rpm is None else rpm
        self.rpd = _env_int("GEMINI_RPD", 0) if rpd is None else rpd
        self.min_interval = 60.0 / self.rpm if self.rpm > 0 else 0.0
        self._get_usage = get_usage
        self._add_usage = add_usage
        self._now = now
        self._sleep = sleep

        self._last_request_at: Optional[datetime] = None
        self._day: Optional[date] = None
        self._day_count = 0
        self.paused_until: Optional[datetime] = None
        self.pause_reason: Optional[str] = None
        self.consecutive_429 = 0
        self.consecutive_503 = 0
        self.last_rate_limit: Optional[dict] = None
        # מתי התחילה אי-הזמינות הרצופה הנוכחית (503 / 429 / מכסה). בזיכרון בלבד: הפעלה מחדש מאפסת
        self.unavailable_since: Optional[datetime] = None
        self._last_pause_end: Optional[datetime] = None
        self._missing = False

    async def _requests_today(self) -> int:
        day = pacific_day(self._now())
        if day != self._day:
            self._day = day
            self._day_count = await self._get_usage(day, self.model) if self._get_usage else 0
        return self._day_count

    def available_at(self) -> Optional[datetime]:
        """None = זמין עכשיו; אחרת - מתי ההפסקה (429 / תקרה יומית) נגמרת."""
        if self.paused_until and self._now() < self.paused_until:
            return self.paused_until
        return None

    async def try_acquire(self) -> bool:
        """
        לשרשרת מודלים: False מיד אם המודל בהפסקה (429 / מכסה יומית) - כדי לעבור למודל הבא
        בלי לחכות. אחרת ממתין רק את מרווח ה-RPM (קצר) ומחזיר True.
        """
        now = self._now()
        if self.available_at():
            return False
        if self.paused_until:
            self.paused_until = self.pause_reason = None
        if self.rpd and await self._requests_today() >= self.rpd:
            self._pause(next_pacific_midnight(now), f"GEMINI_RPD={self.rpd} reached")
            return False
        if self._last_request_at and self.min_interval:
            wait = self.min_interval - (now - self._last_request_at).total_seconds()
            if wait > 0:
                await self._sleep(wait)
        return True

    async def wait_until_allowed(self) -> None:
        """מחכה עד שמותר לשלוח בקשה (הפסקה אחרי 429 / תקרה יומית / מרווח RPM)."""
        while True:
            now = self._now()
            if self.paused_until and now < self.paused_until:
                await self._sleep((self.paused_until - now).total_seconds())
                continue
            if self.paused_until:
                logger.info("▶️ AI rate limit pause is over")
                self.paused_until = self.pause_reason = None
            if self.rpd and await self._requests_today() >= self.rpd:
                self._pause(next_pacific_midnight(now), f"GEMINI_RPD={self.rpd} reached")
                continue
            if self._last_request_at and self.min_interval:
                wait = self.min_interval - (now - self._last_request_at).total_seconds()
                if wait > 0:
                    await self._sleep(wait)
                    continue
            return

    async def record_request(self) -> None:
        """נקרא רגע לפני שליחת בקשה."""
        self._last_request_at = self._now()
        await self._requests_today()
        self._day_count += 1
        if self._add_usage:
            try:
                self._day_count = await self._add_usage(self._day, self.model)
            except Exception as e:  # ספירה ב-DB היא עזר; לא עוצרים בגללה את הניתוח
                logger.warning(f"Could not persist API usage: {e}")

    @property
    def missing(self) -> bool:
        """המודל הוסר / לא קיים (404), עד הבדיקה הבאה."""
        return self._missing and self.available_at() is not None

    def on_success(self) -> None:
        self.consecutive_429 = self.consecutive_503 = 0
        self.unavailable_since = None
        self._missing = False

    def on_rate_limited(self, err) -> datetime:
        """429: מחשב עד מתי להמתין. מחזיר את הזמן."""
        now = self._now()
        self.consecutive_429 += 1
        self.last_rate_limit = {
            "at": now.isoformat(),
            "quota_ids": getattr(err, "quota_ids", []),
            "quota_values": getattr(err, "quota_values", []),
            "retry_after": getattr(err, "retry_after", None),
        }
        if getattr(err, "per_day", False):
            until, reason = next_pacific_midnight(now), "Gemini daily quota exhausted"
        else:
            backoff = min(BASE_BACKOFF_SECONDS * 2 ** (self.consecutive_429 - 1), MAX_BACKOFF_SECONDS)
            delay = max(getattr(err, "retry_after", None) or 0, backoff)
            until, reason = now + timedelta(seconds=min(delay, MAX_BACKOFF_SECONDS)), "Gemini 429"
        self._pause(until, reason)
        return self.paused_until

    def on_overloaded(self) -> datetime:
        """503: הפסקה קצרה שגדלה, כדי שלא יישרפו עשרות בקשות על שעה של עומס."""
        self.consecutive_503 += 1
        delay = min(OVERLOADED_SECONDS * 2 ** (self.consecutive_503 - 1), MAX_OVERLOADED_SECONDS)
        self._pause(self._now() + timedelta(seconds=delay), f"{self.model} overloaded (503)")
        return self.paused_until

    def on_missing(self, seconds: float, reason: str) -> datetime:
        """404: המודל הוסר. לא משתמשים בו עד שיעבור הזמן, ואין טעם לחכות לו (מעבר מיידי לגיבוי)."""
        self._pause(self._now() + timedelta(seconds=seconds), reason)
        self._missing = True
        self.unavailable_since = None  # תקלה (503 / 429) אחרי שהמודל חזר מתחילה שעה משלה
        return self.paused_until

    def _pause(self, until: datetime, reason: str) -> None:
        now = self._now()
        self._missing = False  # 503 / 429 / מכסה: המודל קיים. on_missing מדליק אחרי הקריאה
        if (
            self.unavailable_since is None
            or (now - self._last_pause_end).total_seconds() > OUTAGE_GAP_SECONDS
        ):
            self.unavailable_since = now
        self._last_pause_end = max(until, self._last_pause_end or until)
        if not self.paused_until or until > self.paused_until:
            self.paused_until, self.pause_reason = until, reason
            logger.warning(f"⏸️ AI paused until {until.isoformat()} ({reason})")

    def status(self) -> dict:
        return {
            "model": self.model,
            "rpm_limit": self.rpm,
            "rpd_limit": self.rpd or None,
            "requests_today": self._day_count if self._day == pacific_day(self._now()) else None,
            "day_pacific": str(self._day) if self._day else None,
            "paused_until": self.paused_until.isoformat() if self.paused_until else None,
            "pause_reason": self.pause_reason,
            "unavailable_since": self.unavailable_since.isoformat() if self.unavailable_since else None,
            "last_rate_limit": self.last_rate_limit,
        }


class ModelPool:
    """
    שרשרת מודלים של Gemini (GEMINI_MODELS="a,b,c"). המודל הראשי הוא תמיד הראשון ברשימה.

    מודלים שונים נותנים לאותה משרה ציונים שונים, ולכן כשהראשי לא זמין (503 / 429 / מכסה) מחכים לו.
    רק אחרי FALLBACK_AFTER_SECONDS של אי-זמינות רצופה משתמשים בבא שזמין, וה-worker מסמן את התוצאה
    provisional. כל פעם שההפסקה של הראשי נגמרת מנסים קודם אותו, והצלחה שלו מאפסת את השעון.
    ראשי שהוסר (404): עוברים לגיבוי מיד, אבל הוא נשאר גיבוי. כל התוצאות provisional, כלומר אף משרה
    לא תסומן ready_to_apply, עד שמעדכנים את השרשרת (GEMINI_MODELS / DEFAULT_MODELS).
    המכסה היומית החינמית היא לכל מודל בנפרד, כך שהגיבוי עובד גם כשהמכסה של הראשי נגמרה.
    """

    def __init__(self, members, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, max_idle_check: float = 300):
        self.members = list(members)  # [(analyzer, limiter)]
        self._now = now
        self._sleep = sleep
        self.max_idle_check = max_idle_check

    def primary(self):
        """(analyzer, limiter) של המודל הראשון בשרשרת, גם כשהוא לא זמין."""
        return self.members[0]

    def is_primary(self, limiter) -> bool:
        return limiter is self.primary()[1]

    def _fallback_at(self, limiter, now: datetime) -> datetime:
        """
        מתי מותר לעבור למודל גיבוי במקום הראשי (limiter): אחרי שעה, או מיד אם הוא הוסר. now מגיע מהקורא,
        שמשווה אליו: קריאה נוספת לשעון כאן תמיד מאוחרת יותר, ו"מיד" לא היה מגיע (F32).
        """
        if limiter.missing:
            return now
        return (limiter.unavailable_since or now) + timedelta(seconds=FALLBACK_AFTER_SECONDS)

    def next_available_at(self) -> Optional[datetime]:
        """None = יש עכשיו מודל שמותר להשתמש בו; אחרת - מתי התור ימשיך (הראשי חוזר, או גיבוי אחרי שעה)."""
        now = self._now()
        _, primary = self.primary()
        until = primary.available_at()
        if until is None:
            return None
        backups = [l.available_at() or now for _, l in self.members if l is not primary and not l.missing]
        if backups:
            until = min(until, max(min(backups), self._fallback_at(primary, now)))
        return until if until > now else None

    async def acquire(self):
        """(analyzer, limiter) שמותר לשלוח אליו עכשיו: הראשי, או גיבוי אחרי שעה. אחרת ממתין."""
        while True:
            primary = self.primary()
            if await primary[1].try_acquire():
                return primary
            now = self._now()
            if now >= self._fallback_at(primary[1], now):
                for member in self.members:
                    if member is not primary and await member[1].try_acquire():
                        if primary[1].missing:
                            logger.warning(
                                f"🚫 Primary model {primary[1].model} does not exist (404): using {member[1].model}. "
                                "Results are provisional and no job will be ready to apply until the chain "
                                "is updated (GEMINI_MODELS, or DEFAULT_MODELS in engine.py)"
                            )
                        return member
            until = self.next_available_at() or self._now()
            wait = max((until - self._now()).total_seconds(), 1)
            logger.info(f"⏸️ Waiting for {primary[1].model} - next check of the queue by {until.isoformat()}")
            await self._sleep(min(wait, self.max_idle_check))

    def status(self) -> list:
        return [limiter.status() for _, limiter in self.members]
