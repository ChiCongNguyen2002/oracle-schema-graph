"""One index over everything on this computer: Oracle code, dbt models, Python files, notebooks and notes.

It only knows which program reads and writes which table. The steps inside a program are read later, for the few programs that matter.
"""
from __future__ import annotations

import os
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from .builder import Database, assemble
from .dbt import MODEL, SKIP_FOLDERS, is_dbt
from .ddl import Reader, Schema, full, read_file
from .loader import SQL_SUFFIXES, is_kind_folder, load_columns, load_keys, load_source, load_views, read_csv, read_text
from .loader import add_guides, add_models
from .models import Column, DbObject, InputError, Table
from .oracle import CODE, VIEWS
from .imports import Script, share
from .scan import CALL, HADOOP, ORACLE, READ, WRITE, Hit, Shared, notebook_text, scan_dbt, as_procedure, scan_python, scan_sql
from .settings import is_settings
from .sqljoins import tokenize

IGNORED = {".git", ".venv", "venv", "env", "site-packages", "node_modules", "__pycache__", ".ipynb_checkpoints", ".idea", ".vscode", "logs",
           "dbt_packages", "target", "backup"}
MAX_FILE = 30 * 1024 * 1024
LIST_FILE = re.compile(r"([A-Za-z][\w$#]*)_(tables|views)\.txt$", re.I)
SCRIPT, NOTEBOOK, QUERY = "SCRIPT", "NOTEBOOK", "SQL"
BODY = re.compile(r"^\s*(?:CREATE\b.*?)?\bPACKAGE\s+BODY\b", re.I | re.M)
BODY_NAME = re.compile(r'^\s*(?:CREATE\b.*?)?\bPACKAGE\s+BODY\s+(?:"?([\w$#]+)"?\.)?"?([\w$#]+)', re.I | re.M)
PART = re.compile(r'^[ \t]*(PROCEDURE|FUNCTION)\s+"?([\w$#]+)', re.I | re.M)
KIND_NAME = {"PACKAGE": "package", "PROCEDURE": "procedure", "FUNCTION": "function", "TRIGGER": "trigger", "VIEW": "view",
             "MATERIALIZED VIEW": "materialized view", MODEL: "model dbt", SCRIPT: "file Python", NOTEBOOK: "notebook", QUERY: "file SQL"}
SPARE = re.compile(r"(?:^|_)(?:ADHOC|AD_HOC|BAK|BACKUP|BK|OLD|TEST|TMP|TEMP|COPY|DEV|REBUILD)(?:_|\d|$)", re.I)


def own_names(pipelines: list[dict], scripts: dict[str, Program], bare: dict[str, str]) -> list[dict]:
    """SQL files were read as procedures with made-up names. Give their pages the file's own id, name and text back,
    and tables written without a schema their short name."""
    def fix(x):
        if isinstance(x, str):
            head, mark, tail = x.partition("#")
            return (scripts[head].id if head in scripts else bare.get(head, head)) + mark + tail
        if isinstance(x, dict):
            return {k: fix(v) for k, v in x.items()}
        return type(x)(fix(v) for v in x) if isinstance(x, (list, tuple)) else x

    out = []
    for pipeline in pipelines:
        p = scripts.get(pipeline["id"])
        pipeline = fix(pipeline)
        if p:
            pipeline.update(name=p.name, kind=QUERY, owner="", path=p.path, sql=p.text, offset=0)
        out.append(pipeline)
    return out


def unique(names) -> list:
    return list(dict.fromkeys(names))


def plain(text: str) -> str:
    """Without accents and in capitals: "đăng nhập" is found by typing "dang nhap"."""
    return "".join(ch for ch in unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D")) if not unicodedata.combining(ch)).upper()


@dataclass
class Program:
    id: str
    name: str
    kind: str
    owner: str
    path: str
    text: str
    hits: list[Hit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    whole: str = ""  # a package together with its declaration
    reads: dict[str, list[int]] = field(default_factory=dict)  # table key: lines
    writes: dict[str, list[int]] = field(default_factory=dict)
    calls: dict[str, list[int]] = field(default_factory=dict)  # program id: lines
    unsure: set[str] = field(default_factory=set)
    called: dict[str, set[str]] = field(default_factory=dict)  # program id: names inside it, such as PKG.PROC
    jobs: list[str] = field(default_factory=list)
    shared: Shared | None = None  # what a Python file takes from other files

    @cached_property
    def parts(self) -> list[tuple[int, str, str]]:
        """The procedures and functions of a package: first line, kind, name."""
        if self.kind != "PACKAGE":
            return []
        found = {}
        for m in PART.finditer(self.text):
            found[m[2].upper()] = (self.text.count("\n", 0, m.start(1)) + 1, m[1].upper(), m[2].upper())  # a declaration in front is replaced by the code
        return sorted(found.values())

    def writer_names(self, table: str) -> list[str]:
        """Who writes this table: for a package, the procedure inside it."""
        inside = [self.part_at(n) for n in self.writes.get(table, [])]
        return [f"{self.name}.{part}" if part else self.name for part in inside] or [self.name]

    def part_at(self, line: int) -> str:
        return next((name for first, _, name in reversed(self.parts) if first <= line), "")

    @property
    def area(self) -> str:
        return "dbt" if self.kind == MODEL else "python" if self.kind in (SCRIPT, NOTEBOOK) else "oracle"

    @property
    def lines(self) -> int:
        return self.text.count("\n") + 1


@dataclass
class Entry:
    """A table anywhere. The key starts with the system: oracle:OWNER.NAME or hadoop:SCHEMA.NAME."""
    key: str
    comment: str = ""
    listed: bool = False  # seen in a list of tables, not only in code
    readers: list[str] = field(default_factory=list)
    writers: list[str] = field(default_factory=list)

    @property
    def system(self) -> str:
        return self.key.split(":", 1)[0]

    @property
    def path(self) -> str:
        return self.key.split(":", 1)[1]

    @property
    def name(self) -> str:
        return self.path.rsplit(".", 1)[-1]


class Catalog:
    def __init__(self, folders: list[Path]):
        self.folders = folders
        self.schema = Schema()
        self.programs: dict[str, Program] = {}
        self.tables: dict[str, Entry] = {}
        self.notes: list[tuple[str, str, str]] = []  # title, path, text
        self.models: dict[str, tuple[Path, str]] = {}
        self.model_paths: list[Path] = []
        self.scripts: list[Script] = []
        self.beside: list[Path] = []  # settings and SQL files that Python may open
        self.warnings: list[str] = []
        self.skipped: list[str] = []
        self.seen: set[int] = set()
        self.jobs: list[dict[str, str]] = []
        self.called_by: dict[str, list[str]] = defaultdict(list)
        for folder in folders:
            if not folder.is_dir():
                raise InputError(f"Không thấy thư mục {folder}.")
            self.read_folder(folder)
        self.link_python()
        self.schema.finish()
        self.add_objects()
        self.link()
        if not self.programs and not self.tables:
            raise InputError("Không thấy code nào trong các thư mục đã chọn. Cần file .sql, .py, .ipynb hoặc CSV xuất từ Oracle.")

    # ---------- reading files ----------

    def read_folder(self, root: Path) -> None:
        files = []
        for place, folders, names in os.walk(root):
            folders[:] = sorted(f for f in folders if f.lower() not in IGNORED)
            files += [Path(place) / name for name in sorted(names)]
        listed = [m[1].upper() for p in files if (m := LIST_FILE.search(p.name))]
        usual = Counter(listed).most_common(1)[0][0] if listed else ""
        dbt_roots = [p.parent for p in files if p.name == "dbt_project.yml"]
        for path in files:
            try:
                if path.stat().st_size > MAX_FILE and path.suffix.lower() != ".csv":
                    self.skipped.append(f"{path.name}: file quá lớn")
                    continue
                self.read_one(root, path, usual, dbt_roots)
            except (OSError, InputError, ValueError, RecursionError) as error:
                self.skipped.append(f"{path.name}: {str(error)[:120]}")

    def read_one(self, root: Path, path: Path, usual: str, dbt_roots: list[Path]) -> None:
        name = path.name[:-4] if re.search(r"\.(?:sql|py|ipynb|md)\.txt$", path.name, re.I) else path.name
        suffix, shown = Path(name).suffix.lower(), f"{root.name}/{path.relative_to(root).as_posix()}"
        lists = {"columns.csv": load_columns, "keys.csv": load_keys, "views.csv": load_views, "source.csv": load_source}
        if name.lower() in lists:
            lists[name.lower()](path, self.schema)
            return
        if name.lower() == "jobs.csv":
            self.jobs += read_csv(path, ["OWNER", "JOB_NAME", "JOB_ACTION"])
            return
        if name.lower() == "tables.csv":
            for row in read_csv(path, ["OWNER", "TABLE_NAME", "COMMENTS"]):
                entry = self.entry(f"{ORACLE}:{row['OWNER'].strip().upper()}.{row['TABLE_NAME'].strip().upper()}")
                entry.listed, entry.comment = True, " ".join(row["COMMENTS"].split())
            return
        listed = LIST_FILE.search(path.name)
        if listed:  # NAME|...|comment, one table on a line
            for line in read_text(path).splitlines():
                parts = [p.strip() for p in line.split("|")]
                if re.fullmatch(r"[A-Z][A-Z0-9_$#]*", parts[0]) and len(parts) > 1:
                    entry = self.entry(f"{ORACLE}:{listed[1].upper()}.{parts[0]}")
                    entry.listed, entry.comment = True, parts[-1] if len(parts) > 2 and not parts[-1].isdigit() else ""
            return
        if is_settings(path):
            self.beside.append(path)
        if suffix not in SQL_SUFFIXES | {".py", ".ipynb", ".md"}:
            return
        if suffix == ".sql":
            self.beside.append(path)
        text = read_text(path)
        if suffix == ".ipynb" and text.lstrip()[:1] == "{":
            text = notebook_text(text)
        mark = hash(text)
        if mark in self.seen or not text.strip():
            return
        self.seen.add(mark)
        if suffix == ".md":
            title = re.search(r"^#\s+(.+)$", text, re.M)
            self.notes.append((title[1].strip() if title else name, shown, text))
        elif suffix in (".py", ".ipynb"):
            self.scripts.append(Script(path, shown, re.sub(r"^.*__", "", name), NOTEBOOK if suffix == ".ipynb" else SCRIPT, text))
            self.add_script(self.scripts[-1], None)
        else:
            inside = set(path.relative_to(root).parts[:-1])
            project = next((r for r in dbt_roots if r in path.parents), None)
            if inside & (SKIP_FOLDERS | {"tests", "analyses", "seeds"}) and (project or is_dbt(text)):
                return
            if is_dbt(text) or project or "models" in inside:
                model = Path(name).stem
                self.models[model.upper()] = (path, text)
                found = scan_dbt(text, model)
                self.add(Program(f"dbt:{model.upper()}", model, MODEL, "", shown, text, found.hits, found.notes))
                return
            own = next((p for p in reversed(path.relative_to(root).parts[:-1]) if not is_kind_folder(p) and p.lower() not in ("src", "source")), root.name)
            owner = usual or re.sub(r"[^\w$#]", "_", own).upper()
            before, queries = set(self.schema.objects), len(self.schema.queries)
            read_file(self.schema, text, owner, f"file {name}")
            for key in set(self.schema.objects) - before:
                self.schema.objects[key].db = shown  # where it came from, until the objects are added
            if body := BODY_NAME.search(text):  # the declaration may be in another file; the code is in this one
                obj = self.schema.objects.get(("PACKAGE", f"{(body[1] or owner).upper()}.{body[2].upper()}"))
                if obj:
                    obj.db = shown
            if len(self.schema.queries) > queries:
                del self.schema.queries[queries:]
                if set(self.schema.objects) == before:
                    body = re.sub(r"^#.*$", "", text, flags=re.M)
                    found = scan_sql(body, ORACLE)
                    if any(h.how != CALL for h in found.hits):
                        self.add(Program(f"file:{shown}", re.sub(r"^.*__", "", name), QUERY, "", shown, text, found.hits, found.notes))

    def add_script(self, script: Script, shared: Shared | None) -> None:
        found = scan_python(script.text, shared)
        if found.hits or found.notes:
            self.add(Program(f"file:{script.shown}", script.name, script.kind, "", script.shown, script.text, found.hits, found.notes, shared=shared))

    def link_python(self) -> None:
        """Read the files again that take names, functions or settings from another file."""
        for script, shared in share(self.scripts, self.beside):
            self.add_script(script, shared)

    def add(self, program: Program) -> None:
        self.programs[program.id] = program

    def entry(self, key: str) -> Entry:
        return self.tables.setdefault(key, Entry(key))

    def add_objects(self) -> None:
        for table_id, table in self.schema.tables.items():
            entry = self.entry(f"{ORACLE}:{table_id}")
            entry.listed = True
        closed = []
        for obj in self.schema.objects.values():
            if obj.kind not in VIEWS | CODE or not obj.text:
                continue
            where, obj.db = obj.db, ""
            if re.search(r"\bwrapped\b", obj.text[:400], re.I):
                closed.append(obj.name)
                continue
            # Lines are counted from the body of a package, as Oracle and the step viewer do.
            body = BODY.search(obj.text) if obj.kind == "PACKAGE" else None
            text = obj.text[body.start():].lstrip() if body else obj.text
            found = scan_sql(text, ORACLE)
            hits = list(found.hits)
            if obj.kind in VIEWS:
                hits.append(Hit(ORACLE, f"{obj.owner}.{obj.name}", WRITE, 1))
            if obj.kind == "TRIGGER":
                tokens = tokenize(obj.text)
                if ("word", "ON") in tokens:
                    reader = Reader(tokens)
                    reader.at = tokens.index(("word", "ON")) + 1
                    hits.append(Hit(ORACLE, full(reader.name() or [""], obj.owner), READ, 1))
            self.add(Program(obj.id, obj.name, obj.kind, obj.owner, where or f"{obj.owner}.{obj.name}", text, hits, found.notes, obj.text))
        if closed:
            self.warnings.append(f"{len(closed)} object bị mã hoá (wrapped) nên không đọc được: " + ", ".join(sorted(closed)[:10]))

    # ---------- names ----------

    def link(self) -> None:
        """Turn the names found in code into tables and programs that exist."""
        known: dict[str, set[str]] = defaultdict(set)
        for key in self.tables:
            system, path = key.split(":", 1)
            known[f"{system}:{path.rsplit('.', 1)[-1]}"].add(key)
        made = {h.name.split(".")[-1] for p in self.programs.values() if p.kind != MODEL for h in p.hits if h.how == WRITE and h.system == HADOOP}
        for program in self.programs.values():
            for hit in program.hits:
                parts = hit.name.split(".")
                if hit.how != CALL and len(parts) > 1 and not (hit.system == HADOOP and parts[-1] in self.models and parts[-1] not in made):
                    known[f"{hit.system}:{parts[-1]}"].add(f"{hit.system}:{'.'.join(parts[-2:])}")
        names: dict[str, list[Program]] = defaultdict(list)
        for program in self.programs.values():
            if program.kind in ("PACKAGE", "PROCEDURE", "FUNCTION"):
                names[program.name].append(program)

        def table(program: Program, hit: Hit) -> str:
            parts = hit.name.split(".")[-2:]
            if hit.system == ORACLE:
                for _ in range(5):  # a synonym can point to a synonym
                    at = ".".join(parts) if len(parts) > 1 else f"{program.owner}.{parts[0]}"
                    target = self.schema.synonyms.get(at) or self.schema.synonyms.get(f"PUBLIC.{parts[-1]}") if len(parts) == 1 or at in self.schema.synonyms else None
                    if not target or f"{ORACLE}:{at}" in self.tables and self.tables[f"{ORACLE}:{at}"].listed:
                        break
                    parts = list(target[0])[-2:]
            elif parts[-1] in self.models and parts[-1] not in made:
                return f"{HADOOP}:{parts[-1]}"  # the schema of a dbt model is set outside its file
            if len(parts) > 1:
                return f"{hit.system}:{'.'.join(parts)}"
            own = f"{hit.system}:{program.owner}.{parts[0]}" if program.owner else ""
            same = known[f"{hit.system}:{parts[0]}"]
            if own in same or not same and own:
                return own
            return next(iter(same)) if len(same) == 1 else own or f"{hit.system}:{parts[0]}"

        for program in self.programs.values():
            sure = set()
            for hit in program.hits:
                if hit.how == CALL:
                    parts = hit.name.split(".")
                    options = [(o, ".".join(parts[-1:])) for o in names.get(parts[-1], []) if o.kind != "PACKAGE"]
                    if len(parts) > 1:
                        options = [(o, ".".join(parts[-2:])) for o in names.get(parts[-2], []) if o.kind == "PACKAGE"] or options
                    if len(options) > 1:
                        options = [x for x in options if x[0].owner in (*parts[:-1], program.owner)] or options
                    if options and options[0][0] is not program:
                        target, said = options[0]
                        program.calls.setdefault(target.id, []).append(hit.line)
                        program.called.setdefault(target.id, set()).add(said)
                    continue
                key = table(program, hit)
                entry = self.entry(key)
                place, group = (program.reads, entry.readers) if hit.how == READ else (program.writes, entry.writers)
                if key not in place:
                    place[key] = []
                    group.append(program.id)
                place[key].append(hit.line)
                if hit.sure:
                    sure.add(key)
            for target in program.calls:
                self.called_by[target].append(program.id)
            program.unsure = (set(program.reads) | set(program.writes)) - sure
        for job in self.jobs:
            action = job.get("JOB_ACTION", "").upper()
            when = " ".join(job.get("REPEAT_INTERVAL", "").split())
            off = job.get("ENABLED", "TRUE").strip().upper() == "FALSE"
            for word in {w.split(".")[-2] if w.count(".") > 1 or w.split(".")[0] in names else w.split(".")[-1]
                         for w in re.findall(r"[A-Z][\w$#]*(?:\.[A-Z][\w$#]*)*", action)}:
                for program in names.get(word, []):
                    program.jobs.append(job["JOB_NAME"].strip() + (f" ({when})" if when else "") + (", đang tắt" if off else ""))

    # ---------- questions ----------

    def search(self, words: str, limit: int = 30, source: str = "") -> list[dict]:
        """Tables first, then programs. Every word must be in the name, or in what is written about the table. With a source and no words: what is there."""
        parts = [w for w in re.split(r"[\s.]+", plain(words)) if w]
        if not parts and not source:
            return []
        last, found, writers = parts[-1] if parts else "", [], {}
        for entry in self.tables.values():
            path, by_name = plain(entry.path), True
            if not all(p in path for p in parts):
                by_name = False
                if not entry.comment or not all(p in plain(entry.comment) for p in parts):
                    continue
            if source and source != self.source_of(entry):
                continue
            used = len(entry.writers) + len(entry.readers)
            found.append(((not by_name, entry.name.upper() != last, not entry.writers, not entry.name.upper().startswith(last), used == 0, -used, len(path)), self.table_line(entry)))
            if parts and by_name:
                for i in entry.writers:
                    writers.setdefault(i, entry.name)
        for program in self.programs.values():
            # A procedure inside a package is found by its own name.
            for line, kind, name in program.parts if program.kind == "PACKAGE" and parts else []:
                path = plain(f"{program.owner}.{program.name}.{name}")
                if last in plain(name) and all(p in path for p in parts) and (not source or source == "oracle"):
                    wrote = [k.split(".")[-1] for k, lines in program.writes.items() if any(program.part_at(n) == name for n in lines)]
                    found.append(((False, plain(name) != last, True, False, False, 0, len(path)), {**self.program_line(program), "name": f"{program.name}.{name}", "label": f"{kind.lower()} trong package", "writes": wrote, "open": f"{kind}:{program.owner}.{program.name}.{name}"}))
            if program.kind in VIEWS | {MODEL} or source and source != program.area:
                continue
            named = all(p in plain(f"{program.owner}.{program.name} {program.id}") for p in parts)
            if named or program.id in writers:
                line = self.program_line(program)
                if not named:
                    line["note"] = f"{line['label']} ghi vào {writers[program.id].lower()}"
                order = (False, plain(program.name) != last, True, not named, False, -len(program.writes) if source else 0, len(program.name))
                found.append((order, line))
        ranked = [line for _, line in sorted(found, key=lambda x: x[0])]
        if source:  # programs are what people look for in a source
            return sorted(ranked, key=lambda x: x["type"] == "table")[:limit]
        tables, programs = [x for x in ranked if x["type"] == "table"], [x for x in ranked if x["type"] != "table"]
        keep = max(limit // 2, limit - len(programs))
        return [x for x in ranked if x in tables[:keep] or x in programs[:limit - min(len(tables), keep)]]

    def column_names(self, part: str, limit: int = 12) -> list[dict]:
        """Columns of the exported tables whose name holds this text, with some of the tables they are in."""
        part, found = part.strip().upper(), {}
        if len(part) < 2:
            return []
        for path, table in self.schema.tables.items():
            for name in table.columns:
                if part in name:
                    found.setdefault(name, []).append(path.split(".")[-1])
        ranked = sorted(found, key=lambda n: (n != part, not n.startswith(part), len(n), n))[:limit]
        return [{"name": n, "tables": found[n][:4]} for n in ranked]

    def holders(self, name: str, limit: int = 40) -> list[dict]:
        """The exported tables with a column of exactly this name, and what is known about their keys."""
        name, found = name.strip().upper(), []
        for path, table in self.schema.tables.items():
            if name in table.columns:
                entry = self.tables.get(f"{ORACLE}:{path}")
                found.append({"system": ORACLE, "path": path, "name": table.name, "comment": entry.comment if entry else "", "readers": len(entry.readers) if entry else 0,
                              "columns": list(table.columns), "pk": list(table.pk), "uniques": [list(u) for u in table.uniques]})
        return sorted(found, key=lambda x: (-x["readers"], SPARE.search(x["name"]) is not None, x["path"]))[:limit]

    def most_used(self) -> list[Entry]:
        return sorted((e for e in self.tables.values() if e.writers and e.readers), key=lambda e: (-len(e.readers), e.name))

    def example(self) -> str:
        """The table for the first page: one whose way can be told in a handful of steps, through as many sources as possible."""
        def way(entry: Entry) -> tuple:
            seen, queue = [], self.makers(entry.key)
            while queue and len(seen) < 9:
                p = queue.pop(0)
                if p.id not in seen:
                    seen.append(p.id)
                    queue += [m for key in self.inputs(p) for m in self.makers(key)]
            return (len({self.programs[i].area for i in seen}), min(len(seen), 5), len(entry.readers))

        used = [e for e in self.tables.values() if e.writers]
        return max(sorted(used, key=lambda e: (-len(e.readers), e.name))[:200], key=way).key if used else ""

    def source_of(self, entry: Entry) -> str:
        return "dbt" if any(self.programs[i].kind == MODEL for i in entry.writers) else entry.system

    def table_line(self, entry: Entry) -> dict:
        by = [self.programs[i] for i in entry.writers]
        return {"id": entry.key, "type": "table", "name": entry.name, "path": entry.path, "system": entry.system, "source": self.source_of(entry), "comment": entry.comment,
                "by": unique(name for p in sorted(by, key=self.weight) for name in p.writer_names(entry.key)), "writers": len(entry.writers), "readers": len(entry.readers)}

    def program_line(self, program: Program) -> dict:
        return {"id": program.id, "type": "program", "name": program.name, "path": program.path, "kind": program.kind, "writes": [k.split(".")[-1].split(":")[-1] for k in sorted(program.writes, key=lambda k: (SPARE.search(k) is not None, -len(self.tables[k].readers)))],
                "label": KIND_NAME.get(program.kind, program.kind.lower()), "area": program.area, "owner": program.owner, "lines": program.lines, "jobs": program.jobs}

    def resolve(self, name: str) -> str:
        """The id of the table or program that a person means."""
        if name in self.tables or name in self.programs:
            return name
        found = self.search(name, 200)
        exact = [f for f in found if f["name"].upper() == name.upper().split(".")[-1]]
        if exact:
            return exact[0]["id"]
        if len(found) == 1:
            return found[0]["id"]
        near = ", ".join(f["path"] for f in found[:8])
        raise InputError(f"Không thấy {name}." + (f" Có phải: {near}?" if near else " Có thể code của schema đó chưa được tải về máy."))

    def weight(self, program: Program) -> tuple:
        """Programs that seem to run every day come before spare copies."""
        callers = [i for i in self.called_by.get(program.id, []) if self.programs[i].area == "python"]
        return (bool(SPARE.search(program.name)), not program.jobs, not callers, program.kind in (NOTEBOOK, QUERY), -program.lines, program.name)

    def callers(self, program_id: str) -> list[Program]:
        return sorted((self.programs[i] for i in self.called_by.get(program_id, [])), key=lambda p: (p.area != "python", *self.weight(p)))

    def makers(self, key: str) -> list[Program]:
        entry = self.tables.get(key)
        return sorted((self.programs[i] for i in entry.writers), key=self.weight) if entry else []

    def users(self, key: str) -> list[Program]:
        entry = self.tables.get(key)
        return sorted((self.programs[i] for i in entry.readers if i not in entry.writers), key=self.weight) if entry else []

    def inputs(self, program: Program) -> list[str]:
        """What a program takes from outside: not the tables that only it fills."""
        own = {k for k in program.writes if all(w == program.id for w in self.tables[k].writers)}
        found = [k for k in program.reads if k not in own]

        def order(key: str) -> tuple:
            makers = [self.programs[w] for w in self.tables[key].writers if w != program.id]
            other = any(m.area != program.area for m in makers)
            return (not other, not makers, SPARE.search(key) is not None and not makers, -len(program.reads[key]), key)
        return sorted(found, key=order)

    def flow(self, start: str, depth: int = 5, wide: int = 5) -> dict:
        """The big picture around one table: where it comes from, what fills it and who uses it."""
        nodes: dict[str, dict] = {}
        edges: dict[tuple[str, str], dict] = {}

        def table(key: str) -> str:
            nodes.setdefault(key, self.table_line(self.tables[key]))
            return key

        def program(p: Program) -> str:
            nodes.setdefault(p.id, self.program_line(p))
            return p.id

        def edge(a: str, b: str, how: str, unsure: bool = False) -> None:
            edges.setdefault((a, b), {"from": a, "to": b, "how": how, "unsure": unsure})

        def more(at: str, how: str, items: list[str]) -> None:
            if items:
                key = f"more:{how}:{at}"
                nodes[key] = {"id": key, "type": "more", "of": at, "how": how, "count": len(items), "items": items}
                edge(*((key, at) if how != "used" else (at, key)), "more")

        done: set[str] = set()

        def up(p: Program, left: int) -> None:
            if p.id in done:
                return
            done.add(p.id)
            program(p)
            inputs = self.inputs(p)
            room = wide if left == depth else 3
            made = [k for k in inputs if any(w != p.id for w in self.tables[k].writers)]
            shown = made[:room] if len(made) >= room else inputs[:room]
            for key in shown:
                edge(table(key), p.id, READ, key in p.unsure)
            more(p.id, "reads", [k for k in inputs if k not in shown])
            for caller in self.callers(p.id)[:2]:
                edge(program(caller), p.id, CALL)
            if left > 1:
                for key in shown:
                    others = [m for m in self.makers(key) if m.id != p.id]
                    # A table from another system is the whole point of the picture; otherwise keep to the main writer.
                    for maker in others[:2 if left == depth else 1]:
                        if len(nodes) > 34 and maker.id not in nodes:
                            continue
                        up(maker, left - 1)
                        edge(maker.id, key, WRITE, key in maker.unsure)

        if start in self.tables:
            table(start)
            makers = self.makers(start)
            for p in makers[:3]:
                up(p, depth)
                edge(p.id, start, WRITE, start in p.unsure)
            more(start, "writers", [p.id for p in makers[3:]])
            users = self.users(start)
            for p in users[:wide]:
                edge(start, program(p), READ, start in p.unsure)
            more(start, "used", [p.id for p in users[wide:]])
        else:
            p = self.programs[start]
            up(p, depth)
            # Tables that others use come first; the rest is work space.
            writes = sorted(p.writes, key=lambda k: (all(r == p.id for r in self.tables[k].readers), SPARE.search(k) is not None, -len(self.tables[k].readers), k))
            for key in writes[:wide]:
                edge(p.id, table(key), WRITE, key in p.unsure)
            more(p.id, "used", writes[wide:])
        twin = [k for k in self.tables if start in self.tables and k != start and self.tables[k].name == self.tables[start].name
                and (self.tables[k].writers or self.tables[k].readers)]
        return {"start": start, "nodes": list(nodes.values()), "edges": list(edges.values()), "twins": [self.table_line(self.tables[k]) for k in twin],
                "notes": self.notes_about(start)}

    def notes_about(self, start: str, limit: int = 6) -> list[dict]:
        """Pages written by people that name this table, the ones about it first."""
        name = self.tables[start].name if start in self.tables else self.programs[start].name
        word, found = re.compile(rf"(?<![\w$#]){re.escape(name)}(?![\w$#])", re.I), []
        for title, path, text in self.notes:
            times = len(word.findall(text))
            if times or word.search(path):
                found.append(((not word.search(path), not word.search(title), -times), {"title": title, "path": path, "text": text, "times": times, "own": bool(word.search(path) or word.search(title))}))
        return [n for _, n in sorted(found, key=lambda x: x[0])[:limit]]

    # ---------- the steps of a few programs ----------

    def near(self, key: str, start: str, limit: int = 8) -> list[str]:
        """The programs to read together with this one, so that a column can be followed back through them."""
        p = self.programs[key]
        kind = {MODEL} if p.kind == MODEL else VIEWS | CODE | {QUERY}
        shown = [n["id"] for n in self.flow(start)["nodes"] if n["type"] == "program"] if start else []
        found, queue, size = [key], [key], p.lines
        shown = [i for i in shown if self.programs[i].kind in kind and i != key]
        while queue:
            at = self.programs[queue.pop(0)]
            before = [m.id for k in self.inputs(at) for m in self.makers(k)[:1] if m.kind in kind] + [i for i in at.calls if self.programs[i].kind == "FUNCTION"]
            for one in before:
                if one not in found and len(found) < limit and size + self.programs[one].lines < 25000:
                    found.append(one)
                    queue.append(one)
                    size += self.programs[one].lines
        for one in shown:
            if one not in found and len(found) < limit + 4 and size + self.programs[one].lines < 25000:
                found.append(one)
                size += self.programs[one].lines
        return found

    def steps(self, ids: list[str]):
        """Read these programs in full. Returns the same model as the other commands."""
        first = self.programs[ids[0]]
        if first.kind == MODEL:
            schema, chosen = Schema(), {self.programs[i].name: self.models[self.programs[i].name.upper()] for i in ids}
            warnings = add_models(schema, {name: text for name, (_, text) in chosen.items()}, "")
            warnings += add_guides(schema, [path for path, _ in chosen.values()])
            schema.finish()
            return assemble([Database("", schema)], warnings, guesses=False)
        filled: dict[str, dict[str, Column]] = {}
        homes = {i: next((o for k in [*p.writes, *p.reads] if (o := self.tables[k].path.rpartition(".")[0])), "FILE") for i in ids if (p := self.programs[i]).kind == QUERY}

        def full(i: str, key: str) -> str:  # a SQL file may leave out the schema
            path = self.tables[key].path
            return f"{homes[i]}.{path}" if i in homes and "." not in path else path
        short = {full(i, k): self.tables[k].path for i in homes for k in [*self.programs[i].reads, *self.programs[i].writes] if ORACLE + ":" + full(i, k) not in self.tables}
        for last in (False, True):
            schema, scripts = Schema(synonyms=dict(self.schema.synonyms)), {}
            paths = {full(i, k) for i in ids for k in [*self.programs[i].reads, *self.programs[i].writes] if k.startswith(ORACLE)}
            for path in sorted(paths):
                table = self.schema.tables.get(path)
                table = table if table and table.columns else None
                owner, _, name = path.rpartition(".")
                if table or filled.get(path):
                    schema.tables[path] = Table(owner, name, table.kind if table else "TABLE", dict(table.columns if table else filled[path]),
                                                table.pk if table else (), list(table.uniques) if table else [])
            for i in ids:
                p = self.programs[i]
                if p.kind == QUERY:
                    owner, name = homes[i], f"SQL_FILE_{len(scripts)}"
                    scripts[f"PROCEDURE:{owner}.{name}"] = p
                    schema.objects[("PROCEDURE", f"{owner}.{name}")] = DbObject(owner, name, "PROCEDURE", as_procedure(p.text, owner, name))
                    continue
                schema.objects[(p.kind, f"{p.owner}.{p.name}")] = DbObject(p.owner, p.name, p.kind, p.whole or p.text)
            schema.foreign_keys = [f for f in self.schema.foreign_keys if f.child in schema.tables and f.parent in schema.tables]
            bare = not schema.tables
            if bare:
                schema.tables["-.-"] = Table("-", "-")
            model = assemble([Database("", schema)], [], guesses=False)
            if bare:
                model.tables.pop("-.-", None)
            missing = {full(i, k) for i in ids for k in self.programs[i].writes if k.startswith(ORACLE)} - {at for at, t in self.schema.tables.items() if t.columns}
            if last or not missing:
                break
            # No list of columns for these tables: take the names from the code that fills them, then read again.
            for pipeline in model.pipelines:
                for step in pipeline["steps"]:
                    if step.get("target") in missing:
                        filled.setdefault(step["target"], {}).update((c["name"], Column(c["name"], "", True, "")) for c in step["columns"] if c["name"] != "*")
        if scripts:
            model.pipelines = own_names(model.pipelines, scripts, short)
            for at in short:
                model.tables.pop(at, None)
        if filled:
            model.warnings.append(f"{len(filled)} bảng chưa có danh sách cột (columns.csv), tên cột được suy ra từ code.")
        return model
