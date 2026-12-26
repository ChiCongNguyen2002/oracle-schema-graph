"""Data structures shared by every step."""
from __future__ import annotations

from dataclasses import dataclass, field

FK, SQL, CONFIRMED, GUESS, FLOW = "fk", "sql", "confirmed", "guess", "flow"
LABEL = {
    FK: "khoá ngoại trong Oracle",
    SQL: "thấy trong lệnh JOIN",
    CONFIRMED: "người đã xác nhận",
    GUESS: "ĐOÁN theo tên cột, chưa xác nhận",
    FLOW: "model dbt lấy cột từ bảng này",
}
COST = {FK: 1.0, CONFIRMED: 1.0, SQL: 1.3, GUESS: 4.0, FLOW: 3.0}
CROSS = "khác database, không join trực tiếp được"
LINKED = "khác database, nối qua db link"


class InputError(Exception):
    pass


@dataclass
class Column:
    name: str
    type: str
    nullable: bool
    comment: str


@dataclass
class Table:
    owner: str
    name: str
    kind: str = "TABLE"
    columns: dict[str, Column] = field(default_factory=dict)
    pk: tuple[str, ...] = ()
    uniques: list[tuple[str, ...]] = field(default_factory=list)
    db: str = ""

    @property
    def id(self) -> str:
        return ".".join(part for part in (self.db, self.owner, self.name) if part)


@dataclass
class Relation:
    child: str
    parent: str
    pairs: tuple[tuple[str, str], ...]
    kind: str
    evidence: set[str] = field(default_factory=set)
    note: str = ""

    @property
    def key(self):
        forward = (self.child, self.parent, tuple(sorted(self.pairs)), *([FLOW] if self.kind == FLOW else []))
        backward = (self.parent, self.child, tuple(sorted((b, a) for a, b in self.pairs)))
        return forward if self.kind == FLOW else min(forward, backward)

    @property
    def on(self) -> str:
        return " AND ".join(f"{self.child}.{a} = {self.parent}.{b}" for a, b in self.pairs)


@dataclass
class DbObject:
    """A view, procedure, package, trigger, sequence and so on."""
    owner: str
    name: str
    kind: str
    text: str = ""
    db: str = ""
    reads: set[str] = field(default_factory=set)
    writes: set[str] = field(default_factory=set)
    calls: set[str] = field(default_factory=set)

    @property
    def path(self) -> str:
        return ".".join(part for part in (self.db, self.owner, self.name) if part)

    @property
    def id(self) -> str:
        return f"{self.kind}:{self.path}"


@dataclass
class Model:
    tables: dict[str, Table]
    relations: list[Relation]
    review: list[Relation]
    warnings: list[str]
    objects: list[DbObject] = field(default_factory=list)
    pipelines: list[dict] = field(default_factory=list)  # steps of each dbt model, with code


def pairs_text(pairs) -> str:
    return " & ".join(f"{a}={b}" for a, b in pairs)
