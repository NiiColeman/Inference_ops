import uuid

from scripts.fixtures import generate_requests
from workers.tasks import run_inference


def _valid_features() -> list[float]:
    return generate_requests(1, seed=1)[0].features


def test_submit_returns_202_and_enqueues(client, enqueued):
    resp = client.post("/jobs", json={"features": _valid_features()})

    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "queued"
    assert uuid.UUID(body["id"])
    assert enqueued == [(body["id"], body["request_id"])]


def test_request_id_header_is_used(client):
    resp = client.post(
        "/jobs", json={"features": _valid_features()}, headers={"X-Request-ID": "req-123"}
    )

    assert resp.status_code == 202
    assert resp.json()["request_id"] == "req-123"
    assert resp.headers["X-Request-ID"] == "req-123"


def test_get_job_returns_queued_job(client):
    job_id = client.post("/jobs", json={"features": _valid_features()}).json()["id"]

    resp = client.get(f"/jobs/{job_id}")

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == job_id
    assert body["status"] == "queued"
    assert body["attempts"] == 0
    assert body["result"] is None


def test_get_job_returns_result_after_inference(client):
    job_id = client.post("/jobs", json={"features": _valid_features()}).json()["id"]
    run_inference.apply(args=[job_id])

    body = client.get(f"/jobs/{job_id}").json()

    assert body["status"] == "succeeded"
    assert body["attempts"] == 1
    assert body["finished_at"] is not None
    assert body["result"]["predictor_version"] == "v1"
    assert len(body["result"]["scores"]) == 4


def test_non_numeric_features_rejected(client, enqueued):
    resp = client.post("/jobs", json={"features": ["a", "b"]})

    assert resp.status_code == 422
    assert enqueued == []


def test_missing_body_rejected(client, enqueued):
    resp = client.post("/jobs", json={})

    assert resp.status_code == 422
    assert enqueued == []


def test_health_reports_components(client):
    resp = client.get("/health")

    body = resp.json()
    assert set(body) == {"status", "database", "broker"}
    assert body["database"] == "ok"
