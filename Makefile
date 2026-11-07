COMPOSE ?= docker compose
API_URL ?= http://localhost:8000
EXEC := $(COMPOSE) exec -T api
ARGS ?=

.PHONY: up wait down clean ps logs restart-workers reset lint test test-integration \
        test-all workload metrics fault psql

up:                ## build and start the full stack, wait for health
	$(COMPOSE) up -d --build
	$(MAKE) wait

wait:              ## block until GET /health returns 200 (60s max)
	@n=0; until curl -fsS $(API_URL)/health >/dev/null 2>&1; do \
	  n=`expr $$n + 1`; \
	  if [ $$n -ge 60 ]; then echo "stack not healthy after 60s"; $(COMPOSE) ps; exit 1; fi; \
	  sleep 1; \
	done; echo "stack healthy"

down:
	$(COMPOSE) down

clean:             ## stop and delete volumes
	$(COMPOSE) down -v --remove-orphans

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f api worker-1 worker-2

restart-workers:
	$(COMPOSE) restart worker-1 worker-2

reset:             ## empty tables, broker queue and faults
	$(EXEC) python -m scripts.reset $(ARGS)

lint:
	$(COMPOSE) run --rm --no-deps -T api ruff check .

test:              ## unit + contract tests (isolated SQLite DB)
	$(COMPOSE) run --rm --no-deps -T api pytest $(ARGS)

test-integration:  ## tests against the running stack
	$(EXEC) pytest -m integration $(ARGS)

test-all: test test-integration

workload:          ## e.g. make workload ARGS="--jobs 500 --concurrency 20 --out results/b.jsonl"
	$(EXEC) python -m scripts.workload $(ARGS)

metrics:
	$(EXEC) python -m scripts.collect_metrics $(ARGS)

fault:             ## e.g. make fault ARGS="arm --point after_commit --mode kill_worker"
	$(EXEC) python -m scripts.inject_fault $(ARGS)

psql:
	$(COMPOSE) exec postgres psql -U inference inference
