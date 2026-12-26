import shutil
import tempfile
import unittest
from pathlib import Path

from oragraph.builder import build
from oragraph.models import CROSS, InputError


class ManyDatabases(unittest.TestCase):
    HEAD = "OWNER,TABLE_NAME,COLUMN_NAME,DATA_TYPE\n"
    KEYS = "OWNER,TABLE_NAME,CONSTRAINT_NAME,CONSTRAINT_TYPE,POSITION,COLUMN_NAME,REF_OWNER,REF_TABLE,REF_COLUMN\n"

    def setUp(self):
        self.data = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data)

    def add(self, db, tables):
        (self.data / db).mkdir()
        (self.data / db / "columns.csv").write_text(
            self.HEAD + "".join(f"APP,{t},{c},NUMBER\n" for t, cs in tables.items() for c in cs.split()))
        (self.data / db / "keys.csv").write_text(
            self.KEYS + "".join(f"APP,{t},PK_{t},P,1,{cs.split()[0]},,,\n" for t, cs in tables.items()))

    def links(self):
        return {(r.child, r.parent, r.kind, CROSS in r.note) for r in build(self.data).relations}

    def test_same_names_do_not_mix_and_cross_link_is_flagged(self):
        self.add("SALES", {"CUSTOMERS": "CUSTOMER_ID", "ORDERS": "ORDER_ID CUSTOMER_ID EMPLOYEE_ID"})
        self.add("HR", {"EMPLOYEES": "EMPLOYEE_ID", "ORDERS": "ORDER_ID"})
        (self.data / "HR" / "sql").mkdir()
        (self.data / "HR" / "sql" / "q.sql").write_text("select * from orders o join employees e on o.order_id = e.employee_id")
        self.assertEqual(self.links(), {
            ("SALES.APP.ORDERS", "SALES.APP.CUSTOMERS", "guess", False),
            ("SALES.APP.ORDERS", "HR.APP.EMPLOYEES", "guess", True),
            ("HR.APP.EMPLOYEES", "HR.APP.ORDERS", "sql", False),
        })
        (self.data / "decisions.csv").write_text(
            "DECISION,CHILD,PARENT,COLUMNS\nyes,SALES.APP.ORDERS,HR.APP.EMPLOYEES,EMPLOYEE_ID=EMPLOYEE_ID\n")
        self.assertIn(("SALES.APP.ORDERS", "HR.APP.EMPLOYEES", "confirmed", True), self.links())

    def test_copies_are_not_linked(self):
        same = {"A": "A_ID", "B": "B_ID", "C": "C_ID"}
        self.add("DEV", {**same, "ORDERS": "ORDER_ID EMPLOYEE_ID"})
        self.add("PROD", {**same, "EMPLOYEES": "EMPLOYEE_ID"})
        self.assertEqual(self.links(), set())
        self.assertTrue(any("bản sao" in w for w in build(self.data).warnings))

    def test_mixed_layout_is_refused(self):
        self.add("HR", {"A": "ID"})
        (self.data / "columns.csv").write_text(self.HEAD + "S,T,C,NUMBER\n")
        with self.assertRaises(InputError):
            build(self.data)


if __name__ == "__main__":
    unittest.main()
