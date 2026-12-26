"""The page of the `lookup` command: the step viewer over folders of code from Oracle, dbt, JupyterLab and Hadoop. 127.0.0.1 only."""
from __future__ import annotations

import json
import re
import threading
from collections import OrderedDict
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .catalog import Catalog
from .explain import explain
from .models import InputError
from .picture import Picture
from .render import viewer_page
from .server import Handler, Server

HOME = Path.home() / ".oragraph" / "folders.txt"


def remember(folders: list[Path]) -> None:
    """Only the paths are kept, so that the next command does not need them."""
    HOME.parent.mkdir(exist_ok=True)
    HOME.write_text("\n".join(str(f.resolve()) for f in folders) + "\n", encoding="utf-8")


def remembered() -> list[Path]:
    if not HOME.exists():
        raise InputError("Chưa biết đọc thư mục nào. Hãy ghi tên thư mục sau lệnh, ví dụ: lookup oracle_source jupyterlab_source")
    return [Path(line) for line in HOME.read_text(encoding="utf-8").splitlines() if line.strip()]


class LookupHandler(Handler):
    def do_GET(self) -> None:
        if not self.allowed():
            return self.fail(403, "Không được phép.")
        parts = urlsplit(self.path)
        asked = {k: v[0] for k, v in parse_qs(parts.query).items()}
        server: LookupServer = self.server
        try:
            if parts.path == "/":
                return self.reply(200, server.page(asked.get("t", ""), asked.get("v", "")), "text/html")
            if parts.path == "/api/search":
                return self.reply(200, json.dumps(server.catalog.search(asked.get("q", ""), 60, asked.get("in", "")), ensure_ascii=False))
            if parts.path == "/api/columns":
                return self.reply(200, json.dumps(server.catalog.column_names(asked.get("q", ""))))
            if parts.path == "/api/holders":
                return self.reply(200, json.dumps(server.catalog.holders(asked.get("name", "")), ensure_ascii=False))
            if parts.path == "/api/explain":
                return self.reply(200, json.dumps({"text": server.explain(asked.get("id", ""))}, ensure_ascii=False))
            self.fail(404, "Không có trang này.")
        except (InputError, OSError) as error:
            self.fail(400, str(error))

    def do_POST(self) -> None:
        if not self.allowed():
            return self.fail(403, "Không được phép.")
        if self.path != "/api/reload":
            return self.fail(404, "Không có trang này.")
        try:
            self.server.load()
            self.reply(200, "{}")
        except (InputError, OSError) as error:
            self.fail(400, str(error))


class LookupServer(Server):
    def __init__(self, folders: list[Path], port: int = 0):
        super().__init__(None, port, LookupHandler)
        self.folders, self.lock = folders, threading.Lock()
        self.load()

    def load(self) -> None:
        catalog = Catalog(self.folders)
        with self.lock:
            self.catalog, self.pages = catalog, OrderedDict()

    def key(self, name: str) -> str:
        """What a person typed, or an id of the viewer, as an id of the catalog."""
        kind, _, rest = name.partition(".")
        known = [f"hadoop:{rest}"] if kind in ("DBT", "HADOOP") else [f"oracle:{name}"]
        return next((k for k in known if k in self.catalog.tables), None) or self.catalog.resolve(rest if kind in ("DBT", "HADOOP") else name)

    def page(self, name: str, versus: str = "") -> str:
        """Reading the steps takes a moment for a long package, so the last few pages are kept. versus: a second table, to compare with."""
        with self.lock:
            missing = ""
            try:
                start, other = self.key(name) if name else "", self.key(versus) if versus else ""
            except InputError as error:
                start, other, missing = "", "", str(error)
            asked = (start, other)
            if asked not in self.pages:
                self.pages[asked] = viewer_page(self.picture(start, other).json(), live=True)
                while len(self.pages) > 6:
                    self.pages.popitem(last=False)
            self.pages.move_to_end(asked)
            page = self.pages[asked]
        return page.replace('"lookup":{', f'"lookup":{{"missing":{json.dumps(missing, ensure_ascii=False)},'.replace("<", "\\u003c"), 1) if missing else page

    def picture(self, start: str, versus: str = "") -> Picture:
        """With too much code for one picture, the first page shows one table as an example."""
        if start:
            return Picture(self.catalog, start, versus=versus)
        whole = Picture(self.catalog)
        example = "" if whole.whole else self.catalog.example()
        return Picture(self.catalog, example, front=True) if example else whole

    def explain(self, node: str) -> str:
        """node is an id of the viewer, such as OWNER.TABLE, DBT.MODEL or HADOOP.SCHEMA.TABLE."""
        kind, _, rest = node.partition(".")
        known = node in self.catalog.programs or re.match(r"[A-Z]+:|file:", node)
        return explain(self.catalog, node if known else {"DBT": f"hadoop:{rest}", "HADOOP": f"hadoop:{rest}"}.get(kind, f"oracle:{node}"))
