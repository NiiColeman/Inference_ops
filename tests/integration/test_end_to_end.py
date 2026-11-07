import pytest

from scripts.fixtures import generate_requests
from tests.integration.conftest import wait_for_terminal
from workers.inference import Predictor

pytestmark = pytest.mark.integration


def test_health(api):
    assert api.get("/health").json() == {"status": "ok", "database": "ok", "broker": "ok"}


def test_job_completes_with_expected_prediction(api):
    req = generate_requests(1, seed=101, label="e2e")[0]

    resp = api.post(
        "/jobs", json={"features": req.features}, headers={"X-Request-ID": req.request_id}
    )
    assert resp.status_code == 202

    body = wait_for_terminal(api, resp.json()["id"], timeout=30)
    assert body["status"] == "succeeded"
    assert body["request_id"] == req.request_id
    expected = Predictor(body["result"]["predictor_version"]).predict(req.features)
    assert body["result"]["label"] == expected.label
    assert body["result"]["scores"] == expected.scores
