"""Optional: export the CSV files from a notebook, over an Oracle connection you already have.

    from oragraph.jupyter import export
    export(conn, ["TEN_SCHEMA"], "data")

Nothing else in this package imports this module. It runs only the SELECT statements in sql/.
"""
from __future__ import annotations

import csv
from pathlib import Path

from .queries import filled_query


def export(conn, schemas, folder="data", parts=("columns", "keys")) -> None:
    """Add "views" and "source" to parts to find relations in existing SQL."""
    schemas = [schemas] if isinstance(schemas, str) else list(schemas)
    folder = Path(folder)
    for part in parts:
        lines = filled_query(part, schemas).splitlines()
        sql = "\n".join(line for line in lines if not line.startswith("--")).strip().rstrip(";")
        folder.mkdir(parents=True, exist_ok=True)
        cursor = conn.cursor()
        try:
            cursor.execute(sql)
            count = 0
            with (folder / f"{part}.csv").open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow([d[0] for d in cursor.description])
                for row in cursor:
                    writer.writerow(["" if v is None else v for v in row])
                    count += 1
        finally:
            cursor.close()
        print(f"{part}.csv: {count} dòng")
