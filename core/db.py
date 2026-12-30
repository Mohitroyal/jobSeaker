"""SQLite persistence for discovered jobs, application logs, and agent runs."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Thread-safe SQLite wrapper for JobApplySwarm."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        resolved = db_path or os.getenv("DATABASE_PATH", "data/job_swarm.db")
        self.db_path = Path(resolved)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs_discovered (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_url_hash TEXT NOT NULL UNIQUE,
                    job_url TEXT NOT NULL,
                    company TEXT NOT NULL,
                    title TEXT NOT NULL,
                    location TEXT DEFAULT '',
                    source TEXT NOT NULL,
                    apply_type TEXT NOT NULL,
                    apply_target TEXT DEFAULT '',
                    jd_text TEXT DEFAULT '',
                    what_this_job_is TEXT DEFAULT '',
                    match_score INTEGER DEFAULT 0,
                    discovered_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS applications_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL,
                    company_norm TEXT NOT NULL,
                    title_norm TEXT NOT NULL,
                    status TEXT NOT NULL,
                    answers_json TEXT DEFAULT '{}',
                    cover_note TEXT DEFAULT '',
                    screenshot_path TEXT DEFAULT '',
                    notified_at TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (job_id) REFERENCES jobs_discovered(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_app_company_title
                    ON applications_log (company_norm, title_norm);

                CREATE INDEX IF NOT EXISTS idx_app_status_created
                    ON applications_log (status, created_at);

                CREATE TABLE IF NOT EXISTS agent_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_name TEXT NOT NULL,
                    scraped_count INTEGER DEFAULT 0,
                    matched_count INTEGER DEFAULT 0,
                    submitted_count INTEGER DEFAULT 0,
                    skipped_count INTEGER DEFAULT 0,
                    error_text TEXT DEFAULT '',
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    def get_job_by_hash(self, job_url_hash: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs_discovered WHERE job_url_hash = ?",
                (job_url_hash,),
            ).fetchone()
            return dict(row) if row else None

    def upsert_job(
        self,
        *,
        job_url_hash: str,
        job_url: str,
        company: str,
        title: str,
        location: str,
        source: str,
        apply_type: str,
        apply_target: str = "",
        jd_text: str = "",
        what_this_job_is: str = "",
        match_score: int = 0,
    ) -> int:
        now = _utc_now_iso()
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT id FROM jobs_discovered WHERE job_url_hash = ?",
                (job_url_hash,),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE jobs_discovered
                    SET what_this_job_is = COALESCE(NULLIF(?, ''), what_this_job_is),
                        match_score = CASE WHEN ? > 0 THEN ? ELSE match_score END
                    WHERE id = ?
                    """,
                    (what_this_job_is, match_score, match_score, existing["id"]),
                )
                return int(existing["id"])

            cur = conn.execute(
                """
                INSERT INTO jobs_discovered (
                    job_url_hash, job_url, company, title, location,
                    source, apply_type, apply_target, jd_text,
                    what_this_job_is, match_score, discovered_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_url_hash,
                    job_url,
                    company,
                    title,
                    location,
                    source,
                    apply_type,
                    apply_target,
                    jd_text,
                    what_this_job_is,
                    match_score,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def is_duplicate_or_cooldown(
        self,
        *,
        job_url_hash: str,
        company_norm: str,
        title_norm: str,
        cooldown_days: int = 30,
    ) -> tuple[bool, str]:
        """Return (should_skip, reason) if URL, role, or company cooldown matches."""
        with self.connect() as conn:
            by_url = conn.execute(
                """
                SELECT a.status
                FROM applications_log a
                JOIN jobs_discovered j ON j.id = a.job_id
                WHERE j.job_url_hash = ?
                ORDER BY a.id DESC LIMIT 1
                """,
                (job_url_hash,),
            ).fetchone()
            if by_url:
                return True, f"already_processed_url ({by_url['status']})"

            by_role = conn.execute(
                """
                SELECT status FROM applications_log
                WHERE company_norm = ? AND title_norm = ?
                ORDER BY id DESC LIMIT 1
                """,
                (company_norm, title_norm),
            ).fetchone()
            if by_role:
                return True, f"already_processed_role ({by_role['status']})"

            cutoff = (datetime.now(timezone.utc) - timedelta(days=cooldown_days)).isoformat()
            recent_company = conn.execute(
                """
                SELECT id FROM applications_log
                WHERE company_norm = ?
                  AND status IN ('submitted', 'dry_run_ready')
                  AND created_at >= ?
                LIMIT 1
                """,
                (company_norm, cutoff),
            ).fetchone()
            if recent_company:
                return True, f"company_cooldown_{cooldown_days}d"

        return False, ""

    def count_submitted_today(self, include_dry_run: bool = False) -> int:
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        statuses = ("submitted", "dry_run_ready") if include_dry_run else ("submitted",)
        placeholders = ",".join("?" for _ in statuses)
        with self.connect() as conn:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS cnt FROM applications_log
                WHERE status IN ({placeholders})
                  AND created_at LIKE ?
                """,
                (*statuses, f"{today_prefix}%"),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def log_application(
        self,
        *,
        job_id: int,
        company_norm: str,
        title_norm: str,
        status: str,
        answers: dict[str, Any] | None = None,
        cover_note: str = "",
        screenshot_path: str = "",
    ) -> int:
        now = _utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO applications_log (
                    job_id, company_norm, title_norm, status,
                    answers_json, cover_note, screenshot_path, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    company_norm,
                    title_norm,
                    status,
                    json.dumps(answers or {}, ensure_ascii=False),
                    cover_note,
                    screenshot_path,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def mark_notified(self, application_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE applications_log SET notified_at = ? WHERE id = ?",
                (_utc_now_iso(), application_id),
            )

    def log_agent_run(
        self,
        *,
        agent_name: str,
        scraped_count: int = 0,
        matched_count: int = 0,
        submitted_count: int = 0,
        skipped_count: int = 0,
        error_text: str = "",
        started_at: str | None = None,
    ) -> int:
        now = _utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO agent_runs (
                    agent_name, scraped_count, matched_count,
                    submitted_count, skipped_count, error_text,
                    started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    agent_name,
                    scraped_count,
                    matched_count,
                    submitted_count,
                    skipped_count,
                    error_text,
                    started_at or now,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def get_stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            total_jobs = conn.execute("SELECT COUNT(*) FROM jobs_discovered").fetchone()[0]
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM applications_log GROUP BY status"
            ).fetchall()
            by_status = {r["status"]: r["cnt"] for r in rows}
            recent = conn.execute(
                """
                SELECT j.company, j.title, j.match_score, a.status, a.created_at
                FROM applications_log a
                JOIN jobs_discovered j ON j.id = a.job_id
                ORDER BY a.id DESC LIMIT 10
                """
            ).fetchall()
            return {
                "total_jobs_discovered": total_jobs,
                "applications_by_status": by_status,
                "submitted_today": self.count_submitted_today(include_dry_run=False),
                "dry_run_today": self.count_submitted_today(include_dry_run=True),
                "recent_applications": [dict(r) for r in recent],
            }

    def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT j.id, j.company, j.title, j.location, j.source, j.apply_type,
                       j.job_url, j.what_this_job_is, j.match_score, j.discovered_at,
                       COALESCE(a.status, 'discovered') AS application_status
                FROM jobs_discovered j
                LEFT JOIN applications_log a ON a.job_id = j.id
                ORDER BY j.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_applications(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT a.id, j.company, j.title, j.location, j.job_url, j.match_score,
                       j.what_this_job_is, a.status, a.cover_note, a.screenshot_path,
                       a.notified_at, a.created_at
                FROM applications_log a
                JOIN jobs_discovered j ON j.id = a.job_id
                ORDER BY a.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_agent_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_runs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_setting(self, key: str, default: str = "") -> str:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM bot_settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO bot_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
