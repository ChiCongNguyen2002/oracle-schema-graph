"""Cut PL/SQL into its statements, in the order they stand, each with the IF, loop or error handler around it."""
from __future__ import annotations

from dataclasses import dataclass, field

from .dbt import Made, Token, Tokens, closing, dotted
from .sqljoins import TOKEN

UNITS = {"PROCEDURE", "FUNCTION"}
DML = {"INSERT", "UPDATE", "DELETE", "MERGE", "EXECUTE"}
STOP = {"END", "EXCEPTION", "ELSE", "ELSIF", "WHEN"}
# Words that stand for a value, not for a column.
VALUES = {"SYSDATE", "SYSTIMESTAMP", "LEVEL", "ROWNUM", "ROWID", "USER", "UID", "LOCALTIMESTAMP", "SQLCODE", "SQLERRM", "PRIOR",
          "CONNECT_BY_ROOT", "CONNECT_BY_ISLEAF", "CONNECT_BY_ISCYCLE", "NOCYCLE", "OVERFLOW", "SESSIONTIMEZONE", "DBTIMEZONE"}
UNITS_OF_TIME = {"YEAR", "MONTH", "DAY", "HOUR", "MINUTE", "SECOND", "TIMEZONE_HOUR", "TIMEZONE_MINUTE"}


@dataclass
class Statement:
    tokens: Tokens
    context: tuple = ()  # of (kind, number, branch, words); two branches of one IF have the same number
    loop: str = ""  # the record of FOR record IN (tokens) LOOP


@dataclass
class Unit:
    kind: str
    name: str
    start: int = 0
    end: int = 0
    params: Tokens = field(default_factory=list)
    declared: list[Tokens] = field(default_factory=list)
    body: list[Statement] = field(default_factory=list)
    inner: list[Unit] = field(default_factory=list)


@dataclass
class Code:
    """The tokens of one object, and what they cannot say themselves."""
    tokens: Tokens
    outer: set[int] = field(default_factory=set)  # where a column marked with (+) starts
    links: dict[int, str] = field(default_factory=dict)  # where a name with @link starts


def token(kind: str, text: str, first: Token, last: Token) -> Token:
    made = Token((kind, text))
    made.start, made.end = first.start, last.end
    return made


def scan(text: str) -> Code:
    """Tokens of Oracle code. Words such as SYSDATE become marks, so that nobody takes them for columns."""
    raw, code = [], Code([])
    for match in TOKEN.finditer(text):
        kind, word = "string" if match.group("string") is not None else match.lastgroup, match.group()
        if kind == "skip":
            if word[0] == "(" and raw:
                code.outer.add(raw[-1].start)
            continue
        one = Token((kind, word.upper() if kind == "word" else word[1:-1] if kind == "quoted" else word))
        one.start, one.end = match.span()
        raw.append(one)
    out, i, size, skipping = code.tokens, 0, len(raw), False

    def at(j: int) -> tuple[str, str]:
        return raw[j] if 0 <= j < size else ("", "")

    while i < size:
        kind, word = raw[i]
        before, after = out[-1] if out else ("", ""), at(i + 1)
        if (kind, word) == ("op", "$") and after[1] in ("IF", "THEN", "ELSIF", "ELSE", "END"):
            # Conditional compilation: only the first branch is read.
            if after[1] == "IF":
                while i < size and not (raw[i] == ("op", "$") and at(i + 1)[1] == "THEN"):
                    i += 1
            skipping = after[1] in ("ELSIF", "ELSE")
            i += 2
            continue
        if skipping:
            i += 1
            continue
        if (kind, word) == ("op", "@") and before[0] in ("word", "quoted") and after[0] in ("word", "quoted"):
            parts, end = dotted(raw, i + 1)
            code.links[out[-1].start] = ".".join(parts)
            out[-1] = token(*before, out[-1], raw[end - 1])
            i = end
            continue
        if (kind, word) == ("op", "%") and before[0] in ("word", "quoted") and after[0] == "word":
            out[-1] = token("mark", f"{before[1]}%{after[1]}", out[-1], raw[i + 1])
            i += 2
            continue
        if (kind, word) == ("op", ":") and after[0] in ("word", "quoted", "number"):
            row = after[1] in ("NEW", "OLD")
            out.append(token("word" if row else "mark", ":" + after[1], raw[i], raw[i + 1]))
            i += 2
            continue
        if kind == "word" and before != ("op", ".") and after not in (("op", "."), ("op", "(")):
            value = word in VALUES and before != ("word", "AS")
            part = word in UNITS_OF_TIME and (before[0] == "string" or before == ("op", "(") and at(i - 2)[1] == "EXTRACT"
                                              or before[1] == "TO" and before[0] == "word")
            other = (word, after[1]) in {("DENSE_RANK", "FIRST"), ("DENSE_RANK", "LAST"), ("IGNORE", "NULLS"), ("RESPECT", "NULLS"),
                                         ("AT", "TIME"), ("TIME", "ZONE"), ("BOTH", "FROM"), ("LEADING", "FROM"), ("TRAILING", "FROM")}
            trims = word in ("BOTH", "LEADING", "TRAILING") and after[0] == "string"
            if value or part or other or trims or word == "ZONE" and before[1] == "TIME" or word == "TO" and before[0] == "mark":
                out.append(token("mark", word, raw[i], raw[i]))
                i += 1
                continue
        out.append(raw[i])
        i += 1
    return code


class Parser:
    def __init__(self, tokens: Tokens):
        self.tokens, self.at, self.number = tokens, 0, 0

    def word(self, *words: str, ahead: int = 0) -> bool:
        i = self.at + ahead
        return i < len(self.tokens) and self.tokens[i][0] == "word" and self.tokens[i][1] in words

    def op(self, text: str) -> bool:
        return self.at < len(self.tokens) and self.tokens[self.at] == ("op", text)

    def more(self) -> bool:
        return self.at < len(self.tokens)

    def until(self, *words: str) -> Tokens:
        """Everything before one of these words (or ops), outside brackets and CASE ... END."""
        start, depth, cases = self.at, 0, 0
        while self.more():
            one = self.tokens[self.at]
            if depth == 0 and cases == 0 and one[0] in ("word", "op") and one[1] in words:
                break
            if self.word("CASE"):
                cases += 1
            elif self.word("END") and cases:
                cases -= 1
            depth += self.op("(")
            depth = max(0, depth - self.op(")"))
            self.at += 1
        return self.tokens[start:self.at]

    def pass_semicolon(self) -> None:
        while self.more() and not self.op(";"):
            self.at += 1
        self.at += 1

    def units(self) -> tuple[list[Tokens], list[Unit]]:
        """The declarations up to BEGIN or END: plain ones, and procedures and functions."""
        declared, units = [], []
        while self.more() and not self.word("BEGIN", "END"):
            if self.word(*UNITS):
                unit = self.unit()
                if unit:
                    units.append(unit)
                continue
            start = self.at
            while self.more() and not self.op(";"):
                self.at += 1
            declared.append(self.tokens[start:self.at])
            self.at += 1
        return declared, units

    def unit(self) -> Unit | None:
        """One procedure or function. None when it is only announced."""
        first = self.tokens[self.at]
        self.at += 1
        if not self.more():
            return None
        parts, self.at = dotted(self.tokens, self.at)
        unit = Unit(first[1], parts[-1], first.start)
        if self.op("("):
            end = closing(self.tokens, self.at)
            unit.params = self.tokens[self.at + 1:end]
            self.at = end + 1
        self.until("IS", "AS", ";")
        if self.op(";") or not self.more():
            self.at += 1
            return None
        self.at += 1
        if self.word("LANGUAGE", "EXTERNAL", "MLE"):
            self.pass_semicolon()
            return None
        unit.declared, unit.inner = self.units()
        self.block(unit.body, ())
        unit.end = self.tokens[min(self.at, len(self.tokens)) - 1].end
        return unit

    def block(self, out: list[Statement], context: tuple) -> None:
        """BEGIN ... EXCEPTION ... END name ;"""
        if self.word("BEGIN"):
            self.at += 1
        self.statements(out, context)
        if self.word("EXCEPTION"):
            self.at += 1
            while self.word("WHEN"):
                self.at += 1
                names = self.until("THEN")
                self.at += 1
                self.number += 1
                self.statements(out, (*context, ("error", self.number, 0, names)))
        self.pass_semicolon()

    def statements(self, out: list[Statement], context: tuple) -> None:
        while self.more() and not self.word(*STOP):
            before = self.at
            self.statement(out, context)
            self.at = max(self.at, before + 1)

    def statement(self, out: list[Statement], context: tuple) -> None:
        if self.op("<"):  # <<label>>
            while self.more() and not self.op(">"):
                self.at += 1
            self.at += 2
        elif self.word("DECLARE"):
            self.at += 1
            out += [Statement(d, context) for d in self.units()[0]]
            self.block(out, context)
        elif self.word("BEGIN"):
            self.block(out, context)
        elif self.word("IF", "CASE"):
            self.branches(out, context)
        elif self.word("LOOP", "WHILE", "FOR"):
            self.loop(out, context)
        elif self.word("FORALL"):
            head = self.until(*DML, ";")
            out.append(Statement(self.until(";"), (*context, ("loop", self.next(), 0, head))))
            self.at += 1
        else:
            tokens = self.until(";")
            self.at += 1
            if tokens:
                out.append(Statement(tokens, context))

    def next(self) -> int:
        self.number += 1
        return self.number

    def branches(self, out: list[Statement], context: tuple) -> None:
        number, branch, plain = self.next(), 0, self.word("IF")
        self.at += 1
        about = [] if plain else self.until("WHEN")
        self.at += not plain
        while self.more():
            words = self.until("THEN")
            self.at += 1
            self.statements(out, (*context, ("if", number, branch, [*about, *([] if plain or not about else [Made(("op", "="))]), *words])))
            branch += 1
            if self.word("ELSIF", "WHEN"):
                self.at += 1
                continue
            if self.word("ELSE"):
                self.at += 1
                self.statements(out, (*context, ("else", number, branch, [])))
            break
        self.pass_semicolon()

    def loop(self, out: list[Statement], context: tuple) -> None:
        number, words, first = self.next(), [], self.tokens[self.at][1]
        if first == "FOR":
            record = self.tokens[self.at + 1][1] if self.at + 1 < len(self.tokens) else ""
            start = self.at
            self.until("IN")
            self.at += 1
            source = self.until("LOOP")
            words = self.tokens[start:self.at]
            if source:
                out.append(Statement(source, context, loop=record))
        elif first == "WHILE":
            words = self.until("LOOP")
        self.at += 1
        self.statements(out, (*context, ("loop", number, 0, words)))
        self.pass_semicolon()


def read_units(kind: str, code: Code) -> tuple[list[Tokens], list[Unit]]:
    """What a stored object holds: its shared declarations, and its procedures and functions."""
    parser, tokens = Parser(code.tokens), code.tokens
    if kind != "PACKAGE":
        parser.until(*UNITS)
        unit = parser.unit() if parser.more() else None
        return [], [unit] if unit else []
    declared, units = [], []
    for i, one in enumerate(tokens):
        if one != ("word", "PACKAGE") or i and tokens[i - 1][1] not in ("REPLACE", "CREATE", "EDITIONABLE", "NONEDITIONABLE", ";", "/"):
            continue
        parser.at = i
        parser.until("IS", "AS")
        parser.at += 1
        more, found = parser.units()
        declared += more
        units += found
        if parser.word("BEGIN"):
            start = Unit("PROCEDURE", "(khởi tạo)", tokens[parser.at].start)
            parser.block(start.body, ())
            start.end = tokens[min(parser.at, len(tokens)) - 1].end
            units.append(start)
    return declared, units
