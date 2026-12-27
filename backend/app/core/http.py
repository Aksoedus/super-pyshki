import json
import logging
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError

logger = logging.getLogger("super_pyshki.http")


def install_http_handlers(app: FastAPI) -> None:
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        # FastAPI's default validation output can echo token/credential inputs.
        return JSONResponse({"code": "INVALID_INPUT"}, status_code=422)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        started = perf_counter()
        request_id = getattr(request.state, "request_id", None) or uuid4().hex
        error_code = None
        try:
            response = await call_next(request)
        except Exception:
            # Never include exception text, query, request body, headers or secrets.
            error_code = "INTERNAL_ERROR"
            response = JSONResponse(
                status_code=500,
                content={"code": error_code, "message": "Internal server error", "request_id": request_id},
            )
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        record = {
            "timestamp": datetime.now(UTC).isoformat(),
            "event": "http_request",
            "request_id": request_id,
            "status": response.status_code,
            "duration_ms": round((perf_counter() - started) * 1000, 2),
        }
        if error_code:
            record["error_code"] = error_code
        logger.info(json.dumps(record))
        return response
