"""Formulas written with pandas or Spark, as the SELECT that does the same. The Python is read as text and never run.

Every step is written as SQL so that one reader, the one for dbt files, finds columns, filters and groups in both.
What is not understood is said in the notes; it is never guessed."""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field, replace

AGGREGATES = {"sum": "SUM({})", "mean": "AVG({})", "avg": "AVG({})", "min": "MIN({})", "max": "MAX({})", "count": "COUNT({})", "nunique": "COUNT(DISTINCT {})",
              "countDistinct": "COUNT(DISTINCT {})", "count_distinct": "COUNT(DISTINCT {})", "size": "COUNT(*)", "std": "STDDEV({})", "stddev": "STDDEV({})", "var": "VARIANCE({})",
              "median": "MEDIAN({})", "first": "FIRST_VALUE({})", "last": "LAST_VALUE({})", "approx_count_distinct": "APPROX_COUNT_DISTINCT({})",
              "collect_list": "COLLECT_LIST({})", "collect_set": "COLLECT_SET({})", "sumDistinct": "SUM(DISTINCT {})", "sum_distinct": "SUM(DISTINCT {})"}
SAME = {"copy", "reset_index", "cache", "persist", "unpersist", "repartition", "coalesce", "checkpoint", "localCheckpoint", "hint", "toPandas", "to_pandas", "createDataFrame", "set_index", "infer_objects",
        "convert_dtypes", "alias", "sort_index", "tolist", "to_numpy", "itertuples", "to_dict", "to_records", "collect", "broadcast", "DataFrame", "list", "tuple", "reindex", "pipe_none", "sortWithinPartitions"}
SORTS = {"sort_values", "orderBy", "sort"}
LIMITS = {"head": "head", "limit": "limit", "sample": "sample", "nlargest": "nlargest", "nsmallest": "nsmallest", "tail": "tail"}
SHOWS = {"show", "display", "print", "info", "describe", "printSchema", "explain", "plot", "hist", "len", "isEmpty"}
COMPARE = {ast.Eq: "=", ast.NotEq: "<>", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
MATH = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "/", ast.Mod: "%", ast.Pow: "**", ast.BitAnd: "AND", ast.BitOr: "OR"}
JOINS = {"inner": "JOIN", "left": "LEFT JOIN", "left_outer": "LEFT JOIN", "leftouter": "LEFT JOIN", "right": "RIGHT JOIN", "right_outer": "RIGHT JOIN", "rightouter": "RIGHT JOIN",
         "outer": "FULL JOIN", "full": "FULL JOIN", "full_outer": "FULL JOIN", "fullouter": "FULL JOIN", "cross": "CROSS JOIN"}
SEMI = {"left_semi", "leftsemi", "semi", "left_anti", "leftanti", "anti"}
RANKS = {"row_number", "rank", "dense_rank", "lag", "lead", "ntile", "percent_rank", "cume_dist"}
TYPES = {"int": "INT", "int64": "INT", "int32": "INT", "float": "FLOAT", "float64": "FLOAT", "str": "STRING", "string": "STRING", "bool": "BOOLEAN", "object": "STRING"}
NAME = re.compile(r"[^\W\d]\w*")
MAX_STEPS, MAX_DEPTH, MAX_TURNS = 80, 4, 40
NOTHING = object()  # the value None, written in the code
LOST = object()  # a formula kept in a variable that could not be read
ANY = "\x01"  # a column whose name is only known when the code runs


class Unread(Exception):
    """A piece of Python this reader does not know."""


def column(name: str) -> str:
    name = re.sub(r"\W+", "_", str(name).split(".")[-1].strip("`\" ")).strip("_")
    return name if NAME.fullmatch(name) else f"cot_{name}"


def literal(value) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if value is None:
        return "NULL"
    return "'" + value.replace("'", "''").replace("\n", " ") + "'" if isinstance(value, str) else str(value)


@dataclass
class Model:
    """One step: a SELECT, the lines of Python it stands for, and where in those lines each column and filter is."""
    key: str
    name: str
    sql: str
    needs: list[str]
    first: int
    last: int
    at: dict[str, tuple[int, int]]
    marks: list[tuple[str, int]]
    unread: bool = False


@dataclass(frozen=True)
class Frame:
    """A table in memory. source is a key: q:<number> a query, t:<name> a table, f:<number> a step made here."""
    source: str
    names: tuple[str, ...] | None = None  # the columns when all are known
    made: tuple[tuple[str, str], ...] = ()  # new columns and their formula
    where: tuple[str, ...] = ()
    group: tuple[str, ...] | None = None
    distinct: bool = False
    joins: tuple[tuple[str, str, str, tuple[str, ...]], ...] = ()  # kind, source, on, columns
    order: tuple[str, ...] = ()
    lines: tuple[int, int] = (0, 0)
    at: tuple[tuple[str, tuple[int, int]], ...] = ()
    marks: tuple[tuple[str, int], ...] = ()
    keys: tuple[str, ...] | None = None  # waiting between groupby and agg
    only: tuple[str, ...] | None = None  # the columns picked after groupby
    unread: bool = False
    title: str = ""  # the variable that holds it while changes are waiting
    alias: str = ""  # Spark: df.alias("a")
    sides: tuple[tuple[str, frozenset], ...] = ()  # right after a join: t0. and t1., and the names each side goes by

    @property
    def changed(self) -> bool:
        return bool(self.made or self.where or self.group is not None or self.distinct or self.joins or self.unread)


@dataclass(frozen=True)
class Series:
    """One column of a frame, or a formula over it."""
    frame: Frame | None
    sql: str
    name: str = ""
    keys: tuple[str, ...] = ()  # after groupby("x")["y"]


@dataclass
class Function:
    node: ast.FunctionDef
    shift: int
    outside: bool = False
    env: dict | None = None


@dataclass
class Result:
    models: list[Model] = field(default_factory=list)
    saves: dict[str, list[str]] = field(default_factory=dict)  # table name: sources
    views: list[tuple[int, str, str]] = field(default_factory=list)  # line, view, source
    notes: list[str] = field(default_factory=list)


class Reader:
    """Walks the statements in order and keeps what every variable holds."""

    def __init__(self, queries: dict[int, tuple[str, tuple[str, ...] | None]], saves: dict[int, list[str]], outside: dict[str, Function], table_columns=lambda name: None):
        """queries: line of a SELECT text -> key and columns. saves: id of a call -> tables it fills. outside: functions of other files."""
        self.queries, self.saves, self.table_columns = queries, saves, table_columns
        self.result, self.shift, self.fixed = Result(), 0, 0
        self.functions: dict[str, Function] = dict(outside)
        self.imported: dict[str, str] = {}
        self.env: dict[str, object] = {}
        self.used: set[str] = set()
        self.active: list[str] = []
        self.label = ""
        self.done: dict[Frame, Frame] = {}
        self.known = {source: names for source, names in queries.values()}  # the columns a source really has
        self.parents: dict[str, set[str]] = {}  # a step and everything it is made from

    # ---------- small helpers ----------

    def line(self, node) -> int:
        return self.fixed or getattr(node, "lineno", 1) + self.shift

    def span(self, node) -> tuple[int, int]:
        first = self.line(node)
        return first, self.fixed or getattr(node, "end_lineno", None) and node.end_lineno + self.shift or first

    def note(self, node, text: str) -> None:
        said = f"dòng {self.line(node)}: {text}"
        if said not in self.result.notes:
            self.result.notes.append(said)

    def touch(self, frame: Frame, node, **more) -> Frame:
        a, b = self.span(node)
        first, last = frame.lines if frame.changed and frame.lines[0] else (a, b)
        return replace(frame, lines=(min(first, a), max(last, b)), **more)

    def flush(self, frame: Frame, name: str = "", saved: bool = False) -> Frame:
        """Write the waiting changes down as one step."""
        if frame.keys is not None:
            frame = replace(frame, keys=None, only=None)
        shorter = saved and frame.names is not None and frame.names != self.known.get(frame.source, frame.names)
        if not frame.changed and not shorter or len(self.result.models) >= MAX_STEPS:
            return frame if not frame.changed else Frame(frame.source, frame.names, alias=frame.alias)
        if frame in self.done:  # used twice, written once
            return self.done[frame]
        made, alias = dict(frame.made), "t0"
        if frame.group is not None:
            items = [f"{made[n]} AS {n}" if n in made else n for n in frame.names or ()]
        elif frame.names is not None:
            owner = {c: f"t{i + 1}.{c}" for i, (_, _, _, cols) in reversed(list(enumerate(frame.joins))) for c in cols}
            items = [f"{made[n]} AS {n}" if n in made else owner.get(n, f"t0.{n}") if frame.joins else n for n in frame.names]
        else:
            items = ["t0.*", *[f"t{i + 1}.*" for i in range(len(frame.joins))]] if frame.joins else ["*"]
            items += [f"{sql} AS {n}" for n, sql in made.items()]
        sql = f"SELECT {'DISTINCT ' if frame.distinct else ''}{', '.join(items) or '*'}\nFROM {{{{ ref('{self.slug(frame.source)}') }}}} {alias}"
        sql += "".join(f"\n{kind} {{{{ ref('{self.slug(source)}') }}}} t{i + 1}" + (f" ON {on}" if on else "") for i, (kind, source, on, _) in enumerate(frame.joins))
        sql += "\nWHERE " + " AND ".join(f"({w})" if re.search(r"\bOR\b", w) else w for w in frame.where) if frame.where else ""
        sql += "\nGROUP BY " + ", ".join(frame.group) if frame.group else ""
        self.done[frame] = self.write(name or frame.title, sql, [frame.source, *[s for _, s, _, _ in frame.joins]], frame.lines, dict(frame.at), list(frame.marks), frame.names, frame.order, frame.unread, frame.alias)
        return self.done[frame]

    def write(self, name, sql, needs, lines, at, marks, names, order=(), unread=False, alias="") -> Frame:
        key = f"f:{len(self.result.models)}"
        self.result.models.append(Model(key, name or self.label or "kết quả", sql, needs, lines[0], lines[1], at, marks, unread))
        self.parents[key] = {*needs, *[x for n in needs for x in self.parents.get(n, ())]}
        self.known[key] = names
        return Frame(key, names, order=order, alias=alias)

    @staticmethod
    def slug(source: str) -> str:
        return re.sub(r"\W", "_", source)

    def computed(self, frame: Frame, sql: str) -> bool:
        """Does this text use a column that is only made in the waiting step?"""
        words = set(re.findall(r"[^\W\d]\w*", re.sub(r"'(?:[^']|'')*'", " ", sql)))
        return bool(words & {n for n, _ in frame.made})

    def base(self, frame: Frame, sql: str = "", plain: bool = False) -> Frame:
        """A frame that can take one more change on top."""
        if frame.joins and frame.names is None and sql and not re.search(r"\bt[01]\.", sql):
            return self.flush(frame)  # which side a bare name comes from is not known yet
        if frame.group is not None or frame.distinct or frame.unread or self.computed(frame, sql) or plain and (frame.joins or frame.made):
            return self.flush(frame)
        return frame

    def opaque(self, node, inputs: list[Frame], what: str) -> Frame:
        """Something not understood: the data comes from here, how is not known."""
        self.note(node, f"chưa đọc được {what}, xem code bên phải")
        inputs = [self.flush(f) for f in inputs]
        sql = "SELECT *\nFROM " + "\nCROSS JOIN ".join(f"{{{{ ref('{self.slug(f.source)}') }}}} t{i}" for i, f in enumerate(inputs))
        return self.write("", sql, [f.source for f in inputs], self.span(node), {}, [], None, unread=True)

    # ---------- texts and numbers ----------

    def text(self, node) -> tuple[str, int] | None:
        """A piece of text and the line it is written on."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value, self.line(node)
        if isinstance(node, ast.JoinedStr):
            parts = [str(v.value) if isinstance(v, ast.Constant) else (self.text(v.value) or ("", 0))[0] or None for v in node.values]
            return ("" if None in parts else "".join(parts)), self.line(node)
        if isinstance(node, ast.Name):
            held = self.env.get(node.id)
            return held if isinstance(held, tuple) and len(held) == 2 and isinstance(held[0], str) else None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("lower", "upper") and not node.args:
            said = self.text(node.func.value)
            return (getattr(said[0], node.func.attr)(), said[1]) if said else None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("format", "strip", "replace", "dedent"):
            return self.text(node.args[0] if node.func.attr == "dedent" and node.args else node.func.value)
        if isinstance(node, ast.BinOp):
            left, right = self.text(node.left), self.text(node.right)
            if left and right and isinstance(node.op, ast.Add):
                return (left[0] + right[0] if left[0] and right[0] else ""), left[1]
            return left if left and re.search(r"\s", left[0]) else (left and ("", left[1]))  # a query with a value put in, or a name not known here
        return None

    def word(self, node) -> str:
        said = self.text(node) if node is not None else None
        if not said or not said[0]:
            raise Unread("tên cột")
        return said[0]

    def columns_in(self, node) -> list[str] | None:
        """df.columns, df.columns[1:] or list(df.columns): the names, or [ANY] when they are not known. None: something else."""
        if isinstance(node, ast.Call) and self.called(node) in ("list", "tolist", "enumerate"):
            return self.columns_in(node.args[0] if node.args else node.func.value)
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
            names, low, high = self.columns_in(node.value), node.slice.lower, node.slice.upper
            if names is None or names == [ANY]:
                return names
            pick = lambda x: x.value if isinstance(x, ast.Constant) else -x.operand.value if isinstance(x, ast.UnaryOp) and isinstance(x.operand, ast.Constant) else None
            return names[pick(low):pick(high)]
        if isinstance(node, ast.Attribute) and node.attr == "columns":
            held = self.quiet(node.value)
            if isinstance(held, Frame):
                return list(held.names) if held.names is not None else [ANY]
        return None

    def strings(self, node) -> list[str]:
        """Column names: "a", ["a", "b"], or a variable that holds them."""
        listed = self.columns_in(node)
        if listed is not None:
            return listed
        if isinstance(node, ast.Name):
            held = self.env.get(node.id)
            if isinstance(held, list) and all(isinstance(x, str) for x in held):
                return held
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return [x for one in node.elts for x in (self.strings(one.value) if isinstance(one, ast.Starred) else self.strings(one))]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self.strings(node.left) + self.strings(node.right)
        said = self.text(node)
        if said and said[0]:
            return [ANY if said[0] == ANY else column(said[0])]
        if isinstance(node, ast.Call) and node.args and self.called(node) in ("col", "column", "desc", "asc"):
            return self.strings(node.args[0])
        if isinstance(node, ast.Attribute):
            return [column(node.attr)]
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            return [column(node.slice.value)]
        raise Unread("tên cột")

    @staticmethod
    def called(node: ast.Call) -> str:
        return node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ""

    @staticmethod
    def argument(node: ast.Call, place: int, *names: str):
        for word in node.keywords:
            if word.arg in names:
                return word.value
        return node.args[place] if 0 <= place < len(node.args) else None

    # ---------- formulas ----------

    def formula(self, node, frame: Frame | None, bound: dict[str, object] | None = None, sides: list | None = None) -> str:
        """The SQL of an expression. bound: what the argument of a lambda stands for."""
        bound, sides = bound or {}, sides or (list(frame.sides) if frame is not None and frame.joins else None)
        go = lambda x: self.formula(x, frame, bound, sides)
        if isinstance(node, ast.Constant):
            return literal(node.value)
        if isinstance(node, ast.JoinedStr):
            return " || ".join(literal(v.value) if isinstance(v, ast.Constant) else go(v.value) for v in node.values) or "''"
        if isinstance(node, ast.Name):
            if isinstance(bound.get(node.id), str):
                return bound[node.id]
            held = self.env.get(node.id)
            if isinstance(held, Series):
                if held.keys:
                    raise Unread("nhóm")
                return self.own(held, frame)
            if isinstance(held, tuple) and isinstance(held[0], str) and held[0]:
                return literal(held[0])
            if held is NOTHING:
                return "NULL"
            if held is LOST:
                raise Unread(f"công thức trong biến {node.id}")
            if isinstance(held, ast.expr) and not isinstance(held, (ast.List, ast.ListComp, ast.Tuple)):
                return go(held)
            if isinstance(held, (Frame, Function)):
                raise Unread("biến")
            return f":{column(node.id)}"
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return "(" + ", ".join(go(x) for x in node.elts) + ")"
        if isinstance(node, ast.BinOp) and type(node.op) in MATH:
            left, right, sign = go(node.left), go(node.right), MATH[type(node.op)]
            if sign == "+" and ("'" in (left[:1], right[:1]) or " || " in left):
                sign = "||"
            if sign == "**":
                return f"POWER({left}, {right})"
            loose = lambda side, sql, last: f"({sql})" if isinstance(side, ast.BinOp) and (sign in "*/%" and type(side.op) in (ast.Add, ast.Sub) or sign in ("-", "/", "%") and last or sign == "AND" and isinstance(side.op, ast.BitOr)) else sql
            return f"{loose(node.left, left, False)} {sign} {loose(node.right, right, True)}"
        if isinstance(node, ast.UnaryOp):
            inner = go(node.operand)
            if isinstance(node.op, (ast.Invert, ast.Not)):
                simple = re.fullmatch(r"(\S+) (IS|IN|IS NOT) (NULL|\(.*\))", inner)
                if simple:
                    return f"{simple[1]} {'IS NOT' if simple[2] == 'IS' else 'IS' if simple[2] == 'IS NOT' else 'NOT IN'} {simple[3]}"
                return f"NOT ({inner})"
            return f"-{inner}" if isinstance(node.op, ast.USub) else inner
        if isinstance(node, ast.BoolOp):
            sign = " AND " if isinstance(node.op, ast.And) else " OR "
            return sign.join(f"({go(v)})" if isinstance(v, ast.BoolOp) and type(v.op) is not type(node.op) else go(v) for v in node.values)
        if isinstance(node, ast.Compare):
            parts, left = [], node.left
            for op, right in zip(node.ops, node.comparators):
                empty = isinstance(right, ast.Constant) and right.value is None
                if type(op) in COMPARE and not empty:
                    parts.append(f"{go(left)} {COMPARE[type(op)]} {go(right)}")
                elif empty:
                    parts.append(f"{go(left)} IS {'NOT ' if isinstance(op, (ast.NotEq, ast.IsNot)) else ''}NULL")
                elif isinstance(op, (ast.In, ast.NotIn)):
                    parts.append(f"{go(left)} {'NOT ' if isinstance(op, ast.NotIn) else ''}IN {go(right)}")
                else:
                    raise Unread("so sánh")
                left = right
            return " AND ".join(parts)
        if isinstance(node, ast.IfExp):
            return f"CASE WHEN {go(node.test)} THEN {go(node.body)} ELSE {go(node.orelse)} END"
        if isinstance(node, ast.Subscript):
            return self.pick(node, frame, bound, sides, go)
        if isinstance(node, ast.Attribute):
            who = self.holder(node.value, frame, bound, sides)
            if who is not None:
                return who + column(node.attr)
            if node.attr in ("str", "dt", "values"):
                return go(node.value)
            if isinstance(node.value, ast.Attribute) and node.value.attr == "dt":
                return f"CAST({go(node.value.value)} AS DATE)" if node.attr == "date" else f"{node.attr.upper()}({go(node.value.value)})"
            if isinstance(node.value, ast.Name) and node.value.id not in self.env:
                return f":{column(node.attr)}"
            raise Unread(f".{node.attr}")
        if isinstance(node, ast.Call):
            return self.call_formula(node, frame, bound, sides, go)
        raise Unread("biểu thức")

    def own(self, held: Series, frame: Frame | None) -> str:
        """A column kept in a variable may be used on the frame it came from."""
        if frame is not None and held.frame is not None and held.frame.source != frame.source and held.frame.source not in self.parents.get(frame.source, ()):
            raise Unread("cột của bảng khác")
        return held.sql

    def holder(self, node, frame, bound, sides) -> str | None:
        """Is this name a frame, or the row of a lambda? Then what stands before its columns, such as t1. in a join."""
        if not isinstance(node, ast.Name):
            return None
        if bound.get(node.id) is True:
            return ""
        held = self.env.get(node.id)
        if not isinstance(held, Frame):
            return None
        if sides:
            for prefix, sources in sides:
                if node.id in sources or held.source in sources:
                    return prefix
            if frame is not None and held.source == frame.source:
                return ""
            raise Unread("cột của bảng khác")
        if frame is None or held.source == frame.source or held.source in self.parents.get(frame.source, ()):
            return ""  # Spark lets a column be named after the table it came from, also some steps later
        raise Unread("cột của bảng khác")

    def pick(self, node: ast.Subscript, frame, bound, sides, go) -> str:
        who = self.holder(node.value, frame, bound, sides)
        if who is not None:
            names = self.strings(node.slice)
            if names == [ANY]:
                return ANY
            if len(names) == 1 and not isinstance(node.slice, (ast.List, ast.Tuple)):
                return who + names[0]
            raise Unread("nhiều cột")
        if isinstance(node.slice, ast.Slice) and isinstance(node.value, ast.Attribute) and node.value.attr == "str":
            low, high = node.slice.lower, node.slice.upper
            start = low.value if isinstance(low, ast.Constant) else 0
            if low is None or isinstance(low, ast.Constant) and isinstance(start, int):
                return f"SUBSTR({go(node.value.value)}, {start + 1}" + (f", {high.value - start})" if isinstance(high, ast.Constant) and isinstance(high.value, int) else ")")
        if isinstance(node.value, ast.Call) and self.called(node.value) == "groupby":
            raise Unread("nhóm")
        if isinstance(node.slice, ast.Constant):
            return f":{column(node.slice.value)}"
        raise Unread("chỉ mục")

    def window(self, node, frame, bound, sides) -> str:
        """Window.partitionBy("a").orderBy(F.desc("b")), also when it is kept in a variable."""
        if isinstance(node, ast.Name) and isinstance(self.env.get(node.id), ast.AST):
            node = self.env[node.id]
        parts = {}
        while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in ("partitionBy", "orderBy"):
                args = node.args[0].elts if len(node.args) == 1 and isinstance(node.args[0], (ast.List, ast.Tuple)) else node.args
                parts[node.func.attr] = ", ".join(self.sort_key(a, frame, bound, sides) for a in args)
            node = node.func.value
        if not parts:
            raise Unread("window")
        return "(" + " ".join(word + parts[k] for k, word in (("partitionBy", "PARTITION BY "), ("orderBy", "ORDER BY ")) if k in parts) + ")"

    def sort_key(self, node, frame, bound=None, sides=None) -> str:
        if isinstance(node, ast.Call) and self.called(node) in ("desc", "asc", "desc_nulls_last", "asc_nulls_last", "desc_nulls_first", "asc_nulls_first"):
            inner = node.args[0] if node.args else node.func.value
            return self.sort_key(inner, frame, bound, sides) + (" DESC" if self.called(node).startswith("desc") else "")
        said = self.text(node)
        return column(said[0]) if said and said[0] else self.formula(node, frame, bound, sides)

    def named(self, node, go) -> str:
        """An argument of a Spark function: a text there is the name of a column."""
        said = self.text(node)
        return "*" if said and said[0] == "*" else column(said[0]) if said and said[0] else go(node)

    def call_formula(self, node: ast.Call, frame, bound, sides, go) -> str:
        name, args = self.called(node), node.args
        base = node.func.value if isinstance(node.func, ast.Attribute) else None
        root = base.id if isinstance(base, ast.Name) else ""
        module = isinstance(node.func, ast.Name) or root and root not in self.env and root not in bound
        if name in ("col", "column") and args:
            said = self.text(args[0])
            if not said or not said[0]:
                raise Unread("tên cột")
            if sides and "." in said[0]:
                for prefix, sources in sides:
                    if said[0].split(".")[0] in sources:
                        return prefix + column(said[0])
            return ANY if said[0] == ANY else column(said[0])
        if name == "lit" and args:
            return go(args[0])
        if name == "expr" and args and self.text(args[0]) and self.text(args[0])[0]:
            return self.text(args[0])[0]
        if name == "where" and module and len(args) == 3:  # np.where
            return f"CASE WHEN {go(args[0])} THEN {go(args[1])} ELSE {go(args[2])} END"
        if name == "select" and module and len(args) > 1 and all(isinstance(a, ast.List) for a in args[:2]):  # np.select
            other = self.argument(node, 2, "default")
            return "CASE " + " ".join(f"WHEN {go(c)} THEN {go(v)}" for c, v in zip(args[0].elts, args[1].elts)) + f" ELSE {go(other) if other is not None else '0'} END"
        if name == "when" or name == "otherwise":
            cases, last, at = [], "", node
            while isinstance(at, ast.Call) and self.called(at) in ("when", "otherwise"):
                if self.called(at) == "otherwise":
                    last = f" ELSE {go(at.args[0])}"
                else:
                    cases.insert(0, f"WHEN {go(at.args[0])} THEN {go(at.args[1])}")
                at = at.func.value if isinstance(at.func, ast.Attribute) else None
            if isinstance(at, ast.Name) and isinstance(self.env.get(at.id), Series):  # built up piece by piece
                return f"{re.sub(' END$', '', self.own(self.env[at.id], frame))} {' '.join(cases)}{last} END"
            return f"CASE {' '.join(cases)}{last} END"
        if name == "over" and base is not None and args:
            return f"{go(base)} OVER {self.window(args[0], frame, bound, sides)}"
        if name in ("to_datetime", "to_numeric") and args:
            return f"CAST({go(args[0])} AS {'DATE' if name == 'to_datetime' else 'NUMBER'})"
        if module and name in ("int", "float", "str") and args:
            return f"CAST({go(args[0])} AS {TYPES[name]})"
        if module:
            if name in AGGREGATES and args:
                inner = ", ".join(self.named(a, go) for a in args)
                return "COUNT(*)" if name == "count" and inner in ("*", "1") else AGGREGATES[name].format(inner)
            if name in AGGREGATES or name in RANKS and not args:
                return AGGREGATES[name].format("*") if name in AGGREGATES else f"{name.upper()}()"
            texts = name not in ("date_format", "to_date", "to_timestamp", "regexp_replace", "regexp_extract", "split", "concat_ws", "lpad", "rpad", "date_trunc", "trunc", "round", "date_sub", "date_add", "lag", "lead", "nvl", "coalesce")
            inner = [self.named(a, go) if texts or i == (1 if name in ("concat_ws", "date_trunc") else 0) or name in ("coalesce", "nvl") else go(a) for i, a in enumerate(args)]
            return f"{column(name).upper()}({', '.join(inner)})"
        # a method of a column
        grouped = self.grouped(base, frame)
        if grouped:
            frame_, keys, order = grouped.frame, ", ".join(grouped.keys), ", ".join(grouped.frame.order) if grouped.frame else ""
            if name == "transform" and args and self.text(args[0]) and self.text(args[0])[0] in AGGREGATES:
                return f"{AGGREGATES[self.text(args[0])[0]].format(grouped.sql or '*')} OVER (PARTITION BY {keys})"
            by = f" ORDER BY {order}" if order else ""
            if name == "cumcount":
                return f"ROW_NUMBER() OVER (PARTITION BY {keys}{by}) - 1"
            if name == "rank":
                down = self.argument(node, 9, "ascending")
                dense = self.argument(node, 0, "method")
                kind = {"first": "ROW_NUMBER", "dense": "DENSE_RANK"}.get(self.text(dense)[0] if dense is not None and self.text(dense) else "", "RANK")
                return f"{kind}() OVER (PARTITION BY {keys} ORDER BY {grouped.sql}{' DESC' if isinstance(down, ast.Constant) and down.value is False else ''})"
            if name == "shift":
                steps = args[0].value if args and isinstance(args[0], ast.Constant) else -args[0].operand.value if args and isinstance(args[0], ast.UnaryOp) and isinstance(args[0].operand, ast.Constant) else 1
                return f"{'LEAD' if steps < 0 else 'LAG'}({grouped.sql}, {abs(steps)}) OVER (PARTITION BY {keys}{by})"
            if name in ("cumsum", "cummax", "cummin"):
                return f"{name[3:].upper()}({grouped.sql}) OVER (PARTITION BY {keys}{by})"
            raise Unread(f"groupby().{name}()")
        if base is None:
            raise Unread(f"{name}()")
        if name == "map" and args and isinstance(args[0], ast.Dict):
            cases = " ".join(f"WHEN {go(k)} THEN {go(v)}" for k, v in zip(args[0].keys, args[0].values) if k is not None)
            return f"CASE {go(base)} {cases} END"
        if name in ("apply", "map") and args:
            axis = self.argument(node, 1, "axis")
            whole = isinstance(axis, ast.Constant) and axis.value in (1, "columns")
            if isinstance(args[0], ast.Lambda) and len(args[0].args.args) == 1:
                return self.formula(args[0].body, frame, {**bound, args[0].args.args[0].arg: True if whole else go(base)}, sides)
            if isinstance(args[0], ast.Name):
                made = self.functions.get(args[0].id)
                body = [s for s in made.node.body if not isinstance(s, ast.Expr)] if made else []
                if len(body) == 1 and isinstance(body[0], ast.Return) and len(made.node.args.args) == 1:
                    return self.formula(body[0].value, frame, {**bound, made.node.args.args[0].arg: True if whole else go(base)}, sides)
                if args[0].id in TYPES:
                    return f"CAST({go(base)} AS {TYPES[args[0].id]})"
                if not whole:
                    return f"{column(args[0].id).upper()}({go(base)})"
            raise Unread("hàm trong apply")
        inner = go(base)
        if name in ("isin",):
            values = args[0] if len(args) == 1 else ast.Tuple(elts=list(args))
            return f"{inner} IN {go(values)}"
        if name in ("isna", "isnull", "isNull", "notna", "notnull", "isNotNull"):
            return f"{inner} IS {'NOT ' if 'ot' in name else ''}NULL"
        if name == "between" and len(args) > 1:
            return f"{inner} BETWEEN {go(args[0])} AND {go(args[1])}"
        if name in ("astype", "cast") and args:
            kind = self.text(args[0])
            kind = kind[0] if kind else args[0].id if isinstance(args[0], ast.Name) else self.called(args[0]).replace("Type", "") if isinstance(args[0], ast.Call) else "STRING"
            return f"CAST({inner} AS {TYPES.get(kind, 'DATE' if kind.startswith('datetime') else re.sub(r'[^A-Za-z0-9_]', '', kind).upper() or 'STRING')})"
        if name == "fillna" and args:
            return f"COALESCE({inner}, {go(args[0])})"
        if name in ("copy", "alias", "name", "rename", "reset_index", "to_numpy", "tolist"):
            return inner
        if name in ("like", "rlike"):
            return f"{inner} {name.upper()} {go(args[0])}"
        if name in ("contains", "startswith", "startsWith", "endswith", "endsWith") and args and self.text(args[0]) and self.text(args[0])[0]:
            word = self.text(args[0])[0]
            return f"{inner} LIKE " + literal(("" if name.lower() == "startswith" else "%") + word + ("" if name.lower() == "endswith" else "%"))
        signs = {"eq": "=", "ne": "<>", "gt": ">", "ge": ">=", "lt": "<", "le": "<=", "add": "+", "sub": "-", "mul": "*", "div": "/"}
        if name in signs and args:
            return f"{inner} {signs[name]} {go(args[0])}"
        if name in AGGREGATES and not args:
            return AGGREGATES[name].format(inner)
        period = {"M": ", 'MM'", "D": "", "Q": ", 'Q'", "Y": ", 'YYYY'", "W": ", 'IW'"}
        if name == "to_period" and args and self.text(args[0]) and self.text(args[0])[0] in period:
            return f"TRUNC({inner}{period[self.text(args[0])[0]]})"
        short = {"strip": "TRIM", "len": "LENGTH", "normalize": "TRUNC", "strftime": "TO_CHAR", "substr": "SUBSTR"}
        return f"{short.get(name, column(name).upper())}({', '.join([inner, *[go(a) for a in args]])})"

    def grouped(self, node, frame) -> Series | None:
        """df.groupby("a")["b"] as one part of a formula."""
        if isinstance(node, ast.Name) and isinstance(self.env.get(node.id), Series) and self.env[node.id].keys:
            return self.env[node.id]
        picked = ""
        if isinstance(node, ast.Subscript):
            node, slice_ = node.value, node.slice
            if isinstance(node, ast.Call) and self.called(node) == "groupby":
                picked = self.strings(slice_)[0]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Call) and self.called(node.value) == "groupby":
            node, picked = node.value, column(node.attr)
        if isinstance(node, ast.Call) and self.called(node) == "groupby":
            held = self.quiet(node.func.value)
            if isinstance(held, Frame) and (frame is None or held.source == frame.source):
                return Series(held, picked, picked, tuple(self.strings(self.argument(node, 0, "by"))))
            raise Unread("nhóm của bảng khác")
        return None

    def quiet(self, node):
        """What a variable holds, without writing its waiting changes down."""
        if isinstance(node, ast.Name):
            return self.env.get(node.id)
        return self.value(node)

    # ---------- values ----------

    def value(self, node):
        """A Frame, a Series, a text with its line, a list of names, a function, or None when it is of no interest."""
        if isinstance(node, ast.Name):
            return self.env.get(node.id) or self.functions.get(node.id)
        if isinstance(node, ast.Constant) and node.value is None:
            return NOTHING
        if isinstance(node, (ast.Constant, ast.JoinedStr)):
            return self.text(node)
        if isinstance(node, (ast.List, ast.Tuple)):
            held = [self.value(x) for x in node.elts]
            if any(isinstance(x, Frame) for x in held):
                return held
            try:
                return self.strings(node)
            except Unread:
                return node
        if isinstance(node, ast.ListComp) and isinstance(node.elt, ast.Call) and self.frame_in(node.generators[0].iter) is None:
            return node  # a list of formulas, used later in agg or select
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)) and len(node.generators) == 1:  # [tuple(x) for x in df.values]
            return self.value(node.generators[0].iter)
        if isinstance(node, ast.IfExp):
            return self.value(node.body if self.decide(node.test) is not False else node.orelse)
        if isinstance(node, ast.BinOp):
            said = self.text(node)
            if said:
                return said
        if isinstance(node, ast.Attribute):
            held = self.value(node.value)
            if isinstance(held, Frame):
                if node.attr in ("values", "T", "index"):
                    return held
                if held.keys is not None:
                    return replace(held, only=(column(node.attr),))
                if node.attr in ("loc", "iloc", "write", "na", "str", "dt", "columns", "shape", "rdd", "style"):
                    return None
                return Series(held, column(node.attr), column(node.attr))
            return None
        if isinstance(node, ast.Subscript):
            return self.subscript(node)
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, (ast.BinOp, ast.Compare, ast.UnaryOp, ast.BoolOp)):
            frame = self.frame_in(node)
            if frame is not None:
                try:
                    return Series(frame, self.formula(node, frame))
                except Unread:
                    return None
            if re.search(r"(?:attr|id)='(?:col|when|expr)'", ast.dump(node)):
                return self.formula_kept(node, None)
        return None

    def formula_kept(self, node, frame: Frame | None):
        """A formula put in a variable: read now, because the names in it may stand for something else later."""
        if frame is None and re.search(r"value='\w+\.\w+'", ast.dump(node)):
            return node  # "a.id": which table a is, is only known at the join
        try:
            return Series(frame, self.formula(node, frame))
        except Unread:
            return LOST

    def decide(self, test) -> bool | None:
        """Tests that can be answered from the code alone: x is None, "a" in df.columns."""
        if not isinstance(test, ast.Compare) or len(test.ops) != 1:
            return None
        op, right = test.ops[0], test.comparators[0]
        if isinstance(op, (ast.Is, ast.IsNot, ast.Eq, ast.NotEq)) and isinstance(right, ast.Constant) and right.value is None and isinstance(test.left, ast.Name):
            held = self.env.get(test.left.id)
            return None if held is None else (held is NOTHING) == isinstance(op, (ast.Is, ast.Eq))
        if isinstance(op, (ast.In, ast.NotIn)):
            names, said = self.columns_in(right), self.text(test.left)
            if names is not None and said and said[0]:
                return isinstance(op, ast.In) if names == [ANY] or ANY in said[0] else (column(said[0]) in names) == isinstance(op, ast.In)
        return None

    def frame_in(self, node) -> Frame | None:
        for x in ast.walk(node):
            if isinstance(x, ast.Name):
                held = self.env.get(x.id)
                if isinstance(held, Frame):
                    return held
                if isinstance(held, Series):
                    return held.frame
        return None

    def subscript(self, node: ast.Subscript):
        inside = node.value
        rows, columns = node.slice, None
        if isinstance(inside, ast.Attribute) and inside.attr in ("loc", "iloc"):
            frame = self.value(inside.value)
            if not isinstance(frame, Frame):
                return None
            if inside.attr == "iloc":
                return self.opaque(node, [frame], "iloc")
            if isinstance(rows, ast.Tuple) and len(rows.elts) == 2:
                rows, columns = rows.elts
            if not isinstance(rows, ast.Slice):
                frame = self.filter(frame, rows, node)
            return self.choose(frame, self.strings(columns), node) if columns is not None and not isinstance(columns, ast.Slice) else frame
        frame = self.value(inside)
        if isinstance(frame, dict):
            return frame.get(node.slice.value) if isinstance(node.slice, ast.Constant) else None
        if not isinstance(frame, Frame):
            return None
        if frame.keys is not None:
            return replace(frame, only=tuple(self.strings(rows)))
        try:
            names = self.strings(rows) if not isinstance(rows, (ast.Compare, ast.BinOp, ast.UnaryOp, ast.Call, ast.Slice)) else None
        except Unread:
            names = None
        if isinstance(rows, ast.Name) and isinstance(self.env.get(rows.id), Series):
            names = None
        if names and isinstance(rows, (ast.List, ast.Tuple)) or names and isinstance(rows, ast.Name) and isinstance(self.env.get(rows.id), list):
            return self.choose(frame, names, node)
        if names:
            return Series(frame, names[0], names[0])
        return frame if isinstance(rows, ast.Slice) else self.filter(frame, rows, node)

    # ---------- changes to a frame ----------

    def filter(self, frame: Frame, test, node) -> Frame:
        said = self.text(test)
        try:
            sql = said[0] if said and said[0] else self.formula(test, frame)
        except Unread as error:
            return self.opaque(node, [frame], f"điều kiện lọc ({error})")
        if said:
            sql = re.sub(r"@(\w+)", r":\1", sql).replace("==", "=").replace("!=", "<>").replace('"', "'").replace("&", " AND ").replace("|", " OR ")
            sql = "".join(p if i % 2 else re.sub(r"\b(?:and|or|not|in|is|null|like|between)\b", lambda m: m[0].upper(), p) for i, p in enumerate(re.split(r"('[^']*')", sql)))
        frame = self.base(frame, sql, " OVER (" in " ".join(s for _, s in frame.made))
        parts = [sql] if re.search(r"\b(?:OR|BETWEEN|CASE)\b", sql) or "(" in sql and re.search(r"\([^()]*\bAND\b", sql) else re.split(r"\s+AND\s+", sql)
        return self.touch(frame, node, where=(*frame.where, *parts), marks=(*frame.marks, *[(p, self.line(test)) for p in parts]))

    def choose(self, frame: Frame, names: list[str], node) -> Frame:
        if names == ["*"] or frame.names and tuple(names) == frame.names:
            return frame
        if frame.group is not None or frame.distinct:
            made = tuple((n, s) for n, s in frame.made if n in names)
            if not frame.distinct:
                return self.touch(frame, node, names=tuple(names), made=made)
            frame = self.flush(frame)
        if not frame.changed:  # only a shorter list: remember it, it is no step of its own
            return replace(frame, names=tuple(names), made=(), unread=False, lines=self.span(node)) if frame.names is not None or not frame.source.startswith("f") else self.touch(frame, node, names=tuple(names))
        return self.touch(frame, node, names=tuple(names), made=tuple((n, s) for n, s in frame.made if n in names))

    def add(self, frame: Frame, name: str, sql: str, node, at=None) -> Frame:
        if name == ANY:
            self.note(node, f"cùng một công thức cho nhiều cột có tên nằm trong dữ liệu: {sql.replace(ANY, '<cột>')}")
            return frame
        name = column(name)
        if sql == name:
            return frame
        frame = self.base(frame, sql)
        names = frame.names if frame.names is None or name in frame.names else (*frame.names, name)
        return self.touch(frame, node, names=names, made=(*[(n, s) for n, s in frame.made if n != name], (name, sql)), at=(*frame.at, (name, self.span(at if at is not None else node))))

    def rename(self, frame: Frame, pairs: dict[str, str], node) -> Frame:
        pairs = {column(a): column(b) for a, b in pairs.items() if column(a) != column(b)}
        if not pairs:
            return frame
        if frame.group is not None and not frame.distinct:
            new = lambda n: pairs.get(n, n)
            made = tuple((new(n), s) for n, s in frame.made) + tuple((b, a) for a, b in pairs.items() if a in frame.group)
            return replace(frame, names=tuple(new(n) for n in frame.names or ()), made=made, at=tuple((new(n), s) for n, s in frame.at))
        frame = self.base(frame, " ".join(pairs))
        if frame.joins:
            frame = self.flush(frame)
        names = tuple(pairs.get(n, n) for n in frame.names) if frame.names is not None else None
        return self.touch(frame, node, names=names, made=(*frame.made, *[(b, a) for a, b in pairs.items() if names is None or b in names]), at=(*frame.at, *[(b, self.span(node)) for b in pairs.values()]))

    def drop(self, frame: Frame, names: list[str], node) -> Frame:
        if frame.names is None:
            return frame  # the other columns are not known, so there is nothing to leave out by name
        return self.choose(frame, [n for n in frame.names if n not in names], node) if set(names) & set(frame.names) else frame

    def dedupe(self, frame: Frame, keys: list[str], node, last: bool = False) -> Frame:
        if not keys:
            return self.touch(self.base(frame, plain=True), node, distinct=True)
        frame, order = self.flush(frame), frame.order
        if last:
            order = tuple(o[:-5] if o.endswith(" DESC") else o + " DESC" for o in order)
        names = frame.names
        ranked = f"ROW_NUMBER() OVER (PARTITION BY {', '.join(keys)}" + (f" ORDER BY {', '.join(order)})" if order else ")")
        if not order:
            self.note(node, f"mỗi {', '.join(keys).lower()} giữ một dòng, nhưng không thấy sắp xếp trước đó nên không chắc giữ dòng nào")
        frame = self.flush(self.add(frame, "thu_tu", ranked, node), f"{self.label or 'kết quả'} đánh số")
        return self.touch(replace(frame, names=names), node, where=("thu_tu = 1",), marks=(("thu_tu = 1", self.line(node)),))

    def join(self, left: Frame, right: Frame, node, how: str, on=None, left_on=None, right_on=None, spark: bool = False, suffixes=("_x", "_y")) -> Frame:
        names = {x.id for x in ast.walk(node) if isinstance(x, ast.Name)}
        held = {n: self.env[n].source for n in names if isinstance(self.env.get(n), Frame)}
        mine = {left.source, left.alias, *[n for n, s in held.items() if s == left.source]} - {""}
        other = {right.source, right.alias, *[n for n, s in held.items() if s == right.source]} - mine - {""}
        left, right = self.flush(left) if left.changed else left, self.flush(right)
        mine, other = mine | {left.source}, other | {right.source}
        shared, extra = [], []
        if isinstance(on, ast.Name) and isinstance(self.env.get(on.id), (ast.Compare, ast.BinOp, ast.BoolOp, ast.Call)):
            on = self.env[on.id]  # the condition was put in a variable first
        if isinstance(on, (ast.Compare, ast.BinOp, ast.BoolOp, ast.Call)) or isinstance(on, (ast.List, ast.Tuple)) and any(isinstance(x, (ast.Compare, ast.BinOp)) for x in on.elts):
            if isinstance(on, (ast.List, ast.Tuple)):
                extra = [self.formula(x, None, {}, [("t0.", mine), ("t1.", other)]) for x in on.elts]
            else:
                extra = [self.formula(on, None, {}, [("t0.", mine), ("t1.", other)])]
        elif on is not None:
            shared = self.strings(on)
        elif left_on is not None and right_on is not None:
            a, b = self.strings(left_on), self.strings(right_on)
            shared = [x for x, y in zip(a, b) if x == y]
            extra = [f"t0.{x} = t1.{y}" for x, y in zip(a, b) if x != y]
        elif how != "cross":
            if left.names is None or right.names is None:
                raise Unread("cột ghép")
            shared = [n for n in left.names if n in right.names]
        text = " AND ".join([*[f"t0.{k} = t1.{k}" for k in shared], *extra])
        if how in SEMI:
            sql = f"EXISTS (SELECT 1 FROM {{{{ ref('{self.slug(right.source)}') }}}} t1 WHERE {text})"
            sql = f"SELECT {', '.join(left.names) if left.names else '*'}\nFROM {{{{ ref('{self.slug(left.source)}') }}}} t0\nWHERE {'NOT ' if 'anti' in how else ''}{sql}"
            return self.write("", sql, [left.source, right.source], self.span(node), {}, [(text, self.line(node))], left.names)
        if how not in JOINS:
            raise Unread(f"kiểu ghép {how}")
        made, both = {}, None
        if left.names is not None and right.names is not None:
            again = [n for n in right.names if n in left.names and n not in shared]
            rest = [n for n in right.names if n not in shared]
            if spark:
                both, taken = [*left.names, *[n for n in rest if n not in again]], [n for n in rest if n not in again]
            else:
                both = [n + suffixes[0] if n in again else n for n in left.names] + [n + suffixes[1] if n in again else n for n in rest]
                both, taken = [column(n) for n in both], [n for n in rest if n not in again]
                made = {column(n + suffixes[0]): f"t0.{n}" for n in again if suffixes[0]} | {column(n + suffixes[1]): f"t1.{n}" for n in again if suffixes[1]}
        else:
            taken = [n for n in right.names or () if n not in shared]
        if how.startswith(("right", "outer", "full")):
            made |= {k: f"t1.{k}" if how.startswith("right") else f"COALESCE(t0.{k}, t1.{k})" for k in shared}
        frame = Frame(left.source, tuple(both) if both is not None else None, tuple(made.items()), joins=((JOINS[how], right.source, text, tuple(taken)),))
        return replace(frame, sides=(("t0.", frozenset(mine)), ("t1.", frozenset(other))) if spark else (), lines=self.span(node), marks=((text, self.line(node)),))

    def union(self, frames: list[Frame], node) -> Frame:
        frames = [self.flush(f) for f in frames]
        if len(frames) == 1:
            return frames[0]
        names = list(dict.fromkeys(n for f in frames for n in f.names or ()))
        parts = []
        for f in frames:
            items = [n if f.names is None or n in f.names else f"NULL AS {n}" for n in names] + ([] if f.names is not None else ["*"])
            parts.append(f"SELECT {', '.join(items) or '*'}\nFROM {{{{ ref('{self.slug(f.source)}') }}}}")
        known = tuple(names) if all(f.names is not None for f in frames) else None
        return self.write("", "\nUNION ALL\n".join(parts), [f.source for f in frames], self.span(node), {}, [], known)

    def group(self, frame: Frame, keys: list, node) -> Frame:
        made = {}
        for key in keys:
            if isinstance(key, str):
                made[key] = ""
            else:
                made[self.title(key)] = self.formula(key, frame)
        extra = {n: s for n, s in made.items() if s and s != n}
        for name, sql in extra.items():
            frame = self.add(frame, name, sql, node)
        frame = self.base(frame, " ".join(made), plain=True)
        return self.touch(frame, node, keys=tuple(made)) if frame.where else replace(frame, keys=tuple(made), lines=self.span(node))

    def pivot(self, frame: Frame, node: ast.Call, args: list) -> Frame:
        """groupBy("a").pivot("b", ["x", "y"]): the columns are the values of b."""
        if len(args) > 1:
            try:
                return replace(frame, only=("\x02" + self.strings(args[0])[0], *[self.word(x) for x in args[1].elts]))
            except (Unread, AttributeError):
                pass
        return replace(frame, only=("\x03" + self.strings(args[0])[0],))

    def spread(self, frame: Frame, node, across) -> Frame:
        name = across if isinstance(across, str) else self.strings(across)[0]
        self.note(node, f"mỗi giá trị của {name.lower()} thành một cột. Tên các cột đó nằm trong dữ liệu, không nằm trong code")
        keys, source = ", ".join(frame.keys), self.flush(replace(frame, keys=None, only=None))
        a, b = self.span(node)
        return self.write("", f"SELECT {keys}, *\nFROM {{{{ ref('{self.slug(source.source)}') }}}} t0\nGROUP BY {keys}", [source.source], (min(a, frame.lines[0] or a), b), {}, [(keys, a)], None)

    def title(self, node) -> str:
        """The name a Spark column gets: .alias("x"), or the column itself."""
        if isinstance(node, ast.Call) and self.called(node) in ("alias", "name") and node.args and self.text(node.args[0]):
            return column(self.word(node.args[0]))
        if isinstance(node, ast.Call) and self.called(node) in ("cast", "astype", "over", "desc", "asc") and isinstance(node.func, ast.Attribute) and not isinstance(node.func.value, ast.Name):
            return self.title(node.func.value)
        said = self.text(node)
        if said and said[0]:
            words = re.split(r"\s+(?:as\s+)?(?=\w+$)", said[0].strip(), flags=re.I)
            return column(words[-1])
        try:
            return self.strings(node)[0]
        except Unread:
            pass
        if isinstance(node, ast.Call) and node.args:
            inner = self.title(node.args[0]) if self.text(node.args[0]) or isinstance(node.args[0], ast.Call) else "1"
            return column(f"{self.called(node)}_{inner}")
        raise Unread("tên cột mới")

    def totals(self, frame: Frame, made: list[tuple[str, str, object]], node) -> Frame:
        keys = frame.keys or ()
        a, b = self.span(node)
        first = min(a, frame.lines[0] or a)
        return replace(frame, keys=None, only=None, group=keys, names=(*keys, *[n for n, _, _ in made]), made=tuple((n, s) for n, s, _ in made), lines=(first, max(b, frame.lines[1])),
                       at=tuple((n, self.span(x)) for n, _, x in made if x is not None))

    def aggregate(self, frame: Frame, node: ast.Call, name: str) -> Frame:
        """groupby(...).agg(...), or a total right behind groupby."""
        made: list[tuple[str, str, object]] = []

        def one(col: str, how, new: str = "", at=None):
            said = self.text(how)
            word = said[0] if said and said[0] else how.attr if isinstance(how, ast.Attribute) else how.id if isinstance(how, ast.Name) else ""
            sql = AGGREGATES[word].format(col) if word in AGGREGATES else None
            if sql is None and isinstance(how, ast.Lambda):
                try:
                    sql = self.formula(how.body, frame, {how.args.args[0].arg: col})
                except Unread:
                    pass
            if sql is None:
                self.note(at if at is not None else node, f"chưa đọc được cách gộp cột {col.lower()}")
                sql = f"HAM_PYTHON({col})"
            made.append((new or col, sql, at))
        if frame.only and frame.only[0][:1] == "\x03":
            return self.spread(frame, node, frame.only[0][1:])
        if frame.only and frame.only[0][:1] == "\x02":
            across, values = frame.only[0][1:], frame.only[1:]
            cols = [self.word(a) for a in node.args if self.text(a)]
            if name in ("agg", "aggregate") and len(node.args) == 1 and isinstance(node.args[0], ast.Call):
                name, cols = self.called(node.args[0]), self.strings(node.args[0].args[0]) if node.args[0].args else []
            if name not in AGGREGATES or name != "count" and not cols:
                return self.spread(frame, node, across)
            return self.totals(replace(frame, only=None), [(column(v), AGGREGATES[name].format(f"CASE WHEN {across} = {literal(v)} THEN {column(cols[0]) if cols else '1'} END"), node) for v in values], node)
        if name not in ("agg", "aggregate"):
            named = [column(self.text(a)[0]) for a in node.args if self.text(a) and self.text(a)[0]]
            if name in ("size",) or name == "count" and not named and frame.only is None:
                return self.totals(frame, [("size" if name == "size" else "count", "COUNT(*)", node)], node)
            columns = named or list(frame.only or [n for n in frame.names or () if n not in frame.keys])
            if not columns:
                raise Unread("cột được gộp")
            return self.totals(frame, [(f"{name}_{c}" if named else c, AGGREGATES[name].format(c), node) for c in columns], node)
        for word in node.keywords:
            if word.arg and isinstance(word.value, ast.Tuple) and len(word.value.elts) == 2:
                one(self.strings(word.value.elts[0])[0], word.value.elts[1], column(word.arg), word.value)
            elif word.arg and isinstance(word.value, ast.Call) and self.called(word.value) == "NamedAgg":
                one(self.strings(self.argument(word.value, 0, "column"))[0], self.argument(word.value, 1, "aggfunc"), column(word.arg), word.value)
            elif word.arg and frame.only:
                one(frame.only[0], word.value, column(word.arg), word.value)
        for arg in node.args:
            if isinstance(arg, ast.Dict):
                for k, v in zip(arg.keys, arg.values):
                    col = self.strings(k)[0]
                    spark = isinstance(node.func.value, ast.Call) and self.called(node.func.value) == "groupBy" and self.text(v)
                    for how in v.elts if isinstance(v, (ast.List, ast.Tuple)) else [v]:
                        one(col, how, f"{self.text(v)[0]}_{col}" if spark else f"{col}_{self.text(how)[0]}" if isinstance(v, (ast.List, ast.Tuple)) and self.text(how) else "", v)
            elif isinstance(arg, (ast.List, ast.Tuple)) and frame.only and all(self.text(x) for x in arg.elts):
                for how in arg.elts:
                    one(frame.only[0], how, self.text(how)[0], how)
            elif self.text(arg) and self.text(arg)[0] in AGGREGATES and frame.only:
                for col in frame.only:
                    one(col, arg, "", arg)
            else:
                for piece in arg.elts if isinstance(arg, (ast.List, ast.Tuple)) else [arg]:
                    for said, sql, at in self.pieces(piece, frame):
                        made.append((said, sql, at))
        if not made:
            raise Unread("agg")
        return self.totals(frame, made, node)

    def pieces(self, node, frame: Frame) -> list[tuple[str, str, object]]:
        """Name, formula and place of one entry; *[F.sum(c) for c in names] gives several."""
        node = node.value if isinstance(node, ast.Starred) else node
        if isinstance(node, ast.Name) and isinstance(self.env.get(node.id), (ast.List, ast.ListComp, ast.Tuple)):
            node = self.env[node.id]
        if isinstance(node, (ast.List, ast.Tuple)):
            return [x for one in node.elts for x in self.pieces(one, frame)]
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
            kept, found = dict(self.env), []
            for turn in self.turns(node.generators[0].target, node.generators[0].iter) or [None]:
                if turn is None:
                    raise Unread("danh sách cột")
                self.env.update(turn)
                found += self.pieces(node.elt, frame)
            self.env = kept
            return found
        return [(self.title(node), self.formula(node, frame), node)]

    def turns(self, target, source) -> list[dict] | None:
        """What a loop variable holds in every turn, when that stands in the code."""
        if isinstance(source, ast.Call) and self.called(source) == "items" and isinstance(source.func, ast.Attribute):
            held = self.env.get(source.func.value.id) if isinstance(source.func.value, ast.Name) else self.value(source.func.value)
            if isinstance(held, dict) and isinstance(target, ast.Tuple) and len(target.elts) == 2 and all(isinstance(t, ast.Name) for t in target.elts):
                return [{target.elts[0].id: (str(k), self.line(source)), target.elts[1].id: v} for k, v in held.items()][:MAX_TURNS]
            return None
        if not isinstance(target, ast.Name):
            return None
        names = self.columns_in(source)
        if names is None:
            held = self.env.get(source.id) if isinstance(source, ast.Name) else self.value(source) if isinstance(source, (ast.List, ast.Tuple)) else None
            if isinstance(held, (ast.List, ast.Tuple)):
                held = [self.text(x)[0] if self.text(x) else None for x in held.elts]
            names = held if isinstance(held, list) and held and all(isinstance(x, str) for x in held) else None
        return [{target.id: (n, self.line(source))} for n in names[:MAX_TURNS]] if names else None

    def stars(self, node, frame: Frame) -> tuple[str, list[str] | None] | None:
        """df["*"], "a.*", or *df.columns: which side it is, and the names when they are known."""
        names, prefix, held = None, "", None
        if isinstance(node, ast.Starred):
            node = node.value
            if isinstance(node, ast.ListComp) and self.columns_in(node.generators[0].iter) == [ANY]:
                text = re.search(r"value='(\w+)\.'", ast.dump(node.elt))
                held = text[1] if text else node.generators[0].iter
            elif self.columns_in(node) == [ANY]:
                held = node
            else:
                return None
            while isinstance(held, (ast.Attribute, ast.Subscript)):
                held = held.value
        elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and node.slice.value == "*":
            held = node.value
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch(r"(?:\w+\.)?\*", node.value):
            held = node.value[:-2] or None
        else:
            return None
        one = held.id if isinstance(held, ast.Name) else held if isinstance(held, str) else ""
        source = self.env.get(one)
        for side, known in frame.sides if frame.joins else ():
            if one in known or isinstance(source, Frame) and source.source in known:
                prefix = side
        if prefix and isinstance(source, Frame):
            names = source.names
        elif not prefix:
            names = frame.names
        return prefix, list(names) if names is not None else None

    def select(self, frame: Frame, args: list, node) -> Frame:
        """Spark select: names, columns with alias, or *."""
        if frame.changed and (frame.made or frame.group is not None or frame.distinct):
            frame = self.flush(frame)
        flat = [x for a in args for x in (a.elts if isinstance(a, (ast.List, ast.Tuple)) else [a])]
        names, made = [], []
        found = [(a, self.stars(a, frame)) for a in flat]
        if any(star and star[1] is None for _, star in found):  # some names are not known: say the list as it stands
            if frame.changed and not frame.joins:
                frame = self.flush(frame)
            items, at = [], {}
            for a, star in found:
                if star:
                    items += [f"{star[0]}{n}" for n in star[1]] if star[1] is not None else [f"{star[0]}*"]
                    continue
                for name, sql, place in self.pieces(a, frame):
                    items.append(f"{sql} AS {name}" if sql != name else name)
                    at[name] = self.span(place)
            sql = f"SELECT {', '.join(items)}\nFROM {{{{ ref('{self.slug(frame.source)}') }}}} t0"
            sql += "".join(f"\n{kind} {{{{ ref('{self.slug(source)}') }}}} t{i + 1}" + (f" ON {on}" if on else "") for i, (kind, source, on, _) in enumerate(frame.joins))
            sql += "\nWHERE " + " AND ".join(frame.where) if frame.where else ""
            a, b = self.span(node)
            return self.write("", sql, [frame.source, *[x[1] for x in frame.joins]], (min(a, frame.lines[0] or a), b), at, list(frame.marks), None)
        for a, star in found:
            if star:
                for n in star[1]:
                    names.append(n)
                    if star[0] and frame.joins:
                        made.append((n, star[0] + n, a))
                continue
            if isinstance(a, ast.Starred) or isinstance(a, ast.Name) and isinstance(self.env.get(a.id), ast.AST):
                for name, sql, at in self.pieces(a, frame):
                    names.append(name)
                    if sql != name:
                        made.append((name, sql, at))
                continue
            said = self.text(a)
            if said and said[0] and self.called_expr(node) != "selectExpr":
                names.append(column(said[0]))
            else:
                name = self.title(a)
                sql = re.sub(r"(?:\s+as\s+|(?<=\))\s*|(?<=\bend)\s+|(?<=\w)\s+)" + name + r"\s*$", "", said[0], flags=re.I) if said and said[0] else self.formula(a, frame)
                names.append(name)
                if sql != name:
                    made.append((name, sql, a))
        if not frame.joins or names and frame.names is None and len(made) < len(names):
            frame = self.base(frame, " ".join([*names, *[re.sub(r"\bt[01]\.", "", s) for _, s, _ in made]]))
            if not frame.joins:
                made = [(n, re.sub(r"\bt[01]\.", "", s), a) for n, s, a in made]
                made = [(n, s, a) for n, s, a in made if n != s]
        if not made:
            return self.choose(frame, names, node)
        return self.touch(frame, node, names=tuple(dict.fromkeys(names)), made=tuple((n, s) for n, s, _ in made), at=tuple((n, self.span(a)) for n, _, a in made))

    def called_expr(self, node) -> str:
        return self.called(node) if isinstance(node, ast.Call) else ""

    # ---------- calls ----------

    def call(self, node: ast.Call):
        name = self.called(node)
        if id(node) in self.saves:
            self.save(node)
            return None
        base = node.func.value if isinstance(node.func, ast.Attribute) else None
        if name in ("read_sql", "read_sql_query", "read_sql_table", "sql", "table", "load", "jdbc", "toDF", "read_csv", "read_excel", "read_parquet", "csv", "parquet", "json", "orc") or name == "DataFrame" and node.args and isinstance(node.args[0], ast.Call):
            source = self.source(node, name, base)
            if source is not None:
                return source
        if name in self.functions and (base is None or isinstance(base, ast.Name) and not isinstance(self.env.get(base.id), Frame)):
            return self.inline(self.functions[name], node)
        held = self.value(base) if base is not None and not (isinstance(base, ast.Attribute) and base.attr in ("write", "str", "dt")) else None
        if isinstance(base, ast.Attribute) and base.attr == "na":
            held = self.value(base.value)
            name = {"fill": "fillna", "drop": "dropna"}.get(name, name)
        if isinstance(held, Frame):
            try:
                return self.method(held, node, name)
            except Unread as error:
                return self.opaque(node, [held, *self.frames(node.args)], f"{name}() ({error})" if str(error) else f"{name}()")
        if isinstance(held, Series):
            if held.keys or name in ("tolist", "unique", "item", "plot", "hist", "show"):
                return None
            try:
                return Series(held.frame, self.formula(node, held.frame), held.name)
            except Unread:
                return None
        args = self.frames(node.args)
        if name in ("DataFrame", "createDataFrame", "read_clipboard") and not args and node.args:  # rows typed in the code
            return Frame(f"file:{self.label or 'bảng gõ trong code'}")
        if name == "append" and isinstance(base, ast.Name) and isinstance(self.env.get(base.id), list) and args:
            self.env[base.id] = [*self.env[base.id], args[0]]
            return None
        if name == "merge" and len(args) == 2:
            return self.merge(args[0], args[1], node, 1)
        if name == "concat" and node.args:
            parts = self.value(node.args[0])
            axis = self.argument(node, 1, "axis")
            if isinstance(parts, list) and parts and all(isinstance(p, Frame) for p in parts) and not (isinstance(axis, ast.Constant) and axis.value in (1, "columns")):
                return self.union(parts, node)
            return self.opaque(node, args, "concat") if args else None
        if name in ("col", "when", "lit", "where", "expr", "select", "coalesce") and not args:
            frame = self.frame_in(node)
            return self.formula_kept(node, frame)
        if name in ("partitionBy", "orderBy"):
            return node  # a window kept in a variable
        if args and name not in SHOWS:
            if name in SAME:
                return args[0]
            if name[:1].islower() and name not in ("execute", "executemany", "to_csv", "append", "getLogger"):
                return self.opaque(node, args, f"hàm {name}(), code của hàm không có trong các thư mục đã đọc" if base is None or isinstance(base, ast.Name) else f"{name}()")
        return None

    def frames(self, nodes) -> list[Frame]:
        found = []
        for node in nodes:
            held = self.value(node)
            found += [x for x in (held if isinstance(held, list) else [held]) if isinstance(x, Frame)]
        return found

    def source(self, node: ast.Call, name: str, base) -> Frame | None:
        """Where data comes into memory."""
        if name in ("read_sql", "read_sql_query", "sql", "read_sql_table") and (node.args or node.keywords):
            asked = self.argument(node, 0, "sql", "sqlQuery", "table_name")
            said = self.text(asked)
            if said and said[1] in self.queries:
                key, names = self.queries[said[1]]
                return Frame(key, names)
            if self.line(node) in self.queries:
                return Frame(*self.queries[self.line(node)])
            if said and re.fullmatch(r"[\w.$#`\"]+", said[0].strip()):
                return self.table(said[0])
            return Frame(f"x:{self.line(node)}")
        if name == "table" and node.args and self.text(node.args[0]) and self.text(node.args[0])[0]:
            return self.table(self.text(node.args[0])[0])
        if name in ("load", "jdbc"):
            at, options = node, {}
            while isinstance(at, (ast.Call, ast.Attribute)):
                if isinstance(at, ast.Call):
                    if self.called(at) == "option" and len(at.args) == 2 and self.text(at.args[0]):
                        options[self.text(at.args[0])[0].lower()] = at.args[1]
                    for word in at.keywords:
                        options.setdefault((word.arg or "").lower(), word.value)
                at = at.func if isinstance(at, ast.Call) else at.value
            asked = options.get("dbtable") or options.get("query") or (self.argument(node, 1, "table") if name == "jdbc" else None)
            said = self.text(asked) if asked is not None else None
            if said and said[1] in self.queries:
                return Frame(*self.queries[said[1]])
            return self.table(said[0]) if said and re.fullmatch(r"[\w.$#]+", said[0].strip()) else Frame(f"x:{self.line(node)}")
        if name.startswith("read_") or name in ("csv", "parquet", "json", "orc") and "read" in ast.dump(node.func):
            said = self.text(node.args[0]) if node.args else None
            place = re.sub(r"\W+", "_", re.split(r"[\\/]", said[0])[-1]).strip("_") if said else ""
            return Frame(f"file:{place or 'file dòng ' + str(self.line(node))}")
        return None

    def table(self, name: str) -> Frame:
        name = re.sub(r"[`\"\s]", "", name).upper()
        return Frame(f"t:{name}", self.table_columns(name))

    def merge(self, left: Frame, right: Frame, node: ast.Call, shift: int) -> Frame:
        how = self.argument(node, 1 + shift, "how")
        said = self.text(how) if how is not None else ("inner", 0)
        ends = self.argument(node, 99, "suffixes")
        ends = tuple(x.value or "" for x in ends.elts) if isinstance(ends, (ast.Tuple, ast.List)) and all(isinstance(x, ast.Constant) for x in ends.elts) else ("_x", "_y")
        try:
            return self.join(left, right, node, said[0] if said else "", self.argument(node, 2 + shift, "on"), self.argument(node, 3 + shift, "left_on"), self.argument(node, 4 + shift, "right_on"), suffixes=ends)
        except Unread as error:
            return self.opaque(node, [left, right], f"merge ({error})")

    def method(self, frame: Frame, node: ast.Call, name: str):
        args, get = node.args, self.argument
        spark = not any(w.arg in ("left_on", "right_on", "by", "inplace", "columns", "subset") for w in node.keywords)
        if frame.keys is not None:
            if name in ("agg", "aggregate") or name in AGGREGATES:
                return self.aggregate(frame, node, name)
            if name in ("reset_index", "alias"):
                return frame
            if name == "pivot" and args:
                return self.pivot(frame, node, args)
            raise Unread("sau groupby")
        if name == "reset_index" and get(node, 9, "name") is not None and frame.group is not None and len(frame.made) == 1:
            return self.rename(frame, {frame.made[0][0]: self.text(get(node, 9, "name"))[0]}, node)
        if name == "to_frame" and args and frame.group is not None and frame.made:
            return self.rename(frame, {frame.made[-1][0]: self.text(args[0])[0]}, node)
        if name == "alias" and args and self.text(args[0]):
            return replace(frame, alias=self.text(args[0])[0])
        if name in SAME or name == "to_frame":
            return frame
        if name in ("filter", "where", "query") and args:
            return self.filter(frame, args[0], node)
        if name in ("select", "selectExpr"):
            return self.select(frame, args, node)
        if name == "withColumn" and len(args) == 2:
            return self.add(frame, self.word(args[0]), self.formula(args[1], frame), node, args[1])
        if name == "withColumns" and args and isinstance(args[0], ast.Dict):
            for k, v in zip(args[0].keys, args[0].values):
                frame = self.add(frame, self.word(k), self.formula(v, frame), node, v)
            return frame
        if name == "withColumnRenamed" and len(args) == 2:
            old, new = self.word(args[0]), self.word(args[1])
            if ANY in old or ANY in new:
                if new.lower() != old.lower():
                    self.note(node, "đổi tên hàng loạt cột, tên mới chỉ biết khi chạy")
                return frame
            return self.rename(frame, {old: new}, node)
        if name == "rename":
            pairs = get(node, 9, "columns") or (args[0] if args else None)
            if isinstance(pairs, ast.Dict):
                return self.rename(frame, {self.word(k): self.word(v) for k, v in zip(pairs.keys, pairs.values)}, node)
            if isinstance(pairs, ast.Name) and isinstance(self.env.get(pairs.id), dict) and all(isinstance(v, tuple) for v in self.env[pairs.id].values()):
                return self.rename(frame, {k: v[0] for k, v in self.env[pairs.id].items()}, node)
            if isinstance(pairs, ast.Attribute) and pairs.attr in ("lower", "upper"):  # columns=str.lower
                return frame
            raise Unread("tên mới")
        if name == "toDF" and args:
            return self.positions(frame, [self.word(a) for a in args], node)
        if name == "assign":
            for word in node.keywords:
                bound = {word.value.args.args[0].arg: True} if isinstance(word.value, ast.Lambda) else {}
                body = word.value.body if isinstance(word.value, ast.Lambda) else word.value
                frame = self.add(frame, word.arg, self.formula(body, frame, bound), node, word.value)
            return frame
        if name == "drop":
            gone = get(node, 9, "columns")
            axis = get(node, 1, "axis")
            if gone is None and args and not node.keywords or gone is None and isinstance(axis, ast.Constant) and axis.value in (1, "columns"):
                return self.drop(frame, [n for a in (args if not isinstance(axis, ast.Constant) else args[:1]) for n in self.strings(a)], node)
            if gone is not None:
                return self.drop(frame, self.strings(gone), node)
            raise Unread("bỏ dòng")
        if name in ("drop_duplicates", "dropDuplicates", "distinct"):
            keys = get(node, 0, "subset")
            keep = get(node, 1, "keep")
            return self.dedupe(frame, self.strings(keys) if keys is not None else [], node, bool(keep is not None and self.text(keep) and self.text(keep)[0] == "last"))
        if name == "dropna":
            keys = get(node, 9, "subset")
            if keys is None:
                raise Unread("mọi cột")
            for key in self.strings(keys):
                sql = f"{key} IS NOT NULL"
                frame = self.touch(self.base(frame, sql), node, where=(*frame.where, sql) if self.base(frame, sql) is frame else (sql,), marks=(*frame.marks, (sql, self.line(node))))
            return frame
        if name == "fillna":
            value = get(node, 0, "value")
            pairs = [(self.strings(k)[0], v) for k, v in zip(value.keys, value.values)] if isinstance(value, ast.Dict) else [(n, value) for n in self.strings(args[1] if len(args) > 1 else get(node, 1, "subset"))] if len(args) > 1 or get(node, 1, "subset") is not None else None
            if pairs is None:
                if frame.names is None:
                    self.note(node, "thay giá trị trống ở mọi cột, không ghi từng cột vì chưa biết hết tên cột")
                    return frame
                pairs = [(n, value) for n in frame.names]
            for col, v in pairs:
                frame = self.add(self.base(frame, col), col, f"COALESCE({col}, {self.formula(v, frame)})", node, v)
            return frame
        if name in SORTS:
            down = get(node, 1, "ascending")
            down = [isinstance(x, ast.Constant) and x.value in (False, 0) for x in (down.elts if isinstance(down, (ast.List, ast.Tuple)) else [down])] if down is not None else [False]
            keys = [x for a in ([get(node, 0, "by")] if name == "sort_values" else args) for x in (a.elts if isinstance(a, (ast.List, ast.Tuple)) else [a])]
            texts = [self.sort_key(k, frame) for k in keys]
            return replace(frame, order=tuple(t + (" DESC" if down[i if i < len(down) else 0] and not t.endswith(" DESC") else "") for i, t in enumerate(texts)))
        if name in LIMITS:
            count = args[0].value if args and isinstance(args[0], ast.Constant) else ""
            self.note(node, f"chỉ lấy một phần số dòng: {LIMITS[name]}({count})")
            return frame
        if name in ("groupby", "groupBy"):
            by = [get(node, 0, "by")] if name == "groupby" else args
            keys = [x for a in by for x in (a.elts if isinstance(a, (ast.List, ast.Tuple)) else [a])]
            keys = [k for x in keys for k in (self.strings(x) if self.text(x) or isinstance(x, ast.Name) and isinstance(self.env.get(x.id), list) else [x])]
            return self.group(frame, keys, node)
        if name in ("rollup", "cube"):
            self.note(node, f"{name}: ngoài các dòng theo nhóm còn có thêm dòng tổng")
            keys = [x for a in args for x in (a.elts if isinstance(a, (ast.List, ast.Tuple)) else [a])]
            return self.group(frame, [k for x in keys for k in (self.strings(x) if self.text(x) else [x])], node)
        if name in ("pivot_table", "crosstab"):
            index = get(node, 1, "index")
            across = get(node, 2, "columns")
            how = get(node, 3, "aggfunc")
            values = get(node, 0, "values")
            if index is None or across is None and values is None:
                raise Unread("")
            frame = self.group(frame, self.strings(index), node)
            if across is None:
                word = self.text(how)[0] if how is not None and self.text(how) else "mean"
                return self.totals(frame, [(v, AGGREGATES[word].format(v), node) for v in self.strings(values)], node)
            return self.spread(frame, node, across)
        if name in ("toJSON", "toPandasOnSpark", "first", "take", "agg_none"):
            return None
        if name in ("agg", "aggregate") or name in AGGREGATES and name not in ("count", "first", "last"):
            return self.aggregate(self.group(frame, [], node), node, name)
        if name == "merge" and args:
            other = self.value(args[0])
            if isinstance(other, Frame):
                return self.merge(frame, other, node, 0)
            raise Unread("bảng ghép")
        if name == "join" and args:
            other = self.value(args[0])
            if not isinstance(other, Frame):
                raise Unread("bảng ghép")
            on, how = get(node, 1, "on"), get(node, 2, "how")
            if on is None and not isinstance(how, ast.Constant):
                raise Unread("ghép theo index")
            return self.join(frame, other, node, self.text(how)[0] if how is not None and self.text(how) else "inner", on, spark=True)
        if name == "crossJoin" and args and isinstance(self.value(args[0]), Frame):
            return self.join(frame, self.value(args[0]), node, "cross", spark=True)
        if name in ("union", "unionAll", "unionByName", "append") and args:
            others = self.frames(args)
            if not others:
                raise Unread("bảng nối")
            if name in ("union", "unionAll") and frame.names and others[0].names and len(frame.names) == len(others[0].names):  # by place, not by name
                others[0] = self.flush(self.positions(others[0], list(frame.names), node))
            return self.union([frame, *others], node)
        if name == "pipe" and args and isinstance(args[0], ast.Name) and args[0].id in self.functions:
            return self.inline(self.functions[args[0].id], node, [frame, *[self.value(a) for a in args[1:]]])
        if name == "transform" and args and isinstance(args[0], ast.Name) and args[0].id in self.functions:
            return self.inline(self.functions[args[0].id], node, [frame])
        if name in ("createOrReplaceTempView", "createTempView", "createGlobalTempView", "createOrReplaceGlobalTempView", "registerTempTable") and args and self.text(args[0]):
            frame = self.flush(frame, self.text(args[0])[0])
            self.result.views.append((self.line(node), self.text(args[0])[0].upper(), frame.source))
            return None
        if name == "apply" and args:
            axis = get(node, 1, "axis")
            if isinstance(axis, ast.Constant) and axis.value in (1, "columns"):
                return Series(frame, self.formula(node, frame))
        if name in SHOWS or name in ("count", "to_csv", "to_excel", "to_parquet", "to_json", "to_html", "to_string", "to_clipboard", "to_pickle", "foreach", "foreachPartition", "take", "items", "iterrows", "sum", "mean", "nunique", "unique", "equals", "isna", "isnull", "duplicated", "value_counts"):
            return None
        raise Unread("")

    def positions(self, frame: Frame, names: list[str], node) -> Frame:
        if frame.names is None or len(frame.names) != len(names):
            raise Unread("tên cột theo thứ tự")
        return self.rename(frame, dict(zip(frame.names, names)), node)

    def save(self, node: ast.Call) -> None:
        """Rows that go into a table: find the frame, whatever the way it is written."""
        frames, root = [], node.func
        while isinstance(root, (ast.Attribute, ast.Call)):
            if isinstance(root, ast.Attribute) and root.attr in ("write", "to_sql"):
                held = self.value(root.value)
                frames = [held] if isinstance(held, Frame) else []
                break
            root = root.func if isinstance(root, ast.Call) else root.value
        if not frames:
            frames = self.frames([*node.args, *[w.value for w in node.keywords]])
        for frame in frames[:1]:
            frame = self.flush(frame if frame.changed or frame.lines[0] else replace(frame, lines=self.span(node)), saved=True)
            for table in self.saves[id(node)]:
                known = self.result.saves.setdefault(table, [])
                if frame.source not in known:
                    known.append(frame.source)

    def inline(self, made: Function, node: ast.Call, given: list | None = None):
        """Follow a call into a function that can be read."""
        name = made.node.name
        given = given if given is not None else [self.value(a) for a in node.args]
        if name in self.active or len(self.active) >= MAX_DEPTH:
            return self.opaque(node, [x for x in given if isinstance(x, Frame)], f"hàm {name}()") if any(isinstance(x, Frame) for x in given) else None
        names = [a.arg for a in made.node.args.args]
        if names[:1] in (["self"], ["cls"]):
            names = names[1:]
        bound = dict(zip(names, given))
        bound.update({w.arg: self.value(w.value) for w in node.keywords if w.arg})
        for arg, default in zip(reversed(made.node.args.args), reversed(made.node.args.defaults)):
            if arg.arg not in bound:
                bound[arg.arg] = self.value(default)
        kept = self.env, self.shift, self.fixed, self.label
        frame_names = {k: self.flush(v) if isinstance(v, Frame) else v for k, v in bound.items()}
        self.env = {**{k: v for k, v in self.env.items() if not made.outside}, **{a.arg: None for a in made.node.args.args}, **frame_names}
        self.fixed = self.fixed or (self.line(node) if made.outside else 0)
        self.shift = made.shift
        self.active.append(name)
        self.used.add(name)
        try:
            back = self.block(made.node.body)
        finally:
            self.active.pop()
            self.env, self.shift, self.fixed, self.label = kept
        return self.flush(back) if isinstance(back, Frame) else back

    # ---------- statements ----------

    def keep(self, name: str, held) -> None:
        if isinstance(held, Frame) and held.changed:
            held = replace(held, title=name)
        self.env[name] = held

    def block(self, body: list) -> object:
        """Run through statements in order. The value of return ends it."""
        for statement in body:
            back = self.statement(statement)
            if isinstance(statement, ast.Return) or back is not None and not isinstance(statement, (ast.Expr, ast.Assign, ast.AugAssign, ast.AnnAssign)):
                return back
        return None

    def assign(self, target, value, node) -> None:
        if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple) and len(target.elts) == len(value.elts):
            for a, b in zip(target.elts, value.elts):
                self.assign(a, b, node)
            return
        if isinstance(target, (ast.Name, ast.Attribute)) and not (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and isinstance(self.env.get(target.value.id), Frame)):
            name = target.id if isinstance(target, ast.Name) else target.attr
            self.label = name
            before = self.env.get(name)
            held = self.value(value)
            if isinstance(held, Frame):
                mine = isinstance(before, Frame) and held.source == before.source and held.changed and held.group is None
                held = held if mine else self.flush(held, name) if held.keys is None else held
            elif held is None and isinstance(value, (ast.Dict,)):
                held = {k.value: self.value(v) for k, v in zip(value.keys, value.values) if isinstance(k, ast.Constant)}
            self.keep(name, held)
            return
        # df["x"] = ..., df.x = ..., df.loc[mask, "x"] = ...
        where, inside, picked = None, target.value if isinstance(target, (ast.Subscript, ast.Attribute)) else None, target.slice if isinstance(target, ast.Subscript) else None
        if isinstance(inside, ast.Attribute) and inside.attr == "loc" and isinstance(picked, ast.Tuple) and len(picked.elts) == 2:
            where, picked, inside = picked.elts[0], picked.elts[1], inside.value
        if not isinstance(inside, ast.Name) or not isinstance(self.env.get(inside.id), Frame):
            self.value(value)
            return
        frame, self.label = self.env[inside.id], inside.id
        if isinstance(target, ast.Attribute) and target.attr == "columns":
            if re.search(r"attr='(?:lower|upper|strip)'", ast.dump(value)) and "columns" in ast.dump(value):
                return  # only capitals and small letters: names are compared without them
            try:
                self.env[inside.id] = self.positions(frame, self.strings(value), node)
            except Unread:
                self.env[inside.id] = self.opaque(node, [frame], "đổi tên mọi cột")
            return
        try:
            names = self.strings(picked) if picked is not None else [column(target.attr)]
            sql = self.formula(value, frame)
            if where is not None and not isinstance(where, ast.Slice):
                known = frame.names is None or names[0] in frame.names
                sql = f"CASE WHEN {self.formula(where, frame)} THEN {sql}" + (f" ELSE {names[0]}" if known else "") + " END"
            if len(names) != 1:
                raise Unread("nhiều cột một lúc")
        except Unread as error:
            others = [x for x in self.frames([value]) if x.source != frame.source]
            self.env[inside.id] = self.opaque(node, [frame, *others], f"công thức của cột mới ({error})")
            return
        self.keep(inside.id, self.add(frame, names[0], sql, node, value))

    def statement(self, node):
        """One line that cannot be followed must not stop the rest."""
        try:
            return self.follow(node)
        except (Unread, AttributeError, TypeError, IndexError, KeyError, ValueError):
            self.note(node, "chưa đọc được phép tính ở dòng này")
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                self.keep(node.targets[0].id, None)
            return None

    def follow(self, node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.functions[node.name] = Function(node, self.shift, bool(self.fixed))
        elif isinstance(node, ast.ClassDef):
            for inner in node.body:
                if isinstance(inner, ast.FunctionDef):
                    self.functions[inner.name] = Function(inner, self.shift, bool(self.fixed))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                self.assign(target, node.value, node)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            self.assign(node.target, node.value, node)
        elif isinstance(node, ast.AugAssign):
            self.assign(node.target, ast.copy_location(ast.BinOp(node.target, node.op, node.value), node), node)
        elif isinstance(node, ast.Expr):
            self.expression(node.value)
        elif isinstance(node, ast.Return):
            return self.value(node.value) if node.value is not None else None
        elif isinstance(node, ast.If):
            return self.choice(node)
        elif isinstance(node, ast.For) and self.turns(node.target, node.iter):
            for turn in self.turns(node.target, node.iter):
                self.env.update(turn)
                self.block(node.body)
        elif isinstance(node, (ast.For, ast.While, ast.With, ast.AsyncWith)):
            before = dict(self.env)
            back = self.block(node.body)
            if isinstance(node, (ast.For, ast.While)) and any(isinstance(v, Frame) and before.get(k) is not v for k, v in self.env.items()):
                self.note(node, "phép tính nằm trong vòng lặp, hình chỉ vẽ một lượt")
            return back
        elif isinstance(node, ast.Try):
            return self.block([*node.body, *node.orelse, *node.finalbody])
        return None

    def expression(self, node) -> None:
        """A line that only calls something: a save, or a change made in place."""
        inplace = isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and any(w.arg == "inplace" and isinstance(w.value, ast.Constant) and w.value.value for w in node.keywords)
        if inplace and isinstance(self.env.get(node.func.value.id), Frame):
            self.label = node.func.value.id
            held = self.value(node)
            if isinstance(held, Frame):
                self.keep(node.func.value.id, held)
            return
        self.label = ""
        if isinstance(node, ast.Call) and self.called(node) in {*LIMITS, *SHOWS}:
            return  # only shown on the screen
        self.value(node)

    def choice(self, node: ast.If):
        test = ast.dump(node.test)
        sure = self.decide(node.test)
        if "__name__" in test or sure is not None:
            return self.block(node.body if sure is not False else node.orelse)
        before = dict(self.env)
        back = self.block(node.body)
        first, self.env = self.env, dict(before)
        other = self.block(node.orelse)
        second = self.env
        changed = [k for k in {*first, *second} if first.get(k) is not second.get(k) and isinstance(first.get(k) or second.get(k), Frame)]
        for name in changed:
            one, two = first.get(name), second.get(name)
            if isinstance(one, Frame) and isinstance(two, Frame):
                self.note(node, f"{name} được tính khác nhau tuỳ điều kiện if, hình chỉ vẽ nhánh đầu")
        self.env = {**second, **first}
        return back if back is not None else other


def read_frames(trees: list[tuple[ast.Module, int]], queries, saves, outside=None, table_columns=lambda name: None) -> Result:
    """trees: every cell or file with its first line."""
    reader = Reader(queries, saves, outside or {}, table_columns)
    for tree, first in trees:  # a function may stand below the place that uses it
        reader.shift = first - 1
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                reader.statement(node)
    mine = {name: f for name, f in reader.functions.items() if name not in (outside or {})}
    try:
        for tree, first in trees:
            reader.shift = first - 1
            for node in tree.body:
                reader.statement(node)
        for name, made in mine.items():  # started from outside, for example by a scheduler
            if name not in reader.used:
                kept, said, filled = dict(reader.env), len(reader.result.notes), len(reader.result.saves)
                reader.shift, reader.label = made.shift, ""
                reader.active.append(name)
                reader.env.update({a.arg: None for a in made.node.args.args})
                reader.block(made.node.body)
                reader.active.pop()
                reader.env = kept
                if made.node.args.args and len(reader.result.saves) == filled:  # what goes in is not known, so nothing to warn about
                    del reader.result.notes[said:]
    except RecursionError:
        reader.result.notes.append("Code Python lồng quá sâu, có thể thiếu bước.")
    for name, held in reader.env.items():
        if isinstance(held, Frame) and held.changed and held.keys is None:
            reader.flush(held, name)
    return reader.result
