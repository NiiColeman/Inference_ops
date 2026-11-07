from concurrent.futures import ThreadPoolExecutor

import pytest

from scripts.fixtures import generate_requests
from tests.integration.conftest import wait_for_terminal

pytestmark = pytest.mark.integration


def test_concurrent_submissions_all_complete(api):
    requests = generate_requests(40, seed=202, label="concurrency")

    def submit(req):
        return api.post(
            "/jobs", json={"features": req.features}, headers={"X-Request-ID": req.request_id}
        )

    with ThreadPoolExecutor(max_workers=10) as pool:
        responses = list(pool.map(submit, requests))

    assert [r.status_code for r in responses] == [202] * len(requests)
    job_ids = [r.json()["id"] for r in responses]
    assert len(set(job_ids)) == len(job_ids)

    results = [wait_for_terminal(api, job_id, timeout=60) for job_id in job_ids]
    assert {r["status"] for r in results} == {"succeeded"}
    assert all(r["result"] is not None for r in results)
