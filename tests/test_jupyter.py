import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from oragraph.jupyter import export
from oragraph.loader import read_csv
from oragraph.models import InputError
from oragraph.queries import PARTS


class FakeCursor:
    description = [("OWNER",), ("TEXT",)]

    def __init__(self, log):
        self.log = log

    def execute(self, sql):
        self.log.append(sql)

    def __iter__(self):
        return iter([("S", "a,\n'b'"), ("S", None)])

    def close(self):
        pass


class JupyterExport(unittest.TestCase):
    def test_export(self):
        log = []
        conn = type("Conn", (), {"cursor": lambda self: FakeCursor(log)})()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            export(conn, ["hr", "SALES"], tmp, parts=list(PARTS))
            rows = read_csv(Path(tmp) / "views.csv", ["OWNER", "TEXT"])
            with self.assertRaises(InputError):
                export(conn, ["x' OR 1=1"], tmp)
        self.assertEqual(rows, [{"OWNER": "S", "TEXT": "a,\n'b'"}, {"OWNER": "S", "TEXT": ""}])
        self.assertEqual(len(log), 4)
        for sql in log:
            self.assertTrue(sql.startswith("SELECT"))
            self.assertIn("IN ('HR', 'SALES')", sql)
            self.assertNotIn(";", sql)
            self.assertNotIn("TEN_SCHEMA", sql)


if __name__ == "__main__":
    unittest.main()
