"""The data-dictionary queries, with schema names filled in."""
from __future__ import annotations

import re
from pathlib import Path

from .models import InputError

FOLDER = Path(__file__).with_name("sql")
PARTS = {"columns": "01_columns.sql", "keys": "02_keys.sql", "views": "03_views.sql", "source": "04_source.sql", "jobs": "05_jobs.sql", "tables": "06_tables.sql"}
SCHEMA_LIST = "00_schemas.sql"


def filled_query(part: str, schemas: list[str], dba: bool = False) -> str:
    if not schemas or not all(re.fullmatch(r"[A-Za-z][\w$#]*", s) for s in schemas):
        raise InputError("Tên schema không hợp lệ. Chỉ dùng chữ, số, _, $ và #.")
    names = ", ".join(f"'{s.upper()}'" for s in schemas)
    text = (FOLDER / PARTS[part]).read_text(encoding="utf-8")
    if dba:
        text = re.sub(r"\ball_(?=\w)", "dba_", text)
    return text.replace("'TEN_SCHEMA'", names)


def write_queries(schemas: list[str], out: Path, dba: bool = False) -> list[Path]:
    texts = {name: filled_query(part, schemas, dba) for part, name in PARTS.items()}
    texts[SCHEMA_LIST] = (FOLDER / SCHEMA_LIST).read_text(encoding="utf-8")
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, text in sorted(texts.items()):
        paths.append(out / name)
        paths[-1].write_text(text, encoding="utf-8")
    return paths
