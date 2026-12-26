"""What Python files take from each other: functions that load tables, names in config.py, settings files and .sql files."""
from __future__ import annotations

import ast
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .loader import read_text
from .scan import PythonReader, Shared, read_python
from .settings import is_settings, read_settings

IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+([.\w]+)[ \t]+import[ \t]+\(?([^\n#]*)|import[ \t]+([\w., \t]+))", re.M)
RUN = re.compile(r"^[ \t]*%run[ \t]+[\"']?([^\s\"']+)", re.M)
OPENED = re.compile(r"[\w\-./\\]*?([\w\-.]*\.(?:json|ya?ml|ini|cfg|conf|env|toml|properties|sql))\b", re.I)
MAX_DEPTH = 5


@dataclass
class Script:
    path: Path
    shown: str
    name: str
    kind: str
    text: str


def nearest(options: list, home: Path, tail: tuple[str, ...] = ()):
    """The file that fits the written path best, then the one closest to the file that asks."""
    def worth(option) -> tuple[int, int]:
        parts = [re.sub(r"\.(?:py|ipynb)(?:\.txt)?$", "", p, flags=re.I).lower() for p in option.parts]
        fits = 0
        while fits < len(tail) and fits < len(parts) and parts[-1 - fits] == tail[-1 - fits].lower():
            fits += 1
        near = 0
        for a, b in zip(option.parent.parts, home.parts):
            if a != b:
                break
            near += 1
        return fits, 2 * near - len(option.parent.parts)
    return max(options, key=worth) if options else None


class Links:
    def __init__(self, scripts: list[Script], beside: list[Path]):
        self.modules: dict[str, list[Path]] = defaultdict(list)
        self.beside: dict[str, list[Path]] = defaultdict(list)
        self.scripts = {s.path: s for s in scripts}
        for s in scripts:
            stem = Path(s.name).stem.lower()
            self.modules[s.path.parent.name.lower() if stem == "__init__" else stem].append(s.path)
        for path in beside:
            self.beside[path.name.lower()].append(path)
        self.read: dict[Path, tuple[PythonReader, set[str]]] = {}
        self.settings: dict[Path, dict[tuple[str, ...], str]] = {}

    def wanted(self, script: Script) -> list[tuple[Path, set[str] | None]]:
        """Files this one takes from: the file and the names, None for all of them."""
        found = []
        for match in IMPORT.finditer(script.text):
            if match[3]:
                asked = [(tuple(p for p in part.split()[0].split(".") if p), None) for part in match[3].split(",") if part.split()]
            else:
                names = match[2]
                if "(" in match[0] and ")" not in names:  # a list over several lines
                    names += script.text[match.end():match.end() + 2000].partition(")")[0]
                names = [n.split()[0] for n in re.sub(r"[()\\]|#[^\n]*", " ", names).replace("\n", ",").split(",") if n.split()]
                place = tuple(p for p in match[1].split(".") if p)
                asked = [((*place, n), None) for n in names if n.lower() in self.modules] + ([(place, None if "*" in names else set(names))] if place else [])
            for tail, names in asked:
                path = nearest([p for p in self.modules.get(tail[-1].lower(), []) if p != script.path], script.path.parent, tail) if tail else None
                if path:
                    found.append((path, names))
        for match in RUN.finditer(script.text):
            tail = tuple(Path(match[1]).with_suffix("").parts)
            path = nearest([p for p in self.modules.get(tail[-1].lower(), []) if p != script.path], script.path.parent, tail[-1:]) if tail else None
            if path:
                found.append((path, None))
        return found

    def opened(self, script: Script) -> tuple[dict[tuple[str, ...], list[str]], dict[str, str]]:
        """Settings and SQL files whose name is written in the code."""
        names = {m[1].lower() for m in OPENED.finditer(script.text)}
        if re.search(r"\benviron\b|\bgetenv\b|dotenv", script.text):
            names.add(".env")
        settings, files = defaultdict(list), {}
        for name in sorted(names):
            path = nearest(self.beside.get(name, []), script.path.parent)
            if path is None:
                continue
            if is_settings(path):
                if path not in self.settings:
                    self.settings[path] = read_settings(path)
                for keys, value in self.settings[path].items():
                    settings[keys].append(value)
            else:
                files[name] = read_text(path)
        return dict(settings), files

    def share(self, script: Script, depth: int = 0) -> Shared | None:
        shared = Shared()
        shared.settings, shared.files = self.opened(script)
        for path, names in self.wanted(script) if depth < MAX_DEPTH else []:
            reader, top = self.reader(self.scripts[path], depth + 1)
            fits = lambda n, names=names: names is None or n in names
            for name, texts in reader.values.items():
                if fits(name) and name in top and texts:
                    shared.values.setdefault(name, [(text, 0) for text, _ in texts])
            shared.dicts.update({n: d for n, d in reader.dicts.items() if fits(n) and n in top})
            # A class is imported by its own name, its functions are called by theirs.
            classes = {n.name: [f.name for f in n.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))] for tree, _ in reader.trees for n in tree.body if isinstance(n, ast.ClassDef)}
            methods = {m for c, inner in classes.items() if fits(c) for m in inner}
            inside = {m for inner in classes.values() for m in inner}
            take = lambda n: n in methods or n not in inside and fits(n)
            shared.wrappers.update({n: w for n, w in reader.wrappers.items() if take(n)})
            shared.functions.update({n: f for n, f in reader.functions.items() if take(n)})
        return shared if any((shared.values, shared.dicts, shared.wrappers, shared.functions, shared.settings, shared.files)) else None

    def reader(self, script: Script, depth: int) -> tuple[PythonReader, set[str]]:
        if script.path not in self.read:
            self.read[script.path] = (PythonReader(), set())  # two files that import each other
            reader = read_python(script.text, self.share(script, depth))
            top = {t.id for tree, _ in reader.trees for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign)) for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
            self.read[script.path] = (reader, top)
        return self.read[script.path]


def share(scripts: list[Script], beside: list[Path]) -> list[tuple[Script, Shared]]:
    links = Links(scripts, beside)
    found = []
    for script in scripts:
        shared = links.share(script)
        if shared:
            found.append((script, shared))
    return found
