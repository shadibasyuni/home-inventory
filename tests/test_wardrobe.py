"""Run with: PYTHONPATH=wardrobe python tests/test_wardrobe.py"""
import io, os, tempfile, unittest
os.environ["WARDROBE_DATA"] = tempfile.mkdtemp()
import server
from PIL import Image
from starlette.testclient import TestClient

HA, CORE = ("172.30.32.2", 1), ("172.30.32.1", 1)


class Wardrobe(unittest.TestCase):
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
        self.assertEqual(len(tools), 10)


if __name__ == "__main__":
    unittest.main()
