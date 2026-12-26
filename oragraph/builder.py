"""Turn an input folder into one model."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .dbt import MODEL, OWNER, PROJECT_FOLDERS
from .ddl import Reader, Schema
from .infer import find_copies, guess_relations
from .loader import is_kind_folder, load_decisions, load_folder, read_text, sql_files
from .models import CONFIRMED, CROSS, FK, FLOW, GUESS, LINKED, SQL, DbObject, InputError, Model, Relation, Table
from .oracle import filled_tables, read_oracle
from .sqljoins import extract_joins, orient, table_finder, tokenize

WHOLE_EXPORT = re.compile(r"^\s*CREATE\s+(?:GLOBAL\s+TEMPORARY\s+)?TABLE\b", re.I | re.M)
WRITES = {"INSERT": "INTO", "MERGE": "INTO", "DELETE": "FROM", "UPDATE": ""}


@dataclass
class Database:
    name: str
    schema: Schema
    find: Callable = None


def find_databases(folder: Path) -> list[tuple[Path, list[Path], str]]:
    """One subfolder per database, or one full export file per database, or the folder itself."""
    if not folder.is_dir():
        raise InputError(f"Không thấy thư mục {folder}.")
    if any((folder / name).is_dir() for name in PROJECT_FOLDERS):
        return [(folder, sql_files(folder), "")]  # a dbt project
    children = [p for p in sorted(folder.iterdir()) if p.is_dir() and not p.name.startswith(".") and not is_kind_folder(p.name)
                and (sql_files(p) or any(p.rglob("columns.csv")))]
    top = [p for p in sql_files(folder) if p.parent == folder]
    exports = [p for p in top if len(WHOLE_EXPORT.findall(read_text(p))) > 1] if children or len(top) > 1 else []
    if not children and len(exports) < 2:
        return [(folder, sql_files(folder), "")]
    if (folder / "columns.csv").exists():
        raise InputError(f"{folder} vừa có columns.csv vừa có database khác. Chuyển hết file CSV vào thư mục con.")
    found = [(p, sql_files(p), p.name) for p in children] + [(p, [p], p.stem) for p in exports]
    found = [(path, files, re.sub(r"[^\w$#-]", "_", name)) for path, files, name in found]
    if len({name.upper() for _, _, name in found}) != len(found):
        raise InputError("Có hai database trùng tên.")
    return found


def alike(copies) -> list[list[str]]:
    """Databases that are copies of each other, one list for each family instead of one line for each pair."""
    families: list[set[str]] = []
    for pair in copies:
        near = [f for f in families if f & set(pair)]
        families = [f for f in families if f not in near] + [set(pair).union(*near)]
    return sorted(sorted(f) for f in families)


def remote_finder(databases: list[Database], here: Database, guessed: set[str], by_name: dict[str, list[Table]]):
    """Resolve TABLE@LINK. The link name rarely equals the folder name, so fall back to the only database with that table."""
    names = {db.name.upper() for db in databases if db is not here and db.name}

    def find(parts: list[str], link: str) -> Table | None:
        hits = [t for t in by_name.get(parts[-1], []) if t.db != here.name and (len(parts) == 1 or t.owner == parts[-2])]
        # DB10 is not DB1: the whole name counts first, then the longest name inside the link.
        exact = link.upper().split(".")[0]
        if exact in names:
            hits = [t for t in hits if t.db.upper() == exact]
        longest = max((len(n) for n in names if n in link.upper()), default=0)
        named = [t for t in hits if t.db.upper() in link.upper() and len(t.db) == longest]
        if len(named) == 1:
            return named[0]
        if len(hits) == 1 and not named:
            guessed.add(f"Db link {link} trong {here.name} được hiểu là trỏ tới {hits[0].db}, vì chỉ ở đó có {hits[0].name}.")
            return hits[0]
        return None
    return find


def written_tables(tokens: list, find, owner: str) -> set[str]:
    found = set()
    for i, (kind, word) in enumerate(tokens):
        if kind != "word" or word not in WRITES:
            continue
        reader = Reader(tokens)
        reader.at = i + 1
        if WRITES[word] and not reader.take(WRITES[word]) and word != "DELETE":
            continue
        parts, link = reader.name(), ""
        if parts and reader.op("@"):
            reader.at += 1
            link = ".".join(reader.name())
        table = find(parts, owner, link) if parts else None
        if table:
            found.add(table.id)
    return found


def called_objects(tokens: list, by_name: dict[str, DbObject], this: DbObject) -> set[str]:
    found, i = set(), 0
    while i < len(tokens):
        if tokens[i][0] not in ("word", "quoted"):
            i += 1
            continue
        reader = Reader(tokens)
        reader.at = i
        parts = reader.name()
        i = max(reader.at, i + 1)
        hit = by_name.get(".".join(parts[:2])) if len(parts) > 1 else None
        if hit is None and (len(parts) > 1 or reader.op("(") or reader.op(";")):
            hit = by_name.get(f"{this.owner}.{parts[0]}")
        if hit and hit is not this:
            found.add(hit.id)
    return found


def read_code(db: Database, everything: dict[str, Table]) -> list[Relation]:
    """Joins inside views, procedures and saved queries, and what each object reads, writes and calls."""
    relations = []

    def joins(label: str, owner: str, tokens: list, find) -> None:
        for a, b, pairs in extract_joins(tokens, find, owner):
            relations.append(Relation(*orient(everything, a, b, pairs), SQL, {label}))

    callable_names = {f"{o.owner}.{o.name}": o for o in db.schema.objects.values()
                      if o.kind in ("PROCEDURE", "FUNCTION", "PACKAGE")}
    for a, b, pairs, kind, label, note in db.schema.links:
        a, b = (db.schema.tables[f"{OWNER}.{name}"].id for name in (a, b))
        ends = (a, b, pairs) if kind == FLOW else orient(everything, a, b, pairs)
        relations.append(Relation(*ends, kind, {label}, note))
    for obj in db.schema.objects.values():
        if obj.kind == MODEL:
            obj.reads = {db.schema.tables[f"{OWNER}.{name}"].id for name in db.schema.dbt_reads[obj.name]}
            continue
        if obj.kind in ("SEQUENCE", "SYNONYM") or re.search(r"\bwrapped\b", obj.text[:300], re.I):
            continue
        tokens, reads = tokenize(obj.text), set()

        def find(*args, reads=reads):
            table = db.find(*args)
            if table:
                reads.add(table.id)
            return table

        joins(f"{obj.kind.lower()} {obj.owner}.{obj.name}", obj.owner, tokens, find)
        if obj.kind == "TRIGGER" and ("word", "ON") in tokens:
            reader = Reader(tokens)
            reader.at = tokens.index(("word", "ON")) + 1
            find(reader.name(), obj.owner)
        obj.writes = written_tables(tokens, db.find, obj.owner)
        own = {obj.path}
        obj.reads = reads - obj.writes - own
        obj.calls = called_objects(tokens, callable_names, obj)
    for label, owner, text in db.schema.queries:
        joins(label, owner, tokenize(text), db.find)
    return relations


def foreign_keys(db: Database, databases: list[Database]) -> tuple[list[Relation], list[str]]:
    relations, outside, same = [], set(), set()
    for key in db.schema.foreign_keys:
        child = db.schema.tables.get(key.child)
        if child is None:
            continue
        parent = db.schema.tables.get(key.parent)
        if parent is None:
            # A foreign key never leaves its database, so a match elsewhere means one database split over two folders.
            hits = [d.schema.tables[key.parent] for d in databases if key.parent in d.schema.tables]
            if len(hits) != 1:
                outside.add(key.parent or f"(không có quyền xem, từ {child.id})")
                continue
            parent = hits[0]
            same.add(parent.db)
        columns = key.parent_columns or parent.pk
        if len(columns) != len(key.columns):
            continue
        relations.append(Relation(child.id, parent.id, tuple(zip(key.columns, columns)), FK,
                                  {f"constraint {key.name}" if key.name else "khoá ngoại"},
                                  "khoá ngoại đang bị tắt" if key.disabled else ""))
    warnings = [f"Có khoá ngoại sang {name}: hai thư mục này là cùng một database." for name in sorted(same)]
    if outside:
        warnings.append(f"{len(outside)} bảng được khoá ngoại trỏ tới nhưng không có trong dữ liệu: "
                        + ", ".join(sorted(outside)[:10]))
    return relations, warnings


def build(folder: Path) -> Model:
    loaded, warnings = [], []
    for path, files, name in find_databases(folder):
        schema, more = load_folder(path, files, name)
        for item in [*schema.tables.values(), *schema.objects.values()]:
            item.db = name
        if not schema.tables:
            more.append("không có bảng nào.")
        warnings += [f"[{name}] {w}" if name else w for w in more]
        loaded.append(Database(name, schema))
    if not any(db.schema.tables for db in loaded):
        raise InputError(f"Không thấy bảng nào trong {folder}. Cần file .sql xuất từ Tools > Database Export của SQL Developer, "
                         "hoặc columns.csv.")
    return assemble(loaded, warnings, folder)


def assemble(loaded: list[Database], warnings: list[str], folder: Path | None = None, guesses: bool = True) -> Model:
    """Connect what was read from each database."""
    tables, merged = {t.id: t for db in loaded for t in db.schema.tables.values()}, {}
    guessed: set[str] = set()
    by_name: dict[str, list[Table]] = {}
    for table in tables.values():
        by_name.setdefault(table.name, []).append(table)
    for db in loaded:
        db.find = table_finder(db.schema.tables, db.schema.synonyms, remote_finder(loaded, db, guessed, by_name))
    readers = [r for r in (read_oracle(db.schema, db.name, db.find, tables) for db in loaded) if r]
    warnings += [f"[{r.db}] {w}" if r.db else w for r in readers for w in r.warnings]
    for db in loaded:
        found, more = foreign_keys(db, loaded)
        warnings += [f"[{db.name}] {w}" if db.name else w for w in more]
        for relation in [*found, *read_code(db, tables)]:
            merged.setdefault(relation.key, relation).evidence.update(relation.evidence)
    warnings += sorted(guessed)
    databases = [{t.id: t for t in db.schema.tables.values()} for db in loaded if db.schema.tables]

    decisions, more = load_decisions(folder, tables) if folder else ({}, [])
    warnings += more
    for key, (answer, relation) in decisions.items():
        existing = merged.get(key)
        if answer == "yes":
            if existing is None:
                merged[key] = relation
            elif existing.kind != FK:
                existing.kind = CONFIRMED
        elif existing is not None:
            if existing.kind == FK:
                warnings.append(f"Không bỏ được khoá ngoại thật: {existing.child} -> {existing.parent}")
            else:
                del merged[key]

    sure, ambiguous = [], []
    for found in databases if guesses else []:
        more_sure, more_ambiguous = guess_relations(found, list(merged.values()))
        sure += more_sure
        ambiguous += more_ambiguous
    if len(databases) > 1:
        copies = find_copies(databases)
        for group in alike(copies):
            shown = ", ".join(group[:10]) + (f" và {len(group) - 10} database nữa" if len(group) > 10 else "")
            warnings.append(f"{shown} có nhiều bảng trùng tên, có thể là bản sao (DEV/PROD). Không tự nối các bên.")
        more_sure, more_ambiguous = guess_relations(tables, [*merged.values(), *sure, *ambiguous], copies)
        sure += more_sure
        ambiguous += more_ambiguous
    sure = [r for r in sure if r.key not in decisions]
    ambiguous = [r for r in ambiguous if r.key not in decisions]
    for relation in sure:
        merged.setdefault(relation.key, relation)
    for relation in [*merged.values(), *ambiguous]:
        if tables[relation.child].db != tables[relation.parent].db and relation.kind != FK:
            relation.note = "; ".join(filter(None, [LINKED if relation.kind == SQL else CROSS, relation.note]))
    relations = sorted(merged.values(), key=lambda r: (r.child, r.parent, r.pairs))
    review = [r for r in relations if r.kind in (GUESS, SQL)] + ambiguous
    review.sort(key=lambda r: (r.kind != GUESS, r.child, r.parent))
    objects = sorted((o for db in loaded for o in db.schema.objects.values()), key=lambda o: o.id)
    return Model(tables, relations, review, warnings, objects, [p for db in loaded for p in db.schema.pipelines] + filled_tables(readers, tables))
