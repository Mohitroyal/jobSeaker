"""Unit tests for Render FastAPI control backend."""

from fastapi.testclient import TestClient

from api import app


client = TestClient(app)


def test_health_and_stats():
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_stats = client.get("/api/stats")
    assert r_stats.status_code == 200
    data = r_stats.json()
    assert "total_jobs_discovered" in data
    assert "dry_run" in data


def test_config_update_and_jobs_list():
    r_patch = client.patch("/api/config", json={"min_match_score": 80, "dry_run": True})
    assert r_patch.status_code == 200
    assert r_patch.json()["min_match_score"] == 80
    assert r_patch.json()["dry_run"] is True

    r_jobs = client.get("/api/jobs")
    assert r_jobs.status_code == 200
    assert "jobs" in r_jobs.json()
