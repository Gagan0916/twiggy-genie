"""One implementation for REST, Genie and remote tools. Monetary amounts are integer INR."""

import hmac
import secrets
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import store
from .catalog import (
    DISH,
    MENUS,
    REST,
    Diet,
    Dish,
    DishID,
    Exclusion,
    Restaurant,
    RestaurantID,
    normalize,
    restriction,
    travel,
)
from .store import Rule, connection, profile


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field("", max_length=100)
    cuisine: str = Field("", max_length=60)
    restaurant_id: RestaurantID | None = None
    city: str | None = Field(None, max_length=60)
    dish_only: bool = False
    sort_by: Literal["rating", "price", "eta"] = "rating"
    diet: Diet | None = None
    veg: bool | None = None
    exclude_allergens: list[Exclusion] = Field(default_factory=list, max_length=24)
    min_rating: float = Field(0, ge=0, le=5)
    max_price: int | None = Field(None, ge=0)
    max_eta_minutes: int | None = Field(None, ge=0)
    min_spice: int = Field(0, ge=0, le=5)
    max_spice: int = Field(5, ge=0, le=5)
    limit: int = Field(10, ge=1, le=20)

    @model_validator(mode="after")
    def ordered(self):
        if self.min_spice > self.max_spice:
            raise ValueError("Minimum spice cannot exceed maximum spice.")
        return self


class Option(Dish):
    eta_minutes: int


class Match(Restaurant):
    distance_km: float
    travel_minutes: int
    eta_minutes: int
    min_price: int
    dishes: list[Option]


class Search(BaseModel):
    restaurants: list[Match]
    city: str
    budget: int


class Menu(BaseModel):
    restaurant: Restaurant
    dishes: list[Option]
    distance_km: float
    travel_minutes: int
    deliverable: bool


class Line(Option):
    quantity: int
    subtotal: int


class Limits(BaseModel):
    max_total: int | None = Field(None, ge=0)
    max_eta_minutes: int | None = Field(None, ge=0)
    diet: Diet | None = None
    exclude_allergens: list[Exclusion] = Field(default_factory=list, max_length=24)

    def tighten(self, added):
        for key in ("max_total", "max_eta_minutes"):
            value = getattr(added, key)
            if value is not None and (getattr(self, key) is None or value < getattr(self, key)):
                setattr(self, key, value)
        self.exclude_allergens = normalize(self.exclude_allergens + added.exclude_allergens)
        if len(self.exclude_allergens) > 24:
            raise Rule("LIMIT: Too many excluded allergens.")
        stricter = ["jain", "veg", "eggetarian", "nonveg", None]
        self.diet = min([self.diet, added.diet], key=stricter.index)


def limits_for(db, uid):
    row = db.execute("SELECT constraints_json FROM cart_limits WHERE uid=?", (uid,)).fetchone()
    return Limits.model_validate_json(row[0]) if row else Limits()


class Cart(BaseModel):
    items: list[Line]
    restaurant_id: str | None
    restaurant_name: str | None
    total: int
    eta_minutes: int
    budget: int
    revision: int
    city: str
    address: str


class Preview(BaseModel):
    cart: Cart
    confirmation_id: str
    expires_at: int
    requires_second_confirmation: bool
    message: str


class Order(BaseModel):
    order_id: str
    cart: Cart
    status: Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]
    created_at: float


class Placed(BaseModel):
    status: Literal["PLACED", "RECONFIRM_REQUIRED"]
    order_id: str | None = None
    confirmation_id: str | None = None
    cart: Cart
    message: str


class Edit(Limits):
    model_config = ConfigDict(extra="forbid", strict=True)
    dish_id: DishID
    quantity: int = Field(1, ge=0, le=50, strict=True)
    restaurant_id: RestaurantID | None = None
    replace_dish_id: DishID | None = None
    mode: Literal["add", "set"] = "add"
    expected_revision: int | None = Field(None, ge=0)


def options(p, r, f, minutes):
    exclusions = normalize(p.allergens + f.exclude_allergens)
    key = f.query.strip().casefold()
    if key and not f.dish_only and any(key in s.casefold() for s in (r.name, r.cuisine, r.id)):
        key = ""
    for d in MENUS[r.id]:
        if restriction(d, p.diet, exclusions) or (f.diet and restriction(d, f.diet, exclusions)):
            continue
        if f.veg is not None and (d.veg_type == "veg") != f.veg:
            continue
        if not f.min_spice <= d.spice_level <= f.max_spice:
            continue
        if d.price > p.budget or (f.max_price is not None and d.price > f.max_price):
            continue
        eta = d.prep_minutes + minutes
        if f.max_eta_minutes is not None and eta > f.max_eta_minutes:
            continue
        if key and key not in d.name.casefold() and key not in d.id.casefold():
            continue
        yield d


def option(d, minutes):
    return Option(**d.model_dump(), eta_minutes=d.prep_minutes + minutes)


def search(uid, f):
    with connection() as db:
        p = profile(db, uid)
    results = []

    def rank(d):
        if f.sort_by == "price":
            return (d.price, -d.rating, d.prep_minutes)
        if f.sort_by == "eta":
            return (d.prep_minutes, -d.rating, d.price)
        return (-d.rating, d.prep_minutes, d.price)

    if f.city and f.city.casefold() != p.city.casefold():
        raise Rule("CITY: Change your delivery profile to search another city.")
    for r in REST.values():
        if not r.is_open or r.city != p.city or r.rating < f.min_rating:
            continue
        if f.restaurant_id and f.restaurant_id != r.id:
            continue
        if f.cuisine.casefold() not in r.cuisine.casefold():
            continue
        km, minutes = travel(p, r)
        dishes = sorted(options(p, r, f, minutes), key=rank)
        if dishes:
            results.append(
                Match(
                    **r.model_dump(),
                    distance_km=km,
                    travel_minutes=minutes,
                    eta_minutes=minutes + min(d.prep_minutes for d in dishes),
                    min_price=min(d.price for d in dishes),
                    dishes=[option(d, minutes) for d in dishes[:3]],
                )
            )
    results.sort(key=lambda m: (-m.rating, m.eta_minutes, m.min_price))
    if f.sort_by == "price":
        results.sort(key=lambda m: m.min_price)
    elif f.sort_by == "eta":
        results.sort(key=lambda m: m.eta_minutes)
    return Search(restaurants=results[: f.limit], city=p.city, budget=p.budget)


def menu(uid, restaurant_id):
    if restaurant_id not in REST:
        raise Rule("RESTAURANT: Unknown restaurant.")
    r = REST[restaurant_id]
    with connection() as db:
        p = profile(db, uid)
    km, minutes = travel(p, r)
    return Menu(
        restaurant=r,
        dishes=[option(d, minutes) for d in options(p, r, Filters(), minutes)],
        travel_minutes=minutes,
        distance_km=km,
        deliverable=r.is_open and r.city == p.city,
    )


def quantities(db, uid):
    return dict(db.execute("SELECT dish,qty FROM cart WHERE uid=? ORDER BY rowid", (uid,)).fetchall())


def snapshot(db, uid):
    p = profile(db, uid)
    revision = db.execute("SELECT revision FROM users WHERE id=?", (uid,)).fetchone()[0]
    limits = limits_for(db, uid)
    items, restaurant = [], None
    for code, qty in quantities(db, uid).items():
        d = DISH[code]
        r = REST[d.restaurant_id]
        if not r.is_open:
            raise Rule("CLOSED: This restaurant is closed.")
        if r.city != p.city:
            raise Rule("CITY: This restaurant is outside your delivery city.")
        if restaurant and restaurant.id != r.id:
            raise Rule("RESTAURANT: Please finish or clear your current cart first.")
        conflict = restriction(d, p.diet, p.allergens)
        conflict = conflict or restriction(d, limits.diet or "nonveg", limits.exclude_allergens)
        if conflict:
            raise Rule(conflict)
        restaurant = r
        items.append(
            Line(
                **d.model_dump(),
                quantity=qty,
                subtotal=qty * d.price,
                eta_minutes=d.prep_minutes + travel(p, r)[1],
            )
        )
    total = sum(i.subtotal for i in items)
    if total > p.budget:
        raise Rule(
            f"BUDGET: ₹{total} exceeds your ₹{p.budget} limit. Edit your budget or reduce the quantity."
        )
    if limits.max_total is not None and total > limits.max_total:
        raise Rule(
            f"BUDGET: This cart is capped at ₹{limits.max_total}. Clear it to start a new request."
        )
    if limits.max_eta_minutes is not None and any(i.eta_minutes > limits.max_eta_minutes for i in items):
        raise Rule("ETA: That dish exceeds your delivery time limit.")
    return Cart(
        items=items,
        restaurant_id=restaurant.id if restaurant else None,
        restaurant_name=restaurant.name if restaurant else None,
        total=total,
        eta_minutes=max((i.eta_minutes for i in items), default=0),
        budget=p.budget,
        city=p.city,
        address=p.address,
        revision=revision,
    )


def view(uid):
    with connection() as db:
        return snapshot(db, uid)


def edit(uid, e):
    if e.dish_id not in DISH:
        raise Rule("DISH: Unknown dish.")
    if e.restaurant_id and DISH[e.dish_id].restaurant_id != e.restaurant_id:
        raise Rule("RESTAURANT: Dish does not belong to this restaurant.")
    with connection(True) as db:
        if (
            e.expected_revision is not None
            and db.execute("SELECT revision FROM users WHERE id=?", (uid,)).fetchone()[0]
            != e.expected_revision
        ):
            raise Rule("STALE: Your cart changed. Please review it.")
        current = quantities(db, uid)
        if e.replace_dish_id:
            if e.replace_dish_id not in current or e.quantity == 0:
                raise Rule("SWAP: Choose an item in your cart and a replacement.")
            db.execute("DELETE FROM cart WHERE uid=? AND dish=?", (uid, e.replace_dish_id))
            del current[e.replace_dish_id]
        if e.quantity == 0:
            db.execute("DELETE FROM cart WHERE uid=? AND dish=?", (uid, e.dish_id))
        else:
            count = e.quantity + (current.get(e.dish_id, 0) if e.mode == "add" else 0)
            if count > 50:
                raise Rule("QUANTITY: Maximum 50 of one dish.")
            db.execute("INSERT OR REPLACE INTO cart VALUES(?,?,?)", (uid, e.dish_id, count))
        if quantities(db, uid):
            limits = limits_for(db, uid)
            limits.tighten(e)
            db.execute("INSERT OR REPLACE INTO cart_limits VALUES(?,?)", (uid, limits.model_dump_json()))
        else:
            db.execute("DELETE FROM cart_limits WHERE uid=?", (uid,))
        store.changed(db, uid)
        cart = snapshot(db, uid)  # any violation rolls back the entire edit including a swap
        return cart


def reset(uid, new_profile=None):
    with connection(True) as db:
        if new_profile is not None:
            db.execute("UPDATE users SET profile=? WHERE id=?", (new_profile.model_dump_json(), uid))
        db.execute("DELETE FROM cart WHERE uid=?", (uid,))
        db.execute("DELETE FROM cart_limits WHERE uid=?", (uid,))
        store.changed(db, uid)
        return snapshot(db, uid)


def preview(uid, expected_revision=None, *, session):
    with connection(True) as db:
        cart = snapshot(db, uid)
        if not cart.items:
            raise Rule("EMPTY: Add a dish before checkout.")
        if expected_revision is not None and cart.revision != expected_revision:
            raise Rule("STALE: The cart changed. Review it again.")
        token, expires = secrets.token_urlsafe(32), int(time.time()) + 300
        db.execute(
            "INSERT OR REPLACE INTO previews(uid,digest,revision,snapshot,expires,stage,session_digest) VALUES(?,?,?,?,?,1,?)",
            (uid, store.digest(token), cart.revision, cart.model_dump_json(), expires, session),
        )
        return Preview(
            cart=cart,
            confirmation_id=token,
            expires_at=expires,
            requires_second_confirmation=cart.total > 2000,
            message="Show this preview and wait for an explicit yes before placing the order.",
        )


def place(uid, confirmation_id, *, session):
    with connection(True) as db:
        row = db.execute("SELECT * FROM previews WHERE uid=?", (uid,)).fetchone()
        live = db.execute(
            "SELECT 1 FROM tokens WHERE uid=? AND digest=? AND expires>?", (uid, session, time.time())
        ).fetchone()
        if (
            not live
            or not row
            or row["session_digest"] != session
            or not hmac.compare_digest(row["digest"], store.digest(confirmation_id))
        ):
            raise Rule("CONFIRMATION: Generate a fresh preview and confirm it first.")
        if row["expires"] <= time.time():
            raise Rule("EXPIRED: Your preview expired. Request a new preview.")
        cart = snapshot(db, uid)
        if (
            not cart.items
            or row["revision"] != cart.revision
            or row["snapshot"] != cart.model_dump_json()
        ):
            raise Rule("STALE: Your order changed. Request a new preview.")
        if cart.total > 2000 and row["stage"] == 1:
            next_id = secrets.token_urlsafe(32)
            db.execute("UPDATE previews SET digest=?,stage=2 WHERE uid=?", (store.digest(next_id), uid))
            return Placed(
                status="RECONFIRM_REQUIRED",
                confirmation_id=next_id,
                cart=cart,
                message=f"₹{cart.total} is above ₹2,000. Ask again. Only use the new ID after a second yes.",
            )
        oid = "TG-" + secrets.token_hex(8).upper()
        db.execute(
            "INSERT INTO orders VALUES(?,?,?,?,'PLACED')", (oid, uid, row["snapshot"], time.time())
        )
        db.execute("DELETE FROM cart WHERE uid=?", (uid,))
        db.execute("DELETE FROM cart_limits WHERE uid=?", (uid,))
        store.changed(db, uid)
        return Placed(status="PLACED", order_id=oid, cart=cart, message="Your order has been placed.")


def as_order(row):
    return Order(
        order_id=row["id"],
        cart=Cart.model_validate_json(row["snapshot"]),
        status=row["status"],
        created_at=row["created"],
    )


def history(uid):
    with connection() as db:
        return [
            as_order(r)
            for r in db.execute(
                "SELECT * FROM orders WHERE uid=? ORDER BY created DESC LIMIT 20", (uid,)
            )
        ]


def track(uid, order_id=None, cancel=False):
    with connection(cancel) as db:
        if order_id is None and not cancel:
            row = db.execute(
                "SELECT * FROM orders WHERE uid=? ORDER BY created DESC LIMIT 1", (uid,)
            ).fetchone()
        else:
            row = db.execute("SELECT * FROM orders WHERE uid=? AND id=?", (uid, order_id)).fetchone()
        if not row:
            raise Rule("ORDER: No matching order found.")
        order = as_order(row)
        if cancel:
            if (
                order.status not in {"PLACED", "ACCEPTED"}
                or time.time() - order.created_at >= store.STEP * 2
            ):
                raise Rule("TOO_LATE: Cancellation is only available before preparation.")
            db.execute("UPDATE orders SET status='CANCELLED' WHERE uid=? AND id=?", (uid, order_id))
            order.status = "CANCELLED"
        return order
