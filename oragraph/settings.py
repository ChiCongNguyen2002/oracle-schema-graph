"""Table names that a Python file takes from a settings file: .json, .yaml, .ini, .env, .toml. Everything else in those files is dropped at once."""
from __future__ import annotations

import configparser
import json
import re
from pathlib import Path

SUFFIXES = {".json", ".yaml", ".yml", ".ini", ".cfg", ".conf", ".env", ".toml", ".properties"}
MAX_SIZE = 1024 * 1024
SECRET = re.compile(r"pass|pwd|secret|token|(?:^|_)(?:pw|key|user|username|usr|uid|login|account|cred\w*|auth|host|url|dsn|sid|email)(?:_|$)", re.I)
TABLE = re.compile(r"[A-Za-z_][\w$#]*(?:\.[A-Za-z_][\w$#]*){0,3}")
QUERY = re.compile(r"\s*(?:SELECT|WITH|INSERT|MERGE)\b[\s\S]+", re.I)


def is_settings(path: Path) -> bool:
    return path.suffix.lower() in SUFFIXES or path.name.lower() == ".env" or path.name.lower().startswith(".env.")


def pairs(text: str, suffix: str) -> list[tuple[tuple[str, ...], str]]:
    """Every value with the keys that lead to it."""
    if suffix == ".json":
        return flat(json.loads(text))
    if suffix in (".yaml", ".yml"):
        return yaml(text)
    if suffix == ".toml" or suffix in (".ini", ".cfg", ".conf"):
        try:
            reader = configparser.RawConfigParser(strict=False, allow_no_value=True, inline_comment_prefixes=("#",))
            reader.read_string(text)
            found = [((section, key), value or "") for section in reader.sections() for key, value in reader.items(section)]
            return [((*k[0].split("."), k[1]), v.strip().strip("\"'")) for k, v in found]
        except configparser.Error:
            pass
    found = []
    for line in text.splitlines():
        match = re.match(r"\s*(?:export\s+)?([\w.\-]+)\s*[=:]\s*(.*?)\s*$", line)
        if match and not line.lstrip().startswith("#"):
            found.append(((match[1],), match[2].strip("\"'")))
    return found


def flat(value, keys: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], str]]:
    if isinstance(value, dict):
        return [x for k, v in value.items() for x in flat(v, (*keys, str(k)))]
    if isinstance(value, list):
        return [x for i, v in enumerate(value) for x in flat(v, (*keys, str(i)))]
    return [(keys, value)] if isinstance(value, str) else []


def yaml(text: str) -> list[tuple[tuple[str, ...], str]]:
    """The plain part of YAML: keys inside keys, one value on a line."""
    found, stack = [], []
    for line in text.splitlines():
        match = re.match(r"( *)(?:- +)?([\w.\-]+|\"[^\"]+\"|'[^']+'):(?:\s+(.*?))?\s*$", line)
        if not match or line.lstrip().startswith("#"):
            continue
        depth, key = len(match[1]), match[2].strip("\"'")
        while stack and stack[-1][0] >= depth:
            stack.pop()
        value = re.sub(r"\s+#.*$", "", match[3] or "").strip("\"'")
        if value:
            found.append(((*[k for _, k in stack], key), value))
        else:
            stack.append((depth, key))
    return found


def read_settings(path: Path) -> dict[tuple[str, ...], str]:
    """Only values that can be a table name or a query, and never those under a key that sounds like a login."""
    if path.stat().st_size > MAX_SIZE:
        return {}
    suffix = path.suffix.lower() if path.suffix.lower() in SUFFIXES else ".env"
    try:
        found = pairs(path.read_text(encoding="utf-8-sig", errors="replace"), suffix)
    except (ValueError, RecursionError):
        return {}
    return {tuple(k.lower() for k in keys): value for keys, value in found
            if keys and not any(SECRET.search(k) for k in keys[-1:]) and (TABLE.fullmatch(value) or QUERY.fullmatch(value))}
