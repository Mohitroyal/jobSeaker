"""Unit tests for Agent 3 (Matcher hard filters and scoring)."""

from agents.matcher_agent import evaluate_job_match, passes_hard_filters


SAMPLE_PROFILE = {
    "full_name": "POKKALA MOHITH ROYAL",
    "experience_years": 1,
    "city": "Bangalore",
    "country": "India",
    "target_roles": ["Backend Engineer", "Python Developer", "Machine Learning Engineer"],
    "preferred_locations": ["Remote", "Bangalore", "Hyderabad"],
    "excluded_companies": ["BadCorp"],
    "excluded_keywords": ["Unpaid", "10+ years", "Staff", "Principal"],
    "skills": ["Python", "Django", "FastAPI", "PostgreSQL", "PyTorch", "Playwright"],
}


def test_hard_filters_accept_matching_role_and_location():
    ok, reason = passes_hard_filters(
        company="Acme AI",
        title="Backend Python Developer",
        location="Bengaluru, India",
        jd_text="Looking for Python and Django backend engineer.",
        candidate_profile=SAMPLE_PROFILE,
    )
    assert ok is True
    assert reason == ""


def test_hard_filters_reject_senior_and_excluded():
    ok_senior, reason_senior = passes_hard_filters(
        company="Acme AI",
        title="Staff Backend Engineer",
        location="Remote",
        jd_text="10+ years experience required.",
        candidate_profile=SAMPLE_PROFILE,
    )
    assert ok_senior is False
    assert "excluded_keyword" in reason_senior or "seniority_mismatch" in reason_senior

    ok_co, reason_co = passes_hard_filters(
        company="BadCorp India",
        title="Python Developer",
        location="Remote",
        jd_text="Python role.",
        candidate_profile=SAMPLE_PROFILE,
    )
    assert ok_co is False
    assert "excluded_company" in reason_co


def test_evaluate_job_match_deterministic_fallback():
    class DummyLLM:
        def is_configured(self) -> bool:
            return False

    res = evaluate_job_match(
        company="Acme AI",
        title="Python Backend Engineer",
        location="Remote",
        jd_text="Build REST APIs with Python, Django, PostgreSQL, and Playwright.",
        candidate_profile=SAMPLE_PROFILE,
        llm_client=DummyLLM(),
    )
    assert 0 <= res["match_score"] <= 100
    assert res["match_score"] >= 60
    assert len(res["what_this_job_is"]) == 3
