"""In-process background scrape jobs with on-disk status."""

from __future__ import annotations

import json
import re
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from .config import Settings, runs_dir, safe_child, safe_component
from .export import write_json
from .scrape import scrape
from .security import ScrapeError, audit, clip, redact

_JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_MAX_JOBS = 3
_LOCK = threading.Lock()
_JOBS: dict[str, "Job"] = {}


class Job:
    def __init__(self, job_id: str, request: dict[str, Any], settings: Settings, ctx: Any):
        self.id = job_id
        self.request = request
        self.settings = settings
        self.ctx = ctx
        self.cancel_event = threading.Event()
        self.events: list[dict[str, Any]] = []
        self.status = "queued"
        self.started_at = time.time()
        self.finished_at: float | None = None
        self.result: dict[str, Any] | None = None
        self.error: dict[str, Any] | None = None
        self.thread = threading.Thread(target=self._run, name=f"webscraper-{job_id}", daemon=True)
        self.run_dir = safe_child(runs_dir(), job_id)

    def _record_event(self, event: dict[str, Any]) -> None:
        self.events.append(event)
        self.events = self.events[-25:]

    def _run(self) -> None:
        self.status = "running"
        self._persist()
        try:
            result = scrape(
                self.request,
                settings=self.settings,
                ctx=self.ctx,
                on_event=self._record_event,
                should_cancel=self.cancel_event.is_set,
            )
            self.result = _summary(result)
            self.status = "succeeded"
        except ScrapeError as exc:
            self.error = exc.as_dict()
            self.status = "cancelled" if exc.code == "cancelled" else "failed"
        except Exception as exc:  # keep the thread alive and report a clean error
            self.error = {"code": "internal_error", "message": clip(redact(exc), 500)}
            self.status = "failed"
            audit({"event": "job_error", "run": self.id, "error": traceback.format_exc()[-1500:]})
        finally:
            self.finished_at = time.time()
            self._persist()

    def _persist(self) -> None:
        try:
            write_json(self.run_dir / "job.json", self.snapshot(include_events=True))
        except Exception:
            pass

    def snapshot(self, include_events: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": self.status not in {"failed", "cancelled"},
            "jobId": self.id,
            "status": self.status,
            "startedAt": self.started_at,
            "finishedAt": self.finished_at,
            "elapsedMs": int(((self.finished_at or time.time()) - self.started_at) * 1000),
            "request": {
                "url": redact(str(self.request.get("url") or "")),
                "mode": self.request.get("mode"),
                "maxPages": (self.request.get("pagination") or {}).get("maxPages")
                if isinstance(self.request.get("pagination"), dict)
                else None,
            },
            "result": self.result,
            "error": self.error,
            "runDir": str(self.run_dir),
        }
        if include_events:
            payload["events"] = list(self.events)
        return payload


def _summary(result: dict[str, Any]) -> dict[str, Any]:
    return {
        key: result.get(key)
        for key in (
            "mode",
            "url",
            "runId",
            "runDir",
            "pages",
            "recordCount",
            "inference",
            "artifacts",
            "haltReason",
            "elapsedMs",
            "fetch",
        )
    }


def start_job(request: dict[str, Any], *, settings: Settings, ctx: Any = None) -> dict[str, Any]:
    with _LOCK:
        running = sum(1 for job in _JOBS.values() if job.status in {"queued", "running"})
        if running >= _MAX_JOBS:
            raise ScrapeError(
                f"{running} scrape jobs are already running. Wait for one to finish or cancel it.",
                "too_many_jobs",
                429,
            )
        job_id = safe_component(str(request.get("run_id") or time.strftime("%Y%m%d-%H%M%S") + "-" + str(int(time.time() * 1000) % 100000)))
        if job_id in _JOBS and _JOBS[job_id].status in {"queued", "running"}:
            raise ScrapeError("A job with that id is already running.", "duplicate_job", 409)
        job = Job(job_id, request, settings, ctx)
        job.run_dir.mkdir(parents=True, exist_ok=True)
        _JOBS[job_id] = job
        job._persist()
        job.thread.start()
    return job.snapshot()


def get_job(job_id: str) -> dict[str, Any]:
    job_id = str(job_id or "").strip()
    if not _JOB_ID_RE.match(job_id):
        raise ScrapeError("Invalid job id.", "invalid_job", 400)
    with _LOCK:
        job = _JOBS.get(job_id)
    if job is not None:
        return job.snapshot()
    path = runs_dir() / job_id / "job.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ScrapeError(f"Could not read job state: {exc}", "job_state_error", 500) from exc
    raise ScrapeError(f"No scrape job with id {job_id}.", "job_not_found", 404)


def cancel_job(job_id: str) -> dict[str, Any]:
    job_id = str(job_id or "").strip()
    with _LOCK:
        job = _JOBS.get(job_id)
    if job is None:
        raise ScrapeError(f"No running scrape job with id {job_id}.", "job_not_found", 404)
    if job.status in {"succeeded", "failed", "cancelled"}:
        return job.snapshot()
    job.cancel_event.set()
    job._record_event({"type": "status", "message": "Cancellation requested…"})
    job._persist()
    return job.snapshot()


def list_jobs(limit: int = 20) -> list[dict[str, Any]]:
    with _LOCK:
        jobs = sorted(_JOBS.values(), key=lambda job: job.started_at, reverse=True)[:limit]
    return [job.snapshot(include_events=False) for job in jobs]
