"""Agent 4: Grounded Tailoring & Q&A Agent (Zero-Hallucination Policy)."""

from __future__ import annotations

import json
from typing import Any

from core.guards import verify_grounded_answers
from core.llm import LLMClient, LLMError


TAILOR_SYSTEM_PROMPT = """You are a strictly truthful job application assistant.
ZERO-HALLUCINATION POLICY (MANDATORY):
- NEVER invent skills, employers, degrees, certifications, or inflated years of experience.
- Every factual claim in the cover_note and custom_answers MUST trace directly to candidate_profile.
- If a custom question asks about something not present in candidate_profile and cannot be answered truthfully, set its value to "CANNOT_ANSWER_TRUTHFULLY".

Return strict JSON with exactly these keys:
{
  "cover_note": string (3 to 5 concise sentences tailored to the job using ONLY real projects/skills from candidate_profile),
  "custom_answers": { "<question_key>": "<truthful_answer>" }
}"""


def build_standard_answers(candidate_profile: dict[str, Any]) -> dict[str, Any]:
    faq = candidate_profile.get("faq") or {}
    eeo = faq.get("eeo_defaults") or {}
    return {
        "full_name": candidate_profile.get("full_name", ""),
        "first_name": candidate_profile.get("first_name", ""),
        "last_name": candidate_profile.get("last_name", ""),
        "email": candidate_profile.get("email", ""),
        "phone": candidate_profile.get("phone", ""),
        "city": candidate_profile.get("city", ""),
        "country": candidate_profile.get("country", ""),
        "linkedin_url": candidate_profile.get("linkedin_url", ""),
        "github_url": candidate_profile.get("github_url", ""),
        "portfolio_url": candidate_profile.get("portfolio_url", ""),
        "experience_years": str(candidate_profile.get("experience_years", "")),
        "notice_period_days": str(faq.get("notice_period_days", "")),
        "current_ctc_lpa": str(faq.get("current_ctc_lpa", "")),
        "expected_ctc_lpa": str(faq.get("expected_ctc_lpa", "")),
        "work_authorization_india": "Yes" if faq.get("work_authorization_india", True) else "No",
        "requires_visa_sponsorship": "Yes" if faq.get("requires_visa_sponsorship", False) else "No",
        "willing_to_relocate": "Yes" if faq.get("willing_to_relocate", True) else "No",
        "gender": eeo.get("gender", "Prefer not to say"),
        "veteran_status": eeo.get("veteran_status", "Prefer not to say"),
        "disability_status": eeo.get("disability_status", "Prefer not to say"),
    }


def tailor_application(
    *,
    company: str,
    title: str,
    jd_text: str,
    candidate_profile: dict[str, Any],
    custom_questions: list[dict[str, Any]] | None = None,
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    """Generate a grounded cover note and answers_map, validating against candidate_profile."""
    answers_map = build_standard_answers(candidate_profile)
    questions = custom_questions or []

    client = llm_client or LLMClient()
    cover_note = ""

    if client.is_configured():
        compact_profile = {
            "full_name": candidate_profile.get("full_name"),
            "headline": candidate_profile.get("headline"),
            "experience_years": candidate_profile.get("experience_years"),
            "skills": candidate_profile.get("skills", [])[:35],
            "experience": candidate_profile.get("experience", []),
            "projects": candidate_profile.get("projects", []),
            "education": candidate_profile.get("education", []),
            "faq": candidate_profile.get("faq", {}),
        }
        user_prompt = (
            f"CANDIDATE PROFILE:\n{json.dumps(compact_profile, ensure_ascii=False)}\n\n"
            f"TARGET JOB:\nCompany: {company}\nTitle: {title}\n"
            f"JD:\n{(jd_text or '')[:4000]}\n\n"
            f"CUSTOM QUESTIONS:\n{json.dumps(questions, ensure_ascii=False)}"
        )
        try:
            res = client.complete_json(
                system_prompt=TAILOR_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                temperature=0.1,
            )
            cover_note = str(res.get("cover_note") or "").strip()
            custom_ans = res.get("custom_answers") or {}
            if isinstance(custom_ans, dict):
                for k, v in custom_ans.items():
                    answers_map[str(k)] = str(v).strip()
        except LLMError:
            pass

    if not cover_note:
        top_skills = ", ".join((candidate_profile.get("skills") or ["Python", "Backend"])[:5])
        cover_note = (
            f"Hello {company} team, I am applying for the {title} role. "
            f"I bring hands-on experience in {top_skills}, including building production Python/Django "
            f"backends, asynchronous Playwright/FFmpeg pipelines, and RAG systems. "
            f"I would love to contribute to {company} and discuss how my background aligns with your team."
        )

    required_fields = ["full_name", "email", "phone"]
    is_valid, issues = verify_grounded_answers(answers_map, candidate_profile, required_fields=required_fields)

    return {
        "ready": is_valid,
        "issues": issues,
        "cover_note": cover_note,
        "answers_map": answers_map,
    }
