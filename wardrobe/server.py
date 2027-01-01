"""Web server: the page shown inside Home Assistant, its data calls, and the AI connection at /mcp."""
import io, ipaddress, json, os, re, secrets, socket, urllib.request
from datetime import date
from pathlib import Path

import uvicorn
from mcp.server.transport_security import TransportSecuritySettings
from PIL import Image, ImageOps
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.routing import Route

import db, stylist
from ai_tools import mcp

HERE = Path(__file__).parent
DEV = os.environ.get("WARDROBE_DEV") == "1"
INGRESS = ipaddress.ip_address("172.30.32.2")
INTERNAL = ipaddress.ip_network("172.30.32.0/23")
MAX_UPLOAD = 15 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 60_000_000
OPTIONS = {}


class Gate:
    """Only Home Assistant may open the page; only Home Assistant's internal network may use the AI connection."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not DEV:
            try:
                ip = ipaddress.ip_address(scope["client"][0])
            except (TypeError, ValueError):
                ip = None
            is_mcp = scope["path"].rstrip("/") == "/mcp"
            if ip is None or not (ip in INTERNAL if is_mcp else ip == INGRESS):
                return await PlainTextResponse("Open this from Home Assistant.", 403)(scope, receive, send)
        await self.app(scope, receive, send)


def api(fn):
    async def handler(request):
        try:
            body = {}
            if request.method in ("POST", "PATCH"):
                raw = await request.body()
                body = json.loads(raw) if raw else {}
                if not isinstance(body, dict):
                    raise db.Invalid("Expected a set of fields")
            return JSONResponse(await run_in_threadpool(fn, request, body))
        except db.Invalid as e:
            return JSONResponse({"error": str(e)}, 400)
        except (KeyError, TypeError, ValueError):
            return JSONResponse({"error": "Something in that request was missing or the wrong type."}, 400)
    return handler


def temperature():
    entity, token = OPTIONS.get("weather_entity") or "", os.environ.get("SUPERVISOR_TOKEN")
    if not token or not re.fullmatch(r"weather\.[a-z0-9_]+", entity):
        return None
    try:
        req = urllib.request.Request(f"http://supervisor/core/api/states/{entity}", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=4) as r:
            attrs = json.load(r)["attributes"]
        t = float(attrs["temperature"])
        return round((t - 32) * 5 / 9 if "F" in attrs.get("temperature_unit", "") else t, 1)
    except (OSError, KeyError, TypeError, ValueError):
        return None


def start(r, b):
    return {"people": db.people(), "temperature": temperature(), "today": date.today().isoformat(),
            "categories": db.CATEGORIES, "occasions": db.OCCASIONS}


def list_items(r, b):
    return db.items(int(r.query_params["person"]))


def add(r, b):
    return db.add_item(b)


def change(r, b):
    return db.update_item(r.path_params["id"], b)


def remove(r, b):
    db.delete_item(r.path_params["id"])
    return {"ok": True}


def suggest(r, b):
    return stylist.suggest(int(b["person_id"]), b.get("occasion", "weekend"),
                           None if b.get("temp") in (None, "") else float(b["temp"]), int(b.get("avoid_days", 7)),
                           b.get("match") or [], b.get("must") or [])


def wear(r, b):
    return {"id": db.log_wear(int(b["person_id"]), b["items"], b.get("worn_on"), b.get("occasion", ""))}


def unwear(r, b):
    db.undo_wear(r.path_params["id"])
    return {"ok": True}


def past(r, b):
    return db.history(int(r.query_params["person"]))


def washed(r, b):
    return {"count": db.laundry_done(int(b["person_id"]))}


def save_photo(item_id, raw):
    db.item(item_id)
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((1000, 1000))
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
            im = im.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise db.Invalid("That photo couldn't be read. Use a JPEG, PNG or WebP picture.")
    name = f"{item_id}-{secrets.token_hex(6)}.jpg"
    im.save(db.PHOTOS / name, "JPEG", quality=82)
    db.set_photo(item_id, name)
    return db.item(item_id)


async def photo_upload(request):
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_UPLOAD:
            return JSONResponse({"error": "That photo is over 15 MB."}, 413)
    try:
        return JSONResponse(await run_in_threadpool(save_photo, request.path_params["id"], bytes(raw)))
    except db.Invalid as e:
        return JSONResponse({"error": str(e)}, 400)


async def photo(request):
    name = request.path_params["name"]
    if not re.fullmatch(r"\d+-[0-9a-f]{12}\.jpg", name) or not (db.PHOTOS / name).is_file():
        return PlainTextResponse("Not found", 404)
    return FileResponse(db.PHOTOS / name, headers={"Cache-Control": "private, max-age=31536000, immutable"})


async def page(request):
    return FileResponse(HERE / "static" / "index.html", headers={"Cache-Control": "no-cache"})


def build():
    global OPTIONS
    opts = db.DATA / "options.json"
    OPTIONS = json.loads(opts.read_text()) if opts.exists() else {"person_1": "Me", "person_2": "Partner"}
    db.init(OPTIONS)
    # The Gate below checks who is calling, so the library's own host-name check is not needed.
    app = mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0",
                                  transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    app.router.routes.extend([
        Route("/", page), Route("/photos/{name}", photo),
        Route("/api/start", api(start)), Route("/api/items", api(list_items)), Route("/api/items", api(add), methods=["POST"]),
        Route("/api/items/{id:int}", api(change), methods=["PATCH"]), Route("/api/items/{id:int}", api(remove), methods=["DELETE"]),
        Route("/api/items/{id:int}/photo", photo_upload, methods=["POST"]),
        Route("/api/suggest", api(suggest), methods=["POST"]), Route("/api/wear", api(wear), methods=["POST"]),
        Route("/api/wear/{id:int}", api(unwear), methods=["DELETE"]), Route("/api/history", api(past)),
        Route("/api/laundry-done", api(washed), methods=["POST"])])
    return Gate(app)


if __name__ == "__main__":
    print(f"Wardrobe is starting. AI connection address: http://{socket.gethostname()}:8099/mcp", flush=True)
    uvicorn.run(build(), host="0.0.0.0", port=int(os.environ.get("PORT", 8099)), log_level="warning", proxy_headers=False)
