"""Unit tests for Agent 4 (Zero-hallucination grounding & verification)."""

from agents.tailor_agent import tailor_application
from core.guards import verify_grounded_answers


SAMPLE_PROFILE = {
    "full_name": "POKKALA MOHITH ROYAL",
    "first_name": "POKKALA",
    "last_name": "MOHITH ROYAL",
    "email": "mohithroyal16450@gmail.com",
    "phone": "+91 9346843889",
    "city": "Bangalore",
    "country": "India",
    "experience_years": 1,
    "skills": ["Python", "Django", "PostgreSQL", "PyTorch", "Playwright"],
    "faq": {
        "work_authorization_india": True,
        "requires_visa_sponsorship": False,
        "willing_to_relocate": True,
        "notice_period_days": 15,
        "current_ctc_lpa": "",
        "expected_ctc_lpa": "",
    },
}


def test_tailor_application_grounded_fallback():
    class DummyLLM:
        def is_configured(self) -> bool:
            return False

    res = tailor_application(
        company="ExampleTech",
        title="Backend Engineer",
        jd_text="Python, Django, PostgreSQL backend role.",
        candidate_profile=SAMPLE_PROFILE,
        llm_client=DummyLLM(),
    )
    assert res["ready"] is True
    assert res["issues"] == []
    assert "ExampleTech" in res["cover_note"]
    assert res["answers_map"]["email"] == "mohithroyal16450@gmail.com"


def test_verify_grounded_answers_catches_inflated_experience_and_placeholders():
    bad_answers = {
        "full_name": "POKKALA MOHITH ROYAL",
        "email": "mohithroyal16450@gmail.com",
        "phone": "+91 9346843889",
        "years_of_experience_python": "5 years",
        "custom_q": "CANNOT_ANSWER_TRUTHFULLY",
    }
    ok, issues = verify_grounded_answers(
        bad_answers,
        SAMPLE_PROFILE,
        required_fields=["full_name", "email", "phone"],
    )
    assert ok is False
    assert any("inflated_experience" in i for i in issues)
    assert any("ungrounded_or_placeholder" in i for i in issues)
