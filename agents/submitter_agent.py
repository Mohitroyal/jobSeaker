"""Agent 5: Submission & Gate-Safe Executor Agent.

Handles Playwright ATS form filling (Greenhouse, Lever, Ashby, open career forms)
and direct hiring emails (Gmail SMTP), with strict DRY_RUN and CAPTCHA/login-wall guards.
"""

from __future__ import annotations

import os
import re
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import httpx

from core.guards import detect_gate_in_html, is_restricted_domain


CONFIRMATION_MARKERS = (
    "application submitted",
    "thank you for applying",
    "thanks for applying",
    "we have received your application",
    "your application has been submitted",
    "application received",
)


@dataclass
class SubmissionResult:
    status: str  # dry_run_ready | submitted | skipped_gated | failed
    screenshot_path: str = ""
    diagnostic: str = ""


def _safe_filename(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", text).strip("_")[:60]


def _fill_first_matching(page: Any, selectors: list[str], value: str) -> bool:
    if not value:
        return False
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible():
                loc.fill(value)
                return True
        except Exception:
            continue
    return False


def submit_via_playwright(
    *,
    job_url: str,
    company: str,
    title: str,
    resume_path: str | Path,
    answers_map: dict[str, Any],
    cover_note: str,
    dry_run: bool = True,
    screenshots_dir: str | Path = "data/screenshots",
    timeout_ms: int = 30000,
) -> SubmissionResult:
    """Open ATS form in headless Chromium, check gates, fill fields, and submit (or dry-run)."""
    if is_restricted_domain(job_url):
        return SubmissionResult(status="skipped_gated", diagnostic="restricted_platform_domain")

    from playwright.sync_api import sync_playwright

    ss_dir = Path(screenshots_dir)
    ss_dir.mkdir(parents=True, exist_ok=True)
    ss_file = ss_dir / f"{_safe_filename(company)}_{_safe_filename(title)}.png"

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--single-process",
                "--no-zygote",
                "--js-flags=--max-old-space-size=128",
            ],
        )
        context = browser.new_context()
        page = context.new_page()
        page.route(
            "**/*.{png,jpg,jpeg,gif,webp,svg,woff,woff2,ttf,eot}",
            lambda route: route.abort(),
        )
        try:
            page.goto(job_url, wait_until="domcontentloaded", timeout=timeout_ms)
            page.wait_for_timeout(1500)

            html = page.content()
            gate = detect_gate_in_html(html)
            if gate:
                return SubmissionResult(status="skipped_gated", diagnostic=gate)

            # Some boards (Lever/Ashby) have an "Apply for this job" button on the JD page
            for btn_sel in (
                "a:has-text('Apply for this job')",
                "a:has-text('Apply Now')",
                "button:has-text('Apply for this job')",
                "button:has-text('Apply')",
            ):
                try:
                    btn = page.locator(btn_sel).first
                    if btn.count() > 0 and btn.is_visible():
                        btn.click()
                        page.wait_for_timeout(1500)
                        break
                except Exception:
                    continue

            html_after = page.content()
            gate_after = detect_gate_in_html(html_after)
            if gate_after:
                return SubmissionResult(status="skipped_gated", diagnostic=gate_after)

            # Fill standard candidate fields
            _fill_first_matching(
                page,
                ["input[name*='first_name' i]", "input[id*='first_name' i]", "input[autocomplete='given-name']"],
                str(answers_map.get("first_name", "")),
            )
            _fill_first_matching(
                page,
                ["input[name*='last_name' i]", "input[id*='last_name' i]", "input[autocomplete='family-name']"],
                str(answers_map.get("last_name", "")),
            )
            _fill_first_matching(
                page,
                ["input[name='name' i]", "input[id='name' i]", "input[placeholder*='Full name' i]"],
                str(answers_map.get("full_name", "")),
            )
            _fill_first_matching(
                page,
                ["input[type='email']", "input[name*='email' i]", "input[id*='email' i]"],
                str(answers_map.get("email", "")),
            )
            _fill_first_matching(
                page,
                ["input[type='tel']", "input[name*='phone' i]", "input[id*='phone' i]"],
                str(answers_map.get("phone", "")),
            )
            _fill_first_matching(
                page,
                ["input[name*='linkedin' i]", "input[placeholder*='LinkedIn' i]"],
                str(answers_map.get("linkedin_url", "")),
            )
            _fill_first_matching(
                page,
                ["input[name*='github' i]", "input[placeholder*='GitHub' i]"],
                str(answers_map.get("github_url", "")),
            )
            _fill_first_matching(
                page,
                ["textarea[name*='cover' i]", "textarea[id*='cover' i]", "textarea[name*='comments' i]"],
                cover_note,
            )

            # Upload resume PDF
            resume_file = Path(resume_path)
            if resume_file.exists():
                try:
                    file_input = page.locator("input[type='file']").first
                    if file_input.count() > 0:
                        file_input.set_input_files(str(resume_file.resolve()))
                        page.wait_for_timeout(1000)
                except Exception:
                    pass

            if dry_run:
                page.screenshot(path=str(ss_file), full_page=True)
                return SubmissionResult(
                    status="dry_run_ready",
                    screenshot_path=str(ss_file),
                    diagnostic="Dry-run form filled; submit button not clicked.",
                )

            # Live submission
            submitted = False
            for sub_sel in (
                "button[type='submit']",
                "input[type='submit']",
                "button:has-text('Submit Application')",
                "button:has-text('Submit')",
            ):
                try:
                    sub_btn = page.locator(sub_sel).first
                    if sub_btn.count() > 0 and sub_btn.is_visible():
                        sub_btn.click()
                        page.wait_for_timeout(3000)
                        submitted = True
                        break
                except Exception:
                    continue

            page.screenshot(path=str(ss_file), full_page=True)
            if not submitted:
                return SubmissionResult(
                    status="failed",
                    screenshot_path=str(ss_file),
                    diagnostic="Could not locate visible submit button.",
                )

            body_text = (page.inner_text("body") or "").lower()
            if any(m in body_text for m in CONFIRMATION_MARKERS):
                return SubmissionResult(
                    status="submitted",
                    screenshot_path=str(ss_file),
                    diagnostic="Confirmation text detected on page.",
                )
            return SubmissionResult(
                status="failed",
                screenshot_path=str(ss_file),
                diagnostic="Submitted click performed but confirmation text not detected.",
            )
        except Exception as exc:
            return SubmissionResult(status="failed", diagnostic=f"playwright_error:{exc}")
        finally:
            context.close()
            browser.close()


def submit_via_greenhouse_http(
    *,
    apply_target: str,
    job_url: str,
    company: str,
    title: str,
    resume_path: str | Path,
    answers_map: dict[str, Any],
    cover_note: str,
    dry_run: bool = True,
) -> SubmissionResult:
    """Lightweight HTTP submission for Greenhouse boards (zero Chromium RAM overhead)."""
    if is_restricted_domain(job_url):
        return SubmissionResult(status="skipped_gated", diagnostic="restricted_platform_domain")

    if dry_run:
        return SubmissionResult(
            status="dry_run_ready",
            diagnostic=f"Dry-run Greenhouse HTTP payload prepared for {apply_target}.",
        )

    try:
        with httpx.Client(timeout=20.0, follow_redirects=True) as client:
            meta_resp = client.get(f"{apply_target}?questions=true")
            if meta_resp.status_code == 200:
                meta = meta_resp.json()
                # Check if custom required questions exist that we cannot auto-map
                questions = meta.get("questions") or []
                required_custom = [
                    q.get("label", "")
                    for q in questions
                    if q.get("required")
                    and not any(
                        k in (q.get("label") or "").lower()
                        for k in ("first name", "last name", "email", "phone", "resume", "cv", "linkedin", "github", "website")
                    )
                ]
                if len(required_custom) > 4:
                    return SubmissionResult(
                        status="skipped_gated",
                        diagnostic=f"greenhouse_complex_custom_questions:{len(required_custom)}",
                    )

            data = {
                "first_name": str(answers_map.get("first_name", "")),
                "last_name": str(answers_map.get("last_name", "")),
                "email": str(answers_map.get("email", "")),
                "phone": str(answers_map.get("phone", "")),
                "cover_letter": cover_note,
            }
            files = {}
            resume_file = Path(resume_path)
            if resume_file.exists():
                files["resume"] = (resume_file.name, resume_file.read_bytes(), "application/pdf")

            resp = client.post(apply_target, data=data, files=files)
            if resp.status_code in (200, 201):
                return SubmissionResult(
                    status="submitted",
                    diagnostic=f"Greenhouse API HTTP {resp.status_code}",
                )
            body_lower = resp.text.lower()
            if "captcha" in body_lower or "recaptcha" in body_lower:
                return SubmissionResult(status="skipped_gated", diagnostic="greenhouse_captcha_required")
            return SubmissionResult(
                status="failed",
                diagnostic=f"greenhouse_http_{resp.status_code}:{resp.text[:150]}",
            )
    except Exception as exc:
        return SubmissionResult(status="failed", diagnostic=f"greenhouse_http_error:{exc}")


def submit_via_email(
    *,
    to_email: str,
    company: str,
    title: str,
    resume_path: str | Path,
    cover_note: str,
    candidate_name: str,
    dry_run: bool = True,
) -> SubmissionResult:
    """Send direct hiring email via Gmail SMTP with resume attachment."""
    if dry_run:
        return SubmissionResult(
            status="dry_run_ready",
            diagnostic=f"Dry-run email prepared for {to_email}.",
        )

    smtp_email = os.getenv("SMTP_EMAIL", "").strip()
    smtp_password = os.getenv("SMTP_APP_PASSWORD", "").strip()
    if not smtp_email or not smtp_password:
        return SubmissionResult(status="failed", diagnostic="SMTP_EMAIL or SMTP_APP_PASSWORD not set.")

    msg = EmailMessage()
    msg["Subject"] = f"Application for {title} - {candidate_name}"
    msg["From"] = smtp_email
    msg["To"] = to_email
    msg.set_content(f"{cover_note}\n\nBest regards,\n{candidate_name}")

    resume_file = Path(resume_path)
    if resume_file.exists():
        msg.add_attachment(
            resume_file.read_bytes(),
            maintype="application",
            subtype="pdf",
            filename=resume_file.name,
        )

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
            server.login(smtp_email, smtp_password)
            server.send_message(msg)
        return SubmissionResult(status="submitted", diagnostic=f"Email sent to {to_email}")
    except Exception as exc:
        return SubmissionResult(status="failed", diagnostic=f"smtp_error:{exc}")
