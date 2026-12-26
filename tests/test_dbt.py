import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from oragraph.builder import build
from oragraph.dbt import Project, mask
from oragraph.render import to_json

LOGIN = """{{ config(materialized='incremental') }}
WITH a AS (SELECT user_id AS id_user, CAST(t AS timestamp) AS t, ma_may FROM {{ ref('stg_access') }}),
u AS (SELECT id_user AS source_id, t, 'daily' AS loai_ky FROM a UNION ALL SELECT a.id_user, a.t, 'weekly' FROM a),
d AS (SELECT user_id, MAX(t) AS t_max FROM {{ source('app', 'devices') }} GROUP BY user_id)
SELECT log.source_id, log.t, log.loai_ky, COALESCE(d.t_max, log.t) AS t_last
FROM u AS log LEFT JOIN d ON log.source_id = d.user_id AND TO_DATE(d.t_max) = TO_DATE(log.t)
{% if is_incremental() %}
WHERE log.t >= {{ var('start_date') }}
{% else %}
WHERE log.t >= '20240101'
{% endif %}
"""
FINAL = """WITH f AS (SELECT h.source_id AS id_user, COUNT(*) AS cnt, MAX(o.nope) AS nope
FROM {{ ref('int_login') }} h INNER JOIN {{ ref('stg_offer') }} AS o ON CAST(o.ma_khach AS string) = h.source_id
LEFT JOIN {{ ref('int_login') }} AS x ON x.missing = o.ma_khach GROUP BY h.source_id)
SELECT * FROM f
"""


class DbtTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        (folder / "a_final.sql").write_text(FINAL, encoding="utf-8")
        (folder / "int_login.sql").write_text(LOGIN, encoding="utf-8")
        (folder / "target").mkdir()
        (folder / "target" / "int_login.sql").write_text("select 1 from {{ ref('old') }}", encoding="utf-8")
        self.model = build(folder)
        self.links = {(r.kind, r.child[4:], r.parent[4:], r.pairs) for r in self.model.relations}

    def test_guide(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "int_login.sql").write_text(LOGIN, encoding="utf-8")
            names = [s["name"] for s in build(folder).pipelines[0]["steps"]]
            table = {"name": "a", "columns": ["t"], "rows": [["08:00"], [None]], "gone": [1]}
            guide = {"title": "T", "summary": "S", "labels": {"T": "Gio"}, "sql_sha256": "old",
                     "chapters": [{"title": "C", "text": "x", "steps": names, "before": [table], "after": table}]}

            def read(**change):
                (folder / "int_login.guide.json").write_text(json.dumps({**guide, **change}), encoding="utf-8")
                model = build(folder)
                self.assertNotIn("08:00", json.dumps(to_json(model)))
                return model.pipelines[0].get("guide"), " ".join(model.warnings)
            told, warnings = read()
            self.assertTrue(told["stale"])
            self.assertEqual(told["labels"], {"t": "Gio"})
            self.assertEqual(told["chapters"][0]["before"][0]["rows"], [["08:00"], [None]])
            self.assertNotIn("guide.json", warnings)
            fresh = hashlib.sha256(" ".join(LOGIN.split()).encode()).hexdigest()
            self.assertFalse(read(sql_sha256=fresh)[0]["stale"])
            told, warnings = read(chapters=[], steps={names[0]: {"title": "A", "text": "b"}})
            self.assertEqual(told["steps"][names[0]]["title"], "A")
            bad = {**table, "rows": [["1", "2"]]}
            for change in ({"chapters": [{**guide["chapters"][0], "steps": names[1:]}]}, {"title": 5}, {"chapters": 3},
                           {"steps": {"khong_co": {"title": "A", "text": "b"}}},
                           {"labels": []}, {"chapters": [{**guide["chapters"][0], "after": bad}]},
                           {"chapters": [{"title": "C"}]}):
                told, warnings = read(**change)
                self.assertIsNone(told)
                self.assertIn("int_login.guide.json", warnings)

    def test_columns(self):
        tables = self.model.tables
        self.assertEqual(list(tables["DBT.INT_LOGIN"].columns), ["SOURCE_ID", "T", "LOAI_KY", "T_LAST"])
        self.assertEqual(list(tables["DBT.A_FINAL"].columns), ["ID_USER", "CNT", "NOPE"])
        self.assertEqual(set(tables["DBT.STG_ACCESS"].columns), {"USER_ID", "T", "MA_MAY"})
        self.assertNotIn("DBT.OLD", tables)

    def test_joins_go_through_ctes_and_an_alias_named_like_a_keyword(self):
        self.assertIn(("sql", "DEVICES", "STG_ACCESS", (("USER_ID", "USER_ID"),)), self.links)
        self.assertIn(("sql", "INT_LOGIN", "STG_OFFER", (("SOURCE_ID", "MA_KHACH"),)), self.links)

    def test_flow_and_reads(self):
        self.assertIn(("flow", "A_FINAL", "INT_LOGIN", (("ID_USER", "SOURCE_ID"),)), self.links)
        reads = {o.name: o.reads for o in self.model.objects}
        self.assertEqual(reads["INT_LOGIN"], {"DBT.STG_ACCESS", "DBT.DEVICES"})

    def test_unknown_column_is_reported(self):
        self.assertTrue(any("missing" in w and "int_login" in w for w in self.model.warnings), self.model.warnings)

    def steps(self, model):
        found = next(p for p in self.model.pipelines if p["name"] == model)
        return found, {s["name"]: s for s in found["steps"]}

    def test_steps_follow_the_ctes(self):
        login, steps = self.steps("int_login")
        self.assertEqual(list(steps), ["a", "u", "d", "kết quả"])
        self.assertEqual(login["result"], "DBT.INT_LOGIN#kết quả")
        final = steps["kết quả"]["arms"][0]
        self.assertEqual([(i["join"], i["name"]) for i in final["inputs"]], [("FROM", "u"), ("LEFT JOIN", "d")])
        self.assertEqual(final["inputs"][1]["on"], ["log.source_id = d.user_id", "TO_DATE(d.t_max) = TO_DATE(log.t)"])
        self.assertEqual(final["where"], ["log.t >= {start_date}"])
        self.assertTrue(steps["kết quả"]["branch"])
        self.assertIn("{% else %}", steps["kết quả"]["sql"])
        self.assertEqual([a["operator"] for a in steps["u"]["arms"]], ["", "UNION ALL"])
        self.assertEqual(steps["a"]["line"], 2)

    def test_last_select_star_is_not_a_step(self):
        final, steps = self.steps("a_final")
        self.assertEqual((list(steps), final["result"]), (["f"], "DBT.A_FINAL#f"))
        count = next(c for c in steps["f"]["columns"] if c["name"] == "CNT")
        self.assertIn(["DBT.INT_LOGIN", "#rows"], count["uses"])

    def test_join_that_may_repeat_rows(self):
        text = """WITH s AS (SELECT id, day, session, COUNT(*) AS n FROM {{ ref('ev') }} GROUP BY id, day, session)
        SELECT x.id, s.n, y.n AS n2 FROM {{ ref('x') }} x
        LEFT JOIN s ON x.id = s.id AND x.day = s.day
        LEFT JOIN s AS y ON y.id = x.id AND y.day = x.day AND y.session = 1"""
        project = Project({"m": text})
        inputs = project.pipelines["M"]["steps"][-1]["arms"][0]["inputs"]
        self.assertEqual([i["extra"] for i in inputs], [[], ["SESSION"], []])

    def test_star_and_subqueries(self):
        project = Project({
            "stg": "with source as (select * from {{ source('a', 'raw') }}), r as (select id, v as x from source) "
                   "select * from r",
            "m": """select t.id from (select id, x from {{ ref('stg') }}) t
                    where t.x between 1 and 5 and t.id in (select id from {{ ref('ok') }}) or t.id = 1"""})
        self.assertEqual(set(project.tables["RAW"].columns), {"ID", "V"})
        self.assertEqual(project.results["M"].items["ID"].origin, ("STG", "ID"))
        arm = project.pipelines["M"]["steps"][-1]["arms"][0]
        self.assertEqual(len(arm["where"]), 1)
        self.assertEqual([i["join"] for i in arm["inputs"]], ["FROM", "TRONG ĐIỀU KIỆN"])
        self.assertIn("OK", project.reads["M"])

    def test_code_stays_out_of_the_output_folder(self):
        self.assertNotIn("pipelines", to_json(self.model))
        self.assertIn("pipelines", to_json(self.model, source=True))

    def test_formula_is_kept_as_written(self):
        text = ("SELECT\n    CASE\n        WHEN a = 1 THEN 'x' -- first\n        ELSE {{ var('other') }}\n"
                "    END AS c, a FROM {{ ref('t') }}")
        both = text + "\nUNION ALL SELECT MAX(b) AS c, a FROM {{ ref('t') }}"
        written = "CASE\n    WHEN a = 1 THEN 'x' -- first\n    ELSE {{ var('other') }}\nEND"
        columns = [Project({"m": x}).pipelines["M"]["steps"][-1]["columns"] for x in (text, both)]
        self.assertEqual(columns[0][0]["code"], [written])
        self.assertNotIn("code", columns[0][1])
        self.assertEqual(columns[1][0]["code"], [written, "MAX(b)"])

    def test_mask_keeps_one_branch_and_every_position(self):
        text, _ = mask(LOGIN)
        self.assertEqual(len(text), len(LOGIN))
        self.assertEqual(text.count("WHERE"), 1)
        self.assertNotIn("{", text)


if __name__ == "__main__":
    unittest.main()
