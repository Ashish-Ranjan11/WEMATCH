"""API keys, tenants, rate limits and body size for /v1 and /mcp.

Keys are optional. Without an X-API-Key header a request runs as tenant
"public" and is rate limited per client IP. With a key it runs as the key's
tenant. Only sha256 hashes of keys are configured:

    WEMATCH_API_KEYS="acme:3f1c...,beta:9ab0..."

`python scripts/new_key.py <tenant>` makes a key and prints the line to add.

The middleware is plain ASGI (not BaseHTTPMiddleware) so the contextvars it
sets are still visible inside the mounted MCP app's tool handlers. That is
what lets store.py scope policies by tenant for REST and MCP alike.

Limits are in memory, per process. They reset when the instance restarts,
which is fine on a single free instance. Each kind of limit (public requests,
wrong-key requests, tenant requests, model calls) keeps its own bucket map,
so public traffic can never push a tenant's bucket out. Every map is capped:
when it is full the oldest idle bucket that isn't throttled goes first, so a
flood of new addresses can't hand a throttled caller a fresh budget.
IPv6 callers are bucketed by /64, since one user usually owns the whole /64.

Client address: by default the socket peer. Behind a proxy that appends to
X-Forwarded-For (Render does, and it keeps whatever the client sent), set
WEMATCH_TRUSTED_HOPS to the number of proxies in front of the app. The
address is then read that many entries from the right of the header, so
anything a client writes at the left is ignored. Several X-Forwarded-For
lines are joined in order first, as RFC 9110 says. An entry that isn't an IP
address is never used as a key; the socket peer is used instead.
"""
import contextvars
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import threading
import time
from collections import OrderedDict
from itertools import islice

PROTECTED = ("/v1", "/mcp")
MAX_BODY = 1024 * 1024  # 1 MB
TENANT_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
MAX_BUCKETS = 10_000
PUBLIC_DEFAULT = 120

_tenant = contextvars.ContextVar("wematch_tenant", default="public")
# None means "not inside an HTTP request" (CLI, ingest, tests calling code directly)
_caller = contextvars.ContextVar("wematch_caller", default=None)


def current_tenant() -> str:
    return _tenant.get()


def _rate(name, default):
    try:
        return max(1, int(os.environ.get(name, default)))
    except ValueError:
        return default


def configured_keys() -> dict[str, str]:
    """sha256 hex -> tenant, from WEMATCH_API_KEYS. Malformed entries are skipped."""
    keys = {}
    for entry in os.environ.get("WEMATCH_API_KEYS", "").split(","):
        tenant, _, digest = entry.strip().partition(":")
        digest = digest.strip().lower()
        if TENANT_RE.match(tenant) and re.fullmatch(r"[0-9a-f]{64}", digest):
            keys[digest] = tenant
    return keys


def tenant_for_key(raw: str) -> str | None:
    digest = hashlib.sha256(raw.encode()).hexdigest()
    found = None
    # check every entry so the time taken doesn't depend on which one matched
    for known, tenant in configured_keys().items():
        if hmac.compare_digest(known, digest):
            found = tenant
    return found


class Bucket:
    """Token bucket refilled continuously at `per_minute` tokens a minute."""

    def __init__(self, per_minute):
        self.capacity = per_minute
        self.tokens = float(per_minute)
        self.rate = per_minute / 60.0
        self.at = time.monotonic()

    def level(self, now):
        return min(self.capacity, self.tokens + (now - self.at) * self.rate)

    def take(self):
        """Returns 0 if a token was taken, else seconds until the next one."""
        now = time.monotonic()
        self.tokens = self.level(now)
        self.at = now
        if self.tokens >= 1:
            self.tokens -= 1
            return 0
        return (1 - self.tokens) / self.rate


# how many of the oldest buckets to look at for one that is safe to drop
EVICT_SCAN = 64


class BucketMaps:
    """One capped LRU map per (kind, caller type), e.g. ("req", "ip") or
    ("model", "key"). Keys are (kind, caller, per_minute)."""

    def __init__(self):
        self.maps: dict[tuple, OrderedDict] = {}

    def __len__(self):
        return sum(len(m) for m in self.maps.values())

    def __iter__(self):
        for m in list(self.maps.values()):
            yield from list(m)

    def __contains__(self, key):
        m = self.maps.get((key[0], key[1][0]))
        return m is not None and key in m

    def clear(self):
        self.maps.clear()

    def get(self, key):
        m = self.maps.setdefault((key[0], key[1][0]), OrderedDict())
        bucket = m.get(key)
        if bucket is None:
            bucket = m[key] = Bucket(key[2])
            # tenant maps are never trimmed: they only hold configured keys
            while key[1][0] != "key" and len(m) > MAX_BUCKETS:
                self._evict(m)
        else:
            m.move_to_end(key)
        return bucket

    @staticmethod
    def _evict(m):
        now = time.monotonic()
        # skip throttled buckets: forgetting one would hand its owner a full budget
        for key, bucket in islice(m.items(), min(len(m) - 1, EVICT_SCAN)):
            if bucket.level(now) >= 1:
                del m[key]
                return
        # all of the oldest are throttled; the memory cap still has to hold
        m.popitem(last=False)


_buckets = BucketMaps()
_lock = threading.Lock()


def _take(kind, caller, per_minute):
    with _lock:
        return _buckets.get((kind, caller, per_minute)).take()


def _hops() -> int:
    try:
        return max(0, int(os.environ.get("WEMATCH_TRUSTED_HOPS", "0")))
    except ValueError:
        return 0


def bucket_address(addr: str) -> str:
    """IPv6 addresses become their /64, IPv4-mapped IPv6 becomes plain IPv4.
    Anything that isn't an address is kept as it is (capped at 64 chars)."""
    text = addr.strip().strip("[]").split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return addr[:64]
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.IPv6Network((ip, 64), strict=False))
    return str(ip)


def forwarded_for(scope, headers) -> str | None:
    """Every X-Forwarded-For line joined in order. Falls back to `headers`
    (a plain dict) when the scope carries no raw header list."""
    raw = scope.get("headers")
    if raw:
        lines = [v for k, v in raw if k.lower() == b"x-forwarded-for"]
        return b",".join(lines).decode("latin-1") if lines else None
    value = headers.get(b"x-forwarded-for")
    return value.decode("latin-1") if value else None


def client_ip(scope, headers) -> str:
    """The caller's address for rate limiting. See the module docstring."""
    client = scope.get("client")
    peer = client[0] if client else "unknown"
    hops = _hops()
    if not hops:
        return bucket_address(peer)
    raw = forwarded_for(scope, headers)
    if not raw:
        return bucket_address(peer)
    chain = [p.strip() for p in raw.split(",") if p.strip()]
    if len(chain) < hops:
        return bucket_address(peer)
    entry = chain[-hops][:64]
    if not _is_ip(entry):
        # a proxy only ever writes addresses; anything else came from a client
        return bucket_address(peer)
    return bucket_address(entry)


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text.strip("[]").split("%", 1)[0])
    except ValueError:
        return False
    return True


def reset_limits():
    with _lock:
        _buckets.clear()


def charge_model_call() -> bool:
    """Take one model-reader call from the caller's budget.

    Always True outside an HTTP request, so CLI runs, ingest and benchmarks
    are never throttled. False means skip the model for this pick.
    """
    caller = _caller.get()
    if caller is None:
        return True
    if caller[0] == "key":
        limit = _rate("WEMATCH_RATE_MODEL_KEYED", 200)
    else:
        limit = _rate("WEMATCH_RATE_MODEL_PUBLIC", 20)
    return _take("model", caller, limit) == 0


async def _too_many(send, wait):
    seconds = max(1, math.ceil(wait))
    unit = "second" if seconds == 1 else "seconds"
    await _reply(send, 429, f"Too many requests, try again in {seconds} {unit}",
                 [(b"retry-after", str(seconds).encode())])


async def _reply(send, status, detail, headers=()):
    await _send_json(send, status, {"detail": detail}, headers)


async def _send_json(send, status, payload, headers=()):
    body = json.dumps(payload).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode()), *headers]})
    await send({"type": "http.response.body", "body": body})


class TooLarge(Exception):
    pass


class SecurityMiddleware:
    def __init__(self, app, max_body=MAX_BODY):
        self.app = app
        self.max_body = max_body

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(PROTECTED):
            return await self.app(scope, receive, send)

        headers = dict(scope.get("headers") or [])
        raw_key = headers.get(b"x-api-key")
        ip = client_ip(scope, headers)
        if raw_key is not None:
            tenant = tenant_for_key(raw_key.decode("latin-1").strip())
            if tenant is None:
                # wrong keys cost the sender's address the same as public calls,
                # so guessing (and the hash loop above) can't run unthrottled
                wait = _take("badkey", ("ip", ip), _rate("WEMATCH_RATE_PUBLIC", PUBLIC_DEFAULT))
                if wait:
                    return await _too_many(send, wait)
                return await _reply(send, 401, "invalid API key")
            caller = ("key", tenant)
            limit = _rate("WEMATCH_RATE_KEYED", 600)
        else:
            tenant = "public"
            caller = ("ip", ip)
            limit = _rate("WEMATCH_RATE_PUBLIC", PUBLIC_DEFAULT)

        wait = _take("req", caller, limit)
        if wait:
            return await _too_many(send, wait)

        length = headers.get(b"content-length")
        if length is not None:
            try:
                if int(length) > self.max_body:
                    return await _reply(send, 413, "request body too large")
            except ValueError:
                return await _reply(send, 400, "bad content-length")

        # chunked or lying clients: count what actually arrives
        state = {"seen": 0, "too_large": False, "started": False}

        async def counted_receive():
            message = await receive()
            if message["type"] == "http.request":
                state["seen"] += len(message.get("body", b""))
                if state["seen"] > self.max_body:
                    state["too_large"] = True
                    raise TooLarge()
            return message

        async def guarded_send(message):
            if state["too_large"]:
                return  # drop whatever the app tries to say; we answer 413 below
            if message["type"] == "http.response.start":
                state["started"] = True
            await send(message)

        t1 = _tenant.set(tenant)
        t2 = _caller.set(caller)
        try:
            await self.app(scope, counted_receive, guarded_send)
        except Exception:
            if not state["too_large"]:
                raise
        finally:
            _tenant.reset(t1)
            _caller.reset(t2)
        if state["too_large"] and not state["started"]:
            await _reply(send, 413, "request body too large")


# a \uD800-\uDFFF escape; whether it is half of a proper pair is checked after
SURROGATE_ESCAPE = re.compile(rb"\\u[dD][89abcdefABCDEF][0-9a-fA-F]{2}")


def has_lone_surrogate(value) -> bool:
    """True if any string in a decoded JSON value can't be written as UTF-8.

    Python's json module accepts "\\ud800" on its own, and the result then
    breaks the response encoder or the database write.
    """
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return True
        return False
    if isinstance(value, dict):
        return any(has_lone_surrogate(k) or has_lone_surrogate(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(has_lone_surrogate(v) for v in value)
    return False


LONE_SURROGATE = re.compile("[\ud800-\udfff]")


def scrub_surrogates(value):
    """The same value with every lone surrogate replaced by U+FFFD. For text
    we store but didn't get from a caller (job board feeds)."""
    if isinstance(value, str):
        return LONE_SURROGATE.sub("\ufffd", value)
    if isinstance(value, dict):
        return {scrub_surrogates(k): scrub_surrogates(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_surrogates(v) for v in value]
    return value


MAX_DEPTH = 64
# what matters for nesting: an escape pair (so \\" inside a string is skipped),
# a quote, or a bracket
_DEPTH_TOKEN = re.compile(rb'\\.|["\[\]{}]', re.DOTALL)


def json_depth(body: bytes, stop_at: int = MAX_DEPTH) -> int:
    """How deeply arrays and objects nest in a JSON body, without parsing it.
    Stops counting once it passes `stop_at`. Brackets inside strings don't count."""
    if body.count(b"[") + body.count(b"{") <= stop_at:
        return 0 if not body.strip() else 1  # can't be deeper than the limit
    depth = deepest = 0
    in_string = False
    for m in _DEPTH_TOKEN.finditer(body):
        tok = m.group()
        if tok[0] == 0x5C:  # backslash escape
            continue
        if tok == b'"':
            in_string = not in_string
        elif in_string:
            continue
        elif tok in (b"[", b"{"):
            depth += 1
            if depth > deepest:
                deepest = depth
                if deepest > stop_at:
                    return deepest
        else:
            depth -= 1
    return deepest


# cheap hint that a body might hold a number Python's json turns into inf/NaN
_NONFINITE_HINT = re.compile(rb"NaN|Infinity|\d[eE][+-]?\d{3}")


class _NotFinite(ValueError):
    pass


def _finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise _NotFinite(text)
    return value


def _reject_constant(name):
    raise _NotFinite(name)


def body_shape_problem(body: bytes) -> str | None:
    """Nesting too deep, or a number that only parses as inf/NaN (1e999, NaN,
    Infinity). Either one breaks something further in: the parser, the
    validators, or the encoder of the error that echoes it back."""
    if json_depth(body) > MAX_DEPTH:
        return f"request body nests arrays or objects more than {MAX_DEPTH} levels deep"
    if _NONFINITE_HINT.search(body):
        try:
            json.loads(body, parse_float=_finite_float, parse_constant=_reject_constant)
        except _NotFinite as exc:
            return f"request body has a number that isn't finite ({str(exc)[:20]}); send a plain number"
        except (ValueError, RecursionError):
            pass  # not JSON: the route's own parser says so
    return None


def body_text_problem(body: bytes) -> str | None:
    """A short reason if a JSON body has text no route can safely handle."""
    try:
        body.decode("utf-8")
    except UnicodeDecodeError:
        return "request body is not valid UTF-8"
    shape = body_shape_problem(body)
    if shape:
        return shape
    if SURROGATE_ESCAPE.search(body):
        try:
            if has_lone_surrogate(json.loads(body)):
                return "request body has an unpaired surrogate escape (\\uD800-\\uDFFF)"
        except (ValueError, RecursionError):
            pass  # not JSON at all: the route's own parser says so
    return None


class TextGuardMiddleware:
    """Rejects JSON bodies with invalid UTF-8, a lone surrogate escape, more
    than MAX_DEPTH levels of nesting or a non-finite number with a 422, on
    every route, before any handler or the database sees them. Bodies with
    no content-type are checked too, since FastAPI parses those as JSON."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        ctype = b""
        for k, v in scope.get("headers") or []:
            if k.lower() == b"content-type":
                ctype = v.lower()
        # FastAPI reads a body with no content-type as JSON too
        if ctype and b"json" not in ctype:
            return await self.app(scope, receive, send)

        chunks, more = [], True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                # client went away; let the app see the disconnect
                return await self.app(scope, _replay([message]), send)
            chunks.append(message.get("body", b""))
            more = message.get("more_body", False)
        body = b"".join(chunks)
        problem = body_text_problem(body)
        if problem:
            if scope["path"].startswith("/mcp") and problem == body_shape_problem(body):
                # the MCP SDK answers a body it can't parse with a JSON-RPC
                # parse error; keep that shape for one we refuse to parse
                return await _send_json(send, 400, {"jsonrpc": "2.0", "id": None,
                                                    "error": {"code": -32700, "message": f"Parse error: {problem}"}})
            # same shape as FastAPI's own 422 for a body that isn't JSON
            return await _reply(send, 422, [{"type": "json_invalid", "loc": ["body"], "msg": problem}])
        await self.app(scope, _replay([{"type": "http.request", "body": body, "more_body": False}], receive), send)


def _replay(messages, then=None):
    pending = list(messages)

    async def receive():
        if pending:
            return pending.pop(0)
        if then is not None:
            return await then()
        return {"type": "http.disconnect"}
    return receive
