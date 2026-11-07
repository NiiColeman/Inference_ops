# InferenceOps

A small asynchronous CPU inference service. Clients submit feature vectors over REST,
jobs are queued through Redis to two Celery workers, and job state and predictions are
stored in PostgreSQL.

```
            ┌──────────┐   POST /jobs    ┌───────────┐  send_task   ┌─────────┐
 client ──▶ │ FastAPI  │ ──────────────▶ │ PostgreSQL│              │  Redis  │
            │  (api)   │ ── enqueue ────────────────────────────────▶ │ broker  │
            └──────────┘                 └───────────┘              └────┬────┘
                 ▲  GET /jobs/{id}             ▲                        │
                 └─────────────────────────────┤               ┌────────┴────────┐
                                               │               ▼                 ▼
                                               └──────── worker-1          worker-2
                                                    (Celery, prefork, deterministic predictor)
```

## Quick start

Requires Docker with Compose v2. All images are multi-arch (amd64/arm64).

```bash
make up                # build, migrate, start postgres, redis, api, worker-1, worker-2
make test              # unit + contract tests (isolated SQLite DB, no stack needed)
make test-integration  # end-to-end tests against the running stack
make down              # stop (make clean also deletes the database volume)
```

```bash
curl -s -XPOST localhost:8000/jobs -H 'content-type: application/json' \
     -d '{"features":[0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8,0.9,1.0,1.1,1.2,1.3,1.4,1.5,1.6]}'
# {"id":"…","request_id":"…","status":"queued"}
curl -s localhost:8000/jobs/<id>
```

Source is bind-mounted into the containers: after editing code run
`make restart-workers` (or `docker compose restart api`) — no rebuild needed. Schema
changes go in `migrations/versions/` and are applied by the `migrate` service on `make up`
(or `docker compose run --rm migrate`).

## API

| Method | Path          | Description                                                        |
|--------|---------------|--------------------------------------------------------------------|
| POST   | `/jobs`       | Body `{"features": [float, …]}`. Returns `202` with the job id.     |
| GET    | `/jobs/{id}`  | Job status (`queued`, `running`, `succeeded`, `failed`), attempts, timestamps, error and result. |
| GET    | `/health`     | `200` when database and broker are reachable, `503` otherwise.     |

Send `X-Request-ID` to correlate a request across API and worker logs; one is generated
otherwise and echoed in the response header.

## Data model

- `jobs` — one row per logical job: status, features, attempt count, error, timestamps.
- `predictions` — prediction rows written by workers (label, scores, predictor version,
  worker, attempt).
- `job_events` — worker lifecycle events per attempt (`started`, `attempt_failed`,
  `committed`, `failed`, `fault_injected`).

`make psql` opens a SQL shell.

## Predictor

`workers/inference.py` is a fixed-weight MLP over 16-dimensional synthetic vectors. Weights
are derived from a per-version seed (`v1`, `v2`), so outputs are deterministic and the two
versions are distinguishable. `IOPS_INFERENCE_HIDDEN_DIM` and `IOPS_INFERENCE_DEPTH`
scale the CPU cost per job. No model files or datasets are needed.

## Operating the environment

All tools run inside the api container through `make`, with arguments in `ARGS`. They
can also be run directly with `python -m scripts.<name>` given the `IOPS_*` variables.

### Reset

```bash
make reset                      # empty tables, drop queued/unacked messages, disarm faults
make reset ARGS=--keep-faults
```

Run it while no workload is active.

### Workload

Deterministic for a given `--seed`; reports raw per-request measurements.

```bash
make workload ARGS="--jobs 500 --concurrency 20 --seed 42 --label baseline --out results/baseline.jsonl"
make workload ARGS="--jobs 200 --invalid-ratio 0.2"      # mix in empty / short / long vectors
make workload ARGS="--jobs 500 --no-wait"                # submit only
```

The summary covers HTTP status counts, terminal states, attempts, submission latency, and
completion latency (server-side `finished_at - created_at`, and as observed by polling). The
JSON-lines file in `results/` holds one record per request.

### Database metrics

```bash
make metrics ARGS="--out results/baseline-metrics.json"
```

Reports jobs by status, the attempts histogram, prediction rows (total, per job and per
worker), event counts, top errors, non-terminal jobs, and completion/start-delay
distributions.

### Fault injection

Faults are armed in Redis and fire at named checkpoints in the worker task, a fixed number
of times, optionally on one worker only.

| Point            | Location in the task                                   |
|------------------|--------------------------------------------------------|
| `before_predict` | after the job is marked running, before inference      |
| `before_commit`  | after inference, before the result transaction         |
| `after_commit`   | after the result transaction, before the task returns  |

| Mode           | Effect                                                         |
|----------------|----------------------------------------------------------------|
| `kill_worker`  | SIGKILL the worker's main process (container restarts)         |
| `exit_process` | exit the pool process running the task                         |
| `raise_error`  | raise `ConnectionError`                                        |
| `delay`        | sleep `--delay-ms`, then continue                              |

```bash
make fault ARGS="arm --point after_commit --mode kill_worker --count 1 --worker worker-1"
make fault ARGS="arm --point before_predict --mode delay --delay-ms 200 --count -1"
make fault ARGS=list
make fault ARGS=clear
```

You can also stop containers directly: `docker compose kill worker-1`,
`docker compose restart worker-2`.

### Logs

`make logs` follows api and worker logs. Every line is a JSON object with `job_id`,
`request_id`, `worker`, `attempt`, `retries` and `redelivered` where applicable.

## Configuration

Set these in `.env` (see `.env.example`) or the environment.

| Variable                     | Default | Meaning                                         |
|------------------------------|---------|-------------------------------------------------|
| `WORKER_CONCURRENCY`         | `2`     | pool processes per worker container             |
| `IOPS_PREDICTOR_VERSION`     | `v1`    | predictor version loaded by workers             |
| `IOPS_TASK_MAX_RETRIES`      | `3`     | task retry limit                                |
| `IOPS_TASK_RETRY_BACKOFF`    | `1`     | retry backoff base (s), exponential             |
| `IOPS_TASK_RETRY_BACKOFF_MAX`| `8`     | retry backoff cap (s)                           |
| `IOPS_VISIBILITY_TIMEOUT`    | `30`    | broker visibility timeout for unacked messages (s) |
| `IOPS_INFERENCE_HIDDEN_DIM`  | `256`   | predictor hidden width                          |
| `IOPS_INFERENCE_DEPTH`       | `4`     | predictor hidden layers                         |
| `IOPS_FAULTS_ENABLED`        | `true`  | honour armed faults                             |
| `API_PORT`                   | `8000`  | host port for the API (bound to 127.0.0.1)      |

Credentials in `compose.yaml` are local, disposable values. Only the API port is published,
and the database and broker sit on an internal network.

## Tests

```
tests/
  test_api_contract.py     HTTP contract (TestClient, enqueue stubbed)
  test_tasks.py            worker task against the test database
  test_inference.py        predictor determinism and versioning
  integration/             live stack: end-to-end, concurrency, recovery (marker: integration)
```

`pytest` runs unit and contract tests against a throwaway SQLite database. Set
`IOPS_TEST_DATABASE_URL` to use a disposable PostgreSQL database instead. It never uses
`IOPS_DATABASE_URL`. `pytest -m integration` targets `IOPS_API_URL` (default
`http://localhost:8000`). The recovery test waits for broker redelivery, roughly the
visibility timeout plus 10 s.

## Layout

```
app/          main.py routes.py schemas.py config.py database.py models.py log.py
workers/      celery_app.py tasks.py inference.py faults.py
migrations/   Alembic environment and versions
scripts/      workload.py reset.py inject_fault.py collect_metrics.py fixtures.py
tests/        unit, contract and integration tests
compose.yaml  Dockerfile  Makefile  requirements*.txt  .github/workflows/ci.yml
```
