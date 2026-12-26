import http.client
import json
import threading
import unittest
from pathlib import Path

from oragraph.server import Server, clean_path

DEMO = Path(__file__).resolve().parent.parent / "demo"


def pack(files):
    listing = json.dumps([{"path": name, "size": len(raw)} for name, raw in files]).encode()
    return len(listing).to_bytes(4, "big") + listing + b"".join(raw for _, raw in files)


class Ui(unittest.TestCase):
    def start(self, folder):
        server = Server(folder)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.origin = {"Origin": server.url[:-1]}
        self.port = server.server_port

    def call(self, method, path="/", body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, body, headers or {})
        response = connection.getresponse()
        return response.status, response.read().decode()

    def test_page_and_import(self):
        self.start(None)
        code, page = self.call("GET")
        self.assertEqual(code, 200)
        self.assertIn('"live":true', page)
        self.assertIn("connect-src 'self'", page)
        files = [(f"data/BANHANG/{p.relative_to(DEMO).as_posix()}", p.read_bytes()) for p in DEMO.rglob("*.*")]
        files.append(("data/BANHANG/notes.txt", b"ignored"))
        code, text = self.call("POST", "/api/build", pack(files), self.origin)
        self.assertEqual(code, 200, text)
        data = json.loads(text)
        self.assertEqual((len(data["tables"]), len(data["relations"])), (11, 9))
        self.assertEqual({t["database"] for t in data["tables"]}, {"BANHANG"})

    def test_bad_input_is_explained(self):
        self.start(DEMO / "missing")
        self.assertIn("Không thấy", self.call("GET")[1])
        code, text = self.call("POST", "/api/build", pack([("data/a.csv", b"x")]), self.origin)
        self.assertEqual(code, 400)
        self.assertIn("thư mục đã chọn", text)
        for body in (b"", b"\x00\x00\x00\x02[]extra", pack([("d/columns.csv", b"x")])[:-1]):
            self.assertEqual(self.call("POST", "/api/build", body, self.origin)[0], 400)

    def test_other_sites_are_refused(self):
        self.start(DEMO)
        self.assertEqual(self.call("GET", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.call("POST", "/api/build", b"")[0], 403)
        self.assertEqual(self.call("POST", "/api/build", b"", {"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.call("GET", "/etc/passwd")[0], 404)

    def test_upload_paths(self):
        self.assertEqual(str(clean_path("data/HR/Columns.CSV")), "HR/columns.csv")
        self.assertEqual(str(clean_path("data/sql/a/b.SQL")), "sql/a/b.sql")
        self.assertEqual(str(clean_path("data/KHO/WMS/keys.csv")), "KHO/WMS/keys.csv")
        self.assertEqual(str(clean_path("data/KHO/PKG.PKB")), "KHO/PKG.pkb")
        self.assertEqual(str(clean_path("data/dbt/a.Guide.JSON")), "dbt/a.guide.json")
        self.assertIsNone(clean_path("data/dbt/package.json"))
        for bad in ("columns.csv", "data/../columns.csv", "data/a/../../sql/x.sql", "data/c:\\x/columns.csv",
                    "data/x/ghi-chu.txt"):
            self.assertIsNone(clean_path(bad), bad)


if __name__ == "__main__":
    unittest.main()
