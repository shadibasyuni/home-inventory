"""Builds outfits by rule, so the app is useful with no AI at all. AI tools start from the same ideas."""
from datetime import date
from itertools import product
import db

NEUTRAL = {"white", "navy", "grey", "black", "stone", "cream", "beige", "charcoal", "denim", "brown"}
FAMILIES = [("navy", ["navy"]), ("denim", ["indigo", "denim"]), ("charcoal", ["charcoal"]), ("grey", ["grey", "gray", "silver"]),
            ("black", ["black"]), ("white", ["white", "ivory"]), ("stone", ["stone", "beige", "camel", "tan", "cream"]),
            ("brown", ["brown"]), ("green", ["olive", "green", "khaki", "sage"]), ("red", ["burgundy", "red", "maroon", "wine"]),
            ("pink", ["pink", "blush", "rose"]), ("blue", ["blue", "teal"]), ("purple", ["purple", "lilac", "plum"]),
            ("orange", ["orange", "rust", "coral"]), ("yellow", ["yellow", "mustard", "gold"])]
TARGET = {"work": 3, "date": 4, "weekend": 2, "event": 5, "holiday": 2, "sport": 1}
TOPS = {"Shirt", "Polo", "T-shirt", "Top", "Knitwear"}


def family(colour):
    c = (colour or "").lower()
    return next((f for f, words in FAMILIES if any(w in c for w in words)), None)


def _base(it, occasion, temp, today, avoid_days):
    tags = it["occasions"].split(",") if it["occasions"] else []
    s = 3 if occasion in tags else (0 if not tags else -4)
    s -= abs(it["formality"] - TARGET[occasion]) * 0.8
    if it["last_worn"]:
        ago = (today - date.fromisoformat(it["last_worn"])).days
        heavy = it["category"] in TOPS | {"Dress"}
        if ago < avoid_days:
            s -= 6 if heavy else 1
        s += min(ago, 60) / 60
    else:
        s += 1.2
    if temp is not None and it["category"] in TOPS | {"Dress"}:
        want = 1 if temp >= 18 else 2 if temp >= 10 else 3
        s -= abs(it["warmth"] - want) * 0.4
    return s


def _colours(parts, match):
    fams = [family(p["colour"]) for p in parts if p["category"] not in ("Shoes", "Accessory")]
    accents = {f for f in fams if f and f not in NEUTRAL}
    s = -1.2 * max(0, len(accents) - 1)
    tops = [p for p in parts if p["category"] in TOPS]
    bottoms = [p for p in parts if p["category"] in ("Trousers", "Skirt", "Shorts")]
    if tops and bottoms and family(tops[0]["colour"]) == family(bottoms[0]["colour"]):
        s -= 1.5
    layers = [p for p in parts if p["category"] == "Jacket"]
    if layers and bottoms and family(layers[0]["colour"]) == family(bottoms[0]["colour"]):
        s -= 1.5
    if layers and tops and family(layers[0]["colour"]) == family(tops[0]["colour"]):
        s -= 1
    theirs = {f for f in match if f and f not in NEUTRAL}
    if theirs and accents:
        s += 0.8 if accents & theirs else -1.5
    return s


def suggest(person_id, occasion="weekend", temp=None, avoid_days=7, match_item_ids=(), must_include=(), count=3, today=None):
    if occasion not in TARGET:
        raise db.Invalid("occasion must be one of: " + ", ".join(TARGET))
    today = today or date.today()
    who = db.person(person_id)
    own = [i for i in db.items(person_id) if i["status"] == "clean"]
    match = [family(db.item(i)["colour"]) for i in match_item_ids]
    must = set(int(i) for i in must_include)
    if missing := must - {i["id"] for i in own}:
        names = ", ".join(db.item(i)["name"] for i in missing)
        raise db.Invalid(f"Not clean and available for {who['name']}: {names}")
    clinical = occasion == "work" and who["clinical"]
    for i in own:
        i["_s"] = _base(i, occasion, temp, today, avoid_days) + (100 if i["id"] in must else 0)

    def best(cats, n):
        return sorted((i for i in own if i["category"] in cats), key=lambda i: -i["_s"])[:n]

    if occasion == "sport":
        kit = [i for i in own if i["category"] == "Sport"]
        if not kit:
            return {"outfits": [], "message": "There is no clean sports kit in this wardrobe yet."}
        return {"outfits": [{"items": [_brief(i) for i in kit[:12]], "why": ["All the clean sports kit. Take what today's session needs."]}],
                "message": ""}

    tops = best({"Shirt", "Polo", "T-shirt", "Top"} | (set() if clinical else {"Knitwear"}), 12)
    shorts_ok = occasion in ("weekend", "holiday") and (temp is None and occasion == "holiday" or temp is not None and temp >= 18)
    bottoms = best({"Trousers", "Skirt"} | ({"Shorts"} if shorts_ok else set()), 10)
    shoes = best({"Shoes"}, 8)
    bases = [(t, b) for t, b in product(tops, bottoms)] + [(d,) for d in best({"Dress"}, 8)]
    if occasion in ("event", "date"):
        bases += [(t, s) for t, s in product([t for t in tops if t["category"] in ("Shirt", "Top")], best({"Suit"}, 4))]
    layers = [None]
    if not clinical and (temp is None or temp < 19):
        layers += best({"Jacket", "Knitwear"}, 7)
    if not bases or not shoes:
        need = [n for n, have in (("tops and bottoms (or a dress)", bases), ("shoes", shoes)) if not have]
        return {"outfits": [], "message": "Not enough clean clothes yet. Still needed: " + " and ".join(need) + "."}

    recent = [{i["id"] for i in w["items"]} for w in db.history(person_id, 40)
              if (today - date.fromisoformat(w["worn_on"])).days <= 21]
    found = []
    for base, shoe, layer in product(bases, shoes, layers):
        if layer and (layer in base or any(p["category"] == "Suit" for p in base)
                      or (layer["category"] == "Knitwear" and base[0]["category"] not in ("Shirt", "T-shirt"))):
            continue
        parts = [*base, *([layer] if layer else []), shoe]
        score = sum(p["_s"] for p in parts) / len(parts) * 3 + _colours(parts, match)
        if occasion == "event" and any(p["category"] == "Suit" for p in parts):
            score += 3
        if temp is not None and temp < 12 and not clinical and not layer and base[0]["category"] != "Knitwear":
            score -= 2
        if occasion in ("date", "event") and layer and layer["category"] == "Jacket":
            score += 1
        ids = {p["id"] for p in parts}
        if any(len(ids & r) >= min(3, len(ids)) for r in recent):
            score -= 4
        if must <= ids:
            found.append((score, parts))
    found.sort(key=lambda x: -x[0])
    if must and not found:
        return {"outfits": [], "message": "I couldn't build a sensible outfit around that choice for this occasion."}
    out, seen = [], set()
    for diverse in (True, False):
        for score, parts in found:
            key = frozenset(p["id"] for p in parts)
            if len(out) >= count:
                break
            if key in seen or (diverse and not must and any(parts[0]["id"] == o["items"][0]["id"] for o in out)):
                continue
            seen.add(key)
            out.append(_describe(parts, own, occasion, temp, clinical, today, avoid_days))
    return {"outfits": out, "message": ""}


def _brief(i):
    return {k: i[k] for k in ("id", "name", "category", "colour", "photo", "last_worn")}


def _describe(parts, own, occasion, temp, clinical, today, avoid_days):
    why, parts = [], list(parts)
    if temp is not None and temp < 12:
        coats = sorted((i for i in own if i["category"] == "Coat"), key=lambda i: -i["_s"])
        if coats:
            parts.append(coats[0])
    leather = next((p for p in parts if p["category"] == "Shoes" and family(p["colour"]) == "brown"), None)
    belt = next((i for i in own if i["category"] == "Accessory" and "belt" in i["name"].lower()), None)
    if leather and belt and any(p["category"] == "Trousers" for p in parts):
        parts.append(belt)
    if clinical:
        why.append("Bare below the elbows: short sleeves, or rolled above the elbow. No watch.")
    for p in parts:
        tags = p["occasions"].split(",") if p["occasions"] else []
        if tags and occasion not in tags and p["category"] not in ("Coat", "Accessory"):
            why.append(f"{p['name']} isn't tagged for {occasion}, but it's the best available.")
        if p["last_worn"] and p["category"] in TOPS | {"Dress"} and (today - date.fromisoformat(p["last_worn"])).days < avoid_days:
            why.append(f"{p['name']} was worn recently.")
    return {"items": [_brief(p) for p in parts], "why": why}
