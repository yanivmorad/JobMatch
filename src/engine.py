import json
import logging
import os
import re
from typing import Any, Dict, List, Literal, Optional, Sequence

import requests
from dotenv import load_dotenv
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

try:
    from services.description import DEFAULT_MAX_CHARS, condense_description
    from services.job_fields import clean_field
except ImportError:
    from src.services.description import DEFAULT_MAX_CHARS, condense_description
    from src.services.job_fields import clean_field

# טעינת משתני סביבה (API Key)
load_dotenv()

logger = logging.getLogger("Engine")

# שרשרת ברירת המחדל. המכסה היומית החינמית היא לכל מודל (נמדד 22/11/2026: 20 ביום ל-
# 2.5-flash-lite; 3.5-flash-lite עבר 40 בלי 429). הראשון: מהיר (~2.5s) ועקבי (פער עד 10).
DEFAULT_MODELS = ("gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-3-flash-preview")
DEFAULT_MODEL = DEFAULT_MODELS[0]
REQUEST_TIMEOUT = 60
# ניסיונות נוספים כשהתשובה לא עומדת בסכמה (JSON שבור / שדה חסר / ציון מחוץ לטווח)
VALIDATION_ATTEMPTS = 2

RECOMMENDATIONS = ("להגיש", "לא להגיש")


# --- שגיאות: ה-worker מחליט לפיהן מה לעשות עם המשרה ---


class AIError(RuntimeError):
    """שגיאה קבועה (מפתח לא תקין, בקשה שנחסמה...) - המשרה נכשלת אחרי מספר ניסיונות."""


class TransientAIError(AIError):
    """תקלה זמנית (5xx, רשת, timeout) - המשרה חוזרת לתור (עד MAX_JOB_ATTEMPTS)."""


class ModelOverloadedError(TransientAIError):
    """503 (UNAVAILABLE / "model overloaded"): עומס אצל Google - המשרה מחכה בתור למודל."""


class InvalidAIResponse(AIError):
    """התשובה לא עמדה בסכמה גם אחרי VALIDATION_ATTEMPTS ניסיונות."""


class ModelUnavailableError(AIError):
    """
    המודל לא קיים / הוסר (404) - לא תקלה של המשרה. ה-worker משבית את המודל לזמן מה,
    מחזיר את המשרה לתור ועובר למודל הבא בשרשרת (מודלי preview נעלמים מדי פעם).
    """


class RateLimitError(AIError):
    """
    429 / RESOURCE_EXHAUSTED: המכסה נגמרה. המשרה *לא* נכשלת - היא חוזרת לתור,
    וה-worker ממתין retry_after שניות (או עד איפוס המכסה היומית אם per_day).
    """

    def __init__(self, message: str, retry_after: Optional[float] = None, quota_ids=(), quota_values=()):
        super().__init__(message)
        self.retry_after = retry_after
        self.quota_ids = list(quota_ids)
        self.quota_values = list(quota_values)

    @property
    def per_day(self) -> bool:
        return any("perday" in q.lower() for q in self.quota_ids)


# --- סכמת התשובה ---

# מה שמודלים כותבים כשאין כלל שהופר (במקום רשימה ריקה)
_NO_HIT = {"", "אין", "לא רלוונטי", "none", "null", "n/a", "na", "no", "-"}

# הצעד בקריירה לעומת התפקיד הנוכחי של המועמד
CAREER_STEPS = ("upgrade", "parallel", "step_down", "unclear")
MAX_CONDITIONS = 6


def _real_text(value: Any) -> Optional[str]:
    """טקסט אמיתי, או None (גם ל-"אין" / "null" ולערך שאינו מחרוזת)."""
    text = value.strip() if isinstance(value, str) else ""
    return None if text.strip(".").lower() in _NO_HIT else text


def normalize_career_step(value: Any) -> str:
    """ערך מ-CAREER_STEPS. כל דבר אחר -> unclear."""
    step = re.sub(r"[\s-]+", "_", value.strip().lower()) if isinstance(value, str) else ""
    return step if step in CAREER_STEPS else "unclear"


class ModelAnswer(BaseModel):
    """
    מה שהמודל מחזיר, לפי סדר הכתיבה: עובדות וחוסמים, אחר כך הכללים מההקשר, ורק אז ציונים והמלצה
    (מודל שכותב ציון לפני הנימוק ממציא ציון ואז מצדיק אותו). suitability_score לא כאן: הוא מחושב
    ב-compute_score.
    """

    company: str = Field(min_length=1)
    job_title: str = Field(min_length=1)
    job_summary_hebrew: str = Field(min_length=1)
    mandatory_requirements: List[str]
    required_years: Optional[float] = Field(None, ge=0)
    showstoppers: List[str]
    gap_analysis: List[str]
    role_category: Optional[str] = None
    hard_filter_hits: List[str]
    score_min: Optional[int] = Field(None, ge=0, le=100)
    score_max: Optional[int] = Field(None, ge=0, le=100)
    technical_fit: int = Field(ge=0, le=100)
    acceptance_probability: int = Field(ge=0, le=100)
    recommendation: Literal["להגיש", "לא להגיש"]
    formatted_message: str = Field(min_length=1)
    # השוק מול מה שיש היום (T64). אחרי כל השאר, כדי שלא ישפיעו על הציון, ואף פעם לא מפילים ניתוח:
    # שדה חסר (ניתוח ישן) או לא תקין מקבל את ברירת המחדל
    salary_quote: Optional[str] = None  # מאומת מול התיאור ב-build_result
    conditions: List[str] = []
    career_step: Literal["upgrade", "parallel", "step_down", "unclear"] = "unclear"
    career_step_reason: Optional[str] = None

    _text_or_none = field_validator("salary_quote", "career_step_reason", mode="before")(_real_text)
    _known_step = field_validator("career_step", mode="before")(normalize_career_step)

    @field_validator("conditions", mode="before")
    @classmethod
    def _clean_conditions(cls, v):
        texts = [_real_text(c) for c in v] if isinstance(v, list) else []
        return list(dict.fromkeys(t for t in texts if t))[:MAX_CONDITIONS]

    @field_validator("recommendation", mode="before")
    @classmethod
    def _normalize_recommendation(cls, v):
        v = (v or "").strip()
        # "לא כדאי להגיש" / "לא להגיש." -> "לא להגיש"
        if v.startswith("לא"):
            return "לא להגיש"
        if "להגיש" in v:
            return "להגיש"
        return v

    @field_validator("hard_filter_hits")
    @classmethod
    def _drop_empty_hits(cls, v):
        return [h.strip() for h in v if h.strip().strip(".").lower() not in _NO_HIT]

    @model_validator(mode="after")
    def _swap_reversed_range(self):
        if self.score_min and self.score_max and self.score_min > self.score_max:
            self.score_min, self.score_max = self.score_max, self.score_min
        return self


_STRING, _STRINGS = {"type": "STRING"}, {"type": "ARRAY", "items": {"type": "STRING"}}
_INTEGER = {"type": "INTEGER"}
# responseSchema של Gemini (structured output): מחייב את המודל למבנה ולסדר האלה
RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "company": _STRING,
        "job_title": _STRING,
        "job_summary_hebrew": _STRING,
        "mandatory_requirements": _STRINGS,
        "required_years": {"type": "NUMBER", "nullable": True},
        "showstoppers": _STRINGS,
        "gap_analysis": _STRINGS,
        "role_category": {**_STRING, "nullable": True},
        "hard_filter_hits": _STRINGS,
        "score_min": {**_INTEGER, "nullable": True},
        "score_max": {**_INTEGER, "nullable": True},
        "technical_fit": _INTEGER,
        "acceptance_probability": _INTEGER,
        "recommendation": {"type": "STRING", "enum": list(RECOMMENDATIONS)},
        "formatted_message": _STRING,
        "salary_quote": {**_STRING, "nullable": True},
        "conditions": _STRINGS,
        "career_step": {"type": "STRING", "enum": list(CAREER_STEPS)},
        "career_step_reason": {**_STRING, "nullable": True},
    },
    "required": list(ModelAnswer.model_fields),
    "propertyOrdering": list(ModelAnswer.model_fields),
}


# --- הציון הסופי (suitability_score): מחושב כאן בלבד, דטרמיניסטי ---
#
#   1. בסיס = 0.6 * technical_fit + 0.4 * acceptance_probability (מעוגל)
#   2. כלל סינון קשיח הופר   -> min(בסיס, 59, score_max), בלי העלאה ל-score_min
#   3. אחרת, טווח מההקשר     -> נחתך ל-[score_min, score_max]. ההעלאה ל-score_min רק כשההמלצה "להגיש"
#      והטווח צוטט מההקשר (build_result), ונעצרת ב-READY_SCORE: טווח גבוה לא הופך לבדו משרה בינונית ל"מוכנה להגשה"
#   4. המלצה "לא להגיש"      -> לכל היותר 79
#   ציון מתחת ל-60 -> ההמלצה תמיד "לא להגיש" (build_result)

FIT_WEIGHT = 60  # באחוזים. השאר: הסיכוי להתקבל
HARD_FILTER_MAX_SCORE = 59
NOT_RECOMMENDED_MAX_SCORE = 79
# סוכן מגיש לבד רק מעל הציון הזה (is_ready_to_apply)
READY_SCORE = 80
# פער מותר בין שני הניתוחים של אותה משרה
READY_MAX_GAP = 10


def compute_score(
    technical_fit: int,
    acceptance_probability: int,
    hard_filter_hits: Sequence[str] = (),
    score_min: Optional[int] = None,
    score_max: Optional[int] = None,
    recommendation: str = "להגיש",
) -> int:
    """הציון הסופי, לפי הנוסחה שמעל."""
    score = (FIT_WEIGHT * technical_fit + (100 - FIT_WEIGHT) * acceptance_probability + 50) // 100
    low, high = score_min or 0, score_max or 100  # 0 בתור מקסימום = המודל התכוון ל"אין טווח"
    if hard_filter_hits:
        score = min(score, HARD_FILTER_MAX_SCORE)
    elif recommendation == "להגיש":
        score = max(score, min(low, READY_SCORE))
    score = min(score, high)
    if recommendation != "להגיש":
        score = min(score, NOT_RECOMMENDED_MAX_SCORE)
    return score


def is_ready_to_apply(result: Dict[str, Any]) -> bool:
    """
    האם סוכן יכול להגיש לבד: ציון מעל READY_SCORE, המלצה להגיש, בלי כלל קשיח, ניתוח של המודל הראשי
    (לא provisional), ובדיקה שנייה שהסכימה עד READY_MAX_GAP נקודות. ניתוח ישן בלי השדות האלה -> False.
    """
    second = result.get("second_check")
    return bool(
        (result.get("suitability_score") or 0) > READY_SCORE
        and result.get("recommendation") == "להגיש"
        and result.get("hard_filter_hits") == []
        and result.get("provisional") is False
        and second
        and second["gap"] <= READY_MAX_GAP
    )


def _is_quoted(quote: Optional[str], source: str) -> bool:
    """האם quote מופיע ב-source מילה במילה (בלי להקפיד על רישיות, פיסוק ורווחים)."""
    quote, source = (" ".join(re.findall(r"\w+", t or "")).lower() for t in (quote, source))
    return bool(quote) and f" {quote} " in f" {source} "


_AMOUNT = re.compile(r"\d+(?:[.,]\d+)*|[₪$€£]")


def verified_salary(quote: Optional[str], description: str) -> Optional[str]:
    """
    ציטוט השכר, רק אם הוא כתוב בתיאור ויש בו מספר. אחרת None: שכר שהמודל העריך לא מוצג.
    _is_quoted מתעלם מפיסוק, ולכן המספרים והמטבע נבדקים גם בשלמותם ("עד 18" מתוך "עד 18,500", $ במקום ₪).
    """
    amounts = _AMOUNT.findall(quote or "")
    if not any(a[0].isdigit() for a in amounts) or not _is_quoted(quote, description):
        return None
    return quote if set(amounts) <= set(_AMOUNT.findall(description)) else None


def build_result(answer: ModelAnswer, context: str = "", description: str = "") -> Dict[str, Any]:
    """
    תשובת המודל + הציון הסופי ושדות החוזה, לפני בדיקה שנייה.
    description: התיאור כפי שנשלח למודל (sent_description), לאימות ציטוט השכר. בלעדיו salary_quote הוא None.
    score_min מעלה ציון, ולכן נשמר רק אם role_category הוא ציטוט אמיתי מההקשר (המודל הצמיד לפעמים
    לקטגוריה טווח של קטגוריה אחרת). score_max רק מוריד, ונשמר תמיד.
    """
    if not _is_quoted(answer.role_category, context):
        answer = answer.model_copy(update={"score_min": None})
    result = answer.model_dump()
    result["salary_quote"] = verified_salary(answer.salary_quote, description)
    result["suitability_score"] = score = compute_score(
        answer.technical_fit, answer.acceptance_probability, answer.hard_filter_hits,
        answer.score_min, answer.score_max, answer.recommendation,
    )
    if score <= HARD_FILTER_MAX_SCORE:
        result["recommendation"] = "לא להגיש"
    result.update(provisional=False, second_check=None, ready_to_apply=False)
    return result


def merge_second_check(first: Dict[str, Any], second: Dict[str, Any]) -> Dict[str, Any]:
    """
    בדיקה שנייה (T52): נשמר הניתוח הנמוך מהשניים, עם התוכן שלו (המלצה, חוסמים), ו-second_check מתעד
    מה נתן הניתוח השני ומה הפער.
    """
    a, b = first["suitability_score"], second["suitability_score"]
    result = dict(second if b < a else first)
    result["second_check"] = {"model": second.get("model"), "score": b, "gap": abs(a - b)}
    result["ready_to_apply"] = is_ready_to_apply(result)
    return result


def _max_description_chars() -> int:
    try:
        return int(os.getenv("MAX_DESCRIPTION_CHARS") or DEFAULT_MAX_CHARS)
    except ValueError:
        return DEFAULT_MAX_CHARS


def sent_description(job_data: Dict[str, Any]) -> str:
    """תיאור המשרה כפי שהוא נשלח למודל: מנוקה ומקוצר."""
    return condense_description(job_data.get("full_description") or "", _max_description_chars())


def build_prompt(resume: str, context: str, job_data: Dict[str, Any]) -> str:
    """בונה את הפרומפט. פרטים אישיים (כמו שם המועמד) מגיעים רק מקורות החיים / קובץ ההקשר."""
    description = sent_description(job_data) or "אין תיאור משרה"

    # פרטים שהמשתמש הזין ידנית - נותנים ל-AI כרמז, לא כתבנית להעתקה
    known = []
    company = clean_field(job_data.get("company"))
    title = clean_field(job_data.get("job_title"))
    if company:
        known.append(f"חברה: {company}")
    if title:
        known.append(f"תפקיד: {title}")
    known_block = (
        "\n4. פרטים ידועים על המשרה (מהמשתמש או מההודעה שבה התקבלה המשרה):\n"
        + "\n".join(known)
        + (
            "\nאם התיאור מכיל כמה משרות (למשל עמוד \"משרות פתוחות\"), נתח רק את המשרה שתואמת לתפקיד הזה.\n"
            if title
            else "\n"
        )
        if known
        else ""
    )

    return f"""
נתח התאמה למשרה על בסיס עובדות בלבד.

### נתונים:
1. קורות חיים של המועמד:
{resume}

2. הקשר/העדפות נוספות:
{context}

3. תיאור המשרה המלא:
{description}
{known_block}
### הוראות פורמט:
החזר אך ורק אובייקט JSON תקין, בסדר הזה: קודם עובדות, אחר כך כללים, ורק אז ציונים. קצר, בלי חזרות.
{{
  "company": "שם החברה המעסיקה, כפי שמופיע בתיאור המשרה",
  "job_title": "שם התפקיד, כפי שמופיע בתיאור המשרה",
  "job_summary_hebrew": "סיכום המשרה, עד 2 משפטים",
  "mandatory_requirements": ["דרישות החובה מהתיאור, כולל תואר ושנות ניסיון, ועל כל אחת: יש / אין למועמד"],
  "required_years": מינימום שנות הניסיון שנדרש כחובה, או null,
  "showstoppers": ["חוסמים: דרישות חובה שאין למועמד"],
  "gap_analysis": ["פערים מקצועיים שניתן לגשר עליהם"],
  "role_category": "הקטגוריה בהקשר שהתפקיד שייך אליה, עם טווח הציון שכתוב לה שם, או null",
  "hard_filter_hits": ["כללים פוסלים מההקשר שהמשרה נופלת בהם"],
  "score_min": הגבול התחתון של הטווח ב-role_category, או null,
  "score_max": הגבול העליון של הטווח ב-role_category, או null,
  "technical_fit": 0-100,
  "acceptance_probability": 0-100,
  "recommendation": "להגיש / לא להגיש",
  "formatted_message": "הודעה אישית למועמד, עד 3 משפטים, בלי מספרי ציון: למה כדאי/לא כדאי להגיש. אם שם המועמד מופיע בקורות החיים או בהקשר - פנה אליו בשמו",
  "salary_quote": "ציטוט השכר מהתיאור, מילה במילה, או null",
  "conditions": ["תנאי העבודה, עד {MAX_CONDITIONS}"],
  "career_step": "upgrade / parallel / step_down / unclear",
  "career_step_reason": "משפט אחד: למה"
}}
אם שם החברה לא כתוב במפורש אבל בתיאור יש כתובת מייל או אתר של המעסיק להגשה - גזור ממנה את השם
(למשל jobs@acme-tech.com -> Acme Tech). אם זו חברת השמה / גיוס, כתוב "<הלקוח אם ידוע> (דרך <חברת ההשמה>)".
אם שם החברה או שם התפקיד לא מופיעים בתיאור המשרה ולא בפרטים הידועים - החזר עבורם "לא צוין". אל תמציא.

### כללים וציונים:
הכללים שבהקשר/העדפות (סעיף 2) גוברים על ההוראות הכלליות כאן. עבור עליהם אחד אחד מול דרישות החובה
("יתרון", "מועדף" או "מתאים במיוחד ל..." הם לא דרישת חובה):
- role_category: אם ההקשר מחלק תפקידים לסוגים / דרגים, הסוג שמתאר בדיוק את התפקיד הזה ושכל תנאיו
  מתקיימים, מצוטט עם הטווח שלו. אין סוג כזה: null. אל תבחר את הקרוב ביותר.
- hard_filter_hits: כל כלל שלפיו משרה כזו נפסלת, או שלמועמד אין בה סיכוי, ושתנאיו מתקיימים בתיאור.
  לכל כלל: הכלל בקצרה והציטוט מהתיאור. כלל שלא הופר, או שיש ספק אם הופר, לא נכנס. אין כאלה: [].
- score_min / score_max: הטווח שההקשר כותב במפורש לסוג הזה. לא כתוב טווח: null. אל תסיק טווח.
- technical_fit: כמה מהדרישות המקצועיות המועמד מכסה בפועל.
- acceptance_probability: הסיכוי הריאלי להגיע לראיון, לפי דרישות החובה, שנות הניסיון והכללים שבהקשר.
- אם ההקשר מדבר על suitability_score: הוא מחושב מחוץ אליך מהשדות האלה. אל תחזיר אותו.
- recommendation: "לא להגיש" אם hard_filter_hits לא ריק או שהסיכוי נמוך.

### השוואה למצב הנוכחי (לא משנה את הציונים ואת ההמלצה):
- salary_quote: רק סכום או טווח שכתוב בתיאור, כולל המטבע והתקופה. לא כתוב: null. אל תעריך ואל תחשב שכר.
- conditions: במילים ספורות, רק מה שכתוב במשרה (היברידי, היקף, רכב, אופציות, בונוס). אין: [].
- career_step: מול התפקיד הנוכחי בקורות החיים, לפי דרג ואחריות: upgrade = בכיר או רחב יותר, parallel = דומה,
  step_down = זוטר יותר. לא ברור מה התפקיד הנוכחי או הדרג של המשרה: unclear.
- career_step_reason: השווה תנאים רק אם הנוכחיים כתובים בהקשר. אל תנחש אותם.
"""


# --- פענוח שגיאת 429 של Google (google.rpc.Status) ---

_DURATION = re.compile(r"^\s*([\d.]+)s\s*$")


def _parse_rate_limit(response) -> RateLimitError:
    retry_after = None
    header = (getattr(response, "headers", None) or {}).get("Retry-After")
    if header:
        try:
            retry_after = float(header)
        except ValueError:
            pass
    quota_ids, quota_values, message = [], [], "429 RESOURCE_EXHAUSTED"
    try:
        error = (response.json() or {}).get("error") or {}
        message = f"429 {error.get('status', 'RESOURCE_EXHAUSTED')}"
        for detail in error.get("details") or []:
            kind = detail.get("@type", "")
            if kind.endswith("RetryInfo") and retry_after is None:
                m = _DURATION.match(str(detail.get("retryDelay", "")))
                if m:
                    retry_after = float(m.group(1))
            elif kind.endswith("QuotaFailure"):
                for v in detail.get("violations") or []:
                    quota_ids.append(v.get("quotaId") or v.get("quotaMetric") or "")
                    quota_values.append(str(v.get("quotaValue") or ""))
    except Exception:
        pass
    return RateLimitError(message, retry_after, quota_ids, quota_values)


def configured_models() -> List[str]:
    """
    GEMINI_MODELS="a,b,c" (שרשרת: עוברים לבא כשהמכסה היומית של הקודם נגמרת),
    אחרת GEMINI_MODEL, אחרת DEFAULT_MODEL.
    """
    chain = [m.strip() for m in (os.getenv("GEMINI_MODELS") or "").split(",") if m.strip()]
    if chain:
        return list(dict.fromkeys(chain))
    # "or" ולא ברירת מחדל של getenv: שורה ריקה ב-.env (GEMINI_MODEL=) מגיעה כ-""
    single = (os.getenv("GEMINI_MODEL") or "").strip()
    return [single] if single else list(DEFAULT_MODELS)


class JobAnalyzer:
    def __init__(self, model_name: Optional[str] = None):
        """
        אתחול המנתח - הגדרת מודל ה-AI ופרטי הגישה.
        model_name: ברירת מחדל - המודל הראשון ב-configured_models().
        """
        self.api_key = os.getenv("GEMINI_API_KEY")
        if not self.api_key:
            raise RuntimeError("❌ GEMINI_API_KEY missing in .env file")

        self.model_name = model_name or configured_models()[0]
        # המפתח נשלח ב-header ולא ב-URL: הודעות שגיאה של requests כוללות את ה-URL,
        # ומפתח ב-query string היה דולף ללוגים.
        self.api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent"
        self.headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }

    def _call(self, payload: dict) -> str:
        """בקשה אחת ל-Gemini. מחזיר את הטקסט, או זורק שגיאה מסווגת (בלי URL / מפתח בהודעה)."""
        try:
            response = requests.post(self.api_url, headers=self.headers, json=payload, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as e:
            raise TransientAIError(f"Gemini network error: {type(e).__name__}") from None

        status = response.status_code
        if status == 429:
            err = _parse_rate_limit(response)
            logger.warning(
                f"⚠️ Gemini 429 (quota: {err.quota_ids or '?'} = {err.quota_values or '?'}, retry after {err.retry_after}s)"
            )
            raise err
        if status == 503:
            logger.warning(f"⚠️ Gemini HTTP 503 ({self.model_name} overloaded)")
            raise ModelOverloadedError(f"Gemini HTTP 503 ({self.model_name})")
        if status >= 500:
            logger.warning(f"⚠️ Gemini HTTP {status}")
            raise TransientAIError(f"Gemini HTTP {status}")
        if status >= 400:
            try:
                detail = ((response.json() or {}).get("error") or {}).get("message", "")
            except Exception:
                detail = ""
            logger.error(f"❌ Gemini HTTP {status} ({self.model_name}): {detail[:200]}")
            if status == 404:
                raise ModelUnavailableError(f"{self.model_name}: HTTP 404 {detail[:150]}")
            raise AIError(f"Gemini HTTP {status}: {detail[:200]}")

        data = response.json()
        candidates = data.get("candidates") or []
        if not candidates:
            block = (data.get("promptFeedback") or {}).get("blockReason")
            raise AIError(f"Gemini returned no answer (blockReason={block})")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts)
        if not text:
            raise InvalidAIResponse(f"empty answer (finishReason={candidates[0].get('finishReason')})")
        return text

    def analyze(
        self, resume: str, context: str, job_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        שולח את נתוני המשרה ל-AI ומחזיר ניתוח התאמה מאומת (ModelAnswer), עם הציון שמחושב בקוד.
        השדות company / job_title בתוצאה הם מה ש-Gemini חילץ מהתיאור.
        """
        payload = {
            "contents": [{"parts": [{"text": build_prompt(resume, context, job_data)}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": RESPONSE_SCHEMA,
                "temperature": 0.1,
            },
        }

        last_error = None
        for attempt in range(1, VALIDATION_ATTEMPTS + 1):
            text = self._call(payload)  # 429 / 5xx / 4xx עולים ישר ל-worker
            try:
                result = build_result(
                    ModelAnswer.model_validate(json.loads(text)), context, sent_description(job_data)
                )
                result["url"] = job_data.get("url")
                result["model"] = self.model_name  # ציונים של מודלים שונים לא בהכרח ברי-השוואה
                return result
            except (json.JSONDecodeError, ValidationError) as e:
                last_error = e
                logger.warning(f"⚠️ Gemini answer failed validation (attempt {attempt}): {str(e)[:300]}")

        raise InvalidAIResponse(f"Gemini answer did not match the schema: {str(last_error)[:300]}")


# --- בלוק בדיקה להרצה ישירה ---
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("🧪 מריץ בדיקת מעבדה ל-JobAnalyzer...")

    test_resume = "מהנדס תוכנה עם 5 שנות ניסיון ב-Python ו-FastAPI."
    test_context = "מחפש משרות מרחוק (Remote) בלבד."
    test_job = {
        "url": "https://example.com/job/123",
        "full_description": "TechGlobal מחפשת Backend Developer - מפתח פייתון מנוסה לעבודה מהבית.",
    }

    try:
        final_result = JobAnalyzer().analyze(test_resume, test_context, test_job)
        print("\n✅ ניתוח בוצע בהצלחה:")
        print(json.dumps(final_result, indent=2, ensure_ascii=False))
    except Exception as e:
        print(f"❌ בדיקה נכשלה: {e}")
