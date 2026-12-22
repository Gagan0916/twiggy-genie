"""Exercise a real loopback socket and the installed MCP SDK against a fresh test database."""

import asyncio
import json
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from twiggy import store
from twiggy.main import app


def check(condition, label):
    if not condition:
        raise RuntimeError(label)
    print("PASS", label, flush=True)


async def verify(root):
    async with httpx.AsyncClient(base_url=root, trust_env=False, timeout=12) as http:
        ready = (await http.get("/health")).raise_for_status().json()
        check(ready == {"ok": True, "restaurants": 120, "dishes": 3000}, "startup and seed integrity")
        check((await http.post("/mcp")).status_code == 401, "MCP requires bearer")
        token = (await http.post("/api/eval/token", json={})).raise_for_status().json()["token"]
        http.headers["Authorization"] = "Bearer " + token
        async with (
            http.stream("GET", "/api/events") as events,
            streamable_http_client(root + "/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            events.raise_for_status()
            lines = events.aiter_lines()

            async def state():
                async for line in lines:
                    if line.startswith("data: "):
                        return json.loads(line[6:])
                raise RuntimeError("SSE ended early")

            check((await state())["orders"] == [], "initial SSE state")
            await session.initialize()
            tools = (await session.list_tools()).tools
            check(
                len(tools) == 8 and all(t.inputSchema and t.outputSchema for t in tools),
                "SDK handshake and discovery",
            )

            async def tool(name, **arguments):
                result = await session.call_tool(name, arguments)
                if result.isError:
                    raise RuntimeError(name)
                return result.structuredContent

            check(
                (await tool("search_restaurants", query="D0001"))["restaurants"][0]["id"] == "R001",
                "search",
            )
            check((await tool("get_menu", restaurant_id="R001"))["deliverable"], "menu")
            await tool("add_to_cart", dish_id="D0001")
            cart = await tool("view_cart")
            preview = await tool("preview_order")
            check(
                preview["cart"] == cart
                and cart["total"] == 343
                and not (await http.get("/api/orders")).json(),
                "preview before simulated test approval",
            )
            placed = await tool("place_order", confirmation_id=preview["confirmation_id"])
            oid = placed["order_id"]
            check(
                (await tool("track_order", order_id=oid))["status"] == "PLACED", "placement and tracking"
            )
            check((await tool("cancel_order", order_id=oid))["status"] == "CANCELLED", "cancellation")
            async with asyncio.timeout(8):
                while True:
                    update = await state()
                    if update["orders"] == [{"id": oid, "status": "CANCELLED"}]:
                        break
            check(True, "pushed state change")
            (await http.post("/api/logout")).raise_for_status()
            async with asyncio.timeout(5):
                async for line in lines:
                    if line.startswith("data: "):
                        raise RuntimeError("Unexpected update after logout")
            check(
                (await http.get("/api/cart")).status_code == 401, "logout closes SSE and revokes access"
            )


async def main():
    with (
        tempfile.TemporaryDirectory() as directory,
        patch.object(store, "DB", Path(directory) / "smoke.sqlite3"),
        patch.object(store, "STEP", 60),
        socket.socket() as listener,
    ):
        listener.bind(("127.0.0.1", 0))
        root = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(40):
                while not server.started:
                    if task.done():
                        raise RuntimeError("Service failed to start")
                    await asyncio.sleep(0.05)
                await verify(root)
        finally:
            server.should_exit = True
            await task


if __name__ == "__main__":
    asyncio.run(main())
