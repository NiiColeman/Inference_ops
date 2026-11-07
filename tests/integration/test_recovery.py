import os

import pytest
import redis

from scripts.fixtures import generate_requests
from tests.integration.conftest import wait_for_terminal
from workers import faults

pytestmark = [pytest.mark.integration, pytest.mark.slow]

VISIBILITY_TIMEOUT = int(os.environ.get("IOPS_VISIBILITY_TIMEOUT", "30"))


@pytest.fixture
def fault_redis():
    url = os.environ.get("IOPS_FAULT_REDIS_URL", "redis://localhost:6379/1")
    r = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=1)
    try:
        r.ping()
    except redis.RedisError as exc:
        pytest.skip(f"fault redis not reachable at {url}: {exc}")
    faults.clear(r=r)
    yield r
    faults.clear(r=r)


def test_job_recovers_after_worker_killed_before_commit(api, fault_redis):
    faults.arm("before_commit", "kill_worker", count=1, r=fault_redis)
    req = generate_requests(1, seed=303, label="recovery")[0]

    job_id = api.post("/jobs", json={"features": req.features}).json()["id"]
    body = wait_for_terminal(api, job_id, timeout=VISIBILITY_TIMEOUT + 60)

    assert faults.status(r=fault_redis)["before_commit"]["remaining"] <= 0
    assert body["status"] == "succeeded"
    assert body["attempts"] >= 2
