"""Find which tables a piece of code reads and writes: SQL, PL/SQL, dbt models, Python and notebooks. Nothing is executed."""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field

from .sqljoins import TOKEN

ORACLE, HADOOP = "oracle", "hadoop"
READ, WRITE, CALL = "read", "write", "call"
LIST_ENDS = {"WHERE", "GROUP", "ORDER", "HAVING", "CONNECT", "START", "UNION", "MINUS", "INTERSECT", "EXCEPT", "SELECT", "SET", "LOOP",
             "FETCH", "MODEL", "INTO", "VALUES", "WHEN", "RETURNING", "WINDOW", "QUALIFY", "LIMIT", "BEGIN", "END", "IF", "THEN", "IS"}
NOT_A_TABLE = LIST_ENDS | {"TABLE", "LATERAL", "ONLY", "DUAL", "FROM", "JOIN", "ON", "USING", "XMLTABLE", "JSON_TABLE", "UNNEST", "EXPLODE", "WITH",
                           "THE", "OF", "OR", "AND", "NOT", "EXISTS"}
FROM_INSIDE = {"EXTRACT", "TRIM", "SUBSTRING", "SUBSTR", "OVERLAY", "POSITION"}
SQL_START = re.compile(r"\s*(?:--[^\n]*\n\s*|/\*.*?\*/\s*)*\(?\s*(?:SELECT|WITH|INSERT|MERGE|UPDATE|DELETE|TRUNCATE|CREATE|BEGIN|DECLARE|CALL|DROP)\b", re.I | re.S)
MAX_DEPTH = 3


@dataclass
class Hit:
    """One table (or program) that a piece of code touches."""
    system: str
    name: str  # upper case, dotted, without the db link
    how: str
    line: int
    sure: bool = True


@dataclass
class Found:
    hits: list[Hit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def line_counter(text: str):
    """Line number of a position; positions must be asked in increasing order."""
    state = [0, 1]

    def line(at: int) -> int:
        if at < state[0]:
            return text.count("\n", 0, at) + 1
        state[1] += text.count("\n", state[0], at)
        state[0] = at
        return state[1]
    return line


def as_procedure(text: str, owner: str, name: str) -> str:
    """A handwritten SQL file as the body of a procedure, so that the reader for procedures can unfold it. Every line keeps its number."""
    def plain(body: str) -> str:
        body = re.sub(r"\{\s*(\w+)\s*\}", lambda m: f":{m[1]}" + " " * (len(m[0]) - len(m[1]) - 1), body)  # {thang} is filled in by Python
        return re.sub(r"&&?(\w+)\.?", r":\1", body)

    text = re.sub(r"^(?:#.*|\s*/\s*|\s*(?:SET\s+(?:DEFINE|ECHO|SERVEROUTPUT|FEEDBACK|TIMING)|PROMPT|SPOOL|WHENEVER|REM|EXIT)\b.*)$", "", text, flags=re.M | re.I)
    pieces, at = [], 0
    for match in TOKEN.finditer(text):
        if match.lastgroup == "skip" or match.group("string") is not None:
            pieces += [plain(text[at:match.start()]), match.group()]
            at = match.end()
    text = "".join([*pieces, plain(text[at:])])
    text = re.sub(r"(\bINSERT\b(?:\s|/\*.*?\*/)*\bINTO\s+[\w$#.\"]+\s+)AS(\s+(?:WITH|SELECT)\b)", r"\1  \2", text, flags=re.I | re.S)
    text = re.sub(r"\bCREATE\s+(?:GLOBAL\s+TEMPORARY\s+|PRIVATE\s+TEMPORARY\s+)?TABLE(\s+[\w$#.\"]+)([^;()]*?)\bAS(\s*\(?\s*(?:WITH|SELECT)\b)",
                  lambda m: f"INSERT INTO{m[1]}" + "\n" * m[0][:m.start(3) - m.start()].count("\n") + m[3], text, flags=re.I)
    return f"PROCEDURE {owner + '.' if owner else ''}{name} IS BEGIN {text}\n;END;"


def scan_sql(text: str, system: str, first_line: int = 1, depth: int = 0) -> Found:
    """Walk the tokens once. Names of WITH blocks are left out, strings that hold a whole statement are read too."""
    found, tokens, starts = Found(), [], []
    for match in TOKEN.finditer(text):
        kind = "string" if match.group("string") is not None else match.lastgroup
        if kind == "skip":
            continue
        word = match.group()
        tokens.append((kind, word.upper() if kind == "word" else word[1:-1].upper() if kind == "quoted" else word))
        starts.append(match.start())
    line, total = line_counter(text), len(tokens)
    local: set[str] = set()  # names made by WITH, until the statement ends
    stack: list[list] = [[False, False]]  # for each open bracket: [waiting for a table, inside a FROM list]
    several = False  # INSERT ALL has many INTO

    def dotted(i: int) -> tuple[str, int]:
        parts = []
        while i < total and tokens[i][0] in ("word", "quoted"):
            parts.append(tokens[i][1])
            if i + 2 < total and tokens[i + 1] == ("op", ".") and tokens[i + 2][0] in ("word", "quoted"):
                i += 2
                continue
            i += 1
            break
        return ".".join(parts), i

    def add(i: int, how: str) -> int:
        name, after = dotted(i)
        if name and not ("." not in name and name in local):
            found.hits.append(Hit(system, name, how, line(starts[i]) + first_line - 1))
        return after

    def filled_at_once(i: int) -> bool:  # CREATE TABLE ... AS SELECT; a plain CREATE TABLE writes no rows
        end = next((k for k in range(i, total) if tokens[k] == ("op", ";")), total)
        return any(tokens[k][1] == "AS" and [t[1] for t in tokens[k + 1:k + 3] if t[1] != "("][:1] in (["SELECT"], ["WITH"]) for k in range(i, end - 1))

    i = 0
    while i < total:
        kind, word = tokens[i]
        frame = stack[-1]
        before = tokens[i - 1] if i else ("", "")
        if kind == "op":
            if word == "(":
                inner = i + 1 < total and tokens[i + 1][1] not in ("SELECT", "WITH")
                stack.append([frame[0] and inner, False])
                frame[0] = False
            elif word == ")":
                if len(stack) > 1:
                    stack.pop()
            elif word == ",":
                frame[0] = frame[1]
            elif word == ";":
                stack, several = [[False, False]], False
                local = set()
            i += 1
            continue
        if kind == "string":
            body = word[1:-1].replace("''", "'") if word[:1] == "'" else ""
            if depth < MAX_DEPTH and len(body) > 12 and SQL_START.match(body):
                at = line(starts[i]) + first_line - 1
                inside = scan_sql(body, system, at, depth + 1)
                # A statement put together from pieces can end in half a name.
                glued = i + 1 < total and tokens[i + 1] == ("op", "||")
                last = body.rstrip()[-1:] if glued and not body[-1:].isspace() else ""
                if last and inside.hits and re.search(r"[\w$#.]$", last) and body.upper().endswith(inside.hits[-1].name):
                    inside.hits.pop()
                    glued = True
                found.hits += inside.hits
                if glued:
                    found.notes.append(f"dòng {at}: SQL ghép chuỗi, có thể thiếu bảng")
            i += 1
            continue
        if frame[0] and kind in ("word", "quoted"):
            if kind == "quoted" or word not in NOT_A_TABLE:
                name, after = dotted(i)
                frame[0], frame[1] = False, True
                if after < total and tokens[after] == ("op", "("):  # a function that returns rows
                    i = after
                    continue
                add(i, READ)
                if after < total and tokens[after] == ("op", "@"):
                    after = dotted(after + 1)[1]
                i = after
                continue
            if word in ("TABLE", "XMLTABLE", "JSON_TABLE", "UNNEST", "EXPLODE"):
                frame[0], frame[1] = False, True
            elif word not in ("LATERAL", "ONLY"):
                frame[0] = False
        if kind != "word" or before == ("op", "."):
            i += 1
            continue
        after = tokens[i + 1] if i + 1 < total else ("", "")
        if word == "FROM":
            opener = i
            if len(stack) > 1:  # EXTRACT(YEAR FROM x) is not a table
                level, opener = 0, i - 1
                while opener >= 0 and (level or tokens[opener] != ("op", "(")):
                    level += (tokens[opener] == ("op", ")")) - (tokens[opener] == ("op", "("))
                    opener -= 1
            inside = len(stack) > 1 and opener > 0 and tokens[opener - 1][1] in FROM_INSIDE
            if not inside and before[1] not in ("DISTINCT", "DELETE"):
                frame[0] = True
        elif word == "JOIN":
            frame[0] = True
        elif word == "USING" and after != ("op", "(") or word == "USING" and i + 2 < total and tokens[i + 2][1] in ("SELECT", "WITH", "("):
            frame[0] = True
        elif word in LIST_ENDS:
            frame[0] = frame[1] = False
        target = 0
        if word == "INSERT":
            several = after[1] in ("ALL", "FIRST")
        elif word == "INTO" and (before[1] in ("INSERT", "MERGE") or several):
            target = i + 1
        elif word == "OVERWRITE" and before[1] == "INSERT":
            target = i + 1
        elif word == "UPDATE" and before[1] not in ("FOR", "OR", "BEFORE", "AFTER", "OF") and after[1] not in ("SET", "OF", "OR", "ON", "SKIP"):
            target = i + 1
        elif word == "DELETE" and before[1] not in ("OR", "BEFORE", "AFTER", "ON") and after[1] not in ("WHERE", "OR", "ON", "CASCADE"):
            target = i + 1 + (after[1] == "FROM")
        elif word == "TRUNCATE" and after[1] == "TABLE":
            target = i + 2
        elif word == "TABLE" and before[1] in ("CREATE", "REPLACE", "EXTERNAL") and (depth or system == HADOOP or filled_at_once(i)):
            target = i + 1
        elif word == "AS" and after == ("op", "(") and i + 2 < total and tokens[i + 2][1] in ("SELECT", "WITH", "("):
            back = i - 1  # name AS (SELECT ...) or name (a, b) AS (SELECT ...)
            if tokens[back] == ("op", ")"):
                while back > 0 and tokens[back] != ("op", "("):
                    back -= 1
                back -= 1
            if back > 0 and tokens[back][0] in ("word", "quoted") and (tokens[back - 1][1] in ("WITH", "RECURSIVE", ",")):
                local.add(tokens[back][1])
        if target:
            while target < total and tokens[target][1] in ("TABLE", "IF", "NOT", "EXISTS"):
                target += 1
            if target < total and tokens[target][0] in ("word", "quoted") and tokens[target][1] not in NOT_A_TABLE:
                end = add(target, WRITE)
                frame[0] = False
                if end < total and tokens[end] == ("op", "@"):
                    end = dotted(end + 1)[1]
                i = end
                continue
        elif system == ORACLE and (i + 1 >= total or after[1] in ("(", ";", ".")) and word not in NOT_A_TABLE and before[1] not in ("END", "PROCEDURE", "FUNCTION"):
            name, end = dotted(i)
            if end >= total or tokens[end][1] in ("(", ";"):
                found.hits.append(Hit(system, name, CALL, line(starts[i]) + first_line - 1))
                i = end
                continue
        i += 1
    return found


# ---------- dbt ----------

REF = re.compile(r"\bref\s*\(\s*['\"]([^'\"]+)['\"](?:\s*,\s*['\"]([^'\"]+)['\"])?")
FROM_SOURCE = re.compile(r"\bsource\s*\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]")
JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.S)


def scan_dbt(text: str, model: str) -> Found:
    found = Found([Hit(HADOOP, model.upper(), WRITE, 1)])
    text = re.sub(r"\{#.*?#\}", lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)
    line = line_counter(text)
    for match in REF.finditer(text):
        found.hits.append(Hit(HADOOP, (match[2] or match[1]).upper(), READ, line(match.start())))
    line = line_counter(text)
    for match in FROM_SOURCE.finditer(text):
        found.hits.append(Hit(HADOOP, f"{match[1]}.{match[2]}".upper(), READ, line(match.start())))
    # Tables written out by name; a ref becomes a bracket so that it is not counted twice.
    plain = JINJA.sub(lambda m: "(" + re.sub(r"[^\n]", " ", m.group()[2:]) + ")" if m.group()[1] == "{" else re.sub(r"[^\n]", " ", m.group()), text)
    found.hits += [h for h in scan_sql(plain, HADOOP).hits if h.how == READ]
    return found


# ---------- Python ----------

CELL = re.compile(r"^# --- \[\d+\] (\w+) ---[ \t]*$", re.M)
HIDDEN = "<REDACTED>"
MAGIC = re.compile(r"^[ \t]*[%!].*$", re.M)
QUOTED = re.compile(r"[fFrRbB]{0,2}(\"\"\"|''')(.*?)\1", re.S)
TEMP_VIEW = re.compile(r"(?:TempView|registerTempTable)\(\s*[\"'](\w+)[\"']")  # also in a line that is commented out now
FRAME = re.compile(r"DF\d*(?:_\w+)?|\w+_DF")  # how people name a result in memory
TABLE_NAME = re.compile(r"[A-Za-z_][\w$#]*(?:\.[A-Za-z_][\w$#]*){0,3}")
UNKNOWN = "\x00"


def notebook_cells(text: str) -> list[tuple[str, str, int]]:
    """(kind, code, first line). Lines are counted over all code cells, the way the notebook is shown on the page."""
    cells, at = [], 1
    for cell in json.loads(text).get("cells", []):
        source = cell.get("source", "")
        source = source if isinstance(source, str) else "".join(source)
        if source.strip():
            cells.append((cell.get("cell_type", "code"), source, at + 1))
            at += source.count("\n") + 3
    return cells


def notebook_text(text: str) -> str:
    """The cells of a notebook as one text, without results: they may hold data."""
    return "\n\n".join(f"# --- [{i}] {kind} ---\n{source}" for i, (kind, source, _) in enumerate(notebook_cells(text)))


def text_cells(text: str) -> list[tuple[str, str, int]]:
    marks = list(CELL.finditer(text))
    if not marks:
        return [("code", text, 1)]
    ends = [m.start() for m in marks[1:]] + [len(text)]
    return [(m[1], text[m.end() + 1:end], text.count("\n", 0, m.end() + 1) + 1) for m, end in zip(marks, ends)]


def mend(code: str, closing: str = ")") -> str:
    """Tools that hide passwords often take the comma or bracket after them along. Put those back, line by line."""
    lines = code.split("\n")
    for i, line in enumerate(lines):
        if HIDDEN not in line:
            continue
        line = re.sub(HIDDEN + r"[ \t]+(?=[^\s,)#])", "0, ", line.rstrip()).replace(HIDDEN, "0")
        level = line.count("(") - line.count(")")
        if level < 0:
            line = re.sub(r"=[ \t]*", "= hidden(", line, count=1)
        elif line.endswith("0"):
            line += "):" if level > 0 and line.lstrip().startswith("def ") else closing if level > 0 else ","
        lines[i] = line
    return "\n".join(lines)


def parsed(code: str) -> ast.Module | None:
    for closing in (")", ","):
        try:
            return ast.parse(mend(code, closing))
        except (SyntaxError, ValueError, RecursionError):
            continue
    return None


class PythonReader(ast.NodeVisitor):
    """Follows strings from where they are written to the call that uses them, also through the file's own functions."""

    def __init__(self):
        self.values: dict[str, list[tuple[str, int]]] = {}
        self.dicts: dict[str, dict[str, ast.expr]] = {}
        self.wrappers: dict[str, dict] = {}
        self.views: set[str] = set()
        self.used: set[int] = set()
        self.strings: list[tuple[str, int]] = []
        self.found = Found()
        self.shift = self.branch = 0
        self.params: list[str] = []
        self.current: dict | None = None

    # what a value can be

    def texts(self, node, depth: int = 0) -> list[tuple[str, int]]:
        """The strings this expression can be, each with its line."""
        if node is None or depth > 6:
            return []
        line = getattr(node, "lineno", 1) + self.shift
        if isinstance(node, ast.Constant):
            return [(node.value, line)] if isinstance(node.value, str) else []
        if isinstance(node, ast.JoinedStr):
            parts = [""]
            for piece in node.values:
                options = [UNKNOWN]
                if isinstance(piece, ast.Constant):
                    options = [str(piece.value)]
                elif isinstance(piece, ast.FormattedValue):
                    options = [t for t, _ in self.texts(piece.value, depth + 1)][:3] or [UNKNOWN]
                parts = [p + o for p in parts for o in options][:6]
            return [(p, line) for p in parts]
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            left, right = self.texts(node.left, depth + 1), self.texts(node.right, depth + 1)
            if isinstance(node.op, ast.Mod):
                return left
            return [(a + b, at) for a, at in left or [(UNKNOWN, line)] for b, _ in right or [(UNKNOWN, line)]][:6]
        if isinstance(node, ast.Name):
            return list(self.values.get(node.id, []))
        if isinstance(node, ast.Attribute):
            return list(self.values.get(node.attr, []))
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            return list(self.values.get(str(node.slice.value), []))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in (
                "format", "strip", "replace", "lower", "upper", "dedent"):
            inner = node.args[0] if node.func.attr == "dedent" and node.args else node.func.value
            return [(re.sub(r"\{\w*\}", UNKNOWN, t) if node.func.attr == "format" else t, at) for t, at in self.texts(inner, depth + 1)]
        if isinstance(node, ast.IfExp):
            return self.texts(node.body, depth + 1) + self.texts(node.orelse, depth + 1)
        return []

    # what it is used for

    def sink(self, node, system: str, how: str) -> None:
        """how: read or write for a table name, sql for a statement."""
        if node is None:
            return
        if self.current is not None:
            for name in {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} & set(self.params):
                self.current[name] = (system, how)
        for text, line in self.texts(node):
            self.used.add(line)
            self.use(text, line, system, how)

    def use(self, text: str, line: int, system: str, how: str, sure: bool = True) -> None:
        if how == "sql" or SQL_START.match(text) and " " in text.strip():
            inside = scan_sql(text.replace(UNKNOWN, "__BIEN__"), system, line)
            for hit in inside.hits:
                if "__BIEN__" in hit.name:
                    if hit.how != CALL:
                        self.found.notes.append(f"dòng {hit.line}: tên bảng nằm trong biến, chưa biết là bảng nào")
                    continue
                if hit.how == CALL or not (system == HADOOP and hit.name in self.views):
                    hit.sure = hit.sure and sure
                    self.found.hits.append(hit)
            self.found.notes += inside.notes
        elif UNKNOWN in text:
            self.found.notes.append(f"dòng {line}: tên bảng nằm trong biến, chưa biết là bảng nào")
        elif TABLE_NAME.fullmatch(text.strip().replace("`", "").replace('"', "")):
            name = text.strip().replace("`", "").replace('"', "").upper()
            if not (system == HADOOP and name in self.views):
                self.found.hits.append(Hit(system, name, how, line, sure))

    def chain(self, node) -> list[tuple[str, ast.Call | None]]:
        """df.write.format("jdbc").save() -> [("save", call), ("format", call), ("write", None)]"""
        links = []
        while True:
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Attribute):
                    break
                links.append((node.func.attr, node))
                node = node.func.value
            elif isinstance(node, ast.Attribute):
                links.append((node.attr, None))
                node = node.value
            else:
                break
        return links

    def options(self, links) -> dict[str, ast.expr]:
        found = {}
        for name, call in links:
            if call is None:
                continue
            if name == "option" and len(call.args) == 2 and isinstance(call.args[0], ast.Constant):
                found[str(call.args[0].value).lower()] = call.args[1]
            elif name == "options":
                for word in call.keywords:
                    if word.arg:
                        found[word.arg.lower()] = word.value
                    elif isinstance(word.value, ast.Name):
                        found.update(self.dicts.get(word.value.id, {}))
        return found

    @staticmethod
    def argument(call: ast.Call, place: int, *names: str):
        for word in call.keywords:
            if word.arg in names:
                return word.value
        return call.args[place] if len(call.args) > place and not isinstance(call.args[place], ast.Starred) else None

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        links = self.chain(node) if isinstance(func, ast.Attribute) else []
        words = [w for w, _ in links]
        base = func.value if isinstance(func, ast.Attribute) else None
        if name == "sql" and base is not None and (node.args or node.keywords):
            self.sink(self.argument(node, 0, "sqlQuery"), HADOOP, "sql")
        elif name == "table" and node.args and (isinstance(base, ast.Name) and "spark" in base.id.lower() or "read" in words):
            self.sink(node.args[0], HADOOP, READ)
        elif name in ("saveAsTable", "insertInto", "writeTo"):
            self.sink(self.argument(node, 0, "name", "tableName"), HADOOP, WRITE)
        elif name in ("createOrReplaceTempView", "createTempView", "createGlobalTempView", "registerTempTable", "createOrReplaceGlobalTempView"):
            self.views.update(t.upper() for t, _ in self.texts(node.args[0] if node.args else None))
        elif name in ("read_sql", "read_sql_query", "read_sql_table"):
            self.sink(self.argument(node, 0, "sql", "table_name"), ORACLE, READ if name.endswith("table") else "sql")
        elif name in ("execute", "executemany") and base is not None and node.args:
            self.sink(node.args[0], ORACLE, "sql")
        elif name == "callproc" and node.args:
            for text, line in self.texts(node.args[0]):
                self.used.add(line)
                self.found.hits.append(Hit(ORACLE, text.strip().upper(), CALL, line))
        elif name == "jdbc":
            self.sink(self.argument(node, 1, "table"), ORACLE, WRITE if "write" in words else READ)
        elif name in ("save", "load") and links:
            options = self.options(links)
            how = WRITE if "write" in words else READ
            if "dbtable" in options:
                self.sink(options["dbtable"], ORACLE, how)
            elif "query" in options and how == READ:
                self.sink(options["query"], ORACLE, "sql")
        elif name in self.wrappers:
            wrapper = self.wrappers[name]
            shift = 1 if wrapper["method"] and base is not None else 0
            for place, param in enumerate(wrapper["params"]):
                if param in wrapper["roles"]:
                    self.sink(self.argument(node, place - shift, param), *wrapper["roles"][param])
        self.generic_visit(node)

    def remember(self, name: str, value, again: bool = False) -> None:
        if isinstance(value, ast.Dict):
            pairs = {k.value: v for k, v in zip(value.keys, value.values) if isinstance(k, ast.Constant) and isinstance(k.value, str)}
            self.dicts.setdefault(name, {}).update({k.lower(): v for k, v in pairs.items()})
            for key, inner in pairs.items():
                self.remember(key, inner)
        elif isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "dict":
            self.dicts.setdefault(name, {}).update({w.arg.lower(): w.value for w in value.keywords if w.arg})
        texts = self.texts(value)
        if again and not self.branch:  # the same name is often used for one query after another
            self.values[name] = texts[:8]
        elif texts:
            known = self.values.setdefault(name, [])
            known += [t for t in texts if t not in known]
            del known[8:]

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, (ast.Name, ast.Attribute)):
                self.remember(target.id if isinstance(target, ast.Name) else target.attr, node.value, isinstance(target, ast.Name))
            elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and isinstance(target.slice, ast.Constant):
                self.dicts.setdefault(target.value.id, {})[str(target.slice.value).lower()] = node.value
        self.generic_visit(node)

    def visit_If(self, node) -> None:
        self.branch += 1
        self.generic_visit(node)
        self.branch -= 1

    visit_For = visit_While = visit_Try = visit_If

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if isinstance(node.target, ast.Name) and node.value is not None:
            self.remember(node.target.id, node.value)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and len(node.value) > 20 and SQL_START.match(node.value):
            self.strings.append((node.value, node.lineno + self.shift))

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        for text, line in self.texts(node)[:1]:
            if len(text) > 20 and SQL_START.match(text):
                self.strings.append((text, line))

    def visit_FunctionDef(self, node) -> None:
        outer = self.params, self.current
        arguments = [a.arg for a in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]]
        self.params, self.current = arguments, {}
        values = self.values
        self.values = {k: v for k, v in values.items() if k not in arguments}
        self.generic_visit(node)
        for key, value in self.values.items():
            if key not in arguments:
                values.setdefault(key, value)
        self.values = values
        if self.current:
            self.wrappers[node.name] = {"params": arguments, "roles": self.current, "method": arguments[:1] in (["self"], ["cls"])}
        self.params, self.current = outer

    visit_AsyncFunctionDef = visit_FunctionDef


def scan_python(text: str) -> Found:
    """One Python file, or a notebook that was saved as text with a line before each cell."""
    reader = PythonReader()
    trees, broken, cells = [], [], []
    for kind, code, first in text_cells(text):
        if kind != "code":
            continue
        magic = re.match(r"\s*%%(\w+)[^\n]*\n", code)
        if magic and "sql" in magic[1].lower():
            inside = scan_sql(code[magic.end():], HADOOP, first + code.count("\n", 0, magic.end()))
            cells += [h for h in inside.hits if h.how != CALL]
            continue
        tree = parsed(MAGIC.sub("", code))
        if tree is not None:
            trees.append((tree, first))
        elif SQL_START.match(code):
            cells += [h for h in scan_sql(code, HADOOP, first).hits if h.how != CALL]
        else:
            broken.append((code, first))
    # Twice: a function or a name may stand below the place that uses it.
    for _ in range(2):
        reader.found, reader.used, reader.strings = Found(), set(), []
        for tree, first in trees:
            reader.shift = first - 1
            try:
                reader.visit(tree)
            except RecursionError:
                pass
    spark = "spark" in text.lower()
    for body, line in reader.strings:  # SQL that no known call uses
        if line not in reader.used:
            reader.use(body, line, HADOOP if spark and not re.search(r"\bSYSDATE\b|\bDUAL\b|\(\+\)|\bNVL2?\(", body, re.I) else ORACLE, "sql", sure=False)
    for code, first in broken:
        reader.found.notes.append(f"dòng {first}: một đoạn code không đọc được trọn vẹn")
        for match in QUOTED.finditer(code):
            if SQL_START.match(match[2]):
                reader.use(match[2], first + code.count("\n", 0, match.start(2)), HADOOP if spark else ORACLE, "sql", sure=False)
    reader.found.hits += [h for h in cells if h.name not in reader.views]
    # "FROM df_base" where df_base is a variable or an argument of this file: a result kept in memory, not a table.
    local = {(n.id if isinstance(n, ast.Name) else n.arg).upper() for tree, _ in trees for n in ast.walk(tree)
             if isinstance(n, ast.arg) or isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    local.update(name.upper() for name in TEMP_VIEW.findall(text))
    unknown = sorted({h.name for h in reader.found.hits if h.how == READ and h.system == HADOOP and h.name not in local and FRAME.fullmatch(h.name)})
    if unknown:
        reader.found.notes.append(f"Có đọc {', '.join(unknown).lower()} nhưng file không có chỗ tạo ra. Tên giống kết quả tạm trong bộ nhớ nên không tính là bảng.")
    reader.found.hits = [h for h in reader.found.hits if h.how != READ or "." in h.name or h.name not in local and h.name not in unknown]
    seen = {}
    for hit in reader.found.hits:  # the same place can be reached in more than one way
        key = (hit.system, hit.name, hit.how, hit.line)
        if key not in seen or hit.sure:
            seen[key] = hit
    reader.found.hits, reader.found.notes = list(seen.values()), list(dict.fromkeys(reader.found.notes))
    return reader.found
