"""Safety, compliance, deduplication, and grounding guards."""

from __future__ import annotations

import hashlib
import re
from typing import Any
from urllib.parse import urlparse

RESTRICTED_DOMAINS = (
    "linkedin.com",
    "naukri.com",
    "indeed.com",
    "glassdoor.com",
    "foundit.in",
    "monster.com",
)

CAPTCHA_MARKERS = (
    "g-recaptcha",
    "recaptcha/api",
    "hcaptcha.com",
    "h-captcha",
    "cf-turnstile",
    "challenges.cloudflare.com",
    "verify you are human",
    "i am not a robot",
    "altcha",
)

LOGIN_WALL_MARKERS = (
    "sign in to apply",
    "log in to apply",
    "login required",
    "create an account to apply",
    "two-factor authentication",
    "enter verification code",
)


def normalize_text(value: str) -> str:
    """Lowercase and collapse whitespace/punctuation for stable dedup keys."""
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def hash_url(url: str) -> str:
    """Return SHA-256 hash of a canonicalized URL (strip trailing slash & query utm)."""
    parsed = urlparse((url or "").strip())
    canonical = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{parsed.path.rstrip('/')}"
    if parsed.query and not parsed.query.startswith("utm_"):
        canonical = f"{canonical}?{parsed.query}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def is_restricted_domain(url: str) -> bool:
    host = urlparse((url or "").lower()).netloc
    return any(domain in host for domain in RESTRICTED_DOMAINS)


def detect_gate_in_html(html_or_text: str) -> str | None:
    """Return a gate reason string if CAPTCHA, anti-bot, or login wall is detected."""
    lower = (html_or_text or "").lower()
    for marker in CAPTCHA_MARKERS:
        if marker in lower:
            return f"captcha_detected:{marker}"
    for marker in LOGIN_WALL_MARKERS:
        if marker in lower:
            return f"login_wall_detected:{marker}"
    return None


def verify_grounded_answers(
    answers_map: dict[str, Any],
    candidate_profile: dict[str, Any],
    required_fields: list[str] | None = None,
) -> tuple[bool, list[str]]:
    """Verify mandatory fields are present and no placeholder/hallucinated markers slipped in."""
    issues: list[str] = []
    forbidden_placeholders = ("todo", "n/a_unknown", "[insert", "lorem ipsum", "cannot_answer_truthfully")

    for field in required_fields or []:
        val = str(answers_map.get(field, "")).strip()
        if not val:
            issues.append(f"missing_required_field:{field}")

    for key, val in answers_map.items():
        val_str = str(val).strip()
        val_lower = val_str.lower()
        if any(p in val_lower for p in forbidden_placeholders):
            issues.append(f"ungrounded_or_placeholder:{key}")

    # Verify reported experience years does not exceed profile experience_years + 0.5
    profile_years = float(candidate_profile.get("experience_years", 0) or 0)
    for key, val in answers_map.items():
        if "year" in key.lower() and "experience" in key.lower():
            match = re.search(r"(\d+(?:\.\d+)?)", str(val))
            if match and float(match.group(1)) > profile_years + 0.5:
                issues.append(f"inflated_experience:{key}={val}>profile({profile_years})")

    return len(issues) == 0, issues
