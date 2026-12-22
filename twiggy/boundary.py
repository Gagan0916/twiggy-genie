"""Small single-worker ASGI admission gate. Every route also checks ownership in commerce."""

import asyncio
import os
import re
import sqlite3
import time
from collections import Counter, OrderedDict, deque

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from . import store

MAX_BODY = 65536
PUBLIC = {"/api/login": 15, "/api/signup": 15, "/api/eval/token": 240}
PROTECTED = {"/api/chat": 90, "/mcp": 1200}
SECURITY = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(self)",
    "Content-Security-Policy": "default-src 'self'; style-src 'self'; object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
}


class Window:
    """Bound the number of active rate keys. Do not evict live windows under churn."""

    def __init__(self, capacity=8192):
        self.buckets = OrderedDict()
        self.capacity = capacity

    def admit(self, key, limit):
        now = time.monotonic()
        while self.buckets and next(iter(self.buckets.values()))[-1] <= now - 60:
            self.buckets.popitem(last=False)
        if key not in self.buckets and len(self.buckets) >= self.capacity:
            return False
        hits = self.buckets.setdefault(key, deque())
        while hits and hits[0] <= now - 60:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        self.buckets.move_to_end(key)
        return True


def configured(name):
    return {v.strip() for v in os.environ.get(name, "").split(",") if v.strip()}


class Gate:
    def __init__(self, app):
        self.app = app
        self.public = Window()
        self.private = Window()
        self.active = Counter()
        self.hosts = configured("TWIGGY_HOSTS")
        self.extra_origins = configured("TWIGGY_ORIGINS")
        # Render terminates TLS upstream. Trust only its assigned HTTPS origin.
        if hostname := os.getenv("RENDER_EXTERNAL_HOSTNAME"):
            self.extra_origins.add(f"https://{hostname}")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        h = Headers(scope=scope)
        path = scope["path"].rstrip("/")
        scheme = scope.get("scheme", "http")

        async def secure(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(SECURITY)
                if scheme == "https":
                    headers["Strict-Transport-Security"] = "max-age=31536000"
            await send(message)

        async def reject(status, detail):
            headers = {401: {"WWW-Authenticate": "Bearer"}, 429: {"Retry-After": "60"}}
            response = JSONResponse({"detail": detail}, status, headers=headers.get(status))
            await response(scope, receive, secure)

        host = h.get("host", "")
        if self.hosts and host not in self.hosts | {"twiggy.internal"}:
            return await reject(400, "Untrusted host")
        if len(h.getlist("origin")) > 1 or (
            "origin" in h and h["origin"] not in self.extra_origins | {f"{scheme}://{host}"}
        ):
            return await reject(403, "Untrusted origin")
        if path in PUBLIC:
            ip = scope["client"][0] if scope.get("client") else "local"
            if not self.public.admit((ip, path), PUBLIC[path]):
                return await reject(429, "Too many attempts. Try again in a minute.")
        elif path == "/mcp" or path.startswith("/api/"):
            method, _, token = h.get("authorization", "").partition(" ")
            valid = (
                len(h.getlist("authorization")) == 1
                and method.lower() == "bearer"
                and re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
            )
            try:
                uid = await asyncio.to_thread(store.authenticate, token) if valid else None
            except sqlite3.OperationalError:
                return await reject(503, "Storage unavailable. Try again shortly.")
            if uid is None:
                return await reject(401, "A valid bearer token is required.")
            scope.setdefault("state", {}).update(uid=uid, token=token, session=store.digest(token))
            if path in PROTECTED and not self.private.admit((uid, path), PROTECTED[path]):
                return await reject(429, "Request limit reached. Please pause.")

        # Verify actual byte count, including bodies sent in chunks. The SDK bounds MCP separately.
        if path.startswith("/api/") and scope["method"] in {"POST", "PUT", "PATCH"}:
            size = h.get("content-length", "0")
            if not re.fullmatch("[0-9]{1,10}", size) or int(size) > MAX_BODY:
                return await reject(413, "Request too large.")
            body = bytearray()
            while True:
                msg = await receive()
                if msg["type"] == "http.disconnect":
                    return
                block = msg.get("body", b"")
                if len(block) + len(body) > MAX_BODY:
                    return await reject(413, "Request too large.")
                body.extend(block)
                if not msg.get("more_body"):
                    break
            if body and h.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                return await reject(415, "Use application/json.")
            original = receive
            pending = True

            async def replay():
                nonlocal pending
                if pending:
                    pending = False
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await original()

            receive = replay

        # Reserve before handing the request to StreamingResponse. Release on every exit.
        if path not in {"/api/chat", "/api/events"}:
            return await self.app(scope, receive, secure)
        key = (scope["state"]["uid"], path)
        if path == "/api/chat" and self.active[key]:
            return await reject(409, "Please wait for the current reply.")
        if self.active[key] >= 3 or self.active.total() >= 256:
            return await reject(429, "Too many open streams.")
        self.active[key] += 1
        try:
            return await self.app(scope, receive, secure)
        finally:
            self.active[key] -= 1
            if not self.active[key]:
                del self.active[key]
