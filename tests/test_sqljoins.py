import unittest

from oragraph.models import SQL, Column, Relation, Table
from oragraph.sqljoins import extract_joins, table_finder


def make(**spec):
    tables = {}
    for name, columns in spec.items():
        table = Table("S", name)
        for column in columns.split():
            table.columns[column] = Column(column, "NUMBER", True, "")
        table.pk = (columns.split()[0],)
        tables[table.id] = table
    return tables


TABLES = make(A="ID B_ID X", B="ID C_ID X", C="ID Y")


def joins(sql):
    found = extract_joins(sql, table_finder(TABLES), "S")
    return {Relation(a, b, p, SQL).key for a, b, p in found}


def rel(child, parent, *pairs):
    return Relation(f"S.{child}", f"S.{parent}", tuple(tuple(p.split("=")) for p in pairs), SQL).key


AB = rel("A", "B", "B_ID=ID")


class Joins(unittest.TestCase):
    def test_found(self):
        cases = {
            "ansi": "select * from a join b on a.b_id = b.id",
            "alias": "select * from a x left join s.b y on y.id = x.b_id",
            "comma": "select * from a, b where a.b_id = b.id",
            "outer (+)": "select * from a, b where a.b_id = b.id (+)",
            "nested parens": "select * from (a join b on (a.b_id = b.id))",
            "correlated": "select * from a x where exists (select 1 from b where b.id = x.b_id)",
            "unqualified": "select * from a, b where b_id = b.id",
            "comments and strings": "select 'from c;' /* ; */ from a -- where\n join b on a.b_id = b.id and a.x = 'b.x'",
            "q quote": "select q'[it's; (]' from a join b on a.b_id = b.id",
            "merge": "merge into a t using b s on (t.b_id = s.id) when matched then update set t.x = s.x",
            "plsql": "begin v := 1; for r in (select * from a, b where a.b_id = b.id) loop null; end loop; end;",
            "function comma": "select nvl(a.x, 0), a.id from a join b on a.b_id = b.id where nvl(a.x, b.x) = 1",
            "subquery beside table": "select * from (select * from c) q, a, b where a.b_id = b.id",
        }
        for name, sql in cases.items():
            with self.subTest(name):
                self.assertEqual(joins(sql), {AB})

    def test_not_a_join(self):
        cases = {
            "cte hides table": "with b as (select * from c) select * from a join b on a.b_id = b.id",
            "subquery alias": "select * from a join (select id from b) z on a.b_id = z.id",
            "arithmetic": "select * from a, b where a.b_id = b.id + 1",
            "function": "select * from a, b where a.b_id = nvl(b.id, 0)",
            "update set": "update a set a.x = (select b.x from b)",
            "db link": "select * from a join b@remote on a.b_id = b.id",
            "unknown column": "select * from a, b where a.nope = b.id",
            "in string": "select 'a.b_id = b.id' from a, b",
            "other statement": "select * from a; select * from c where a.b_id = b.id",
        }
        for name, sql in cases.items():
            with self.subTest(name):
                self.assertEqual(joins(sql), set())

    def test_union_keeps_aliases_apart(self):
        sql = "select 1 from a t join b u on t.b_id = u.id union all select 1 from b t join c u on t.c_id = u.id"
        self.assertEqual(joins(sql), {AB, rel("B", "C", "C_ID=ID")})

    def test_composite_and_using(self):
        self.assertEqual(joins("select * from a join b on a.b_id = b.id and a.x = b.x"), {rel("A", "B", "B_ID=ID", "X=X")})
        self.assertEqual(joins("select * from a join b using (x)"), {rel("A", "B", "X=X")})

    def test_garbage_does_not_crash(self):
        for sql in ["", ")))(((", "from", "from a,", "select * from a join", "'", "a.=b", "using(", "from (("]:
            with self.subTest(sql):
                self.assertEqual(joins(sql), set())


if __name__ == "__main__":
    unittest.main()
