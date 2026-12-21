"""Load the challenge seed locally. Descriptions are outside the trust boundary."""

import json
import math
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DATA = Path(__file__).resolve().parents[1] / "data"
CENTERS = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.076, 72.8777),
    "Delhi": (28.6139, 77.209),
    "Hyderabad": (17.385, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
DIETS = {
    "veg": {"veg"},
    "jain": {"veg"},
    "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
}
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
ALIASES = {
    "milk": "dairy",
    "lactose": "dairy",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nuts": "tree_nut",
    "eggs": "egg",
    "shell_fish": "shellfish",
    "soya": "soy",
    "wheat": "gluten",
    "cashew": "tree_nut",
    "almond": "tree_nut",
    "cashews": "tree_nut",
    "almonds": "tree_nut",
}
ALLERGENS = {"dairy", "gluten", "soy", "egg", "peanut", "tree_nut", "shellfish"}


def normalize(values):
    result = set()
    for word in values:
        key = word.strip().lower().replace("-", "_").replace(" ", "_")
        if key in {"nuts", "nut"}:
            result.update(["peanut", "tree_nut"])
        elif key:
            result.add(ALIASES.get(key, key))
    return sorted(result)


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=24)
    city: str = "Bengaluru"
    budget: int = Field(default=500, ge=1, le=100000)
    address: str = Field(default="City centre", min_length=1, max_length=200)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("city")
    @classmethod
    def city_name(cls, s):
        s = {"bangalore": "Bengaluru", "new delhi": "Delhi"}.get(s.lower(), s.title())
        if s not in CENTERS:
            raise ValueError("Choose one of the six delivery cities.")
        return s

    @field_validator("allergens")
    @classmethod
    def normal(cls, values):
        if any(len(v) > 40 for v in values):
            raise ValueError("Allergen name is too long.")
        return normalize(values)

    @model_validator(mode="after")
    def coords(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Provide both coordinates or neither.")
        return self


class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int


class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float


def load(name, schema):
    entries = json.loads((DATA / f"{name}.json").read_text(encoding="utf8"))
    return {row["id"]: schema.model_validate(row) for row in entries}


REST = load("restaurants", Restaurant)
DISH = load("dishes", Dish)
MENUS = {r: [] for r in REST}
for item in DISH.values():
    MENUS[item.restaurant_id].append(item)
if len(REST) != 120 or len(DISH) != 3000 or any(len(menu) != 25 for menu in MENUS.values()):
    raise RuntimeError("Expected the complete v1 dataset")


def travel(p: Profile, r: Restaurant):
    lat, lng = CENTERS[p.city] if p.lat is None else (p.lat, p.lng)
    a, b, delta = map(math.radians, [lat, r.lat, r.lng - lng])
    h = math.sin((a - b) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(delta / 2) ** 2
    km = 12742 * math.asin(math.sqrt(min(h, 1)))
    return round(km, 2), math.ceil(km * 60 / 25)


def restriction(d: Dish, diet: Diet, allergens: list[str]):
    if d.veg_type not in DIETS[diet] or (diet == "jain" and not d.jain_friendly):
        return "DIET: That dish conflicts with your diet."
    if set(allergens) - ALLERGENS:
        return "UNVERIFIED_ALLERGEN: The menu cannot verify all your exclusions."
    if set(allergens).intersection(d.allergens) or ("egg" in allergens and d.veg_type == "egg"):
        return "ALLERGEN: That dish contains an excluded allergen."
    return None
