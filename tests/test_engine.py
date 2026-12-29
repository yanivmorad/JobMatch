import json
import logging

import pytest
import requests

import engine
from engine import JobAnalyzer, build_prompt

FAKE_KEY = "AIza-TEST-SECRET-123"


class _FakeResponse:
    def __init__(self, status_code: int, body: dict, url: str):
        self.status_code = status_code
        self._body = body
        self.url = url

    def raise_for_status(self):
        if self.status_code >= 400:
            # כמו requests אמיתי: הודעת השגיאה כוללת את ה-URL המלא
            raise requests.HTTPError(
                f"{self.status_code} Client Error: for url: {self.url}"
            )

    def json(self):
        return self._body


def _gemini_body(result: dict) -> dict:
    return {
        "candidates": [
            {"content": {"parts": [{"text": json.dumps(result, ensure_ascii=False)}]}}
        ]
    }


# מה שהמודל מחזיר: בלי suitability_score, שמחושב בקוד (compute_score)
VALID = {
    "company": "Acme",
    "job_title": "Data Analyst",
    "job_summary_hebrew": "סיכום",
    "mandatory_requirements": ["SQL"],
    "required_years": 1,
    "showstoppers": [],
    "gap_analysis": ["Tableau"],
    "role_category": None,
    "hard_filter_hits": [],
    "score_min": None,
    "score_max": None,
    "technical_fit": 80,
    "acceptance_probability": 55,
    "recommendation": "להגיש",
    "formatted_message": "הודעה",
}


@pytest.fixture
def analyzer(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    return JobAnalyzer()


def test_api_key_is_sent_in_header_not_in_url(analyzer, monkeypatch):
    """באג: המפתח היה ב-query string, ולכן הופיע בהודעות שגיאה ובלוגים."""
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append((url, headers))
        return _FakeResponse(200, _gemini_body(VALID), url)

    monkeypatch.setattr(engine.requests, "post", fake_post)
    analyzer.analyze("cv", "ctx", {"url": "u", "full_description": "d"})

    url, headers = calls[0]
    assert FAKE_KEY not in url
    assert "key=" not in url
    assert headers["x-goog-api-key"] == FAKE_KEY


def test_http_errors_do_not_leak_api_key(analyzer, monkeypatch, caplog):
    def fake_post(url, headers=None, json=None, timeout=None):
        return _FakeResponse(429, {}, url)

    monkeypatch.setattr(engine.requests, "post", fake_post)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(RuntimeError) as exc:
            analyzer.analyze("cv", "ctx", {"url": "u", "full_description": "d"})

    assert FAKE_KEY not in caplog.text
    assert FAKE_KEY not in str(exc.value)
    assert "429" in caplog.text  # השגיאה עצמה עדיין מתועדת


def test_model_is_configurable(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    assert "/models/gemini-3.5-flash-lite:generateContent" in JobAnalyzer().api_url


def test_model_chain_from_env(monkeypatch):
    monkeypatch.setenv("GEMINI_MODELS", " gemini-2.5-flash-lite, gemini-3.5-flash-lite ,,gemini-2.5-flash-lite")
    monkeypatch.setenv("GEMINI_MODEL", "ignored-when-chain-set")
    assert engine.configured_models() == ["gemini-2.5-flash-lite", "gemini-3.5-flash-lite"]
    monkeypatch.delenv("GEMINI_MODELS")
    assert engine.configured_models() == ["ignored-when-chain-set"]


def test_result_records_which_model_analyzed(analyzer, monkeypatch):
    monkeypatch.setattr(
        engine.requests, "post", lambda url, headers=None, json=None, timeout=None: _FakeResponse(200, _gemini_body(VALID), url)
    )
    assert analyzer.analyze("cv", "ctx", {"url": "u", "full_description": "d"})["model"] == engine.DEFAULT_MODEL


def test_empty_model_env_falls_back_to_default(monkeypatch):
    """שורה ריקה GEMINI_MODEL= ב-.env (כמו ב-.env.example) לא אמורה לשבור את ה-URL."""
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    monkeypatch.setenv("GEMINI_MODEL", "")
    assert f"/models/{engine.DEFAULT_MODEL}:generateContent" in JobAnalyzer().api_url


def test_prompt_has_no_hardcoded_candidate_name():
    """באג: השם 'יניב' היה כתוב בתוך הפרומפט."""
    prompt = build_prompt("cv", "ctx", {"full_description": "d"})
    assert "יניב" not in prompt


def test_prompt_asks_to_extract_company_and_title_from_description():
    """באג: הפרומפט ביקש להחזיר את הערך הגולמי ('Unknown') במקום לחלץ מהתיאור."""
    prompt = build_prompt(
        "cv",
        "ctx",
        {"full_description": "d", "company": "Unknown", "job_title": "https://x.com/job"},
    )
    assert '"company": "Unknown"' not in prompt
    assert "https://x.com/job" not in prompt
    assert "פרטים ידועים" not in prompt  # placeholders לא נשלחים כרמז


def test_prompt_passes_manual_company_as_hint():
    prompt = build_prompt(
        "cv", "ctx", {"full_description": "d", "company": "Wix", "job_title": "Backend"}
    )
    assert "חברה: Wix" in prompt
    assert "תפקיד: Backend" in prompt


# --- שלב 4/5: סכמה, retry ושגיאות מסווגות ---

from engine import AIError, InvalidAIResponse, RateLimitError, TransientAIError


class _Resp(_FakeResponse):
    def __init__(self, status_code, body, headers=None):
        super().__init__(status_code, body, "https://generativelanguage.googleapis.com/x")
        self.headers = headers or {}


def _sequence(monkeypatch, *responses):
    """fake requests.post שמחזיר את התשובות לפי הסדר (Exception = נזרק)."""
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json)
        r = responses[len(calls) - 1]
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(engine.requests, "post", fake_post)
    return calls


_JOB = {"url": "https://jobs.example/1", "full_description": "Data Analyst. Requirements: SQL. Experience: 2 years."}


def test_valid_answer_is_returned_with_all_fields(analyzer, monkeypatch):
    _sequence(monkeypatch, _Resp(200, _gemini_body(VALID)))
    result = analyzer.analyze("cv", "ctx", _JOB)
    assert result["url"] == _JOB["url"]
    assert {k: result[k] for k in VALID} == VALID


def test_request_uses_structured_output_schema(analyzer, monkeypatch):
    calls = _sequence(monkeypatch, _Resp(200, _gemini_body(VALID)))
    analyzer.analyze("cv", "ctx", _JOB)
    config = calls[0]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert set(config["responseSchema"]["required"]) >= {"company", "job_title", "technical_fit", "recommendation"}


def test_missing_field_is_retried_then_succeeds(analyzer, monkeypatch):
    partial = {k: v for k, v in VALID.items() if k != "job_title"}
    calls = _sequence(monkeypatch, _Resp(200, _gemini_body(partial)), _Resp(200, _gemini_body(VALID)))
    assert analyzer.analyze("cv", "ctx", _JOB)["job_title"] == "Data Analyst"
    assert len(calls) == 2


def test_broken_json_twice_raises_invalid_response(analyzer, monkeypatch):
    broken = {"candidates": [{"content": {"parts": [{"text": "{not json"}]}}]}
    _sequence(monkeypatch, _Resp(200, broken), _Resp(200, broken))
    with pytest.raises(InvalidAIResponse):
        analyzer.analyze("cv", "ctx", _JOB)


def test_score_out_of_range_is_rejected(analyzer, monkeypatch):
    bad = {**VALID, "technical_fit": 140}
    _sequence(monkeypatch, _Resp(200, _gemini_body(bad)), _Resp(200, _gemini_body(bad)))
    with pytest.raises(InvalidAIResponse):
        analyzer.analyze("cv", "ctx", _JOB)


def test_recommendation_variants_are_normalized(analyzer, monkeypatch):
    _sequence(monkeypatch, _Resp(200, _gemini_body({**VALID, "recommendation": "לא כדאי להגיש."})))
    assert analyzer.analyze("cv", "ctx", _JOB)["recommendation"] == "לא להגיש"


def test_429_per_day_quota_is_parsed(analyzer, monkeypatch):
    body = {
        "error": {
            "code": 429,
            "status": "RESOURCE_EXHAUSTED",
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "20"}],
                },
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "39s"},
            ],
        }
    }
    calls = _sequence(monkeypatch, _Resp(429, body))
    with pytest.raises(RateLimitError) as err:
        analyzer.analyze("cv", "ctx", _JOB)
    assert err.value.retry_after == 39
    assert err.value.per_day is True
    assert err.value.quota_values == ["20"]
    assert len(calls) == 1  # 429 לא נשלח שוב בתוך המנוע - ה-worker מחכה ומחזיר לתור


def test_429_per_minute_uses_retry_after_header(analyzer, monkeypatch):
    body = {"error": {"details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                                   "violations": [{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]}]}}
    _sequence(monkeypatch, _Resp(429, body, headers={"Retry-After": "7"}))
    with pytest.raises(RateLimitError) as err:
        analyzer.analyze("cv", "ctx", _JOB)
    assert err.value.retry_after == 7 and err.value.per_day is False


@pytest.mark.parametrize(
    "response, error",
    [
        (_Resp(503, {}), TransientAIError),
        (requests.ConnectionError("down"), TransientAIError),
        (requests.Timeout("slow"), TransientAIError),
        (_Resp(400, {"error": {"message": "API key not valid"}}), AIError),
    ],
)
def test_errors_are_classified(analyzer, monkeypatch, response, error):
    _sequence(monkeypatch, response)
    with pytest.raises(error) as err:
        analyzer.analyze("cv", "ctx", _JOB)
    if error is AIError:
        assert not isinstance(err.value, TransientAIError)
    assert FAKE_KEY not in str(err.value)


def test_long_description_is_condensed_before_sending(analyzer, monkeypatch):
    monkeypatch.setenv("MAX_DESCRIPTION_CHARS", "3000")
    nav = "\n".join(f"[Menu item {i}](https://site/{i})" for i in range(400))
    body = "## Requirements\n" + "\n".join(f"- 3 years of experience with tool {i}" for i in range(40))
    calls = _sequence(monkeypatch, _Resp(200, _gemini_body(VALID)))
    analyzer.analyze("cv", "ctx", {"url": "u", "full_description": nav + "\n\n" + body})
    prompt = calls[0]["contents"][0]["parts"][0]["text"]
    assert "experience with tool 39" in prompt
    assert "https://site/" not in prompt
    template = build_prompt("cv", "ctx", {"full_description": ""})
    assert len(prompt) < len(template) + 3000 + 50  # תבנית הפרומפט + תיאור מקוצר + הסימון שהוא קוצר


def test_removed_model_404_is_its_own_error(analyzer, monkeypatch):
    from engine import ModelUnavailableError

    _sequence(monkeypatch, _Resp(404, {"error": {"message": "models/x is not found for API version v1beta"}}))
    with pytest.raises(ModelUnavailableError):
        analyzer.analyze("cv", "ctx", _JOB)


def test_default_is_a_model_chain(monkeypatch):
    monkeypatch.delenv("GEMINI_MODELS", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert engine.configured_models() == list(engine.DEFAULT_MODELS)
    assert len(engine.DEFAULT_MODELS) >= 2


def test_prompt_lets_the_personal_context_rules_win():
    prompt = build_prompt("cv", "Hard filters: reject student positions", {"full_description": "d"})
    assert "גוברים על ההוראות הכלליות" in prompt


def test_prompt_lets_the_ai_take_the_company_from_an_application_email():
    """HireMeTech מסתיר את שם החברה, אבל בתיאור יש לפעמים מייל להגשה (jobs@giv-solutions.com)."""
    prompt = build_prompt("cv", "ctx", {"full_description": "d"})
    assert "jobs@acme-tech.com -> Acme Tech" in prompt
    assert "אל תמציא" in prompt


def test_known_title_asks_to_focus_on_that_job_in_a_multi_job_page():
    prompt = build_prompt(
        "cv", "ctx", {"full_description": "Open positions: QA, DevOps", "job_title": "JUNIOR QA ENGINEER"}
    )
    assert "תפקיד: JUNIOR QA ENGINEER" in prompt
    assert "נתח רק את המשרה שתואמת" in prompt


def test_no_focus_instruction_without_a_known_title():
    prompt = build_prompt("cv", "ctx", {"full_description": "d", "company": "Acme", "job_title": "https://x.com/j"})
    assert "חברה: Acme" in prompt
    assert "נתח רק את המשרה שתואמת" not in prompt


# --- T49: ניתוח קודם, ציון אחד שמחושב בקוד ---


def _answer(analyzer, monkeypatch, **fields):
    _sequence(monkeypatch, _Resp(200, _gemini_body({**VALID, **fields})))
    return analyzer.analyze("cv", "ctx", _JOB)


def test_schema_asks_for_facts_then_rules_then_scores():
    """באג: הציון היה לפני החוסמים, כלומר המודל נתן ציון לפני הנימוק."""
    order = engine.RESPONSE_SCHEMA["propertyOrdering"]
    assert set(order) == set(engine.RESPONSE_SCHEMA["properties"]) == set(engine.RESPONSE_SCHEMA["required"])
    facts = ["mandatory_requirements", "required_years", "showstoppers", "gap_analysis"]
    rules = ["role_category", "hard_filter_hits", "score_min", "score_max"]
    scores = ["technical_fit", "acceptance_probability", "recommendation"]
    assert max(map(order.index, facts)) < min(map(order.index, rules))
    assert max(map(order.index, rules)) < min(map(order.index, scores))
    assert "suitability_score" not in order  # מחושב בקוד, לא אצל המודל


def test_prompt_field_order_matches_the_schema():
    prompt = build_prompt("cv", "ctx", {"full_description": "d"})
    positions = [prompt.index(f'"{name}":') for name in engine.RESPONSE_SCHEMA["propertyOrdering"]]
    assert positions == sorted(positions)


def test_score_combines_fit_and_chance():
    """באג: הציון שהוצג היה ההתאמה הטכנית בלבד, בלי הסיכוי להתקבל."""
    assert engine.compute_score(90, 90) == 90
    assert engine.compute_score(90, 20) == 62  # 0.6 * 90 + 0.4 * 20
    assert engine.compute_score(85, 40) < engine.compute_score(85, 80)


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        (dict(score_min=60, score_max=74), 74),  # הטווח שההקשר קובע לסוג התפקיד
        (dict(score_max=74), 74),
        (dict(hard_filter_hits=["student position"]), 59),  # כלל קשיח שהופר
        (dict(hard_filter_hits=["x"], score_min=75, score_max=89), 59),
        (dict(hard_filter_hits=["x"], score_max=40), 40),
        (dict(recommendation="לא להגיש"), 79),
        (dict(), 90),
    ],
)
def test_high_score_is_capped_by_the_rules(kwargs, expected):
    assert engine.compute_score(90, 90, **kwargs) == expected


def test_low_score_is_raised_to_the_minimum_only_when_nothing_is_against_it():
    assert engine.compute_score(50, 50, score_min=60, score_max=74) == 60
    assert engine.compute_score(50, 50, ["x"], score_min=60, score_max=74) == 50
    assert engine.compute_score(50, 50, score_min=60, score_max=74, recommendation="לא להגיש") == 50


def test_minimum_never_lifts_a_job_over_the_ready_threshold():
    """טווח שמתחיל מעל הסף לא הופך משרה בינונית ל"מוכנה להגשה"."""
    assert engine.compute_score(60, 60, score_min=90, score_max=100) == engine.READY_SCORE
    assert engine.compute_score(95, 95, score_min=90, score_max=100) == 95


def test_analyze_returns_the_computed_score_and_the_contract_fields(analyzer, monkeypatch):
    result = _answer(analyzer, monkeypatch, technical_fit=85, acceptance_probability=80, score_min=60, score_max=74)
    assert result["suitability_score"] == 74
    assert result["technical_fit"] == 85 and result["acceptance_probability"] == 80
    assert result["hard_filter_hits"] == []
    assert result["provisional"] is False and result["second_check"] is None
    assert result["ready_to_apply"] is False


def test_recommendation_follows_a_low_score(analyzer, monkeypatch):
    result = _answer(analyzer, monkeypatch, technical_fit=90, acceptance_probability=90, hard_filter_hits=["תואר חובה"])
    assert result["suitability_score"] == 59 and result["recommendation"] == "לא להגיש"
    assert result["hard_filter_hits"] == ["תואר חובה"]


def test_empty_hard_filter_placeholders_are_not_hits(analyzer, monkeypatch):
    result = _answer(analyzer, monkeypatch, hard_filter_hits=["אין", " none ", "", "N/A"])
    assert result["hard_filter_hits"] == []


def test_reversed_score_range_is_swapped(analyzer, monkeypatch):
    result = _answer(analyzer, monkeypatch, technical_fit=95, acceptance_probability=95, score_min=74, score_max=60)
    assert result["suitability_score"] == 74


@pytest.mark.parametrize(
    "quote, expected",
    [
        ("type b (score 60-74): office roles", 60),  # ציטוט מההקשר
        ("Type A: field roles (60-74)", 50),  # המודל הצמיד לסוג א' טווח של סוג ב'
        (None, 50),
    ],
)
def test_minimum_counts_only_when_the_category_is_quoted_from_the_context(quote, expected):
    """באג (compare_scoring): המודל המציא טווח לקטגוריה שאין לה טווח, והציון עלה ב-9 נקודות."""
    context = "- Type A: field roles.\n- Type B (Score 60-74): Office roles - only in large firms."
    answer = engine.ModelAnswer.model_validate({
        **VALID, "technical_fit": 50, "acceptance_probability": 50,
        "role_category": quote, "score_min": 60, "score_max": 74,
    })
    assert engine.build_result(answer, context)["suitability_score"] == expected


READY = {
    "suitability_score": 85, "recommendation": "להגיש", "hard_filter_hits": [], "provisional": False,
    "second_check": {"model": "m", "score": 88, "gap": 3},
}


@pytest.mark.parametrize(
    "change, expected",
    [
        ({}, True),
        ({"suitability_score": 81}, True),
        ({"suitability_score": 80}, False),  # מעל 80, לא 80
        ({"recommendation": "לא להגיש"}, False),
        ({"hard_filter_hits": ["x"]}, False),
        ({"provisional": True}, False),
        ({"second_check": None}, False),
        ({"second_check": {"model": "m", "score": 95, "gap": 10}}, True),
        ({"second_check": {"model": "m", "score": 96, "gap": 11}}, False),
    ],
)
def test_ready_to_apply(change, expected):
    assert engine.is_ready_to_apply({**READY, **change}) is expected


def test_ready_to_apply_is_false_for_an_old_analysis():
    """ניתוח ישן ב-DB, בלי השדות החדשים."""
    assert engine.is_ready_to_apply({"suitability_score": 95, "recommendation": "להגיש"}) is False


@pytest.mark.parametrize("first, second, expected, gap", [(90, 85, 85, 5), (85, 90, 85, 5), (90, 90, 90, 0)])
def test_merge_second_check_keeps_the_lower_analysis(first, second, expected, gap):
    base = {"recommendation": "להגיש", "hard_filter_hits": [], "provisional": False, "second_check": None}
    a = {**base, "suitability_score": first, "model": "m1", "showstoppers": ["a"]}
    b = {**base, "suitability_score": second, "model": "m2", "showstoppers": ["b"]}
    result = engine.merge_second_check(a, b)
    assert result["suitability_score"] == expected
    assert result["showstoppers"] == (["b"] if second < first else ["a"])
    assert result["second_check"] == {"model": "m2", "score": second, "gap": gap}
    assert result["ready_to_apply"] is True


# --- T64: השכר, התנאים והצעד בקריירה, לעומת מה שיש למועמד היום ---

MARKET = {
    "salary_quote": "20,000-25,000 ₪", "conditions": ["היברידי", "רכב"],
    "career_step": "upgrade", "career_step_reason": "ניהול צוות, לעומת תפקיד בלי ניהול היום",
}
NO_MARKET = {"salary_quote": None, "conditions": [], "career_step": "unclear", "career_step_reason": None}
PAID_JOB = {"url": "u", "full_description": 'דרוש/ה מנהל/ת לקוחות. שכר: 20,000-25,000 ₪ לחודש. היברידי, רכב.'}


def _market(result):
    return {k: result[k] for k in NO_MARKET}


def test_market_fields_are_returned_with_the_analysis(analyzer, monkeypatch):
    calls = _sequence(monkeypatch, _Resp(200, _gemini_body({**VALID, **MARKET})))
    assert _market(analyzer.analyze("cv", "ctx", PAID_JOB)) == MARKET
    assert len(calls) == 1


@pytest.mark.parametrize("description, quote", [
    ("Salary: 20,000 - 25,000 ₪ per month", "20,000-25,000 ₪"),  # רווחים וסוג המקף לא חשובים
    ("שכר 15–18 אלף ₪ + בונוס", "15-18 אלף ₪"),
    ("Base salary $120K–$150K plus equity", "$120K-$150K"),
    ("השכר: עד 18.5K ברוטו", "עד 18.5K"),
    ('שכר של 45 ש"ח לשעה', "45 ש״ח לשעה"),
    ("**€60.000** per year", "€60.000 per year"),
])
def test_salary_written_in_the_job_is_kept(description, quote):
    assert engine.verified_salary(quote, description) == quote


@pytest.mark.parametrize("description, quote", [
    ("דרוש/ה מנהל/ת לקוחות. שכר תחרותי.", "20,000-25,000 ₪"),  # הערכה של המודל
    ("דרוש/ה מנהל/ת לקוחות. שכר תחרותי.", "שכר תחרותי"),  # כתוב, אבל אין מספר
    ("שכר 20,000-25,000 ₪", "20,000-30,000 ₪"),  # קצה הטווח הומצא
    ("שכר עד 18,500 ₪", "עד 18"),  # מספר שנחתך
    ("Raised $15,000,000 last year", "$15,000"),
    ("Salary: 120K ₪", "$120K"),  # מטבע אחר
    ("שכר 15K", "שכר 15"),  # בלי ה-K
    ("שכר 15-18 אלף", "15,000-18,000"),  # המודל חישב במקום לצטט
    ("", "20,000 ₪"),
    ("שכר 20,000 ₪", None),
    ("שכר 20,000 ₪", ""),
])
def test_salary_that_is_not_written_like_that_is_dropped(description, quote):
    assert engine.verified_salary(quote, description) is None


def test_salary_is_checked_against_the_description_that_was_sent(analyzer, monkeypatch):
    """שכר מרעש שנחתך לפני השליחה (באנר, משרות דומות) לא הגיע למודל, ולכן הוא לא ציטוט."""
    monkeypatch.setenv("MAX_DESCRIPTION_CHARS", "3000")
    noise = "משרה אחרת בשכר 20,000-25,000 ₪\n" + "\n".join(f"תפריט {i} " + "א" * 60 for i in range(200))
    body = "\n".join(f"Requirements: {i} years of experience" for i in range(1, 40))
    job = {"url": "u", "full_description": f"{noise}\n{body}"}
    assert "20,000-25,000 ₪" not in engine.sent_description(job)
    _sequence(monkeypatch, _Resp(200, _gemini_body({**VALID, **MARKET})))
    assert analyzer.analyze("cv", "ctx", job)["salary_quote"] is None


@pytest.mark.parametrize("broken, expected", [
    ({"salary_quote": 25000}, {"salary_quote": None}),
    ({"salary_quote": "לא רלוונטי"}, {"salary_quote": None}),
    ({"conditions": "היברידי"}, {"conditions": []}),
    ({"conditions": None}, {"conditions": []}),
    ({"conditions": ["רכב", 5, None, "", "אין", "רכב"]}, {"conditions": ["רכב"]}),
    ({"conditions": [f"תנאי {i}" for i in range(9)]}, {"conditions": [f"תנאי {i}" for i in range(6)]}),
    ({"career_step": "promotion"}, {"career_step": "unclear"}),
    ({"career_step": None}, {"career_step": "unclear"}),
    ({"career_step": ["upgrade"]}, {"career_step": "unclear"}),
    ({"career_step": " Step-Down "}, {"career_step": "step_down"}),
    ({"career_step_reason": {"a": 1}}, {"career_step_reason": None}),
])
def test_a_broken_market_field_does_not_fail_or_repeat_the_analysis(analyzer, monkeypatch, broken, expected):
    calls = _sequence(monkeypatch, _Resp(200, _gemini_body({**VALID, **MARKET, **broken})))
    result = analyzer.analyze("cv", "ctx", PAID_JOB)
    assert _market(result) == {**MARKET, **expected}
    assert {k: result[k] for k in VALID} == VALID
    assert len(calls) == 1


SCORE_CASES = [
    {},
    {"technical_fit": 95, "acceptance_probability": 90},
    {"hard_filter_hits": ["תואר חובה"], "technical_fit": 90},
    {"score_min": 60, "score_max": 74, "technical_fit": 90, "acceptance_probability": 90},
    {"recommendation": "לא להגיש", "technical_fit": 95, "acceptance_probability": 95},
    {"technical_fit": 10, "acceptance_probability": 5},
]


@pytest.mark.parametrize("case", SCORE_CASES)
@pytest.mark.parametrize("step", engine.CAREER_STEPS)
def test_market_fields_do_not_change_the_score_or_anything_else(case, step):
    """אותה תשובת מודל, עם השדות החדשים ובלעדיהם."""
    def built(**fields):
        return engine.build_result(engine.ModelAnswer.model_validate({**VALID, **case, **fields}), "ctx", "d")

    old, new = built(), built(**{**MARKET, "career_step": step})
    assert new["suitability_score"] == old["suitability_score"]
    assert {k: v for k, v in new.items() if k not in MARKET} == {k: v for k, v in old.items() if k not in MARKET}
    assert _market(old) == NO_MARKET


def test_market_fields_come_after_everything_else_in_the_answer():
    order = engine.RESPONSE_SCHEMA["propertyOrdering"]
    assert order[-4:] == list(MARKET)
    assert max(map(order.index, ("technical_fit", "acceptance_probability", "recommendation"))) < len(order) - 4


def test_old_analysis_without_market_fields_still_works():
    """ניתוח מלפני T64 ששמור ב-DB."""
    old = {k: v for k, v in READY.items() if k != "second_check"}
    assert engine.is_ready_to_apply({**READY, **MARKET}) is engine.is_ready_to_apply(READY) is True
    merged = engine.merge_second_check({**old, "model": "m1"}, {**old, **MARKET, "suitability_score": 90, "model": "m2"})
    assert merged["suitability_score"] == 85 and "career_step" not in merged


@pytest.mark.parametrize("first, second, step", [(90, 85, "parallel"), (85, 90, "upgrade")])
def test_second_check_keeps_the_market_fields_of_the_analysis_it_keeps(first, second, step):
    a = {**READY, **MARKET, "suitability_score": first}
    b = {**READY, **MARKET, "suitability_score": second, "career_step": "parallel", "salary_quote": None, "conditions": []}
    kept = b if step == "parallel" else a
    assert _market(engine.merge_second_check(a, b)) == _market(kept)
