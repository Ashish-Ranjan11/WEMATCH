"""Public app: site, /v1, /docs and /mcp."""
import contextlib
import os

import envfile

# before anything below reads its settings
envfile.load()

import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import json
import math

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from case_study import router as case_router
from public_demo import app as replay_app
from mcp_server import mcp
from security import SecurityMiddleware, TextGuardMiddleware

class MCPMount:
    # MCP session manager can only run once, so rebuild it on every startup
    # (tests start the app more than once)
    app = None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("method") == "GET" and _wants_stream(scope):
            # stateless, JSON responses only: there is never anything to push,
            # so a GET stream would just hold a connection open
            body = json.dumps({"jsonrpc": "2.0", "id": None, "error": {
                "code": -32600, "message": "Method Not Allowed: this server has no event stream, use POST"}}).encode()
            await send({"type": "http.response.start", "status": 405, "headers": [
                (b"content-type", b"application/json"), (b"allow", b"POST"),
                (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        if self.app is None:
            # the session manager is built in the lifespan; without it (an ASGI
            # host or test client that skips startup) answer instead of crashing
            if scope["type"] != "http":
                return
            body = json.dumps({"detail": "MCP server not started"}).encode()
            await send({"type": "http.response.start", "status": 503, "headers": [
                (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


def _wants_stream(scope) -> bool:
    return any(k.lower() == b"accept" and b"text/event-stream" in v.lower()
               for k, v in scope.get("headers") or [])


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
    try:
        async with mcp_mount.app.router.lifespan_context(mcp_mount.app):
            yield
    finally:
        mcp_mount.app = None


app = FastAPI(
    title="WEMATCH decision layer",
    description=("Decision layer for AI job agents. Save a candidate's policy, "
                 "send your picks to /v1/evaluate, get send/verify/excluded/suppress "
                 "back with reasons and next steps. Same tools over MCP at /mcp/."),
    version="1.0.0", docs_url="/docs", redoc_url=None, lifespan=lifespan,
)

ECHO_LIMIT = 200
LOC_LIMIT = 60       # characters per loc element (an unknown key can be huge)
LOC_PARTS = 12       # loc elements kept from a deeply nested error
MAX_ERRORS = 20      # errors listed in one 422; the rest are counted
BODY_BUDGET = 7500   # bytes of JSON the error list may take


def json_safe(value, depth=0):
    """The value with inf/NaN turned into strings, so the error can be
    encoded. Python's json reads 1e999 as inf and accepts a bare NaN."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if depth > 20:
        return "…"
    if isinstance(value, dict):
        return {str(k): json_safe(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v, depth + 1) for v in value]
    return value


def short_input(value):
    """What a 422 echoes back of the caller's input, at most ECHO_LIMIT chars.
    A 0.9 MB list of picks shouldn't come straight back in the error."""
    if isinstance(value, str):
        return value if len(value) <= ECHO_LIMIT else value[:ECHO_LIMIT] + "…"
    try:
        value = json_safe(jsonable_encoder(value))
        text = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        try:
            text = repr(value)
        except RecursionError:
            text = "…"
        return text[:ECHO_LIMIT] + ("…" if len(text) > ECHO_LIMIT else "")
    return value if len(text) <= ECHO_LIMIT else text[:ECHO_LIMIT] + "…"


def short_loc(loc) -> list:
    parts = []
    for part in list(loc or ())[:LOC_PARTS]:
        if isinstance(part, str) and len(part) > LOC_LIMIT:
            part = part[:LOC_LIMIT] + "…"
        elif not isinstance(part, (str, int)):
            part = str(part)[:LOC_LIMIT]
        parts.append(part)
    if len(loc or ()) > LOC_PARTS:
        parts.append("…")
    return parts


def short_errors(errors) -> list[dict]:
    """Pydantic errors trimmed for a response: no ctx or url, short inputs
    and locs, at most MAX_ERRORS of them and about 7.5 KB in all."""
    out, size = [], 0
    errors = list(errors)
    for n, e in enumerate(errors):
        e = dict(e)
        e.pop("ctx", None)
        e.pop("url", None)
        e["loc"] = short_loc(e.get("loc"))
        if isinstance(e.get("msg"), str) and len(e["msg"]) > 300:
            e["msg"] = e["msg"][:300] + "…"
        if "input" in e:
            e["input"] = short_input(e["input"])
        cost = len(json.dumps(e, ensure_ascii=False, default=str))
        if len(out) >= MAX_ERRORS or size + cost > BODY_BUDGET:
            rest = len(errors) - n
            out.append({"type": "too_many_errors", "loc": ["body"],
                        "msg": f"and {rest} more error{'s' if rest != 1 else ''}"})
            break
        out.append(e)
        size += cost
    return out


def validation_response(errors) -> JSONResponse:
    return JSONResponse(status_code=422, content=jsonable_encoder({"detail": short_errors(errors)}))


@app.exception_handler(RequestValidationError)
async def request_error(_request: Request, exc: RequestValidationError):
    return validation_response(exc.errors())


@app.exception_handler(ValidationError)
async def model_error(_request: Request, exc: ValidationError):
    # a model built inside a route (a pick read from a stored row, a date
    # checked late) is still the caller's input: 422 with the reasons, not 500
    return validation_response(exc.errors(include_url=False))


from layer_api import router as layer_router, store as layer_store  # noqa: E402
from rectify_api import router as rectify_router  # noqa: E402
app.include_router(layer_router)
app.include_router(rectify_router)
app.include_router(case_router, include_in_schema=False)
# only the read-only replay endpoints from public_demo
for route in replay_app.routes:
    if getattr(route, "path", "") in {
        "/api/replay", "/api/delivery/replay",
        "/api/delivery/goal-replay", "/api/delivery/counterfactual", "/legacy-replay",
    }:
        route.include_in_schema = False
        app.router.routes.append(route)


@app.get("/health", tags=["decision layer"])
def health():
    """Liveness plus what this instance is running with."""
    try:
        from model_reader import provider_name
        reader = provider_name()
    except ImportError:
        reader = "off"
    db = layer_store.db
    stats = db.stats()
    return {"status": "ok", "ok": True, "db": "postgres" if db.pg else "sqlite", "reader": reader,
            "listings": stats["listings"], "last_collected": stats["last_collected"]}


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


class MCPNoSlash:
    """Serves /mcp the same as /mcp/. Starlette would answer /mcp with a 307,
    and behind Render's proxy (no --proxy-headers) that redirect points at
    http://, which some MCP clients then refuse."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/mcp":
            scope = {**scope, "path": "/mcp/", "raw_path": b"/mcp/"}
        await self.app(scope, receive, send)


# order: the last one added runs first
# invalid UTF-8 or a lone \ud800 escape in a JSON body gets a 422 on every route
app.add_middleware(TextGuardMiddleware)
# API keys, tenants, rate limits and the 1 MB body cap, for /v1 and /mcp only
app.add_middleware(SecurityMiddleware)
app.add_middleware(MCPNoSlash)
