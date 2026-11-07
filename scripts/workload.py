"""Submit a deterministic workload to the API and record raw per-request measurements.

    python -m scripts.workload --jobs 500 --concurrency 20 --seed 42 --out results/run.jsonl

Each line of --out describes one request: submission HTTP status and latency, the job
id, the terminal status observed by polling, and the server-side timestamps. A summary
of the raw measurements is printed to stdout as JSON.
"""

import argparse
import asyncio
import json
import statistics
import time
from datetime import datetime
from pathlib import Path

import httpx

from scripts.fixtures import generate_requests

TERMINAL = {"succeeded", "failed"}


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1))))
    return round(ordered[k], 3)


def describe(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "mean": round(statistics.fmean(values), 3),
        "p50": percentile(values, 50),
        "p95": percentile(values, 95),
        "p99": percentile(values, 99),
        "max": round(max(values), 3),
    }


def _parse_ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def submit_all(client: httpx.AsyncClient, requests, concurrency: int) -> list[dict]:
    sem = asyncio.Semaphore(concurrency)
    records: list[dict] = []

    async def submit(req) -> None:
        async with sem:
            started = time.perf_counter()
            record = {"index": req.index, "request_id": req.request_id, "kind": req.kind}
            try:
                resp = await client.post(
                    "/jobs", json={"features": req.features},
                    headers={"X-Request-ID": req.request_id},
                )
                record["submit_status"] = resp.status_code
                if resp.status_code == 202:
                    record["job_id"] = resp.json()["id"]
            except httpx.HTTPError as exc:
                record["submit_status"] = None
                record["submit_error"] = type(exc).__name__
            record["submit_ms"] = round((time.perf_counter() - started) * 1000, 3)
            record["submitted_at"] = time.time()
            records.append(record)

    await asyncio.gather(*(submit(r) for r in requests))
    return sorted(records, key=lambda r: r["index"])


async def poll_until_terminal(
    client: httpx.AsyncClient, records: list[dict], timeout: float, interval: float,
    concurrency: int,
) -> None:
    sem = asyncio.Semaphore(concurrency)
    pending = {r["job_id"]: r for r in records if r.get("job_id")}
    deadline = time.monotonic() + timeout

    async def poll(job_id: str, record: dict) -> None:
        async with sem:
            try:
                resp = await client.get(f"/jobs/{job_id}")
            except httpx.HTTPError:
                return
        if resp.status_code != 200:
            return
        body = resp.json()
        record["status"] = body["status"]
        record["attempts"] = body["attempts"]
        if body["status"] in TERMINAL:
            record["observed_terminal_at"] = time.time()
            record["error"] = body["error"]
            record["label"] = (body.get("result") or {}).get("label")
            created, finished = _parse_ts(body["created_at"]), _parse_ts(body["finished_at"])
            if created and finished:
                record["server_completion_ms"] = round(
                    (finished - created).total_seconds() * 1000, 3
                )
            pending.pop(job_id, None)

    while pending and time.monotonic() < deadline:
        await asyncio.gather(*(poll(j, r) for j, r in list(pending.items())))
        if pending:
            await asyncio.sleep(interval)
    for record in pending.values():
        record["timed_out"] = True


def summarize(records: list[dict], wall_s: float, args) -> dict:
    def count_by(key: str) -> dict:
        out: dict = {}
        for r in records:
            out[str(r.get(key))] = out.get(str(r.get(key)), 0) + 1
        return dict(sorted(out.items()))

    accepted = [r for r in records if r.get("job_id")]
    return {
        "label": args.label,
        "seed": args.seed,
        "jobs": args.jobs,
        "concurrency": args.concurrency,
        "invalid_ratio": args.invalid_ratio,
        "wall_seconds": round(wall_s, 3),
        "submit_status": count_by("submit_status"),
        "terminal_status": count_by("status") if accepted else {},
        "attempts": count_by("attempts") if accepted else {},
        "timed_out": sum(1 for r in records if r.get("timed_out")),
        "submit_latency_ms": describe([r["submit_ms"] for r in records]),
        "server_completion_ms": describe(
            [r["server_completion_ms"] for r in records if "server_completion_ms" in r]
        ),
        "observed_completion_ms": describe([
            (r["observed_terminal_at"] - r["submitted_at"]) * 1000
            for r in records if "observed_terminal_at" in r
        ]),
    }


async def run(args) -> None:
    requests = generate_requests(
        args.jobs, seed=args.seed, dim=args.dim, invalid_ratio=args.invalid_ratio,
        label=args.label,
    )
    limits = httpx.Limits(max_connections=args.concurrency * 2)
    async with httpx.AsyncClient(base_url=args.url, timeout=30, limits=limits) as client:
        started = time.perf_counter()
        records = await submit_all(client, requests, args.concurrency)
        if not args.no_wait:
            await poll_until_terminal(
                client, records, args.timeout, args.poll_interval, args.concurrency
            )
        wall = time.perf_counter() - started

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w") as fh:
            for record in records:
                fh.write(json.dumps(record) + "\n")
    print(json.dumps(summarize(records, wall, args), indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--jobs", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--dim", type=int, default=16)
    parser.add_argument("--invalid-ratio", type=float, default=0.0)
    parser.add_argument("--label", default="run")
    parser.add_argument("--timeout", type=float, default=300.0, help="polling deadline (s)")
    parser.add_argument("--poll-interval", type=float, default=0.5)
    parser.add_argument("--no-wait", action="store_true", help="submit only; do not poll")
    parser.add_argument("--out", help="write per-request JSON lines here")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
