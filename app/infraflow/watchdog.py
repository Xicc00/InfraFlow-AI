"""Keeps each worker process healthy, from inside it.

uvicorn's supervisor (infraflow/serve.py, several workers) already restarts a worker that dies, and kills one whose
process stops answering. It cannot see a worker whose process is alive but whose event loop is stuck — a blocking call
by mistake, an endless loop — because its health check is answered by a separate thread. Nor can Docker: a health
check marks such a container "unhealthy" but does not restart it. So a thread in every worker watches:

* the event loop — a heartbeat task ticks every second; no tick for WATCHDOG_LOOP_SEC (30 s) → stuck;
* the thread pool the request handlers use for slow work — a no-op job every 10 s; not done in WATCHDOG_POOL_SEC
  (120 s) → every thread is stuck;
* wear — after WORKER_MAX_REQUESTS requests (+0–10 %, so workers differ) or above WORKER_MAX_MEMORY_MB the worker is
  renewed: it finishes the requests in progress and leaves (a graceful SIGTERM), so slow growth over weeks never ends
  in the system killing it at a random moment. Only one worker at a time (a lease of WORKER_RENEW_GAP_SEC shared
  through the database or Redis): the others keep serving while the fresh one starts. A single worker is renewed only
  for memory.

Stuck: the stacks of all threads go to the log (to find the cause), and the process exits at once (code 70). The
supervisor starts a fresh worker in its place; with a single worker the container exits and Docker restarts it.
"""
import asyncio
import faulthandler
import logging
import os
import random
import signal
import sys
import threading
import time

from . import config

log = logging.getLogger("infraflow.watchdog")
EXIT_STUCK = 70


def rss_mb() -> float:
    """This process's resident memory (Linux; 0 elsewhere)."""
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576
    except (OSError, ValueError, IndexError):
        return 0.0


class Watchdog:
    def __init__(self, loop_sec=None, pool_sec=None, memory_mb=None, max_requests=None, check_every=None, on_stuck=None, on_leave=None):
        self.loop_sec = loop_sec or config.WATCHDOG_LOOP_SEC
        self.pool_sec = pool_sec or config.WATCHDOG_POOL_SEC
        self.memory_mb = config.WORKER_MAX_MEMORY_MB if memory_mb is None else memory_mb
        limit = (config.WORKER_MAX_REQUESTS if config.WORKERS > 1 else 0) if max_requests is None else max_requests
        self.max_requests = limit + random.randint(0, limit // 10) if limit > 0 else 0
        self.requests = 0
        self.check_every = check_every or config.WATCHDOG_CHECK_SEC
        self.on_stuck = on_stuck or self._exit
        self.on_leave = on_leave or self._leave
        now = time.monotonic()
        self.beat = {"loop": now, "pool": now}
        self.probing = False
        self.leaving = False
        self.stop = threading.Event()

    # ---- on the event loop
    async def heartbeat(self):
        last_probe = 0.0
        while True:
            now = time.monotonic()
            self.beat["loop"] = now
            if not self.probing and now - last_probe >= 10:
                last_probe = now
                self.probing = True
                asyncio.ensure_future(self._probe())
            await asyncio.sleep(1)

    async def _probe(self):
        from starlette.concurrency import run_in_threadpool        # the pool the request handlers use
        try:
            await run_in_threadpool(lambda: None)
            self.beat["pool"] = time.monotonic()
        finally:
            self.probing = False

    # ---- on its own thread
    def problem(self, now=None):
        """('stuck', why) · ('memory', why, urgent) · ('requests', why) · None"""
        now = time.monotonic() if now is None else now
        if now - self.beat["loop"] > self.loop_sec:
            return "stuck", f"the event loop has not run for {now - self.beat['loop']:.0f} s"
        if now - self.beat["pool"] > self.pool_sec:
            return "stuck", f"no thread of the pool has been free for {now - self.beat['pool']:.0f} s"
        if self.leaving:
            return None
        if self.memory_mb:
            mb = rss_mb()
            if mb > self.memory_mb:
                return "memory", f"{mb:.0f} MB in use, above WORKER_MAX_MEMORY_MB={self.memory_mb}", mb > self.memory_mb * 1.25
        if self.max_requests and self.requests >= self.max_requests:
            return "requests", f"{self.requests} requests served (renewed after {self.max_requests})"
        return None

    def lease(self) -> bool:
        """Only one worker renewed at a time: the others serve while the fresh one starts."""
        if config.WORKERS <= 1:
            return True
        try:
            from . import shared
            return shared.add("worker-renewal", config.WORKER_RENEW_GAP_SEC)
        except Exception:  # noqa: BLE001 — the database is away: renewing is not worth waiting for it
            return False

    def watch(self):
        while not self.stop.wait(self.check_every):
            p = self.problem()
            if not p:
                continue
            if p[0] == "stuck":
                self.on_stuck(p[1])
                return
            urgent = len(p) > 2 and p[2]
            if urgent or self.lease():
                self.leaving = True
                self.on_leave(p[1])

    def _exit(self, why):
        log.critical("worker %s is stuck — %s; restarting it. Stacks of all threads follow.", os.getpid(), why)
        try:
            faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
        except Exception:  # noqa: BLE001
            pass
        logging.shutdown()
        os._exit(EXIT_STUCK)

    def _leave(self, why):
        log.warning("worker %s is renewed: it leaves after its current requests — %s; a fresh one takes over", os.getpid(), why)
        os.kill(os.getpid(), signal.SIGTERM)                       # uvicorn: finish the requests in progress, then exit


_dog = None


class CountRequests:
    """ASGI middleware: counts this worker's requests (for WORKER_MAX_REQUESTS)."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and _dog is not None:
            _dog.requests += 1
        await self.app(scope, receive, send)


def start():
    """Called once per worker when it has started (main.py's lifespan)."""
    global _dog
    if not config.WATCHDOG or _dog is not None:
        return _dog
    _dog = Watchdog()
    asyncio.ensure_future(_dog.heartbeat())
    threading.Thread(target=_dog.watch, name="watchdog", daemon=True).start()
    log.info("watchdog on: event loop %ss, thread pool %ss, memory %s, renewed after %s requests", _dog.loop_sec, _dog.pool_sec,
             f"{_dog.memory_mb} MB" if _dog.memory_mb else "no limit", _dog.max_requests or "no")
    return _dog


def status() -> dict:
    if not _dog:
        return {"on": False}
    now = time.monotonic()
    return {"on": True, "loop_lag_s": round(now - _dog.beat["loop"], 1), "pool_lag_s": round(now - _dog.beat["pool"], 1),
            "memory_mb": round(rss_mb()), "memory_limit_mb": _dog.memory_mb, "requests": _dog.requests, "renew_after": _dog.max_requests}
