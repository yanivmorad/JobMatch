import json

from scraper_service.html_extract import html_to_document
from scraper_service.utils import validate_content

_LONG = "<p>" + "We are looking for an engineer with 2+ years of experience in Python and SQL. " * 10 + "</p>"


def test_main_content_without_scripts_or_navigation():
    html = f"""<html><head><meta property="og:title" content="Backend Engineer - Acme">
    <title>Careers | Acme</title><script>window.x = 1</script></head>
    <body><nav>Home About Jobs</nav><main><h1>Backend Engineer</h1>{_LONG}</main>
    <aside>Similar jobs</aside><footer>Copyright</footer></body></html>"""
    doc = html_to_document(html, "https://acme.com/jobs/1")

    assert doc.startswith("Title: Backend Engineer - Acme\n")  # og:title קודם ל-<title>
    assert "URL Source: https://acme.com/jobs/1" in doc
    assert "# Backend Engineer" in doc and "2+ years of experience" in doc
    for junk in ("window.x", "Home About Jobs", "Similar jobs", "Copyright"):
        assert junk not in doc


def test_tiny_main_falls_back_to_the_whole_body():
    """<main> שיש בו רק באנר - התיאור עצמו מחוץ לו."""
    html = f"<html><body><main><h2>Join us!</h2></main><div class='job'>{_LONG}</div></body></html>"
    assert "2+ years of experience" in html_to_document(html, "https://acme.com/j")


def test_asp_net_page_inside_a_form_is_kept():
    """ב-ASP.NET (AllJobs) כל הדף בתוך <form> - אסור לזרוק אותו."""
    html = f"<html><body><form id='aspnetForm'><div id='content'>{_LONG}</div></form></body></html>"
    assert "2+ years of experience" in html_to_document(html, "https://www.alljobs.co.il/x.aspx?JobID=1")


def test_final_url_line_only_after_a_redirect():
    html = f"<html><body>{_LONG}</body></html>"
    assert "Final URL" not in html_to_document(html, "https://acme.com/j/1", final_url="https://acme.com/j/1/")
    doc = html_to_document(html, "https://acme.com/j/1", final_url="https://acme.com/careers")
    assert "Final URL: https://acme.com/careers" in doc


# --- T48: סינון דפי זבל ---

_BRANDING = json.dumps({"themeOptions": {f"color-{i}": "experience requirements skills" for i in range(40)}})
_DESCRIPTION = "## Job Area\n\nRequirements: 2+ years of experience with C. Responsibilities: firmware. " * 4


def _ld(description, **extra):
    data = {"@context": "http://schema.org", "@type": "JobPosting", "title": "FW", "description": description, **extra}
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


def test_json_blobs_are_removed_from_the_text():
    """באג (Qualcomm): 194K תווים של JSON מיתוג בתוך <code> נשלחו ל-AI."""
    html = f"<html><body><code id='branding-data' style='display:none'>{_BRANDING}</code><main>{_LONG}</main></body></html>"
    doc = html_to_document(html, "https://acme.com/j")
    assert "themeOptions" not in doc and "2+ years of experience" in doc


def test_a_page_of_only_json_is_rejected():
    html = f"<html><head><title>Careers</title></head><body><div>{_BRANDING}</div></body></html>"
    doc = html_to_document(html, "https://acme.com/j")
    assert validate_content(doc)[0] is False


def test_job_posting_json_ld_fills_an_empty_page():
    html = f"<html><head><title>FW Intern</title>{_ld(_DESCRIPTION)}</head><body><code>{_BRANDING}</code></body></html>"
    doc = html_to_document(html, "https://careers.acme.com/j/1")
    assert "2+ years of experience with C" in doc and "themeOptions" not in doc
    assert validate_content(doc)[0] is True


def test_expired_json_ld_is_ignored():
    html = f"<html><head>{_ld(_DESCRIPTION, validThrough='2020-01-01T00:00:00')}</head><body></body></html>"
    assert "firmware" not in html_to_document(html, "https://acme.com/j")


def test_long_single_line_description_is_kept():
    line = "Requirements: experience with {templates} and [brackets]. " * 80
    doc = html_to_document(f"<html><body><main><p>{line}</p></main></body></html>", "https://acme.com/j")
    assert doc.count("Requirements: experience") == 80


def test_successfactors_job_container_wins_over_the_search_form():
    """באג (quality-ai): התיאור התחיל ב-'Search by Keyword Search by Location'."""
    html = f"""<html><body><div id="content" role="main"><div><p>Search by Keyword Search by Location</p></div>
    <div class="jobDisplayShell"><a href="javascript:alert('We do not save login credentials')">help</a>
    <span class="jobdescription">{_LONG}</span></div></div></body></html>"""
    doc = html_to_document(html, "https://careers.acme.com/job/x/1/")
    assert "Search by Keyword" not in doc and "login credentials" not in doc
    assert "2+ years of experience" in doc
