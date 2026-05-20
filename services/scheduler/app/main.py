"""
Scheduler service entrypoint.

Runs an async loop that calls dispatcher.tick() on a fixed interval.
"""
import asyncio
import logging
import signal

from pythonjsonlogger import jsonlogger

from app.config import settings
from app.dispatcher import Dispatcher


def _setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        jsonlogger.JsonFormatter(
            fmt="%(asctime)s %(name)s %(levelname)s %(message)s"
        )
    )
    root = logging.getLogger()
    root.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    root.handlers.clear()
    root.addHandler(handler)


async def run() -> None:
    log = logging.getLogger(__name__)
    dispatcher = Dispatcher(settings)
    await dispatcher.connect()

    log.info(
        "Scheduler started",
        extra={"interval": settings.scheduler_interval, "launcher": settings.launcher_type},
    )

    stop = asyncio.Event()

    def _handle_signal() -> None:
        log.info("Shutdown signal received")
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _handle_signal)

    try:
        while not stop.is_set():
            await dispatcher.tick()
            await asyncio.sleep(settings.scheduler_interval)
    finally:
        await dispatcher.disconnect()
        log.info("Scheduler stopped")


def main() -> None:
    _setup_logging()
    asyncio.run(run())


if __name__ == "__main__":
    main()
