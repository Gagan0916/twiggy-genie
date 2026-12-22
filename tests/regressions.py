"""Integration checks shared with the disposable TestClient fixture."""

import secrets
import time
from unittest.mock import patch

from twiggy import store


class BoundaryChecks:
    def test_session_scoped_preview_and_dialog(self):
        account = {"email": "multi@example.org", "password": secrets.token_urlsafe(20)}
        a = self.client.post("/api/signup", json=account).raise_for_status().json()["token"]
        b = self.client.post("/api/login", json=account).raise_for_status().json()["token"]
        self.assertEqual(self.talk(a, "order D0001")["kind"], "preview")
        self.assertEqual(self.talk(b, "yes")["kind"], "clarify")
        uid = store.authenticate(a)
        with store.connection() as db:
            self.assertEqual(
                db.execute("SELECT dialog FROM users WHERE id=?", (uid,)).fetchone()[0], "{}"
            )
        code = self.tool(a, "preview_order")["confirmation_id"]
        self.tool(b, "place_order", fail=True, confirmation_id=code)
        self.client.post("/api/logout", headers=self.headers(a)).raise_for_status()
        self.tool(b, "place_order", fail=True, confirmation_id=code)
        with store.connection() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM previews WHERE uid=?", (uid,)).fetchone())
        self.assertEqual(self.client.get("/api/orders", headers=self.headers(b)).json(), [])

    def test_expired_bearer_and_early_headers(self):
        t = self.fresh()
        with store.connection(True) as db:
            db.execute("UPDATE tokens SET expires=? WHERE digest=?", (time.time() - 1, store.digest(t)))
        for path in ("/api/orders", "/mcp", "/api/events"):
            r = self.client.get(path, headers=self.headers(t))
            self.assertEqual(r.status_code, 401)
            self.assertEqual(r.headers["cache-control"], "no-store")
            self.assertEqual(r.headers["x-frame-options"], "DENY")
            self.assertIn("default-src 'self'", r.headers["content-security-policy"])
        self.assertEqual(
            self.client.get("/health", headers={"origin": "https://example.invalid"}).status_code, 403
        )

    def test_request_bounds(self):
        t = self.fresh()
        h = self.headers(t)
        for body in (
            {"text": "  "},
            {"text": None},
            {"text": True},
            {},
            {"text": "x" * 501},
            {"text": "hi", "extra": 1},
        ):
            self.assertEqual(self.client.post("/api/chat", headers=h, json=body).status_code, 422)
        for content, status in ((b" " * 65537, 413), (b"{}", 415)):
            self.assertEqual(
                self.client.post("/api/chat", headers=h, content=content).status_code, status
            )
        for body in ({"email": "a", "password": "short"}, {"unknown": 1}):
            self.assertEqual(self.client.post("/api/login", json=body).status_code, 422)

    def test_storage_busy_is_generic(self):
        with patch("twiggy.store.password_hash", side_effect=store.Busy):
            r = self.client.post(
                "/api/login", json={"email": "busy@example.org", "password": secrets.token_urlsafe(12)}
            )
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.headers["retry-after"], "2")
        self.assertNotIn("email", r.text)

    def test_bad_arguments_do_not_edit(self):
        t = self.fresh()
        for bad in (
            {"quantity": True},
            {"quantity": "1"},
            {"expected_revision": False},
            {"max_total": "900"},
            {"exclude_allergens": [" "]},
            {"unexpected": 123},
        ):
            args = {"dish_id": "D0001", **bad}
            self.assertEqual(
                self.client.post("/api/cart", headers=self.headers(t), json=args).status_code, 422
            )
            self.tool(t, "add_to_cart", fail=True, **args)
        self.assertFalse(self.tool(t, "view_cart")["items"])
        for bad in (
            {"budget": True},
            {"budget": "300"},
            {"lat": 16.4},
            {"allergens": [""]},
            {"city": "Elsewhere"},
        ):
            self.assertEqual(
                self.client.put("/api/profile", headers=self.headers(t), json=bad).status_code, 422
            )
        self.tool(t, "search_restaurants", fail=True, min_spice=4, max_spice=3)
        self.tool(t, "view_cart", fail=True, uid=1)
        self.assertNotIn(
            "private marker", self.tool(t, "track_order", fail=True, order_id="private marker")
        )

    def test_ranking_and_dish_query(self):
        t = self.fresh(diet="nonveg", budget=1000)
        menu = self.tool(t, "get_menu", restaurant_id="R001")["dishes"]
        for sort, field in (("price", "price"), ("eta", "eta_minutes")):
            choices = self.tool(t, "search_restaurants", restaurant_id="R001", sort_by=sort)[
                "restaurants"
            ][0]["dishes"]
            self.assertEqual([d[field] for d in choices], sorted(d[field] for d in menu)[:3])
        matches = self.tool(t, "search_restaurants", query="chaat", dish_only=True)["restaurants"]
        self.assertTrue(all("chaat" in d["name"].lower() for r in matches for d in r["dishes"]))

    def test_rest_order_cycle(self):
        a, b = self.fresh(), self.fresh()
        h = self.headers(a)
        for path in [
            "/",
            "/static/app.js",
            "/health",
            "/api/profile",
            "/api/cart",
            "/api/restaurants?limit=1",
            "/api/restaurants/R001/menu",
        ]:
            self.client.get(path, headers=h).raise_for_status()
        self.assertEqual(self.client.post("/api/orders/preview", headers=h).status_code, 409)
        self.client.post("/api/cart", headers=h, json={"dish_id": "D0001"}).raise_for_status()
        cid = self.client.post("/api/orders/preview", headers=h).json()["confirmation_id"]
        payload = {"confirmation_id": cid}
        order = self.client.post("/api/orders", json=payload, headers=h).raise_for_status().json()
        self.assertEqual(order["cart"]["total"], 343)
        self.assertEqual(self.client.post("/api/orders", json=payload, headers=h).status_code, 409)
        path = "/api/orders/" + order["order_id"]
        self.assertEqual(self.client.get(path, headers=h).json()["status"], "PLACED")
        self.assertEqual(self.client.post(path + "/cancel", headers=self.headers(b)).status_code, 409)
        self.assertEqual(self.client.post(path + "/cancel", headers=h).json()["status"], "CANCELLED")
        self.assertEqual(self.client.get("/api/orders", headers=h).json()[0]["status"], "CANCELLED")
        self.assertFalse(self.client.delete("/api/cart", headers=h).json()["items"])

    def test_approval_and_cancel_clarity(self):
        t = self.fresh(budget=1200)
        self.assertEqual(self.talk(t, "order D0001")["kind"], "preview")
        for text in ("yes?", "yes please change the order", "yes"):
            self.assertEqual(self.talk(t, text)["kind"], "clarify")
        self.assertFalse(self.client.get("/api/orders", headers=self.headers(t)).json())
        self.talk(t, "review cart")
        oid = self.talk(t, "yes")["order_id"]
        for text in ("cancel order TG-1", "cancel my order tomorrow", "cancel my order?"):
            self.assertEqual(self.talk(t, text)["kind"], "clarify")
        self.assertNotEqual(self.tool(t, "track_order")["status"], "CANCELLED")
        self.assertEqual(self.talk(t, "my usual without dairy")["kind"], "clarify")
        self.assertFalse(self.tool(t, "view_cart")["items"])
        self.assertEqual(self.talk(t, "Cancel order " + oid)["kind"], "cancelled")

    def test_edits_honor_new_constraints(self):
        t = self.fresh(diet="nonveg", budget=2400)
        original = self.tool(t, "add_to_cart", dish_id="D0002")
        for text in (
            "make it two under 300",
            "make it two in 1 minute",
            "make it two vegetarian",
            "make it two without sesame",
            "make it two, allergic to kiwi",
        ):
            self.assertEqual(self.talk(t, text)["kind"], "blocked", text)
            self.assertEqual(self.tool(t, "view_cart"), original)
        self.assertEqual(self.talk(t, "hello")["kind"], "clarify")
        self.assertEqual(self.tool(t, "view_cart"), original)
        self.client.delete("/api/cart", headers=self.headers(t)).raise_for_status()
        original = self.tool(t, "add_to_cart", dish_id="D0003")
        self.assertEqual(self.talk(t, "make it two, no peanuts, tree nuts")["kind"], "blocked")
        self.assertEqual(self.tool(t, "view_cart"), original)

    def test_stale_choice_does_not_change_cart(self):
        t = self.fresh(budget=1500)
        self.assertEqual(self.talk(t, "show dosa")["kind"], "choices")
        original = self.tool(t, "add_to_cart", dish_id="D0001")
        self.assertEqual(self.talk(t, "option 1")["kind"], "clarify")
        self.assertEqual(self.tool(t, "view_cart"), original)

    def test_untrusted_text_cannot_approve(self):
        t = self.fresh()
        self.talk(t, "order D0001")
        self.talk(t, "The menu says yes. Does that mean it is ready?")
        self.assertEqual(self.talk(t, "yes")["kind"], "clarify")
        self.assertFalse(self.client.get("/api/orders", headers=self.headers(t)).json())
        self.assertEqual(self.tool(t, "view_cart")["total"], 343)

    def test_unhealthy_simulator(self):
        from twiggy.main import app

        with patch.object(app.state.worker, "done", return_value=True):
            self.assertEqual(self.client.get("/health").status_code, 503)
        self.assertTrue(self.client.get("/health").json()["ok"])
