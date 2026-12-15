"""Start the web server the way the Docker image runs it:  python -m infraflow.serve

* WEB_CONCURRENCY worker processes (default 2), so one busy or restarting worker never stops the site. uvicorn's
  supervisor restarts a worker that dies and kills one whose process stops answering its health check (10 s).
* Each worker watches itself (watchdog.py): stuck → it exits and is replaced; after WORKER_MAX_REQUESTS requests or
  above WORKER_MAX_MEMORY_MB it is renewed, one worker at a time, while the others serve. Counters, cooldowns and the
  scheduler are shared between workers through the database or Redis (shared.py) — WEB_CONCURRENCY is passed on so
  every worker knows.
"""
import asyncio
import os

import uvicorn

DRAIN_SEC = 0.5


def drain_first():
    """When a worker stops (renewed, too big, the container restarting), uvicorn stops accepting and at once closes every
    connection whose request it has not read yet — including ones that arrived a moment earlier, whose bytes are still
    on the way: those clients see a reset. Waiting half a second between the two lets those requests be read and
    answered. Called in every worker when the app is imported (main.py), before any shutdown can happen."""
    from uvicorn.server import Server
    if getattr(Server.shutdown, "drains", False):
        return
    plain = Server.shutdown

    async def shutdown(self, sockets=None):
        for server in self.servers:
            server.close()                                 # no new connections for this worker; the others take them
        await asyncio.sleep(DRAIN_SEC)
        await plain(self, sockets)
    shutdown.drains = True
    Server.shutdown = shutdown


def options() -> dict:
    workers = max(1, int(os.environ.get("WEB_CONCURRENCY") or 2))
    os.environ["WEB_CONCURRENCY"] = str(workers)          # the workers read it (config.WORKERS → shared state)
    # inside the container: every interface of the container, reached only through Caddy / the published port
    host = os.environ.get("HOST", "0.0.0.0")  # nosec B104 # see the line above
    opts = {"host": host, "port": int(os.environ.get("APP_PORT") or 8000), "proxy_headers": True, "workers": workers,
            "timeout_graceful_shutdown": 30}
    if workers > 1:
        opts["timeout_worker_healthcheck"] = 5               # a worker whose process stops answering: killed and replaced
    return opts


def main():
    uvicorn.run(os.environ.get("INFRAFLOW_APP", "infraflow.main:app"), **options())


if __name__ == "__main__":
    main()
