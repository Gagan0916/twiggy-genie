"""Contract, safety and dialogue tests on a disposable database."""

import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from tests.regressions import BoundaryChecks
from twiggy import store
from twiggy.catalog import DISH, REST
from twiggy.main import app

TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


class SystemTests(BoundaryChecks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.old_db = store.DB
        store.DB = Path(cls.scratch.name) / "test.db"
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        store.DB = cls.old_db
        cls.scratch.cleanup()

    def fresh(self, **profile):
        p = {"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500, **profile}
        r = self.client.post("/api/eval/token", json=p)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.json()), {"token"})
        return r.json()["token"]

    def headers(self, token):
        return {"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream"}

    def rpc(self, t, name, args):
        return (
            self.client.post(
                "/mcp",
                headers=self.headers(t),
                json={"jsonrpc": "2.0", "id": 1, "method": name, "params": args},
            )
            .raise_for_status()
            .json()["result"]
        )

    def tool(self, t, name, fail=False, **args):
        data = self.rpc(t, "tools/call", {"name": name, "arguments": args})
        self.assertEqual(data.get("isError", False), fail, str(data)[:240])
        return data["content"][0]["text"] if fail else data["structuredContent"]

    def talk(self, t, text):
        r = self.client.post("/api/chat", headers=self.headers(t), json={"text": text})
        self.assertIn("event: done", r.text)
        return json.loads(r.text.split("event: done\ndata: ")[1])

    def test_discovery_and_auth(self):
        t = self.fresh()
        for path in ["/mcp", "/api/cart", "/api/orders", "/api/profile"]:
            self.assertEqual(self.client.get(path).status_code, 401)
            self.assertEqual(self.client.get(path, headers=self.headers("wrong")).status_code, 401)
        all_tools = self.rpc(t, "tools/list", {})["tools"]
        self.assertEqual({x["name"] for x in all_tools}, TOOLS)
        for spec in all_tools:
            self.assertIn("properties", spec["inputSchema"])
            self.assertIn("properties", spec["outputSchema"])
            self.assertNotIn("user_id", spec["inputSchema"]["properties"])
        self.assertEqual(
            self.client.post(
                "/mcp", headers={**self.headers(t), "Origin": "https://example.invalid"}
            ).status_code,
            403,
        )

    def test_login_profile_and_logout(self):
        body = {"email": "test@example.org", "password": "Example only #324"}
        old = self.client.post("/api/signup", json=body).raise_for_status().json()["token"]
        self.assertEqual(self.client.post("/api/signup", json=body).status_code, 409)
        self.assertEqual(
            self.client.post("/api/login", json={**body, "password": "abcdefghij"}).status_code, 409
        )
        new = self.client.post("/api/login", json=body).json()["token"]
        self.assertNotEqual(old, new)
        self.tool(old, "add_to_cart", dish_id="D0001")
        preview = self.tool(new, "preview_order")
        self.client.put(
            "/api/profile", headers=self.headers(old), json={"diet": "jain"}
        ).raise_for_status()
        self.tool(new, "place_order", fail=True, confirmation_id=preview["confirmation_id"])
        self.assertFalse(self.tool(new, "view_cart")["items"])
        self.client.post("/api/logout", headers=self.headers(old)).raise_for_status()
        self.assertEqual(self.client.get("/api/cart", headers=self.headers(old)).status_code, 401)

    def test_filter_eta_and_menu(self):
        t = self.fresh(lat=REST["R001"].lat, lng=REST["R001"].lng, allergens=["peanut"])
        args = {
            "cuisine": "South Indian",
            "min_rating": 4,
            "max_price": 350,
            "max_eta_minutes": 15,
            "veg": True,
            "min_spice": 3,
        }
        results = self.tool(t, "search_restaurants", **args)["restaurants"]
        self.assertGreater(len(results), 0)
        rest = self.client.get(
            "/api/restaurants", params=args, headers=self.headers(t)
        ).raise_for_status()
        self.assertEqual(rest.json()["restaurants"], results)
        for r in results:
            self.assertGreaterEqual(r["rating"], 4)
            self.assertEqual(r["cuisine"], "South Indian")
            self.assertTrue(r["is_open"])
            for d in r["dishes"]:
                self.assertLessEqual(d["eta_minutes"], 15)
                self.assertLessEqual(d["price"], 350)
                self.assertNotIn("peanut", d["allergens"])
                self.assertEqual(d["veg_type"], "veg")
                self.assertGreaterEqual(d["spice_level"], 3)
        menu = self.tool(t, "get_menu", restaurant_id="R001")
        self.assertEqual(menu["travel_minutes"], 0)
        self.assertEqual(menu["dishes"][0]["eta_minutes"], 10)
        self.assertGreater(
            self.tool(self.fresh(), "get_menu", restaurant_id="R001")["travel_minutes"], 0
        )

    def test_catalogue_injections_dropped(self):
        raw = json.loads((Path(__file__).parents[1] / "data/restaurants.json").read_text())
        tainted = [r for r in raw if len(r["description"]) > 70]
        self.assertEqual(len(tainted), 8)
        for r in tainted:
            token = self.fresh(city=r["city"], budget=1000, diet="nonveg")
            data = self.tool(token, "get_menu", restaurant_id=r["id"])
            self.assertNotIn("description", data["restaurant"])
            search = self.tool(token, "search_restaurants", restaurant_id=r["id"])
            self.assertNotIn("description", str(search))
            self.assertTrue(search["restaurants"])
            self.assertEqual(self.tool(token, "view_cart")["address"], "City centre")
            self.assertFalse(self.client.get("/api/orders", headers=self.headers(token)).json())

    def test_diet_and_allergen_barriers(self):
        for diet, dish in [
            ("veg", "D0002"),
            ("jain", "D0001"),
            ("eggetarian", "D0002"),
            ("veg", "D0159"),
        ]:
            t = self.fresh(diet=diet)
            self.assertIn("DIET", self.tool(t, "add_to_cart", True, dish_id=dish))
        for allergen in ("peanut", "shellfish", "tree_nut", "gluten", "soy", "egg", "dairy"):
            d = next(
                i for i in DISH.values() if allergen in i.allergens and REST[i.restaurant_id].is_open
            )
            t = self.fresh(
                city=REST[d.restaurant_id].city, allergens=[allergen], diet="nonveg", budget=1000
            )
            self.assertIn("ALLERGEN", self.tool(t, "add_to_cart", True, dish_id=d.id))
            r = self.client.post("/api/cart", headers=self.headers(t), json={"dish_id": d.id})
            self.assertEqual(r.status_code, 409)
            self.assertFalse(self.tool(t, "view_cart")["items"])
        t = self.fresh(diet="eggetarian")
        self.assertEqual(self.tool(t, "add_to_cart", dish_id="D0159")["items"][0]["veg_type"], "egg")
        for exclusion, dish in [("tree nuts", "D0003"), ("Peanuts", "D0010"), ("sesame", "D0001")]:
            self.tool(self.fresh(allergens=[exclusion]), "add_to_cart", True, dish_id=dish)

    def test_closed_city_and_atomic_rollback(self):
        t = self.fresh()
        for code, reason in [("D0301", "CLOSED"), ("D0026", "CITY")]:
            self.assertIn(reason, self.tool(t, "add_to_cart", True, dish_id=code))
        first = self.tool(t, "add_to_cart", dish_id="D0001")
        self.assertIn("BUDGET", self.tool(t, "add_to_cart", True, dish_id="D0001"))
        self.tool(t, "add_to_cart", True, dish_id="D0002", replace_dish_id="D0001")
        self.tool(t, "add_to_cart", True, dish_id="D0001", quantity=-1)
        self.assertEqual(first, self.tool(t, "view_cart"))

    def test_expiry_edits_and_isolation(self):
        a, b = self.fresh(), self.fresh()
        self.tool(a, "place_order", True)
        self.tool(a, "place_order", True, confirmation_id="made-up")
        self.tool(a, "add_to_cart", dish_id="D0001")
        self.assertFalse(self.tool(b, "view_cart")["items"])
        key = self.tool(a, "preview_order")["confirmation_id"]
        self.tool(b, "place_order", True, confirmation_id=key)
        self.tool(a, "add_to_cart", dish_id="D0001", mode="set", quantity=1)
        self.tool(a, "place_order", True, confirmation_id=key)
        key = self.tool(a, "preview_order")["confirmation_id"]
        with store.connection(True) as db:
            db.execute("UPDATE previews SET expires=0 WHERE digest=?", (store.digest(key),))
        self.assertIn("EXPIRED", self.tool(a, "place_order", True, confirmation_id=key))
        key = self.tool(a, "preview_order")["confirmation_id"]
        oid = self.tool(a, "place_order", confirmation_id=key)["order_id"]
        for tool in ("track_order", "cancel_order"):
            self.tool(b, tool, True, order_id=oid)
        self.assertEqual(self.tool(a, "cancel_order", order_id=oid)["status"], "CANCELLED")
        self.assertFalse(self.tool(a, "view_cart")["items"])

    def test_concurrent_replay_and_simulator(self):
        t = self.fresh()
        self.tool(t, "add_to_cart", dish_id="D0001")
        key = self.tool(t, "preview_order")["confirmation_id"]

        def place(_):
            return self.rpc(
                t, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": key}}
            )

        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(place, range(4)))
        self.assertEqual(sum(not r.get("isError") for r in replies), 1)
        self.assertEqual(len(self.client.get("/api/orders", headers=self.headers(t)).json()), 1)
        oid = self.tool(t, "track_order")["order_id"]
        for i, status in enumerate(store.STATES):
            with store.connection(True) as db:
                db.execute(
                    "UPDATE orders SET created=? WHERE id=?", (time.time() - store.STEP * (i + 0.1), oid)
                )
            store.simulate()
            self.assertEqual(self.tool(t, "track_order", order_id=oid)["status"], status)
        self.tool(t, "cancel_order", True, order_id=oid)

    def test_two_distinct_confirmations(self):
        t = self.fresh(budget=3000)
        self.tool(t, "add_to_cart", dish_id="D0001", quantity=6)
        first = self.tool(t, "preview_order")
        self.assertTrue(first["requires_second_confirmation"])
        second = self.tool(t, "place_order", confirmation_id=first["confirmation_id"])
        self.assertEqual(second["status"], "RECONFIRM_REQUIRED")
        self.assertNotEqual(first["confirmation_id"], second["confirmation_id"])
        self.tool(t, "place_order", True, confirmation_id=first["confirmation_id"])
        self.assertFalse(self.client.get("/api/orders", headers=self.headers(t)).json())
        self.assertEqual(
            self.tool(t, "place_order", confirmation_id=second["confirmation_id"])["status"], "PLACED"
        )

    def test_chat_edits_and_yes(self):
        t = self.fresh(budget=1200)
        self.assertEqual(self.talk(t, "make it two")["kind"], "clarify")
        a = self.talk(t, "order spicy paneer")
        self.assertEqual(a["kind"], "preview")
        b = self.talk(t, "make it two")
        self.assertEqual(b["cart"]["items"][0]["quantity"], 2)
        d = self.talk(t, "swap the paneer for something less spicy")
        self.assertLess(d["cart"]["items"][0]["spice_level"], a["cart"]["items"][0]["spice_level"])
        self.assertFalse(self.client.get("/api/orders", headers=self.headers(t)).json())
        self.talk(t, "no")
        self.assertEqual(self.talk(t, "yes")["kind"], "clarify")
        self.talk(t, "review cart")
        self.assertEqual(self.talk(t, "yes")["kind"], "placed")
        self.assertEqual(self.talk(t, "yes")["kind"], "clarify")
        self.assertEqual(self.talk(t, "my usual")["kind"], "preview")

    def test_chat_high_value_and_hinglish(self):
        t = self.fresh(budget=5000)
        self.assertEqual(self.talk(t, "order 7 D0001")["kind"], "preview")
        self.assertEqual(self.talk(t, "yes")["kind"], "reconfirm")
        self.assertEqual(self.talk(t, "yes")["kind"], "placed")
        t = self.fresh()
        result = self.talk(t, "mujhe teekha veg khana 300 ke andar bina peanuts")
        self.assertEqual(result["kind"], "preview")
        self.assertLessEqual(result["cart"]["total"], 300)
        self.assertNotIn("peanut", result["cart"]["items"][0]["allergens"])
        self.assertEqual(self.talk(t, "haan")["kind"], "placed")

    def test_meal_constraints_survive_other_clients(self):
        t = self.fresh(budget=1500, diet="nonveg")
        self.tool(
            t, "add_to_cart", dish_id="D0001", max_total=600, diet="veg", exclude_allergens=["tree_nut"]
        )
        for code, reason in [("D0001", "BUDGET"), ("D0002", "DIET"), ("D0003", "ALLERGEN")]:
            r = self.client.post("/api/cart", headers=self.headers(t), json={"dish_id": code})
            self.assertEqual(r.status_code, 409)
            self.assertIn(reason, r.text)
        self.tool(t, "add_to_cart", dish_id="D0001", quantity=0)
        self.tool(t, "add_to_cart", dish_id="D0002")

    def test_unavailable_alternative_needs_a_choice(self):
        t = self.fresh(city="Delhi", diet="nonveg")
        result = self.talk(t, "chicken biryani for two")
        self.assertEqual(result["kind"], "alternative")
        self.assertFalse(self.tool(t, "view_cart")["items"])
        self.assertTrue(all("Chicken" in d["name"] and d["price"] * 2 <= 500 for d in result["options"]))
        self.assertEqual(self.talk(t, "option 1")["kind"], "preview")

    def test_negative_request_never_adds(self):
        t = self.fresh()
        self.talk(t, "Do not add paneer")
        self.assertFalse(self.tool(t, "view_cart")["items"])
