import logging
import uuid
from typing import Annotated

import redis
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Job, JobStatus
from app.schemas import HealthOut, JobAccepted, JobCreate, JobOut
from workers.celery_app import INFERENCE_TASK, celery_app

log = logging.getLogger("app.routes")
router = APIRouter()

DbSession = Annotated[Session, Depends(get_db)]

_broker_client: redis.Redis | None = None


def _broker() -> redis.Redis:
    global _broker_client
    if _broker_client is None:
        _broker_client = redis.Redis.from_url(
            get_settings().broker_url, socket_timeout=1, socket_connect_timeout=1
        )
    return _broker_client


def enqueue_inference(job_id: uuid.UUID, request_id: str) -> None:
    celery_app.send_task(INFERENCE_TASK, args=[str(job_id)], headers={"request_id": request_id})


@router.post("/jobs", status_code=202, response_model=JobAccepted)
def create_job(payload: JobCreate, request: Request, db: DbSession) -> JobAccepted:
    request_id = request.state.request_id
    job = Job(request_id=request_id, features=payload.features, status=JobStatus.QUEUED)
    db.add(job)
    db.commit()

    enqueue_inference(job.id, request_id)
    log.info("job_submitted", extra={"job_id": str(job.id), "request_id": request_id})
    return JobAccepted(id=job.id, request_id=request_id, status=JobStatus.QUEUED)


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str, db: DbSession) -> JobOut:
    job = db.get(Job, uuid.UUID(job_id))
    return JobOut.from_job(job)


@router.get("/health", response_model=HealthOut)
def health(response: Response, db: DbSession) -> HealthOut:
    database = broker = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        log.exception("health_database_failed")
        database = "error"
    try:
        _broker().ping()
    except Exception:
        log.warning("health_broker_failed")
        broker = "error"

    healthy = database == "ok" and broker == "ok"
    if not healthy:
        response.status_code = 503
    return HealthOut(status="ok" if healthy else "degraded", database=database, broker=broker)
