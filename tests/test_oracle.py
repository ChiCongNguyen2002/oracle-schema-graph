import tempfile
import unittest
from pathlib import Path

from oragraph.builder import build
from oragraph.render import to_json

TABLES = """
CREATE TABLE "APP"."A" ("ID" NUMBER, "TEN" VARCHAR2(50), "NGAY" DATE);
CREATE TABLE "APP"."B" ("ID" NUMBER, "A_ID" NUMBER, "GIA" NUMBER);
CREATE TABLE "APP"."C" ("ID" NUMBER, "TONG" NUMBER, "NOTE" VARCHAR2(100));
ALTER TABLE "APP"."A" ADD PRIMARY KEY ("ID");
ALTER TABLE "APP"."B" ADD PRIMARY KEY ("ID");
"""


def read(code):
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "APP.sql").write_text(TABLES + code, encoding="utf-8")
        return build(Path(tmp))


class OracleTest(unittest.TestCase):
    def steps(self, code, name):
        model = read(code)
        self.assertEqual([w for w in model.warnings if "chưa" in w], [])
        page = next(p for p in model.pipelines if p["id"].endswith(name))
        return {s["id"].split("#", 1)[1]: s for s in page["steps"]}

    @staticmethod
    def uses(step, column):
        return next(c for c in step["columns"] if c["name"] == column)["uses"]

    @staticmethod
    def joins(step):
        return [(i["join"], i["node"].split(".")[-1], i["on"]) for a in step["arms"] for i in a["inputs"]]

    def test_old_outer_join_and_names_of_the_view(self):
        found = self.steps('CREATE OR REPLACE VIEW "APP"."V" ("MA", "TIEN") AS SELECT a.id, b.gia FROM a, b '
                           "WHERE a.id = b.a_id(+) AND b.gia(+) > 0 AND a.ten <> q'[it's -- ; ]';", "APP.V")
        step = found["kết quả"]
        self.assertEqual(self.joins(step), [("FROM", "A", []), ("LEFT JOIN", "B", ["a.id = b.a_id", "b.gia > 0"])])
        self.assertEqual(step["arms"][0]["where"], ["a.ten <> q'[it's -- ; ]'"])
        self.assertEqual(self.uses(step, "TIEN"), [["APP.B", "GIA"]])

    def test_sum_over_rows_that_a_join_repeats(self):
        found = self.steps('CREATE VIEW "APP"."V" AS SELECT a.ten, SUM(a.id) x, SUM(b.gia) y FROM a JOIN b ON b.a_id = a.id GROUP BY a.ten;', "APP.V")
        self.assertEqual([r["sum"] for r in found["kết quả"]["arms"][0]["repeat"]], ["SUM(a.id)"])

    def test_procedure_runs_step_by_step(self):
        found = self.steps("""
CREATE OR REPLACE PROCEDURE "APP"."P" (p_ngay DATE) IS
  v_min NUMBER;
BEGIN
  DELETE FROM c;
  SELECT MIN(gia) INTO v_min FROM b;
  FOR r IN (SELECT a_id, SUM(gia) tong FROM b GROUP BY a_id) LOOP
    IF r.tong > v_min THEN
      INSERT INTO c (id, tong) VALUES (r.a_id, r.tong);
    END IF;
  END LOOP;
  UPDATE c SET note = 'x' WHERE id = 1;
EXCEPTION WHEN OTHERS THEN
  INSERT INTO c (note) VALUES (SQLERRM);
END;
/
""", "APP.P")
        self.assertEqual([s["verb"] for s in found.values()], ["truncate", "read", "loop", "insert", "update", "insert"])
        self.assertEqual(self.uses(found["INSERT c"], "TONG"), [["PROCEDURE:APP.P#r", "TONG"]])
        self.assertEqual(found["INSERT c"]["within"], [["loop", "FOR r"], ["if", "r.tong > v_min"]])
        self.assertIn("PROCEDURE:APP.P#INSERT c", [i["node"] for i in found["UPDATE c"]["arms"][0]["inputs"]])
        self.assertEqual(found["INSERT c 2"]["within"][0][0], "error")

    def test_merge_and_package(self):
        found = self.steps("""
CREATE OR REPLACE PACKAGE BODY "APP"."K" AS
  FUNCTION f(x NUMBER) RETURN NUMBER IS BEGIN RETURN x * 2; END;
  PROCEDURE nap IS BEGIN
    MERGE INTO c USING (SELECT a_id, SUM(gia) g FROM b GROUP BY a_id) s ON (c.id = s.a_id)
    WHEN MATCHED THEN UPDATE SET tong = f(s.g) WHEN NOT MATCHED THEN INSERT (id, tong) VALUES (s.a_id, s.g);
  END;
END K;
/
""", "K.NAP")
        step = found["MERGE c"]
        self.assertEqual(set(step["merge"]), {"matched", "new"})
        self.assertIn(["FUNCTION:APP.K.F#RETURN", "RETURN"], self.uses(step, "TONG"))

    def test_text_put_together_while_running(self):
        found = self.steps("""
CREATE OR REPLACE PROCEDURE "APP"."P" (t VARCHAR2) IS v VARCHAR2(99);
BEGIN
  EXECUTE IMMEDIATE 'INSERT INTO c (id) SELECT id FROM a';
  v := 'DELETE FROM ' || t;
  EXECUTE IMMEDIATE v;
END;
/
""", "APP.P")
        self.assertEqual([s["verb"] for s in found.values()], ["insert", "dynamic"])
        self.assertEqual(found["LỆNH GHÉP LÚC CHẠY"]["built"], "'DELETE FROM ' || t")

    def test_part_of_an_object_column_still_joins(self):
        model = read("""
CREATE OR REPLACE VIEW "APP"."V" AS SELECT k.address.city AS city, n.name FROM khach k, nuoc n WHERE k.address.country_id = n.id;
""")
        step = next(p for p in model.pipelines if p["name"] == "V")["steps"][0]
        self.assertEqual(step["arms"][0]["inputs"][1]["join"], "JOIN")
        self.assertEqual(self.uses(step, "CITY"), [["APP.KHACH", "ADDRESS"]])

    def test_query_inside_a_query_keeps_its_own_name(self):
        model = read("""
CREATE OR REPLACE VIEW "APP"."V" AS
SELECT a.id, (SELECT MAX((SELECT MIN(c.id) FROM c WHERE c.id = b.id)) FROM b WHERE b.id = a.id) AS top FROM a;
""")
        ids = [s["id"] for s in model.pipelines[0]["steps"]]
        self.assertEqual(len(ids), 3)
        self.assertEqual(len(set(ids)), 3)

    def test_broken_code_never_stops_the_rest(self):
        model = read("""
CREATE OR REPLACE PROCEDURE "APP"."P" IS BEGIN
  INSERT INTO c (id) SELECT id FROM a;
  MERGE INTO c;
  DELETE FROM b WHERE id = 1;
END;
/
CREATE OR REPLACE PROCEDURE "APP"."W" wrapped
a000000
/
CREATE OR REPLACE VIEW "APP"."V" AS SELECT id FROM a;
""")
        pages = {p["name"]: p for p in model.pipelines}
        self.assertEqual([s["verb"] for s in pages["P"]["steps"]], ["insert", "delete"])
        self.assertEqual(pages["P"]["unread"], [3])
        self.assertIn("V", pages)
        self.assertTrue(any("wrapped" in w for w in model.warnings))

    def test_table_page_and_no_code_in_saved_files(self):
        model = read('CREATE OR REPLACE PROCEDURE "APP"."P" IS BEGIN INSERT INTO c (id) SELECT id FROM a; END;\n/\n')
        page = next(p for p in model.pipelines if p["kind"] == "TABLE")
        self.assertEqual(self.uses(page["steps"][0], "ID"), [["PROCEDURE:APP.P#INSERT c", "ID"]])
        self.assertNotIn("INSERT INTO", str(to_json(model)))

    def test_merge_right_after_emptying_the_table_does_not_look_back(self):
        model = read("""CREATE OR REPLACE PROCEDURE "APP"."P" IS BEGIN
  DELETE FROM c;
  MERGE INTO c USING a ON (c.id = a.id) WHEN MATCHED THEN UPDATE SET c.ten = a.ten WHEN NOT MATCHED THEN INSERT (id, ten) VALUES (a.id, a.ten);
END;
/
""")
        steps = next(p for p in model.pipelines if p["name"] == "P")["steps"]
        self.assertEqual(self.uses(steps[1], "TEN"), [["APP.A", "TEN"]])

    def test_link_goes_to_the_database_with_exactly_that_name(self):
        def table(name):
            return f'CREATE TABLE "S"."{name}" ("ID" NUMBER, "X" NUMBER);\n'
        def source(link, one, ten):
            with tempfile.TemporaryDirectory() as tmp:
                for name, code in {"DB1": one, "DB10": ten, "DB2": table("K") + f'CREATE OR REPLACE VIEW "S"."V" AS SELECT x FROM s.t@{link};\n'}.items():
                    (Path(tmp) / name).mkdir()
                    (Path(tmp) / name / "export.sql").write_text(code, encoding="utf-8")
                page = next(p for p in build(Path(tmp)).pipelines if p["name"] == "V")
                return page["steps"][-1]["columns"][0]["uses"][0][0]
        both = table("T")
        self.assertEqual(source("db10", both, both), "DB10.S.T")
        self.assertEqual(source("db1", both, both), "DB1.S.T")
        self.assertEqual(source("db10.world", both, both), "DB10.S.T")
        self.assertEqual(source("lk_db10", both, both), "DB10.S.T")
        self.assertEqual(source("kho", both, table("KHAC")), "DB1.S.T")
        # The export of DB10 lacks the table: say so, do not take the one in DB1.
        self.assertNotEqual(source("db10", both, table("KHAC")), "DB1.S.T")


if __name__ == "__main__":
    unittest.main()
