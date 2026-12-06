"""Tests for GET /api/jobs and POST /api/cancel/{job_id}.

The endpoints are tested against hand-inserted job dicts (no network, no
engine) so they stay fast and hermetic. The live cancellation path —
a queued job never taking the lock — is smoke-tested on the box after
deploy, not here.
"""
from fastapi.testclient import TestClient

from app.main import app, jobs

client = TestClient(app)


def _fake_job(job_id: str, username: str, status: str = "pending") -> dict:
    job = {
        "job_id": job_id,
        "status": status,
        "progress": {"current": 0, "total": 0, "message": "Queued…"},
        "result": None,
        "error": None,
        "request": {
            "platform": "chesscom",
            "username": username,
            "time_control": "rapid",
            "game_count": 25,
            "depth": 12,
        },
        "created_at": 1000.0,
        "cancelled": False,
    }
    jobs[job_id] = job
    return job


def test_list_jobs_returns_owner_and_status():
    jobs.clear()
    _fake_job("job-aaa", "VasuliAryan", "running")
    _fake_job("job-bbb", "someone-else", "pending")
    resp = client.get("/api/jobs")
    assert resp.status_code == 200
    listed = resp.json()["jobs"]
    assert [j["job_id"] for j in listed] == ["job-aaa", "job-bbb"]
    assert listed[0]["username"] == "VasuliAryan"
    assert listed[0]["status"] == "running"
    assert listed[1]["username"] == "someone-else"
    assert "result" not in listed[0]
    jobs.clear()


def test_cancel_unknown_job_404():
    jobs.clear()
    resp = client.post("/api/cancel/no-such-job")
    assert resp.status_code == 404


def test_cancel_queued_job_marks_cancelled():
    jobs.clear()
    _fake_job("job-ccc", "someone-else", "pending")
    resp = client.post("/api/cancel/job-ccc")
    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelling"
    assert jobs["job-ccc"]["cancelled"] is True
    jobs.clear()


def test_cancel_finished_job_reports_status():
    jobs.clear()
    _fake_job("job-ddd", "VasuliAryan", "done")
    resp = client.post("/api/cancel/job-ddd")
    assert resp.status_code == 200
    assert resp.json()["status"] == "done"
    assert jobs["job-ddd"]["cancelled"] is False
    jobs.clear()


class _FakeTask:
    """Minimal stand-in for an asyncio Task: records cancel() calls."""

    def __init__(self) -> None:
        self.cancelled = False

    def done(self) -> bool:
        return False

    def cancel(self) -> None:
        self.cancelled = True


def test_cancel_waiting_job_cancels_its_task_at_once():
    jobs.clear()
    job = _fake_job("job-eee", "someone-else", "running")
    task = _FakeTask()
    job["phase"] = "waiting"
    job["task"] = task
    resp = client.post("/api/cancel/job-eee")
    assert resp.status_code == 200
    assert task.cancelled is True
    jobs.clear()


def test_cancel_running_job_does_not_cancel_its_task():
    jobs.clear()
    job = _fake_job("job-fff", "someone-else", "running")
    task = _FakeTask()
    job["phase"] = "analyzing"
    job["task"] = task
    resp = client.post("/api/cancel/job-fff")
    assert resp.status_code == 200
    # A running job stops via the flag after its current game; killing
    # its task mid-analysis would orphan the engine thread.
    assert task.cancelled is False
    assert jobs["job-fff"]["cancelled"] is True
    jobs.clear()
