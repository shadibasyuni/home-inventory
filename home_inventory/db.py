"""Database (one SQLite file, included in Home Assistant backups), plus people and clothes."""
import json, os, sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path

DATA = Path(os.environ.get("INVENTORY_DATA", "/data"))
PHOTOS = DATA / "photos"
CATEGORIES = ["Shirt", "Polo", "T-shirt", "Top", "Knitwear", "Trousers", "Skirt", "Shorts", "Dress",
              "Suit", "Jacket", "Coat", "Shoes", "Accessory", "Sport"]
STATUSES = ["to_buy", "clean", "laundry", "repair", "retired"]
OCCASIONS = ["work", "date", "weekend", "event", "holiday", "sport"]
WASH_EACH_WEAR = {"Shirt", "Polo", "T-shirt", "Top", "Dress", "Sport"}
FIELDS = {"person_id": int, "name": str, "category": str, "colour": str, "warmth": int, "formality": int,
          "occasions": str, "status": str, "stage": int, "guide_price": float, "paid": float, "brand": str,
          "size": str, "bought_on": str, "shop": str, "link": str, "notes": str}

SCHEMA = """
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, clinical INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES people(id), name TEXT NOT NULL,
  category TEXT NOT NULL, colour TEXT DEFAULT '', warmth INTEGER DEFAULT 2, formality INTEGER DEFAULT 3,
  occasions TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'clean', stage INTEGER, guide_price REAL, paid REAL,
  brand TEXT DEFAULT '', size TEXT DEFAULT '', bought_on TEXT, shop TEXT DEFAULT '', notes TEXT DEFAULT '', photo TEXT);
CREATE TABLE IF NOT EXISTS wears(id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES people(id),
  worn_on TEXT NOT NULL, occasion TEXT DEFAULT '', note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS wear_items(wear_id INTEGER NOT NULL REFERENCES wears(id) ON DELETE CASCADE,
  item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE, old_status TEXT, PRIMARY KEY(wear_id, item_id));
"""


def needs_wash(it):
    footwear = any(w in it["name"].lower() for w in ("shoe", "trainer", "boot"))
    return it["category"] in WASH_EACH_WEAR and not footwear


class Invalid(ValueError):
    """A problem worth showing to the person."""


@contextmanager
def connect():
    c = sqlite3.connect(DATA / "inventory.db", timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        with c:
            yield c
    finally:
        c.close()


def init(options):
    PHOTOS.mkdir(parents=True, exist_ok=True)
    with connect() as c:
        c.executescript(SCHEMA)
        have = {r["name"] for r in c.execute("PRAGMA table_info(items)")}
        for col, kind in (("link", "TEXT DEFAULT ''"), ("cutout", "TEXT")):
            if col not in have:
                c.execute(f"ALTER TABLE items ADD COLUMN {col} {kind}")
        for pid in (1, 2):
            c.execute("INSERT INTO people(id,name,clinical) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET "
                      "name=excluded.name, clinical=excluded.clinical",
                      (pid, options.get(f"person_{pid}") or f"Person {pid}", int(bool(options.get(f"person_{pid}_clinical")))))
        if not c.execute("PRAGMA user_version").fetchone()[0]:
            for it in json.loads((Path(__file__).parent / "seed.json").read_text()):
                _insert(c, clean_fields({**it, "person_id": 1, "status": "to_buy"}))
            c.execute("PRAGMA user_version=1")


def clean_fields(data):
    out = {}
    for k, v in data.items():
        if k not in FIELDS:
            raise Invalid(f"Unknown field: {k}")
        if v is None or v == "":
            out[k] = "" if FIELDS[k] is str and k != "bought_on" else None
            continue
        try:
            out[k] = FIELDS[k](v)
        except (TypeError, ValueError):
            raise Invalid(f"{k} has the wrong kind of value")
        if FIELDS[k] is str:
            out[k] = out[k].strip()[:1000]
    for k in ("name", "category", "status", "person_id"):
        if k in out and not out[k]:
            raise Invalid(f"{k} can't be empty")
    if "category" in out and out["category"] not in CATEGORIES:
        raise Invalid("category must be one of: " + ", ".join(CATEGORIES))
    if "status" in out and out["status"] not in STATUSES:
        raise Invalid("status must be one of: " + ", ".join(STATUSES))
    for k, lo, hi in (("warmth", 0, 4), ("formality", 1, 5)):
        if k in out:
            if out[k] is None:
                del out[k]
            elif not lo <= out[k] <= hi:
                raise Invalid(f"{k} must be {lo} to {hi}")
    if out.get("link") and not out["link"].lower().startswith(("https://", "http://")):
        raise Invalid("The shop link must start with https://")
    if out.get("occasions"):
        tags = [t.strip().lower() for t in out["occasions"].split(",") if t.strip()]
        if bad := [t for t in tags if t not in OCCASIONS]:
            raise Invalid(f"Unknown occasion {bad[0]}. Use: " + ", ".join(OCCASIONS))
        out["occasions"] = ",".join(dict.fromkeys(tags))
    if out.get("bought_on"):
        out["bought_on"] = check_date(out["bought_on"])
    return out


def check_date(s):
    try:
        return date.fromisoformat(s).isoformat()
    except (TypeError, ValueError):
        raise Invalid("Dates must look like 2027-01-31")


def _insert(c, f):
    cols = list(f)
    return c.execute(f"INSERT INTO items({','.join(cols)}) VALUES({','.join('?' * len(cols))})", list(f.values())).lastrowid


def people():
    with connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM people ORDER BY id")]


def person(name_or_id):
    ps = people()
    key = str(name_or_id).strip().lower()
    for p in ps:
        if key in (str(p["id"]), p["name"].lower()):
            return p
    raise Invalid("Unknown person. Choose from: " + ", ".join(p["name"] for p in ps))


def _shown(row):
    """photo is what to display; original is the photo as taken. They differ when the background has been removed."""
    d = dict(row)
    d["original"], d["photo"] = d["photo"], d["cutout"] or d["photo"]
    return d


ITEM_SQL = """SELECT i.*, MAX(w.worn_on) last_worn, COUNT(w.id) times_worn FROM items i
  LEFT JOIN wear_items wi ON wi.item_id=i.id LEFT JOIN wears w ON w.id=wi.wear_id"""


def items(person_id=None, status=None, text=None):
    q, a = [], []
    if person_id:
        q.append("i.person_id=?"); a.append(person_id)
    if status:
        q.append("i.status=?"); a.append(status)
    for word in (text or "").split():
        q.append("(i.name||' '||i.category||' '||i.colour||' '||i.brand||' '||i.notes) LIKE ?"); a.append(f"%{word}%")
    with connect() as c:
        return [_shown(r) for r in c.execute(
            ITEM_SQL + (" WHERE " + " AND ".join(q) if q else "") + " GROUP BY i.id ORDER BY i.category, i.name", a)]


def item(item_id):
    with connect() as c:
        r = c.execute(ITEM_SQL + " WHERE i.id=? GROUP BY i.id", (item_id,)).fetchone()
    if not r:
        raise Invalid(f"There is no item {item_id}")
    return _shown(r)


def add_item(data):
    f = clean_fields(data)
    for k in ("name", "category", "person_id"):
        if not f.get(k):
            raise Invalid(f"{k} is needed")
    person(f["person_id"])
    with connect() as c:
        new = _insert(c, f)
    return item(new)


def update_item(item_id, data):
    item(item_id)
    f = clean_fields(data)
    if "person_id" in f:
        person(f["person_id"])
    if f:
        with connect() as c:
            c.execute(f"UPDATE items SET {','.join(k + '=?' for k in f)} WHERE id=?", [*f.values(), item_id])
    return item(item_id)


def delete_item(item_id):
    it = item(item_id)
    with connect() as c:
        c.execute("DELETE FROM items WHERE id=?", (item_id,))
    _drop(it["original"], it["cutout"])


def set_photo(item_id, filename):
    """Saves a new original, which also clears any version made from the old one."""
    it = item(item_id)
    with connect() as c:
        c.execute("UPDATE items SET photo=?, cutout=NULL WHERE id=?", (filename, item_id))
    _drop(it["original"], it["cutout"])


def set_cutout(item_id, filename):
    it = item(item_id)
    with connect() as c:
        c.execute("UPDATE items SET cutout=? WHERE id=?", (filename, item_id))
    _drop(it["cutout"])


def _drop(*names):
    for n in names:
        if n:
            (PHOTOS / n).unlink(missing_ok=True)


def log_wear(person_id, item_ids, worn_on=None, occasion="", note=""):
    worn_on = check_date(worn_on) if worn_on else date.today().isoformat()
    if worn_on > date.today().isoformat():
        raise Invalid("That date is in the future")
    ids = list(dict.fromkeys(int(i) for i in item_ids))
    if not ids:
        raise Invalid("Choose at least one item")
    its = [item(i) for i in ids]
    for it in its:
        if it["person_id"] != person_id:
            raise Invalid(f"{it['name']} belongs to someone else")
        if it["status"] in ("to_buy", "retired"):
            raise Invalid(f"{it['name']} isn't in the wardrobe yet" if it["status"] == "to_buy" else f"{it['name']} is retired")
    with connect() as c:
        w = c.execute("INSERT INTO wears(person_id,worn_on,occasion,note) VALUES(?,?,?,?)",
                      (person_id, worn_on, occasion or "", (note or "")[:500])).lastrowid
        for it in its:
            c.execute("INSERT INTO wear_items VALUES(?,?,?)", (w, it["id"], it["status"]))
            if needs_wash(it) and it["status"] == "clean":
                c.execute("UPDATE items SET status='laundry' WHERE id=?", (it["id"],))
    return w


def undo_wear(wear_id):
    with connect() as c:
        rows = c.execute("SELECT item_id, old_status FROM wear_items WHERE wear_id=?", (wear_id,)).fetchall()
        for r in rows:
            c.execute("UPDATE items SET status=? WHERE id=? AND status='laundry'", (r["old_status"], r["item_id"]))
        if not c.execute("DELETE FROM wears WHERE id=?", (wear_id,)).rowcount:
            raise Invalid("That entry has already gone")


def history(person_id, limit=30):
    with connect() as c:
        ws = [dict(r) for r in c.execute("SELECT * FROM wears WHERE person_id=? ORDER BY worn_on DESC, id DESC LIMIT ?",
                                         (person_id, limit))]
        for w in ws:
            w["items"] = [dict(r) for r in c.execute(
                "SELECT i.id,i.name,COALESCE(i.cutout,i.photo) photo,i.colour,i.category FROM wear_items x JOIN items i ON i.id=x.item_id "
                "WHERE x.wear_id=? ORDER BY i.id", (w["id"],))]
    return ws


def laundry_done(person_id):
    with connect() as c:
        return c.execute("UPDATE items SET status='clean' WHERE status='laundry' AND person_id=?", (person_id,)).rowcount
