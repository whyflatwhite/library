import logging
import re
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import metrics
from app.logging_config import request_id_var

logger = logging.getLogger("library.http")

REQUEST_ID_HEADER = "x-request-id"
VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
NUMBER_SEGMENT = re.compile(r"/\d+(?=/|$)")
METRICS_PATH = "/metrics"
QUIET_PATHS = {"/health", METRICS_PATH}


def _request_id(scope: Scope) -> str:
    for name, value in scope.get("headers", []):
        if name == REQUEST_ID_HEADER.encode("ascii"):
            candidate = value.decode("latin-1")
            if VALID_REQUEST_ID.match(candidate):
                return candidate
    return uuid.uuid4().hex


def route_label(scope: Scope) -> str:
    path = str(scope.get("path", ""))
    route_path = getattr(scope.get("route"), "path", None)
    if route_path:
        return str(route_path)
    if path.startswith("/static"):
        return "/static"
    if scope.get("endpoint") is not None:
        return NUMBER_SEGMENT.sub("/{id}", path)
    return "unmatched"


def _result(status: int) -> str:
    if status >= 500:
        return "server_error"
    if status >= 400:
        return "client_error"
    return "success"


def _level(path: str, status: int) -> int:
    if status >= 500:
        return logging.ERROR
    if status >= 400:
        return logging.WARNING
    return logging.DEBUG if path in QUIET_PATHS else logging.INFO


def _finish(scope: Scope, status: int, seconds: float) -> None:
    path = str(scope.get("path", ""))
    if path == METRICS_PATH:
        return
    method = str(scope.get("method", ""))
    route = route_label(scope)
    metrics.HTTP_REQUESTS.labels(method, route, str(status)).inc()
    metrics.HTTP_DURATION.labels(method, route).observe(seconds)
    logger.log(
        _level(path, status),
        "%s %s -> %s",
        method,
        path,
        status,
        extra={
            "event": "http_request",
            "method": method,
            "path": path,
            "route": route,
            "status": status,
            "result": _result(status),
            "duration_ms": round(seconds * 1000, 2),
        },
    )


class ObservabilityMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = _request_id(scope)
        request_id_var.set(request_id)
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.perf_counter()
        status = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER.encode("ascii"), request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        metrics.HTTP_IN_PROGRESS.inc()
        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            metrics.HTTP_IN_PROGRESS.dec()
            _finish(scope, status, time.perf_counter() - started)
