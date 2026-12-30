"""Agent 1: Profile & Resume Grounding Agent.

Extracts verified facts from the candidate's master resume PDF/DOCX and merges
them with inputs/profile.yaml into data/candidate_profile.json.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml
from pypdf import PdfReader

from core.llm import LLMClient, LLMError


PROFILE_EXTRACTION_SYSTEM_PROMPT = """You are a strict resume fact-extraction agent.
Extract ONLY facts explicitly stated in the provided resume text.
NEVER invent skills, years of experience, companies, degrees, or metrics.
Return strict JSON with keys:
{
  "name": string,
  "headline": string,
  "email": string,
  "phone": string,
  "location": string,
  "summary": string,
  "skills": [string],
  "experience": [{"company": string, "role": string, "dates": string, "highlights": [string]}],
  "projects": [{"name": string, "dates": string, "highlights": [string]}],
  "education": [{"institution": string, "degree": string, "dates": string}],
  "certifications": [string]
}"""


def find_resume_path(inputs_dir: str | Path = "inputs") -> Path:
    base = Path(inputs_dir)
    preferred = base / "resume.pdf"
    if preferred.exists():
        return preferred
    pdfs = sorted(base.glob("*.pdf"))
    if pdfs:
        return pdfs[0]
    docxs = sorted(base.glob("*.docx"))
    if docxs:
        return docxs[0]
    raise FileNotFoundError(f"No resume PDF or DOCX found in {base.resolve()}")


def extract_resume_text(resume_path: str | Path) -> str:
    path = Path(resume_path)
    if path.suffix.lower() == ".pdf":
        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages).strip()
    if path.suffix.lower() == ".docx":
        import docx  # local import so optional dependency doesn't block PDF users

        doc = docx.Document(str(path))
        return "\n".join(p.text for p in doc.paragraphs).strip()
    raise ValueError(f"Unsupported resume format: {path.suffix}")


def _deterministic_parse_resume(text: str) -> dict[str, Any]:
    """Fallback parser when LLM is unavailable or offline."""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines() if ln.strip()]
    email_match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    phone_match = re.search(r"(\+?\d[\d\s\-]{8,15}\d)", text)

    skills: list[str] = []
    in_skills = False
    for ln in lines:
        upper = ln.upper()
        if "CORE SKILLS" in upper or upper == "SKILLS":
            in_skills = True
            continue
        if in_skills and any(
            upper.startswith(sec) for sec in ("INTERNSHIP", "EXPERIENCE", "PROJECTS", "EDUCATION", "CERTIFICATIONS")
        ):
            in_skills = False
            continue
        if in_skills:
            for chunk in re.split(r"[●•]", ln):
                cleaned = chunk.strip()
                if not cleaned:
                    continue
                if ":" in cleaned:
                    cleaned = cleaned.split(":", 1)[1]
                for item in cleaned.split(","):
                    tok = item.strip()
                    if tok and len(tok) < 60:
                        skills.append(tok)

    return {
        "name": lines[0] if lines else "",
        "headline": lines[1] if len(lines) > 1 else "",
        "email": email_match.group(0) if email_match else "",
        "phone": phone_match.group(1).strip() if phone_match else "",
        "location": "",
        "summary": "",
        "skills": list(dict.fromkeys(skills)),
        "experience": [],
        "projects": [],
        "education": [],
        "certifications": [],
    }


def build_candidate_profile(
    *,
    inputs_dir: str | Path = "inputs",
    output_path: str | Path = "data/candidate_profile.json",
    llm_client: LLMClient | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Parse resume + profile.yaml and write data/candidate_profile.json."""
    inputs = Path(inputs_dir)
    resume_path = find_resume_path(inputs)
    resume_text = extract_resume_text(resume_path)

    profile_yaml_path = inputs / "profile.yaml"
    profile_cfg: dict[str, Any] = {}
    if profile_yaml_path.exists():
        profile_cfg = yaml.safe_load(profile_yaml_path.read_text(encoding="utf-8")) or {}

    parsed_resume: dict[str, Any] | None = None
    client = llm_client or LLMClient()
    if use_llm and client.is_configured():
        try:
            parsed_resume = client.complete_json(
                system_prompt=PROFILE_EXTRACTION_SYSTEM_PROMPT,
                user_prompt=f"RESUME TEXT:\n{resume_text}",
                temperature=0.0,
            )
        except LLMError:
            parsed_resume = None

    if parsed_resume is None:
        parsed_resume = _deterministic_parse_resume(resume_text)

    full_name = profile_cfg.get("full_name") or parsed_resume.get("name") or ""
    name_parts = full_name.split()
    first_name = name_parts[0] if name_parts else ""
    last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""

    candidate_profile: dict[str, Any] = {
        "resume_path": str(resume_path),
        "full_name": full_name,
        "first_name": first_name,
        "last_name": last_name,
        "headline": parsed_resume.get("headline", ""),
        "email": profile_cfg.get("email") or parsed_resume.get("email") or "",
        "phone": profile_cfg.get("phone") or parsed_resume.get("phone") or "",
        "city": profile_cfg.get("city") or parsed_resume.get("location") or "",
        "country": profile_cfg.get("country", "India"),
        "linkedin_url": profile_cfg.get("linkedin_url", ""),
        "github_url": profile_cfg.get("github_url", ""),
        "portfolio_url": profile_cfg.get("portfolio_url", ""),
        "summary": parsed_resume.get("summary", ""),
        "skills": parsed_resume.get("skills", []),
        "experience": parsed_resume.get("experience", []),
        "projects": parsed_resume.get("projects", []),
        "education": parsed_resume.get("education", []),
        "certifications": parsed_resume.get("certifications", []),
        "experience_years": profile_cfg.get("experience_years", 1),
        "target_roles": profile_cfg.get("target_roles", []),
        "preferred_locations": profile_cfg.get("preferred_locations", []),
        "excluded_companies": profile_cfg.get("excluded_companies", []),
        "excluded_keywords": profile_cfg.get("excluded_keywords", []),
        "faq": {
            "work_authorization_india": profile_cfg.get("work_authorization_india", True),
            "requires_visa_sponsorship": profile_cfg.get("requires_visa_sponsorship", False),
            "willing_to_relocate": profile_cfg.get("willing_to_relocate", True),
            "notice_period_days": profile_cfg.get("notice_period_days", 15),
            "current_ctc_lpa": profile_cfg.get("current_ctc_lpa", ""),
            "expected_ctc_lpa": profile_cfg.get("expected_ctc_lpa", ""),
            "eeo_defaults": profile_cfg.get(
                "eeo_defaults",
                {
                    "gender": "Prefer not to say",
                    "veteran_status": "Prefer not to say",
                    "disability_status": "Prefer not to say",
                },
            ),
        },
        "raw_resume_text": resume_text,
    }

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(candidate_profile, indent=2, ensure_ascii=False), encoding="utf-8")
    return candidate_profile
