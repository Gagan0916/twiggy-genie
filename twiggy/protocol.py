"""The public tool surface and the client used by Genie."""

import asyncio
import logging
from contextlib import asynccontextmanager
from functools import wraps
from typing import Annotated, Literal

import httpx
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from . import commerce as c
from .catalog import Diet, DishID, Exclusion, RestaurantID
from .store import Rule


class CommerceMCP(FastMCP):
    """Validate original JSON before FastMCP can coerce values or drop unknown keys."""

    _validators = None

    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            tool.inputSchema["additionalProperties"] = False
        return tools

    async def call_tool(self, name, arguments):
        if self._validators is None:
            self._validators = {
                tool.name: Draft202012Validator(tool.inputSchema) for tool in await self.list_tools()
            }
        validator = self._validators.get(name)
        if not validator or not validator.is_valid(arguments):
            raise ToolError("Invalid tool name or arguments. Check the declared input schema.")
        try:
            return await super().call_tool(name, arguments)
        except ToolError as exc:
            if isinstance(exc.__cause__, Rule):
                raise ToolError(str(exc.__cause__)) from None
            logging.getLogger("twiggy").warning("Tool failed (%s)", type(exc.__cause__).__name__)
            raise ToolError("Tool failed. Check your inputs or try again later.") from None


def offload(fn):
    @wraps(fn)
    async def wrapped(*args, **kwargs):
        return await asyncio.to_thread(fn, *args, **kwargs)

    return wrapped


Revision = Annotated[int, Field(ge=0, strict=True)]
Cap = Annotated[int, Field(ge=0, strict=True)]
Spice = Annotated[int, Field(ge=0, le=5, strict=True)]
OrderID = Annotated[str, Field(pattern=r"^TG-[A-F0-9]{16}$")]
Exclusions = Annotated[list[Exclusion], Field(max_length=24)]
server = CommerceMCP(
    "Twiggy Genie",
    # Mounted ASGI application. Uvicorn owns the listener, Gate owns host and origin policy.
    host="twiggy.internal",
    stateless_http=True,
    json_response=True,
    log_level="ERROR",
    max_request_body_size=65536,
    instructions="Show the full preview and ask the customer before place_order. "
    "RECONFIRM_REQUIRED means no order exists yet. Ask again before using the new ID.",
)


def user(ctx):
    # Supplied by the ASGI authentication gate. Never a tool argument.
    return ctx.request_context.request.scope["state"]["uid"]


@server.tool()
@offload
def search_restaurants(
    ctx: Context,
    query: Annotated[str, Field(max_length=100)] = "",
    dish_only: bool = False,
    sort_by: Literal["rating", "price", "eta"] = "rating",
    cuisine: Annotated[str, Field(max_length=60)] = "",
    city: Annotated[str, Field(max_length=60)] | None = None,
    restaurant_id: RestaurantID | None = None,
    diet: Diet | None = None,
    veg: bool | None = None,
    exclude_allergens: Exclusions | None = None,
    min_rating: Annotated[float, Field(ge=0, le=5)] = 0,
    max_price: Cap | None = None,
    max_eta_minutes: Cap | None = None,
    min_spice: Spice = 0,
    max_spice: Spice = 5,
    limit: Annotated[int, Field(ge=1, le=20)] = 10,
) -> c.Search:
    """Find open local restaurants by name, dish, cuisine or ID. Returns up to 3 matching dishes each.
    INR per dish, restaurant rating 0–5, spice 0–5, limit 1–20. Filters only narrow profile rules."""
    args = locals().copy()
    del args["ctx"]
    args["exclude_allergens"] = exclude_allergens or []
    return c.search(user(ctx), c.Filters(**args))


@server.tool()
@offload
def get_menu(ctx: Context, restaurant_id: RestaurantID) -> c.Menu:
    """List profile-compatible dishes, prices, declared allergens and ETAs. Check deliverable before adding."""
    return c.menu(user(ctx), restaurant_id)


@server.tool()
@offload
def add_to_cart(
    ctx: Context,
    dish_id: DishID,
    quantity: Annotated[int, Field(ge=0, le=50, strict=True)] = 1,
    restaurant_id: RestaurantID | None = None,
    mode: Literal["add", "set"] = "add",
    replace_dish_id: DishID | None = None,
    expected_revision: Revision | None = None,
    max_total: Cap | None = None,
    max_eta_minutes: Cap | None = None,
    diet: Diet | None = None,
    exclude_allergens: Exclusions | None = None,
) -> c.Cart:
    """Add a dish, set its quantity, remove with zero or swap replace_dish_id atomically.
    Optional total, diet, ETA and allergen limits stay until the cart is emptied. Every edit invalidates checkout."""
    return c.edit(
        user(ctx),
        c.Edit(
            dish_id=dish_id,
            quantity=quantity,
            restaurant_id=restaurant_id,
            mode=mode,
            replace_dish_id=replace_dish_id,
            expected_revision=expected_revision,
            max_total=max_total,
            max_eta_minutes=max_eta_minutes,
            diet=diet,
            exclude_allergens=exclude_allergens or [],
        ),
    )


@server.tool()
@offload
def view_cart(ctx: Context) -> c.Cart:
    """Read your live items, quantities, address, budget, INR total, ETA and revision."""
    return c.view(user(ctx))


@server.tool()
@offload
def preview_order(ctx: Context, expected_revision: Revision | None = None) -> c.Preview:
    """Get a five-minute single-use confirmation_id. Show the preview and wait for a clear yes."""
    return c.preview(user(ctx), expected_revision, session=ctx.request_context.request.state.session)


@server.tool()
@offload
def place_order(
    ctx: Context, confirmation_id: Annotated[str, Field(min_length=1, max_length=128)]
) -> c.Placed:
    """Only after yes, redeem a preview. Above ₹2000 ask again before using the new confirmation_id."""
    return c.place(user(ctx), confirmation_id, session=ctx.request_context.request.state.session)


@server.tool()
@offload
def track_order(ctx: Context, order_id: OrderID | None = None) -> c.Order:
    """Track one of your own orders. Defaults to the latest."""
    return c.track(user(ctx), order_id)


@server.tool()
@offload
def cancel_order(ctx: Context, order_id: OrderID) -> c.Order:
    """Cancel a specified order while PLACED or ACCEPTED, only upon user request."""
    return c.track(user(ctx), order_id, cancel=True)


mcp_app = server.streamable_http_app()


@asynccontextmanager
async def client(app, token, emit):
    """Use actual MCP negotiation and tools/call, with an in-process HTTP transport."""
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            trust_env=False,
            headers={"Authorization": "Bearer " + token},
        ) as http,
        streamable_http_client("http://twiggy.internal/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()

        async def call(name, **kwargs):
            safe = {k: v for k, v in kwargs.items() if k != "confirmation_id"}
            await emit("tool", {"name": name, "arguments": safe})
            result = await session.call_tool(name, kwargs)
            if result.isError:
                message = result.content[0].text
                await emit("result", {"name": name, "error": message})
                raise Rule(message)
            data = result.structuredContent
            summary = {"name": name}
            for k in ("total", "status", "order_id", "requires_second_confirmation"):
                if k in data:
                    summary[k] = data[k]
            for k in ("dishes", "restaurants", "items"):
                if k in data:
                    summary[k] = len(data[k])
            await emit("result", summary)
            return data

        yield call
