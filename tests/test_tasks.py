import uuid

from sqlalchemy import select

from app.models import Job, JobEvent, JobStatus, Prediction
from scripts.fixtures import generate_requests
from workers.inference import Predictor
from workers.tasks import run_inference


def _create_job(db, features) -> str:
    job = Job(request_id="test", features=features, status=JobStatus.QUEUED)
    db.add(job)
    db.commit()
    return str(job.id)


def test_valid_job_succeeds_with_one_prediction(db):
    features = generate_requests(1, seed=5)[0].features
    job_id = _create_job(db, features)

    run_inference.apply(args=[job_id])

    db.expire_all()
    job = db.get(Job, uuid.UUID(job_id))
    assert job.status == JobStatus.SUCCEEDED
    assert job.attempts == 1
    assert job.error is None
    predictions = db.scalars(select(Prediction).where(Prediction.job_id == job.id)).all()
    assert len(predictions) == 1
    expected = Predictor("v1").predict(features)
    assert predictions[0].label == expected.label
    assert predictions[0].scores == expected.scores


def test_lifecycle_events_recorded(db):
    job_id = _create_job(db, generate_requests(1, seed=6)[0].features)

    run_inference.apply(args=[job_id])

    events = db.scalars(
        select(JobEvent.event).where(JobEvent.job_id == uuid.UUID(job_id)).order_by(JobEvent.id)
    ).all()
    assert events == ["started", "committed"]
