"""Optional story of a dbt model: <model>.guide.json next to <model>.sql, written by a person."""
from __future__ import annotations

import hashlib
import json

SUFFIX = ".guide.json"


def text(value) -> str:
    if not isinstance(value, str):
        raise ValueError("chỗ cần chữ lại không phải chữ")
    return value


def view(raw: dict) -> dict:
    """A small example table."""
    columns = [text(c) for c in raw["columns"]]
    rows = [[None if cell is None else str(cell) for cell in row] for row in raw["rows"]]
    if any(len(row) != len(columns) for row in rows):
        raise ValueError(f"bảng ví dụ {raw['name']} có dòng thừa hoặc thiếu ô")
    return {"name": text(raw["name"]), "columns": columns, "rows": rows, "more": text(raw.get("more", "")),
            "gone": [int(i) for i in raw.get("gone", [])], "hot": [int(i) for i in raw.get("hot", [])]}


def part(raw: dict) -> dict:
    return {"title": text(raw["title"]), "text": text(raw["text"]), "note": text(raw.get("note", "")),
            "before": [view(v) for v in raw.get("before", [])], "after": view(raw["after"]) if raw.get("after") else None}


def read_guide(content: str, steps: list[str], sql: str) -> dict:
    """Check the file fully, so that the page can trust it. Raise ValueError when it does not fit the model."""
    try:
        raw = json.loads(content)
        chapters = [{**part(c), "steps": [text(s) for s in c["steps"]]} for c in raw.get("chapters", [])]
        guide = {
            "short": text(raw.get("short", "")), "title": text(raw["title"]), "summary": text(raw["summary"]),
            "status": text(raw.get("status", "")),
            "row": text(raw.get("row", "")), "result": view(raw["result"]) if raw.get("result") else None,
            "labels": {text(k).lower(): text(v) for k, v in raw.get("labels", {}).items()},
            "notes": [{"title": text(n["title"]), "text": text(n["text"])} for n in raw.get("notes", [])],
            "chapters": chapters, "steps": {name: part(s) for name, s in raw.get("steps", {}).items()},
        }
    except json.JSONDecodeError as error:
        raise ValueError(f"không phải JSON đúng dạng, dòng {error.lineno}") from error
    except KeyError as error:
        raise ValueError(f"thiếu mục {error}") from error
    except (TypeError, AttributeError) as error:
        raise ValueError("sai cấu trúc") from error
    told = [name for c in chapters for name in c["steps"]]
    unknown = sorted(set(guide["steps"]) - set(steps))
    if unknown:
        raise ValueError("không có bước này trong SQL: " + ", ".join(unknown[:5]))
    if chapters and sorted(told) != sorted(steps):
        wrong = sorted(set(told) ^ set(steps)) or sorted({n for n in told if told.count(n) > 1})
        raise ValueError("các chặng không khớp với các bước trong SQL: " + ", ".join(wrong[:5]))
    if not all(c["steps"] for c in chapters):
        raise ValueError("có chặng không có bước nào")
    written = raw.get("sql_sha256")
    guide["stale"] = bool(written) and written != hashlib.sha256(" ".join(sql.split()).encode()).hexdigest()
    return guide
