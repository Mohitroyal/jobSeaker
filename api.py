"""FastAPI Backend for JobApplySwarm (Render-ready + Android APK Control API)."""

from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from agents.profile_agent import build_candidate_profile
from core.db import Database
from main import load_or_build_profile, run_once

load_dotenv(override=True)

_run_lock = threading.Lock()
_is_running = False
_scheduler: BackgroundScheduler | None = None


def _verify_api_key(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    expected = os.getenv("SWARM_API_KEY", "").strip()
    if not expected:
        return
    token = x_api_key or ""
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if token != expected:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")


def _safe_run_once() -> dict[str, Any] | None:
    global _is_running
    if not _run_lock.acquire(blocking=False):
        return None
    _is_running = True
    try:
        return run_once()
    finally:
        _is_running = False
        _run_lock.release()


def _start_scheduler(run_immediately: bool = False) -> int:
    global _scheduler
    interval = int(os.getenv("POLL_INTERVAL_MINUTES", "60"))
    if _scheduler and _scheduler.running:
        return interval
    _scheduler = BackgroundScheduler()
    next_time = (datetime.now(timezone.utc) + timedelta(seconds=15)) if run_immediately else None
    _scheduler.add_job(
        _safe_run_once,
        "interval",
        minutes=interval,
        next_run_time=next_time,
        id="swarm_poll",
        replace_existing=True,
    )
    _scheduler.start()
    return interval


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = Database()
    for env_key in ("DRY_RUN", "MIN_MATCH_SCORE", "MAX_APPLICATIONS_PER_DAY", "POLL_INTERVAL_MINUTES"):
        saved = db.get_setting(env_key)
        if saved:
            os.environ[env_key] = saved
    default_daemon = os.getenv("DAEMON_AUTO_START", "true").strip().lower()
    if db.get_setting("daemon_enabled", default_daemon).lower() == "true":
        _start_scheduler(run_immediately=True)
    yield
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)


app = FastAPI(title="JobApplySwarm Control API", version="1.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ConfigUpdate(BaseModel):
    dry_run: bool | None = None
    min_match_score: int | None = None
    max_applications_per_day: int | None = None
    poll_interval_minutes: int | None = None


class ProfileUpdate(BaseModel):
    target_roles: list[str] | None = None
    preferred_locations: list[str] | None = None
    notice_period_days: int | None = None
    expected_ctc_lpa: str | None = None
    current_ctc_lpa: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None


class CompaniesUpdate(BaseModel):
    greenhouse: list[str] | None = None
    lever: list[str] | None = None
    ashby: list[str] | None = None
    search_queries: list[str] | None = None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/stats", dependencies=[Depends(_verify_api_key)])
def get_stats() -> dict[str, Any]:
    db = Database()
    stats = db.get_stats()
    stats["daemon_running"] = bool(_scheduler and _scheduler.running)
    stats["cycle_in_progress"] = _is_running
    stats["dry_run"] = os.getenv("DRY_RUN", "true").strip().lower() in {"1", "true", "yes", "on"}
    stats["max_applications_per_day"] = int(os.getenv("MAX_APPLICATIONS_PER_DAY", "15"))
    stats["min_match_score"] = int(os.getenv("MIN_MATCH_SCORE", "75"))
    stats["recent_runs"] = db.list_agent_runs(limit=5)
    return stats


@app.get("/api/jobs", dependencies=[Depends(_verify_api_key)])
def list_jobs(limit: int = 50) -> dict[str, Any]:
    return {"jobs": Database().list_jobs(limit=limit)}


@app.get("/api/applications", dependencies=[Depends(_verify_api_key)])
def list_applications(limit: int = 50) -> dict[str, Any]:
    return {"applications": Database().list_applications(limit=limit)}


@app.get("/api/runs", dependencies=[Depends(_verify_api_key)])
def list_runs(limit: int = 20) -> dict[str, Any]:
    return {"runs": Database().list_agent_runs(limit=limit)}


@app.get("/api/config", dependencies=[Depends(_verify_api_key)])
def get_config() -> dict[str, Any]:
    return {
        "dry_run": os.getenv("DRY_RUN", "true").strip().lower() in {"1", "true", "yes", "on"},
        "min_match_score": int(os.getenv("MIN_MATCH_SCORE", "75")),
        "max_applications_per_day": int(os.getenv("MAX_APPLICATIONS_PER_DAY", "15")),
        "company_cooldown_days": int(os.getenv("COMPANY_COOLDOWN_DAYS", "30")),
        "poll_interval_minutes": int(os.getenv("POLL_INTERVAL_MINUTES", "60")),
        "daemon_running": bool(_scheduler and _scheduler.running),
    }


@app.patch("/api/config", dependencies=[Depends(_verify_api_key)])
def update_config(body: ConfigUpdate) -> dict[str, Any]:
    db = Database()
    if body.dry_run is not None:
        val = "true" if body.dry_run else "false"
        os.environ["DRY_RUN"] = val
        db.set_setting("DRY_RUN", val)
    if body.min_match_score is not None:
        val = str(max(0, min(100, body.min_match_score)))
        os.environ["MIN_MATCH_SCORE"] = val
        db.set_setting("MIN_MATCH_SCORE", val)
    if body.max_applications_per_day is not None:
        val = str(max(1, body.max_applications_per_day))
        os.environ["MAX_APPLICATIONS_PER_DAY"] = val
        db.set_setting("MAX_APPLICATIONS_PER_DAY", val)
    if body.poll_interval_minutes is not None:
        val = str(max(5, body.poll_interval_minutes))
        os.environ["POLL_INTERVAL_MINUTES"] = val
        db.set_setting("POLL_INTERVAL_MINUTES", val)
    return get_config()


@app.get("/api/profile", dependencies=[Depends(_verify_api_key)])
def get_profile() -> dict[str, Any]:
    prof = load_or_build_profile()
    return {k: v for k, v in prof.items() if k != "raw_resume_text"}


@app.put("/api/profile", dependencies=[Depends(_verify_api_key)])
def update_profile(body: ProfileUpdate) -> dict[str, Any]:
    yaml_path = Path("inputs/profile.yaml")
    cfg = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) if yaml_path.exists() else {}
    cfg = cfg or {}

    for field_name, val in body.model_dump(exclude_none=True).items():
        cfg[field_name] = val

    yaml_path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    prof = build_candidate_profile()
    return {k: v for k, v in prof.items() if k != "raw_resume_text"}


@app.get("/api/companies", dependencies=[Depends(_verify_api_key)])
def get_companies() -> dict[str, Any]:
    cfg_path = Path("inputs/companies.yaml")
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
    cfg = cfg or {}
    return {
        "greenhouse": cfg.get("greenhouse", []),
        "lever": cfg.get("lever", []),
        "ashby": cfg.get("ashby", []),
        "search_queries": cfg.get("search_queries", []),
    }


@app.put("/api/companies", dependencies=[Depends(_verify_api_key)])
def update_companies(body: CompaniesUpdate) -> dict[str, Any]:
    cfg_path = Path("inputs/companies.yaml")
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
    cfg = cfg or {}
    for field_name, val in body.model_dump(exclude_none=True).items():
        cfg[field_name] = val
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return get_companies()


@app.post("/api/parse-resume", dependencies=[Depends(_verify_api_key)])
def trigger_parse_resume() -> dict[str, Any]:
    prof = build_candidate_profile()
    return {
        "full_name": prof.get("full_name"),
        "skills_count": len(prof.get("skills", [])),
    }


@app.post("/api/run-once", dependencies=[Depends(_verify_api_key)])
def trigger_run_once() -> dict[str, Any]:
    if _is_running:
        return {"started": False, "message": "A swarm cycle is already running."}
    t = threading.Thread(target=_safe_run_once, daemon=True)
    t.start()
    return {"started": True, "message": "Swarm cycle started in background."}


@app.post("/api/daemon/start", dependencies=[Depends(_verify_api_key)])
def start_daemon() -> dict[str, Any]:
    Database().set_setting("daemon_enabled", "true")
    interval = _start_scheduler(run_immediately=True)
    return {"daemon_running": True, "interval_minutes": interval}


@app.post("/api/daemon/stop", dependencies=[Depends(_verify_api_key)])
def stop_daemon() -> dict[str, Any]:
    global _scheduler
    Database().set_setting("daemon_enabled", "false")
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
    _scheduler = None
    return {"daemon_running": False}
