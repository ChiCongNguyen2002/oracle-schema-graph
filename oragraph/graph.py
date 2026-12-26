"""Questions about a built schema.json: find a table, its neighbours, a join path."""
from __future__ import annotations

import heapq
from collections import defaultdict

from .models import COST, CROSS, GUESS, InputError


def pick_table(data: dict, name: str) -> str:
    ids = [t["id"] for t in data["tables"]]
    wanted = name.upper()
    matches = [i for i in ids if i.upper() == wanted] or [i for i in ids if i.upper().endswith("." + wanted)]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise InputError(f"{name} có ở nhiều nơi: {', '.join(matches)}. Ghi rõ tên đầy đủ.")
    raise InputError(f"Không thấy bảng {name}.")


def find_path(data: dict, start: str, goal: str) -> list[dict] | None:
    edges = defaultdict(list)
    for r in data["relations"]:
        edges[r["child"]].append((r["parent"], r))
        edges[r["parent"]].append((r["child"], r))
    queue, best, count = [(0.0, 0, start, [])], {}, 0
    while queue:
        cost, _, node, path = heapq.heappop(queue)
        if node == goal:
            return path
        if node in best:
            continue
        best[node] = cost
        for other, r in edges[node]:
            if other not in best:
                count += 1
                heapq.heappush(queue, (cost + COST[r["kind"]] + (3 if CROSS in r["note"] else 0), count, other, [*path, r]))
    return None


def neighbourhood(data: dict, start: str, depth: int, guesses: bool = True) -> list[tuple[int, str, str, dict]]:
    """Breadth-first list of (level, from table, to table, relation). Each table is reached once."""
    edges = defaultdict(list)
    for r in data["relations"]:
        if guesses or r["kind"] != GUESS:
            edges[r["child"]].append((r["parent"], r))
            edges[r["parent"]].append((r["child"], r))
    seen, layer, found = {start}, [start], []
    for level in range(1, depth + 1):
        following = []
        for node in layer:
            for other, r in edges[node]:
                if other not in seen:
                    seen.add(other)
                    following.append(other)
                    found.append((level, node, other, r))
        layer = following
    return found
