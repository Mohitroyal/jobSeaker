"""Agent 3: Verification, Match & Eligibility Judge Agent."""

from __future__ import annotations

import json
import re
from typing import Any

from core.llm import LLMClient, LLMError


MATCHER_SYSTEM_PROMPT = """You are a strict technical recruiting evaluator.
Compare the candidate's verified profile against the job description.
Be realistic and conservative. Do NOT assume skills not present in candidate_profile.
Return strict JSON with exactly these keys:
{
  "match_score": integer (0 to 100),
  "eligible": boolean (false if hard experience/degree/location/visa blocker exists),
  "what_this_job_is": [string, string, string],
  "why_candidate_matches": [string, string],
  "gaps_or_warnings": [string]
}"""


def passes_hard_filters(
    *,
    company: str,
    title: str,
    location: str,
    jd_text: str,
    candidate_profile: dict[str, Any],
) -> tuple[bool, str]:
    """Fast deterministic pre-LLM filter for company/keyword exclusions, role fit, and location."""
    company_l = (company or "").lower()
    title_l = (title or "").lower()
    loc_l = (location or "").lower()
    jd_l = (jd_text or "").lower()

    for ex_co in candidate_profile.get("excluded_companies", []) or []:
        if ex_co and ex_co.lower() in company_l:
            return False, f"excluded_company:{ex_co}"

    for kw in candidate_profile.get("excluded_keywords", []) or []:
        kw_l = (kw or "").lower()
        if kw_l and (kw_l in title_l or kw_l in jd_l):
            return False, f"excluded_keyword:{kw}"

    # Seniority guard if candidate has <= 2 years experience
    exp_years = float(candidate_profile.get("experience_years", 1) or 1)
    if exp_years <= 2.5:
        for senior_word in ("staff ", "principal ", "director", "vp ", "head of", "lead ", "manager", "sr. "):
            if senior_word in title_l:
                return False, f"seniority_mismatch:{senior_word.strip()}"

    # Role relevance: at least one target role word or core tech keyword in title
    target_roles = candidate_profile.get("target_roles", []) or []
    role_tokens = {
        tok
        for role in target_roles
        for tok in re.findall(r"[a-z0-9]+", role.lower())
        if len(tok) > 2 and tok not in {"engineer", "developer", "stack"}
    }
    generic_dev_tokens = {"backend", "python", "django", "fastapi", "ml", "machine", "learning", "ai", "software", "full", "fullstack", "api", "data"}
    allowed_tokens = role_tokens | generic_dev_tokens
    title_tokens = set(re.findall(r"[a-z0-9]+", title_l))
    if not (title_tokens & allowed_tokens):
        return False, "title_not_in_target_domain"

    # Location check
    preferred_locs = [str(x).lower() for x in (candidate_profile.get("preferred_locations") or []) if x]
    if preferred_locs and loc_l:
        norm_loc = loc_l.replace("bengaluru", "bangalore")
        norm_prefs = [p.replace("bengaluru", "bangalore") for p in preferred_locs]
        country = str(candidate_profile.get("country", "")).lower()
        if country and country not in norm_loc:
            us_only_markers = ("us-remote", "us remote", "remote in us", "remote in the us", "remote in canada", "united states only")
            if any(m in norm_loc for m in us_only_markers):
                return False, f"country_restricted_remote:{location}"
        remote_aliases = ("remote", "anywhere", "worldwide", "global", "work from home", "wfh")
        allows_remote = "remote" in norm_prefs and any(alias in norm_loc for alias in remote_aliases)
        if not allows_remote and not any(p in norm_loc for p in norm_prefs) and (not country or country not in norm_loc):
            return False, f"location_mismatch:{location}"

    return True, ""


def _deterministic_match_fallback(
    *,
    title: str,
    jd_text: str,
    candidate_profile: dict[str, Any],
) -> dict[str, Any]:
    raw_skills = [str(s).lower() for s in (candidate_profile.get("skills") or []) if s]
    skill_tokens: set[str] = set()
    for s in raw_skills:
        for tok in re.split(r"[,/()]+", s):
            cleaned = tok.strip()
            if len(cleaned) >= 2:
                skill_tokens.add(cleaned)

    jd_l = f"{title} {jd_text}".lower()
    title_l = (title or "").lower()
    matched = [s for s in sorted(skill_tokens) if re.search(rf"\b{re.escape(s)}\b", jd_l)]

    title_bonus = 20 if any(k in title_l for k in ("backend", "python", "django", "fastapi", "machine learning", "ml", "full stack", "software engineer")) else 0
    score = min(92, 45 + title_bonus + len(matched) * 5)
    return {
        "match_score": score,
        "eligible": True,
        "what_this_job_is": [
            f"Role: {title}",
            f"Key overlapping keywords: {', '.join(matched[:5]) or 'General software engineering'}",
            "Evaluated using deterministic keyword fallback (LLM unavailable).",
        ],
        "why_candidate_matches": [
            f"Matched skills from resume: {', '.join(matched[:4]) or 'Python/Backend'}",
            f"Candidate has {candidate_profile.get('experience_years', 1)} year(s) of experience.",
        ],
        "gaps_or_warnings": ["LLM scoring unavailable; fallback keyword score used."],
    }


def evaluate_job_match(
    *,
    company: str,
    title: str,
    location: str,
    jd_text: str,
    candidate_profile: dict[str, Any],
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    """Score job 0-100 against candidate_profile and produce a 3-bullet 'what this job is' brief."""
    client = llm_client or LLMClient()
    if not client.is_configured():
        return _deterministic_match_fallback(title=title, jd_text=jd_text, candidate_profile=candidate_profile)

    compact_profile = {
        "headline": candidate_profile.get("headline"),
        "experience_years": candidate_profile.get("experience_years"),
        "city": candidate_profile.get("city"),
        "country": candidate_profile.get("country"),
        "skills": candidate_profile.get("skills", [])[:40],
        "experience": candidate_profile.get("experience", []),
        "projects": candidate_profile.get("projects", []),
        "education": candidate_profile.get("education", []),
        "faq": candidate_profile.get("faq", {}),
    }

    user_prompt = (
        f"CANDIDATE PROFILE:\n{json.dumps(compact_profile, ensure_ascii=False)}\n\n"
        f"JOB:\nCompany: {company}\nTitle: {title}\nLocation: {location}\n"
        f"Description:\n{(jd_text or '')[:6000]}"
    )

    try:
        res = client.complete_json(
            system_prompt=MATCHER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.1,
        )
        return {
            "match_score": max(0, min(100, int(res.get("match_score", 0)))),
            "eligible": bool(res.get("eligible", False)),
            "what_this_job_is": list(res.get("what_this_job_is") or [])[:3],
            "why_candidate_matches": list(res.get("why_candidate_matches") or [])[:2],
            "gaps_or_warnings": list(res.get("gaps_or_warnings") or []),
        }
    except (LLMError, ValueError, TypeError):
        return _deterministic_match_fallback(title=title, jd_text=jd_text, candidate_profile=candidate_profile)
