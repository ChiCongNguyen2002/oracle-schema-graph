"""The data-dictionary queries, with schema names filled in."""
from __future__ import annotations

import re
from pathlib import Path

from .models import InputError

FOLDER = Path(__file__).with_name("sql")
PARTS = {"columns": "01_columns.sql", "keys": "02_keys.sql", "views": "03_views.sql", "source": "04_source.sql", "jobs": "05_jobs.sql", "tables": "06_tables.sql"}
SCHEMA_LIST = "00_schemas.sql"
# Schemas that come with Oracle. A fixed list, because ALL_USERS.ORACLE_MAINTAINED does not exist before 12c.
SYSTEM = """SYS SYSTEM PUBLIC XDB MDSYS MDDATA CTXSYS WMSYS OUTLN DBSNMP ORDSYS ORDDATA ORDPLUGINS SI_INFORMTN_SCHEMA OLAPSYS LBACSYS
DVSYS DVF GSMADMIN_INTERNAL APPQOSSYS AUDSYS OJVMSYS EXFSYS SYSMAN DBSFWUSER REMOTE_SCHEDULER_AGENT ORACLE_OCM FLOWS_FILES""".split()


def filled_query(part: str, schemas: list[str], dba: bool = False) -> str:
    if not all(re.fullmatch(r"[A-Za-z][\w$#]*", s) for s in schemas):
        raise InputError("Tên schema không hợp lệ. Chỉ dùng chữ, số, _, $ và #.")
    names = ", ".join(f"'{s.upper()}'" for s in schemas or SYSTEM)
    text = (FOLDER / PARTS[part]).read_text(encoding="utf-8")
    if dba:
        text = re.sub(r"\ball_(?=\w)", "dba_", text)
    if not schemas:
        text = text.replace("IN ('TEN_SCHEMA')", "NOT IN ('TEN_SCHEMA')").replace("-- Thay TEN_SCHEMA bằng tên schema thật, viết hoa. Nhiều schema: IN ('A', 'B')\n", "")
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
