"""Start-up, shutdown, retries and the health endpoints of the worker services."""
import asyncio
import logging
import signal
from collections.abc import Awaitable, Callable

from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from . import config, log, tracing
from .metrics import ERRORS

logger = logging.getLogger(__name__)


async def sleep_or_stop(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), seconds)
    except TimeoutError:
        pass


async def retry(action: Callable[[], Awaitable], stop: asyncio.Event, what: str, service: str):
    """Run action until it succeeds. Returns (True, result), or (False, None) on shutdown."""
    delay = 0.5
    while not stop.is_set():
        try:
            return True, await action()
        except Exception as exc:
            ERRORS.labels(service).inc()
            logger.warning("%s failed, retrying in %.1fs: %r", what, delay, exc)
            await sleep_or_stop(stop, delay)
            delay = min(delay * 2, 5)
    return False, None


async def _serve_ops(ready: Callable[[], bool], port: int):
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
            path = request.split(b" ", 2)[1].decode()
            content_type = "text/plain"
            if path == "/healthz":
                status, body = "200 OK", b"ok"
            elif path == "/readyz":
                status, body = ("200 OK", b"ready") if ready() else ("503 Service Unavailable", b"not ready")
            elif path == "/metrics":
                status, body, content_type = "200 OK", generate_latest(), CONTENT_TYPE_LATEST
            else:
                status, body = "404 Not Found", b"not found"
            writer.write(
                f"HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\n"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body
            )
            await writer.drain()
        except Exception:
            pass  # a broken probe must not affect the worker
        finally:
            writer.close()

    return await asyncio.start_server(handle, "0.0.0.0", port)


class Health:
    ready = False


def run_worker(service: str, main: Callable[[asyncio.Event, Health], Awaitable]) -> None:
    """Run a worker until SIGTERM, then let it finish the work in hand."""
    log.setup(service)
    tracing.setup(service)

    async def runner():
        stop, health = asyncio.Event(), Health()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        server = await _serve_ops(lambda: health.ready and not stop.is_set(), config.OPS_PORT)
        logger.info("started")
        try:
            await main(stop, health)
        finally:
            server.close()
            logger.info("stopped")

    asyncio.run(runner())
