"""Deterministic fault injection for workers.

Faults are armed in Redis (see scripts/inject_fault.py) and consumed by workers at
named checkpoints inside the task lifecycle. Each armed fault fires a fixed number of
times, optionally only on a named worker.

Modes:
  kill_worker   SIGKILL the worker's main process (the whole worker goes away).
  exit_process  Exit the process executing the task (a pool child under prefork).
  raise_error   Raise ConnectionError from the checkpoint.
  delay         Sleep for delay_ms, then continue.
"""

import json
import logging
import os
import signal
import sys
import time
from collections.abc import Callable

import redis

from app.config import get_settings

log = logging.getLogger("workers.faults")

FAULTS_KEY = "inference_ops:faults"
POINTS = ("before_predict", "before_commit", "after_commit")
MODES = ("kill_worker", "exit_process", "raise_error", "delay")

_main_pid: int | None = None
_client: redis.Redis | None = None


def register_worker_main(pid: int) -> None:
    global _main_pid
    _main_pid = pid


def client() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis.from_url(
            get_settings().fault_redis_url,
            socket_timeout=0.5,
            socket_connect_timeout=0.5,
            decode_responses=True,
        )
    return _client


def _remaining_key(point: str) -> str:
    return f"{FAULTS_KEY}:{point}:remaining"


def arm(
    point: str,
    mode: str,
    count: int = 1,
    worker: str | None = None,
    delay_ms: int = 0,
    r: redis.Redis | None = None,
) -> dict:
    """Arm a fault. count < 0 means fire on every pass through the checkpoint."""
    if point not in POINTS:
        raise ValueError(f"unknown point {point!r}; expected one of {POINTS}")
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; expected one of {MODES}")
    r = r or client()
    spec = {"point": point, "mode": mode, "count": count, "worker": worker, "delay_ms": delay_ms}
    pipe = r.pipeline()
    pipe.hset(FAULTS_KEY, point, json.dumps(spec))
    pipe.set(_remaining_key(point), count)
    pipe.execute()
    return spec


def clear(point: str | None = None, r: redis.Redis | None = None) -> None:
    r = r or client()
    points = [point] if point else list(POINTS)
    pipe = r.pipeline()
    for p in points:
        pipe.hdel(FAULTS_KEY, p)
        pipe.delete(_remaining_key(p))
    pipe.execute()


def status(r: redis.Redis | None = None) -> dict[str, dict]:
    r = r or client()
    out = {}
    for point, raw in r.hgetall(FAULTS_KEY).items():
        spec = json.loads(raw)
        spec["remaining"] = int(r.get(_remaining_key(point)) or 0)
        out[point] = spec
    return out


def _worker_matches(selector: str, worker: str) -> bool:
    return worker == selector or worker.split("@", 1)[0] == selector


def _claim(point: str, worker: str) -> dict | None:
    r = client()
    raw = r.hget(FAULTS_KEY, point)
    if not raw:
        return None
    spec = json.loads(raw)
    if spec.get("worker") and not _worker_matches(spec["worker"], worker):
        return None
    if spec["count"] >= 0 and r.decr(_remaining_key(point)) < 0:
        return None
    return spec


def checkpoint(
    point: str,
    *,
    worker: str,
    job_id: str,
    on_fire: Callable[[dict], None] | None = None,
) -> None:
    if not get_settings().faults_enabled:
        return
    try:
        spec = _claim(point, worker)
    except redis.RedisError:
        log.debug("fault_lookup_failed", extra={"point": point})
        return
    if spec is None:
        return

    log.warning(
        "fault_injected",
        extra={"point": point, "mode": spec["mode"], "worker": worker, "job_id": job_id},
    )
    if on_fire is not None:
        on_fire(spec)
    _trigger(spec)


def _trigger(spec: dict) -> None:
    mode = spec["mode"]
    if mode == "delay":
        time.sleep(spec.get("delay_ms", 0) / 1000)
        return
    if mode == "raise_error":
        raise ConnectionError(f"injected fault at {spec['point']}")

    sys.stdout.flush()
    sys.stderr.flush()
    if mode == "exit_process":
        os._exit(1)
    if mode == "kill_worker":
        os.kill(_main_pid or os.getpid(), signal.SIGKILL)
        os._exit(1)
