"""The in-process scheduler: one daemon thread that runs `run_tick` every N seconds (default 60).

It holds NO state that matters: deadlines and runs live in the database, so stopping or crashing the server
loses nothing, and the first tick after a restart catches up. It never raises out of the loop. Running two
server processes is safe too, because the tick is idempotent (unique run keys, compare-and-set claims).
"""
import logging
import threading

from app.config import get_settings
from app.database import SessionLocal
from app.workflow.service import run_tick

logger = logging.getLogger("servicedesk.scheduler")


class Scheduler:
    def __init__(self, interval_seconds: float):
        self.interval = interval_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick_once(self) -> dict:
        db = SessionLocal()
        try:
            return run_tick(db)
        finally:
            db.close()

    def _loop(self) -> None:
        logger.info("Workflow scheduler started (every %ss)", self.interval)
        while not self._stop.is_set():
            try:
                stats = self.tick_once()
                if any(stats.values()):
                    logger.info("Scheduler tick: %s", stats)
            except Exception:  # noqa: BLE001 - the loop must survive anything
                logger.exception("Scheduler tick failed")
            self._stop.wait(self.interval)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="workflow-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)


def make_scheduler() -> Scheduler | None:
    settings = get_settings()
    if not (settings.automation_enabled and settings.scheduler_enabled):
        return None
    return Scheduler(max(5, settings.scheduler_interval_seconds))
