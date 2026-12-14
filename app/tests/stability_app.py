"""A tiny app for tests/stability_test.py: the real watchdog (infraflow/watchdog.py) and launcher (infraflow/serve.py)
around endpoints that get a worker stuck on purpose. Never part of the product."""
import asyncio
import contextlib
import os
import pathlib
import time

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from infraflow import serve, watchdog

serve.drain_first()

MARK = pathlib.Path(os.environ["STABILITY_MARKS"])
_keep = []


def mark(kind):
    (MARK / f"{kind}.{os.getpid()}").write_text(str(time.time()))


async def pid(request):
    return JSONResponse({"pid": os.getpid()})


async def block_loop(request):              # a blocking call on the event loop, the classic mistake
    mark("loop")
    time.sleep(120)
    return JSONResponse({"pid": os.getpid()})


async def fill_pool(request):               # every thread of the pool busy and never coming back
    mark("pool")
    await asyncio.gather(*[run_in_threadpool(time.sleep, 120) for _ in range(60)])
    return JSONResponse({"pid": os.getpid()})


async def grow(request):                    # memory that is never given back
    _keep.append(bytearray(int(request.query_params.get("mb", "100")) * 1048576))
    for i in range(0, len(_keep[-1]), 4096):
        _keep[-1][i] = 1
    mark("grow")
    return JSONResponse({"pid": os.getpid(), "rss": watchdog.rss_mb()})


@contextlib.asynccontextmanager
async def lifespan(app):
    from infraflow import db
    with db.named_lock("startup"):          # the renewal lease lives in the database, as in the app
        db.init()
    watchdog.start()
    yield


app = Starlette(routes=[Route("/pid", pid), Route("/block", block_loop), Route("/pool", fill_pool), Route("/grow", grow)], lifespan=lifespan,
                middleware=[Middleware(watchdog.CountRequests)])
