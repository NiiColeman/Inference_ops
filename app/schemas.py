import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models import Job, JobStatus


class JobCreate(BaseModel):
    features: list[float]


class JobAccepted(BaseModel):
    id: uuid.UUID
    request_id: str
    status: JobStatus


class PredictionOut(BaseModel):
    label: int
    scores: list[float]
    predictor_version: str
    created_at: datetime


class JobOut(BaseModel):
    id: uuid.UUID
    request_id: str
    status: JobStatus
    attempts: int
    error: str | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    result: PredictionOut | None

    @classmethod
    def from_job(cls, job: Job) -> "JobOut":
        result = None
        if job.predictions:
            prediction = job.predictions[0]
            result = PredictionOut(
                label=prediction.label,
                scores=prediction.scores,
                predictor_version=prediction.predictor_version,
                created_at=prediction.created_at,
            )
        return cls(
            id=job.id,
            request_id=job.request_id,
            status=job.status,
            attempts=job.attempts,
            error=job.error,
            created_at=job.created_at,
            updated_at=job.updated_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
            result=result,
        )


class HealthOut(BaseModel):
    status: str
    database: str
    broker: str
