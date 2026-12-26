import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from oragraph.builder import build
from oragraph.cli import main
from oragraph.models import pairs_text

DEMO = Path(__file__).resolve().parent.parent / "demo"


class Demo(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.input = self.tmp / "in"
        shutil.copytree(DEMO, self.input)

    def kinds(self):
        return {(r.child[5:], r.parent[5:], pairs_text(r.pairs)): r.kind for r in build(self.input).relations}

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(a) for a in args])
        return code, out.getvalue() + err.getvalue()

    def test_every_expected_link_and_nothing_else(self):
        self.assertEqual(self.kinds(), {
            ("ORDERS", "CUSTOMERS", "CUSTOMER_ID=CUSTOMER_ID"): "fk",
            ("ORDER_ITEMS", "ORDERS", "ORDER_ID=ORDER_ID"): "fk",
            ("ORDERS", "EMPLOYEES", "SELLER=EMP_NO"): "sql",
            ("SHIPMENTS", "ORDER_ITEMS", "ORDER_ID=ORDER_ID & LINE_NO=LINE_NO"): "sql",
            ("EMPLOYEES", "EMPLOYEES", "MANAGER_NO=EMP_NO"): "sql",
            ("CUSTOMERS", "REGIONS", "REGION_ID=ID"): "guess",
            ("PRODUCTS", "CATEGORIES", "CATEGORY_ID=ID"): "guess",
            ("ORDER_ITEMS", "PRODUCTS", "PRODUCT_ID=PRODUCT_ID"): "guess",
            ("PAYMENTS", "ORDERS", "ORDER_ID=ORDER_ID"): "guess",
        })

    def test_review_round_trip(self):
        out = self.tmp / "out"
        self.assertEqual(self.run_cli("build", self.input, "-o", out)[0], 0)
        text = (out / "review.csv").read_text("utf-8-sig")
        text = text.replace("\n,SHOP.PAYMENTS", "\nyes,SHOP.PAYMENTS").replace("\n,SHOP.CUSTOMERS", "\nno,SHOP.CUSTOMERS")
        (self.input / "decisions.csv").write_text(text, "utf-8")
        kinds = self.kinds()
        self.assertEqual(kinds["PAYMENTS", "ORDERS", "ORDER_ID=ORDER_ID"], "confirmed")
        self.assertNotIn(("CUSTOMERS", "REGIONS", "REGION_ID=ID"), kinds)

    def test_output_and_path(self):
        out = self.tmp / "out"
        self.run_cli("build", self.input, "-o", out)
        self.assertEqual(len(list((out / "tables").glob("*.md"))), 11)
        json.loads((out / "schema.json").read_text("utf-8"))
        self.assertNotIn("__SCHEMA_JSON__", (out / "graph.html").read_text("utf-8"))
        code, text = self.run_cli("path", "shipments", "customers", "-o", out)
        self.assertEqual(code, 0)
        self.assertIn("SHOP.ORDERS.CUSTOMER_ID = SHOP.CUSTOMERS.CUSTOMER_ID", text)
        self.assertEqual(self.run_cli("path", "app_log", "customers", "-o", out)[0], 1)

    def test_refuses_foreign_folder_and_bad_input(self):
        foreign = self.tmp / "mine"
        foreign.mkdir()
        (foreign / "keep.txt").write_text("x")
        self.assertEqual(self.run_cli("build", self.input, "-o", foreign)[0], 2)
        self.assertEqual([p.name for p in foreign.iterdir()], ["keep.txt"])
        (self.input / "columns.csv").write_text("A,B\n1,2\n")
        self.assertIn("thiếu cột", self.run_cli("build", self.input, "-o", self.tmp / "o")[1])

    def test_semicolon_csv_and_script_text_is_escaped(self):
        (self.input / "columns.csv").write_text(
            '"OWNER";"TABLE_NAME";"COLUMN_NAME";"DATA_TYPE";"COMMENTS"\n"S";"T";"C";"NUMBER";"</script><b>x"\n', "cp1258")
        for name in ("keys.csv", "views.csv"):
            (self.input / name).unlink()
        out = self.tmp / "out"
        self.assertEqual(self.run_cli("build", self.input, "-o", out)[0], 0)
        self.assertNotIn("</script><b>", (out / "graph.html").read_text("utf-8"))

    def test_show_formats(self):
        out = self.tmp / "out"
        self.run_cli("build", self.input, "-o", out)
        code, text = self.run_cli("show", "orders", "-o", out)
        self.assertEqual(code, 0)
        self.assertEqual(len(text.splitlines()), 5)
        self.assertNotIn("PAYMENTS", self.run_cli("show", "orders", "--no-guess", "-o", out)[1])
        text = self.run_cli("show", "orders", "--format", "mermaid", "-o", out)[1]
        self.assertTrue(text.startswith("flowchart LR"))
        self.assertIn('-.->|"ORDER_ID"|', text)
        data = json.loads(self.run_cli("show", "orders", "--depth", "9", "--format", "json", "-o", out)[1])
        self.assertEqual((len(data["tables"]), len(data["relations"])), (9, 8))
        self.assertEqual(self.run_cli("show", "nope", "-o", out)[0], 2)

    def test_queries_without_a_schema_take_every_schema(self):
        self.assertEqual(self.run_cli("queries", "-o", self.tmp / "all")[0], 0)
        for path in sorted((self.tmp / "all").glob("0[1-6]*.sql")):
            text = path.read_text(encoding="utf-8")
            self.assertIn("owner NOT IN ('SYS', 'SYSTEM'", text)
            self.assertNotIn("TEN_SCHEMA", text)

    def test_queries_are_filled(self):
        code, _ = self.run_cli("queries", "hr", "SALES", "-o", self.tmp / "q")
        self.assertEqual(code, 0)
        self.assertEqual(len(list((self.tmp / "q").iterdir())), 7)
        self.assertIn("IN ('HR', 'SALES')", (self.tmp / "q" / "01_columns.sql").read_text("utf-8"))
        self.assertEqual(self.run_cli("queries", "x' OR 1=1", "-o", self.tmp / "bad")[0], 2)
        self.assertFalse((self.tmp / "bad").exists())


if __name__ == "__main__":
    unittest.main()
