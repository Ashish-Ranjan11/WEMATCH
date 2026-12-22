"""Public app: site, /v1, /docs and /mcp."""
import contextlib
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from case_study import router as case_router
from public_demo import app as replay_app
from mcp_server import mcp

class MCPMount:
    # MCP session manager can only run once, so rebuild it on every startup
    # (tests start the app more than once)
    app = None

    async def __call__(self, scope, receive, send):
        await self.app(scope, receive, send)


mcp_mount = MCPMount()


def keep_listings_fresh(every=timedelta(hours=6)):
    """Collect listings while the instance is awake.

    The GitHub Actions job is the main collector once DATABASE_URL points at
    Postgres. Without it (or on a fresh free instance with an empty SQLite
    file) the site would have nothing to search, so it collects for itself.
    """
    from ingest import run
    from store import Store
    store = Store()
    while True:
        last = store.stats().get("last_collected")
        stale = not last or datetime.now(timezone.utc) - datetime.fromisoformat(last) > every
        if stale:
            try:
                run(store=store)
            except Exception as exc:  # never take the site down over a job board
                print("collection failed:", exc)
        time.sleep(30 * 60)


@contextlib.asynccontextmanager
async def lifespan(_app):
    if os.environ.get("WEMATCH_COLLECT", "1") == "1":
        threading.Thread(target=keep_listings_fresh, daemon=True, name="collector").start()
    mcp_mount.app = mcp.streamable_http_app(
        streamable_http_path="/", stateless_http=True, json_response=True,
        host="0.0.0.0")
    async with mcp_mount.app.router.lifespan_context(mcp_mount.app):
        yield


app = FastAPI(
    title="WEMATCH intelligence layer",
    description=("Decision layer for AI job agents. Save a candidate's policy, "
                 "send your picks to /v1/evaluate, get send/verify/excluded/suppress "
                 "back with reasons and next steps. Same tools over MCP at /mcp/."),
    version="1.0.0", docs_url="/docs", redoc_url=None, lifespan=lifespan,
)

from layer_api import router as layer_router  # noqa: E402
app.include_router(layer_router)
app.include_router(case_router, include_in_schema=False)
# only the read-only replay endpoints from public_demo
for route in replay_app.routes:
    if getattr(route, "path", "") in {
        "/health", "/api/replay", "/api/delivery/replay",
        "/api/delivery/goal-replay", "/api/delivery/counterfactual", "/legacy-replay",
    }:
        route.include_in_schema = False
        app.router.routes.append(route)


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).resolve().parent / "static" / "home.html", media_type="text/html")


@app.get("/presentation", include_in_schema=False)
def presentation():
    return FileResponse(Path(__file__).resolve().parent / "static" / "delivery.html")


from assistant_api import router as assistant_router  # noqa: E402
from conversation_assistant import router as conversation_router  # noqa: E402
app.include_router(assistant_router, include_in_schema=False)
app.include_router(conversation_router, include_in_schema=False)

app.mount("/mcp", mcp_mount)
