"""Local page for the `ui` command. Listens on 127.0.0.1 only."""
from __future__ import annotations

import json
import os
import re
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath

from .builder import build
from .guide import SUFFIX
from .loader import SQL_SUFFIXES
from .models import InputError
from .render import to_json, viewer_page

MAX_BODY = 500 * 1024 * 1024
CSV_NAMES = {"columns.csv", "keys.csv", "views.csv", "source.csv", "decisions.csv"}


def page_data(folder: Path | None) -> dict:
    empty = {"tables": [], "relations": [], "objects": [], "warnings": [], "live": True}
    if folder is None:
        return empty
    try:
        return {**to_json(build(folder), source=True), "live": True}
    except (InputError, OSError) as error:
        return {**empty, "error": str(error)}


def clean_path(name: str) -> PurePosixPath | None:
    """Path inside the chosen folder, or None for files that are not used."""
    parts = PurePosixPath(name).parts[1:]
    if not parts or len(parts) > 12 or any(p in ("..", ".") or re.search(r'[\\/:*?"<>|\x00-\x1f]', p) for p in parts):
        return None
    path = PurePosixPath(*parts)
    if path.name.lower() in CSV_NAMES:
        return path.with_name(path.name.lower())
    if path.name.lower().endswith(SUFFIX):
        return path.with_name(path.name[:-len(SUFFIX)] + SUFFIX)
    return path.with_suffix(path.suffix.lower()) if path.suffix.lower() in SQL_SUFFIXES else None


def build_upload(body: bytes) -> dict:
    """Body: 4-byte length, JSON list of {path, size}, then the file contents in that order."""
    try:
        start = 4 + int.from_bytes(body[:4], "big")
        files = [(str(f["path"]), int(f["size"])) for f in json.loads(body[4:start])]
    except (ValueError, KeyError, TypeError) as error:
        raise InputError("Dữ liệu gửi lên không đúng dạng.") from error
    if any(size < 0 for _, size in files) or start + sum(size for _, size in files) != len(body):
        raise InputError("Dữ liệu gửi lên bị thiếu.")
    with tempfile.TemporaryDirectory(prefix="oragraph-") as tmp:
        folder = Path(tmp)
        for name, size in files:
            path = clean_path(name)
            if path:
                target = folder / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body[start:start + size])
            start += size
        try:
            return {**to_json(build(folder), source=True), "live": True}
        except InputError as error:
            raise InputError(str(error).replace(str(folder), "thư mục đã chọn")) from error


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "oragraph", ""

    def log_message(self, *args) -> None:
        pass

    def reply(self, code: int, body: str, kind: str = "application/json") -> None:
        raw = body.encode("utf-8")
        self.send_response(code)
        for name, value in {
            "Content-Type": f"{kind}; charset=utf-8", "Content-Length": str(len(raw)), "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
        }.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    def fail(self, code: int, message: str) -> None:
        self.close_connection = True
        self.reply(code, json.dumps({"error": message}, ensure_ascii=False))

    def allowed(self) -> bool:
        """Refuse other websites, including names that resolve to 127.0.0.1."""
        hosts = {f"{name}:{self.server.server_port}" for name in ("127.0.0.1", "localhost")}
        origin = self.headers.get("Origin")
        needs_origin = self.command == "POST"
        return self.headers.get("Host") in hosts and (
            origin in {f"http://{h}" for h in hosts} if origin or needs_origin else True)

    def do_GET(self) -> None:
        if not self.allowed():
            return self.fail(403, "Không được phép.")
        if self.path != "/":
            return self.fail(404, "Không có trang này.")
        self.reply(200, viewer_page(page_data(self.server.folder), live=True), "text/html")

    def do_POST(self) -> None:
        if not self.allowed():
            return self.fail(403, "Không được phép.")
        if self.path != "/api/build":
            return self.fail(404, "Không có trang này.")
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > MAX_BODY:
            return self.fail(413, "File quá lớn. Dùng lệnh build thay cho nút Import.")
        try:
            self.reply(200, json.dumps(build_upload(self.rfile.read(int(length))), ensure_ascii=False))
        except (InputError, OSError) as error:
            self.fail(400, str(error))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # on Windows this would let two programs share the port

    def __init__(self, folder: Path | None, port: int = 0, handler: type = Handler):
        super().__init__(("127.0.0.1", port), handler)
        self.folder = folder
        self.url = f"http://127.0.0.1:{self.server_port}/"
