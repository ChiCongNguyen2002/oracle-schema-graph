"""The programs around one table as one model for the viewer: Oracle and dbt steps, joined with Python files and Hadoop tables."""
from __future__ import annotations

import ast
import re
from collections import defaultdict

from .catalog import NOTEBOOK, QUERY, Catalog, Program
from .dbt import MODEL, add_models
from .frames import Function, Result, read_frames
from .loader import Schema
from .render import to_json
from .scan import HADOOP, UNKNOWN, PythonReader, parsed, read_python, text_cells

MAX_LINES, MAX_PROGRAMS, MAX_PAGES = 25000, 12, 40
SELECT = re.compile(r"\s*(?:--[^\n]*\n\s*)*(?:SELECT|WITH)\b", re.I)
TEMP_VIEW = re.compile(r"(\w+)\s*\.\s*create\w*TempView\(\s*[\"'](\w+)[\"']")
EMPTY = {"where": [], "groupBy": [], "distinct": False, "other": []}
DAYS = {"MON": "thứ 2", "TUE": "thứ 3", "WED": "thứ 4", "THU": "thứ 5", "FRI": "thứ 6", "SAT": "thứ 7", "SUN": "chủ nhật"}
OFTEN = {"DAILY": "hằng ngày", "WEEKLY": "hằng tuần", "MONTHLY": "hằng tháng", "HOURLY": "mỗi giờ"}


NOT_WORDS = re.compile(r"[;={}\\]|^\s*(?:select|insert|update|delete|create|drop|truncate|from|where|with|alter|grant|author|created|modified|date|version|source|http|import|todo|note)\b|\b(?:password|secret|token)\b", re.I)
COMMENTS = r"((?:[ \t]*(?:--[^\n]*|/\*(?:(?!\*/).)*\*/)[ \t]*\n)+)"


def sentence(text: str) -> str:
    """The first sentence of a comment, when it is written for people and not switched-off code."""
    lines = [re.sub(r"^[\s\-#*/=]+|[\s\-#*/=]+$", "", line) for line in text.split("\n")]
    said = re.split(r"(?<=[.!?])\s", " ".join(x for x in lines if x), maxsplit=1)[0].strip().rstrip(".")
    return said if len(said.split()) > 2 and len(said) <= 160 and not NOT_WORDS.search(said) else ""


def purpose(p: Program, name: str) -> str:
    """What a program is for, in the words its writer left in the code. Empty when nobody wrote it down."""
    if p.area == "python":
        for kind, code, _ in text_cells(p.text)[:3]:
            if kind == "markdown":
                said = next((s for s in map(sentence, code.split("\n")) if s), "")
            else:
                tree = parsed(re.sub(r"^\s*[%!].*$", "", code, flags=re.M))
                said = sentence((ast.get_docstring(tree) or "").split("\n\n")[0]) if tree else ""
            if said:
                return said
        return ""
    if p.area == "oracle" and p.kind != QUERY:
        head = rf"(?:PROCEDURE|FUNCTION|PACKAGE\s+BODY|TRIGGER)\s+{re.escape(name)}\b"
        above = re.search(COMMENTS + r"\s*" + head, p.text, re.I | re.S)
        below = re.search(head + r"\s*(?:\([^()]*\))?[^;()]{0,80}?\b(?:IS|AS)\b[ \t]*\n" + COMMENTS, p.text, re.I | re.S)
        return next((s for s in (sentence(m[1]) for m in (above, below) if m) if s), "")
    top = re.match(r"\s*(?:\{\{.*?\}\}\s*)?" + COMMENTS, p.text, re.S)
    return sentence(top[1]) if top else ""


def when(job: str) -> str:
    """JB_X (FREQ=DAILY;BYHOUR=7) becomes "hằng ngày, 7 giờ (JB_X)". A rule that is less usual is shown as it is."""
    found = re.fullmatch(r"(\S+) \((.*?)\)(.*)", job)
    if not found:
        return job
    rule = dict(x.split("=", 1) for x in found[2].upper().split(";") if "=" in x)
    if rule.get("FREQ") not in OFTEN or rule.get("INTERVAL", "1") != "1" or set(rule) - {"FREQ", "INTERVAL", "BYDAY", "BYHOUR", "BYMINUTE", "BYSECOND", "BYMONTHDAY"}:
        return job
    parts = [OFTEN[rule["FREQ"]], ", ".join(DAYS.get(d, d) for d in rule.get("BYDAY", "").split(",") if d), rule.get("BYMONTHDAY") and f"ngày {rule['BYMONTHDAY']}"]
    minute = rule.get("BYMINUTE", "0").zfill(2)
    parts.append(", ".join(f"{h} giờ" if minute == "00" else f"{h}:{minute}" for h in rule.get("BYHOUR", "").split(",") if h))
    return ", ".join(p for p in parts if p) + f" ({found[1]}{found[3]})"


def queries(text: str, whole: dict[int, str] | None = None) -> list[tuple[str, int, str]]:
    """SELECT texts in a Python file: the text, its first line, and the variable that holds the result. whole: texts with the names filled in."""
    found = []
    for kind, code, first in text_cells(text):
        tree = parsed(re.sub(r"^\s*[%!].*$", "", code, flags=re.M)) if kind == "code" else None
        if tree is None:
            continue
        inside = {id(x) for f in ast.walk(tree) if isinstance(f, ast.JoinedStr) for x in ast.walk(f) if x is not f}
        assigns = [a for a in ast.walk(tree) if isinstance(a, ast.Assign) and len(a.targets) == 1 and isinstance(a.targets[0], ast.Name)]
        for node in ast.walk(tree):
            if id(node) in inside:
                continue
            if isinstance(node, ast.JoinedStr):
                body = "".join(str(v.value) if isinstance(v, ast.Constant) else "{" + (v.value.id if isinstance(v.value, ast.Name) else "gia_tri") + "}" for v in node.values)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                body = node.value
            else:
                continue
            full = (whole or {}).get(first + node.lineno - 1, "")
            if re.search(r"\b(?:FROM|JOIN)\s+[\w.]*\{", body, re.I) and full.count("\n") == body.count("\n"):
                body = full
            if not SELECT.match(body) or not re.search(r"\bFROM\b", body, re.I) or re.search(r"\b(?:FROM|JOIN)\s+\{", body, re.I):  # the table is not known here
                continue
            holder = next((a for a in assigns if any(x is node for x in ast.walk(a.value))), None)
            name = holder.targets[0].id if holder else ""
            if holder and holder.value is node:  # sql = "..."; df = read_sql(sql)
                user = next((a for a in assigns if a.lineno > holder.lineno and any(isinstance(x, ast.Name) and x.id == name for x in ast.walk(a.value))), None)
                name = user.targets[0].id if user else name
            found.append((body, first + node.lineno - 1, name))
    return sorted(found, key=lambda x: x[1])


class Picture:
    def __init__(self, catalog: Catalog, start: str = "", front: bool = False, versus: str = ""):
        """front: the first page, which shows the surroundings of start without opening it. versus: a second table that must be there too."""
        self.catalog, self.start, self.front, self.versus = catalog, start, front, versus
        programs = catalog.programs.values()
        self.whole = len(programs) <= MAX_PROGRAMS and sum(p.lines for p in programs) <= MAX_LINES
        chosen = list(programs) if self.whole else list({p.id: p for x in (start, versus) if x for p in self.around(x)}.values()) if start else []
        self.tables: dict[str, dict] = {}
        self.pages: dict[str, dict] = {}
        self.warnings: list[str] = []
        self.same: dict[str, int] = defaultdict(int)
        for entry in catalog.tables.values():
            if entry.system == HADOOP:
                self.same[entry.name] += 1
        for group in ([p for p in chosen if p.area == "dbt"], [p for p in chosen if p.area == "oracle"]):
            if group:
                data = to_json(catalog.steps([p.id for p in group]), source=True)
                self.tables.update((t["id"], t) for t in data["tables"])
                self.pages.update((p["id"], p) for p in data["pipelines"])
                self.warnings += [w for w in data["warnings"] if not w.startswith(f"{len(group)} model dbt")]
        for p in chosen:
            self.add_jobs(p)
            for page in self.own_pages(p):
                self.add_words(p, page)
        self.listed: set[str] = set()  # pages made here, whose tables are not filled yet
        for p in chosen:
            if p.kind == QUERY and self.pages.get(p.id, {}).get("steps"):
                self.add_missed(p)
            elif p.area == "python" or p.kind == QUERY:
                self.add_file(p)
        for p in chosen:
            if p.id in self.pages:
                self.add_words(p, self.pages[p.id])
        self.fill_tables()
        if not self.whole:
            near = [self.near_to(x) for x in (start, versus) if x]
            self.pages = {i: page for i, page in self.pages.items() if any(i in kept for kept in near)}

    def around(self, start: str) -> list[Program]:
        """What the big picture shows, as far as it can be read in a moment."""
        programs, size, chosen = self.catalog.programs, 0, []
        for node in self.catalog.flow(start)["nodes"]:
            p = programs.get(node["id"])
            if p and (not chosen or size + p.lines <= MAX_LINES):
                chosen.append(p)
                size += p.lines
        return chosen

    # ---------- names ----------

    def node(self, key: str) -> str:
        """The id of a table in the viewer. dbt drops the schema, so its short id is used only when no other table has that name."""
        system, path = key.split(":", 1)
        if system != HADOOP:
            return path
        name = path.split(".")[-1]
        known = f"DBT.{name}" in self.pages or f"DBT.{name}" in self.tables
        return f"DBT.{name}" if known and self.same[name] == 1 else f"HADOOP.{path}"

    def table(self, key: str) -> str:
        at, entry = self.node(key), self.catalog.tables[key]
        if at not in self.tables:
            listed = self.catalog.schema.tables.get(entry.path) if entry.system != HADOOP else None
            columns = [{"name": c.name, "type": c.type, "nullable": c.nullable, "comment": c.comment} for c in listed.columns.values()] if listed else []
            owner = entry.path.rpartition(".")[0]
            self.tables[at] = {"id": at, "database": "", "owner": owner, "name": entry.name, "kind": "TABLE", "primaryKey": [], "uniques": [], "columns": columns}
        return at

    def input(self, node: str, name: str, join: str = "FROM") -> dict:
        return {"node": node, "name": name.lower(), "alias": "", "join": join, "on": [], "extra": []}

    # ---------- programs ----------

    def add_jobs(self, p: Program) -> None:
        if p.jobs:
            for page in self.own_pages(p):
                if not page.get("package") or len(self.own_pages(p)) == 1:
                    page["when"] = "; ".join(when(j) for j in p.jobs[:3])

    def add_words(self, p: Program, page: dict) -> None:
        said = purpose(p, page["name"].rpartition(".")[2])
        if said:
            page["says"] = said

    def own_pages(self, p: Program) -> list[dict]:
        if p.kind == MODEL:
            return [self.pages[f"DBT.{p.name.upper()}"]] if f"DBT.{p.name.upper()}" in self.pages else []
        path = f"{p.owner}.{p.name}" if p.owner else p.id
        return [x for i, x in self.pages.items() if i in (p.id, path) or ":" in i and (i.split(":", 1)[1] == path or i.split(":", 1)[1].startswith(path + "."))]

    def add_missed(self, p: Program) -> None:
        """Tables of a SQL file that its steps do not show, for example when two tables share one alias."""
        page, text = self.pages[p.id], p.text.split("\n")
        seen = {n for s in page["steps"] for n in [s.get("target"), *(i["node"] for a in s["arms"] for i in a["inputs"])]}
        for key in [*p.reads, *p.writes]:
            self.table(key)
        missed = [k for k in self.catalog.inputs(p) if self.node(k) not in seen]
        for key in missed:
            at, name, line = self.node(key), self.catalog.tables[key].name.lower(), p.reads[key][0]
            page["steps"].append({"id": f"{p.id}#query {name}", "name": f"query {name}", "line": line, "sql": text[line - 1], "verb": "query", "to": name, "within": [], "after": [], "keys": None,
                                  "branch": False, "unread": True, "arms": [{"inputs": [self.input(at, name)], **EMPTY}],
                                  "columns": [{"name": "*", "how": "star", "exprs": ["mọi cột được dùng"], "uses": [[at, "*"]]}]})
        if missed:
            page["notes"] = [*p.notes, "Có đọc " + ", ".join(self.catalog.tables[k].path for k in missed[:6]) + " nhưng tool chưa rõ cột nào lấy từ đó. Hay gặp khi hai bảng dùng chung một tên tắt."]
        elif p.notes:
            page["notes"] = list(p.notes)

    def add_file(self, p: Program) -> None:
        """A Python file: its SELECTs, what it writes and which procedures it calls, in the order of the lines."""
        source, steps, covered = p.text.split("\n"), [], set()
        views = {view.upper(): holder for holder, view in TEMP_VIEW.findall(p.text)}
        reader = read_python(p.text, p.shared) if p.kind != QUERY else None
        asked: dict[int, tuple[str, tuple[str, ...] | None]] = {}  # line of a SELECT: its key and columns
        ends: dict[str, str] = {}  # key of a SELECT: the id of its last step
        made: dict[str, str] = {}
        taken: set[str] = set()

        def new(verb: str, to: str, lines: list[int], **more) -> dict:
            step_id, n = f"{p.id}#{verb} {to}", 2
            while any(s["id"] == step_id for s in steps):
                step_id, n = f"{p.id}#{verb} {to} {n}", n + 1
            first, last = min(lines), max(lines)
            last = last if last - first < 60 else first
            step = {"id": step_id, "name": f"{verb} {to}", "line": first, "sql": "\n".join(source[first - 1:last]), "verb": verb, "to": to, "within": [], "after": [],
                    "arms": [{"inputs": [], **EMPTY}], "columns": [], "keys": None, "branch": False, **more}
            steps.append(step)
            return step

        names = {self.catalog.tables[k].name: k for k in p.reads}
        elsewhere = [(text.replace(UNKNOWN, "{gia_tri}"), line, "") for text, line in dict.fromkeys(reader.foreign) if SELECT.match(text)] if reader else []
        for i, (body, first, holder) in enumerate(queries(p.text, reader.whole) + elsewhere if reader else [(p.text.strip().rstrip(";"), 1, "kết quả")] if SELECT.match(p.text) else []):
            schema = Schema()
            try:
                add_models(schema, {f"cau_{i}": body}, "")
                inner = schema.pipelines[0]["steps"]
            except Exception:  # the reader is made for dbt files; what it cannot read is still listed below by table
                continue
            title = holder or f"câu SQL {i + 1}"
            # A notebook fills the same variable many times: every time is a step of its own.
            ids: dict[str, str] = {}
            for s in inner:
                step_id, n = f"{p.id}#{title} {s['name']}", 2
                while step_id in taken:
                    step_id, n = f"{p.id}#{title} {s['name']} {n}", n + 1
                taken.add(step_id)
                ids[s["id"]] = step_id

            def place(node: str, ids=ids) -> str:
                if node in ids:
                    return ids[node]
                name = node.split(".")[-1]
                if reader and name in reader.views:
                    return f"VIEW.{name}"
                if name in names:
                    covered.add(names[name])
                    return self.table(names[name])
                return made.get(views.get(name, name).upper(), f"FILE.{node.split('.', 1)[-1]}")
            for s in inner:
                end = s["id"] == schema.pipelines[0]["result"]
                s["id"], s["line"] = ids[s["id"]], s["line"] + first - 1
                for arm in s["arms"]:
                    arm["inputs"] = [x for x in arm["inputs"] if x["node"] != "DBT.DUAL"]
                    for one in [*arm["inputs"], *(arm.get("repeat") or [])]:
                        one["node"] = place(one["node"])
                for c in s["columns"]:
                    c["uses"] = [[place(node), used] for node, used in c["uses"]]
                    if "lines" in c:
                        c["lines"] = [n + first - 1 for n in c["lines"]]
                    if "unsure" in c:
                        c["unsure"] = [[name, [place(node) for node in nodes]] for name, nodes in c["unsure"]]
                if end:
                    s.update(name=title, verb="query", to=title, within=[], after=[])
                    made[holder.upper()] = s["id"]
                    known = [c["name"] for c in s["columns"]]
                    asked[first], ends[f"q:{i}"] = (f"q:{i}", None if "*" in known or not known else tuple(known)), s["id"]
                if (body, first, holder) in elsewhere:  # its text is in another file: show the line that runs it
                    s.update(line=first, sql=source[first - 1])
                    for c in s["columns"]:
                        c.pop("code", None)
                        c.update(at=[[first, first]], lines=[first])
                steps.append(s)
        results = [s for s in steps if s.get("verb") == "query"]
        fills: dict[str, list[str]] = {}
        told: list[str] = []
        if reader:
            more, fills, told = self.add_frames(p, reader, asked, ends, names, covered, taken, source)
            steps += more
            shown = {}
            for view, place_ in told.pop() if told else []:
                shown[view] = place_
            for s in steps:
                for one in [x for arm in s["arms"] for x in [*arm["inputs"], *(arm.get("repeat") or [])]]:
                    one["node"] = self.view_at(one["node"], s["line"], shown, views, made)
                for c in s["columns"]:
                    c["uses"] = [[self.view_at(node, s["line"], shown, views, made), used] for node, used in c["uses"]]
        for key in self.catalog.inputs(p):
            if key not in covered:
                at, name = self.table(key), self.catalog.tables[key].name.lower()
                step = new("query", name, [p.reads[key][0]], unread=True)
                step["arms"][0]["inputs"] = [self.input(at, name)]
                step["columns"] = [{"name": "*", "how": "star", "exprs": ["mọi cột được dùng"], "uses": [[at, "*"]]}]
                results.append(step)
        for key, lines in p.writes.items():
            at, name = self.table(key), self.catalog.tables[key].name.lower()
            step = new("save", name, [lines[-1]], target=at)
            from_here = [s for s in steps if s["id"] in fills.get(key.split(".")[-1].split(":")[-1], [])]
            alone = results
            if from_here:
                results = from_here
            step["arms"][0]["inputs"] = [self.input(s["id"], s.get("to") or s["name"]) for s in results if at not in [i["node"] for a in s["arms"] for i in a["inputs"]]]
            columns: dict[str, dict] = {}
            for s in results:
                for c in s["columns"]:
                    if c["name"] != "*":
                        columns.setdefault(c["name"], {"name": c["name"], "how": "copy", "exprs": [c["name"].lower()], "uses": []})["uses"].append([s["id"], c["name"]])
            loose = [s["id"] for s in results if any(c["name"] == "*" for c in s["columns"])]
            step["columns"] = [*columns.values(), *([{"name": "*", "how": "star", "exprs": ["các cột khác"], "uses": [[i, "*"] for i in loose]}] if loose else [])]
            results = alone
        for target, lines in p.calls.items():
            for said in sorted(p.called[target]):
                program = self.catalog.programs[target]
                full = f"{program.owner}.{said}"
                called = next((i for i in self.pages if i.split(":", 1)[-1] == full), "")
                new("call", said.lower(), [lines[0]], **({"calls": called} if called else {}))
        if not steps:
            return
        steps.sort(key=lambda s: (p.kind == QUERY and s.get("verb") == "save", s["line"], s.get("verb") in ("save", "call")))  # CREATE TABLE stands above its SELECT
        if any(s.get("python") for s in steps):  # a function stands above the line that calls it: show a step after what it reads
            steps = self.in_order(steps)
        notes = [*p.notes, *told]
        if len(p.writes) > 1 and len(results) > 1 and not all(k.split(".")[-1].split(":")[-1] in fills for k in p.writes):
            notes.append("File này ghi nhiều bảng. Tool chưa phân biệt được câu SQL nào đi vào bảng nào, nên nối tất cả.")
        if p.unsure:
            notes.append("Chưa chắc chắn: " + ", ".join(sorted(self.catalog.tables[k].path for k in p.unsure)[:6]) + ". Tên bảng nằm trong chuỗi mà tool không thấy lệnh nào dùng rõ ràng.")
        last = [s for s in steps if "target" in s] or results or steps
        self.listed.add(p.id)
        self.pages[p.id] = {"id": p.id, "name": p.name, "kind": {NOTEBOOK: "NOTEBOOK", QUERY: "SQL"}.get(p.kind, "SCRIPT"), "owner": "", "database": "", "path": p.path,
                            "sql": p.text, "offset": 0, "result": last[-1]["id"], "steps": steps, **({"notes": notes} if notes else {})}

    @staticmethod
    def view_at(node: str, line: int, shown: dict, views: dict, made: dict) -> str:
        """A temporary view can be made again: the last one above this line counts."""
        if not node.startswith("VIEW."):
            return node
        name = node[5:]
        above = [at for first, at in shown.get(name, []) if first <= line] or [at for _, at in shown.get(name, [])][:1]
        return above[-1] if above else made.get(views.get(name, name).upper(), f"FILE.{name}")

    @staticmethod
    def in_order(steps: list[dict]) -> list[dict]:
        by_id, done, order = {s["id"]: s for s in steps}, set(), []
        for step in steps:
            stack = [(step, False)]
            while stack:
                at, ready = stack.pop()
                if ready:
                    order.append(at)
                elif at["id"] not in done:
                    done.add(at["id"])
                    stack.append((at, True))
                    stack += [(by_id[x["node"]], False) for arm in reversed(at["arms"]) for x in reversed(arm["inputs"]) if x["node"] in by_id]
        return order

    def add_frames(self, p: Program, reader: PythonReader, asked: dict, ends: dict, names: dict, covered: set, taken: set, source: list[str]) -> tuple[list[dict], dict[str, list[str]], list]:
        """Formulas written in Python, as steps: the steps, which of them fill a table, and notes. The last note is the list of views."""
        outside = {n: Function(node, shift, True) for n, (node, shift) in (p.shared.functions if p.shared else {}).items() if n not in reader.functions}

        def columns_of(name: str):
            key = names.get(name.split(".")[-1])
            listed = self.catalog.schema.tables.get(self.catalog.tables[key].path) if key and self.catalog.tables[key].system != HADOOP else None
            return tuple(listed.columns) if listed and listed.columns else None
        try:
            told: Result = read_frames(reader.trees, asked, reader.saves, outside, columns_of)
        except Exception:  # a kind of Python nobody thought of must not hide the rest of the file
            return [], {}, ["Có phép tính viết bằng Python mà tool chưa đọc được, xem code bên phải.", []]
        by_key = {m.key: m for m in told.models}
        roots = [x for found in told.saves.values() for x in found] + [x for _, _, x in told.views]
        wanted, queue = set(), list(roots or by_key)
        while queue:
            key = queue.pop()
            if key not in wanted:
                wanted.add(key)
                queue += by_key[key].needs if key in by_key else []
        slug = lambda key: re.sub(r"\W", "_", key)
        columns = {key: cols for key, cols in asked.values()}
        texts = {slug(k): f"SELECT {', '.join(columns.get(k) or ()) or '*'} FROM {{{{ source('goc', 'g_{slug(k)}') }}}}" for m in told.models if m.key in wanted for k in m.needs if k not in by_key}
        texts.update({slug(m.key): m.sql for m in told.models if m.key in wanted})
        schema, places, steps = Schema(), {}, []
        if any(k in by_key for k in wanted):
            try:
                add_models(schema, texts, "")
            except Exception:
                return [], {}, ["Có phép tính viết bằng Python mà tool chưa đọc được, xem code bên phải.", []]

        def place(key: str) -> str:
            if key in places:
                return places[key]
            kind, _, name = key.partition(":")
            if kind == "q":
                return ends[key]
            if kind == "t":
                short = name.split(".")[-1]
                if short in reader.views:
                    return f"VIEW.{short}"
                if short in names:
                    covered.add(names[short])
                    return self.table(names[short])
            return f"FILE.{name}" if kind != "x" else f"FILE.câu SQL dòng {name}"
        times: dict[str, int] = defaultdict(int)  # the same variable is often filled again
        for _, _, holder in queries(p.text, reader.whole):
            times[holder] += 1
        for m in told.models:
            if m.key in wanted:
                times[m.name] += 1
                m.name += f" (lần {times[m.name]})" if times[m.name] > 1 else ""
                step_id, n = f"{p.id}#{m.name}", 2
                while step_id in taken:
                    step_id, n = f"{p.id}#{m.name} {n}", n + 1
                taken.add(step_id)
                places[m.key] = step_id
        home = {f"DBT.{slug(k).upper()}": k for m in told.models for k in [m.key, *m.needs]}
        pages = {x["id"]: x for x in schema.pipelines}
        for m in told.models:
            page = pages.get(f"DBT.{slug(m.key).upper()}") if m.key in wanted else None
            if page is None:
                continue
            step = next(s for s in page["steps"] if s["id"] == page["result"])
            within = {s["id"]: s["arms"][0]["inputs"][0]["node"] for s in page["steps"] if s is not step and s["arms"] and s["arms"][0]["inputs"]}  # the other side of left_semi and left_anti

            def fix(node: str) -> str:
                node = within.get(node, node)
                return place(home[node]) if node in home else node
            for arm in step["arms"]:
                for k in m.needs:  # conditions name the frame, not the short name used while reading
                    arm["where"] = [re.sub(rf"\b{slug(k)}\b", re.sub(r" kết quả$", "", place(k).split("#")[-1].split(".")[-1]), w) for w in arm["where"]]
                for one in arm["inputs"]:
                    one["node"] = fix(one["node"])
                    one["name"] = one["node"].split("#")[-1].split(".")[-1].lower() if "#" not in one["node"] else one["node"].split("#", 1)[-1]
            for c in step["columns"]:
                c["uses"] = [[fix(node), used] for node, used in c["uses"]]
                c.pop("code", None)
                first, last = m.at.get(c["name"].lower()) or m.at.get(c["name"]) or next((x for n, x in m.at.items() if n.upper() == c["name"]), (0, 0))
                c["lines"] = [first or m.first]
                if first or c["how"] == "calc":
                    c["at"] = [[first or m.first, last or m.first]]
            step.update(id=places[m.key], name=m.name, line=m.first, sql="\n".join(source[m.first - 1:m.last]), marks=[[text, line] for text, line in m.marks], python=True, **({"unread": True} if m.unread else {}))
            steps.append(step)
        fills = {}
        for table, found in told.saves.items():
            fills.setdefault(table.split(".")[-1], []).extend(place(k) for k in found if not k.startswith(("t:", "x:", "file:")))
        shown: dict[str, list] = {}
        for line, view, key in told.views:
            shown.setdefault(view, []).append((line, place(key)))
        return steps, {k: v for k, v in fills.items() if v}, [*told.notes[:12], list(shown.items())]

    # ---------- tables that files fill ----------

    def fill_tables(self) -> None:
        used: dict[str, set[str]] = defaultdict(set)
        for page in self.pages.values():
            for step in page["steps"]:
                for c in step["columns"]:
                    for node, name in c["uses"]:
                        if name not in ("*", "#rows"):
                            used[node].add(name)
        for page in [p for i, p in self.pages.items() if i in self.listed]:
            for step in [s for s in page["steps"] if "target" in s]:
                at = step["target"]
                table = self.tables[at]
                if at not in self.pages:
                    self.pages[at] = {"id": at, "name": table["name"], "kind": "TABLE", "owner": table["owner"], "database": "", "sql": "", "result": f"{at}#bảng",
                                      "steps": [{"id": f"{at}#bảng", "name": table["name"].lower(), "line": 1, "sql": "", "arms": [{"inputs": [], **EMPTY}], "columns": [], "keys": None, "branch": False}]}
                own = self.pages[at]
                last = next(s for s in own["steps"] if s["id"] == own["result"])
                last["arms"][0]["inputs"].append(self.input(step["id"], page["name"]))
                known = {c["name"]: c for c in last["columns"]}
                named = [c["name"] for c in step["columns"] if c["name"] != "*"]
                loose = any(c["name"] == "*" for c in step["columns"])
                for name in dict.fromkeys([*[c["name"] for c in table["columns"]], *named, *sorted(used[at])]):
                    if name not in known:
                        known[name] = {"name": name, "how": "copy", "exprs": [name.lower()], "uses": []}
                        last["columns"].append(known[name])
                    if name in named or loose:
                        known[name]["uses"].append([step["id"], name])
                have = {c["name"] for c in table["columns"]}
                table["columns"] += [{"name": n, "type": "", "nullable": True, "comment": ""} for n in known if n not in have and n != "*"]

    # ---------- only what belongs to the question ----------

    def opening(self, start: str = "") -> str:
        """The page to open first."""
        start = start or self.start
        if not start:
            return ""
        if start in self.catalog.tables:
            at = self.node(start)
            return f"file/{at}" if at in self.pages else f"source/{at}"
        p = self.catalog.programs[start]
        said = {name for c in self.catalog.callers(p.id) for name in c.called[p.id]}
        own = sorted(self.own_pages(p) or [self.pages[p.id]] if p.id in self.pages or self.own_pages(p) else [],
                     key=lambda x: (x["name"].upper() not in said, not any("calls" in s for s in x["steps"]), -len(x["steps"])))
        return f"file/{own[0]['id']}" if own else ""

    def near_to(self, start: str) -> set[str]:
        home = {s["id"]: i for i, page in self.pages.items() for s in page["steps"]}
        ups, downs, callers = defaultdict(set), defaultdict(set), defaultdict(set)
        for i, page in self.pages.items():
            for step in page["steps"]:
                for one in [x for arm in step["arms"] for x in arm["inputs"]]:
                    at = home.get(one["node"], one["node"])
                    if at in self.pages and at != i:
                        ups[i].add(at)
                        downs[at].add(i)
                if step.get("calls") in self.pages:
                    callers[step["calls"]].add(i)
        first = self.opening(start).partition("/")[2]
        kept = [first] if first in self.pages else sorted(downs[first]) or [i for i, page in self.pages.items() if any(x["node"] == first for s in page["steps"] for a in s["arms"] for x in a["inputs"])]
        kept = kept[:12]
        below = list(dict.fromkeys(d for i in kept for d in sorted(downs[i])))[:8]
        queue = [*kept, *sorted(callers[first])]
        while queue and len(kept) < MAX_PAGES - len(below):
            at = queue.pop(0)
            for one in [at, *sorted(ups[at]), *(sorted(callers[at])[:2] if at in ups or at == first else [])]:
                if one not in kept and len(kept) < MAX_PAGES - len(below):
                    kept.append(one)
                    queue.append(one)
        for one in below:
            kept += [x for x in [one, *[d for d in sorted(downs[one]) if self.pages[d].get("kind") == "TABLE"][:2]] if x not in kept][:max(0, MAX_PAGES - len(kept))]
        return set(kept)

    def json(self) -> dict:
        catalog, shown, near = self.catalog, {}, "" if self.start and not self.front else self.start or self.catalog.example()
        for key, entry in catalog.tables.items():
            at = self.node(key)
            if at in self.tables or at in self.pages:
                notes = [{k: n[k] for k in ("title", "text", "own")} for n in catalog.notes_about(key, 4)] if self.whole or key == self.start else []
                if entry.comment or notes:
                    shown[at] = {"comment": entry.comment, "notes": notes}
        # Tables that some code does fill, but too far away to be read for this picture.
        read = {i["node"] for page in self.pages.values() for s in page["steps"] for a in s["arms"] for i in a["inputs"]} - set(self.pages)
        further = sorted({at for at, e in ((self.node(k), e) for k, e in catalog.tables.items() if e.writers) if at in read and not any(w in self.pages for w in e.writers)})
        return {"tables": list(self.tables.values()), "relations": [], "objects": [], "warnings": self.warnings, "pipelines": list(self.pages.values()), "live": True,
                "lookup": {"start": "" if self.front else self.start, "open": "" if self.front else self.opening(), "versus": self.node(self.versus) if self.versus in catalog.tables else "", "near": self.node(near) if near else "", "whole": self.whole, "further": further, "about": shown, **summary(catalog)}}


def summary(catalog: Catalog) -> dict:
    counts: dict[str, int] = defaultdict(int)
    for p in catalog.programs.values():
        counts[p.area] += 1
    for e in catalog.tables.values():
        counts[f"{e.system} tables"] += 1
    return {"folders": [f.resolve().name for f in catalog.folders], "counts": counts, "top": [catalog.table_line(e) for e in catalog.most_used()[:12]], "first": next((x for x in catalog.search("", 20, "oracle") if x["type"] == "program" and x["writes"]), None), "skipped": catalog.skipped[:50]}


