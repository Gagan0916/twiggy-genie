"""Small, inspectable intent parser. Optional model can propose a search, never a write."""

import asyncio
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .catalog import ALIASES, ALLERGENS, DISH, REST, normalize

NAMES = sorted(
    {d.name.lower().split(" (")[0] for d in DISH.values()}
    | {
        "chicken biryani",
        "paneer",
        "biryani",
        "dosa",
        "idli",
        "noodles",
        "khichdi",
        "chicken",
        "prawn",
        "salad",
        "fried rice",
        "thali",
        "chaat",
        "egg",
        "rice",
        "puri",
        "pizza",
        "burger",
        "pasta",
        "sushi",
        "momos",
        "fish",
        "sandwich",
        "soup",
        "coffee",
        "tea",
    },
    key=lambda s: (-len(s), s),
)
CUISINES = {r.cuisine.lower(): r.cuisine for r in REST.values()}
CUISINES.update(
    {
        "dessert": "Desserts",
        "sweet": "Desserts",
        "sweets": "Desserts",
        "meetha": "Desserts",
        "mithai": "Desserts",
        "south indian": "South Indian",
        "north indian": "North Indian",
    }
)
NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "do": 2,
    "ek": 1,
    "teen": 3,
    "chaar": 4,
}
NUM = r"(?:\d+|" + "|".join(NUMBERS) + r")"


def number(s):
    return int(s) if s.isdigit() else NUMBERS.get(s, 1)


def has(text, word):
    return bool(re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text))


def clean(text):
    t = re.sub(r"(?<=\d),(?=\d)", "", text.lower().strip())
    t = re.sub(r"\bnon[ -]?veg(?:etarian)?\b", "nonveg", t)
    t = re.sub(r"\b(biryanis?|biriyanis?|biryanies)\b", "biryani", t)
    t = re.sub(r"\b(dosa|idli|burger|pizza|paratha)s\b", r"\1", t)
    return re.sub(
        r"\s+",
        " ",
        t.replace("tree nuts", "tree_nuts")
        .replace("tree nut", "tree_nut")
        .replace("tree-nuts", "tree_nuts")
        .replace("tree-nut", "tree_nut"),
    ).strip(" .!?")


def quantity(t):
    # "do" can be either English auxiliary or Hindi for two.
    t = re.sub(r"^do (you|we|i|not) ", r"\1 ", t)
    match = re.search(
        r"\b(?:for|make (?:it|that)|change (?:it )?to|quantity|qty|set to)\s*("
        + NUM
        + r")\b(?!\s*(?:rupees?|rs\b|minutes?|mins?|rupaye|se kam|ke andar|tak))",
        t,
    )
    if not match:
        match = re.search(
            r"(?:^|\b(?:order|add|get|bring|want|mujhe) )(?:me )?("
            + NUM
            + r")\s+(?!min|rupee|rs\b|se kam|ke andar|baje|tak|people at)(?:x\s*)?[a-z]",
            t,
        )
    if not match:
        match = re.search(r"\bx\s*(\d+)\b", t)
    return number(match[1]) if match else 1


def exclusions(t):
    allergens = set()
    for word in ALLERGENS | set(ALIASES) | {"nuts", "nut"}:
        w = r"\b" + word + r"\b"
        if re.search(
            r"\b(no|avoid|bina|without|exclude|allergic to|allergy to|free of|can.t have)\b[^.,]{0,28}?"
            + w,
            t,
        ) or re.search(w + r"[ -]*(free|allergy|nahi)", t):
            allergens.add(word)
    allergens.update(n for n in listed(t) if n in ALLERGENS)
    return normalize(allergens)


def listed(t):
    first = r"\b(?:no|avoid|bina|without|exclude|allergic to|allergy to|free of|can.t have)\s+"
    for match in re.finditer(first + r"([a-z_]+(?:\s*(?:,|\band\b|\bor\b)\s*[a-z_]+)*)", t):
        for i, name in enumerate(re.split(r"\s*(?:,|\band\b|\bor\b)\s*", match[1])):
            if i and name in {
                "i",
                "please",
                "i'm",
                "no",
                "under",
                "within",
                "with",
                "make",
                "deliver",
                "order",
                "without",
                "but",
                "avoid",
                "max",
                "in",
                "budget",
            }:
                break
            yield from normalize([name])


def unsupported(t):
    """Reject known catalogue gaps and unknown names in simple exclusion lists."""
    if re.search(r"\b(vegan|kosher|halal|sesame|mustard|oats|celery|lupin|sulphites)\b", t):
        return True
    return bool(set(listed(t)) - ALLERGENS - {"more", "meat", "nonveg", "spice", "spicy"})


def parse(t):
    f = {"exclude_allergens": exclusions(t)}
    price = re.search(
        r"(?:under|below|less than|within|up to|no more than|budget(?: of| is)?|max(?:imum)?|at most|₹|rs\.?)\s*(?:₹|rs\.?\s*)?(\d+)(?!\d|\s*min)",
        t,
    )
    if not price:
        price = re.search(r"(\d+)\s*(?:rupees|rs\b|rupaye|ke (?:andar|neeche)|se kam|tak)", t)
    eta = re.search(r"(\d+)\s*(?:mins?|minutes?)\b", t)
    rating = re.search(
        r"(?:rated? |rating (?:above |over |of )?|at least )([0-5](?:\.\d+)?)\b|([0-5](?:\.\d+)?)\+?\s*stars?",
        t,
    )
    if price:
        f["max_price"] = int(price[1])
    if eta:
        f["max_eta_minutes"] = int(eta[1])
    elif re.search(r"\b(quick|fast|jaldi|asap)\b", t):
        f["max_eta_minutes"] = 30
    if rating:
        f["min_rating"] = float(rating[1] or rating[2])
    if re.search(
        r"\b(no spice|no spicy|not spicy|non.spicy|less spicy|mild|kam (?:teekha|spicy|mirch)|light|halka)\b",
        t,
    ):
        f["max_spice"] = 2
    elif re.search(r"\b(spicy|hot|teekha|tikha|teekhi|chatpata|mirchi)\b", t):
        f["min_spice"] = 4
    if has(t, "jain"):
        f["diet"] = "jain"
    elif re.search(r"\b(vegetarian|veg|shakahari|no meat|no nonveg)\b", t):
        f["diet"] = "veg"
    elif has(t, "eggetarian"):
        f["diet"] = "eggetarian"
    elif has(t, "nonveg"):
        f["veg"] = False

    named = re.search(r"\bfrom\s+([a-z][a-z' -]*?\s+\d+)\b", t)
    for r in REST.values():
        if has(t, r.name.lower()) or has(t, r.id.lower()):
            f["restaurant_id"] = r.id
            t = t.replace(r.name.lower(), "")
            break
    else:
        if named:
            f["restaurant_id"] = named[1].title()
    match = re.search(r"\bd\d{4}\b", t)
    if match:
        f["query"] = match[0].upper()
    else:
        # Remove negative egg constraints before identifying the dish.
        target = re.sub(r"\b(no|avoid|without|bina|allergic to) eggs?\b|\begg[ -]free\b", "", t)
        name = next((s for s in NAMES if has(target, s)), None)
        if name:
            f["query"] = name
    for term, cuisine in CUISINES.items():
        if has(t, term) and (term != "biryani" or "query" not in f):
            f["cuisine"] = cuisine
            break
    return f


def meal():
    hour = datetime.now(timezone(timedelta(hours=5, minutes=30))).hour
    return (
        "breakfast"
        if 5 <= hour < 11
        else "lunch"
        if 11 <= hour < 16
        else "snack"
        if 16 <= hour < 19
        else "dinner"
    )


class Suggestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    query: str = Field(max_length=45)
    cuisine: Literal[
        "",
        "North Indian",
        "South Indian",
        "Chinese",
        "Biryani",
        "Street Food",
        "Desserts",
        "Healthy",
        "Seafood",
    ]


async def interpret(text, emit):
    """Optional OpenAI-compatible function call. Only propose a non-binding menu search."""
    key, model = os.getenv("GENIE_API_KEY"), os.getenv("GENIE_MODEL")
    if not key or not model:
        return {}
    endpoint = os.getenv("GENIE_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    tool = {
        "type": "function",
        "function": {
            "name": "search_restaurants",
            "description": "Translate the request to one English dish name or cuisine. Empty strings if vague.",
            "parameters": Suggestion.model_json_schema(),
        },
    }
    payload = {
        "model": model,
        "tools": [tool],
        "tool_choice": {"type": "function", "function": {"name": "search_restaurants"}},
        "messages": [
            {
                "role": "system",
                "content": "Extract a food query only. No orders or user actions.",
            },
            {"role": "user", "content": text},
        ],
    }
    try:
        url = urlsplit(endpoint)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
        ):
            raise ValueError("Set an HTTPS model root without credentials, query or fragment.")
        async with (
            asyncio.timeout(10),
            httpx.AsyncClient(trust_env=False, timeout=8, follow_redirects=False) as client,
            client.stream(
                "POST",
                endpoint + "/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json=payload,
            ) as result,
        ):
            result.raise_for_status()
            body = bytearray()
            async for block in result.aiter_bytes():
                if len(body) + len(block) > 65536:
                    raise ValueError("Oversized model reply")
                body.extend(block)
        data = json.loads(body)
        calls = data["choices"][0]["message"]["tool_calls"]
        if not isinstance(calls, list) or len(calls) != 1 or calls[0]["type"] != "function":
            raise ValueError("Expected one search")
        fn = calls[0]["function"]
        if fn["name"] != "search_restaurants":
            raise ValueError("Unsupported suggestion")
        proposed = Suggestion.model_validate_json(fn["arguments"])
        await emit("model", {"model": model})
        return {k: v for k, v in proposed.model_dump().items() if v}
    except (
        httpx.HTTPError,
        httpx.InvalidURL,
        TimeoutError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        RecursionError,
    ):
        await emit("model", {"model": model, "unavailable": True})
        return {}
