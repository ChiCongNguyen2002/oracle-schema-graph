"""Read the CSV and SQL files of one database."""
from __future__ import annotations

import csv
import io
import re
from collections import Counter, defaultdict
from pathlib import Path

from .dbt import SKIP_FOLDERS, add_models, is_dbt
from .ddl import ForeignKey, Schema, read_file
from .guide import SUFFIX, read_guide
from .models import CONFIRMED, Column, InputError, Relation, Table

SQL_SUFFIXES = {".sql", ".ddl", ".pks", ".pkb", ".pck", ".pls", ".plb", ".prc", ".fnc", ".trg", ".vw", ".tab", ".tps", ".tpb",
                ".syn", ".seq", ".bdy", ".spc"}
KIND_FOLDERS = {"TABLE", "VIEW", "CONSTRAINT", "REF_CONSTRAINT", "INDEX", "INDEXE", "SEQUENCE", "TRIGGER", "PROCEDURE",
                "FUNCTION", "PACKAGE", "PACKAGE_SPEC", "PACKAGE_BODY", "PACKAGE_BODIE", "TYPE", "TYPE_SPEC", "TYPE_BODY",
                "SYNONYM", "PUBLIC_SYNONYM", "MATERIALIZED_VIEW", "MATERIALIZED_VIEW_LOG", "COMMENT", "GRANT", "DATABASE_LINK",
                "DATA", "TABLE_DATA", "SQL", "DDL", "SCRIPT", "QUERIE", "QUERY"}
CREATE_OWNER = re.compile(r'^\s*CREATE\s+TABLE\s+"([^"]+)"\."', re.I | re.M)


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    encodings = ["utf-16"] if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ["utf-8-sig", "cp1258", "latin-1"]
    for encoding in encodings:
        try:
            return raw.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")  # files saved on Windows
        except UnicodeDecodeError:
            continue
    raise InputError(f"Không đọc được bảng mã của file {path}")


def read_csv(path: Path, required: list[str]) -> list[dict[str, str]]:
    return list(csv_rows(path, required))


def csv_rows(path: Path, required: list[str]):
    """One row at a time: the code of a whole schema is a very long file."""
    text = read_text(path)
    csv.field_size_limit(2**31 - 1)
    header = text.lstrip().split("\n", 1)[0]
    delimiter = max(",;\t|", key=header.count)
    reader = csv.reader(io.StringIO(text.lstrip(), newline=""), delimiter=delimiter)
    names = [n.strip().upper() for n in next(reader, [])]
    missing = [n for n in required if n not in names]
    if missing:
        raise InputError(f"{path.name} thiếu cột: {', '.join(missing)}. Đang có: {', '.join(names) or '(trống)'}")
    for number, values in enumerate(reader, 2):
        if not any(v.strip() for v in values):
            continue
        if len(values) != len(names):
            raise InputError(f"{path.name}, bản ghi {number}: có {len(values)} ô, cần {len(names)}")
        yield dict(zip(names, values))


def load_columns(path: Path, schema: Schema) -> None:
    for row in read_csv(path, ["OWNER", "TABLE_NAME", "COLUMN_NAME", "DATA_TYPE"]):
        table = Table(row["OWNER"].strip(), row["TABLE_NAME"].strip())
        table = schema.tables.setdefault(f"{table.owner}.{table.name}", table)
        kind = row.get("OBJECT_TYPE", "").strip()
        if kind and kind != "TABLE":
            table.kind = kind
        name = row["COLUMN_NAME"].strip()
        table.columns[name] = Column(
            name, row["DATA_TYPE"].strip(), row.get("NULLABLE", "Y").strip() != "N",
            " ".join(row.get("COMMENTS", "").split()),
        )


def load_keys(path: Path, schema: Schema) -> None:
    groups: dict[tuple, list[dict[str, str]]] = defaultdict(list)
    required = ["OWNER", "TABLE_NAME", "CONSTRAINT_NAME", "CONSTRAINT_TYPE", "POSITION",
                "COLUMN_NAME", "REF_OWNER", "REF_TABLE", "REF_COLUMN"]
    for row in read_csv(path, required):
        row = {k: v.strip() for k, v in row.items()}
        groups[row["OWNER"], row["CONSTRAINT_NAME"]].append(row)
    for (_, constraint), rows in groups.items():
        rows.sort(key=lambda r: float(r["POSITION"] or 0))
        first = rows[0]
        table_id = f"{first['OWNER']}.{first['TABLE_NAME']}"
        columns = tuple(r["COLUMN_NAME"] for r in rows)
        if first["CONSTRAINT_TYPE"] in ("P", "U"):
            schema.keys.append((table_id, first["CONSTRAINT_TYPE"], columns))
        elif first["CONSTRAINT_TYPE"] == "R":
            parent = f"{first['REF_OWNER']}.{first['REF_TABLE']}" if first["REF_TABLE"] else ""
            schema.foreign_keys.append(ForeignKey(table_id, columns, parent, tuple(r["REF_COLUMN"] for r in rows), constraint,
                                                  first.get("STATUS", "") == "DISABLED"))


def load_views(path: Path, schema: Schema) -> int:
    cut = 0
    for row in read_csv(path, ["OWNER", "VIEW_NAME", "TEXT"]):
        length = row.get("TEXT_LENGTH", "").strip()
        cut += length.isdigit() and int(length) > 4000
        schema.add_object(row["OWNER"].strip(), row["VIEW_NAME"].strip(), "VIEW", row["TEXT"])
    return cut


def load_source(path: Path, schema: Schema) -> None:
    parts: dict[tuple, list[tuple[float, str]]] = defaultdict(list)
    for row in csv_rows(path, ["OWNER", "NAME", "TYPE", "LINE", "TEXT"]):
        parts[row["OWNER"].strip(), row["TYPE"].strip(), row["NAME"].strip()].append((float(row["LINE"]), row["TEXT"]))
    for (owner, kind, name), lines in parts.items():
        text = "\n".join(t.rstrip("\r\n") for _, t in sorted(lines, key=lambda x: x[0]))
        schema.add_object(owner, name, kind, text)


def sql_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.suffix.lower() in SQL_SUFFIXES and p.is_file())


def is_kind_folder(name: str) -> bool:
    """TABLES, VIEWS, PACKAGE_BODY...: folders made by SQL Developer, not a schema or database name."""
    name = re.sub(r"[ _-]+", "_", name.upper())
    return name.rstrip("S") in KIND_FOLDERS or name in KIND_FOLDERS


def load_folder(folder: Path, files: list[Path], name: str) -> tuple[Schema, list[str]]:
    """Read one database: every known CSV and SQL file under the folder, or just the given files."""
    schema, warnings = Schema(), []
    if folder.is_dir():
        found = {part: sorted(folder.rglob(f"{part}.csv")) for part in ("columns", "keys", "views", "source")}
        for path in found["columns"]:
            load_columns(path, schema)
        for path in found["keys"]:
            load_keys(path, schema)
        if found["columns"] and not found["keys"]:
            warnings.append("Không có keys.csv: mất khoá chính và khoá ngoại, kết quả sẽ yếu.")
        cut = sum(load_views(path, schema) for path in found["views"])
        if cut:
            warnings.append(f"{cut} view dài hơn 4000 ký tự bị cắt, có thể thiếu liên kết.")
        for path in found["source"]:
            load_source(path, schema)
    texts = [(path, read_text(path)) for path in files]
    sources = [path for path, text in texts if is_dbt(text) and not SKIP_FOLDERS & set(path.parts[len(folder.parts):])]
    models = {path.stem: text for path, text in texts if path in sources}
    if models:
        texts = [(path, text) for path, text in texts
                 if not is_dbt(text) and not SKIP_FOLDERS & set(path.parts[len(folder.parts):])]
        warnings += add_models(schema, models, name)
        warnings += add_guides(schema, sources)
    owners = Counter(m for _, text in texts for m in CREATE_OWNER.findall(text))
    usual = owners.most_common(1)[0][0] if owners else ""
    for path, text in texts:
        inside = path.relative_to(folder).parts[:-1] if folder in path.parents else ()
        own = next((p for p in reversed(inside) if not is_kind_folder(p)), "")
        own = re.sub(r"[^\w$#]", "_", own).upper()
        owner = own if own in owners else usual or own or re.sub(r"[^\w$#]", "_", name or "MAIN").upper()
        read_file(schema, text, owner, "file " + (path.relative_to(folder).as_posix() if inside else path.name))
    schema.finish()
    return schema, warnings


def add_guides(schema: Schema, paths: list[Path]) -> list[str]:
    """Attach <model>.guide.json, the optional story written by a person."""
    warnings, models = [], {m["name"]: m for m in schema.pipelines}
    for path in paths:
        source, model = path.with_name(path.stem + SUFFIX), models.get(path.stem)
        if not model or not source.is_file():
            continue
        try:
            model["guide"] = read_guide(read_text(source), [s["name"] for s in model["steps"]], model["sql"])
        except ValueError as error:
            warnings.append(f"Bỏ qua {source.name}: {error}.")
    return warnings


def load_decisions(folder: Path, tables: dict[str, Table]) -> tuple[dict, list[str]]:
    path = folder / "decisions.csv"
    decisions, warnings = {}, []
    if not path.exists():
        return decisions, warnings
    for number, row in enumerate(read_csv(path, ["DECISION", "CHILD", "PARENT", "COLUMNS"]), 2):
        answer = row["DECISION"].strip().lower()
        if not answer:
            continue
        if answer not in ("yes", "no"):
            raise InputError(f"decisions.csv, bản ghi {number}: DECISION phải là yes hoặc no, đang là {answer!r}")
        child, parent = row["CHILD"].strip(), row["PARENT"].strip()
        pairs = tuple(tuple(x.strip() for x in part.split("=", 1)) for part in row["COLUMNS"].split("&"))
        valid = child in tables and parent in tables and all(
            len(p) == 2 and p[0] in tables[child].columns and p[1] in tables[parent].columns for p in pairs)
        if not valid:
            warnings.append(f"decisions.csv, bản ghi {number}: bảng hoặc cột không tồn tại, đã bỏ qua.")
            continue
        relation = Relation(child, parent, pairs, CONFIRMED, {"decisions.csv"})
        decisions[relation.key] = (answer, relation)
    return decisions, warnings
