"""Agent 6: Post-Submission Notifier Agent (Telegram + optional Email)."""

from __future__ import annotations

import os
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any

import httpx


IST = timezone(timedelta(hours=5, minutes=30))


def format_submission_message(
    *,
    company: str,
    title: str,
    location: str,
    match_score: int,
    job_url: str,
    what_this_job_is: list[str],
    why_candidate_matches: list[str],
    cover_note: str,
    answers_map: dict[str, Any],
    count_today: int,
    dry_run: bool = False,
) -> str:
    now_ist = datetime.now(IST).strftime("%d %b %Y, %H:%M IST")
    header = (
        f"🧪 DRY-RUN READY (#{count_today} Today)"
        if dry_run
        else f"✅ APPLICATION SUBMITTED (#{count_today} Today)"
    )

    what_bullets = "\n".join(f"• {b}" for b in (what_this_job_is or ["See job link"])[:3])
    why_bullets = "\n".join(f"• {w}" for w in (why_candidate_matches or ["Matches core skills"])[:2])
    cover_preview = (cover_note or "")[:220].strip()
    if len(cover_note or "") > 220:
        cover_preview += "..."

    exp = answers_map.get("experience_years", "-")
    notice = answers_map.get("notice_period_days", "-")
    ctc = answers_map.get("expected_ctc_lpa") or "Not specified"

    return (
        f"{header}\n\n"
        f"🏢 Company: {company}\n"
        f"💼 Role: {title}\n"
        f"📍 Location: {location or 'Not specified'}\n"
        f"🎯 Match Score: {match_score}/100\n"
        f"🕒 Time: {now_ist}\n"
        f"🔗 Job Link: {job_url}\n\n"
        f"📋 What this job is:\n{what_bullets}\n\n"
        f"✨ Why you matched:\n{why_bullets}\n\n"
        f"📝 Key answers sent:\n"
        f"• Cover note: {cover_preview}\n"
        f"• Experience / Notice / Expected CTC: {exp}y / {notice}d / {ctc}"
    )


def send_telegram_message(text: str) -> tuple[bool, str]:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").replace(" ", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return False, "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not configured."

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                url,
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "disable_web_page_preview": True,
                },
            )
            if resp.status_code != 200:
                return False, f"Telegram HTTP {resp.status_code}: {resp.text}"
        return True, "sent"
    except Exception as exc:
        return False, f"telegram_error:{exc}"


def send_email_notification(subject: str, body: str) -> tuple[bool, str]:
    """Optional summary email notification using Gmail SMTP."""
    smtp_email = os.getenv("SMTP_EMAIL", "").strip()
    smtp_password = os.getenv("SMTP_APP_PASSWORD", "").strip()
    if not smtp_email or not smtp_password:
        return False, "SMTP_EMAIL or SMTP_APP_PASSWORD not configured."

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp_email
    msg["To"] = smtp_email
    msg.set_content(body)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as server:
            server.login(smtp_email, smtp_password)
            server.send_message(msg)
        return True, "sent"
    except Exception as exc:
        return False, f"email_notify_error:{exc}"
