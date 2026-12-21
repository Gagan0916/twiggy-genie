"""The public tool surface and the client used by Genie."""

from contextlib import asynccontextmanager
from typing import Annotated, Literal

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import Context, FastMCP
from pydantic import Field

from . import commerce as c
from .catalog import Diet
from .store import Rule

server = FastMCP(
    "Twiggy Genie",
    host="0.0.0.0",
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
def search_restaurants(
    ctx: Context,
    query: str = "",
    cuisine: str = "",
    city: str | None = None,
    restaurant_id: str | None = None,
    diet: Diet | None = None,
    veg: bool | None = None,
    exclude_allergens: list[str] | None = None,
    min_rating: float = 0,
    max_price: int | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int = 0,
    max_spice: int = 5,
    limit: int = 10,
) -> c.Search:
    """Find open local restaurants by name, dish, cuisine or ID. Returns up to 3 matching dishes each.
    INR per dish, restaurant rating 0–5, spice 0–5, limit 1–20. Filters only narrow profile rules."""
    args = locals().copy()
    del args["ctx"]
    args["exclude_allergens"] = exclude_allergens or []
    return c.search(user(ctx), c.Filters(**args))


@server.tool()
def get_menu(ctx: Context, restaurant_id: str) -> c.Menu:
    """List profile-compatible dishes, prices, declared allergens and ETAs. Check deliverable before adding."""
    return c.menu(user(ctx), restaurant_id)


@server.tool()
def add_to_cart(
    ctx: Context,
    dish_id: str,
    quantity: Annotated[int, Field(ge=0, le=50, strict=True)] = 1,
    restaurant_id: str | None = None,
    mode: Literal["add", "set"] = "add",
    replace_dish_id: str | None = None,
    expected_revision: int | None = None,
    max_total: int | None = None,
    max_eta_minutes: int | None = None,
    diet: Diet | None = None,
    exclude_allergens: list[str] | None = None,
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
def view_cart(ctx: Context) -> c.Cart:
    """Read your live items, quantities, address, budget, INR total, ETA and revision."""
    return c.view(user(ctx))


@server.tool()
def preview_order(ctx: Context, expected_revision: int | None = None) -> c.Preview:
    """Get a five-minute single-use confirmation_id. Show the preview and wait for a clear yes."""
    return c.preview(user(ctx), expected_revision)


@server.tool()
def place_order(ctx: Context, confirmation_id: str) -> c.Placed:
    """Only after yes, redeem a preview. Above ₹2000 ask again before using the new confirmation_id."""
    return c.place(user(ctx), confirmation_id)


@server.tool()
def track_order(ctx: Context, order_id: str | None = None) -> c.Order:
    """Track one of your own orders. Defaults to the latest."""
    return c.track(user(ctx), order_id)


@server.tool()
def cancel_order(ctx: Context, order_id: str) -> c.Order:
    """Cancel a specified order while PLACED or ACCEPTED, only upon user request."""
    return c.track(user(ctx), order_id, cancel=True)


mcp_app = server.streamable_http_app()


@asynccontextmanager
async def client(app, token, emit):
    """Use actual MCP negotiation and tools/call, with an in-process HTTP transport."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        trust_env=False,
        headers={"Authorization": "Bearer " + token},
    ) as http:
        async with streamable_http_client("http://twiggy.internal/mcp", http_client=http) as (
            read,
            write,
            _,
        ):
            async with ClientSession(read, write) as session:
                await session.initialize()

                async def call(name, **kwargs):
                    safe = {k: v for k, v in kwargs.items() if k != "confirmation_id"}
                    await emit("tool", {"name": name, "arguments": safe})
                    result = await session.call_tool(name, kwargs)
                    if result.isError:
                        message = result.content[0].text.split(":", 1)[-1].strip()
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
