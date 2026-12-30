"""JobApplySwarm CLI & 24/7 Multi-Agent Orchestrator."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from apscheduler.schedulers.blocking import BlockingScheduler
from dotenv import load_dotenv

from agents.discovery_agents import discover_all_jobs
from agents.matcher_agent import evaluate_job_match, passes_hard_filters
from agents.notifier_agent import format_submission_message, send_email_notification, send_telegram_message
from agents.profile_agent import build_candidate_profile
from agents.submitter_agent import submit_via_email, submit_via_greenhouse_http, submit_via_playwright
from agents.tailor_agent import tailor_application
from core.db import Database
from core.guards import normalize_text
from core.llm import LLMClient


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_or_build_profile(llm_client: LLMClient | None = None) -> dict[str, Any]:
    profile_path = Path("data/candidate_profile.json")
    if profile_path.exists():
        return json.loads(profile_path.read_text(encoding="utf-8"))
    return build_candidate_profile(llm_client=llm_client)


def run_once() -> dict[str, int]:
    load_dotenv(override=True)
    started_at = datetime.now(timezone.utc).isoformat()

    dry_run = _env_bool("DRY_RUN", True)
    min_score = int(os.getenv("MIN_MATCH_SCORE", "75"))
    max_per_day = int(os.getenv("MAX_APPLICATIONS_PER_DAY", "15"))
    cooldown_days = int(os.getenv("COMPANY_COOLDOWN_DAYS", "30"))

    db = Database()
    llm = LLMClient()
    profile = load_or_build_profile(llm_client=llm)

    jobs, errors = discover_all_jobs()
    scraped_count = len(jobs)
    matched_count = 0
    submitted_count = 0
    skipped_count = 0

    for job in jobs:
        today_count = db.count_submitted_today(include_dry_run=dry_run)
        if today_count >= max_per_day:
            print(f"[CAP] Reached daily cap ({today_count}/{max_per_day}). Stopping cycle.")
            break

        company_norm = normalize_text(job.company)
        title_norm = normalize_text(job.title)

        skip, reason = db.is_duplicate_or_cooldown(
            job_url_hash=job.job_url_hash,
            company_norm=company_norm,
            title_norm=title_norm,
            cooldown_days=cooldown_days,
        )
        if skip:
            skipped_count += 1
            continue

        ok_filter, filter_reason = passes_hard_filters(
            company=job.company,
            title=job.title,
            location=job.location,
            jd_text=job.jd_text,
            candidate_profile=profile,
        )
        if not ok_filter:
            skipped_count += 1
            continue

        eval_res = evaluate_job_match(
            company=job.company,
            title=job.title,
            location=job.location,
            jd_text=job.jd_text,
            candidate_profile=profile,
            llm_client=llm,
        )
        score = eval_res["match_score"]
        what_text = "\n".join(eval_res["what_this_job_is"])

        job_id = db.upsert_job(
            job_url_hash=job.job_url_hash,
            job_url=job.job_url,
            company=job.company,
            title=job.title,
            location=job.location,
            source=job.source,
            apply_type=job.apply_type,
            apply_target=job.apply_target,
            jd_text=job.jd_text,
            what_this_job_is=what_text,
            match_score=score,
        )

        if score < min_score or not eval_res["eligible"]:
            db.log_application(
                job_id=job_id,
                company_norm=company_norm,
                title_norm=title_norm,
                status="skipped_low_score",
            )
            skipped_count += 1
            continue

        matched_count += 1
        tailored = tailor_application(
            company=job.company,
            title=job.title,
            jd_text=job.jd_text,
            candidate_profile=profile,
            custom_questions=job.questions,
            llm_client=llm,
        )
        if not tailored["ready"]:
            db.log_application(
                job_id=job_id,
                company_norm=company_norm,
                title_norm=title_norm,
                status="skipped_gated",
                answers=tailored["answers_map"],
                cover_note=tailored["cover_note"],
            )
            skipped_count += 1
            continue

        if job.apply_type == "email" and "@" in job.apply_target:
            sub_res = submit_via_email(
                to_email=job.apply_target,
                company=job.company,
                title=job.title,
                resume_path=profile["resume_path"],
                cover_note=tailored["cover_note"],
                candidate_name=profile["full_name"],
                dry_run=dry_run,
            )
        elif job.apply_type == "greenhouse_api" and job.apply_target:
            sub_res = submit_via_greenhouse_http(
                apply_target=job.apply_target,
                job_url=job.job_url,
                company=job.company,
                title=job.title,
                resume_path=profile["resume_path"],
                answers_map=tailored["answers_map"],
                cover_note=tailored["cover_note"],
                dry_run=dry_run,
            )
        else:
            sub_res = submit_via_playwright(
                job_url=job.job_url,
                company=job.company,
                title=job.title,
                resume_path=profile["resume_path"],
                answers_map=tailored["answers_map"],
                cover_note=tailored["cover_note"],
                dry_run=dry_run,
            )

        app_id = db.log_application(
            job_id=job_id,
            company_norm=company_norm,
            title_norm=title_norm,
            status=sub_res.status,
            answers=tailored["answers_map"],
            cover_note=tailored["cover_note"],
            screenshot_path=sub_res.screenshot_path,
        )

        if sub_res.status in ("submitted", "dry_run_ready"):
            submitted_count += 1
            msg = format_submission_message(
                company=job.company,
                title=job.title,
                location=job.location,
                match_score=score,
                job_url=job.job_url,
                what_this_job_is=eval_res["what_this_job_is"],
                why_candidate_matches=eval_res["why_candidate_matches"],
                cover_note=tailored["cover_note"],
                answers_map=tailored["answers_map"],
                count_today=db.count_submitted_today(include_dry_run=dry_run),
                dry_run=dry_run,
            )
            ok_tg, tg_info = send_telegram_message(msg)
            ok_email, _ = send_email_notification(
                subject=f"[JobApplySwarm] {'Dry-Run' if dry_run else 'Submitted'}: {job.company} - {job.title}",
                body=msg,
            )
            if ok_tg or ok_email:
                db.mark_notified(app_id)
            else:
                print(f"[NOTIFY] {tg_info}")
        else:
            skipped_count += 1

    db.log_agent_run(
        agent_name="swarm_cycle",
        scraped_count=scraped_count,
        matched_count=matched_count,
        submitted_count=submitted_count,
        skipped_count=skipped_count,
        error_text=" | ".join(errors[:5]),
        started_at=started_at,
    )
    summary = {
        "scraped": scraped_count,
        "matched": matched_count,
        "submitted_or_dry_run": submitted_count,
        "skipped": skipped_count,
        "collector_errors": len(errors),
    }
    print(json.dumps(summary, indent=2))
    return summary


def main() -> None:
    load_dotenv(override=True)
    parser = argparse.ArgumentParser(description="JobApplySwarm CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("parse-resume", help="Extract data/candidate_profile.json from resume + profile.yaml")
    sub.add_parser("run-once", help="Run one discovery + match + apply cycle")
    sub.add_parser("daemon", help="Run 24/7 polling scheduler")
    sub.add_parser("stats", help="Print database statistics")

    args = parser.parse_args()
    if args.command == "parse-resume":
        prof = build_candidate_profile()
        print(f"Profile built for {prof.get('full_name')} ({len(prof.get('skills', []))} skills)")
    elif args.command == "run-once":
        run_once()
    elif args.command == "stats":
        print(json.dumps(Database().get_stats(), indent=2))
    elif args.command == "daemon":
        interval = int(os.getenv("POLL_INTERVAL_MINUTES", "60"))
        print(f"Starting JobApplySwarm daemon (every {interval} minutes)...")
        run_once()
        scheduler = BlockingScheduler()
        scheduler.add_job(run_once, "interval", minutes=interval)
        scheduler.start()


if __name__ == "__main__":
    main()
