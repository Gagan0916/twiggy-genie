import asyncio
import json
import logging
import os
import re
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.datastructures import Headers

from . import agent, protocol, store
from . import commerce as c
from .catalog import Profile

STATIC = Path(__file__).parent / "static"
log = logging.getLogger("twiggy")


async def simulator():
    while True:
        await asyncio.to_thread(store.simulate)
        await asyncio.sleep(min(1.0, store.STEP / 2))


@asynccontextmanager
async def lifespan(app):
    store.init()
    store.simulate()
    async with protocol.server.session_manager.run():
        task = asyncio.create_task(simulator())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(title="Twiggy Commerce", lifespan=lifespan, version="1.0.0")
app.router.routes.extend(protocol.mcp_app.routes)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class Gate:
    """Require valid bearer credentials even for MCP initialization and discovery."""

    def __init__(self, app):
        self.app = app
        self.attempts = defaultdict(deque)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        h, path = Headers(scope=scope), scope["path"].rstrip("/")

        async def reject(code, text):
            headers = {"WWW-Authenticate": "Bearer"} if code == 401 else {}
            await JSONResponse({"detail": text}, status_code=code, headers=headers)(scope, receive, send)

        if h.get("origin"):
            origin = h["origin"]
            if origin not in os.getenv("TWIGGY_ORIGINS", "").split(",") and origin not in (
                "https://" + h.get("host", ""),
                "http://" + h.get("host", ""),
            ):
                return await reject(403, "Untrusted origin")
        if path in {"/api/login", "/api/signup", "/api/eval/token"}:
            key = (scope["client"][0] if scope.get("client") else "local", path)
            now = time.monotonic()
            if len(self.attempts) > 5000:
                self.attempts = defaultdict(
                    deque, {k: v for k, v in self.attempts.items() if v and v[-1] > now - 60}
                )
            window = self.attempts[key]
            while window and window[0] <= now - 60:
                window.popleft()
            if len(window) >= (240 if path.endswith("token") else 15):
                return await reject(429, "Too many attempts. Try again in a minute.")
            window.append(now)
        elif path == "/mcp" or path.startswith("/api/"):
            scheme, _, token = h.get("authorization", "").partition(" ")
            uid = store.authenticate(token) if scheme.lower() == "bearer" and token else None
            if uid is None:
                return await reject(401, "A valid bearer token is required.")
            scope.setdefault("state", {}).update(uid=uid, token=token)

        async def secure(message):
            if message["type"] == "http.response.start":
                message["headers"].extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"cache-control", b"no-store"),
                        (
                            b"content-security-policy",
                            b"default-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
                        ),
                    ]
                )
            await send(message)

        await self.app(scope, receive, secure)


app.add_middleware(Gate)


def uid(request: Request):
    return request.state.uid


@app.exception_handler(store.Rule)
async def violation(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    error = exc.errors()[0]
    return JSONResponse({"detail": str(error["loc"][-1]) + " · " + error["msg"]}, status_code=422)


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=10, max_length=128)

    @field_validator("email")
    @classmethod
    def email_check(cls, email):
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email.strip()):
            raise ValueError("Enter a valid email.")
        return email.strip().lower()


class Account(Credentials):
    profile: Profile = Field(default_factory=Profile)


@app.get("/")
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"ok": True, "restaurants": len(c.REST), "dishes": len(c.DISH)}


@app.post("/api/eval/token")
def token(p: Profile):
    return store.register(p)


@app.post("/api/signup")
def signup(a: Account):
    return store.register(a.profile, a.email, a.password)


@app.post("/api/login")
def login(a: Credentials):
    return store.login(a.email, a.password)


@app.post("/api/logout")
def logout(request: Request):
    with store.connection(True) as db:
        db.execute("DELETE FROM tokens WHERE digest=?", (store.digest(request.state.token),))
    return {"ok": True}


@app.get("/api/profile")
def get_profile(user=Depends(uid)):
    with store.connection() as db:
        email = db.execute("SELECT email FROM users WHERE id=?", (user,)).fetchone()[0]
        return {"profile": store.profile(db, user), "email": email}


@app.put("/api/profile")
def update(p: Profile, user=Depends(uid)):
    return c.reset(user, p)


@app.get("/api/restaurants")
def restaurants(filters: Annotated[c.Filters, Query()], user=Depends(uid)):
    return c.search(user, filters)


@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user=Depends(uid)):
    return c.menu(user, restaurant_id)


@app.get("/api/cart")
def cart(user=Depends(uid)):
    return c.view(user)


@app.post("/api/cart")
def add(e: c.Edit, user=Depends(uid)):
    return c.edit(user, e)


@app.delete("/api/cart")
def clear(user=Depends(uid)):
    return c.reset(user)


@app.post("/api/orders/preview")
def preview(user=Depends(uid)):
    return c.preview(user)


class Confirmation(BaseModel):
    confirmation_id: str


@app.post("/api/orders")
def place(data: Confirmation, user=Depends(uid)):
    return c.place(user, data.confirmation_id)


@app.get("/api/orders")
def orders(user=Depends(uid)):
    return c.history(user)


@app.get("/api/orders/{oid}")
def track(oid: str, user=Depends(uid)):
    return c.track(user, oid)


@app.post("/api/orders/{oid}/cancel")
def cancel(oid: str, user=Depends(uid)):
    return c.track(user, oid, True)


def event(kind, data):
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def stream(generator):
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@app.get("/api/events")
async def events(request: Request, user=Depends(uid)):
    async def generate():
        previous = ""
        for tick in range(1800):
            if tick % 30 == 0 and store.authenticate(request.state.token) != user:
                return
            with store.connection() as db:
                revision = db.execute("SELECT revision FROM users WHERE id=?", (user,)).fetchone()[0]
                state = [
                    dict(row)
                    for row in db.execute(
                        "SELECT id,status FROM orders WHERE uid=? ORDER BY created DESC LIMIT 20",
                        (user,),
                    )
                ]
            current = (revision, state)
            if previous != current:
                yield event("state", {"revision": revision, "orders": state})
                previous = current
            elif tick % 15 == 0:
                yield ": heartbeat\n\n"
            await asyncio.sleep(1)

    return stream(generate())


class Turn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


busy = set()


@app.post("/api/chat")
async def chat(turn: Turn, request: Request, user=Depends(uid)):
    if user in busy:
        raise HTTPException(409, "Please wait for the current reply.")

    async def generate():
        queue = asyncio.Queue()

        async def emit(kind, data):
            await queue.put(event(kind, data))

        async def run():
            try:
                async with protocol.client(app, request.state.token, emit) as call:
                    try:
                        reply = await agent.respond(user, turn.text, call, emit)
                    except store.Rule as error:
                        # A failed edit must not discard an earlier chat budget.
                        remaining = store.dialog(user).get("limits", {})
                        store.dialog(user, {"limits": remaining})
                        reply = {"kind": "blocked", "text": str(error).split(": ", 1)[-1]}
                for word in re.findall(r"\S+\s*", reply["text"]):
                    await emit("delta", word)
                    await asyncio.sleep(0.009)
                await emit("done", reply)
            except Exception:
                log.exception("Chat failed")
                await emit(
                    "error", "I couldn’t finish that request. Check your cart before trying again."
                )
            finally:
                await queue.put(None)

        busy.add(user)
        task = asyncio.create_task(run())
        try:
            while (value := await queue.get()) is not None:
                yield value
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            busy.discard(user)

    return stream(generate())
