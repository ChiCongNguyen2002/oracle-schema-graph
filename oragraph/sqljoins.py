"""Find join conditions in Oracle SQL and PL/SQL text. Best effort, no execution."""
from __future__ import annotations

import re
from collections import defaultdict

from .models import Table

TOKEN = re.compile(
    r"""(?P<skip>\s+|--[^\n]*|/\*.*?\*/|\(\s*\+\s*\))
      | (?P<string>[nN]?[qQ]'(?:\[.*?\]|\{.*?\}|\(.*?\)|<.*?>|(?P<d>[^\s\[{(<]).*?(?P=d))'|[nN]?'(?:[^']|'')*')
      | (?P<quoted>"[^"]+")
      | (?P<word>[^\W\d][\w$\#]*)
      | (?P<number>\d+(?:\.\d+)?)
      | (?P<op>:=|=>|<=|>=|<>|!=|\^=|\|\||.)""",
    re.VERBOSE | re.DOTALL,
)
CLAUSES = {"SELECT", "WHERE", "ON", "SET", "HAVING", "CONNECT", "START", "GROUP", "ORDER", "VALUES", "WHEN", "THEN"}
JOIN_CLAUSES = {"ON", "WHERE", "CONNECT", "START", "HAVING"}
NOT_ALIAS = CLAUSES | {
    "FROM", "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "CROSS", "NATURAL", "OUTER", "USING", "UNION", "MINUS",
    "INTERSECT", "EXCEPT", "FETCH", "OFFSET", "FOR", "MODEL", "PIVOT", "UNPIVOT", "PARTITION", "SUBPARTITION",
    "SAMPLE", "LOG", "RETURNING", "LOOP", "BULK", "INTO", "LATERAL", "WINDOW", "QUALIFY",
}
ARITHMETIC = {"+", "-", "*", "/", "||"}


class Source:
    """One table reference in a FROM list; table is None when it is not a known table."""

    def __init__(self, table: Table | None):
        self.table = table


class Scope:
    def __init__(self, parent: Scope | None, clause: str = ""):
        self.parent = parent
        self.clause = clause
        self.in_from = False
        self.names: dict[str, Source] = {}
        self.sources: list[Source] = []

    def add(self, source: Source, *names: str) -> None:
        self.sources.append(source)
        for name in names:
            self.names[name] = source


def tokenize(sql: str) -> list[tuple[str, str]]:
    tokens = []
    for match in TOKEN.finditer(sql):
        kind = match.lastgroup if match.lastgroup != "d" else "string"
        if match.group("string") is not None:
            kind = "string"
        text = match.group()
        if kind == "skip":
            continue
        if kind == "word":
            text = text.upper()
        elif kind == "quoted":
            text = text[1:-1]
        tokens.append((kind, text))
    return tokens


def table_finder(tables: dict[str, Table], synonyms: dict[str, tuple[list[str], str]] | None = None, remote=None):
    """Return find(name parts, default owner, db link) for the tables of one database."""
    synonyms = synonyms or {}
    by_full = {f"{t.owner}.{t.name}": t for t in tables.values()}
    by_name: dict[str, list[Table]] = defaultdict(list)
    for table in tables.values():
        by_name[table.name].append(table)

    def find(parts: list[str], owner: str, link: str = "", depth: int = 0) -> Table | None:
        if link:
            return remote(parts, link) if remote else None
        if len(parts) not in (1, 2):
            return None
        names = [".".join(parts)] if len(parts) == 2 else [f"{owner}.{parts[0]}", f"PUBLIC.{parts[0]}"]
        for name in names:
            if name in by_full:
                return by_full[name]
            if name in synonyms and depth < 5:
                target, target_link = synonyms[name]
                return find(target, owner, target_link, depth + 1)
        matches = by_name.get(parts[0], []) if len(parts) == 1 else []
        return matches[0] if len(matches) == 1 else None

    return find


def extract_joins(sql: str | list, find, owner: str = "") -> list[tuple[str, str, tuple[tuple[str, str], ...]]]:
    """Find column equalities between known tables. Best effort: unclear ones are dropped."""
    tokens = tokenize(sql) if isinstance(sql, str) else sql
    size = len(tokens)

    def is_word(i: int, *words: str) -> bool:
        return 0 <= i < size and tokens[i][0] == "word" and tokens[i][1] in words

    def is_op(i: int, *ops: str) -> bool:
        return 0 <= i < size and tokens[i][0] == "op" and tokens[i][1] in ops

    def is_name(i: int) -> bool:
        return 0 <= i < size and tokens[i][0] in ("word", "quoted")

    def dotted(i: int) -> tuple[list[str], int]:
        parts = [tokens[i][1]]
        i += 1
        while is_op(i, ".") and is_name(i + 1):
            parts.append(tokens[i + 1][1])
            i += 2
        return parts, i

    def starts_table_list(i: int) -> bool:
        if is_word(i, "UPDATE"):
            return is_name(i + 1) and not is_word(i + 1, "SET", "OF")
        return is_word(i, "FROM", "JOIN") or (is_word(i, "INTO") and is_word(i - 1, "MERGE"))

    ctes = {tokens[i][1] for i in range(size)
            if is_name(i) and is_word(i + 1, "AS") and is_op(i + 2, "(") and (is_word(i - 1, "WITH") or is_op(i - 1, ","))}
    stack = [Scope(None)]
    equalities: list[tuple[Scope, list[str], list[str]]] = []
    usings: list[tuple[Scope, int, str]] = []

    def read_alias(i: int, scope: Scope, source: Source, *names: str) -> int:
        if is_word(i, "AS"):
            i += 1
        if is_name(i) and not (tokens[i][0] == "word" and tokens[i][1] in NOT_ALIAS):
            scope.add(source, tokens[i][1])
            return i + 1
        scope.add(source, *names)
        return i

    def read_table(i: int, scope: Scope) -> int:
        if not is_name(i):
            return i
        parts, i = dotted(i)
        link = ""
        if is_op(i, "@"):
            link, i = "?", i + 1
            if is_name(i):
                link_parts, i = dotted(i)
                link = ".".join(link_parts)
        table = None if (len(parts) == 1 and parts[0] in ctes) else find(parts, owner, link)
        if is_op(i, "("):
            return i
        return read_alias(i, scope, Source(table), parts[-1], ".".join(parts))

    i = 0
    after_subquery: dict[int, bool] = {}
    while i < size:
        scope = stack[-1]
        kind, text = tokens[i]
        if kind == "op" and text == "(":
            starts_source = scope.in_from and (is_word(i - 1, "FROM", "JOIN", "USING", "LATERAL") or is_op(i - 1, ","))
            after_subquery[len(stack)] = starts_source and is_word(i + 1, "SELECT", "WITH")
            nested_from = starts_source and not after_subquery[len(stack)]
            if nested_from:
                # FROM (a JOIN b ON ...): the parentheses do not hide the names.
                child = Scope(scope.parent, scope.clause)
                child.names, child.sources, child.in_from = scope.names, scope.sources, True
                stack.append(child)
                i = read_table(i + 1, child)
                continue
            stack.append(Scope(scope, scope.clause))
        elif kind == "op" and text == ")":
            if len(stack) > 1:
                stack.pop()
                if after_subquery.pop(len(stack), False):
                    i = read_alias(i + 1, stack[-1], Source(None))
                    continue
        elif kind == "op" and text == ";":
            stack = [Scope(None)]
            after_subquery.clear()
        elif kind == "op" and text == "," and scope.in_from and scope.clause in ("", "FROM", "ON"):
            i = read_table(i + 1, scope)
            continue
        elif kind == "word" and text in ("UNION", "MINUS", "INTERSECT", "EXCEPT"):
            stack[-1] = Scope(scope.parent, "")
        elif starts_table_list(i):
            scope.in_from, scope.clause = True, "FROM"
            i = read_table(i + 1, scope)
            continue
        elif kind == "word" and text == "USING" and scope.in_from:
            if is_op(i + 1, "(") and not is_word(i + 2, "SELECT", "WITH"):
                i += 2
                while i < size and not is_op(i, ")"):
                    if is_name(i):
                        usings.append((scope, len(scope.sources) - 1, tokens[i][1]))
                    i += 1
            else:
                i = read_table(i + 1, scope)
                continue
        elif kind == "word" and text in CLAUSES and not is_op(i - 1, "."):
            if text not in ("WHEN", "THEN") or scope.clause == "SET":
                scope.clause = text
            if text not in ("ON",):
                scope.in_from = False
        elif kind in ("word", "quoted"):
            start = i
            left, i = dotted(i)
            if not (scope.clause in JOIN_CLAUSES and is_op(i, "=")):
                continue
            j = i + 1
            if is_word(j, "PRIOR"):
                j += 1
            if not is_name(j) or is_op(start - 1, *ARITHMETIC, ":", "."):
                i = j
                continue
            right, end = dotted(j)
            if not is_op(end, "(", *ARITHMETIC):
                equalities.append((scope, left, right))
            i = end
            continue
        i += 1

    def resolve(scope: Scope, parts: list[str]) -> tuple[Source, str] | None:
        column = parts[-1]
        current: Scope | None = scope
        if len(parts) > 1:
            name = ".".join(parts[:-1])
            while current:
                if name in current.names:
                    source = current.names[name]
                    return (source, column) if source.table and column in source.table.columns else None
                current = current.parent
            return None
        while current:
            if current.sources:
                if any(s.table is None for s in current.sources):
                    return None
                owners = [s for s in current.sources if s.table and column in s.table.columns]
                if owners:
                    return (owners[0], column) if len(owners) == 1 else None
            current = current.parent
        return None

    grouped: dict[tuple[int, int], tuple[Source, Source, list[tuple[str, str]]]] = {}

    def record(a: tuple[Source, str] | None, b: tuple[Source, str] | None) -> None:
        if not a or not b or (a[0].table is b[0].table and a[1] == b[1]):
            return
        if (id(b[0]), id(a[0])) in grouped:
            a, b = b, a
        entry = grouped.setdefault((id(a[0]), id(b[0])), (a[0], b[0], []))
        if (a[1], b[1]) not in entry[2]:
            entry[2].append((a[1], b[1]))

    for scope, left, right in equalities:
        record(resolve(scope, left), resolve(scope, right))
    for scope, index, column in usings:
        joined = scope.sources[index] if index >= 0 else None
        before = [s for s in scope.sources[:index] if s.table and column in s.table.columns]
        if joined and joined.table and column in joined.table.columns and before:
            record((joined, column), (before[0], column))
    return [(a.table.id, b.table.id, tuple(pairs)) for a, b, pairs in grouped.values() if a.table and b.table]


def orient(tables: dict[str, Table], a: str, b: str, pairs) -> tuple[str, str, tuple[tuple[str, str], ...]]:
    """Put the side joined on its key as the parent."""
    def is_key(table_id: str, columns: set[str]) -> bool:
        table = tables[table_id]
        return any(key and set(key) <= columns for key in [table.pk, *table.uniques])

    a_key, b_key = is_key(a, {x for x, _ in pairs}), is_key(b, {y for _, y in pairs})
    swapped = tuple((y, x) for x, y in pairs)
    if a_key and not b_key:
        return b, a, swapped
    if a_key == b_key and a > b:
        return b, a, swapped
    return a, b, tuple(pairs)
