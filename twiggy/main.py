import asyncio
import json
import logging
import re
import sqlite3
import time
from collections import OrderedDict
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import agent, protocol, store
from . import commerce as c
from .boundary import Gate
from .catalog import Profile

STATIC = Path(__file__).parent / "static"
log = logging.getLogger("twiggy")


async def simulator(app):
    while True:
        try:
            await asyncio.to_thread(store.simulate)
            app.state.last_tick = time.monotonic()
        except sqlite3.OperationalError:
            log.warning("Simulator storage unavailable. Retrying on the next tick.")
        await asyncio.sleep(min(1.0, store.STEP / 2))


@asynccontextmanager
async def lifespan(app):
    store.init()
    store.simulate()
    async with protocol.server.session_manager.run():
        app.state.last_tick = time.monotonic()
        task = app.state.worker = asyncio.create_task(simulator(app))
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(title="Twiggy Commerce", lifespan=lifespan, version="1.0.0")
app.router.routes.extend(protocol.mcp_app.routes)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


app.add_middleware(Gate)


def uid(request: Request):
    return request.state.uid


User = Annotated[int, Depends(uid)]


@app.exception_handler(sqlite3.OperationalError)
@app.exception_handler(store.Busy)
async def unavailable(request, exc):
    log.warning("Service unavailable (%s)", type(exc).__name__)
    return JSONResponse(
        {"detail": "Service temporarily unavailable."}, 503, headers={"Retry-After": "2"}
    )


@app.exception_handler(store.Rule)
async def violation(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    error = exc.errors()[0]
    return JSONResponse({"detail": str(error["loc"][-1]) + " · " + error["msg"]}, status_code=422)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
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
    if app.state.worker.done() or time.monotonic() - app.state.last_tick > 15:
        return JSONResponse({"ok": False}, 503)
    with store.connection() as db:
        db.execute("SELECT 1 FROM users LIMIT 1").fetchone()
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
        db.execute("DELETE FROM tokens WHERE digest=?", (request.state.session,))
        db.execute(
            "DELETE FROM previews WHERE uid=? AND session_digest=?",
            (request.state.uid, request.state.session),
        )
    return {"ok": True}


@app.get("/api/profile")
def get_profile(user: User):
    with store.connection() as db:
        email = db.execute("SELECT email FROM users WHERE id=?", (user,)).fetchone()[0]
        return {"profile": store.profile(db, user), "email": email}


@app.put("/api/profile")
def update(p: Profile, user: User):
    return c.reset(user, p)


@app.get("/api/restaurants")
def restaurants(filters: Annotated[c.Filters, Query()], user: User):
    return c.search(user, filters)


@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user: User):
    return c.menu(user, restaurant_id)


@app.get("/api/cart")
def cart(user: User):
    return c.view(user)


@app.post("/api/cart")
def add(e: c.Edit, user: User):
    return c.edit(user, e)


@app.delete("/api/cart")
def clear(user: User):
    return c.reset(user)


@app.post("/api/orders/preview")
def preview(request: Request, user: User):
    return c.preview(user, session=request.state.session)


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation_id: str = Field(min_length=1, max_length=128)


@app.post("/api/orders")
def place(data: Confirmation, request: Request, user: User):
    return c.place(user, data.confirmation_id, session=request.state.session)


@app.get("/api/orders")
def orders(user: User):
    return c.history(user)


@app.get("/api/orders/{oid}")
def track(oid: str, user: User):
    return c.track(user, oid)


@app.post("/api/orders/{oid}/cancel")
def cancel(oid: str, user: User):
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
async def events(request: Request, user: User):
    async def generate():
        previous = ""
        for tick in range(1800):
            try:
                current = await asyncio.to_thread(store.event_state, user, request.state.session)
            except sqlite3.OperationalError:
                log.warning("Event stream storage unavailable. Client can reconnect.")
                return
            if current is None:
                return
            revision, state = current
            if previous != current:
                yield event("state", {"revision": revision, "orders": state})
                previous = current
            elif tick % 15 == 0:
                yield ": heartbeat\n\n"
            await asyncio.sleep(1)

    return stream(generate())


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=500)


# A restart forgets pending prompts. Never persist the raw approval capability.
dialogs = OrderedDict()


def take_dialog(session):
    now = time.monotonic()
    while dialogs and next(iter(dialogs.values()))[0] <= now:
        dialogs.popitem(last=False)
    return dialogs.pop(session, (0, {}))[1]


def remember(session, dialog):
    if dialog:
        dialogs[session] = (time.monotonic() + 300, dialog)
        if len(dialogs) > 2048:
            dialogs.popitem(last=False)


@app.post("/api/chat")
async def chat(turn: Turn, request: Request, user: User):
    session = request.state.session

    async def generate():
        queue = asyncio.Queue()
        dialog = take_dialog(session)

        async def emit(kind, data):
            await queue.put(event(kind, data))

        async def run():
            try:
                async with protocol.client(app, request.state.token, emit) as call:
                    try:
                        reply = await agent.respond(user, turn.text, call, emit, dialog)
                    except store.Rule as error:
                        dialog.pop("pending", None)
                        reply = {"kind": "blocked", "text": str(error).split(": ", 1)[-1]}
                for word in re.findall(r"\S+\s*", reply["text"]):
                    await emit("delta", word)
                    await asyncio.sleep(0.009)
                await emit("done", reply)
            except Exception as exc:  # noqa: BLE001 - the SSE has already started, never expose internals
                dialog.clear()
                log.error("Chat interrupted (%s). Request data omitted.", type(exc).__name__)
                await emit(
                    "error", "I couldn’t finish that request. Check your cart before trying again."
                )
            finally:
                await queue.put(None)

        task = asyncio.create_task(run())
        try:
            while (value := await queue.get()) is not None:
                yield value
            remember(session, dialog)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    return stream(generate())
