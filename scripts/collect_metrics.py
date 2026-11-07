"""Report raw counts from the database for the current run.

    python -m scripts.collect_metrics [--out results/metrics.json]
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Job, JobEvent, JobStatus, Prediction
from scripts.workload import describe

TERMINAL = (JobStatus.SUCCEEDED, JobStatus.FAILED)


def _histogram(rows) -> dict:
    return {str(k): v for k, v in sorted(rows, key=lambda kv: (kv[0] is None, kv[0]))}


def _aware(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def collect() -> dict:
    now = datetime.now(UTC)
    with SessionLocal() as db:
        jobs_by_status = dict(
            db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
        )
        attempts = db.execute(select(Job.attempts, func.count()).group_by(Job.attempts)).all()

        per_job = (
            select(Job.id, func.count(Prediction.id).label("n"))
            .outerjoin(Prediction, Prediction.job_id == Job.id)
            .group_by(Job.id)
            .subquery()
        )
        rows_per_job = db.execute(select(per_job.c.n, func.count()).group_by(per_job.c.n)).all()

        events = dict(
            db.execute(select(JobEvent.event, func.count()).group_by(JobEvent.event)).all()
        )
        errors = db.execute(
            select(Job.error, func.count())
            .where(Job.error.is_not(None))
            .group_by(Job.error)
            .order_by(func.count().desc())
            .limit(20)
        ).all()
        by_worker = dict(
            db.execute(select(Prediction.worker, func.count()).group_by(Prediction.worker)).all()
        )

        completed = db.execute(
            select(Job.created_at, Job.started_at, Job.finished_at)
            .where(Job.status.in_(TERMINAL), Job.finished_at.is_not(None))
        ).all()
        non_terminal = db.execute(
            select(Job.status, Job.updated_at).where(Job.status.not_in(TERMINAL))
        ).all()

    completion_ms = [(_aware(f) - _aware(c)).total_seconds() * 1000 for c, _, f in completed]
    queue_ms = [(_aware(s) - _aware(c)).total_seconds() * 1000 for c, s, _ in completed if s]
    oldest_non_terminal_s = (
        round(max((now - _aware(u)).total_seconds() for _, u in non_terminal), 3)
        if non_terminal
        else None
    )

    return {
        "collected_at": now.isoformat(),
        "jobs_total": sum(jobs_by_status.values()),
        "jobs_by_status": jobs_by_status,
        "attempts_histogram": _histogram(attempts),
        "prediction_rows_total": sum(n * c for n, c in rows_per_job),
        "prediction_rows_per_job_histogram": _histogram(rows_per_job),
        "prediction_rows_by_worker": by_worker,
        "events": events,
        "errors": [{"error": e, "count": c} for e, c in errors],
        "non_terminal_jobs": len(non_terminal),
        "oldest_non_terminal_seconds_since_update": oldest_non_terminal_s,
        "completion_ms": describe(completion_ms),
        "start_delay_ms": describe(queue_ms),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out")
    args = parser.parse_args()
    metrics = collect()
    text = json.dumps(metrics, indent=2, default=str)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
