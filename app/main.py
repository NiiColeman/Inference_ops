import logging
import time
import uuid

from fastapi import FastAPI, Request

from app import __version__
from app.config import get_settings
from app.log import configure_logging
from app.routes import router

configure_logging(get_settings().log_level)
log = logging.getLogger("app.http")

app = FastAPI(title="InferenceOps", version=__version__)
app.include_router(router)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    request.state.request_id = request_id
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        log.info(
            "http_request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": status,
                "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                "request_id": request_id,
            },
        )
