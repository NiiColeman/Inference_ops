"""Reset the environment to an empty, known state.

Clears all job/prediction/event rows, drops pending and unacknowledged broker messages
for the inference queue, and disarms all faults. Run it while no workload is active.

    python -m scripts.reset [--keep-faults] [--db-only]
"""

import argparse
import json

import redis
from sqlalchemy import text

from app.config import get_settings
from app.database import engine
from workers import faults
from workers.celery_app import QUEUE

TABLES = ("job_events", "predictions", "jobs")
UNACKED_KEYS = ("unacked", "unacked_index", "unacked_mutex")


def reset_database() -> dict:
    counts = {}
    with engine.begin() as conn:
        for table in TABLES:
            counts[table] = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
        if conn.dialect.name == "postgresql":
            conn.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))
        else:
            for table in TABLES:
                conn.execute(text(f"DELETE FROM {table}"))
    return {"rows_deleted": counts}


def reset_broker() -> dict:
    r = redis.Redis.from_url(get_settings().broker_url)
    # Keep kombu's exchange binding keys; delete only queue contents and unacked bookkeeping.
    keys = [k for k in r.scan_iter(f"{QUEUE}*") if k.decode() == QUEUE or "\x06\x16" in k.decode()]
    keys += [k for k in UNACKED_KEYS if r.exists(k)]
    pending = r.llen(QUEUE)
    unacked = r.hlen("unacked")
    if keys:
        r.delete(*keys)
    return {"pending_dropped": pending, "unacked_dropped": unacked}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep-faults", action="store_true")
    parser.add_argument("--db-only", action="store_true")
    args = parser.parse_args()

    summary = {"database": reset_database()}
    if not args.db_only:
        summary["broker"] = reset_broker()
    if not args.keep_faults and not args.db_only:
        faults.clear()
        summary["faults"] = "cleared"
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
