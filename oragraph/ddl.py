"""Read CREATE/ALTER/COMMENT statements, as written by SQL Developer's Database Export."""
from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from .models import Column, DbObject, Table
from .sqljoins import tokenize

PLUS = re.compile(r"(?:REM|REMARK|PROMPT|SET|SPOOL|WHENEVER|DEFINE|UNDEFINE|COLUMN|EXIT|SHOW|CONNECT|CLEAR|EXEC|EXECUTE|VARIABLE"
                  r"|ACCEPT|TTITLE|PAUSE)\b[^\n]*|@[^\n]*|/[ \t]*(?=\n|$)|;", re.I)
SPACE = re.compile(r"(?:\s+|--[^\n]*|/\*.*?\*/)+", re.S)
PLSQL = re.compile(
    r"(?:CREATE\s+)?(?:OR\s+REPLACE\s+)?(?:(?:NON)?EDITIONABLE\s+)?"
    r"(?P<kind>PROCEDURE|FUNCTION|PACKAGE\s+BODY|PACKAGE|TRIGGER|TYPE\s+BODY|TYPE)\s+(?=[\"\w])", re.I)
BLOCK = re.compile(r"(?:DECLARE|BEGIN)\b", re.I)
VALUES = re.compile(r"INSERT\s+INTO\s+[^\s(]+\s*(?:\([^)]*\)\s*)?VALUES\b", re.I)
SLASH = re.compile(r"^[ \t]*/[ \t]*$", re.M)
NEXT_OBJECT = re.compile(
    r"^--  DDL for |^[ \t]*CREATE\s+(?:OR\s+REPLACE\s+)?(?:(?:NON)?EDITIONABLE\s+|FORCE\s+|UNIQUE\s+|PUBLIC\s+)*"
    r"(?:TABLE|VIEW|MATERIALIZED|INDEX|SEQUENCE|SYNONYM|PROCEDURE|FUNCTION|PACKAGE|TRIGGER|TYPE)\b", re.I | re.M)
STATEMENT_END = re.compile(r"[qQ]'(?:\[.*?\]|\{.*?\}|\(.*?\)|<.*?>)'|'[^']*'|\"[^\"]*\"|--[^\n]*|/\*.*?\*/|;", re.S)
COLUMN_END = {"DEFAULT", "NOT", "NULL", "CONSTRAINT", "PRIMARY", "UNIQUE", "REFERENCES", "CHECK", "ENABLE", "DISABLE",
              "GENERATED", "AS", "COLLATE", "ENCRYPT", "INVISIBLE", "VISIBLE"}
MODIFIERS = {"OR", "REPLACE", "FORCE", "NO", "NOFORCE", "EDITIONABLE", "NONEDITIONABLE", "EDITIONING", "GLOBAL", "PRIVATE",
             "TEMPORARY", "PUBLIC", "UNIQUE", "BITMAP", "SHARED", "SHARDED", "DUPLICATED", "IMMUTABLE", "BLOCKCHAIN"}
Tokens = list  # of (kind, text)


@dataclass
class ForeignKey:
    child: str
    columns: tuple[str, ...]
    parent: str
    parent_columns: tuple[str, ...]
    name: str = ""
    disabled: bool = False


@dataclass
class Schema:
    """Everything read from the files of one database. Tables are keyed OWNER.NAME."""
    tables: dict[str, Table] = field(default_factory=dict)
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    objects: dict[tuple[str, str], DbObject] = field(default_factory=dict)
    synonyms: dict[str, tuple[list[str], str]] = field(default_factory=dict)
    queries: list[tuple[str, str, str]] = field(default_factory=list)
    comments: list[tuple[str, str, str]] = field(default_factory=list)
    required: list[tuple[str, str]] = field(default_factory=list)
    keys: list[tuple[str, str, tuple[str, ...]]] = field(default_factory=list)
    links: list[tuple[str, str, tuple, str, str, str]] = field(default_factory=list)  # found in dbt models
    pipelines: list[dict] = field(default_factory=list)
    dbt_reads: dict[str, set[str]] = field(default_factory=dict)

    def add_object(self, owner: str, name: str, kind: str, text: str = "") -> DbObject:
        """A package and its body are one object."""
        kind = kind.upper().replace(" BODY", "")
        found = self.objects.setdefault((kind, f"{owner}.{name}"), DbObject(owner, name, kind))
        if text.strip() and text.strip() not in found.text:
            found.text = (found.text + "\n\n" + text.strip()).strip()
        return found

    def finish(self) -> None:
        """Attach what may come before the CREATE TABLE it belongs to."""
        for table_id, kind, columns in sorted(self.keys, key=lambda k: k[1]):
            table = self.tables.get(table_id)
            if table and kind == "P" and not table.pk:
                table.pk = columns
            elif table and kind == "U" and columns != table.pk and columns not in table.uniques:
                table.uniques.append(columns)
        for table_id, column in self.required:
            if table_id in self.tables and column in self.tables[table_id].columns:
                self.tables[table_id].columns[column].nullable = False
        for table_id, column, text in self.comments:
            if table_id in self.tables and column in self.tables[table_id].columns:
                self.tables[table_id].columns[column].comment = " ".join(text.split())


def statements(text: str) -> Iterator[tuple[str, str]]:
    """Yield (kind, statement). Rows of data (INSERT ... VALUES) are dropped here and never kept."""
    position, size = 0, len(text)
    while position < size:
        space = SPACE.match(text, position)
        if space:
            position = space.end()
            continue
        plus = PLUS.match(text, position)
        if plus:
            position = plus.end()
            continue
        code = PLSQL.match(text, position)
        if code or BLOCK.match(text, position):
            following = NEXT_OBJECT.search(text, code.end() if code else position)
            ends = [m.start() for m in (SLASH.search(text, position), following) if m]
            end = min(ends, default=size)
            yield (" ".join(code["kind"].upper().split()) if code else "QUERY"), text[position:end]
            position = max(end, position + 1)
            continue
        end = size
        for match in STATEMENT_END.finditer(text, position):
            if match.group() == ";":
                end = match.end()
                break
        if not VALUES.match(text, position):
            yield "", text[position:end]
        position = end


class Reader:
    def __init__(self, tokens: Tokens):
        self.tokens, self.at = tokens, 0

    def word(self, *words: str, ahead: int = 0) -> bool:
        i = self.at + ahead
        return i < len(self.tokens) and self.tokens[i][0] == "word" and self.tokens[i][1] in words

    def op(self, text: str) -> bool:
        return self.at < len(self.tokens) and self.tokens[self.at] == ("op", text)

    def take(self, *words: str) -> bool:
        if all(self.word(w, ahead=i) for i, w in enumerate(words)):
            self.at += len(words)
            return True
        return False

    def name(self) -> list[str]:
        parts = []
        while self.at < len(self.tokens) and self.tokens[self.at][0] in ("word", "quoted"):
            parts.append(self.tokens[self.at][1])
            self.at += 1
            if not self.op("."):
                break
            self.at += 1
        return parts

    def items(self) -> list[Tokens]:
        """Read ( a, b, c ) and return the token list of each item."""
        found, current, depth = [], [], 0
        while self.at < len(self.tokens):
            token = self.tokens[self.at]
            self.at += 1
            if token == ("op", "("):
                depth += 1
                if depth == 1:
                    continue
            elif token == ("op", ")"):
                depth -= 1
                if depth == 0:
                    break
            if token == ("op", ",") and depth == 1:
                found.append(current)
                current = []
            else:
                current.append(token)
        return [i for i in [*found, current] if i]

    def names(self) -> tuple[str, ...]:
        """Read ("A", "B"); empty when an item is an expression."""
        items = self.items() if self.op("(") else []
        plain = [i[0][1] for i in items if i[0][0] in ("word", "quoted") and (len(i) == 1 or i[1][1] in ("ASC", "DESC"))]
        return tuple(plain) if len(plain) == len(items) else ()


def full(parts: list[str], owner: str) -> str:
    return ".".join(parts[-2:]) if len(parts) > 1 else f"{owner}.{parts[0]}"


def type_text(tokens: Tokens) -> str:
    text = ""
    for i, (kind, value) in enumerate(tokens):
        if kind == "word" and value in ("BYTE", "CHAR") and i and tokens[i - 1][0] == "number":
            continue
        glue = not text or value in "(),." or text[-1] in "(,."
        text += value if glue else " " + value
    return text


def read_keys(schema: Schema, table_id: str, tokens: Tokens, owner: str) -> None:
    """PRIMARY KEY (...), UNIQUE (...) and FOREIGN KEY (...) REFERENCES, wherever they stand."""
    reader, name, last = Reader(tokens), "", None
    while reader.at < len(tokens):
        if reader.take("CONSTRAINT"):
            name = (reader.name() or [""])[-1]
        elif reader.word("PRIMARY", "UNIQUE") and (reader.take("PRIMARY", "KEY") or reader.take("UNIQUE")):
            kind = "P" if tokens[reader.at - 1][1] == "KEY" else "U"
            columns = reader.names()
            if columns:
                schema.keys.append((table_id, kind, columns))
            last = None
        elif reader.take("FOREIGN", "KEY"):
            columns = reader.names()
            if reader.take("REFERENCES"):
                parent = reader.name()
                if columns and parent:
                    last = ForeignKey(table_id, columns, full(parent, owner), reader.names(), name)
                    schema.foreign_keys.append(last)
            name = ""
        else:
            if last and reader.word("DISABLE"):
                last.disabled = True
            reader.at += 1


def read_column(schema: Schema, table: Table, table_id: str, tokens: Tokens, owner: str) -> None:
    name = tokens[0][1]
    end = next((i for i, (k, t) in enumerate(tokens) if i and k == "word" and t in COLUMN_END), len(tokens))
    column = table.columns.setdefault(name, Column(name, type_text(tokens[1:end]), True, ""))
    reader = Reader(tokens)
    reader.at = end
    while reader.at < len(tokens):
        if reader.op("("):
            reader.items()
        elif reader.take("NOT", "NULL"):
            column.nullable = False
        elif reader.take("PRIMARY", "KEY"):
            schema.keys.append((table_id, "P", (name,)))
            column.nullable = False
        elif reader.take("UNIQUE"):
            schema.keys.append((table_id, "U", (name,)))
        elif reader.take("REFERENCES"):
            parent = reader.name()
            if parent:
                schema.foreign_keys.append(ForeignKey(table_id, (name,), full(parent, owner), reader.names()))
        else:
            reader.at += 1


def read_create(schema: Schema, reader: Reader, text: str, owner: str) -> bool:
    public = False
    while reader.at < len(reader.tokens) and reader.word(*MODIFIERS):
        public = public or reader.word("PUBLIC")
        reader.at += 1
    if reader.take("TABLE"):
        parts = reader.name()
        if not parts or not reader.op("("):
            return False
        table_id = full(parts, owner)
        table = schema.tables.setdefault(table_id, Table(*table_id.split(".", 1)))
        for item in reader.items():
            if item[0][0] == "word" and item[0][1] in ("CONSTRAINT", "PRIMARY", "UNIQUE", "FOREIGN", "CHECK", "SUPPLEMENTAL"):
                read_keys(schema, table_id, item, owner)
            elif item[0][0] in ("word", "quoted"):
                read_column(schema, table, table_id, item, owner)
        return True
    if reader.word("VIEW", "MATERIALIZED"):
        kind = "MATERIALIZED VIEW" if reader.take("MATERIALIZED") else "VIEW"
        if not reader.take("VIEW"):
            return True  # MATERIALIZED VIEW LOG and similar
        parts = reader.name()
        if not parts or parts == ["LOG"]:
            return True
        table_id = full(parts, owner)
        table = schema.tables.setdefault(table_id, Table(*table_id.split(".", 1)))
        table.kind = kind
        for name in reader.names():
            table.columns.setdefault(name, Column(name, "", True, ""))
        schema.add_object(table.owner, table.name, kind, text)
        return True
    if reader.take("INDEX"):
        reader.name()
        if reader.take("ON") and any(t == ("word", "UNIQUE") for t in reader.tokens[:4]):
            parts = reader.name()
            columns = reader.names()
            if parts and columns:
                schema.keys.append((full(parts, owner), "U", columns))
        return True
    if reader.take("SYNONYM"):
        parts = reader.name()
        if parts and reader.take("FOR"):
            target, link = reader.name(), ""
            if reader.op("@"):
                reader.at += 1
                link = ".".join(reader.name())
            name = full(parts, "PUBLIC" if public else owner)
            if target:
                schema.synonyms[name] = (target if len(target) > 1 or link else [owner, *target], link)
                schema.add_object(*name.split(".", 1), "SYNONYM", text)
        return True
    if reader.take("SEQUENCE"):
        parts = reader.name()
        if parts:
            schema.add_object(*full(parts, owner).split(".", 1), "SEQUENCE", text)
        return True
    return False


def read_file(schema: Schema, text: str, owner: str, label: str) -> None:
    """Add one file. Anything that is not DDL is kept as a query, to look for joins in it."""
    rest = []
    for kind, statement in statements(text):
        if kind and kind != "QUERY":
            head = PLSQL.match(statement)
            parts = Reader(tokenize(statement[head.end():head.end() + 300])).name()
            if parts:
                schema.add_object(*full(parts, owner).split(".", 1), kind, statement)
            continue
        first = statement[:12].upper().split(None, 1)[0]
        if kind == "QUERY" or first not in ("CREATE", "ALTER", "COMMENT", "GRANT", "REVOKE", "DROP"):
            rest.append(statement)
            continue
        reader = Reader(tokenize(statement))
        if reader.take("CREATE"):
            if not read_create(schema, reader, statement, owner):
                rest.append(statement)
        elif reader.take("ALTER", "TABLE"):
            table_id = full(reader.name() or [""], owner)
            read_keys(schema, table_id, reader.tokens[reader.at:], owner)
            if reader.take("MODIFY") and reader.op("("):
                for item in reader.items():
                    if ("word", "NOT") in item and item[-1][1] != "DISABLE":
                        schema.required.append((table_id, item[0][1]))
        elif reader.take("COMMENT", "ON", "COLUMN"):
            parts = reader.name()
            if len(parts) > 1 and reader.take("IS") and reader.at < len(reader.tokens):
                value = reader.tokens[reader.at][1]
                schema.comments.append((full(parts[:-1], owner), parts[-1], value[value.index("'") + 1:-1].replace("''", "'")))
    if rest:
        schema.queries.append((label, owner, ";\n".join(rest)))
