import os

from celery import Celery
from celery.signals import setup_logging, worker_init, worker_process_init

from app.config import get_settings
from app.log import configure_logging
from workers import faults

INFERENCE_TASK = "workers.tasks.run_inference"
QUEUE = "inference"

settings = get_settings()

celery_app = Celery("inference_ops", broker=settings.broker_url, include=["workers.tasks"])
celery_app.conf.update(
    task_default_queue=QUEUE,
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_transport_options={
        "visibility_timeout": settings.visibility_timeout,
        # Scan for expired unacked messages on every 10s restore tick (kombu default: every 10th).
        "unacked_restore_throttle": 1,
    },
    broker_connection_retry_on_startup=True,
    enable_utc=True,
)


@setup_logging.connect
def _configure_logging(**_kwargs) -> None:
    configure_logging(settings.log_level)


@worker_init.connect
def _on_worker_init(**_kwargs) -> None:
    faults.register_worker_main(os.getpid())


@worker_process_init.connect
def _on_worker_process_init(**_kwargs) -> None:
    # Pool children must not share the parent's database connections.
    from app.database import engine

    engine.dispose(close=False)
