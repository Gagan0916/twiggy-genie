"""Turn policy. Only the exact confirmation branch is allowed to place an order."""

import re

from . import store
from .catalog import DISH, REST, restriction
from .language import NUM, clean, has, interpret, meal, parse, quantity

YES = {
    "yes",
    "yes please",
    "yes place it",
    "yes place order",
    "yes confirm",
    "haan",
    "han",
    "ha",
    "ji haan",
}
NO = {
    "no",
    "no thanks",
    "nope",
    "stop",
    "nahi",
    "nahin",
    "don't order",
    "do not order",
    "cancel checkout",
}


def reply(kind, text, **data):
    return {"kind": kind, "text": text, **data}


def show(cart):
    return ", ".join(f"{x['quantity']} × {x['name']}" for x in cart["items"])


def order_question(cart):
    return (
        f"{show(cart)} from {cart['restaurant_name']} • ₹{cart['total']} • {cart['eta_minutes']} min "
        f"to {cart['address']}, {cart['city']}. "
    )


async def review(uid, call, cart, limits=None):
    if not cart["items"]:
        return reply("cart", "Your cart is empty. What would you like to try?")
    p = await call("preview_order", expected_revision=cart["revision"])
    cart = p["cart"]
    store.dialog(
        uid, {"pending": p["confirmation_id"], "limits": limits or {}, "revision": cart["revision"]}
    )
    extra = "This is over ₹2,000, so I’ll ask twice. " if p["requires_second_confirmation"] else ""
    return reply(
        "preview", order_question(cart) + extra + "Place this order? Reply yes or no.", cart=cart
    )


def choices(uid, entries, limits, n=1, prefix="Which one would you like?", kind="choices", swap=None):
    picks, seen = [], set()
    for r, d in entries:
        key = d["name"].split(" (")[0]
        if key in seen:
            continue
        seen.add(key)
        picks.append({**d, "restaurant_name": r["name"]})
        if len(picks) == 3:
            break
    store.dialog(uid, {"picks": [i["id"] for i in picks], "limits": limits, "qty": n, "swap": swap})
    return reply(kind, prefix, options=picks, quantity=n)


def sort_matches(results, t, omit=None):
    items = [(r, d) for r in results["restaurants"] for d in r["dishes"] if d["id"] != omit]
    period = next((s for s in ["breakfast", "lunch", "snack", "dinner"] if has(t, s)), meal())
    preferred = {
        "breakfast": ["South Indian", "Healthy"],
        "lunch": ["North Indian", "Healthy", "Biryani"],
        "dinner": ["North Indian", "Chinese", "Biryani", "South Indian"],
        "snack": ["Street Food", "Desserts"],
    }[period]

    def rank(pair):
        r, d = pair
        if re.search(r"\b(cheapest|cheap|budget|sasta)\b", t):
            return (d["price"], -d["rating"])
        if re.search(r"\b(quick|fastest|jaldi|asap)\b", t):
            return (d["eta_minutes"], -d["rating"])
        return (r["cuisine"] not in preferred, -d["rating"], -r["rating"], d["eta_minutes"], d["price"])

    return sorted(items, key=rank)


async def select(uid, call, cart, code, n, limits, replace=None):
    rid = DISH[code].restaurant_id
    menu = await call("get_menu", restaurant_id=rid)
    dish = next((d for d in menu["dishes"] if d["id"] == code), None)
    if not menu["deliverable"] or not dish:
        return reply("blocked", "This dish is unavailable for your profile. Try another dish.")
    if restriction(
        DISH[code], limits.get("diet", "nonveg"), limits.get("exclude_allergens", [])
    ) or dish["eta_minutes"] > limits.get("max_eta_minutes", 10000):
        return reply("blocked", "That choice no longer fits your request. Please search again.")
    new = await call(
        "add_to_cart",
        dish_id=code,
        quantity=n,
        restaurant_id=rid,
        expected_revision=cart["revision"],
        max_total=limits.get("max_price"),
        diet=limits.get("diet"),
        exclude_allergens=limits.get("exclude_allergens", []),
        max_eta_minutes=limits.get("max_eta_minutes"),
        replace_dish_id=replace,
    )
    return await review(uid, call, new, limits)


async def respond(uid, text, call, emit):
    t = clean(text)
    state = store.dialog(uid)
    limits = state.get("limits", {})
    # Retire the yes path on every new turn, but retain active meal constraints.
    store.dialog(uid, {"limits": limits})
    if t in YES:
        if "pending" not in state:
            return reply("clarify", "There’s no active checkout. Would you like to review your cart?")
        outcome = await call("place_order", confirmation_id=state["pending"])
        if outcome["status"] == "RECONFIRM_REQUIRED":
            state["pending"] = outcome["confirmation_id"]
            store.dialog(uid, state)
            return reply(
                "reconfirm",
                order_question(outcome["cart"])
                + "This exceeds ₹2,000. Confirm again with yes to place it?",
                cart=outcome["cart"],
            )
        return reply(
            "placed",
            f"Order {outcome['order_id']} placed. I’ll show updates here.",
            order_id=outcome["order_id"],
            cart=outcome["cart"],
        )
    if t in NO or re.search(r"\b(do not|don.t|never|dont) (?:add|buy|place|order|cancel|submit)\b", t):
        return reply("declined", "I haven’t placed an order. Your cart is still available to edit.")
    if re.search(r"\b(track|status|where is|where.s my|cancel|usual|reorder|repeat|last order)\b", t):
        oid = re.search(r"\btg-[a-f0-9]{16}\b", t)
        order = await call("track_order", order_id=oid[0].upper() if oid else None)
        if has(t, "cancel"):
            if not re.match(r"^cancel (?:my |the |this |last )*(?:order|tg-)", t):
                return reply(
                    "clarify", "Do you want to cancel your last order? Say “cancel my order” to proceed."
                )
            result = await call("cancel_order", order_id=order["order_id"])
            return reply(
                "cancelled", f"Order {result['order_id']} cancelled.", order_id=result["order_id"]
            )
        if re.search(r"\b(usual|reorder|repeat)\b", t):
            old = order["cart"]
            if order["status"] == "CANCELLED":
                return reply("clarify", "Your latest order was cancelled. What would you like instead?")
            cart = await call("view_cart")
            if cart["items"]:
                return reply(
                    "clarify", "You have items in your cart. Would you like to review them first?"
                )
            if len(old["items"]) > 1:
                return choices(
                    uid,
                    [(dict(name=old["restaurant_name"]), d) for d in old["items"]],
                    {},
                    prefix="Here’s what you had last time. Which dish should we start with?",
                )
            item = old["items"][0]
            return await select(uid, call, cart, item["id"], item["quantity"], {})
        return reply(
            "tracking",
            f"{show(order['cart'])} • {order['status'].replace('_', ' ').title()}.",
            order_id=order["order_id"],
        )

    cart = await call("view_cart")
    lines = cart["items"]
    if not lines and not state.get("picks"):
        limits = {}
    if t in {
        "preview",
        "preview order",
        "review",
        "review cart",
        "checkout",
        "check out",
        "place order",
        "order now",
        "confirm",
        "view cart",
        "show cart",
    }:
        return await review(uid, call, cart, limits)
    if t in {"clear cart", "empty cart", "clear my cart", "start over"}:
        for item in lines:
            cart = await call(
                "add_to_cart", dish_id=item["id"], quantity=0, expected_revision=cart["revision"]
            )
        return reply("cart", "Your cart is clear.")
    pick = re.fullmatch(
        r"(?:(?:add|choose|order|the) )?(?:option )?(1|2|3|first|second|third)(?: one)?", t
    )
    if pick and state.get("picks"):
        idx = {"1": 0, "2": 1, "3": 2, "first": 0, "second": 1, "third": 2}[pick[1]]
        if idx < len(state["picks"]):
            return await select(
                uid, call, cart, state["picks"][idx], state["qty"], limits, state.get("swap")
            )
        return reply("clarify", "Which of the displayed options would you like?")

    n = quantity(t)
    if n > 50 or n < 1:
        return reply("clarify", "How many portions would you like, from 1 to 50?")
    edit = re.search(r"\b(make (?:it|that)|change (?:it )?to|set to|double it|remove|delete)\b", t)
    swap = re.search(r"\b(swap|replace|instead|less spicy|milder)\b", t)
    old = None
    if edit or swap:
        which = re.split(r"\b(?:for|with|instead of)\b", t)[0]
        target = parse(which).get("query", "").lower()
        matches = [
            x for x in lines if not target or target in x["name"].lower() or target == x["id"].lower()
        ]
        if not lines and state.get("picks") and edit:
            return reply("clarify", "Which dish should I change the quantity for?")
        if len(matches) != 1:
            return reply("clarify", "Which dish would you like me to change?")
        old = matches[0]
        if edit and not swap:
            if edit[1] in {"remove", "delete"}:
                n = 0
            elif edit[1] == "double it":
                n = old["quantity"] * 2
            elif not re.search(r"\b" + NUM + r"\b", t):
                return reply("clarify", "How many portions would you like?")
            new = await call(
                "add_to_cart",
                dish_id=old["id"],
                mode="set",
                quantity=n,
                expected_revision=cart["revision"],
                max_total=limits.get("max_price"),
            )
            return await review(uid, call, new, limits)
        n = old["quantity"]
        t = re.split(r"\b(?:for|with)\b", t, maxsplit=1)[-1]
    f = parse(t)
    if re.search(r"\b(vegan|kosher|halal|sesame|mustard|oats|celery|lupin|sulphites)\b", t):
        return reply(
            "blocked", "The catalogue doesn’t verify that restriction, so I can’t safely select a dish."
        )
    if old:
        f = {**limits, **f}
        if re.search(r"\b(less spicy|milder)\b", t):
            f["max_spice"] = old["spice_level"] - 1
            if f["max_spice"] < 0:
                return reply(
                    "clarify",
                    "This dish is already at spice level zero. Would you like something different?",
                )
            f.pop("min_spice", None)
    if lines and not old:
        if limits.get("max_price") is not None:
            f["max_price"] = min(f.get("max_price", limits["max_price"]), limits["max_price"])
    if lines:
        f["exclude_allergens"] = sorted(
            set(f.get("exclude_allergens", []) + limits.get("exclude_allergens", []))
        )
        narrower = ("jain", "veg", "eggetarian", "nonveg")
        if "diet" in limits:
            f["diet"] = min([limits["diet"], f.get("diet", "nonveg")], key=narrower.index)
        if "max_eta_minutes" in limits:
            f["max_eta_minutes"] = min(f.get("max_eta_minutes", 10000), limits["max_eta_minutes"])
        if not old or len(lines) > 1:
            if f.get("restaurant_id", cart["restaurant_id"]) != cart["restaurant_id"]:
                return reply(
                    "clarify",
                    "This cart belongs to another restaurant. Would you like to review it first?",
                )
            f["restaurant_id"] = cart["restaurant_id"]
        for line in lines:
            if line == old:
                continue
            if restriction(DISH[line["id"]], f.get("diet", "nonveg"), f["exclude_allergens"]):
                return reply(
                    "blocked",
                    "An existing item conflicts with this request. Remove it before continuing.",
                )
    model_search = False
    if not (set(f) - {"exclude_allergens"}) and not f["exclude_allergens"] and not old:
        if not re.search(
            r"\b(lunch|dinner|breakfast|snack|recommend|surprise|fastest|cheapest|meal|suggest)\b", t
        ):
            suggestion = await interpret(t, emit)
            if not suggestion:
                return reply(
                    "clarify", "What are you in the mood for – something spicy, mild, or sweet?"
                )
            f.update(suggestion)
            model_search = True
    rid = f.get("restaurant_id")
    if rid and rid not in REST:
        return reply(
            "clarify", f"I can’t find {rid} in {cart['city']}. Could you check the restaurant name?"
        )
    if rid and not REST[rid].is_open:
        return reply("blocked", "That restaurant is closed. Would you like to try another one?")
    limits = {
        k: v for k, v in f.items() if k in {"diet", "exclude_allergens", "max_price", "max_eta_minutes"}
    }
    remaining = (
        min(cart["budget"], f.get("max_price", cart["budget"]))
        - cart["total"]
        + (old["subtotal"] if old else 0)
    )
    args = {**f, "limit": 20, "max_price": max(0, remaining // n)}
    if "query" in args and re.search(
        r"\b(?:no|avoid|without|bina)\s+" + re.escape(args["query"]) + r"\b", t
    ):
        return reply("clarify", "Which dish would you like instead?")
    results = await call("search_restaurants", **args)
    entries = sort_matches(results, t, old["id"] if old else None)
    if not entries:
        # Preserve portion count and caps while offering, never silently adding, a related dish.
        query = f.get("query", "").lower()
        main = next(
            (
                x
                for x in ("chicken", "paneer", "mutton", "prawn", "egg", "veg")
                if query.startswith(x + " ")
            ),
            None,
        )
        if main and main != "veg":
            related = await call("search_restaurants", **{**args, "query": main})
            alternatives = sort_matches(related, t, old["id"] if old else None)
            if alternatives:
                return choices(
                    uid,
                    alternatives,
                    limits,
                    n,
                    prefix=f"I couldn’t find {query} within your limits in {cart['city']}. Would you like one of these instead?",
                    kind="alternative",
                    swap=old["id"] if old else None,
                )
        if n > 1:
            check = await call("search_restaurants", **{**args, "max_price": cart["budget"]})
            available = sort_matches(check, t)
            if available:
                total = min(d["price"] * n for r, d in available)
                extra = (
                    " This would also require a second confirmation above ₹2,000."
                    if total > 2000
                    else ""
                )
                return reply(
                    "budget",
                    f"{n} portions start at ₹{total}, above your remaining ₹{remaining}.{extra} Would you like fewer portions?",
                )
            if n >= 5:
                return reply(
                    "budget",
                    f"I couldn’t find that group order in {cart['city']} within ₹{remaining}. "
                    "Any total above ₹2,000 needs two confirmations. Would you like a different dish or quantity?",
                )
        with store.connection() as db:
            p = store.profile(db, uid)
        allergens = set(p.allergens + f["exclude_allergens"])
        reason = "I couldn’t find an eligible match in " + cart["city"] + " within your limits."
        if allergens:
            reason = (
                "I couldn’t verify a match in "
                + cart["city"]
                + " that avoids "
                + ", ".join(sorted(allergens))
                + " within your limits."
            )
        return reply("unavailable", reason + " Would you like to try a different dish?")
    if model_search or re.search(
        r"\b(show|list|browse|options|suggest|recommendations|find|what|menu|choices|do you have|can i see)\b",
        t,
    ):
        return choices(uid, entries, limits, n, swap=old["id"] if old else None)
    return await select(uid, call, cart, entries[0][1]["id"], n, limits, old["id"] if old else None)
