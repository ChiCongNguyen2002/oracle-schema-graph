import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from oragraph.builder import build
from oragraph.cli import main
from oragraph.ddl import Schema, read_file, statements
from oragraph.models import CROSS, LINKED, pairs_text

DEMO = Path(__file__).resolve().parent.parent / "demo-sqldeveloper"


class Export(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, name, text):
        path = self.tmp / "in" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")

    def links(self, folder=None):
        return {(r.child, r.parent, pairs_text(r.pairs)): r.kind for r in build(folder or self.tmp / "in").relations}

    def test_demo_links_inside_and_between_databases(self):
        model = build(DEMO)
        self.assertEqual({(r.child, r.parent, pairs_text(r.pairs)): r.kind for r in model.relations}, {
            ("BANHANG.BAN_HANG.DON_HANG", "BANHANG.KHACH.KHACH_HANG", "MA_KH=MA_KH"): "fk",
            ("BANHANG.KHACH.KHACH_HANG", "BANHANG.KHACH.VUNG", "MA_VUNG=MA_VUNG"): "fk",
            ("BANHANG.BAN_HANG.CHI_TIET_DON", "BANHANG.BAN_HANG.DON_HANG", "MA_DON=MA_DON"): "fk",
            ("NHANSU.HR.NHAN_VIEN", "NHANSU.HR.PHONG_BAN", "MA_PHONG=MA_PHONG"): "fk",
            ("NHANSU.HR.NHAN_VIEN", "NHANSU.HR.NHAN_VIEN", "QUAN_LY=MA_NV"): "fk",
            ("KHO.WMS.TON_KHO", "KHO.WMS.KHO", "MA_KHO=MA_KHO"): "fk",
            ("KHO.WMS.PHIEU_XUAT", "KHO.WMS.KHO", "MA_KHO=MA_KHO"): "fk",
            ("BANHANG.BAN_HANG.CHI_TIET_DON", "BANHANG.BAN_HANG.SAN_PHAM", "MA_SP=MA_SP"): "sql",
            ("BANHANG.BAN_HANG.THANH_TOAN", "BANHANG.BAN_HANG.DON_HANG", "SO_DON=MA_DON"): "sql",
            ("NHANSU.HR.CHAM_CONG", "NHANSU.HR.NHAN_VIEN", "MA_NV=MA_NV"): "sql",
            ("BANHANG.BAN_HANG.DON_HANG", "NHANSU.HR.NHAN_VIEN", "MA_NV=MA_NV"): "sql",
            ("KHO.WMS.PHIEU_XUAT", "BANHANG.BAN_HANG.DON_HANG", "DON_HANG=MA_DON"): "sql",
            ("KHO.WMS.TON_KHO", "BANHANG.BAN_HANG.SAN_PHAM", "MA_SP=MA_SP"): "guess",
        })
        notes = {r.kind: r.note for r in model.relations if r.child.split(".")[0] != r.parent.split(".")[0]}
        self.assertEqual(notes, {"sql": LINKED, "guess": CROSS})
        self.assertEqual(model.warnings, [])

    def test_columns_and_objects(self):
        model = build(DEMO)
        order = model.tables["BANHANG.BAN_HANG.DON_HANG"]
        self.assertEqual([(c.name, c.type, c.nullable) for c in order.columns.values()], [
            ("MA_DON", "NUMBER(10,0)", False), ("MA_KH", "NUMBER(10,0)", True), ("MA_NV", "NUMBER(10,0)", True),
            ("NGAY_DAT", "DATE", True), ("TRANG_THAI", "VARCHAR2(20)", True)])
        self.assertEqual((order.pk, order.uniques, order.columns["MA_DON"].comment), (("MA_DON",), [], "Mã đơn"))
        objects = {o.id: o for o in model.objects}
        self.assertEqual({(o.kind, o.db) for o in model.objects}, {
            ("SEQUENCE", "BANHANG"), ("VIEW", "BANHANG"), ("SYNONYM", "BANHANG"), ("TRIGGER", "BANHANG"),
            ("PROCEDURE", "BANHANG"), ("PACKAGE", "BANHANG"), ("FUNCTION", "NHANSU"), ("PROCEDURE", "KHO")})
        package = objects["PACKAGE:BANHANG.BAN_HANG.PKG_DON_HANG"]
        self.assertEqual(package.writes, {"BANHANG.BAN_HANG.DON_HANG"})
        self.assertEqual(package.reads, {"BANHANG.BAN_HANG.CHI_TIET_DON", "BANHANG.BAN_HANG.SAN_PHAM"})
        self.assertIn("PACKAGE BODY", package.text)
        check = objects["PROCEDURE:BANHANG.BAN_HANG.DOI_SOAT"]
        self.assertEqual(check.calls, {package.id})
        self.assertIn("NHANSU.HR.NHAN_VIEN", check.reads)
        trigger = objects["TRIGGER:BANHANG.BAN_HANG.TRG_DON_HANG"]
        self.assertEqual((trigger.reads, trigger.writes), ({"BANHANG.BAN_HANG.DON_HANG"}, {"BANHANG.BAN_HANG.NHAT_KY"}))

    def test_rows_and_code_stay_out_of_the_output(self):
        out = self.tmp / "out"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["build", str(DEMO), "-o", str(out)]), 0)
        everything = "".join(p.read_text("utf-8") for p in out.rglob("*") if p.is_file())
        for private in ("DU_LIEU_THAT", "p_trang_thai", "Doi trang thai"):
            self.assertNotIn(private, everything)
        self.assertIn("PKG_DON_HANG", (out / "OBJECTS.md").read_text("utf-8"))
        self.assertEqual(len(json.loads((out / "schema.json").read_text("utf-8"))["objects"]), 8)

    def test_one_export_file_per_database(self):
        for name in ("A", "B"):
            self.write(f"{name}.sql", 'CREATE TABLE "S"."T1" ("X" NUMBER);\nCREATE TABLE "S"."T2" ("Y" NUMBER);')
        self.assertEqual(set(build(self.tmp / "in").tables), {"A.S.T1", "A.S.T2", "B.S.T1", "B.S.T2"})

    def test_one_file_per_table_is_one_database(self):
        self.write("T1.sql", 'CREATE TABLE "S"."T1" ("X" NUMBER PRIMARY KEY);')
        self.write("T2.sql", 'CREATE TABLE "S"."T2" ("Y" NUMBER REFERENCES "S"."T1");')
        self.assertEqual(self.links(), {("S.T2", "S.T1", "Y=X"): "fk"})

    def test_foreign_key_between_folders_means_same_database(self):
        self.write("ONE/a.sql", 'CREATE TABLE "S1"."T1" ("X" NUMBER PRIMARY KEY);')
        self.write("TWO/b.sql", 'CREATE TABLE "S2"."T2" ("Y" NUMBER, '
                   'CONSTRAINT F FOREIGN KEY (Y) REFERENCES "S1"."T1" (X) DISABLE);')
        model = build(self.tmp / "in")
        self.assertEqual([(r.kind, r.note) for r in model.relations], [("fk", "khoá ngoại đang bị tắt")])
        self.assertTrue(any("cùng một database" in w for w in model.warnings))

    def test_schema_folder_names_tables_without_owner(self):
        self.write("DB/HR/TABLES/t.sql", "create table t (a number(5), "
                   "b varchar2(10 char) not null, c timestamp (6) with time zone);")
        table = build(self.tmp / "in").tables["DB.HR.T"]
        self.assertEqual([c.type for c in table.columns.values()], ["NUMBER(5)", "VARCHAR2(10)", "TIMESTAMP(6) WITH TIME ZONE"])

    def test_statements_survive_odd_text(self):
        kinds = [k for k, _ in statements(
            "SET DEFINE OFF;\ncreate table a (x number default ';');\n"
            "create or replace procedure p is begin null; end;\n/\nselect 1 from dual;\ninsert into a values ('it''s; x');\n"
            "create function f return number is begin return 1; end;\n")]
        self.assertEqual(kinds, ["", "PROCEDURE", "", "FUNCTION"])
        for text in ("create", "create table", "create table t (", "alter table", "comment on column a is", "create view",
                     "create synonym x for", "alter table t add primary key", "'", '"', "create table t ())"):
            with self.subTest(text):
                read_file(Schema(), text, "S", "x")


if __name__ == "__main__":
    unittest.main()
