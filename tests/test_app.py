"""Run with: PYTHONPATH=home_inventory python tests/test_app.py"""
import gzip, io, json, os, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock
os.environ["INVENTORY_DATA"] = tempfile.mkdtemp()
import server
from PIL import Image
from starlette.testclient import TestClient

HA, CORE = ("172.30.32.2", 1), ("172.30.32.1", 1)


class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = server.build()
        cls.web = TestClient(cls.app, client=HA)
        for i in cls.web.get("/api/items?person=1").json():
            cls.web.patch(f"/api/items/{i['id']}", json={"status": "clean"})

    def suggest(self, **k):
        return self.web.post("/api/suggest", json={"person_id": 1, **k}).json()["outfits"]

    def test_starting_list(self):
        self.assertEqual(len(self.web.get("/api/items?person=1").json()), 46)

    def test_every_occasion_has_ideas(self):
        for o in server.db.OCCASIONS:
            self.assertTrue(self.suggest(occasion=o, temp=12), o)

    def test_clinical_work_has_no_layers(self):
        with server.db.connect() as c:
            c.execute("UPDATE people SET clinical=1 WHERE id=1")
        for o in self.suggest(occasion="work", temp=8):
            self.assertFalse({"Knitwear", "Jacket"} & {i["category"] for i in o["items"]})

    def test_wear_and_undo(self):
        top = self.suggest(occasion="weekend", temp=24)[0]["items"][0]["id"]
        w = self.web.post("/api/wear", json={"person_id": 1, "items": [top]}).json()["id"]
        self.assertEqual(server.db.item(top)["status"], "laundry")
        self.web.delete(f"/api/wear/{w}")
        self.assertEqual(server.db.item(top)["status"], "clean")

    def post(self, path, want=200, **body):
        r = self.web.post(path, json=body)
        self.assertEqual(r.status_code, want, r.text)
        return r.json()

    def test_storage(self):
        loft = self.post("/api/places", name="Loft", kind="area")
        box = self.post("/api/places", name="Box 4", parent_id=loft["id"])
        self.assertEqual(box["path"], "Loft > Box 4")
        got = self.post(f"/api/places/{box['id']}/things", names=["Christmas lights", "Tent pegs x12", "", "Xbox"])["added"]
        self.assertEqual(len(got), 3)
        self.assertEqual(server.storage.thing(got[1])["quantity"], 12)
        hit = self.web.get("/api/find", params={"text": "christmas light"}).json()["things"][0]
        self.assertEqual(hit["where"], "Loft > Box 4")
        self.assertEqual(self.web.get("/api/find", params={"text": box["code"]}).json()["places"][0]["id"], box["id"])
        self.assertTrue(self.web.get("/api/find", params={"text": "navy blazer"}).json()["clothes"])
        self.assertEqual(self.web.patch(f"/api/places/{loft['id']}", json={"parent_id": box["id"]}).status_code, 400)
        self.assertEqual(self.web.delete(f"/api/places/{box['id']}").status_code, 400)
        self.web.patch(f"/api/things/{got[0]}", json={"place_id": loft["id"]})
        self.assertEqual(server.storage.thing(got[0])["place_id"], loft["id"])
        for g in got:
            self.assertEqual(self.web.delete(f"/api/things/{g}").status_code, 200)
        self.assertEqual(self.web.delete(f"/api/places/{box['id']}").status_code, 200)
        self.post("/api/places", 400, name="")
        self.post("/api/places/999/things", 400, names=["a"])
        pdf = self.web.get(f"/labels.pdf?ids={loft['id']}")
        self.assertEqual(pdf.content[:5], b"%PDF-")
        self.assertEqual(self.web.get("/labels.pdf?ids=abc").status_code, 400)

    def test_storage_photo(self):
        p = self.post("/api/places", name="Shed")["id"]
        b = io.BytesIO(); Image.new("RGB", (300, 300)).save(b, "PNG")
        name = self.web.post(f"/api/places/{p}/photo", content=b.getvalue()).json()["photo"]
        self.assertEqual(self.web.get("/photos/" + name).status_code, 200)

    def test_photos(self):
        b = io.BytesIO(); Image.new("RGB", (2000, 1500)).save(b, "JPEG")
        p = self.web.post("/api/items/1/photo", content=b.getvalue()).json()["photo"]
        self.assertEqual(self.web.get("/photos/" + p).status_code, 200)
        self.assertEqual(self.web.post("/api/items/1/photo", content=b"junk").status_code, 400)

    def test_only_home_assistant_gets_in(self):
        for who in (CORE, ("192.168.1.5", 1)):
            self.assertEqual(TestClient(self.app, client=who).get("/").status_code, 403)
        self.assertEqual(TestClient(self.app, client=("192.168.1.5", 1)).post("/mcp").status_code, 403)

    def test_ai_connection(self):
        with TestClient(self.app.app) as _:
            pass
        import anyio
        tools = anyio.run(server.mcp.list_tools)
        self.assertEqual(len(tools), 17)


def product(**k):
    return ("<html><head><title>x</title><script type='application/ld+json'>" + json.dumps({"@context": "https://schema.org", **k})
            + "</script></head></html>")


class WhiteBackground(unittest.TestCase):
    def setUp(self):
        self.web = TestClient(App.app if hasattr(App, "app") else server.build(), client=HA)

    def picture(self, shirt="navy"):
        from PIL import ImageDraw
        im = Image.new("RGB", (900, 1200), "#d9c9b0")
        ImageDraw.Draw(im).polygon([(300, 250), (600, 250), (800, 420), (700, 540), (640, 480), (640, 950), (260, 950), (260, 480), (200, 540), (100, 420)], fill=shirt)
        b = io.BytesIO(); im.save(b, "JPEG")
        return b.getvalue()

    def test_original_is_kept(self):
        i = server.db.add_item({"person_id": 1, "name": "Test shirt", "category": "Shirt"})["id"]
        files = lambda: {p.name for p in server.db.PHOTOS.iterdir() if p.name.startswith(f"{i}-")}
        a = self.web.post(f"/api/items/{i}/photo", content=self.picture()).json()
        self.assertEqual(a["photo"], a["original"])
        b = self.web.post(f"/api/items/{i}/cutout", content=self.picture("red")).json()
        self.assertEqual((b["original"], b["photo"]), (a["original"], b["cutout"])); self.assertEqual(len(files()), 2)
        c = self.web.delete(f"/api/items/{i}/cutout").json()
        self.assertEqual((c["photo"], c["cutout"]), (a["original"], None)); self.assertEqual(len(files()), 1)
        self.web.post(f"/api/items/{i}/cutout", content=self.picture("red"))
        d = self.web.post(f"/api/items/{i}/photo", content=self.picture("green")).json()
        self.assertIsNone(d["cutout"]); self.assertEqual(files(), {d["photo"]})
        self.web.post(f"/api/items/{i}/cutout", content=self.picture("red"))
        self.web.delete(f"/api/items/{i}"); self.assertEqual(files(), set())

    def test_bad_pictures(self):
        for b in ({}, {"picture": "x"}, {"picture": 4}, {"picture": "data:,anVuaw=="}):
            self.assertEqual(self.web.post("/api/white-background", json=b).status_code, 400)

    @unittest.skipUnless(server.cutout.MODEL.is_file(), "background remover not downloaded here")
    def test_real_removal(self):
        import base64
        r = self.web.post("/api/white-background", json={"picture": "data:image/jpeg;base64," + base64.b64encode(self.picture()).decode()})
        self.assertEqual(r.status_code, 200, r.text)
        im = Image.open(io.BytesIO(base64.b64decode(r.json()["photo"].split(",")[1]))).convert("RGB")
        self.assertEqual(im.size, (900, 900)); self.assertGreater(min(im.getpixel((5, 5))), 245)
        mid = im.getpixel((450, 450)); self.assertLess(mid[0], 40); self.assertGreater(mid[2], 90)


class ShopLink(unittest.TestCase):
    def read(self, html, url="https://shop.example/p/1"):
        return server.shoplink.parse(url, html)

    def test_standard_product(self):
        d = self.read(product(**{"@type": "Product", "name": "Slim Fit Oxford Shirt", "color": "Navy", "brand": {"@type": "Brand", "name": "Acme"},
                                 "image": ["/a.jpg"], "offers": [{"@type": "Offer", "price": "1,029.90", "priceCurrency": "GBP"}]}))
        self.assertEqual((d["name"], d["category"], d["colour"], d["brand"], d["price"], d["image"]),
                         ("Slim Fit Oxford Shirt", "Shirt", "Navy", "Acme", 1029.9, "https://shop.example/a.jpg"))

    def test_right_colour_from_group(self):
        v = lambda c, p: {"@type": "Product", "color": c, "url": f"https://shop.example/p/1?c={c}", "image": f"/{c}.jpg",
                          "offers": {"@type": "Offer", "price": p, "priceCurrency": "GBP"}}
        html = product(**{"@graph": [{"@type": "ProductGroup", "name": "Merino Jumper", "hasVariant": [v("Red", 30), v("Green", 40)]}]})
        d = self.read(html, "https://shop.example/p/1?c=Green")
        self.assertEqual((d["colour"], d["price"], d["image"]), ("Green", 40, "https://shop.example/Green.jpg"))

    def test_social_tags_only(self):
        d = self.read("<title>t</title><meta property='og:title' content='Leather Chelsea Boots - Dark Brown | Shop'>"
                      "<meta property='og:image' content='//cdn.example/b.jpg'><meta property='product:price:amount' content='95'>"
                      "<meta property='product:price:currency' content='EUR'>")
        self.assertEqual((d["name"], d["category"], d["colour"], d["price"], d["image"]),
                         ("Leather Chelsea Boots - Dark Brown", "Shoes", "Dark brown", None, "https://cdn.example/b.jpg"))
        self.assertIn("EUR", d["tips"][0])

    def test_types(self):
        for name, want in {"Floral Shirt Dress": "Dress", "Wool Suit Jacket": "Jacket", "Cotton T-Shirt": "T-shirt", "Polo Shirt": "Polo",
                           "Stretch Chinos": "Trousers", "Straight Leg Jeans": "Trousers", "Chino Shorts": "Shorts", "Running T-Shirt": "Sport",
                           "Suede Loafers": "Shoes", "Merino Cardigan": "Knitwear", "Mystery": ""}.items():
            got = server.shoplink.guess_type(name)
            self.assertEqual(got, want, name)

    def test_odd_pages(self):
        for html in ("", "<title>Access Denied</title>", "<script type='application/ld+json'>{bad</script>"):
            self.assertRaises(server.db.Invalid, self.read, html)
        for odd in ({"offers": "x"}, {"offers": [None]}, {"offers": {"priceSpecification": "x"}}, {"image": [[]]}, {"hasVariant": [1]}, {"brand": [1]}, {"color": {}}):
            self.read(product(**{"@type": "Product", "name": "Shirt", **odd}))

    def test_home_network_is_off_limits(self):
        for u in ("http://127.0.0.1/", "http://localhost/", "http://192.168.1.1/", "http://172.30.32.2/", "http://[::1]/", "http://2130706433/",
                  "http://169.254.169.254/", "http://[::ffff:10.0.0.1]/", "http://0.0.0.0/", "https://8.8.8.8:8123/", "file:///etc/passwd", "ftp://a.com", "http://u:p@a.com/", "hello", ""):
            with self.assertRaises(server.db.Invalid, msg=u):
                server.shoplink.fetch(u, "*/*", 1000)

    def test_whole_journey(self):
        pic = io.BytesIO(); Image.new("RGB", (1500, 1800), "green").save(pic, "JPEG")
        page = product(**{"@type": "Product", "name": "Green Wrap Dress", "image": "/dress.jpg", "offers": {"price": 60, "priceCurrency": "GBP"}}).encode()

        class Shop(BaseHTTPRequestHandler):
            def do_GET(s):
                code, kind, body, extra = 200, "text/html; charset=utf-8", gzip.compress(page), {"Content-Encoding": "gzip"}
                if s.path == "/short":
                    code, body, extra = 302, b"", {"Location": "/dress"}
                elif s.path == "/sneaky":
                    code, body, extra = 302, b"", {"Location": "http://192.168.1.1/"}
                elif s.path == "/blocked":
                    code, body, extra = 403, b"", {}
                elif s.path == "/bomb":
                    body = gzip.compress(b"0" * 30_000_000)
                elif s.path == "/dress.jpg":
                    kind, body, extra = "image/jpeg", pic.getvalue(), {}
                s.send_response(code); s.send_header("Content-Type", kind)
                for k, v in extra.items():
                    s.send_header(k, v)
                s.end_headers(); s.wfile.write(body)

            def log_message(s, *a):
                pass
        shop = HTTPServer(("127.0.0.1", 0), Shop); threading.Thread(target=shop.serve_forever, daemon=True).start()
        real = server.shoplink.socket.create_connection
        check = server.shoplink._public
        web = TestClient(App.app if hasattr(App, "app") else server.build(), client=HA)
        with mock.patch.object(server.shoplink, "_public", lambda h, p: "127.0.0.1" if h == "shop.example" else check(h, p)), \
                mock.patch.object(server.shoplink.socket, "create_connection", lambda a, **k: real(("127.0.0.1", shop.server_port), **k)):
            r = web.post("/api/shop-link", json={"url": "Look at this http://shop.example/short"}).json()
            self.assertEqual((r["name"], r["price"], r["link"]), ("Green Wrap Dress", 60, "http://shop.example/dress"))
            self.assertTrue(r["photo"].startswith("data:image/jpeg"))
            for bad in ("sneaky", "blocked", "bomb"):
                x = web.post("/api/shop-link", json={"url": f"http://shop.example/{bad}"})
                self.assertEqual(x.status_code, 400, bad)
            import ai_tools
            got = ai_tools.add_clothes_from_link("2", "http://shop.example/dress", "10")
            self.assertTrue(got["photo"], got)
            it = server.db.item(got["added"]["id"])
            self.assertEqual((it["category"], it["paid"], it["size"], it["person_id"], it["link"]), ("Dress", 60, "10", 2, "http://shop.example/dress"))
        shop.shutdown(); shop.server_close()

    def test_upgrade_keeps_data(self):
        import sqlite3
        from pathlib import Path
        old, new = server.db.DATA, Path(tempfile.mkdtemp())
        try:
            server.db.DATA = new
            c = sqlite3.connect(new / "inventory.db")
            c.executescript(server.db.SCHEMA + "PRAGMA user_version=1; INSERT INTO people VALUES(1,'A',0); INSERT INTO items(person_id,name,category) VALUES(1,'Old coat','Coat');")
            c.commit(); c.close()
            server.db.init({}); server.db.init({})
            self.assertEqual([(i["name"], i["link"]) for i in server.db.items()], [("Old coat", "")])
        finally:
            server.db.DATA = old


ANSWER = {"found": True, "name": "Navy merino jumper", "category": "knitwear", "colour": "Navy", "brand": "Acme", "size": "M", "price": 39.9,
          "warmth": 3, "formality": 3, "occasions": ["Date", "weekend", "moon"], "notes": "100% merino", "check": "Check the colour."}


class Reader(unittest.TestCase):
    """Claude is replaced by a stand-in, so these never use a key or the internet."""
    def setUp(self):
        self.r = server.ai_reader
        self.r.configure("test-key", "nonsense")
        self.sent = []

    def tearDown(self):
        self.r.configure("", "")

    def claude(self, status=200, stop="end_turn", **answer):
        def send(body):
            self.sent.append(json.loads(body))
            if status != 200:
                return status, {"error": {"type": "x", "message": "Nope"}}
            return 200, {"stop_reason": stop, "content": [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": json.dumps({**ANSWER, **answer})}]}
        return mock.patch.object(self.r, "_send", send)

    def jpeg(self, w=1000, h=2000):
        b = io.BytesIO(); Image.new("RGB", (w, h), "navy").save(b, "JPEG")
        return b.getvalue()

    def size(self, raw):
        return Image.open(io.BytesIO(raw)).size

    def test_screenshot_is_cropped(self):
        with self.claude(picture=2, box={"left": 10, "top": 20, "right": 90, "bottom": 60}):
            d, whole, crop = self.r.from_pictures([self.jpeg(), self.jpeg()])
        self.assertEqual((d["category"], d["occasions"], d["price"], d["size"]), ("Knitwear", "date,weekend", 39.9, "M"))
        self.assertEqual(self.size(whole), (500, 1000))
        w, h = self.size(crop)
        self.assertAlmostEqual(w / h, 1, places=1)
        s = self.sent[0]
        self.assertEqual(s["model"], "claude-haiku-5-5")
        self.assertEqual([c["type"] for c in s["messages"][0]["content"]], ["text", "image", "text", "image", "text"])

    def test_schema_uses_only_supported_rules(self):
        def walk(n):
            if isinstance(n, dict):
                if n.get("type") == "object":
                    self.assertIs(n["additionalProperties"], False)
                    self.assertEqual(set(n["required"]), set(n["properties"]))
                self.assertFalse({"minimum", "maximum", "maxLength", "oneOf", "maxItems"} & set(n))
                for v in n.values():
                    walk(v)
            elif isinstance(n, list):
                for v in n:
                    walk(v)
        for extra in (self.r.PICTURE, self.r.PAGE):
            walk(self.r._object({**self.r.DETAILS, **extra}))

    def test_strange_boxes_and_answers(self):
        for box in (None, {}, {"left": "x"}, {"left": 50, "top": 0, "right": 51, "bottom": 100}, {"left": 0, "top": 0, "right": 100, "bottom": 100}):
            with self.claude(picture=99, box=box, price=-4, warmth=12, category="Boat", brand=None):
                d, whole, crop = self.r.from_pictures([self.jpeg()])
            self.assertIsNone(crop); self.assertEqual((d["price"], d["warmth"], d["category"], d["brand"]), (None, 2, "", ""))

    def test_problems_are_explained(self):
        for status, word in ((401, "key"), (402, "billing"), (429, "limit"), (529, "busy"), (400, "Nope")):
            with self.claude(status), self.assertRaises(server.db.Invalid) as e:
                self.r.from_pictures([self.jpeg()])
            self.assertIn(word, str(e.exception)); self.assertNotIn("test-key", str(e.exception))
        for k in ({"stop": "refusal"}, {"stop": "max_tokens"}, {"found": False}):
            with self.claude(**k), self.assertRaises(server.db.Invalid):
                self.r.from_pictures([self.jpeg()])
        for bad in ([], [b"junk"], [self.jpeg()] * 4):
            with self.claude(), self.assertRaises(server.db.Invalid):
                self.r.from_pictures(bad)

    def test_page_through_the_web_address(self):
        import base64
        web = TestClient(App.app if hasattr(App, "app") else server.build(), client=HA)
        self.r.configure("test-key", "")
        pic = "data:image/jpeg;base64," + base64.b64encode(self.jpeg()).decode()
        with self.claude(picture=1, box=None):
            d = web.post("/api/read-pictures", json={"pictures": [pic]}).json()
        self.assertTrue(d["photo"].startswith("data:image/jpeg")); self.assertIsNone(d["whole"])
        for bad in ({}, {"pictures": ["x"]}, {"pictures": [3]}, {"pictures": ["data:,%%"]}):
            self.assertEqual(web.post("/api/read-pictures", json=bad).status_code, 400)
        self.r.configure("", "")
        self.assertIn("API key", web.post("/api/read-pictures", json={"pictures": [pic]}).json()["error"])

    def test_link_uses_claude_but_keeps_shop_facts(self):
        page = product(**{"@type": "Product", "name": "ACME SS27 KNIT 0042", "brand": "Acme Ltd", "image": "/a.jpg", "offers": {"price": 45, "priceCurrency": "GBP"}})
        page += "<script>secretScript()</script><p>Soft merino</p><img src='/b.jpg'>"
        got = []
        def fetch(url, accept, limit):
            got.append(url)
            return (url, "text/html", page.encode()) if "jpg" not in url else (url, "image/jpeg", self.jpeg())
        with mock.patch.object(server.shoplink, "fetch", fetch):
            with self.claude(image=2):
                d, pic = server.shoplink.look_up("https://shop.example/p")
            self.assertEqual((d["name"], d["price"], d["brand"], d["link"]), ("Navy merino jumper", 45, "Acme Ltd", "https://shop.example/p"))
            self.assertEqual(got[-1], "https://shop.example/b.jpg"); self.assertTrue(pic)
            said = self.sent[0]["messages"][0]["content"][0]["text"]
            self.assertIn("Soft merino", said); self.assertNotIn("secretScript", said)
            with self.claude(529):
                d, _ = server.shoplink.look_up("https://shop.example/p")
            self.assertEqual(d["name"], "ACME SS27 KNIT 0042"); self.assertIn("without Claude", d["tips"][-1])


if __name__ == "__main__":
    unittest.main()
