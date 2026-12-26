import json
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

from oragraph.catalog import Catalog
from oragraph.explain import explain
from oragraph.lookup import LookupServer
from oragraph.models import InputError
from oragraph.picture import Picture, when
from oragraph.scan import WRITE, scan_dbt, scan_python, scan_sql

HEAD = "OWNER,NAME,TYPE,LINE,TEXT\n"
DEMO = Path(__file__).parent.parent / "demo-4nguon"
TABLE, PACKAGE = "oracle:BANHANG.TB_DANG_NHAP", "PACKAGE:BANHANG.PKG_DANG_NHAP"


def hits(found, how):
    return {(h.system, h.name.upper()) for h in found.hits if h.how == how}


class Scan(unittest.TestCase):
    def test_sql(self):
        found = scan_sql("""BEGIN
          -- INSERT INTO khong_phai SELECT * FROM cung_khong
          INSERT INTO a.dich SELECT * FROM nguon n JOIN b.kia k ON k.id = n.id WHERE x = 'FROM chu';
        END;""", "oracle")
        self.assertEqual({n for _, n in hits(found, "write")}, {"A.DICH"})
        self.assertEqual({n for _, n in hits(found, "read")}, {"NGUON", "B.KIA"})

    def test_python_follows_its_own_functions(self):
        found = scan_python('def ghi(df, bang):\n    df.write.format("jdbc").options(url=u, dbtable=bang).save()\n\n'
                            'df = spark.sql("SELECT * FROM app.luot_vao")\nghi(df, "S.DICH")\n')
        self.assertIn(("oracle", "S.DICH"), hits(found, "write"))
        self.assertIn(("hadoop", "APP.LUOT_VAO"), hits(found, "read"))

    def test_a_variable_is_not_a_table(self):
        found = scan_python('df_goc = spark.sql("SELECT * FROM app.luot_vao")\ndef xem(ten):\n    return spark.sql(f"SELECT * FROM {ten}")\n'
                            'kq = spark.sql("SELECT * FROM df_goc")\n')
        self.assertEqual({n for _, n in hits(found, "read")}, {"APP.LUOT_VAO"})

    def test_dbt_names_with_spaces(self):
        found = scan_dbt("SELECT * FROM {{ ref ('goc') }} a JOIN {{ source ( 'app' , 'may' ) }} b ON a.id = b.id", "kq")
        self.assertEqual({n for _, n in hits(found, "read")}, {"GOC", "APP.MAY"})

    def test_results_in_memory_are_not_tables(self):
        found = scan_python('# df.createOrReplaceTempView("ket_qua")\na = spark.sql("SELECT * FROM ket_qua")\nb = spark.sql("SELECT * FROM df_cu")\n'
                            'c = spark.sql("SELECT * FROM khach_hang k JOIN app.df_that t ON t.id = k.id")\n')
        self.assertEqual({n for _, n in hits(found, "read")}, {"KHACH_HANG", "APP.DF_THAT"})
        self.assertIn("df_cu", found.notes[-1])

    def test_notebook_saved_on_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = '# --- [0] markdown ---\n## Ghi chú không phải code\n\n# --- [1] code ---\ndf_goc = spark.sql("SELECT * FROM app.luot_vao")\n'
            (Path(tmp) / "a.ipynb.txt").write_bytes(text.replace("\n", "\r\n").encode())
            program = next(iter(Catalog([Path(tmp)]).programs.values()))
        self.assertEqual((program.reads, program.notes), ({"hadoop:APP.LUOT_VAO": [5]}, []))

    def test_python_is_never_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "da_chay"
            scan_python(f"open({str(trace)!r}, 'w').write('x')\n")
            self.assertFalse(trace.exists())


class Lookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog([DEMO])

    def test_flow_crosses_all_sources(self):
        flow = self.catalog.flow(self.catalog.resolve("tb_dang_nhap"))
        ids = {n["id"] for n in flow["nodes"]}
        names = {n.get("name") for n in flow["nodes"]}
        self.assertEqual(flow["start"], TABLE)
        self.assertIn(PACKAGE, ids)
        self.assertLessEqual({"LUOT_VAO", "chep_sang_oracle.py", "TB_TMP_DANG_NHAP", "goi_procedure.py", "PR_KPI_TUAN", "bao_cao_tuan.ipynb"}, names)
        self.assertTrue(all(e["from"] in ids and e["to"] in ids for e in flow["edges"]))

    def test_explain(self):
        text = explain(self.catalog, "tb_dang_nhap")
        for part in ("PKG_DANG_NHAP", "dòng 37, 39", "chep_sang_oracle.py", "PR_KHACH_QUAY_LAI"):
            self.assertIn(part, text)
        self.assertLess(len(text), 4000)
        column = explain(self.catalog, "banhang.tb_dang_nhap.co_hop_dong")
        self.assertIn("CASE WHEN h.so_hd > 0 THEN 1 ELSE 0 END", column)
        self.assertIn("BANHANG.TB_HOP_DONG", column)
        self.assertIn("LUOT_VAO", explain(self.catalog, "dang_nhap_app.so_lan_vao"))

    def test_explain_carries_meaning_and_logic(self):
        text = explain(self.catalog, "tb_dang_nhap")
        self.assertIn("phải lọc `muc`", text)  # the note, in the words of its writer
        self.assertIn("trong GHI_BANG_CHINH", text)
        self.assertIn("CO_HOP_DONG: CASE WHEN h.so_hd > 0", text)
        self.assertIn("MAX(d.so_lan_vao) AS so_lan_vao (chep_sang_oracle.py, dòng 19)", text)
        self.assertIn("chưa có ghi chú", explain(self.catalog, "tb_hop_dong"))
        part = explain(self.catalog, "ghep_thong_tin")
        self.assertIn("dòng 9 tới 34", part)
        self.assertIn("TB_HOP_DONG", part)
        self.assertNotIn("TB_NHAT_KY", part)
        self.assertIn("dòng 9 tới 34", explain(self.catalog, "pkg_dang_nhap.ghep_thong_tin"))
        self.assertIn("GHI_BANG_CHINH, dòng 56", explain(self.catalog, "cap_nhat"))
        self.assertIn("TB_TMP_GHEP, dòng 40, chính nó cũng ghi", explain(self.catalog, "PKG_DANG_NHAP"))
        self.assertIn("chính nó cũng ghi bảng này", explain(self.catalog, "tb_tmp_ghep"))
        self.assertIn("chỉ lấy dòng: h.trang_thai = 'DANG_CHAY'", explain(self.catalog, "tb_dang_nhap.co_hop_dong"))

    def test_line_numbers_are_those_of_the_file(self):
        for p in self.catalog.programs.values():
            lines = (DEMO.parent / p.path).read_text(encoding="utf-8").upper().split("\n")
            if p.area == "python":  # the line is where the name was given, which may be a variable
                continue
            for where in (p.reads, {} if p.area == "dbt" else p.writes):
                for key, at in where.items():
                    name = key.split(":")[1].split(".")[-1]
                    self.assertTrue(all(name in lines[n - 1] for n in at), (p.path, key, at))
        model = self.catalog.steps([PACKAGE])
        source = (DEMO.parent / self.catalog.programs[PACKAGE].path).read_text(encoding="utf-8").split("\n")
        for page in model.pipelines:
            if page["name"].upper().endswith("GHI_BANG_CHINH"):
                step = next(s for s in page["steps"] if s.get("verb") == "merge")
                self.assertIn("MERGE INTO", source[step["line"] + page["offset"] - 1])

    def test_unknown_is_said_not_guessed(self):
        self.assertIn("không thấy trong code", explain(self.catalog, "tb_hop_dong"))
        for name in ("khong_co", "tb_dang_nhap.khong_co"):
            with self.assertRaises(InputError):
                explain(self.catalog, name)

    def test_synonym(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "a.sql").write_text("CREATE TABLE s.goc (id NUMBER);\nCREATE SYNONYM s.ten_khac FOR s.goc;\n"
                                          "CREATE OR REPLACE PROCEDURE s.p IS BEGIN INSERT INTO ten_khac SELECT 1 FROM dual; END;\n/\n")
            catalog = Catalog([folder])
        self.assertEqual([p.name for p in catalog.makers("oracle:S.GOC")], ["P"])


class OnePicture(unittest.TestCase):
    """Oracle, dbt, JupyterLab and Hadoop in the model that the viewer draws."""

    @classmethod
    def setUpClass(cls):
        catalog = Catalog([DEMO])
        cls.data = Picture(catalog, catalog.resolve("tb_dang_nhap")).json()
        cls.steps = {s["id"]: s for p in cls.data["pipelines"] for s in p["steps"]}
        cls.results = {p["id"]: p["result"] for p in cls.data["pipelines"]}

    def trace(self, node, name):
        """The same walk as in the viewer."""
        queue, seen = [(node, name)], set()
        while queue:
            node, name = queue.pop()
            node = self.results.get(node, node)
            if (node, name) in seen:
                continue
            seen.add((node, name))
            step = self.steps.get(node)
            if step and name == "#rows":
                queue += [(i["node"], name) for a in step["arms"] for i in a["inputs"]]
            elif step:
                found = next((c for c in step["columns"] if c["name"] == name), None)
                star = next((c for c in step["columns"] if c["name"] == "*"), None)
                queue += [(n, name if used == "*" else used) for n, used in (found or star or {"uses": []})["uses"]]
        return seen

    def test_a_column_is_followed_through_all_four(self):
        seen = self.trace("BANHANG.TB_KPI_TUAN", "SO_LAN_VAO")
        self.assertIn(("DBT.LUOT_VAO", "#rows"), seen)
        self.assertTrue(any("chep_sang_oracle.py#" in node for node, _ in seen))
        self.assertIn(("HADOOP.APP.THIET_BI", "GIAY_DUNG"), self.trace("BANHANG.TB_DANG_NHAP", "PHUT_DUNG"))

    def test_steps_of_a_python_file(self):
        page = next(p for p in self.data["pipelines"] if p["name"] == "chep_sang_oracle.py")
        lines = page["sql"].split("\n")
        self.assertEqual([s["verb"] for s in page["steps"]], ["query", "save"])
        self.assertTrue(lines[page["steps"][0]["line"] - 1].strip().startswith("SELECT"))
        self.assertIn("tb_tmp_dang_nhap", lines[page["steps"][1]["line"] - 1])
        call = next(p for p in self.data["pipelines"] if p["name"] == "goi_procedure.py")["steps"][0]
        self.assertEqual(call["calls"], "PROCEDURE:BANHANG.PKG_DANG_NHAP.CAP_NHAT")

    def test_job_rule_in_words(self):
        self.assertEqual(when("JB (FREQ=DAILY;BYHOUR=7)"), "hằng ngày, 7 giờ (JB)")
        self.assertEqual(when("JB (FREQ=MINUTELY)"), "JB (FREQ=MINUTELY)")


class SqlFiles(unittest.TestCase):
    """Handwritten SQL files are unfolded like procedures."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def read(self, text):
        (self.folder / "tuan.sql").write_text(text)
        catalog = Catalog([self.folder])
        return catalog, {p["name"]: p for p in Picture(catalog).json()["pipelines"]}

    def test_insert_as_with(self):
        catalog, pages = self.read("SET DEFINE OFF\nTRUNCATE TABLE k.tuan;\nINSERT INTO k.tuan AS\nWITH g AS (\n  SELECT /*+ parallel({n}) */ ma, SUM(tien) tong FROM k.goc\n"
                                   "  WHERE thang = {thang} GROUP BY ma)\nSELECT ma, tong * 2 AS gap_doi FROM g;\nCOMMIT;")
        steps = pages["tuan.sql"]["steps"]
        self.assertEqual([(s["line"], s.get("verb")) for s in steps], [(2, "truncate"), (5, None), (7, "insert")])
        self.assertIn("GAP_DOI", [c["name"] for c in pages["TUAN"]["steps"][0]["columns"]])
        text = explain(catalog, "K.TUAN.GAP_DOI")
        self.assertIn("tong * 2", text)
        self.assertIn("SUM(tien)", text)

    def test_a_variable_filled_twice_gives_two_steps(self):
        (self.folder / "lap.py").write_text('df = spark.sql("""WITH g AS (SELECT a FROM k.mot) SELECT a FROM g""")\n'
                                            'df = spark.sql("""WITH g AS (SELECT b FROM k.hai) SELECT b FROM g""")\n')
        pages = {p["name"]: p for p in Picture(Catalog([self.folder])).json()["pipelines"]}
        steps = pages["lap.py"]["steps"]
        self.assertEqual(len(steps), len({s["id"] for s in steps}))
        self.assertEqual([[i["node"].split(".")[-1] for a in s["arms"] for i in a["inputs"]][0].split("#")[-1] for s in steps], ["MOT", "df g", "HAI", "df g 2"])

    def test_create_table_as_and_no_schema(self):
        catalog, pages = self.read("create table moi parallel 4\nas\nselect a, count(*) so from goc group by a;\n")
        self.assertEqual(pages["tuan.sql"]["steps"][0]["target"], "MOI")
        self.assertIn("count(*)", explain(catalog, "MOI.SO").lower())
        self.assertFalse(hits(scan_sql("CREATE TABLE k.a (id NUMBER);", "oracle"), WRITE))

    def test_a_column_without_its_table_is_told_not_guessed(self):
        code = "insert into k.tuan (x, y, z) select x, b.y, sysdate from k.goc a left join k.phu b on a.id = b.id;"
        text = explain(self.read(code)[0], "K.TUAN.X")
        self.assertIn("CHƯA RÕ X thuộc K.GOC hoặc K.PHU", text)
        self.assertNotIn("Không lấy từ cột nào", text)
        self.assertIn("K.PHU: Y", explain(self.read(code)[0], "K.TUAN.Y"))
        self.assertIn("Không lấy từ cột nào", explain(self.read(code)[0], "K.TUAN.Z"))
        # With one side known column by column, there is only one answer.
        known = "insert into k.tuan (x) with n as (select level so from dual connect by level < 9) select count(x) x from n left join k.phu b on b.id = n.so;"
        self.assertIn("K.PHU: X", explain(self.read(known)[0], "K.TUAN.X"))

    def test_filters_on_the_way_are_told(self):
        code = ("insert into k.tuan (tien) with n as (select a.loai, a.tien from k.goc a where a.xoa = 'n' and a.b = 1 and a.c = 2 and a.d = 3 and a.e = 4 and a.f = 5"
                " union all select b.loai, b.tien from k.phu b), m as (select n.loai, n.tien from n where n.tien > 0) select sum(case when m.loai = 'x' then m.tien end) from m;")
        text = explain(self.read(code)[0], "K.TUAN.TIEN")
        for part in ("a.xoa = 'n'", "a.f = 5", "n.tien > 0", "chỉ lấy một số dòng theo LOAI"):
            self.assertIn(part, text)

    def test_a_formula_has_its_own_line_and_every_branch(self):
        code = "insert into k.tuan (ma, muc)\nselect a.ma,\n  'ngay' -- moi ngay\n  || '--'\nfrom k.goc a\nunion all\nselect a.ma,\n  'thang'\nfrom k.goc a;"
        text = explain(self.read(code)[0], "K.TUAN.MUC")
        self.assertIn("dòng 3, 8", text)
        self.assertIn("'ngay' || '--' | 'thang'", text)

    def test_only_a_select(self):
        self.assertEqual(self.read("select a.x, nvl(b.y, 0) y from k.goc a left join k.phu b on a.id = b.id")[1]["tuan.sql"]["steps"][0]["name"], "kết quả")

    def test_two_tables_with_one_alias_are_told(self):
        page = self.read("insert into k.tuan select a.x from k.goc a left join k.phu a on a.id = a.ma;")[1]["tuan.sql"]
        step = page["steps"][-1]
        self.assertEqual({i["node"] for a in step["arms"] for i in a["inputs"]}, {"K.GOC", "K.PHU"})
        self.assertEqual([[n, sorted(at)] for n, at in step["columns"][0]["unsure"]], [["X", ["K.GOC", "K.PHU"]]])


class TwoTablesInALargeFolder(unittest.TestCase):
    """With too much code for one picture, a second table brings its own way along."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        for side in "AB":
            for i in range(1, 13):
                Path(folder.name, f"PR_{side}{i}.PROCEDURE.sql").write_text(f"PROCEDURE PR_{side}{i} IS\nBEGIN\n  INSERT INTO k.t_{side}{i} (x) SELECT s.x FROM k.t_{side}{i - 1} s;\nEND;\n", encoding="utf-8")
        cls.catalog = Catalog([Path(folder.name)])

    def tables(self, *names):
        data = Picture(self.catalog, *[self.catalog.resolve(n) for n in names[:1]], versus=self.catalog.resolve(names[1]) if names[1:] else "").json()
        return {p["name"] for p in data["pipelines"] if p["kind"] == "TABLE"}, data["lookup"]

    def test_both_ways_are_there(self):
        alone, both = self.tables("t_a12")[0], self.tables("t_a12", "t_b12")[0]
        self.assertFalse(any(n.startswith("T_B") for n in alone))
        self.assertTrue(alone < both and {"T_A12", "T_B12"} <= both)

    def test_the_end_of_the_picture_is_not_the_end_of_the_way(self):
        shown, lookup = self.tables("t_a12")
        self.assertEqual(len(lookup["further"]), 1)
        self.assertNotIn("T_A0", " ".join(lookup["further"]))
        self.assertEqual(self.tables("t_a2")[1]["further"], [])


class PythonFormulas(unittest.TestCase):
    """Formulas in pandas and Spark, and table names that come from another file."""

    def pages(self, files: dict[str, str]) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                path = Path(tmp) / "code" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            catalog = Catalog([Path(tmp) / "code"])
            return {p.name: {**Picture(catalog, i).pages.get(i, {"steps": [], "notes": p.notes}), "writes": sorted(p.writes)} for i, p in catalog.programs.items()}

    def formulas(self, page: dict) -> dict:
        return {c["name"]: c["exprs"][0] for s in page["steps"] for c in s["columns"] if c["how"] == "calc"}

    def test_pandas(self):
        page = self.pages({"a.py": 'df = pd.read_sql("SELECT ma, tien, ngay FROM kho.goc", conn)\ndf = df[df["tien"] > 0]\ndf["to"] = np.where(df["tien"] > 9, 1, 0)\n'
                                   'kh = pd.read_sql("SELECT ma, tinh FROM kho.khach", conn)\n'
                                   'kq = df.merge(kh, on="ma", how="left").groupby("tinh").agg(tong=("tien", "sum"), so=("ma", "nunique")).reset_index()\nkq.to_sql("tb_a", engine, schema="kho")\n'})["a.py"]
        self.assertEqual(page["writes"], ["oracle:KHO.TB_A"])
        self.assertEqual(self.formulas(page), {"TO": "CASE WHEN tien > 9 THEN 1 ELSE 0 END", "TONG": "SUM(tien)", "SO": "COUNT(DISTINCT ma)"})
        steps = {s["name"]: s for s in page["steps"]}
        self.assertEqual(steps["df (lần 2)"]["arms"][0]["where"], ["tien > 0"])
        self.assertEqual([(i["join"], i["on"]) for i in steps["kq"]["arms"][0]["inputs"]], [("FROM", []), ("LEFT JOIN", ["t0.ma = t1.ma"])])
        self.assertEqual(steps["kq (lần 2)"]["arms"][0]["groupBy"], ["tinh"])
        self.assertEqual([i["node"].split("#")[1] for i in page["steps"][-1]["arms"][0]["inputs"]], ["kq (lần 2)"])
        self.assertEqual(next(c["at"] for c in steps["df (lần 2)"]["columns"] if c["name"] == "TO"), [[3, 3]])

    def test_spark(self):
        page = self.pages({"a.py": 'from pyspark.sql import functions as F\na = spark.table("app.luot").filter(F.col("chan") == 0)\nb = spark.table("app.khach")\n'
                                   'w = Window.partitionBy("ma_may").orderBy(F.desc("luc"))\nb = b.withColumn("rn", F.row_number().over(w)).filter("rn = 1")\n'
                                   'g = a.join(b, a.ma_may == b.ma_may, "left").select(F.coalesce(b.ma, a.ma).alias("ma"), a.luc)\n'
                                   'kq = g.groupBy("ma").agg(F.countDistinct("luc").alias("so"))\nkq.write.saveAsTable("kho.kq")\n'})["a.py"]
        self.assertEqual(self.formulas(page), {"RN": "ROW_NUMBER() OVER (PARTITION BY ma_may ORDER BY luc DESC)", "MA": "COALESCE(t1.ma, t0.ma)", "SO": "COUNT(DISTINCT luc)"})
        self.assertNotIn("notes", page)

    def test_every_table_keeps_its_own_source(self):
        page = self.pages({"a.py": 'a = spark.sql("SELECT ma FROM app.a")\nb = spark.sql("SELECT ma FROM app.b")\na.write.saveAsTable("kho.a2")\nb.write.saveAsTable("kho.b2")\n'})["a.py"]
        self.assertEqual({s["to"]: [i["node"].split("#")[1] for i in s["arms"][0]["inputs"]] for s in page["steps"] if s["verb"] == "save"}, {"a2": ["a kết quả"], "b2": ["b kết quả"]})

    def test_what_is_not_read_is_said(self):
        page = self.pages({"a.py": 'df = pd.read_sql("SELECT ma, tien FROM kho.goc", conn)\nx = df.pivot_table(index="ma")\nx.to_sql("tb_x", engine, schema="kho")\n'})["a.py"]
        self.assertIn("pivot_table", page["notes"][0])
        self.assertTrue(next(s for s in page["steps"] if s["name"] == "x")["unread"])

    def test_columns_made_from_a_list(self):
        head = 'from pyspark.sql import functions as F\ndf = spark.sql("SELECT ma, tien, loai FROM kho.goc")\n'
        save = 'kq.write.saveAsTable("kho.kq")\n'
        pages = self.pages({"gom.py": head + 'ds = [F.sum(c).alias("tong_" + c) for c in ["tien"]]\nkq = df.groupBy("ma").agg(F.count("*").alias("n"), *ds)\n' + save,
                            "hang.py": head + 'e = None\nfor x in ["A", "B"]:\n    c = F.col("loai") == x\n    e = F.when(c, x) if e is None else e.when(c, x)\nkq = df.withColumn("hang", e)\n' + save,
                            "xoay.py": head + 'kq = df.groupBy("ma").pivot("loai", ["A", "B"]).sum("tien")\n' + save,
                            "ten_la.py": head + 'kq = df.groupBy("ma").agg(F.sum("tien").alias("tong_" + duoi))\n' + save})
        self.assertEqual(self.formulas(pages["gom.py"]), {"N": "COUNT(*)", "TONG_TIEN": "SUM(tien)"})
        self.assertEqual(self.formulas(pages["hang.py"]), {"HANG": "CASE WHEN loai = 'A' THEN 'A' WHEN loai = 'B' THEN 'B' END"})
        self.assertEqual(self.formulas(pages["xoay.py"]), {"A": "SUM(CASE WHEN loai = 'A' THEN tien END)", "B": "SUM(CASE WHEN loai = 'B' THEN tien END)"})
        self.assertTrue(pages["ten_la.py"]["notes"])  # a name that is only known when the code runs is not guessed

    def test_steps_stand_after_what_they_read(self):
        page = self.pages({"a.py": 'def tinh(df):\n    df = df.filter(F.col("tien") > 0)\n    return df\ngoc = spark.sql("SELECT ma, tien, date FROM kho.goc")\nbo = spark.sql("SELECT ma FROM kho.bo")\n'
                                   'kq = tinh(goc).join(bo, ["ma"], "left_anti").withColumn("mai", F.date_add("date", 1))\nkq.write.saveAsTable("kho.kq")\n'})["a.py"]
        seen, names = set(), {s["id"] for s in page["steps"]}
        for step in page["steps"]:
            self.assertLessEqual({i["node"] for a in step["arms"] for i in a["inputs"]} & names, seen)
            seen.add(step["id"])
        self.assertNotIn("truy vấn con", json.dumps(page, ensure_ascii=False))
        self.assertIn("NOT EXISTS (SELECT 1 FROM bo t1 WHERE t0.ma = t1.ma)", [w for s in page["steps"] for a in s["arms"] for w in a["where"]])

    def test_only_the_picked_columns_are_saved(self):
        page = self.pages({"a.py": 'df = pd.read_sql("SELECT ma, tien, loai FROM kho.goc", conn)\ndf.columns = [c.lower() for c in df.columns]\ndf[["ma", "tien"]].to_sql("tb_a", engine, schema="kho")\n'})["a.py"]
        self.assertEqual([c["name"] for c in page["steps"][-2]["columns"]], ["MA", "TIEN"])

    def test_names_from_other_files(self):
        load = 'from thu_vien.nap import nap\ndf = spark.sql("SELECT ma FROM app.a")\n'
        pages = self.pages({"thu_vien/nap.py": 'def nap(df, bang):\n    df.write.format("jdbc").option("dbtable", bang).save()\n',
                            "c.json": '{"oracle": {"password": "bi_mat", "bang": "KHO.TB_JSON"}}', "c.yaml": "dich:\n  bang: KHO.TB_YAML\n", ".env": "BANG=KHO.TB_ENV\n", "hang_so.py": 'TEN = "KHO.TB_PY"\n',
                            "json_.py": load + 'cfg = json.load(open("c.json"))\nnap(df, cfg["oracle"]["bang"])\n', "yaml_.py": load + 'cfg = yaml.safe_load(open("c.yaml"))\nnap(df, cfg["dich"]["bang"])\n',
                            "env_.py": load + 'nap(df, os.environ["BANG"])\n', "py_.py": "from hang_so import TEN\n" + load + "nap(df, TEN)\n",
                            "mat_khau.py": load + 'cfg = json.load(open("c.json"))\nnap(df, cfg["oracle"]["password"])\n'})
        self.assertEqual({n: p["writes"] for n, p in pages.items() if n != "nap.py"},
                         {"json_.py": ["oracle:KHO.TB_JSON"], "yaml_.py": ["oracle:KHO.TB_YAML"], "env_.py": ["oracle:KHO.TB_ENV"], "py_.py": ["oracle:KHO.TB_PY"], "mat_khau.py": []})
        self.assertNotIn("bi_mat", json.dumps(pages).lower())

    def test_a_function_that_is_not_there(self):
        page = self.pages({"a.py": 'from noi_khac import nap\ndf = spark.sql("SELECT ma FROM app.a")\nnap(df, "KHO.TB_H")\n'})["a.py"]
        self.assertEqual(page["writes"], [])
        self.assertTrue(any("KHO.TB_H" in n for n in page["notes"]))


class LookupPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = LookupServer([DEMO])
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path, headers=None, data=None, **asked):
        url = f"{self.server.url}{path}?{urllib.parse.urlencode(asked)}" if asked else self.server.url + path
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, headers or {}), timeout=20) as res:
                return res.status, res.read().decode(), res.headers
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read().decode(), error.headers

    def data(self, **asked):
        code, page, headers = self.get("", **asked)
        self.assertEqual((code, headers["X-Frame-Options"]), (200, "DENY"))
        return json.loads(re.search(r'<script[^>]*id="data"[^>]*>(.*?)</script>', page, re.S)[1])

    def test_page(self):
        data = self.data(t="tb_dang_nhap")
        self.assertEqual(data["lookup"]["open"], "file/BANHANG.TB_DANG_NHAP")
        self.assertIn("missing", self.data(t="khong_co")["lookup"])
        self.assertEqual(self.get("../cli.py")[0], 404)

    def test_two_tables_on_one_page(self):
        data = self.data(t="BANHANG.TB_DANG_NHAP", v="DBT.CORE_DANG_NHAP")
        self.assertEqual((data["lookup"]["start"], data["lookup"]["versus"]), (TABLE, "DBT.CORE_DANG_NHAP"))
        self.assertIn("missing", self.data(t="tb_dang_nhap", v="khong_co")["lookup"])

    def test_api(self):
        self.assertEqual(json.loads(self.get("api/search", q="tb dang")[1])[0]["id"], TABLE)
        for node in ("BANHANG.TB_DANG_NHAP", "DBT.DANG_NHAP_APP", "HADOOP.APP.THIET_BI", PACKAGE, "PROCEDURE:BANHANG.PKG_DANG_NHAP.CAP_NHAT", "BANHANG.TB_DANG_NHAP.SO_LAN_VAO", "DBT.DANG_NHAP_APP.SO_LAN_VAO"):
            self.assertIn(node.split(".")[-1], json.loads(self.get("api/explain", id=node)[1])["text"])

    def test_tables_holding_a_column(self):
        self.assertEqual(json.loads(self.get("api/columns", q="tinh")[1]), [{"name": "TINH_THANH", "tables": ["TB_KHACH", "TB_DIA_CHI"]}])
        self.assertEqual(json.loads(self.get("api/columns", q="t")[1]), [])
        held = {x["name"]: x for x in json.loads(self.get("api/holders", name="tinh_thanh")[1])}
        self.assertEqual((held["TB_KHACH"]["pk"], held["TB_DIA_CHI"]["pk"]), (["MA_KHACH"], ["MA_KHACH", "LOAI"]))
        self.assertEqual((held["TB_KHACH"]["columns"], held["TB_KHACH"]["comment"]), (["MA_KHACH", "TINH_THANH", "NGAY_MO"], "Khách hàng, mỗi khách một dòng"))
        self.assertEqual(json.loads(self.get("api/holders", name="khong_co")[1]), [])

    def test_other_sites_are_refused(self):
        self.assertEqual(self.get("api/search", {"Host": "evil.test"}, q="tb")[0], 403)
        self.assertEqual(self.get("api/search", {"Origin": "http://evil.test"}, q="tb")[0], 403)
        self.assertEqual(self.get("api/reload", data=b"")[0], 403)
        origin = {"Origin": self.server.url.rstrip("/")}
        self.assertEqual(self.get("api/reload", origin, data=b"")[0], 200)


class Purpose(unittest.TestCase):
    """What a program is for is quoted from its own comments, never made up."""

    def said(self, area, kind, text, name="P"):
        from types import SimpleNamespace
        from oragraph.picture import purpose
        return purpose(SimpleNamespace(area=area, kind=kind, text=text), name)

    def test_comment_above_the_procedure(self):
        body = "PACKAGE BODY K AS\n  -- Ghi nhat ky moi lan chay\n  PROCEDURE a IS\n  BEGIN NULL; END;\n\n  -- Gan them hop dong cho tung khach. Chay sau a.\n  PROCEDURE b(x DATE) IS\n  BEGIN NULL; END;\n  PROCEDURE c IS\n  BEGIN NULL; END;\nEND;"
        self.assertEqual(self.said("oracle", "PACKAGE", body, "A"), "Ghi nhat ky moi lan chay")
        self.assertEqual(self.said("oracle", "PACKAGE", body, "B"), "Gan them hop dong cho tung khach")
        self.assertEqual(self.said("oracle", "PACKAGE", body, "C"), "")

    def test_first_lines_of_python_and_dbt(self):
        self.assertEqual(self.said("python", "SCRIPT", '"""Chep bang tam sang Oracle. Chi tiet khac."""\nimport os\n'), "Chep bang tam sang Oracle")
        self.assertEqual(self.said("dbt", "DBT MODEL", "{{ config(materialized='table') }}\n-- Moi khach mot dong moi ngay\nSELECT 1 FROM t"), "Moi khach mot dong moi ngay")

    def test_switched_off_code_is_not_a_description(self):
        for text in ("-- SELECT a FROM b WHERE c\nSELECT 1 FROM t", "-- x = 1 and y = 2\nSELECT 1 FROM t", "-- Author: some one here\nSELECT 1 FROM t", "-- setup\nSELECT 1 FROM t"):
            self.assertEqual(self.said("dbt", "DBT MODEL", text), "", text)


class OneExportFile(unittest.TestCase):
    """Oracle handed over as source.csv: one file for every procedure."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.at = Path(tmp.name)
        lines = ["PACKAGE BODY PKG_A AS", " PROCEDURE NAP_NGAY;", " PROCEDURE NAP_THANG IS BEGIN", "  INSERT INTO S.T_THANG SELECT * FROM S.GOC;", " END;",
                 " PROCEDURE NAP_NGAY IS BEGIN", "  INSERT INTO S.T_NGAY SELECT * FROM S.GOC;", " END;", "END;"]
        (self.at / "source.csv").write_text(HEAD + "".join(f'S,PKG_A,PACKAGE BODY,{n},"{x}\n"\n' for n, x in enumerate(lines, 1)), encoding="utf-8")
        (self.at / "tables.csv").write_text("OWNER,TABLE_NAME,COMMENTS\nS,T_NGAY,Số theo ngày\n", encoding="utf-8")

    def test_procedure_in_a_package_is_found(self):
        found = Catalog([self.at]).search("nap_ngay")[0]
        self.assertEqual((found["name"], found["writes"], found["open"]), ("PKG_A.NAP_NGAY", ["T_NGAY"], "PROCEDURE:S.PKG_A.NAP_NGAY"))

    def test_table_names_the_procedure_and_its_comment(self):
        for word in ("t_ngay", "so theo ngay"):
            table = Catalog([self.at]).search(word)[0]
            self.assertEqual((table["name"], table["by"], table["comment"]), ("T_NGAY", ["PKG_A.NAP_NGAY"], "Số theo ngày"))

    def test_a_long_csv_is_still_read(self):
        with mock.patch("oragraph.catalog.MAX_FILE", 10):
            self.assertEqual(len(Catalog([self.at]).programs), 1)


if __name__ == "__main__":
    unittest.main()
