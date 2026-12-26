"""Guess missing relations from column names."""
from __future__ import annotations

from collections import defaultdict

from .models import GUESS, SQL, Relation, Table

GENERIC = {"ID", "CODE", "NAME", "TYPE", "STATUS", "KEY", "NO", "SEQ", "VALUE", "DATE"}


def type_family(data_type: str) -> str:
    base = data_type.upper().split("(")[0].strip()
    if base in ("NUMBER", "INTEGER", "FLOAT", "DECIMAL"):
        return "number"
    if "CHAR" in base:
        return "text"
    return base


def singular(name: str) -> str:
    if name.endswith("IES"):
        return name[:-3] + "Y"
    if name.endswith(("SSES", "XES", "CHES", "SHES")):
        return name[:-2]
    return name[:-1] if name.endswith("S") and not name.endswith("SS") else name


def table_stems(name: str) -> set[str]:
    stems = {name}
    prefix, _, rest = name.partition("_")
    if rest and len(prefix) <= 4:
        stems.add(rest)
    return {singular(s) for s in stems}


def guess_relations(tables: dict[str, Table], known: list[Relation],
                    copies: set[frozenset[str]] | None = None) -> tuple[list[Relation], list[Relation]]:
    """Return (single-candidate guesses, ambiguous guesses).

    With copies given, link only tables in different databases, never between two copies.
    """
    linked = {(r.child, a) for r in known for a, _ in r.pairs}
    linked |= {(r.parent, b) for r in known if r.kind == SQL for _, b in r.pairs}
    targets: dict[str, list[tuple[Table, bool]]] = defaultdict(list)
    for table in tables.values():
        if len(table.pk) != 1:
            continue
        key = table.pk[0]
        stems = table_stems(table.name)
        if key not in GENERIC:
            targets[key].append((table, any(key.startswith(s) for s in stems)))
        else:
            for stem in stems:
                targets[f"{stem}_{key}"].append((table, True))
    sure, ambiguous = [], []
    for table in tables.values():
        if table.kind == "VIEW":
            continue
        for column in table.columns.values():
            if (table.id, column.name) in linked:
                continue
            found = []
            for parent, strong in targets.get(column.name, []):
                if copies is not None and (parent.db == table.db or frozenset((parent.db, table.db)) in copies):
                    continue
                key = parent.columns.get(parent.pk[0])
                if parent.id != table.id and key and type_family(key.type) == type_family(column.type):
                    found.append((parent, strong))
            if table.pk == (column.name,):
                # A shared primary key is only a link towards the table named after it.
                own = any(column.name.startswith(s) for s in table_stems(table.name))
                exact = any(column.name.startswith(s + "_") for s in table_stems(table.name))
                found = [] if own and exact else [f for f in found if f[1]]
            best = [f for f in found if f[1]] or found
            same_owner = [f for f in best if f[0].owner == table.owner]
            best = same_owner or best
            for parent, _ in best:
                relation = Relation(table.id, parent.id, ((column.name, parent.pk[0]),), GUESS, {"trùng tên và kiểu cột"})
                if len(best) == 1:
                    sure.append(relation)
                else:
                    relation.note = f"mơ hồ: {len(best)} bảng cùng khớp"
                    ambiguous.append(relation)
    return sure, ambiguous


def find_copies(databases: list[dict[str, Table]]) -> set[frozenset[str]]:
    """Pairs of databases that look like the same system, e.g. DEV and PROD."""
    names = [(next(iter(d.values())).db, {t.name for t in d.values()}) for d in databases]
    copies = set()
    for i, (a, a_names) in enumerate(names):
        for b, b_names in names[i + 1:]:
            shared = len(a_names & b_names)
            if shared >= 3 and shared * 2 > min(len(a_names), len(b_names)):
                copies.add(frozenset((a, b)))
    return copies
