"""Run with: PYTHONPATH=home_inventory python tests/test_app.py"""
import io, os, tempfile, unittest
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
        self.assertEqual(len(tools), 16)


if __name__ == "__main__":
    unittest.main()
