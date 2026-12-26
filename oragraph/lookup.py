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
                return self.reply(200, server.page(asked.get("t", "")), "text/html")
            if parts.path == "/api/search":
                return self.reply(200, json.dumps(server.catalog.search(asked.get("q", ""), 60, asked.get("in", "")), ensure_ascii=False))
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

    def page(self, name: str) -> str:
        """Reading the steps takes a moment for a long package, so the last few pages are kept."""
        with self.lock:
            missing = ""
            try:
                start = self.catalog.resolve(name) if name else ""
            except InputError as error:
                start, missing = "", str(error)
            if start not in self.pages:
                self.pages[start] = viewer_page(self.picture(start).json(), live=True)
                while len(self.pages) > 6:
                    self.pages.popitem(last=False)
            self.pages.move_to_end(start)
            page = self.pages[start]
        return page.replace('"lookup":{', f'"lookup":{{"missing":{json.dumps(missing, ensure_ascii=False)},'.replace("<", "\\u003c"), 1) if missing else page

    def picture(self, start: str) -> Picture:
        """With too much code for one picture, the first page shows one table as an example."""
        if start:
            return Picture(self.catalog, start)
        whole = Picture(self.catalog)
        example = "" if whole.whole else self.catalog.example()
        return Picture(self.catalog, example, front=True) if example else whole

    def explain(self, node: str) -> str:
        """node is an id of the viewer, such as OWNER.TABLE, DBT.MODEL or HADOOP.SCHEMA.TABLE."""
        kind, _, rest = node.partition(".")
        known = node in self.catalog.programs or re.match(r"[A-Z]+:|file:", node)
        return explain(self.catalog, node if known else {"DBT": f"hadoop:{rest}", "HADOOP": f"hadoop:{rest}"}.get(kind, f"oracle:{node}"))
