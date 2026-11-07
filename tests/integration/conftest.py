"""Integration tests run against a live stack (docker compose up).

    IOPS_API_URL         API base URL (default http://localhost:8000)
    IOPS_FAULT_REDIS_URL fault-control Redis, needed by recovery tests
"""

import os
import time

import httpx
import pytest

TERMINAL = {"succeeded", "failed"}


@pytest.fixture(scope="session")
def api() -> httpx.Client:
    url = os.environ.get("IOPS_API_URL", "http://localhost:8000")
    client = httpx.Client(base_url=url, timeout=10)
    try:
        resp = client.get("/health")
    except httpx.HTTPError as exc:
        pytest.skip(f"stack not reachable at {url}: {exc}")
    if resp.status_code != 200:
        pytest.skip(f"stack not healthy at {url}: {resp.text}")
    yield client
    client.close()


def wait_for_terminal(api: httpx.Client, job_id: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    body: dict = {}
    while time.monotonic() < deadline:
        body = api.get(f"/jobs/{job_id}").json()
        if body["status"] in TERMINAL:
            return body
        time.sleep(0.25)
    raise AssertionError(f"job {job_id} not terminal after {timeout}s: {body}")
