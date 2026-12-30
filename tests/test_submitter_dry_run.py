"""Unit tests for Agent 5 (Dry-run, CAPTCHA/domain guards, and DB dedup)."""

from pathlib import Path

from agents.submitter_agent import submit_via_email, submit_via_playwright
from core.db import Database
from core.guards import detect_gate_in_html, hash_url, is_restricted_domain


def test_restricted_domains_and_captcha_detection():
    assert is_restricted_domain("https://www.linkedin.com/jobs/view/12345") is True
    assert is_restricted_domain("https://boards.greenhouse.io/stripe/jobs/123") is False
    assert detect_gate_in_html('<div class="g-recaptcha"></div>') is not None
    assert detect_gate_in_html("<form><input name='email'></form>") is None


def test_playwright_skips_restricted_domain():
    res = submit_via_playwright(
        job_url="https://www.linkedin.com/jobs/view/999",
        company="LinkedInTest",
        title="Backend Engineer",
        resume_path="inputs/resume.pdf",
        answers_map={"email": "test@example.com"},
        cover_note="Hello",
        dry_run=True,
    )
    assert res.status == "skipped_gated"


def test_email_dry_run_does_not_send():
    res = submit_via_email(
        to_email="careers@example.com",
        company="ExampleCo",
        title="Python Engineer",
        resume_path="inputs/resume.pdf",
        cover_note="Hello",
        candidate_name="POKKALA MOHITH ROYAL",
        dry_run=True,
    )
    assert res.status == "dry_run_ready"


def test_db_dedup_and_cooldown(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    u_hash = hash_url("https://boards.greenhouse.io/acme/jobs/1")
    job_id = db.upsert_job(
        job_url_hash=u_hash,
        job_url="https://boards.greenhouse.io/acme/jobs/1",
        company="Acme",
        title="Backend Engineer",
        location="Remote",
        source="greenhouse",
        apply_type="greenhouse_api",
    )
    db.log_application(
        job_id=job_id,
        company_norm="acme",
        title_norm="backend engineer",
        status="submitted",
    )

    skip_same_url, _ = db.is_duplicate_or_cooldown(
        job_url_hash=u_hash,
        company_norm="acme",
        title_norm="backend engineer",
        cooldown_days=30,
    )
    assert skip_same_url is True

    skip_cooldown, reason = db.is_duplicate_or_cooldown(
        job_url_hash=hash_url("https://boards.greenhouse.io/acme/jobs/2"),
        company_norm="acme",
        title_norm="ml engineer",
        cooldown_days=30,
    )
    assert skip_cooldown is True
    assert "cooldown" in reason
