# src/models/discovery_models.py
"""
חוזה /api/discovery (T61): "משרות נבחרות" - מעקב אחרי חברות, סריקה יומית ובחירה של מעט משרות.
גם התשובות הן מודלים: ה-ref של הלוח (שמכיל את הטוקן של Comeet) ותיאורי המשרות לא יכולים לצאת בטעות.
"""
from datetime import datetime
from typing import Annotated, List, Literal, Optional

from fastapi import Path
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

INT32_MAX = 2**31 - 1
RowId = Annotated[int, Path(ge=1, le=INT32_MAX)]

MAX_COMPANIES = 60
MAX_TERMS = 30  # include / exclude, כל אחד
MAX_LOCATIONS = 20
MAX_TERM_CHARS = 60
MAX_ROLES = 20
MAX_ROLE_CHARS = 120
MAX_DAILY_LIMIT = 10
DEFAULT_DAILY_LIMIT = 5
MAX_PICKS_DAYS = 90


def _clean_list(value):
    """בלי רווחים מיותרים, ריקים וכפולים (גם ברישיות שונה). ערך שאינו רשימת טקסטים נשאר לאימות הרגיל."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return value
    unique = {}
    for text in (" ".join(v.replace("\x00", "").split()) for v in value):
        if any(c.isalnum() for c in text):
            unique.setdefault(text.casefold(), text)
    return list(unique.values())


def _texts(max_items: int, max_chars: int):
    item = Annotated[str, Field(max_length=max_chars)]
    return Annotated[List[item], BeforeValidator(_clean_list), Field(max_length=max_items)]


class DiscoverySettingsUpdate(BaseModel):
    """PUT /settings. שדה שלא נשלח לא משתנה. null -> 422. אפשר לשלוח בחזרה את settings של GET כמו שהוא."""

    enabled: bool = None
    include: _texts(MAX_TERMS, MAX_TERM_CHARS) = None
    exclude: _texts(MAX_TERMS, MAX_TERM_CHARS) = None
    locations: _texts(MAX_LOCATIONS, MAX_TERM_CHARS) = None
    allow_remote: bool = None
    daily_limit: int = Field(None, ge=1, le=MAX_DAILY_LIMIT)
    roles: _texts(MAX_ROLES, MAX_ROLE_CHARS) = None  # כותרות מתוך roles של GET /discovery


class CompanyAdd(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    url: str = Field(..., min_length=1, max_length=2048)
    name: Optional[str] = Field(None, max_length=100)


class CompanyUpdate(BaseModel):
    active: bool


class AgentApprovalRequest(BaseModel):
    approved: bool


# --- תשובות ---


class DiscoverySettings(BaseModel):
    enabled: bool
    include: List[str]
    exclude: List[str]
    locations: List[str]
    allow_remote: bool
    daily_limit: int
    roles: List[str]


class DiscoveryRole(BaseModel):
    """כיוון תפקיד מקורות החיים (role_match.RoleSuggestion), ועוד selected = נבחר לחיפוש."""

    title: str
    search_terms: List[str]
    evidence: Optional[str] = None
    why: str
    gap: Optional[str] = None
    tier: Literal["core", "adjacent", "stretch"]
    chance: int
    selected: bool


class TrackedCompany(BaseModel):
    id: int
    name: str
    platform: str
    active: bool
    open_count: Optional[int]
    matched_count: Optional[int]
    last_ok_at: Optional[datetime]
    last_error: Optional[str]


class DiscoveryRun(BaseModel):
    started_at: datetime
    finished_at: Optional[datetime]
    scanned: int
    new: int
    matched: int
    selected: int
    error: Optional[str]
    note: Optional[str]


class DiscoveryOverview(BaseModel):
    settings: DiscoverySettings
    roles: List[DiscoveryRole]
    roles_suggested_at: Optional[datetime]
    companies: List[TrackedCompany]
    max_companies: int = MAX_COMPANIES
    last_run: Optional[DiscoveryRun]
    next_run_at: Optional[datetime]
    running: bool
    blocked_by: Optional[Literal["disabled", "no_terms", "no_companies"]]
    selected_today: int


class DiscoveryRoles(BaseModel):
    roles: List[DiscoveryRole]
    roles_suggested_at: Optional[datetime]


class SuggestedCompany(BaseModel):
    name: str
    platform: str
    url: str
    jobs_count: int
    best_score: Optional[int]
    applied: bool


class StarterCompany(BaseModel):
    name: str
    platform: str
    url: str
    note: Optional[str] = None


class CompanySuggestions(BaseModel):
    from_jobs: List[SuggestedCompany]
    starter: List[StarterCompany]


class PickJob(BaseModel):
    """המשרה בצינור. השדות מ-analysis_result ריקים עד שהניתוח מסתיים, ובניתוח ישן שאין בו אותם."""

    id: int
    url: str
    status: str
    application_status: Optional[str]
    is_archived: bool
    suitability_score: Optional[int]
    provisional: bool
    recommendation: Optional[str]
    career_step: Optional[str]
    career_step_reason: Optional[str]
    salary_quote: Optional[str]
    conditions: List[str]


SkipReason = Literal["blocker", "low_chance", "low_interest", "over_limit", "unranked", "duplicate"]


class DiscoveryPick(BaseModel):
    id: int
    company_id: int
    company: str
    title: str
    location: Optional[str]
    url: str
    published_at: Optional[datetime]
    first_seen_at: datetime
    decided_at: datetime
    state: str
    skip_reason: Optional[SkipReason]
    chance: Optional[int]
    interest: Optional[int]
    career_step: Optional[str]
    reason: Optional[str]
    agent_apply_approved: bool
    job: Optional[PickJob]
