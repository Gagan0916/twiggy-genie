import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from pydantic import ValidationError

from twiggy import agent, language
from twiggy.catalog import DISH, Dish, load


class InterpretationTests(unittest.IsolatedAsyncioTestCase):
    def test_currency_and_exclusions(self):
        self.assertEqual(language.quantity("dosa for 300 rupees"), 1)
        self.assertEqual(language.quantity("biryani for two"), 2)
        self.assertEqual(language.exclusions("no peanuts, dairy and soy"), ["dairy", "peanut", "soy"])
        self.assertTrue(language.unsupported("allergic to kiwi"))
        self.assertFalse(language.unsupported("no peanut, i prefer rice"))

    def test_catalogue_validation(self):
        row = DISH["D0001"].model_dump()
        for update in (
            {"price": -1},
            {"id": "bad"},
            {"allergens": ["unlisted"]},
            {"jain_friendly": "false"},
        ):
            with self.assertRaises(ValidationError):
                Dish.model_validate(row | update)
        with tempfile.TemporaryDirectory() as folder, patch("twiggy.catalog.DATA", Path(folder)):
            (Path(folder) / "sample.json").write_text(json.dumps([row, row]))
            with self.assertRaises(ValueError):
                load("sample", Dish)

    async def test_model_responses_are_only_search_proposals(self):
        fn = {"name": "search_restaurants", "arguments": json.dumps({"query": "dosa", "cuisine": ""})}
        answer = {"type": "function", "function": fn}

        def envelope(calls):
            return httpx.Response(
                200,
                json={"choices": [{"message": {"tool_calls": calls}}], "usage": {"untrusted": "hidden"}},
            )

        client = httpx.AsyncClient
        for calls in (
            [answer],
            [answer, answer],
            [],
            [{"type": "function", "function": fn | {"name": "view_cart"}}],
            [
                {
                    "type": "function",
                    "function": fn
                    | {"arguments": json.dumps({"query": "soup", "cuisine": "", "extra": 1})},
                }
            ],
            None,
        ):
            emit = AsyncMock()

            def handler(req, case=calls):
                self.assertEqual(req.url.host, "model.invalid")
                self.assertEqual(
                    [x["function"]["name"] for x in json.loads(req.content)["tools"]],
                    ["search_restaurants"],
                )
                return envelope(case) if case is not None else httpx.Response(200, content=b" " * 65537)

            with (
                patch.dict(
                    os.environ,
                    GENIE_MODEL="fixture",
                    GENIE_API_KEY="unused",
                    GENIE_BASE_URL="https://model.invalid/v1",
                ),
                patch(
                    "twiggy.language.httpx.AsyncClient",
                    side_effect=lambda **kw: client(transport=httpx.MockTransport(handler), **kw),
                ),
            ):
                result = await language.interpret("test meal", emit)
            self.assertEqual(result, {"query": "dosa"} if calls == [answer] else {})
            self.assertNotIn("untrusted", str(emit.call_args))

    async def test_reject_insecure_model_root(self):
        with (
            patch.dict(
                os.environ,
                GENIE_MODEL="fixture",
                GENIE_API_KEY="unused",
                GENIE_BASE_URL="http://model.invalid",
            ),
            patch("twiggy.language.httpx.AsyncClient") as client,
        ):
            self.assertFalse(await language.interpret("test meal", AsyncMock()))
            client.assert_not_called()

    async def test_model_cannot_write(self):
        calls = []

        async def call(name, **args):
            calls.append(name)
            if name == "view_cart":
                return {"items": [], "budget": 500, "total": 0, "city": "Delhi", "revision": 0}
            return {
                "restaurants": [
                    {
                        "name": "Kitchen",
                        "cuisine": "South Indian",
                        "rating": 4,
                        "dishes": [
                            {"id": "D0001", "name": "Dosa", "eta_minutes": 20, "price": 300, "rating": 4}
                        ],
                    }
                ]
            }

        with patch("twiggy.agent.interpret", return_value={"query": "dosa"}):
            result = await agent.respond(1, "local favourite", call, AsyncMock(), {})
        self.assertEqual(calls, ["view_cart", "search_restaurants"])
        self.assertEqual(result["kind"], "choices")
