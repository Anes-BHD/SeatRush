"""What the two HTTP services share."""
import signal
import time

import uvicorn
from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from . import config
from .metrics import HTTP_REQUESTS, HTTP_SECONDS


class RequestMetrics:
    """Plain ASGI middleware: it costs far less per request than app.middleware("http")."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started, status, seconds = time.perf_counter(), 500, None

        async def record(message):
            nonlocal status, seconds
            if message["type"] == "http.response.start":
                # Time to the headers, so an open stream does not count as a slow request.
                status, seconds = message["status"], time.perf_counter() - started
            await send(message)

        try:
            await self.app(scope, receive, record)
        finally:
            route = getattr(scope.get("route"), "path", "unmatched")
            HTTP_REQUESTS.labels(scope["method"], route, status).inc()
            HTTP_SECONDS.labels(scope["method"], route).observe(
                seconds if seconds is not None else time.perf_counter() - started)


def add_ops_routes(app: FastAPI) -> None:
    """/healthz, /readyz, /metrics and request metrics."""
    app.add_middleware(RequestMetrics)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(response: Response):
        try:
            await app.state.pool.fetchval("SELECT 1", timeout=2)
        except Exception:
            response.status_code = 503
            return {"status": "database unavailable"}
        return {"status": "ready"}

    @app.get("/metrics")
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def serve(app: FastAPI, grace_seconds: int, on_shutdown=None) -> None:
    """Run until SIGTERM, finish the requests in hand, then exit with status 0."""

    class Server(uvicorn.Server):
        def handle_exit(self, sig, frame):
            if on_shutdown:
                on_shutdown()
            super().handle_exit(sig, frame)

    # uvicorn raises the signal again once it has shut down; ignoring it gives a clean exit.
    signal.signal(signal.SIGTERM, lambda *_: None)
    Server(uvicorn.Config(app, host="0.0.0.0", port=config.HTTP_PORT, log_config=None, access_log=False,
                          timeout_graceful_shutdown=grace_seconds)).run()
