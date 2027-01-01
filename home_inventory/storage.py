"""Stored belongings: places (rooms, shelves, boxes) inside one another, and the things in them."""
import io
import segno
from PIL import Image, ImageDraw, ImageFont
import db
from db import Invalid

KINDS = ["area", "box"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS places(id INTEGER PRIMARY KEY, parent_id INTEGER REFERENCES places(id), name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'box', notes TEXT DEFAULT '', photo TEXT);
CREATE TABLE IF NOT EXISTS things(id INTEGER PRIMARY KEY, place_id INTEGER NOT NULL REFERENCES places(id), name TEXT NOT NULL,
  quantity INTEGER NOT NULL DEFAULT 1, notes TEXT DEFAULT '', photo TEXT, updated_on TEXT DEFAULT (date('now','localtime')));
"""


def init():
    with db.connect() as c:
        c.executescript(SCHEMA)


def code(place_id):
    return f"H{place_id:03d}"


def _text(v, what, limit=120, needed=True):
    v = str(v or "").strip()[:limit]
    if needed and not v:
        raise Invalid(f"{what} is needed")
    return v


def _whole(v, what, low, high=10**9):
    try:
        v = int(v)
    except (TypeError, ValueError):
        raise Invalid(f"{what} must be a whole number")
    if not low <= v <= high:
        raise Invalid(f"{what} must be between {low} and {high}")
    return v


def places():
    """Every place with its full path and what it holds, in reading order."""
    with db.connect() as c:
        rows = {r["id"]: dict(r) for r in c.execute(
            "SELECT p.*, (SELECT COUNT(*) FROM things t WHERE t.place_id=p.id) things, "
            "(SELECT COUNT(*) FROM places k WHERE k.parent_id=p.id) inside FROM places p")}
    for p in rows.values():
        trail, at = [], p
        while at:
            trail.append(at["name"])
            at = rows.get(at["parent_id"])
        p["path"], p["code"] = " > ".join(reversed(trail)), code(p["id"])
    return sorted(rows.values(), key=lambda p: p["path"].lower())


def place(place_id):
    p = next((p for p in places() if p["id"] == place_id), None)
    if not p:
        raise Invalid(f"There is no place {place_id}")
    return p


def find_place(text):
    """Find a place by code, number, full path or unique name. Used by the AI tools."""
    t, every = str(text).strip().lower(), places()
    for match in (lambda p: t in (p["code"].lower(), str(p["id"])), lambda p: p["path"].lower() == t, lambda p: p["name"].lower() == t):
        hits = [p for p in every if match(p)]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise Invalid("More than one place fits. Use a code: " + ", ".join(f"{p['code']} ({p['path']})" for p in hits[:10]))
    raise Invalid(f"No place called {text}. Use list_places to see them.")


def contents(place_id):
    p = place(place_id)
    with db.connect() as c:
        things = [dict(r) for r in c.execute("SELECT * FROM things WHERE place_id=? ORDER BY name COLLATE NOCASE", (place_id,))]
    return {"place": p, "places": [k for k in places() if k["parent_id"] == place_id], "things": things}


def save_place(data, place_id=None):
    f = {}
    if place_id:
        place(place_id)
    if "name" in data or not place_id:
        f["name"] = _text(data.get("name"), "A name")
    if "kind" in data or not place_id:
        f["kind"] = data.get("kind") or "box"
        if f["kind"] not in KINDS:
            raise Invalid("kind must be area or box")
    if "notes" in data:
        f["notes"] = _text(data["notes"], "Notes", 1000, False)
    if "parent_id" in data:
        up = f["parent_id"] = _whole(data["parent_id"], "Place", 1) if data["parent_id"] else None
        every = {p["id"]: p for p in places()}
        if up and up not in every:
            raise Invalid("That place no longer exists")
        while up and place_id:
            if up == place_id:
                raise Invalid("A place can't go inside itself")
            up = every[up]["parent_id"]
    with db.connect() as c:
        if place_id:
            if f:
                c.execute(f"UPDATE places SET {','.join(k + '=?' for k in f)} WHERE id=?", [*f.values(), place_id])
        else:
            place_id = c.execute(f"INSERT INTO places({','.join(f)}) VALUES({','.join('?' * len(f))})", list(f.values())).lastrowid
    return place(place_id)


def delete_place(place_id):
    p = place(place_id)
    if p["things"] or p["inside"]:
        raise Invalid("Empty this place first. Move or delete what's in it.")
    with db.connect() as c:
        c.execute("DELETE FROM places WHERE id=?", (place_id,))
    _drop(p["photo"])


def thing(thing_id):
    with db.connect() as c:
        r = c.execute("SELECT * FROM things WHERE id=?", (thing_id,)).fetchone()
    if not r:
        raise Invalid(f"There is no thing {thing_id}")
    return dict(r)


def add_things(place_id, names):
    """Add several things at once. 'Tent pegs x12' sets the quantity."""
    place(place_id)
    if not isinstance(names, list):
        raise Invalid("Give a list of names")
    rows = []
    for n in names:
        n, qty = _text(n, "A name", needed=False), 1
        head, _, tail = n.rpartition(" x")
        if head and tail.isascii() and tail.isdigit() and 1 <= int(tail) <= 9999:
            n, qty = head.strip(), int(tail)
        if n:
            rows.append((place_id, n, qty))
    if not rows:
        raise Invalid("Type at least one thing")
    if len(rows) > 200:
        raise Invalid("Add up to 200 things at a time")
    with db.connect() as c:
        return [c.execute("INSERT INTO things(place_id,name,quantity) VALUES(?,?,?)", r).lastrowid for r in rows]


def update_thing(thing_id, data):
    thing(thing_id)
    f = {}
    if "name" in data:
        f["name"] = _text(data["name"], "A name")
    if "notes" in data:
        f["notes"] = _text(data["notes"], "Notes", 1000, False)
    if "quantity" in data:
        f["quantity"] = _whole(data["quantity"], "Quantity", 1, 9999)
    if "place_id" in data:
        f["place_id"] = place(_whole(data["place_id"], "Place", 1))["id"]
    if f:
        with db.connect() as c:
            c.execute(f"UPDATE things SET {','.join(k + '=?' for k in f)}, updated_on=date('now','localtime') WHERE id=?",
                      [*f.values(), thing_id])
    return thing(thing_id)


def delete_thing(thing_id):
    t = thing(thing_id)
    with db.connect() as c:
        c.execute("DELETE FROM things WHERE id=?", (thing_id,))
    _drop(t["photo"])


def set_photo(table, row_id, filename):
    old = (place if table == "places" else thing)(row_id)["photo"]
    with db.connect() as c:
        c.execute(f"UPDATE {'places' if table == 'places' else 'things'} SET photo=? WHERE id=?", (filename, row_id))
    _drop(old)


def _drop(photo):
    if photo:
        (db.PHOTOS / photo).unlink(missing_ok=True)


def _singular(w):
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def find(text):
    """Search stored things, places and clothes together."""
    words = [_singular(w) for w in str(text or "").lower().split()]
    if not words:
        return {"things": [], "places": [], "clothes": []}
    every = {p["id"]: p for p in places()}
    hit = lambda *parts: all(w in " ".join(p or "" for p in parts).lower() for w in words)
    with db.connect() as c:
        things = [dict(r) for r in c.execute("SELECT * FROM things ORDER BY name COLLATE NOCASE")]
    people = {p["id"]: p["name"] for p in db.people()}
    return {
        "things": [{**t, "where": every[t["place_id"]]["path"], "code": code(t["place_id"])} for t in things
                   if hit(t["name"], t["notes"])][:60],
        "places": [p for p in every.values() if hit(p["name"], p["notes"], p["code"])][:30],
        "clothes": [{"id": i["id"], "name": i["name"], "owner": people[i["person_id"]], "status": i["status"], "photo": i["photo"], "colour": i["colour"]}
                    for i in db.items() if i["status"] not in ("to_buy", "retired") and hit(i["name"], i["category"], i["colour"], i["brand"])][:30]}


def labels_pdf(ids):
    """A4 pages of 8 labels, 99.1 x 67.7 mm (Avery L7165 size)."""
    every = {p["id"]: p for p in places()}
    chosen = [every[i] for i in dict.fromkeys(ids) if i in every]
    if not chosen:
        raise Invalid("Choose at least one box")
    if len(chosen) > 40:
        raise Invalid("Print up to 40 labels at a time")
    mm = lambda v: round(v * 200 / 25.4)
    pages = []
    for n, p in enumerate(chosen):
        if n % 8 == 0:
            pages.append(Image.new("L", (mm(210), mm(297)), 255))
        d = ImageDraw.Draw(pages[-1])
        x, y = mm(4.65 + (n % 2) * 101.6), mm(13.1 + (n % 8 // 2) * 67.7)
        b = io.BytesIO()
        segno.make("home-inventory:" + p["code"], error="m", micro=False).save(b, kind="png", scale=10, border=4)
        qr = Image.open(io.BytesIO(b.getvalue())).convert("L").resize((mm(42), mm(42)), Image.Resampling.NEAREST)
        pages[-1].paste(qr, (x + mm(3), y + mm(13)))
        left, width = x + mm(47), mm(49)
        d.text((left, y + mm(12)), p["code"], font=ImageFont.load_default(mm(12)), fill=0)
        top = _wrap(d, p["name"], left, y + mm(28), width, mm(6.5), 3)
        above = p["path"].rpartition(" > ")[0]
        if above:
            _wrap(d, above, left, top + mm(2), width, mm(4), 2)
    out = io.BytesIO()
    pages[0].save(out, "PDF", resolution=200, save_all=True, append_images=pages[1:])
    return out.getvalue()


def _wrap(d, text, x, y, width, size, lines):
    font, line, out = ImageFont.load_default(size), "", []
    for w in text.split():
        while d.textlength(w, font=font) > width:
            w = w[:-2] + "…" if len(w) > 2 else "…"
        if line and d.textlength(f"{line} {w}", font=font) > width:
            out.append(line); line = w
        else:
            line = f"{line} {w}".strip()
    out.append(line)
    for t in out[:lines]:
        d.text((x, y), t, font=font, fill=0)
        y += round(size * 1.25)
    return y
