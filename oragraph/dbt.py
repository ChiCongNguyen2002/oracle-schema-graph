"""Read dbt models: the steps (CTEs) each model is built from, its columns, and its joins. Best effort, nothing is executed."""
from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field

from .models import FLOW, SQL, Column, DbObject, Table
from .sqljoins import NOT_ALIAS, TOKEN

TWIN = "\0"  # after an alias that stands for more than one table
MODEL, SOURCE, OWNER = "DBT MODEL", "DBT SOURCE", "DBT"
SKIP_FOLDERS = {"target", "dbt_packages", "macros"}
PROJECT_FOLDERS = SKIP_FOLDERS | {"models"}
DBT = re.compile(r"\{\{-?\s*(?:ref|source|config)\s*\(")
TAG = re.compile(r"\{#.*?#\}|\{%-?\s*(\w+)(.*?)-?%\}|\{\{-?(.*?)-?\}\}", re.S)
CALL = re.compile(r"\s*(ref|source)\s*\((.*?)\)", re.S)
TEXT = re.compile(r"'([^']*)'|\"([^\"]*)\"")
SET_WORDS = {"UNION", "INTERSECT", "EXCEPT", "MINUS"}
AFTER_FROM = {"WHERE", "GROUP", "HAVING", "ORDER", "QUALIFY", "LIMIT", "WINDOW", "SORT", "CLUSTER", "DISTRIBUTE"}
JOIN_WORDS = {"JOIN", "LEFT", "RIGHT", "INNER", "FULL", "CROSS", "NATURAL", "SEMI", "ANTI"}
KEYWORDS = NOT_ALIAS | AFTER_FROM | JOIN_WORDS | {
    "AS", "AND", "OR", "NOT", "NULL",
    "IS", "IN", "LIKE", "RLIKE", "ILIKE", "BETWEEN", "EXISTS", "CASE", "ELSE", "END", "DISTINCT",
    "ALL", "BY", "ASC", "DESC",
    "NULLS", "FIRST", "LAST", "OVER", "ROWS", "RANGE", "UNBOUNDED", "PRECEDING", "FOLLOWING", "CURRENT",
    "ROW", "DATE", "TIMESTAMP", "INTERVAL", "TRUE", "FALSE", "CURRENT_DATE", "CURRENT_TIMESTAMP", "FILTER", "WITHIN", "ESCAPE",
}
Tokens = list  # of (kind, text)
Origin = tuple  # (table name, column)
ROWS = "#rows"  # stands for "how many rows", as in COUNT(*)


class Token(tuple):
    """(kind, text) that also knows where it stands in the file."""
    start = end = 0


class Made(Token):
    """A word that was added while reading."""


@dataclass
class Item:
    """One column: origin when it is copied unchanged from a table."""
    origin: Origin | None = None
    uses: set = field(default_factory=set)


@dataclass
class Rel:
    """Something in a FROM list: a real table, or the columns of a CTE or subquery."""
    table: Table | None = None
    items: dict[str, Item] = field(default_factory=dict)
    node: str = ""
    label: str = ""
    keys: list[str] | None = None  # one row for each value of these columns, when known
    star: Rel | None = None  # SELECT * from a table whose columns are not known
    join: str = "TRONG ĐIỀU KIỆN"  # how a query nested in an expression is used
    notes: list = field(default_factory=list)  # [title, text]: what else its FROM entry says


def is_dbt(text: str) -> bool:
    return bool(DBT.search(text))


def mask(text: str) -> tuple[str, dict[int, tuple[str, int]]]:
    """Blank out Jinja without moving anything, and tell what to show for each {{ }} left as a value.

    Of an if/else only the first branch stays, because both together are not valid SQL.
    """
    out, at, keep, shown = [], 0, [True], {}

    def blank(part: str) -> str:
        return re.sub(r"[^\n]", " ", part)

    for match in TAG.finditer(text):
        out.append(text[at:match.start()] if all(keep) else blank(text[at:match.start()]))
        at = match.end()
        tag, value, new = match.group(1), match.group(3), ""
        if tag == "if":
            keep.append(True)
        elif tag in ("else", "elif") and len(keep) > 1:
            keep[-1] = False
        elif tag == "endif" and len(keep) > 1:
            keep.pop()
        elif value is not None and all(keep):
            call = CALL.match(value)
            names = [a or b for a, b in TEXT.findall(call[2])] if call else []
            if names:
                new, shown[match.start()] = '"' + names[-1].upper() + '"', (names[-1], at)
            elif not re.match(r"\s*config\s*\(", value):
                variable = re.match(r"\s*var\s*\(\s*['\"]([^'\"]+)", value)
                word = variable[1] if variable else " ".join(value.split())
                new, shown[match.start()] = "0", ("{" + word + "}", at)
        out.append(new + blank(match.group()[len(new):]))
    out.append(text[at:] if all(keep) else blank(text[at:]))
    return "".join(out), shown


def scan(code: str) -> Tokens:
    tokens = []
    for match in TOKEN.finditer(code):
        kind, text = "string" if match.group("string") is not None else match.lastgroup, match.group()
        if kind == "skip":
            continue
        token = Token((kind, text.upper() if kind == "word" else text[1:-1] if kind == "quoted" else text))
        token.start, token.end = match.span()
        tokens.append(token)
    return tokens


def split(tokens: Tokens, stop) -> list[Tokens]:
    """Split on tokens for which stop(i) is true, outside parentheses."""
    parts, depth = [[]], 0
    for i, token in enumerate(tokens):
        if token == ("op", ")"):
            depth -= 1
        if depth == 0 and stop(i):
            parts.append([])
        else:
            parts[-1].append(token)
        if token == ("op", "("):
            depth += 1
    return parts


def closing(tokens: Tokens, i: int) -> int:
    depth = 0
    for j in range(i, len(tokens)):
        depth += (tokens[j] == ("op", "(")) - (tokens[j] == ("op", ")"))
        if depth == 0:
            return j
    return len(tokens)


def dotted(tokens: Tokens, i: int) -> tuple[list[str], int]:
    parts = [tokens[i][1]]
    i += 1
    while i + 1 < len(tokens) and tokens[i] == ("op", ".") and tokens[i + 1][0] in ("word", "quoted"):
        parts.append(tokens[i + 1][1])
        i += 2
    return parts, i


def whole(parts: list[str], known) -> list[str]:
    """In c.address.city the column is ADDRESS of c, CITY is only a part of its value."""
    return parts[:2] if len(parts) > 2 and parts[-2] not in known and parts[0] in known else parts


def is_name(tokens: Tokens, i: int) -> bool:
    """A column or alias. A keyword right before a dot is an alias, as in log.id."""
    kind, text = tokens[i]
    if kind == "word" and text in ("DATE", "TIMESTAMP"):  # Hadoop tables do have a column called date; DATE '2026-01-01' and CAST(x AS DATE) are not one
        before, after = tokens[i - 1] if i else ("op", ","), tokens[i + 1] if i + 1 < len(tokens) else ("op", ",")
        return after[0] == "op" and after[1] != "(" and (before[0] == "op" and before[1] != "::" or before[0] == "word" and before[1] in KEYWORDS and before[1] != "AS") \
            or after[0] == "word" and after[1] in KEYWORDS and (before[0] == "op" and before[1] != "::" or before[1] in ("AND", "OR", "NOT", "WHERE", "WHEN", "THEN", "ELSE", "BY", "SELECT", "DISTINCT", "ON", "BETWEEN"))
    return kind == "quoted" or kind == "word" and (text not in KEYWORDS or tokens[i + 1:i + 2] == [("op", ".")])


def conditions(tokens: Tokens) -> list[Tokens]:
    """Split on AND. The AND of BETWEEN and of CASE stays inside; with a top-level OR nothing is split."""
    parts, depth, cases, between = [[]], 0, 0, 0
    for token in tokens:
        depth += (token == ("op", "(")) - (token == ("op", ")"))
        cases += (token == ("word", "CASE")) - (token == ("word", "END"))
        if depth == 0 and cases == 0:
            if token == ("word", "OR"):
                return [tokens]
            if token == ("word", "BETWEEN"):
                between += 1
            elif token == ("word", "AND"):
                if between:
                    between -= 1
                else:
                    parts.append([])
                    continue
        parts[-1].append(token)
    return [p for p in parts if p]


def plain(tokens: Tokens) -> list[str] | None:
    """The name when the expression is only a column, or CAST(column AS type)."""
    if len(tokens) > 3 and tokens[0] == ("word", "CAST") and closing(tokens, 1) == len(tokens) - 1:
        tokens = split(tokens[2:-1], lambda i: tokens[2:-1][i] == ("word", "AS"))[0]
    if tokens and is_name(tokens, 0):
        parts, end = dotted(tokens, 0)
        return parts if end == len(tokens) else None
    return None


class Project:
    after_from = AFTER_FROM

    def __init__(self, texts: dict[str, str], prefix: str = ""):
        self.texts = {name.upper(): text for name, text in texts.items()}
        self.names = {name.upper(): name for name in texts}
        self.prefix = f"{prefix}.{OWNER}." if prefix else f"{OWNER}."
        self.tables: dict[str, Table] = {}
        self.results: dict[str, Rel] = {}
        self.reads: dict[str, set[str]] = {}
        self.joins: list[tuple[str, str, str, tuple, bool]] = []
        self.pipelines: dict[str, dict] = {}
        self.missing: set[tuple[str, str, str]] = set()
        self.unknown: set[tuple[str, str]] = set()
        self.model, self.shown, self.ctes = "", {}, {}
        self.touched: set[tuple[str, str]] = set()
        self.doubts: list[tuple[str, list[str]]] = []  # a column, and the tables it may belong to
        self.within: dict[str, list[Rel]] = {}
        self.nested: list[Rel] = []
        self.reading: set[str] = set()
        self.scopes: list[dict[str, Rel]] = []
        for name in self.texts:
            self.read(name)

    def read(self, name: str) -> None:
        if name in self.tables:
            return
        outer = self.model, self.shown, self.ctes, self.touched, self.nested
        code, shown = mask(self.texts[name])
        self.model, self.shown, self.ctes, self.touched, self.nested = name, shown, {}, set(), []
        table = self.tables[name] = Table(OWNER, name, MODEL)
        self.reads[name] = set()
        steps: list[dict] = []
        self.pipelines[name] = {"id": self.prefix + name, "name": self.names[name], "steps": steps, "sql": self.texts[name]}
        self.results[name] = rel = self.query(scan(code), {}, "kết quả", len(code))
        self.close(steps, rel)
        self.pipelines[name]["result"] = rel.node
        for column in rel.items:
            table.columns[column] = Column(column, "", True, "")
        self.model, self.shown, self.ctes, self.touched, self.nested = outer

    @staticmethod
    def close(steps: list[dict], rel: Rel) -> None:
        """A last SELECT * FROM one_cte adds nothing: that CTE is the result."""
        last = steps[-1] if steps else None
        if not last or last["id"] != rel.node or len(last["arms"]) != 1:
            return
        arm = last["arms"][0]
        inside = {s["id"] for s in steps}
        simple = not (arm["where"] or arm["groupBy"] or arm["distinct"] or arm["other"])
        if simple and arm.get("star") and len(arm["inputs"]) == 1 and arm["inputs"][0]["node"] in inside:
            steps.pop()
            rel.node = arm["inputs"][0]["node"]

    def use(self, name: str, label: str) -> Rel:
        if name in self.texts:
            self.read(name)
        table = self.tables.setdefault(name, Table(OWNER, name, SOURCE))
        self.reads[self.model].add(name)
        result = self.results.get(name)
        return Rel(table, node=self.prefix + name, label=label, keys=result.keys if result else None)

    def text(self, tokens: Tokens) -> str:
        """The expression on as few lines as is readable, without comments, with its own upper and lower case."""
        source, out, depth, last = self.texts[self.model], "", 0, 0
        long = bool(tokens) and tokens[-1].end - tokens[0].start > 60
        for token in tokens:
            if isinstance(token, Made):
                out, last = out + (f" {token[1]} " if token[1] == "=" else token[1].lower()), 0
                continue
            piece, end = self.shown.get(token.start) or (source[token.start:token.end], token.end)
            word = token[1] if token[0] == "word" else ""
            if word == "END":
                depth -= 1
            if long and depth >= 0 and word in ("WHEN", "ELSE", "END") and out:
                out = out.rstrip() + "\n" + "  " * depth + piece
            else:
                out += (" " if last and token.start > last else "") + piece
            if word == "CASE":
                depth += 1
            last = end
        out = re.sub(r"\( +", "(", out)
        return re.sub(r" +\)", ")", out)

    def original(self, tokens: Tokens) -> str:
        """The expression exactly as written in the file, comments included, moved to the left edge."""
        source, start, last = self.texts[self.model], tokens[0].start, tokens[-1]
        end = self.shown[last.start][1] if last.start in self.shown else last.end
        before = source[source.rfind("\n", 0, start) + 1:start]
        indent = re.match(r"\s*", before)[0]
        return textwrap.dedent(indent + source[start:end])

    def query(self, tokens: Tokens, ctes: dict[str, Rel], name: str, stop: int | None = None) -> Rel:
        """stop: where the text of this query ends, so that Jinja after the last word is shown too."""
        tokens = [t for t in tokens if t != ("op", ";")]
        while tokens and tokens[0] == ("op", "(") and closing(tokens, 0) == len(tokens) - 1:
            stop = tokens[-1].start
            tokens = tokens[1:-1]
        ctes, i = dict(ctes), 0
        if tokens and tokens[0] == ("word", "WITH"):
            i = 1
            while i + 2 < len(tokens):
                named = closing(tokens, i + 1) if tokens[i + 1] == ("op", "(") else i
                if tokens[named + 1:named + 3] != [("word", "AS"), ("op", "(")]:
                    break
                end, label = min(closing(tokens, named + 2), len(tokens) - 1), self.text(tokens[i:i + 1])
                columns = [t[1] for t in tokens[i + 2:named] if t[0] != "op"]
                inside = {**ctes, tokens[i][1]: self.itself(label, columns)} if columns else ctes
                rel = self.query(tokens[named + 3:end], inside, label, tokens[end].start)
                ctes[tokens[i][1]] = self.rename(rel, columns) if columns else rel
                i = self.after_cte(tokens, end + 1)
                if i < len(tokens) and tokens[i] == ("op", ","):
                    i += 1
        tokens = tokens[i:]
        steps = self.pipelines[self.model]["steps"]
        base = node = f"{self.prefix}{self.model}#{name}"
        used, number = {s["id"] for s in steps} | self.reading, 2
        while node in used:
            node, number = f"{base} {number}", number + 1
        self.reading.add(node)  # queries inside this one are finished first and must not take its name
        rel = Rel(None, {}, node, name)
        cuts = [t for t, d in self.levels(tokens) if d == 0 and t[0] == "word" and t[1] in SET_WORDS]
        arms, columns = [], []
        for number, arm in enumerate(split(tokens, lambda i: tokens[i][0] == "word" and tokens[i][1] in SET_WORDS)):
            operator = cuts[number - 1][1] if number else ""
            while number and arm and arm[0][1] in ("ALL", "DISTINCT"):
                operator += " " + arm[0][1]
                arm = arm[1:]
            if arm and arm[0] == ("op", "("):
                inner = self.query(arm, ctes, "truy vấn con")
                items, star = dict(inner.items), inner.star
                info = {"inputs": [{"node": inner.node, "name": inner.label, "join": "FROM", "on": [], "extra": []}],
                        "where": [], "groupBy": [], "distinct": False, "other": []}
                found = [{"name": c, "how": "copy", "exprs": [c], "uses": [[inner.node, c]]} for c in items]
            else:
                items, star, info, found = self.select(arm, ctes, rel if not cuts else None)
            info["operator"] = operator
            arms.append(info)
            if not number:
                rel.items, rel.star, columns = items, star, found
                continue
            for column, item in zip(list(rel.items), items.values()):
                same = rel.items[column].origin == item.origin
                rel.items[column] = Item(item.origin if same else None, rel.items[column].uses | item.uses)
            for old, new in zip(columns, found):
                old["how"] = old["how"] if old["how"] == new["how"] else "calc"
                old["code"] = old.get("code", old["exprs"]) + new.get("code", new["exprs"])
                old["exprs"] = old["exprs"] + new["exprs"]
                old["lines"] = old.get("lines", []) + new.get("lines", [])
                if new.get("unsure"):
                    old["unsure"] = old.get("unsure", []) + [u for u in new["unsure"] if u not in old.get("unsure", [])]
                old["uses"] += [u for u in new["uses"] if u not in old["uses"]]
        if tokens:
            source, start = self.texts[self.model], tokens[0].start
            end = stop or tokens[-1].end
            before = source.rfind("\n", 0, start) + 1
            line = source.count("\n", 0, start) + 1
            code = source[start if source[before:start].strip() else before:end].rstrip()
            steps.append({"id": node, "name": name, "line": line, "sql": textwrap.dedent(code), "arms": arms, "columns": columns,
                          "keys": rel.keys, "branch": bool(re.search(r"\{%-?\s*if\b", code))})
        self.reading.discard(node)
        return rel

    def itself(self, label: str, columns: list[str]) -> Rel:
        """A recursive WITH reads its own rows."""
        node = f"{self.prefix}{self.model}#{label}"
        return Rel(None, {c: Item() for c in columns}, node, label)

    def rename(self, rel: Rel, columns: list[str]) -> Rel:
        """WITH name (a, b) AS (...) gives new names to the columns, in order."""
        step = next(s for s in self.pipelines[self.model]["steps"] if s["id"] == rel.node)
        if len(columns) != len(rel.items) or rel.star:
            return rel
        for found, new in zip(step["columns"], columns):
            if found["how"] == "copy" and found["name"] != new:
                found["how"] = "rename"
            found["name"] = new
        rel.items = dict(zip(columns, rel.items.values()))
        rel.keys = step["keys"] = None
        return rel

    def after_cte(self, tokens: Tokens, i: int) -> int:
        return i

    def clauses(self, body: Tokens) -> list[int]:
        return [i for i, (t, d) in enumerate(self.levels(body)) if d == 0 and t[0] == "word" and t[1] in self.after_from]

    def spread(self, inputs: list[list], where: list[Tokens], names: dict[str, Rel]) -> tuple[list[list], list[Tokens]]:
        """A chance to move join conditions out of WHERE."""
        return inputs, where

    def weigh(self, info: dict, head: Tokens, inputs: list[list], where: list[Tokens], names: dict[str, Rel]) -> None:
        """A chance to judge whether a SUM counts a row more than once."""

    @staticmethod
    def levels(tokens: Tokens):
        depth = 0
        for token in tokens:
            depth -= token == ("op", ")")
            yield token, depth
            depth += token == ("op", "(")

    def select(self, tokens: Tokens, ctes: dict[str, Rel], rel: Rel | None) -> tuple[dict, Rel | None, dict, list[dict]]:
        info = {"inputs": [], "where": [], "groupBy": [], "distinct": False, "other": []}
        if not tokens or tokens[0] != ("word", "SELECT"):
            return {}, None, info, []
        outer, self.ctes, self.nested = (self.ctes, self.nested), ctes, []
        head, *rest = split(tokens[1:], lambda i: tokens[i + 1] == ("word", "FROM"))
        body = rest[0] if rest else []
        starts = self.clauses(body)
        names: dict[str, Rel] = {}
        inputs = self.sources(body[:starts[0]] if starts else body, ctes, names)
        self.scopes.append(names)
        clause_of = {body[a][1]: body[a + 1:b] for a, b in zip(starts, [*starts[1:], len(body)])}
        inputs, kept = self.spread(inputs, conditions(clause_of.get("WHERE", [])), names)
        for number, (join, alias, condition) in enumerate(inputs):
            known = names[alias]
            parts = condition if condition and isinstance(condition[0], list) else conditions(condition)
            self.join(parts, names)
            info["inputs"].append({
                "node": known.node, "name": known.label, "alias": alias.split(TWIN)[0].lower(), "join": join,
                "on": [self.text(p) for p in parts],
                "extra": self.uncovered(alias, known, parts) if number else [],
            })
        items: dict[str, Item] = {}
        found: list[dict] = []
        star = None
        if head and head[0] == ("word", "DISTINCT"):
            head, info["distinct"] = head[1:], True
        for part in split(head, lambda i: head[i] == ("op", ",")):
            star = self.item(part, names, items, found, info) or star
        for inner in self.nested:
            inner.join = "LẤY GIÁ TRỊ" if inner.join == "TRONG ĐIỀU KIỆN" else inner.join
        for start, end in zip(starts, [*starts[1:], len(body)]):
            word, clause = body[start][1], body[start + 1:end]
            if clause and clause[0] == ("word", "BY"):
                clause = clause[1:]
            self.columns(clause, names, set(items))
            if word == "WHERE":
                info["where"] = [self.text(p) for p in kept]
            elif word == "GROUP":
                parts = split(clause, lambda i, clause=clause: clause[i] == ("op", ","))
                info["groupBy"] = [self.text(p) for p in parts]
            else:
                title = word if word in ("HAVING", "QUALIFY", "LIMIT", "WINDOW") else word + " BY"
                info["other"].append([title, self.text(clause)])
        if rel is not None and info["groupBy"]:
            by_text = {re.sub(r"\s", "", c["exprs"][0]).upper(): c["name"] for c in found if c["exprs"]}
            rel.keys = [found[int(g) - 1]["name"] if g.isdigit() and 0 < int(g) <= len(found)
                        else by_text.get(re.sub(r"\s", "", g).upper(), g) for g in info["groupBy"]]
        for inner in self.nested:
            info["inputs"].append({"node": inner.node, "name": inner.label, "join": inner.join, "on": [], "extra": []})
        self.weigh(info, head, inputs, kept, names)
        self.scopes.pop()
        info["star"] = len(head) == 1 and head[0] == ("op", "*")
        self.ctes, self.nested = outer
        return items, star, info, found

    @staticmethod
    def uncovered(alias: str, rel: Rel, parts: list[Tokens]) -> list[str]:
        """Key columns of the joined side that the join does not pin down: one row may match several."""
        if not rel.keys:
            return []
        pinned = set()
        for part in parts:
            for side in split(part, lambda i, part=part: part[i] == ("op", "=")):
                column = plain(side)
                if column and len(column) > 1 and column[-2] == alias:
                    pinned.add(column[-1])
        return [k for k in rel.keys if k not in pinned]

    def sources(self, tokens: Tokens, ctes: dict[str, Rel], names: dict[str, Rel]) -> list[list]:
        """Fill names, and return [join words, alias, ON tokens] for each entry."""
        found, words, i, expect = [], [], 0, True
        while i < len(tokens):
            kind, text = tokens[i]
            if expect and (special := self.special(tokens, i, ctes, names)):
                rel, i, name = special
            elif expect and (kind, text) == ("op", "("):
                end = closing(tokens, i)
                first = next((t[1] for t in tokens[i:end] if t != ("op", "(")), "")
                if first not in ("SELECT", "WITH"):
                    # FROM (a JOIN b ON ...) JOIN c: the parentheses hide nothing.
                    inner = self.sources(tokens[i + 1:end], ctes, names)
                    if inner:
                        inner[0][0] = " ".join(words) or ("," if found else "FROM")
                    found += inner
                    words, expect, i = [], False, end + 1
                    continue
                rel, i, name = self.query(tokens[i + 1:end], ctes, self.inner(tokens, end), tokens[end:][:1][0].start
                                          if end < len(tokens) else None), end + 1, ""
            elif expect and kind in ("word", "quoted") and text not in JOIN_WORDS:
                start = i
                parts, i = dotted(tokens, i)
                name = parts[-1]
                inside = kind == "word" and len(parts) == 1 and name in ctes
                rel = ctes[name] if inside else self.table_at(tokens, start, i, parts)
            else:
                if kind == "word" and text in JOIN_WORDS | {"OUTER"}:
                    words.append(text)
                if kind == "word" and text == "JOIN" or (kind, text) == ("op", ","):
                    expect = True
                elif kind == "word" and text in ("ON", "USING"):
                    start, depth = i + 1, 0
                    i = start
                    while i < len(tokens):
                        depth += (tokens[i] == ("op", "(")) - (tokens[i] == ("op", ")"))
                        ends = tokens[i][0] == "word" and tokens[i][1] in JOIN_WORDS and tokens[i + 1:i + 2] != [("op", "(")]
                        if depth == 0 and (ends or tokens[i] == ("op", ",")):
                            break
                        i += 1
                    if found:
                        found[-1][2] = self.using(tokens[start:i], found) if text == "USING" else tokens[start:i]
                    continue
                i += 1
                continue
            rel, i = self.shape(tokens, i, rel)
            explicit = tokens[i:i + 1] == [("word", "AS")]
            i += explicit
            if i < len(tokens) and tokens[i][0] in ("word", "quoted") and (explicit or tokens[i][1] not in KEYWORDS):
                name = tokens[i][1]
                i += 1
            name = name or f"({len(names)})"
            for one in found:
                if one[1] == name:  # the same alias twice: neither table may hide the other
                    one[1] = f"{name}{TWIN}{len(names)}"
                    names[one[1]] = names.pop(name)
            names[name] = rel
            found.append([" ".join(words) or ("," if found else "FROM"), name, []])
            words, expect = [], False
        return found

    def special(self, tokens: Tokens, i: int, ctes: dict[str, Rel], names: dict[str, Rel]) -> tuple[Rel, int, str] | None:
        """A FROM entry that is not a table, CTE or subquery."""
        return None

    def inner(self, tokens: Tokens, end: int) -> str:
        """The name of a subquery that closes at end."""
        return "truy vấn con"

    def table_at(self, tokens: Tokens, start: int, end: int, parts: list[str]) -> Rel:
        return self.use(parts[-1], self.text(tokens[start:end]))

    def shape(self, tokens: Tokens, i: int, rel: Rel) -> tuple[Rel, int]:
        """What stands between a table and its alias."""
        return rel, i

    def using(self, tokens: Tokens, found: list[list]) -> list[Tokens]:
        """USING (a, b) as the conditions it stands for."""
        here = found[-1][1]
        parts = []
        for token in tokens:
            if token[0] in ("word", "quoted"):
                parts.append([word for word in (self.made(token, found[0][1]), self.made(token, "."), token, self.made(token, "="),
                                                self.made(token, here), self.made(token, "."), token)])
        return parts

    @staticmethod
    def made(near: Token, text: str) -> Token:
        """A word that does not stand in the file, placed where near stands."""
        token = Made(("op" if text in ".=" else "word", text))
        token.start = token.end = near.start
        return token

    def all_known(self, rel: Rel) -> bool:
        """Whether SELECT * from this can be written out column by column."""
        result = self.results.get(rel.table.name) if rel.table else rel
        return bool(result) and not result.star

    def called(self, parts: list[str]) -> None:
        """An expression uses this function."""

    def find(self, parts: list[str], names: dict[str, Rel]) -> Item | None:
        parts = whole(parts, names)
        column = parts[-1]
        if len(parts) > 1:
            rel = names.get(parts[-2])
            if twins := self.twins(parts[-2], names):
                rel = self.one_of(column, twins)
                if rel is None:
                    return None
            if rel is None:
                self.unknown.add((self.model, ".".join(parts)))
        else:
            known = [r for r in names.values() if column in (r.table.columns if r.table else r.items)]
            open_ones = [r for r in names.values() if r.star or r.table and r.table.kind == SOURCE]
            rel = known[0] if known else open_ones[0] if len(open_ones) == 1 else None
            if rel is None:
                self.doubt(column, self.narrow(column, open_ones))
        if rel is None:
            return None
        self.touched.add((rel.node, column))
        return self.column_of(rel, column)

    def doubt(self, column: str, rels: list[Rel]) -> None:
        """The code does not say which table this column belongs to. That is told, not guessed."""
        self.doubts.append((column, list(dict.fromkeys(r.node for r in rels))))

    def narrow(self, column: str, rels: list[Rel]) -> list[Rel]:
        """ALIAS.COLUMN was seen, with an alias of a few of these tables: the column is in one of those few."""
        few = [r for r in self.within.get(column, []) if any(r is o for o in rels)]
        return few or rels

    def twins(self, alias: str, names: dict[str, Rel]) -> list[Rel]:
        """Every table with this alias, when the code gave it to more than one."""
        others = [r for a, r in names.items() if a.startswith(alias + TWIN)]
        return [*others, names[alias]] if others and alias in names else []

    def one_of(self, column: str, rels: list[Rel]) -> Rel | None:
        """The only one of these tables that is known to have the column."""
        known = [r for r in rels if column in (r.table.columns if r.table else r.items)]
        if len(known) != 1:
            self.doubt(column, known or rels)
            self.within[column] = known or rels
        return known[0] if len(known) == 1 else None

    def told_doubts(self, since: int) -> dict:
        """What was not clear since then, for the description of a column."""
        merged: dict[str, list[str]] = {}
        for column, nodes in self.doubts[since:]:
            merged[column] = list(dict.fromkeys([*merged.get(column, []), *nodes]))
        return {"unsure": [[c, nodes] for c, nodes in merged.items()]} if merged else {}

    def line_of(self, tokens: Tokens) -> int:
        return self.texts[self.model].count("\n", 0, tokens[0].start) + 1

    def column_of(self, rel: Rel, column: str) -> Item | None:
        if rel.table is None:
            if column not in rel.items and rel.star:
                item = self.column_of(rel.star, column)
                if item:
                    rel.items[column] = item
            return rel.items.get(column)
        name = rel.table.name
        if column not in rel.table.columns:
            result = self.results.get(name)
            if rel.table.kind == MODEL and not (result and result.star):
                self.missing.add((self.model, name, column))
                return None
            rel.table.columns[column] = Column(column, "", True, "")
        return Item((name, column), {(name, column)})

    def columns(self, tokens: Tokens, names: dict[str, Rel], ignore: set[str] = frozenset()) -> set:
        """Every table column an expression depends on."""
        found, i = set(), 0
        while i < len(tokens):
            kind, text = tokens[i]
            if (kind, text) == ("op", "(") and i + 1 < len(tokens) and tokens[i + 1] in (("word", "SELECT"), ("word", "WITH")):
                end = closing(tokens, i)
                touched, last = self.touched, tokens[end:end + 1]
                inner = self.query(tokens[i + 1:end], self.ctes, "truy vấn con", last[0].start if last else None)
                self.nested.append(inner)
                self.touched = touched | {(inner.node, column) for column in inner.items}
                i = end + 1
                continue
            if not is_name(tokens, i):
                # CAST(x AS type): the type is not a column.
                i += 2 if (kind, text) == ("word", "AS") else 1
                continue
            parts, i = dotted(tokens, i)
            if tokens[i:i + 1] == [("op", "(")]:
                self.called(parts)
                if len(parts) < 3 or parts[0] not in names:
                    continue
            if (len(parts) == 1 and parts[0] in ignore):
                continue
            item = self.find(parts, names)
            if item:
                found |= item.uses
        return found

    def item(self, tokens: Tokens, names: dict[str, Rel], items: dict[str, Item], found: list[dict], info: dict) -> Rel | None:
        """Add one entry of the SELECT list. Return the table when it is a * whose columns are not known."""
        if not tokens:
            return None
        if tokens[-1] == ("op", "*") and len(tokens) in (1, 3):
            star = None
            for rel in [names[tokens[0][1]]] if len(tokens) == 3 and tokens[0][1] in names else names.values():
                for column in list(rel.table.columns if rel.table else rel.items):
                    items[column] = self.column_of(rel, column) or Item()
                    found.append({"name": column, "how": "copy", "exprs": [column], "uses": [[rel.node, column]], "lines": [self.line_of(tokens)]})
                if not self.all_known(rel):
                    star = rel
                    found.append({"name": "*", "how": "star", "exprs": [self.text(tokens)], "uses": [[rel.node, "*"]]})
            return star
        name, expression = "", tokens
        if len(tokens) > 2 and tokens[-1][0] == "word" and tokens[-2] == ("word", "AS"):  # any word may follow AS, date too
            name, expression = tokens[-1][1], tokens[:-2]
        elif len(tokens) > 1 and tokens[-1][0] in ("word", "quoted") and tokens[-1][1] not in KEYWORDS:
            before = tokens[-2]
            if before == ("word", "AS"):
                name, expression = tokens[-1][1], tokens[:-2]
            elif before == ("op", ")") or before[0] != "op" and before[1] not in KEYWORDS - {"END", "NULL"}:
                name, expression = tokens[-1][1], tokens[:-1]
        column = plain(expression)
        name = name or (column[-1] if column else f"COT_{len(items) + 1}")
        self.touched, since = set(), len(self.doubts)
        item = self.find(column, names) if column else None
        items[name] = item or Item(None, self.columns(expression, names))
        uses = sorted([node, used] for node, used in self.touched)
        counts = any(expression[i:i + 2] == [("word", "COUNT"), ("op", "(")] and i + 2 < len(expression)
                     and (expression[i + 2] == ("op", "*") or expression[i + 2][0] == "number") for i in range(len(expression)))
        if counts:
            uses += [[one["node"], ROWS] for one in info["inputs"]]
        same = column and expression[0] != ("word", "CAST")
        found.append({"name": name, "how": ("copy" if column[-1] == name else "rename") if same else "calc",
                      "exprs": [self.text(expression)], "uses": uses, "lines": [self.line_of(expression)], **self.told_doubts(since)})
        if found[-1]["how"] == "calc":
            found[-1]["code"] = [self.original(expression)]
        return None

    def join(self, parts: list[Tokens], names: dict[str, Rel]) -> None:
        pairs: dict[tuple[str, str], list[tuple[str, str]]] = {}
        used = 0
        for part in parts:
            self.columns(part, names)
            sides = split(part, lambda i, part=part: part[i] == ("op", "="))
            if len(sides) != 2 or not (plain(sides[0]) and plain(sides[1])):
                continue
            a, b = (self.find(plain(side), names) for side in sides)
            if a and b and a.origin and b.origin and a.origin[0] != b.origin[0]:
                a, b = sorted((a.origin, b.origin))
                pairs.setdefault((a[0], b[0]), []).append((a[1], b[1]))
                used += 1
        for (a, b), columns in pairs.items():
            self.joins.append((self.model, a, b, tuple(columns), used < len(parts)))


def add_models(schema, texts: dict[str, str], prefix: str = "") -> list[str]:
    """Add every model and the tables it uses to the schema. Return warnings."""
    project = Project(texts, prefix)
    schema.pipelines = list(project.pipelines.values())
    for name, table in project.tables.items():
        schema.tables[f"{OWNER}.{name}"] = table
    for name, reads in project.reads.items():
        schema.objects[(MODEL, f"{OWNER}.{name}")] = DbObject(OWNER, name, MODEL, project.texts[name].strip())
        schema.dbt_reads[name] = reads
        copied: dict[str, list[tuple[str, str]]] = {}
        for column, item in project.results[name].items.items():
            if item.origin:
                copied.setdefault(item.origin[0], []).append((column, item.origin[1]))
        for source, pairs in copied.items():
            if source != name:
                schema.links.append((name, source, tuple(pairs), FLOW, f"model {name.lower()}", ""))
    for model, a, b, pairs, more in project.joins:
        note = "câu join còn điều kiện khác, xem code" if more else ""
        schema.links.append((a, b, pairs, SQL, f"model {model.lower()}", note))
    sources = sum(t.kind == SOURCE for t in project.tables.values())
    warnings = [f"{len(texts)} model dbt dùng {sources} bảng nguồn không có file. "
                "Các bảng đó chỉ hiện cột được dùng, không có kiểu dữ liệu."]
    warnings += [f"Model {m.lower()} dùng cột {c.lower()} không thấy trong {t.lower()}." for m, t, c in sorted(project.missing)]
    if project.unknown:
        some = ", ".join(f"{name.lower()} ({model.lower()})" for model, name in sorted(project.unknown)[:5])
        warnings.append(f"{len(project.unknown)} chỗ không rõ cột thuộc bảng nào, có thể thiếu liên kết: {some}")
    empty = [n.lower() for n, rel in project.results.items() if not rel.items]
    if empty:
        warnings.append("Không đọc được cột của model: " + ", ".join(sorted(empty)[:10]))
    return warnings
