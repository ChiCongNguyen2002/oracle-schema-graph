"""Read Oracle views, procedures, functions, packages and triggers as the steps they run. Best effort, nothing is executed."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .dbt import AFTER_FROM, SOURCE, Item, Project, Rel, Token, Tokens, closing, conditions, dotted, is_name, plain, split, whole
from .models import Column, DbObject, Table
from .plsql import Code, Parser, Statement, Unit, read_units, scan

VIEWS = {"VIEW", "MATERIALIZED VIEW"}
CODE = {"PROCEDURE", "FUNCTION", "PACKAGE", "TRIGGER"}
NOTHING = Table("SYS", "DUAL", "DUAL")
WRAPPED = re.compile(r"\bwrapped\b", re.I)
SYSTEM = re.compile(r"^(DBMS_|UTL_|APEX_|HTP$|HTF$|OWA|SYS$|RAISE_APPLICATION_ERROR$|STANDARD$)")
QUIET = {"NULL", "COMMIT", "ROLLBACK", "SAVEPOINT", "RAISE", "EXIT", "CONTINUE", "GOTO", "CLOSE", "SET", "LOCK", "PRAGMA", "TYPE",
         "SUBTYPE", "ALTER"}
AFTER_TABLE = {"PARTITION", "SUBPARTITION", "SAMPLE", "SEED", "PIVOT", "UNPIVOT", "VERSIONS", "MATCH_RECOGNIZE"}
ADDS = {"SUM", "COUNT"}
TABLE_WORDS = {"FROM", "JOIN", "INTO", "UPDATE", "TABLE", "USING"}


@dataclass
class Member:
    """A procedure, function or trigger that gets its own list of steps."""
    id: str
    name: str
    obj: DbObject
    unit: Unit
    code: Code
    shared: list[list[Tokens]]
    table: Table | None = None  # of a trigger
    when: str = ""


def cut(tokens: Tokens, *words: str) -> list[tuple[str, Tokens]]:
    """Split before each of these words, outside brackets and CASE ... END: [("", before), (word, after), ...]."""
    parts, depth, cases = [("", [])], 0, 0
    for i, one in enumerate(tokens):
        cases += one == ("word", "CASE")
        if depth == 0 and cases == 0 and one[0] == "word" and one[1] in words and tokens[i - 1:i] != [("op", ".")]:
            parts.append((one[1], []))
        else:
            parts[-1][1].append(one)
        cases -= one == ("word", "END") and cases > 0
        depth += (one == ("op", "(")) - (one == ("op", ")"))
    return parts


def unwrap(tokens: Tokens) -> Tokens:
    while tokens and tokens[0] == ("op", "(") and closing(tokens, 0) == len(tokens) - 1:
        tokens = tokens[1:-1]
    return tokens


def listed(tokens: Tokens) -> list[Tokens]:
    return [p for p in split(tokens, lambda i: tokens[i] == ("op", ",")) if p]


def apart(a: tuple, b: tuple) -> bool:
    """Whether two places stand in different branches of the same IF, so that only one of them runs."""
    for one, other in zip(a, b):
        if one[1] == other[1] and one[2] != other[2]:
            return True
        if one[1] != other[1]:
            return False
    return False


def around(a: tuple, b: tuple) -> bool:
    """Whether place a always runs when place b runs."""
    return len(a) <= len(b) and all(x[1:3] == y[1:3] for x, y in zip(a, b))


class Oracle(Project):
    after_from = AFTER_FROM - {"QUALIFY", "LIMIT", "WINDOW", "SORT", "DISTRIBUTE"} | {"CONNECT", "START", "FETCH", "OFFSET", "FOR", "MODEL"}
    KEPT = ("model", "shown", "ctes", "touched", "doubts", "nested", "scopes", "owner", "code", "writers", "values", "records", "cursors",
            "opened", "strings", "context", "also", "calc", "path", "older", "order", "ahead", "table_of", "read_ids", "rows", "group")

    def __init__(self, db: str, find, objects: list[DbObject], tables: dict[str, Table]):
        super().__init__({})
        self.prefix, self.db, self.lookup, self.tables_by_id = "", db, find, tables
        self.older: dict[str, list[str]] = {}
        self.table_of: dict[str, str] = {}
        self.read_ids: set[str] = set()
        self.rows: set[str] = set()
        self.group: Tokens = []
        self.strangers: dict[str, Table] = {}
        self.members: dict[str, Member] = {}
        self.by_name: dict[str, Member] = {}
        self.returns: dict[str, list[str]] = {}
        self.warnings: list[str] = []
        self.done: dict[str, list[tuple[str, str]]] = {}  # table id: (procedure, its last step that writes it)
        self.reset("", Code([]), "")
        closed, failed = [], []
        views = [o for o in objects if o.kind in VIEWS and o.text]
        for obj in objects:
            if obj.kind in CODE and WRAPPED.search(obj.text[:400]):
                closed.append(f"{obj.owner}.{obj.name}")
            elif obj.kind in CODE and obj.text:
                self.attempt(obj, self.collect, failed)
        for obj in views:
            self.attempt(obj, self.read_view, failed)
        for member in list(self.members.values()):
            self.attempt(member, self.read_member, failed)
        self.pipelines = {key: p for key, p in self.pipelines.items() if p["steps"]}
        if closed:
            self.warnings.append(f"{len(closed)} object bị mã hoá (wrapped) nên không đọc được bên trong: " + ", ".join(sorted(closed)[:10]))
        partly = sorted(p["name"] for p in self.pipelines.values() if "unread" in p)
        if partly:
            self.warnings.append(f"{len(partly)} chương trình có lệnh chưa đọc được, đã ghi rõ dòng ở từng trang: " + ", ".join(partly[:10]))
        if failed:
            self.warnings.append(f"{len(failed)} object chưa bung được từng bước, chỉ xem được SQL: " + ", ".join(sorted(failed)[:10]))

    def attempt(self, what, act, failed: list[str]) -> None:
        """Strange code must never stop the rest from being read."""
        kept, reading = {name: getattr(self, name) for name in self.KEPT}, set(self.reading)
        try:
            act(what)
        except Exception:  # noqa: BLE001
            self.reading = reading
            self.pipelines.pop(what.id if isinstance(what, Member) else what.path, None)
            failed.append(what.name if isinstance(what, Member) else f"{what.owner}.{what.name}")
        for name, value in kept.items():
            setattr(self, name, value)

    def reset(self, model: str, code: Code, owner: str) -> None:
        self.model, self.shown, self.ctes, self.touched, self.nested, self.scopes = model, {}, {}, set(), [], []
        self.code, self.owner, self.doubts = code, owner, []
        self.writers: dict[str, list[tuple[str, tuple]]] = {}  # table id: (step, context)
        self.values: dict[str, list[tuple[str, str, tuple]]] = {}  # variable: (step, column, context)
        self.records: dict[str, Rel] = {}
        self.cursors: dict[str, Tokens] = {}
        self.opened: dict[str, Rel] = {}
        self.strings: dict[str, Tokens] = {}
        self.context: tuple = ()
        self.also: dict[str, list[str]] = {}
        self.calc: tuple | None = None
        self.order: list[tuple[str, tuple]] = []  # every statement, in the order it runs
        self.ahead: dict[str, list[str]] = {}
        self.path: list[str] = []
        self.older, self.table_of, self.read_ids, self.rows, self.group = {}, {}, set(), set(), []

    # ---------- names ----------

    def table(self, parts: list[str], link: str = "") -> Table:
        found = self.lookup(parts, self.owner, link)
        if found:
            return found
        if parts[-1] == "DUAL":
            return NOTHING
        name = parts[-1] + (f"@{link.split('.')[0]}" if link else "")
        owner = parts[-2] if len(parts) > 1 else "" if link else self.owner
        new = Table(owner, name, SOURCE, db="" if link else self.db)
        return self.strangers.setdefault(new.id, new)

    def label(self, table: Table) -> str:
        return table.name.lower()

    def rel(self, table: Table) -> Rel:
        """The table as this place in the code finds it: after the steps above that wrote it."""
        before = self.before(table.id)
        node = before[0] if before else table.id
        self.also[node] = before[1:]
        return Rel(table, node=node, label=self.label(table), keys=list(table.pk) or None)

    def before(self, table_id: str) -> list[str]:
        """The steps above that left the rows this place finds in the table, latest first."""
        return self.earlier(self.writers.get(table_id, []), self.older)

    def earlier(self, places: list[tuple[str, tuple]], known: dict[str, list[str]]) -> list[str]:
        found, covered = [], set()
        for step, context in reversed(places):
            if apart(context, self.context) or step in covered:
                continue
            found.append(step)
            covered.update(known.get(step, []))
            if around(context, self.context):
                break
        return found

    def table_at(self, tokens: Tokens, start: int, end: int, parts: list[str]) -> Rel:
        link = self.code.links.get(tokens[end - 1].start, "")
        if not link and len(parts) == 1 and parts[0] in self.records and not self.lookup(parts, self.owner):
            return self.records[parts[0]]
        return self.rel(self.table(parts, link))

    def special(self, tokens: Tokens, i: int, ctes: dict[str, Rel], names: dict[str, Rel]) -> tuple[Rel, int, str] | None:
        if tokens[i] == ("word", "LATERAL") and tokens[i + 1:i + 2] == [("op", "(")]:
            end = closing(tokens, i + 1)
            self.scopes.append(names)
            rel = self.query(tokens[i + 2:end], ctes, self.inner(tokens, end), tokens[min(end, len(tokens) - 1)].start)
            self.scopes.pop()
            return rel, end + 1, ""
        if tokens[i][0] not in ("word", "quoted"):
            return None
        parts, end = dotted(tokens, i)
        if tokens[end:end + 1] != [("op", "(")]:
            return None
        stop = closing(tokens, end)
        if parts[-1] == "ONLY":
            named, _ = dotted(tokens, end + 1)
            return self.rel(self.table(named)), stop + 1, named[-1]
        # A function that gives back rows, such as TABLE(f(x)).
        inside = tokens[end + 1:stop]
        self.scopes.append(names)
        kept, self.touched, count = self.touched, set(), len(self.nested)
        self.columns(tokens[i:stop + 1] if parts[-1] != "TABLE" else inside, names)
        nested, self.nested[count:] = self.nested[count:], []
        touched, self.touched = self.touched, kept
        self.scopes.pop()
        if nested and nested[0].join == "HÀM":
            return Rel(None, {}, nested[0].node, nested[0].label, star=Rel(self.stranger(nested[0].label), node=nested[0].node)), stop + 1, ""
        named = plain(inside)
        if named and named[-1] in self.records:
            return self.records[named[-1]], stop + 1, ""
        rel = Rel(self.stranger(parts[-1]), label=self.text(tokens[i:end]).lower())
        rel.node = rel.table.id
        rel.notes = [["TỪ", self.text(tokens[i:stop + 1])]] if touched else []
        return rel, stop + 1, ""

    def stranger(self, name: str) -> Table:
        new = Table("", name, SOURCE, db=self.db)
        return self.strangers.setdefault(new.id, new)

    def inner(self, tokens: Tokens, end: int) -> str:
        i = end + 1 + (tokens[end + 1:end + 2] == [("word", "AS")])
        named = i < len(tokens) and tokens[i][0] in ("word", "quoted") and is_name(tokens, i)
        return "truy vấn con " + self.text(tokens[i:i + 1]) if named else "truy vấn con"

    def shape(self, tokens: Tokens, i: int, rel: Rel) -> tuple[Rel, int]:
        while i < len(tokens) and tokens[i][0] == "word":
            word, start = tokens[i][1], i
            if word == "AS" and tokens[i + 1:i + 2] == [("word", "OF")] or word == "VERSIONS":
                i += 3 if word == "AS" else 1
                while i < len(tokens) and not is_name(tokens, i) and tokens[i][1] not in ("JOIN", "LEFT", "INNER", ","):
                    i = closing(tokens, i) + 1 if tokens[i] == ("op", "(") else i + 1
                    if i < len(tokens) and tokens[i - 1][0] == "op" and tokens[i - 1][1] in "+-*/":
                        i += 1
            elif word in AFTER_TABLE:
                while i < len(tokens) and tokens[i] != ("op", "("):
                    i += 1
                i = closing(tokens, i) + 1
            else:
                break
            if word in ("PIVOT", "UNPIVOT"):
                rel = self.turn(rel, tokens[start:i])
            else:
                rel = Rel(rel.table, rel.items, rel.node, rel.label, rel.keys, rel.star, notes=[*rel.notes, ["CHỈ ĐỌC", self.text(tokens[start:i])]])
        return rel, i

    def turn(self, rel: Rel, tokens: Tokens) -> Rel:
        """PIVOT and UNPIVOT make a step of their own."""
        i = next(k for k, t in enumerate(tokens) if t == ("op", "("))
        head, *rest = cut(tokens[i + 1:closing(tokens, i)], "FOR")
        body = rest[0][1] if rest else []
        by, *options = cut(body, "IN")
        options = listed(unwrap(options[0][1])) if options else []
        names, known = {"": rel}, list(rel.table.columns if rel.table else rel.items)
        used, items, found = set(), {}, []

        def uses(part: Tokens) -> list:
            self.touched = set()
            self.columns(part, names)
            return sorted([a, b] for a, b in self.touched)

        def named(part: Tokens) -> tuple[Tokens, str]:
            before, *after = cut(part, "AS")
            if after:
                return before[1], after[0][1][0][1] if after[0][1] else ""
            if len(part) > 1 and part[-1][0] in ("word", "quoted"):
                return part[:-1], part[-1][1]
            return part, ""

        if tokens[0][1] == "PIVOT":
            axis = uses(by[1])
            used = {b for _, b in axis}
            for option in options:
                value, name = named(option)
                for call in listed(head[1]):
                    expression, extra = named(call)
                    needs = uses(expression)
                    used |= {b for _, b in needs}
                    full = "_".join(x for x in (name or self.text(value), extra) if x)
                    items[full] = Item(None, set())
                    text = f"{self.text(expression)} khi {self.text(by[1])} = {self.text(value)}"
                    found.append({"name": full, "how": "calc", "exprs": [text], "code": [self.original(call)], "uses": needs + axis})
        else:
            values = [t[1] for t in head[1] if t[0] in ("word", "quoted")]
            takes = [named(option) for option in options]
            used = {t[1] for part, _ in takes for t in part if t[0] in ("word", "quoted")}
            for at, value in enumerate(values):
                needs = [[rel.node, unwrap(part)[2 * at][1]] for part, _ in takes if len(unwrap(part)) > 2 * at]
                found.append({"name": value, "how": "calc", "exprs": [self.text(tokens)], "code": [self.original(tokens)], "uses": needs})
            for one in by[1]:
                if one[0] in ("word", "quoted"):
                    found.append({"name": one[1], "how": "calc", "exprs": ["tên cột gốc của mỗi dòng"], "code": [self.original(tokens)], "uses": []})
            items = {c["name"]: Item() for c in found}
        kept = [{"name": c, "how": "copy", "exprs": [c], "uses": [[rel.node, c]]} for c in known if c not in used]
        if not self.all_known(rel):
            kept.append({"name": "*", "how": "star", "exprs": ["*"], "uses": [[rel.node, "*"]]})
        info = {"inputs": [self.entry(rel)], "where": [], "groupBy": [], "distinct": False, "other": []}
        step = self.add(f"{tokens[0][1]} {rel.label}", tokens, [info], kept + found)
        step["verb"] = tokens[0][1].lower()
        items = {**{c["name"]: Item() for c in kept if c["name"] != "*"}, **items}
        return Rel(None, items, step["id"], rel.label, star=None if self.all_known(rel) else rel)

    @staticmethod
    def entry(rel: Rel, join: str = "FROM", on: list | None = None, alias: str = "") -> dict:
        return {"node": rel.node, "name": rel.label, "alias": alias.lower(), "join": join, "on": on or [], "extra": []}

    def all_known(self, rel: Rel) -> bool:
        if rel.table:
            return rel.table.kind != SOURCE and bool(rel.table.columns) or rel.table is NOTHING
        return not rel.star

    def has(self, rel: Rel, column: str) -> bool:
        return column in (rel.table.columns if rel.table else rel.items) or self.only(rel, column) != column

    @staticmethod
    def only(rel: Rel, column: str) -> str:
        """COLUMN_VALUE is the one column of a list."""
        return next(iter(rel.items)) if column == "COLUMN_VALUE" and not rel.table and len(rel.items) == 1 else column

    def hit(self, rel: Rel, column: str) -> Item | None:
        column = self.only(rel, column)
        item = self.column_of(rel, column)
        if item is not None:
            for node in [rel.node, *self.also.get(rel.node, [])]:
                self.touched.add((node, column))
        return item

    def column_of(self, rel: Rel, column: str) -> Item | None:
        if rel.table is None:
            if column not in rel.items and rel.star:
                return Item() if self.column_of(rel.star, column) else None
            return rel.items.get(column)
        if column not in rel.table.columns:
            if rel.table.kind != SOURCE and rel.table.columns or rel.table is NOTHING:
                return None
            if rel.table.kind == SOURCE:
                rel.table.columns[column] = Column(column, "", True, "")
        return Item((rel.table.name, column), {(rel.node, column)})

    def find(self, parts: list[str], names: dict[str, Rel]) -> Item | None:
        """Nearest first: the tables of this query, those of the queries around it, then PL/SQL variables."""
        scopes = [names, *(s for s in reversed(self.scopes) if s is not names)]
        parts = whole(parts, {*self.records, *(alias for s in scopes for alias in s)})
        column = parts[-1]
        if len(parts) > 1:
            rel = next((s[parts[-2]] for s in scopes if parts[-2] in s), None)
            if twins := next((t for s in scopes if (t := self.twins(parts[-2], s))), []):
                rel = self.one_of(column, twins)
                return self.hit(rel, column) if rel else None
            if rel:
                return self.hit(rel, column)
            if ".".join(parts[-2:]) in self.values:
                return self.value(".".join(parts[-2:]))
            if parts[-2] in self.records:
                return self.hit(self.records[parts[-2]], column)
            self.called(parts)
            return None
        for scope in scopes:
            known = [r for r in scope.values() if self.has(r, column)]
            if known:
                return self.hit(known[0], column)
        if column in self.values:
            return self.value(column)
        if column in self.records:
            rel = self.records[column]
            self.touched |= {(rel.node, c) for c in rel.items}
            return Item()
        for scope in scopes:
            open_ones = [r for r in scope.values() if not self.all_known(r)]
            if len(open_ones) == 1:  # the columns of the others are known, and it is not among them
                return self.hit(open_ones[0], column)
            if open_ones:
                self.doubt(column, self.narrow(column, open_ones))
                return None
        if scopes and any(scopes):
            self.doubt(column, [])
        return None

    def value(self, name: str) -> Item:
        uses = set()
        for step, column, context in self.values[name]:
            if step and not apart(context, self.context):
                uses.add((step, column))
        self.touched |= uses
        return Item(None, uses)

    def define(self, name: str, uses: list[tuple[str, str]]) -> None:
        """A variable gets a value here. Inside an IF or a loop the older value may still be there."""
        old = [d for d in self.values.get(name, []) if not around(self.context, d[2])]
        self.values[name] = old + [(step, column, self.context) for step, column in uses]

    def member(self, parts: list[str]) -> Member | None:
        name = ".".join(parts)
        tries = [".".join([*self.path[:n], name]) for n in range(len(self.path), 0, -1)] + [name]
        return next((self.by_name[t] for t in tries if t in self.by_name), None)

    def called(self, parts: list[str]) -> None:
        if len(parts) == 1 and parts[0] in self.records:
            rel = self.records[parts[0]]
            self.touched |= {(rel.node, c) for c in list(rel.items)[:1]}
            return
        member = self.member(parts)
        if not member or member.unit.kind != "FUNCTION":
            return
        if member.id not in self.pipelines:
            kept = {name: getattr(self, name) for name in self.KEPT}
            try:
                self.read_member(member)
            finally:
                for name, value in kept.items():
                    setattr(self, name, value)
        if not self.pipelines[member.id]["steps"] and member.id in self.returns:
            return
        self.touched |= {(step, "RETURN") for step in self.returns.get(member.id, [])}
        if all(n.node != member.id for n in self.nested):
            self.nested.append(Rel(node=member.id, label=member.name.lower(), join="HÀM"))

    # ---------- queries ----------

    def clauses(self, body: Tokens) -> list[int]:
        found = []
        for i in super().clauses(body):
            following = body[i + 1:i + 2]
            real = {"FETCH": [("word", "FIRST"), ("word", "NEXT")], "OFFSET": None}.get(body[i][1], [])
            if body[i - 1:i] == [("op", ".")] or real and following and following[0] not in real:
                continue
            found.append(i)
        return found

    def after_cte(self, tokens: Tokens, i: int) -> int:
        while i < len(tokens) and tokens[i][1] in ("SEARCH", "CYCLE"):
            while i < len(tokens) and tokens[i] != ("op", ",") and tokens[i] != ("word", "SELECT"):
                i += 1
        return i

    def refs(self, tokens: Tokens, names: dict[str, Rel]) -> tuple[list[tuple[str, str]], set[str], bool]:
        """(alias, column) of each column of this query, the aliases marked (+), and whether every name is understood."""
        found, outer, sure, i = [], set(), True, 0
        while i < len(tokens):
            if not is_name(tokens, i):
                i += 1
                continue
            parts, i = dotted(tokens, i)
            if tokens[i:i + 1] == [("op", "(")] and (len(parts) < 3 or parts[0] not in names):
                continue
            parts = whole(parts, names)
            alias = parts[-2] if len(parts) > 1 else ""
            if alias not in names:
                known = [a for a, rel in names.items() if len(parts) == 1 and self.has(rel, parts[0])]
                alias = known[0] if known else ""
                sure = sure and (bool(known) or len(parts) > 1 or parts[0] in self.values)
            if alias:
                found.append((alias, parts[-1]))
                if tokens[i - 1].start in self.code.outer:
                    outer.add(alias)
        return found, outer, sure

    def spread(self, inputs: list[list], where: list[Tokens], names: dict[str, Rel]) -> tuple[list[list], list[Tokens]]:
        """FROM a, b WHERE a.id = b.id (+) says the same as FROM a LEFT JOIN b ON a.id = b.id."""
        inputs = [x for x in inputs if names[x[1]].table is not NOTHING]
        if inputs and inputs[0][0] == ",":
            inputs[0][0] = "FROM"
        if not any(x[0] == "," for x in inputs[1:]):
            return inputs, where
        links, kept, sure, tied_up = [], [], True, set()
        for part in where:
            refs, outer, known = self.refs(part, names)
            aliases = list(dict.fromkeys(a for a, _ in refs))
            tops = [t for t, d in self.levels(part) if d == 0]
            nested = ("word", "SELECT") in part
            sure = sure and (known or nested)
            joins = (len(aliases) > 1 or outer) and not nested and (len(where) > 1 or ("word", "OR") not in tops)
            if joins:
                links.append((part, aliases, outer))
            else:
                kept.append(part)
                tied_up |= set(aliases) if len(aliases) > 1 else set()
        if all(x[0] == "," for x in inputs[1:]):
            left, placed = list(inputs), []
            while left:
                here = {x[1] for x in placed}

                def ready(x: list, here: set = here) -> bool:
                    return all(set(a) - {x[1]} <= here for _, a, o in links if x[1] in o)

                def tied(x: list, here: set = here) -> bool:
                    return any(x[1] in a and here & set(a) for _, a, _ in links)

                free = [x for x in left if ready(x)] or left
                pick = next((x for x in free if tied(x)), free[0])
                left.remove(pick)
                placed.append(pick)
            inputs = placed
            inputs[0][0] = "FROM"
        place = {x[1]: i for i, x in enumerate(inputs)}
        own: dict[int, list] = {}
        for part, aliases, outer in links:
            at = max(place[a] for a in aliases)
            if at and inputs[at][0] in (",", "FROM"):
                own.setdefault(at, []).append((part, outer, inputs[at][1]))
            else:
                kept.append(part)
        for i, x in enumerate(inputs[1:], 1):
            if i in own:
                x[2] = [p for p, _, _ in own[i]]
                outer = set().union(*(o for _, o, _ in own[i]))
                x[0] = "LEFT JOIN" if x[1] in outer else "RIGHT JOIN" if outer else "JOIN"
            elif x[0] == "," and (not sure or x[1] in tied_up):
                x[0] = "CÙNG FROM"
        return inputs, [p for p in where if any(p is k for k in kept)]

    @staticmethod
    def uncovered(alias: str, rel: Rel, parts: list[Tokens]) -> list[str]:
        return []

    def keysets(self, rel: Rel) -> list[tuple]:
        if rel.table:
            return [tuple(k) for k in (rel.table.pk, *rel.table.uniques) if k]
        return [tuple(rel.keys)] if rel.keys else []

    def pins(self, parts: list[Tokens], names: dict[str, Rel]) -> list[tuple[str, str, set[str]]]:
        """(alias, column, aliases of the other side) for each equality."""
        found = []
        for part in parts:
            sides = split(part, lambda i, part=part: part[i] == ("op", "="))
            if len(sides) != 2 or ("word", "OR") in part:
                continue
            for one, other in (sides, sides[::-1]):
                column = plain(unwrap(one))
                refs = self.refs(one, names)[0] if column else []
                if len(refs) == 1:
                    found.append((*refs[0], {a for a, _ in self.refs(other, names)[0]}))
        return found

    def weigh(self, info: dict, head: Tokens, inputs: list[list], where: list[Tokens], names: dict[str, Rel]) -> None:
        """Mark joins that give more rows, and sums that then count one row several times."""
        for entry, one in zip(info["inputs"], inputs):
            info["other"] += names[one[1]].notes
            for node in self.also.get(entry["node"], []):
                info["inputs"].append(self.entry(Rel(node=node, label=entry["name"]), "HOẶC"))
        conds = [p for x in inputs for p in (x[2] if x[2] and isinstance(x[2][0], list) else conditions(x[2]))]
        pins = self.pins([*conds, *where], names)

        def missing(alias: str, near: set[str]) -> list[str]:
            """Key columns of alias that stay open when the rows of near are given. Empty: at most one row."""
            fixed = {c for a, c, others in pins if a == alias and others <= near and alias not in others}
            return min(([c for c in key if c not in fixed] for key in self.keysets(names[alias])), key=len, default=[])

        for number, (entry, one) in enumerate(zip(info["inputs"], inputs)):
            if number and "JOIN" in one[0] and "SEMI" not in one[0]:
                more = missing(one[1], {x[1] for x in inputs[:number]})
                if more:
                    entry["many"] = more
        for entry in info["inputs"]:
            step = self.last() if entry["join"] == "TRONG ĐIỀU KIỆN" and self.pipelines[self.model]["steps"] else None
            step = next((s for s in self.pipelines[self.model]["steps"] if s["id"] == entry["node"]), None) if step else None
            if step and len(step["columns"]) == 1 and re.fullmatch(r"\d+|'[^']*'|NULL|\*", step["columns"][0]["exprs"][0], re.I):
                step["columns"] = []
        self.lean(info, [*conds, *where], names)
        grouped = {(a, c) for g in listed(self.group) for a, c in self.refs(g, names)[0]} if info["groupBy"] else set()
        repeat, i = [], 0
        while i < len(head):
            if head[i][0] == "word" and head[i][1] in ADDS and head[i + 1:i + 2] == [("op", "(")]:
                end = closing(head, i + 1)
                inside, start, i = head[i + 2:end], i, end
                if head[end + 1:end + 2] == [("word", "OVER")] or inside[:1] and inside[0][1] in ("DISTINCT", "UNIQUE"):
                    continue
                if inside[:1] == [("word", "CASE")]:
                    # SUM(CASE WHEN ... THEN 1 ELSE 0 END) counts rows on purpose.
                    shown = [t for word, part in cut(inside[1:-1], "WHEN", "THEN", "ELSE") if word in ("THEN", "ELSE") for t in part]
                    if not self.refs(shown, names)[0]:
                        continue
                near = {a for a, _ in self.refs(inside, names)[0]}
                if not near or ("word", "SELECT") in inside:
                    continue
                told = self.text(head[start:end + 1])
                linked = {frozenset({a, *o}) for a, _, o in pins}
                grown = True
                while grown:
                    grown = False
                    for x in inputs:
                        joined = any(x[1] in pair and pair & near for pair in linked)
                        if x[1] not in near and joined and self.keysets(names[x[1]]) and not missing(x[1], near):
                            near.add(x[1])
                            grown = True
                for x in inputs:
                    open_keys = missing(x[1], near) if x[1] not in near else []
                    joined = any(x[1] in pair and pair & near for pair in linked)
                    if joined and open_keys and not all((x[1], c) in grouped for c in open_keys):
                        of = names[next(iter(sorted({a for a, _ in self.refs(inside, names)[0]})))].label
                        repeat.append({"sum": told, "of": of, "by": names[x[1]].label, "node": names[x[1]].node, "per": open_keys})
                        break
            i += 1
        if repeat:
            info["repeat"] = [r for n, r in enumerate(repeat) if r not in repeat[:n]]

    def lean(self, info: dict, parts: list[Tokens], names: dict[str, Rel]) -> None:
        """Conditions such as x.id = r.id depend on the step that gave r."""
        have = {i["node"] for i in info["inputs"]}
        for part in parts:
            i = 0
            while i < len(part):
                if part[i][0] not in ("word", "quoted"):
                    i += 1
                    continue
                found, end = dotted(part, i)
                found = whole(found, {*names, *self.records})
                i = max(end, i + 1)
                nodes = []
                if len(found) > 1 and found[-2] in names or len(found) == 1 and any(self.has(r, found[0]) for r in names.values()):
                    continue
                if ".".join(found[-2:]) in self.values:
                    nodes = [n for n, _, c in self.values[".".join(found[-2:])] if n and not apart(c, self.context)]
                elif found[0] in self.records and self.records[found[0]].node:
                    nodes = [self.records[found[0]].node]
                for node in nodes:
                    if node not in have and "#" in node:
                        have.add(node)
                        info["inputs"].append(self.entry(Rel(node=node, label=self.name_of(node)), "BIẾN"))

    def select(self, tokens: Tokens, ctes: dict[str, Rel], rel: Rel | None) -> tuple[dict, Rel | None, dict, list[dict]]:
        if tokens[1:2] == [("word", "UNIQUE")]:
            tokens = [tokens[0], token_like(tokens[1], "DISTINCT"), *tokens[2:]]
        elif tokens[1:2] == [("word", "ALL")]:
            tokens = [tokens[0], *tokens[2:]]
        kept = self.group
        clause = [part for word, part in cut(tokens, "GROUP", "HAVING", "ORDER", "CONNECT", "START", "FETCH", "OFFSET") if word == "GROUP"]
        self.group = clause[0][1:] if clause else []
        items, star, info, found = super().select(tokens, ctes, rel)
        self.group = kept
        if rel is not None and info["distinct"] and not star:
            rel.keys = rel.keys or list(items)
        titles = {"CONNECT BY": "CONNECT BY", "START BY": "START WITH", "FETCH BY": "FETCH", "OFFSET BY": "OFFSET", "FOR BY": "FOR UPDATE",
                  "MODEL BY": "MODEL"}
        info["other"] = [[titles.get(title, title), re.sub(r"^(WITH|UPDATE|SIBLINGS BY) ?", "", text)] for title, text in info["other"]]
        return items, star, info, found

    # ---------- steps ----------

    def add(self, name: str, tokens: Tokens, arms: list[dict], columns: list[dict]) -> dict:
        """A step that query() did not make."""
        steps, number = self.pipelines[self.model]["steps"], 2
        used = {s["id"] for s in steps}
        node = base = f"{self.model}#{name}"
        while node in used:
            node, number = f"{base} {number}", number + 1
        step = {"id": node, "name": name, "line": 0, "sql": "", "arms": arms, "columns": columns, "keys": None, "branch": False}
        self.span(step, tokens)
        steps.append(step)
        return step

    def span(self, step: dict, tokens: Tokens) -> None:
        source, start, end = self.texts[self.model], tokens[0].start, max(t.end for t in tokens)
        before = source.rfind("\n", 0, start) + 1
        step["line"] = source.count("\n", 0, start) + 1
        step["sql"] = source[before:end] if not source[before:start].strip() else source[start:end]

    def finish(self, step: dict, verb: str, tokens: Tokens, table: Table | None = None, empties: bool = False) -> dict:
        """Say what a step does, and to which table."""
        step["verb"] = verb
        step["within"] = self.told(self.context)
        if tokens:
            line = self.texts[self.model].count("\n", 0, tokens[0].start) + 1
            if line < step["line"]:
                step["head"] = [line, self.texts[self.model].count("\n", 0, self.end_of_head(tokens)) + 1]
        if verb and step["id"] not in {key for key, _ in self.order}:
            step["after"] = self.earlier(self.order, self.ahead)
            self.ahead[step["id"]] = step["after"] + [x for a in step["after"] for x in self.ahead.get(a, [])]
            self.order.append((step["id"], self.context))
        if table:
            step["target"], step["to"] = table.id, self.label(table)
            older = self.before(table.id) if not empties else []
            self.older[step["id"]] = older + [x for o in older for x in self.older.get(o, [])]
            for node in older:
                if all(i["node"] != node for arm in step["arms"] for i in arm["inputs"]):
                    step["arms"][0]["inputs"].append(self.entry(Rel(node=node, label=self.label(table)), "TRƯỚC ĐÓ"))
            keeps = [n for n in older if self.verb_of(n) != "truncate"]
            if verb == "insert" and keeps:
                written = {s["id"]: {c["name"] for c in s["columns"]} for s in self.pipelines[self.model]["steps"] if s["id"] in keeps}
                for column in step["columns"]:
                    column["uses"] += [[n, column["name"]] for n in keeps if written.get(n, set()) & {column["name"], "*"}]
            elif emptied := set(older) - set(keeps):  # nothing is left in the table to keep a value of
                for column in step["columns"]:
                    column["uses"] = [u for u in column["uses"] if u[0] not in emptied or u[1] == "*"]
            self.writers.setdefault(table.id, []).append((step["id"], self.context))
        self.calc = None
        return step

    def told(self, context: tuple) -> list[list[str]]:
        """The IFs and loops around a statement, in the words of the code."""
        found = []
        for kind, _, _, words in context:
            query = next((i for i, t in enumerate(words) if t[1] == "SELECT"), None)
            if kind == "loop" and query is not None:
                words = words[:2]
            found.append([kind, self.text(words) if words else ""])
        return found

    def end_of_head(self, tokens: Tokens) -> int:
        i = next((k for k, t in enumerate(tokens) if t[1] in ("SELECT", "WITH")), 1)
        return tokens[max(i - 1, 0)].end

    def verb_of(self, node: str) -> str:
        return next((s.get("verb", "") for s in self.pipelines[self.model]["steps"] if s["id"] == node), "")

    def last(self) -> dict:
        return self.pipelines[self.model]["steps"][-1]

    def expression(self, name: str, tokens: Tokens, names: dict[str, Rel]) -> dict:
        """One value: what it is made of."""
        found: list[dict] = []
        self.touched, since = set(), len(self.doubts)
        kept, self.nested = self.nested, []
        column = plain(tokens)
        if column:
            self.find(column, names)
        else:
            self.columns(tokens, names)
        uses = sorted([node, used] for node, used in self.touched)
        unsure = self.told_doubts(since)
        same = column and (uses or unsure) and tokens[0] != ("word", "CAST")
        found = {"name": name, "how": ("copy" if column[-1] == name else "rename") if same else "calc",
                 "exprs": [self.text(tokens)], "uses": uses, "nested": self.nested, "lines": [self.line_of(tokens)], **unsure}
        if found["how"] == "calc":
            found["code"] = [self.original(tokens)]
        self.nested = kept
        return found

    def arm(self, columns: list[dict], first: list[dict] = (), where: list[Tokens] = (), names: dict | None = None) -> dict:
        """The inputs of a statement that is not a SELECT: its own table, then everything its values come from."""
        info = {"inputs": list(first), "where": [], "groupBy": [], "distinct": False, "other": []}
        kept, self.nested = self.nested, []
        for part in where:
            self.columns(part, names or {})
            info["where"].append(self.text(part))
        inside, self.nested = self.nested, kept
        self.lean(info, list(where), names or {})
        have = {i["node"] for i in info["inputs"]}
        nested = [(rel, "LẤY GIÁ TRỊ" if rel.join != "HÀM" else "HÀM") for c in columns for rel in c.pop("nested", [])]
        for rel, join in [*nested, *((rel, rel.join) for rel in inside)]:
            if rel.node not in have:
                info["inputs"].append(self.entry(rel, join))
                have.add(rel.node)
        returned = {s for steps in self.returns.values() for s in steps}
        for node in dict.fromkeys(node for c in columns for node, _ in c["uses"]):
            if node not in have and node not in returned:
                have.add(node)
                info["inputs"].append(self.entry(Rel(node=node, label=self.name_of(node))))
        return info

    def name_of(self, node: str) -> str:
        table = self.tables_by_id.get(node) or self.strangers.get(node)
        return self.label(table) if table else node.split("#", 1)[-1]

    # ---------- views ----------

    def begin(self, key: str, name: str, kind: str, obj: DbObject, code: Code) -> dict:
        self.reset(key, code, obj.owner)
        self.texts[key], self.reads[key] = obj.text, set()
        self.pipelines[key] = {"id": key, "name": name, "kind": kind, "owner": obj.owner, "database": obj.db, "steps": [], "sql": obj.text,
                               **({"package": obj.name} if obj.kind == "PACKAGE" else {})}
        return self.pipelines[key]

    def read_view(self, obj: DbObject) -> None:
        code = scan(obj.text)
        tokens = code.tokens
        table = self.lookup([obj.owner, obj.name], obj.owner)
        if tokens[0][1] in ("SELECT", "WITH", "("):  # from ALL_VIEWS: only the query
            at, columns = -1, list(table.columns) if table else []
        else:
            at = next((i for i, (t, d) in enumerate(self.levels(tokens)) if d == 0 and t == ("word", "AS")
                       and tokens[i + 1:i + 2] and tokens[i + 1][1] in ("SELECT", "WITH", "(")), None)
            if at is None:
                raise ValueError("no query")
            named = next(i for i, t in enumerate(tokens) if t == ("word", "VIEW")) + 1
            _, named = dotted(tokens, named)
            columns = []
            if tokens[named] == ("op", "("):
                columns = [p[0][1] for p in listed(tokens[named + 1:closing(tokens, named)]) if p[0][1] not in ("CONSTRAINT", "SCOPE")]
        body = [t for t in tokens[at + 1:] if t != ("op", ";")]
        for tail in (["WITH", "READ", "ONLY"], ["WITH", "CHECK", "OPTION"]):
            for i in range(len(body) - 3, max(len(body) - 7, 0), -1):
                if [t[1] for t in body[i:i + 3]] == tail:
                    body = body[:i]
                    break
        pipeline = self.begin(obj.path, obj.name, obj.kind, obj, code)
        rel = self.query(body, {}, "kết quả")
        steps = pipeline["steps"]
        self.close(steps, rel)
        last = next(s for s in steps if s["id"] == rel.node)
        self.name_columns(last, columns or [c["name"] for c in last["columns"]])
        pipeline["result"] = rel.node
        if table is not None and not table.columns:
            table.columns.update((c["name"], Column(c["name"], "", True, "")) for c in last["columns"] if c["name"] != "*")
        self.gaps(pipeline, tokens[max(at, 0):])

    @staticmethod
    def name_columns(step: dict, names: list[str]) -> None:
        """Give the columns of a query the names of the view or table they go into, in order."""
        columns = step["columns"]
        if len(names) != len(columns) or any(c["how"] == "star" for c in columns):
            return
        for column, name in zip(columns, names):
            if column["how"] in ("copy", "rename") and not column["uses"] and not column.get("unsure"):
                column["how"], column["code"] = "calc", list(column["exprs"])
            elif column["how"] in ("copy", "rename"):
                last = column["exprs"][0].split(".")[-1].strip('" ').upper()
                column["how"] = "copy" if last == name.upper() else "rename"
            column["name"] = name

    def gaps(self, pipeline: dict, tokens: Tokens) -> None:
        """Tables that the code names after FROM, JOIN, INTO or UPDATE but that no step shows."""
        shown = {i["node"] for s in pipeline["steps"] for a in s["arms"] for i in a["inputs"]} | {s.get("target") for s in pipeline["steps"]}
        seen = {self.table_of.get(node, node) for node in shown} | set(self.read_ids)
        missed = []
        for i, one in enumerate(tokens[:-1]):
            if one[0] == "word" and one[1] in TABLE_WORDS and tokens[i + 1][0] in ("word", "quoted"):
                parts, end = dotted(tokens, i + 1)
                table = self.lookup(parts, self.owner, self.code.links.get(tokens[end - 1].start, ""))
                if table and table.id not in seen and self.label(table) not in missed:
                    missed.append(self.label(table))
        if missed:
            pipeline["gaps"] = missed

    # ---------- procedures, functions, triggers ----------

    def collect(self, obj: DbObject) -> None:
        """First find everything that can be called, so that calls can be followed whatever the order of the files."""
        code = scan(obj.text)
        if obj.kind == "TRIGGER":
            self.collect_trigger(obj, code)
            return
        declared, units = read_units(obj.kind, code)
        above = [obj.owner, *([obj.name] if obj.kind == "PACKAGE" else [])]

        def keep(unit: Unit, path: list[str], shared: list[list[Tokens]]) -> None:
            name = ".".join([*path[1:], unit.name]) if len(path) > 1 else unit.name
            key = base = ":".join([unit.kind, ".".join(p for p in (obj.db, *path, unit.name) if p)])
            number = 2
            while key in self.members:
                key, number = f"{base} ({number})", number + 1
            member = Member(key, name + (f" ({number - 1})" if key != base else ""), obj, unit, code, shared)
            self.members[key] = member
            self.by_name.setdefault(".".join([*path, unit.name]), member)
            for one in unit.inner:
                keep(one, [*path, unit.name], [*shared, [unit.params], unit.declared])

        for unit in units:
            if obj.kind != "PACKAGE":
                unit.name = obj.name
            keep(unit, above, [declared])

    def collect_trigger(self, obj: DbObject, code: Code) -> None:
        tokens = code.tokens
        start = next(i for i, t in enumerate(tokens) if t == ("word", "TRIGGER"))
        _, start = dotted(tokens, start + 1)
        on = next(i for i in range(start, len(tokens)) if tokens[i] == ("word", "ON"))
        parts, after = dotted(tokens, on + 1)
        table = self.lookup(parts, obj.owner)
        parser = Parser(tokens)
        parser.at = after
        unit = Unit("TRIGGER", obj.name, 0, len(obj.text))
        while parser.more() and not parser.word("DECLARE", "BEGIN", "CALL", "COMPOUND"):
            parser.at = closing(tokens, parser.at) + 1 if parser.op("(") else parser.at + 1
        head = tokens[start:parser.at]
        if parser.word("COMPOUND"):
            while parser.more():
                if parser.word("BEGIN"):
                    parser.block(unit.body, ())
                else:
                    parser.at += 1
        elif parser.word("CALL"):
            unit.body = [Statement(tokens[parser.at + 1:])]
        elif parser.more():
            parser.statement(unit.body, ())
        else:
            raise ValueError("no body")
        text = " ".join(obj.text[head[0].start:head[-1].end].split()) if head else ""
        key = f"TRIGGER:{obj.path}"
        self.members[key] = Member(key, obj.name, obj, unit, code, [], table, text)

    def read_member(self, member: Member) -> None:
        if member.id in self.pipelines:
            return
        unit, obj = member.unit, member.obj
        pipeline = self.begin(member.id, member.name, unit.kind, obj, member.code)
        self.path = [obj.owner, *member.name.split(" (")[0].split(".")]
        if unit.kind != "TRIGGER" and obj.kind != "PACKAGE" and self.path[-1] == obj.name:
            self.path = [obj.owner, obj.name]
        for shared in member.shared:
            self.declare(shared)
        self.declare([unit.params])
        for declared in unit.declared:
            self.careful(pipeline, Statement(declared))
        if member.table:
            for row in (":NEW", ":OLD"):
                self.records[row] = Rel(member.table, node=member.table.id, label=self.label(member.table))
        for statement in unit.body:
            self.context, self.scopes, self.nested, self.ctes = statement.context, [], [], {}
            self.careful(pipeline, statement)
        self.context = ()
        steps = pipeline["steps"]
        self.returns[member.id] = [s["id"] for s in steps if s.get("verb") == "return"]
        for table_id in self.writers:
            left = [n for n in self.before(table_id) if self.verb_of(n) != "truncate"]
            self.done.setdefault(table_id, []).extend((member.id, n) for n in left)
        tokens = [t for t in member.code.tokens if unit.start <= t.start < (unit.end or 1 << 60)]
        inner = [(u.start, u.end) for u in unit.inner]
        self.table_of = {s["id"]: s["target"] for s in steps if "target" in s}
        self.gaps(pipeline, [t for t in tokens if not any(a <= t.start < b for a, b in inner)])
        # Only the lines of this procedure; "offset" gives back the line numbers of the whole package body.
        source = obj.text
        start = source.rfind("\n", 0, unit.start) + 1
        end = source.find("\n", unit.end - 1) if unit.end else -1
        pipeline["sql"] = source[start:end if end >= 0 else len(source)].rstrip()
        skipped = source.count("\n", 0, start)
        body = max((m.start() for m in re.finditer(r"^\s*(?:CREATE\b.*?)?\bPACKAGE\s+BODY\b", source, re.I | re.M) if m.start() <= start), default=0)
        body += len(source[body:]) - len(source[body:].lstrip())
        pipeline["offset"] = skipped - source.count("\n", 0, body)
        if "unread" in pipeline:
            pipeline["unread"] = [n - skipped for n in pipeline["unread"]]
        for step in steps:
            step["line"] -= skipped
            for column in step["columns"]:
                if "lines" in column:
                    column["lines"] = [n - skipped for n in column["lines"]]
            if "head" in step:
                step["head"] = [n - skipped for n in step["head"]]
        writes = [s for s in steps if "target" in s]
        last = [s for s in steps if s["id"] in self.returns[member.id]] or writes or steps
        pipeline["result"] = last[-1]["id"] if last else ""
        if member.when:
            pipeline["when"] = member.when
        if member.table:
            pipeline["on"] = member.table.id
            for step in steps:
                if not any(a["inputs"] for a in step["arms"]):
                    step["arms"][0]["inputs"].append(self.entry(Rel(node=member.table.id, label=self.label(member.table)), "KÍCH HOẠT"))
        if unit.params:
            pipeline["params"] = [self.text(p) for p in listed(unit.params)]

    def declare(self, declared: list[Tokens]) -> None:
        for tokens in declared:
            for part in listed(tokens) if tokens and tokens[0] != ("word", "CURSOR") else [tokens]:
                if part and part[0][0] in ("word", "quoted") and part[0][1] not in QUIET | {"CURSOR"}:
                    self.values.setdefault(part[0][1], [])
                elif part and part[0] == ("word", "CURSOR"):
                    self.cursor(part)

    def cursor(self, tokens: Tokens) -> None:
        at = next((i for i, t in enumerate(tokens) if t == ("word", "IS")), None)
        if at and tokens[at + 1:]:
            self.cursors[tokens[1][1]] = tokens[at + 1:]
            if tokens[2:3] == [("op", "(")]:
                for one in listed(tokens[3:closing(tokens, 2)]):
                    self.values.setdefault(one[0][1], [])

    def collapse(self, tokens: Tokens) -> Tokens:
        """rows(i).id is the column id of the record rows."""
        out, i = [], 0
        while i < len(tokens):
            one = tokens[i]
            if one[0] in ("word", "quoted") and one[1] in self.records and tokens[i + 1:i + 2] == [("op", "(")]:
                end = closing(tokens, i + 1)
                if tokens[end + 1:end + 2] == [("op", ".")]:
                    made = Token(one)
                    made.start, made.end = one.start, tokens[end].end
                    out.append(made)
                    i = end + 1
                    continue
            out.append(one)
            i += 1
        return out

    def careful(self, pipeline: dict, statement: Statement) -> None:
        """One statement that cannot be read is reported by its line; the ones around it are still read."""
        if not statement.tokens:
            return
        count, model, reading = len(pipeline["steps"]), self.model, set(self.reading)
        try:
            self.run(statement)
        except Exception:  # noqa: BLE001
            lost = {s["id"] for s in pipeline["steps"][count:]}
            del pipeline["steps"][count:]
            self.model, self.calc, self.reading = model, None, reading
            self.order = [one for one in self.order if one[0] not in lost]
            for told in (self.writers, self.values):
                for name, made in told.items():
                    told[name] = [one for one in made if one[0] not in lost]
            pipeline.setdefault("unread", []).append(self.texts[model].count("\n", 0, statement.tokens[0].start) + 1)

    def run(self, statement: Statement) -> None:
        tokens = self.collapse(statement.tokens)
        if statement.loop:
            self.loop(statement)
            return
        first = tokens[0][1] if tokens[0][0] in ("word", "quoted") else ""
        before = [d for d, (t, depth) in enumerate(self.levels(tokens)) if depth == 0 and t == ("op", ":=")]
        act = {"INSERT": self.insert, "UPDATE": self.update, "DELETE": self.delete, "MERGE": self.merge, "SELECT": self.into, "WITH": self.into,
               "EXECUTE": self.dynamic, "OPEN": self.open, "FETCH": self.fetch, "RETURN": self.give, "PIPE": self.give, "CURSOR": self.cursor,
               "TRUNCATE": self.truncate}
        if tokens[0] == ("op", "("):
            tokens, first = unwrap(tokens), "SELECT"
        if before and first not in act:
            self.assign(tokens, before[0])
        elif first in act and tokens[1:2] != [("op", ".")]:
            act[first](tokens)
        elif first in ("DROP", "CREATE", "GRANT", "ANALYZE") or first in QUIET:
            return
        elif tokens[0][0] in ("word", "quoted"):
            parts, end = dotted(tokens, 0)
            if end == len(tokens) or tokens[end] == ("op", "("):
                self.call(tokens, parts, end)
            else:
                self.assign(tokens, len(tokens))  # a declaration without a value

    def loop(self, statement: Statement) -> None:
        tokens, name = statement.tokens, statement.loop
        if tokens and tokens[0] == ("op", "(") or tokens[0] == ("word", "SELECT"):
            inside = unwrap(tokens)
            rel = self.query(inside, {}, name.lower())
            self.finish(self.last(), "loop", tokens)
            self.records[name] = rel
            return
        parts = plain(tokens[:1]) or []
        if parts and parts[-1] in self.cursors:
            self.records[name] = self.use_cursor(parts[-1])
        else:
            self.values[name] = []

    def use_cursor(self, name: str) -> Rel:
        if name not in self.opened:
            rel = self.query(self.cursors[name], {}, name.lower())
            self.finish(self.last(), "cursor", self.cursors[name])
            self.opened[name] = rel
        return self.opened[name]

    def target(self, tokens: Tokens, i: int) -> tuple[Table, str, int]:
        """The table a statement writes, its alias, and where the text goes on."""
        if i < len(tokens) and tokens[i] == ("op", "("):
            end = closing(tokens, i)
            at = next((k for k in range(i, end) if tokens[k] == ("word", "FROM")), i)
            parts, _ = dotted(tokens, at + 1)
            table, i = self.table(parts), end + 1
        else:
            parts, i = dotted(tokens, i)
            table = self.table(parts, self.code.links.get(tokens[i - 1].start, ""))
            while tokens[i:i + 1] and tokens[i][1] in ("PARTITION", "SUBPARTITION") and tokens[i + 1:i + 2] == [("op", "(")]:
                i = closing(tokens, i + 1) + 1
        alias = parts[-1]
        i += tokens[i:i + 1] == [("word", "AS")]
        if i < len(tokens) and tokens[i][0] in ("word", "quoted") and tokens[i][1] not in ("SET", "VALUES", "SELECT", "WITH", "WHERE", "USING", "ON"):
            alias, i = tokens[i][1], i + 1
        return table, alias, i

    def into_columns(self, table: Table, tokens: Tokens, i: int) -> tuple[list[str], int]:
        if tokens[i:i + 1] == [("op", "(")] and tokens[i + 1:i + 2] and tokens[i + 1][1] not in ("SELECT", "WITH", "("):
            end = closing(tokens, i)
            return [p[-1][1] for p in listed(tokens[i + 1:end])], end + 1
        return list(table.columns) if table.kind != SOURCE else [], i

    def row(self, tokens: Tokens, columns: list[str]) -> list[dict]:
        """VALUES (a, b) or VALUES record."""
        if tokens[:1] != [("op", "(")]:
            named = plain(tokens)
            rel = self.records.get(named[-1]) if named else None
            if rel:
                return [{"name": c, "how": "copy", "exprs": [c], "uses": [[rel.node, c]]} for c in columns if self.column_of(rel, c)] or [
                    {"name": "*", "how": "star", "exprs": [self.text(tokens)], "uses": [[rel.node, "*"]]}]
            return [{"name": "*", "how": "star", "exprs": [self.text(tokens)], "uses": []}]
        values = listed(tokens[1:closing(tokens, 0)])
        names = columns if len(columns) == len(values) else [f"COT_{i + 1}" for i in range(len(values))]
        return [self.expression(name, value, {}) for name, value in zip(names, values)]

    def insert(self, tokens: Tokens) -> None:
        if tokens[1:2] and tokens[1][1] in ("ALL", "FIRST"):
            self.insert_many(tokens)
            return
        table, _, i = self.target(tokens, 2)
        columns, i = self.into_columns(table, tokens, i)
        name = f"INSERT {self.label(table)}"
        body = cut(tokens[i:], "RETURNING", "LOG")[0][1]
        if body[:1] == [("word", "VALUES")]:
            found = self.row(body[1:], columns)
            self.finish(self.add(name, tokens, [self.arm(found)], found), "insert", tokens, table)
        elif body:
            self.query(body, {}, name)
            step = self.last()
            self.name_columns(step, columns or [c["name"] for c in step["columns"]])
            if body[0] != ("word", "WITH"):
                self.span(step, tokens)
            self.finish(step, "insert", tokens, table)

    def insert_many(self, tokens: Tokens) -> None:
        """INSERT ALL WHEN ... THEN INTO a VALUES (...) INTO b VALUES (...) SELECT ..."""
        parts = cut(tokens[2:], "WHEN", "THEN", "ELSE", "INTO", "SELECT", "WITH")
        at = next(i for i, (word, _) in enumerate(parts) if word in ("SELECT", "WITH"))
        start = next(i for i, t in enumerate(tokens) if t is parts[at][1][0]) - 1
        rel = self.query(tokens[start:], {}, "dữ liệu chung")
        self.finish(self.last(), "select", [])
        names, when, word_before = {"": rel}, [], ""
        for word, part in parts[:at]:
            if word in ("WHEN", "ELSE"):
                when, word_before = part, word
            elif word == "INTO":
                table, _, i = self.target(part, 0)
                columns, i = self.into_columns(table, part, i)
                self.scopes = [names]
                found = self.row(part[i + 1:], columns) if part[i:i + 1] == [("word", "VALUES")] else [
                    {"name": n, "how": "copy", "exprs": [c], "uses": [[rel.node, c]]} for n, c in zip(columns, rel.items)]
                info = self.arm(found, [self.entry(rel)], conditions(when), names)
                if word_before == "ELSE":
                    info["where"] = ["không khớp điều kiện nào ở trên"]
                self.scopes = []
                self.finish(self.add(f"INSERT {self.label(table)}", part, [info], found), "insert", part, table)

    def setters(self, tokens: Tokens, names: dict[str, Rel]) -> list[dict]:
        """a = 1, (b, c) = (SELECT ...)"""
        found = []
        for part in listed(tokens):
            sides = split(part, lambda i, part=part: part[i] == ("op", "="))
            if len(sides) < 2 or not sides[0]:
                continue
            value = part[len(sides[0]) + 1:]
            if sides[0][0] == ("op", "("):
                kept, self.nested = self.nested, []
                self.columns(value, names)
                nested, self.nested = self.nested, kept
                inner = nested[0] if nested else None
                for n, (column, source) in enumerate(zip(listed(unwrap(sides[0])), inner.items if inner else [])):
                    found.append({"name": column[-1][1], "how": "calc", "exprs": [f"{source.lower()} của truy vấn con"], "code": [self.original(value)],
                                  "uses": [[inner.node, source]], "nested": [] if n else [inner]})
            else:
                found.append(self.expression(sides[0][-1][1], value, names))
        return found

    def update(self, tokens: Tokens) -> None:
        table, alias, i = self.target(tokens, 1)
        base = self.rel(table)
        names = {alias: base}
        if tokens[1] == ("op", "("):  # UPDATE (SELECT ... FROM a JOIN b ...) SET ...
            self.update_joined(tokens, table, alias, i)
            return
        parts = dict(cut(cut(tokens[i:], "RETURNING", "LOG")[0][1], "SET", "WHERE"))
        self.scopes = [names]
        found = self.setters(parts.get("SET", []), names)
        info = self.arm(found, [self.entry(base, alias=alias)], conditions(parts.get("WHERE", [])), names)
        self.scopes = []
        for column in found:
            if [base.node, column["name"]] not in column["uses"]:
                column["uses"].append([base.node, column["name"]])
        found.append(self.rest(base))
        self.finish(self.add(f"UPDATE {self.label(table)}", tokens, [info], found), "update", tokens, table)

    def update_joined(self, tokens: Tokens, table: Table, alias: str, i: int) -> None:
        rel, base = self.query(unwrap(tokens[1:closing(tokens, 1) + 1]), {}, "dòng cần sửa"), self.rel(table)
        self.finish(self.last(), "select", [])
        parts, names = dict(cut(cut(tokens[i:], "RETURNING", "LOG")[0][1], "SET", "WHERE")), {alias: rel}
        self.scopes = [names]
        found = self.setters(parts.get("SET", []), names)
        inputs = [self.entry(rel, alias=alias), self.entry(base, "CÙNG FROM")]
        info = self.arm(found, inputs, conditions(parts.get("WHERE", [])), names)
        self.scopes = []
        found.append(self.rest(base))
        self.finish(self.add(f"UPDATE {self.label(table)}", tokens, [info], found), "update", tokens, table)

    @staticmethod
    def rest(base: Rel) -> dict:
        return {"name": "*", "how": "star", "exprs": ["các cột khác giữ nguyên"], "uses": [[base.node, "*"]]}

    def delete(self, tokens: Tokens) -> None:
        table, alias, i = self.target(tokens, 1 + (tokens[1:2] == [("word", "FROM")]))
        base = self.rel(table)
        names = {alias: base}
        where = dict(cut(cut(tokens[i:], "RETURNING", "LOG")[0][1], "WHERE")).get("WHERE", [])
        self.scopes = [names]
        info = self.arm([], [self.entry(base, alias=alias)] if where else [], conditions(where), names)
        self.scopes = []
        step = self.add(f"DELETE {self.label(table)}", tokens, [info], [self.rest(base)] if where else [])
        self.finish(step, "delete" if where else "truncate", tokens, table, empties=not where)

    def truncate(self, tokens: Tokens) -> None:
        if tokens[1:2] == [("word", "TABLE")]:
            table, _, _ = self.target(tokens, 2)
            info = self.arm([])
            self.finish(self.add(f"TRUNCATE {self.label(table)}", tokens, [info], []), "truncate", tokens, table, empties=True)

    def merge(self, tokens: Tokens) -> None:
        table, alias, i = self.target(tokens, 2)
        parts = cut(tokens[i:], "USING", "ON", "WHEN")
        base, names = self.rel(table), {}
        source = next(p for w, p in parts if w == "USING")
        keys = unwrap(next(p for w, p in parts if w == "ON"))
        self.scopes = []
        inputs = self.sources(source, {}, names)
        rows = names[inputs[0][1]]
        names = {**names, alias: base}
        self.scopes = [names]
        columns: dict[str, dict] = {}
        info = {}
        extra: list[dict] = []
        told = {"matched": None, "new": None, "gone": None}
        for word, part in parts:
            if word != "WHEN":
                continue
            body = dict((w, p) for w, p in reversed(cut(part, "THEN", "UPDATE", "INSERT", "DELETE")))
            if "UPDATE" in body:
                inside = dict(cut(body["UPDATE"], "SET", "WHERE"))
                found, when = self.setters(inside.get("SET", []), names), "Khi đã có dòng khớp"
                told["matched"] = self.text(inside["WHERE"]) if inside.get("WHERE") else ""
                for column in found:
                    column["uses"].append([base.node, column["name"]])
            elif "INSERT" in body:
                names_in, at = self.into_columns(table, body["INSERT"], 0)
                inside = dict(cut(body["INSERT"][at:], "VALUES", "WHERE"))
                found, when = self.row(inside.get("VALUES", []), names_in), "Khi chưa có dòng khớp"
                told["new"] = self.text(inside["WHERE"]) if inside.get("WHERE") else ""
            else:
                found, when = [], ""
            if "DELETE" in body:
                told["gone"] = self.text([t for t in body["DELETE"] if t != ("word", "WHERE")])
            if inside_where := (inside.get("WHERE") if "UPDATE" in body or "INSERT" in body else None):
                self.columns(inside_where, names)
            for column in found:
                extra.append(column)
                same = columns.get(column["name"])
                if same is None:
                    columns[column["name"]] = {**column, "when": [when]}
                    continue
                same["how"] = same["how"] if same["how"] == column["how"] else "calc"
                same["code"] = same.get("code", same["exprs"]) + column.get("code", column["exprs"])
                same["lines"] = same.get("lines", []) + column.get("lines", [])
                if column.get("unsure"):
                    same["unsure"] = same.get("unsure", []) + column["unsure"]
                same["exprs"] = same["exprs"] + column["exprs"]
                same["uses"] = same["uses"] + [u for u in column["uses"] if u not in same["uses"]]
                same["when"] = [*same["when"], when]
        found = list(columns.values())
        for column in found:
            column.pop("nested", None)
        found.append(self.rest(base))
        on = conditions(keys)
        first = [self.entry(rows, alias=inputs[0][1])] if rows.table is not NOTHING else []
        first.append(self.entry(base, "MERGE", [self.text(p) for p in on], alias))
        for one in inputs[1:]:
            first.append(self.entry(names[one[1]], one[0] if one[0] != "," else "CÙNG FROM", alias=one[1]))
        info = self.arm([{"uses": [], "nested": c.get("nested", [])} for c in extra], first, [], names)
        pins = {c for a, c, _ in self.pins(on, names) if a == inputs[0][1]}
        step = self.add(f"MERGE {self.label(table)}", tokens, [info], found)
        sets = self.keysets(rows)
        left = min(([c for c in key if c not in pins] for key in sets), key=len, default=[])
        step["merge"] = {k: v for k, v in told.items() if v is not None}
        if left and len(inputs) == 1:
            step["merge"]["twice"] = left
        self.scopes = []
        self.finish(step, "merge", tokens, table)

    def into(self, tokens: Tokens) -> None:
        """SELECT ... INTO variables FROM ..."""
        at = next((i for i, (t, d) in enumerate(self.levels(tokens)) if d == 0 and t == ("word", "INTO")), None)
        if at is None:
            return
        end = next((i for i, (t, d) in enumerate(self.levels(tokens)) if i > at and d == 0 and t == ("word", "FROM")), len(tokens))
        bulk = tokens[at - 1] == ("word", "COLLECT")
        targets = [self.variable(t) for t in listed(tokens[at + 1:end])]
        rest = tokens[:at - 2 if bulk else at] + tokens[end:]
        rel = self.query(rest, {}, "SELECT INTO " + ", ".join(targets).lower())
        step = self.last()
        new = [t for t in targets if t.startswith(":NEW.")]
        self.finish(step, "read", tokens)
        if new and ":NEW" in self.records and len(targets) == len(step["columns"]):
            table = self.records[":NEW"].table
            self.name_columns(step, [t.split(".")[-1] for t in targets])
            self.finish(step, "fill", tokens, table)
            return
        self.fill(targets, rel, step, bulk)

    def fill(self, targets: list[str], rel: Rel, step: dict | None, bulk: bool) -> None:
        """Variables receive the columns of a query, in order; one record receives the whole row."""
        columns = list(rel.items)
        if len(targets) == len(columns) and not rel.star and (len(targets) > 1 or not (bulk or targets[0] in self.rows)):
            for target, column in zip(targets, columns):
                self.define(target, [(rel.node, target if step else column)])
                if bulk:
                    self.records[target] = Rel(None, {target if step else column: Item()}, rel.node, target)
            if step:
                self.name_columns(step, targets)
                rel.items = {c["name"]: Item() for c in step["columns"]}
            return
        for target in targets:
            self.records[target] = rel

    @staticmethod
    def variable(tokens: Tokens) -> str:
        """The name of v, r.x or a(i).x."""
        depth, out = 0, []
        for one in tokens:
            depth -= one == ("op", ")")
            if depth == 0 and one[0] in ("word", "quoted"):
                out.append(one[1])
            depth += one == ("op", "(")
        return ".".join(out[-2:])

    def open(self, tokens: Tokens) -> None:
        name = tokens[1][1]
        body = cut(tokens[2:], "FOR")
        if len(body) > 1 and body[1][1]:
            query = cut(body[1][1], "USING")[0][1]
            if query[0][1] in ("SELECT", "WITH"):
                rel = self.query(query, {}, name.lower())
                self.finish(self.last(), "open", tokens)
                self.opened[name] = rel
            else:
                self.dynamic([tokens[0], tokens[0], *query], name)
        elif name in self.cursors:
            self.use_cursor(name)

    def fetch(self, tokens: Tokens) -> None:
        name = tokens[1][1]
        parts = cut(tokens, "INTO", "LIMIT")
        rel = self.opened.get(name) or (self.use_cursor(name) if name in self.cursors else None)
        targets = [self.variable(t) for t in listed(next((p for w, p in parts if w == "INTO"), []))]
        if rel and targets:
            self.fill(targets, rel, None, ("word", "BULK") in tokens)

    def give(self, tokens: Tokens) -> None:
        body = unwrap(tokens[2:] if tokens[0][1] == "PIPE" else tokens[1:])
        if not body:
            return
        found = self.expression("RETURN", body, {})
        if found["uses"] or found["nested"] or len(body) > 1:
            self.finish(self.add("RETURN", tokens, [self.arm([found])], [found]), "return", tokens)

    def assign(self, tokens: Tokens, at: int) -> None:
        value = tokens[at + 1:]
        name = self.variable(tokens[:at]) if at < len(tokens) else tokens[0][1]
        if at < len(tokens) and tokens[1:2] and tokens[1][0] != "op":
            name = tokens[0][1]  # v_total NUMBER := 0
        if not value:
            if any(t[0] == "mark" and t[1].endswith("%ROWTYPE") for t in tokens):
                self.rows = self.rows | {name}
            self.values.setdefault(name, [])
            return
        found = self.expression(name.split(".")[-1], value, {})
        if name.startswith(":NEW.") and ":NEW" in self.records:
            table = self.records[":NEW"].table
            self.finish(self.add(f"SỬA {found['name'].lower()}", tokens, [self.arm([found])], [found]), "fill", tokens, table)
            return
        text = next((t for t in value if t[0] == "string"), None)
        if text:
            grows = plain(value[:1]) == [name]
            self.strings[name] = [*(self.strings.get(name, []) if grows else []), *value]
        branch = self.context[-1] if self.context and self.context[-1][0] in ("if", "else") else None
        when = ""
        if branch:
            kept, self.touched, nested = self.touched, set(), self.nested
            self.columns(branch[3], {})
            self.nested = nested
            found["uses"] += [[a, b] for a, b in sorted(self.touched) if [a, b] not in found["uses"]]
            self.touched, when = kept, "Khi " + self.text(branch[3]) if branch[0] == "if" else "Còn lại"
        if not found["uses"] and not found["nested"]:
            step = self.calc[0] if self.calc else None
            if not (branch and step and self.together(self.calc[1]) and any(c["name"] == name for c in step["columns"])):
                self.define(name, [])
                return
        elif not branch and found["how"] in ("copy", "rename"):
            self.define(name, [tuple(u) for u in found["uses"]])
            return
        found["name"] = name
        if branch:
            found["when"], found["how"] = [when], "calc"
            found.setdefault("code", [self.original(value)])
        step, context = self.calc or (None, None)
        same = next((c for c in step["columns"] if c["name"] == name), None) if step else None
        if step is not None and step is self.last() and self.together(context) and (not same or "when" in same and "when" in found):
            nested = found.pop("nested")
            if same:
                for key in ("exprs", "code", "when"):
                    same[key] = same[key] + found[key]
                same["uses"] += [u for u in found["uses"] if u not in same["uses"]]
            else:
                step["columns"].append(found)
            more = self.arm([{**found, "nested": nested}])["inputs"]
            have = {i["node"] for i in step["arms"][0]["inputs"]} | {step["id"]}
            step["arms"][0]["inputs"] += [i for i in more if i["node"] not in have]
            source, start = self.texts[self.model], step["from"]
            step["sql"] = source[source.rfind("\n", 0, start) + 1:tokens[-1].end]
        else:
            step = self.add("TÍNH BIẾN", tokens, [self.arm([found])], [found])
            self.finish(step, "calc", tokens)
            step["from"] = tokens[0].start
            if branch:
                step["within"] = self.told(self.context[:-1])
            self.calc = (step, self.context)
        self.define(name, [(step["id"], name)])

    def together(self, context: tuple) -> bool:
        """The same place, or another branch of the same IF."""
        same = around(context, self.context) and len(context) == len(self.context)
        return same or len(context) == len(self.context) and context[:-1] == self.context[:-1] and context[-1][1] == self.context[-1][1]

    def call(self, tokens: Tokens, parts: list[str], end: int) -> None:
        member = self.member(parts)
        if not member and SYSTEM.match(parts[0]) or len(parts) > 1 and parts[-1] in ("EXTEND", "DELETE", "TRIM"):
            return
        given = listed(tokens[end + 1:closing(tokens, end)]) if end < len(tokens) else []
        wanted = [p[0][1] for p in listed(member.unit.params)] if member else []
        found = []
        for i, value in enumerate(given):
            arrow = split(value, lambda k, value=value: value[k] == ("op", "=>"))
            name = arrow[0][0][1] if len(arrow) > 1 else wanted[i] if i < len(wanted) else f"giá trị {i + 1}"
            found.append(self.expression(name, arrow[-1], {}))
        name = member.name if member else ".".join(parts)
        step = self.finish(self.add(f"GỌI {name.lower()}", tokens, [self.arm(found)], found), "call", tokens)
        step["to"] = name.lower()
        if member:
            step["calls"] = member.id

    def dynamic(self, tokens: Tokens, opens: str = "") -> None:
        """EXECUTE IMMEDIATE: read when the text is complete in the code, otherwise say that it is not."""
        body = cut(tokens[2:], "INTO", "USING", "RETURNING", "BULK")
        words = body[0][1]
        named = plain(words)
        known = self.strings.get(named[-1]) if named else words
        pieces = [t for t in known or [] if t[0] == "string"]
        source = self.texts[self.model]
        if len(pieces) == 1 and len(known) == 1:
            text = pieces[0]
            raw = source[text.start:text.end]
            skip = 3 if raw[:1] in "qQ" else 1 if raw[:1] == "'" else 4
            inside = raw[skip:-2 if raw[:1] in "qQ" else -1]
            if "''" not in inside:
                code = scan(" " * (text.start + skip) + inside)
                self.code.links.update(code.links)
                self.code.outer |= code.outer
                inner = [t for t in code.tokens if t != ("op", ";")]
                if opens and inner and inner[0][1] in ("SELECT", "WITH"):
                    self.opened[opens] = self.query(inner, {}, opens.lower())
                    self.finish(self.last(), "open", tokens)
                    return
                targets = next((p for w, p in body if w == "INTO"), None)
                if inner and inner[0][1] in ("SELECT", "WITH") and targets:
                    at = next((i for i, (t, d) in enumerate(self.levels(inner)) if d == 0 and t == ("word", "FROM")), len(inner))
                    inner = [*inner[:at], token_like(inner[0], "INTO"), *targets, *inner[at:]]
                if inner and inner[0][1] in ("INSERT", "UPDATE", "DELETE", "MERGE", "TRUNCATE") or targets and inner:
                    self.run(Statement(inner, self.context))
                    return
        texts = " ".join(source[t.start:t.end].strip("'") for t in pieces)
        guess = scan(texts).tokens
        seen = []
        for i, one in enumerate(guess[:-1]):
            if one[0] == "word" and one[1] in TABLE_WORDS and guess[i + 1][0] in ("word", "quoted"):
                table = self.lookup(dotted(guess, i + 1)[0], self.owner)
                if table and table.id not in seen:
                    seen.append(table.id)
        if texts and guess and guess[0][1] in ("ALTER", "DROP", "CREATE", "GRANT", "ANALYZE", "BEGIN", "COMMENT") and not seen:
            return
        self.read_ids = self.read_ids | set(seen)
        step = self.finish(self.add("LỆNH GHÉP LÚC CHẠY", tokens, [self.arm([])], []), "dynamic", tokens)
        step["mentions"] = seen
        if named and pieces:
            step["built"] = self.original(known)
            line = [self.texts[self.model].count("\n", 0, t) + 1 for t in (known[0].start, known[-1].end)]
            step["head"] = line


def token_like(near: Token, word: str) -> Token:
    made = Token(("word", word))
    made.start, made.end = near.start, near.end
    return made


def read_oracle(schema, db: str, find, tables: dict[str, Table]) -> Oracle | None:
    """Add the steps of every view and stored program of one database to its schema."""
    objects = [o for o in schema.objects.values() if o.kind in VIEWS | CODE]
    if not objects:
        return None
    reader = Oracle(db, find, objects, tables)
    for pipeline in reader.pipelines.values():
        for step in pipeline["steps"]:
            step.pop("from", None)
    schema.pipelines += list(reader.pipelines.values())
    return reader


def filled_tables(readers: list[Oracle], tables: dict[str, Table]) -> list[dict]:
    """A page for each table that code fills: its rows are what the last step of each procedure left there."""
    steps = {s["id"]: s for r in readers for p in r.pipelines.values() for s in p["steps"]}
    names = {key: m.name for r in readers for key, m in r.members.items()}
    views = {key for r in readers for key in r.pipelines}
    filled: dict[str, list[tuple[str, str]]] = {}
    for reader in readers:
        for table_id, last in reader.done.items():
            filled.setdefault(table_id, []).extend(x for x in last if x not in filled.get(table_id, []))
    found = []
    for table_id, last in sorted(filled.items()):
        table = tables.get(table_id)
        if table is None or table_id in views or not last:
            continue
        columns = []
        for name in table.columns:
            made = [step for _, step in last if any(c["name"] in (name, "*") for c in steps[step]["columns"])
                    and not (steps[step]["verb"] == "delete" and steps[step]["arms"][0]["inputs"][0]["node"] == table_id)]
            columns.append({"name": name, "how": "copy", "exprs": [name.lower()], "uses": [[step, name] for step in made]})
        arms = [{"inputs": [{"node": step, "name": names[who], "alias": "", "join": "FROM", "on": [], "extra": []}], "where": [], "groupBy": [],
                 "distinct": False, "other": [], "operator": "UNION ALL" if i else ""} for i, (who, step) in enumerate(last)]
        step = {"id": f"{table_id}#bảng", "name": table.name.lower(), "line": 1, "sql": "", "arms": arms, "columns": columns, "keys": None,
                "branch": False}
        found.append({"id": table_id, "name": table.name, "kind": "TABLE", "owner": table.owner, "database": table.db, "steps": [step], "sql": "",
                      "result": step["id"]})
    return found
