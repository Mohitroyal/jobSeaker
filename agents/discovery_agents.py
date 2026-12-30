"""Agent 2: Parallel Job Discovery Agents.

Collects open roles from Greenhouse, Lever, Ashby, and public job aggregators
(Remotive, Arbeitnow, and optional Adzuna / SerpAPI).
"""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml
from bs4 import BeautifulSoup

from core.guards import hash_url


@dataclass
class DiscoveredJob:
    company: str
    title: str
    location: str
    job_url: str
    source: str
    apply_type: str
    apply_target: str = ""
    jd_text: str = ""
    posted_at: str = ""
    questions: list[dict[str, Any]] = field(default_factory=list)

    @property
    def job_url_hash(self) -> str:
        return hash_url(self.job_url)


def _strip_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    return re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()


def _infer_apply_type(url: str, jd_text: str = "") -> tuple[str, str]:
    lower = (url or "").lower()
    if "greenhouse.io" in lower:
        return "greenhouse_api", url
    if "lever.co" in lower:
        return "lever_form", url
    if "ashbyhq.com" in lower:
        return "ashby_form", url
    email_match = re.search(
        r"\b((?:hr|careers|jobs|talent|recruiting)[a-zA-Z0-9._%+-]*@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})\b",
        jd_text or "",
        re.IGNORECASE,
    )
    if email_match:
        return "email", email_match.group(1)
    return "other", url


def fetch_greenhouse_jobs(slug: str, timeout: float = 15.0) -> list[DiscoveredJob]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    jobs: list[DiscoveredJob] = []
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.json()

    for item in data.get("jobs", []):
        job_url = item.get("absolute_url") or ""
        if not job_url:
            continue
        loc = (item.get("location") or {}).get("name", "")
        jd_text = _strip_html(item.get("content") or "")
        jobs.append(
            DiscoveredJob(
                company=slug.replace("-", " ").title(),
                title=item.get("title", "").strip(),
                location=loc.strip(),
                job_url=job_url,
                source="greenhouse",
                apply_type="greenhouse_api",
                apply_target=f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{item.get('id')}",
                jd_text=jd_text,
                posted_at=item.get("updated_at", ""),
            )
        )
    return jobs


def fetch_lever_jobs(slug: str, timeout: float = 15.0) -> list[DiscoveredJob]:
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    jobs: list[DiscoveredJob] = []
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        items = resp.json()

    if not isinstance(items, list):
        return jobs

    for item in items:
        job_url = item.get("hostedUrl") or item.get("applyUrl") or ""
        if not job_url:
            continue
        categories = item.get("categories") or {}
        loc = categories.get("location") or categories.get("allLocations") or ""
        if isinstance(loc, list):
            loc = ", ".join(str(x) for x in loc)
        jd_text = _strip_html(item.get("description") or item.get("descriptionPlain") or "")
        lists_text = " ".join(
            f"{sec.get('text', '')} {_strip_html(sec.get('content', ''))}"
            for sec in (item.get("lists") or [])
        )
        full_jd = f"{jd_text} {lists_text}".strip()
        jobs.append(
            DiscoveredJob(
                company=slug.replace("-", " ").title(),
                title=(item.get("text") or "").strip(),
                location=str(loc).strip(),
                job_url=job_url,
                source="lever",
                apply_type="lever_form",
                apply_target=item.get("applyUrl") or job_url,
                jd_text=full_jd,
            )
        )
    return jobs


def fetch_ashby_jobs(slug: str, timeout: float = 15.0) -> list[DiscoveredJob]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    jobs: list[DiscoveredJob] = []
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.json()

    for item in data.get("jobs", []):
        job_url = item.get("jobUrl") or item.get("applyUrl") or ""
        if not job_url:
            continue
        loc = item.get("location") or ("Remote" if item.get("isRemote") else "")
        jd_text = _strip_html(item.get("descriptionHtml") or item.get("descriptionPlain") or "")
        jobs.append(
            DiscoveredJob(
                company=slug.replace("-", " ").title(),
                title=(item.get("title") or "").strip(),
                location=str(loc).strip(),
                job_url=job_url,
                source="ashby",
                apply_type="ashby_form",
                apply_target=item.get("applyUrl") or job_url,
                jd_text=jd_text,
                posted_at=item.get("publishedAt", ""),
            )
        )
    return jobs


def fetch_remotive_jobs(query: str, timeout: float = 15.0) -> list[DiscoveredJob]:
    url = "https://remotive.com/api/remote-jobs"
    jobs: list[DiscoveredJob] = []
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url, params={"search": query, "limit": 25})
        resp.raise_for_status()
        data = resp.json()

    for item in data.get("jobs", []):
        job_url = item.get("url") or ""
        if not job_url:
            continue
        jd_text = _strip_html(item.get("description") or "")
        apply_type, apply_target = _infer_apply_type(job_url, jd_text)
        jobs.append(
            DiscoveredJob(
                company=(item.get("company_name") or "").strip(),
                title=(item.get("title") or "").strip(),
                location=(item.get("candidate_required_location") or "Remote").strip(),
                job_url=job_url,
                source="remotive",
                apply_type=apply_type,
                apply_target=apply_target,
                jd_text=jd_text,
                posted_at=item.get("publication_date", ""),
            )
        )
    return jobs


def fetch_arbeitnow_jobs(timeout: float = 15.0) -> list[DiscoveredJob]:
    url = "https://www.arbeitnow.com/api/job-board-api"
    jobs: list[DiscoveredJob] = []
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.json()

    for item in data.get("data", [])[:50]:
        job_url = item.get("url") or ""
        if not job_url:
            continue
        jd_text = _strip_html(item.get("description") or "")
        apply_type, apply_target = _infer_apply_type(job_url, jd_text)
        loc = "Remote" if item.get("remote") else (item.get("location") or "")
        jobs.append(
            DiscoveredJob(
                company=(item.get("company_name") or "").strip(),
                title=(item.get("title") or "").strip(),
                location=str(loc).strip(),
                job_url=job_url,
                source="arbeitnow",
                apply_type=apply_type,
                apply_target=apply_target,
                jd_text=jd_text,
            )
        )
    return jobs


def fetch_adzuna_jobs(query: str, timeout: float = 15.0) -> list[DiscoveredJob]:
    app_id = os.getenv("ADZUNA_APP_ID", "").strip()
    app_key = os.getenv("ADZUNA_APP_KEY", "").strip()
    country = os.getenv("ADZUNA_COUNTRY", "in").strip()
    if not app_id or not app_key:
        return []

    url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/1"
    params = {
        "app_id": app_id,
        "app_key": app_key,
        "what": query,
        "results_per_page": 20,
        "max_days_old": 2,
    }
    jobs: list[DiscoveredJob] = []
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()

    for item in data.get("results", []):
        job_url = item.get("redirect_url") or ""
        if not job_url:
            continue
        jd_text = item.get("description") or ""
        apply_type, apply_target = _infer_apply_type(job_url, jd_text)
        company = ((item.get("company") or {}).get("display_name") or "").strip()
        loc = ((item.get("location") or {}).get("display_name") or "").strip()
        jobs.append(
            DiscoveredJob(
                company=company,
                title=(item.get("title") or "").strip(),
                location=loc,
                job_url=job_url,
                source="adzuna",
                apply_type=apply_type,
                apply_target=apply_target,
                jd_text=jd_text,
                posted_at=item.get("created", ""),
            )
        )
    return jobs


def fetch_serpapi_jobs(query: str, timeout: float = 15.0) -> list[DiscoveredJob]:
    api_key = os.getenv("SERPAPI_KEY", "").strip()
    if not api_key:
        return []

    url = "https://serpapi.com/search.json"
    params = {
        "engine": "google_jobs",
        "q": query,
        "api_key": api_key,
    }
    jobs: list[DiscoveredJob] = []
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()

    for item in data.get("jobs_results", []):
        apply_options = item.get("apply_options") or []
        job_url = (apply_options[0].get("link") if apply_options else "") or item.get("share_link") or ""
        if not job_url:
            continue
        jd_text = item.get("description") or ""
        apply_type, apply_target = _infer_apply_type(job_url, jd_text)
        jobs.append(
            DiscoveredJob(
                company=(item.get("company_name") or "").strip(),
                title=(item.get("title") or "").strip(),
                location=(item.get("location") or "").strip(),
                job_url=job_url,
                source="serpapi_google_jobs",
                apply_type=apply_type,
                apply_target=apply_target,
                jd_text=jd_text,
            )
        )
    return jobs


def discover_all_jobs(
    companies_yaml_path: str | Path = "inputs/companies.yaml",
    max_workers: int = 8,
) -> tuple[list[DiscoveredJob], list[str]]:
    """Run all configured discovery collectors in parallel and deduplicate by URL hash."""
    cfg_path = Path(companies_yaml_path)
    cfg: dict[str, Any] = {}
    if cfg_path.exists():
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}

    tasks: list[tuple[str, Any, tuple[Any, ...]]] = []
    for slug in cfg.get("greenhouse", []) or []:
        tasks.append((f"greenhouse:{slug}", fetch_greenhouse_jobs, (slug,)))
    for slug in cfg.get("lever", []) or []:
        tasks.append((f"lever:{slug}", fetch_lever_jobs, (slug,)))
    for slug in cfg.get("ashby", []) or []:
        tasks.append((f"ashby:{slug}", fetch_ashby_jobs, (slug,)))
    for q in cfg.get("search_queries", []) or []:
        tasks.append((f"remotive:{q}", fetch_remotive_jobs, (q,)))
        tasks.append((f"adzuna:{q}", fetch_adzuna_jobs, (q,)))
        tasks.append((f"serpapi:{q}", fetch_serpapi_jobs, (q,)))
    tasks.append(("arbeitnow", fetch_arbeitnow_jobs, ()))

    seen_hashes: set[str] = set()
    all_jobs: list[DiscoveredJob] = []
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {pool.submit(fn, *args): label for label, fn, args in tasks}
        for fut in as_completed(future_map):
            label = future_map[fut]
            try:
                batch = fut.result()
                for job in batch:
                    h = job.job_url_hash
                    if h not in seen_hashes and job.title:
                        seen_hashes.add(h)
                        all_jobs.append(job)
            except Exception as exc:
                errors.append(f"{label}: {exc}")

    return all_jobs, errors
