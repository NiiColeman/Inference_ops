import logging
import uuid

from celery import Task

from app.config import get_settings
from app.database import session_scope
from app.models import Job, JobEvent, JobStatus, Prediction, utcnow
from workers import faults
from workers.celery_app import INFERENCE_TASK, celery_app
from workers.inference import get_predictor

log = logging.getLogger("workers.tasks")
settings = get_settings()


def record_event(
    job_id: str,
    event: str,
    worker: str | None = None,
    attempt: int | None = None,
    detail: dict | None = None,
) -> None:
    with session_scope() as db:
        db.add(
            JobEvent(
                job_id=uuid.UUID(job_id), event=event, worker=worker, attempt=attempt, detail=detail
            )
        )


class InferenceTask(Task):
    def on_failure(self, exc, task_id, args, kwargs, einfo):
        job_id = args[0]
        error = f"{type(exc).__name__}: {exc}"
        with session_scope() as db:
            job = db.get(Job, uuid.UUID(job_id))
            if job is not None:
                job.status = JobStatus.FAILED
                job.error = error
                job.finished_at = utcnow()
                db.add(JobEvent(job_id=job.id, event="failed", attempt=job.attempts,
                                worker=self.request.hostname, detail={"error": error}))
        log.error("task_failed", extra={"job_id": job_id, "task_id": task_id, "error": error})


@celery_app.task(
    bind=True,
    base=InferenceTask,
    name=INFERENCE_TASK,
    autoretry_for=(Exception,),
    max_retries=settings.task_max_retries,
    retry_backoff=settings.task_retry_backoff,
    retry_backoff_max=settings.task_retry_backoff_max,
    retry_jitter=False,
)
def run_inference(self, job_id: str) -> None:
    worker = self.request.hostname or "unknown"
    delivery = self.request.delivery_info or {}
    context = {
        "job_id": job_id,
        "task_id": self.request.id,
        "worker": worker,
        "retries": self.request.retries,
        "redelivered": bool(delivery.get("redelivered")),
        "request_id": getattr(self.request, "request_id", None),
    }

    with session_scope() as db:
        job = db.get(Job, uuid.UUID(job_id))
        job.status = JobStatus.RUNNING
        job.attempts += 1
        job.started_at = utcnow()
        attempt = job.attempts
        features = list(job.features)
        db.add(JobEvent(job_id=job.id, event="started", worker=worker, attempt=attempt,
                        detail={"retries": context["retries"],
                                "redelivered": context["redelivered"]}))
    log.info("task_started", extra={**context, "attempt": attempt})

    def on_fault(spec: dict) -> None:
        record_event(job_id, "fault_injected", worker, attempt,
                     {"point": spec["point"], "mode": spec["mode"]})

    faults.checkpoint("before_predict", worker=worker, job_id=job_id, on_fire=on_fault)

    try:
        result = get_predictor().predict(features)
    except Exception as exc:
        record_event(job_id, "attempt_failed", worker, attempt,
                     {"error": f"{type(exc).__name__}: {exc}"})
        log.warning("task_attempt_failed",
                    extra={**context, "attempt": attempt, "error": str(exc)})
        raise

    faults.checkpoint("before_commit", worker=worker, job_id=job_id, on_fire=on_fault)

    with session_scope() as db:
        job = db.get(Job, uuid.UUID(job_id))
        db.add(
            Prediction(
                job_id=job.id,
                predictor_version=result.version,
                label=result.label,
                scores=result.scores,
                worker=worker,
                attempt=attempt,
            )
        )
        job.status = JobStatus.SUCCEEDED
        job.error = None
        job.finished_at = utcnow()
        db.add(JobEvent(job_id=job.id, event="committed", worker=worker, attempt=attempt))
    log.info("task_committed", extra={**context, "attempt": attempt, "label": result.label})

    faults.checkpoint("after_commit", worker=worker, job_id=job_id, on_fire=on_fault)
