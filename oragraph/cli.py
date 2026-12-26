"""Command line interface."""
from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from . import __version__
from .builder import build
from .catalog import Catalog
from .explain import explain
from .graph import find_path, neighbourhood, pick_table
from .lookup import LookupServer, remember, remembered
from .models import CROSS, GUESS, LABEL, InputError
from .queries import write_queries
from .render import mermaid_text, tree_text, write_output
from .server import Server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="oragraph",
        description="Sơ đồ liên kết bảng Oracle, tạo từ file CSV. Không kết nối database, không gửi gì ra ngoài.",
    )
    parser.add_argument("--version", action="version", version=f"oragraph {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    q = commands.add_parser("queries", help="tạo file SQL đã điền tên schema để chạy trong SQL Developer")
    q.add_argument("schemas", nargs="*", metavar="SCHEMA", help="bỏ trống thì lấy mọi schema tài khoản xem được")
    q.add_argument("-o", "--out", type=Path, default=Path("queries"))
    q.add_argument("--dba", action="store_true", help="dùng bảng DBA_ thay cho ALL_, khi tài khoản có quyền xem danh mục nhưng không thấy trong ALL_")
    q.set_defaults(run=run_queries)

    b = commands.add_parser("build", help="đọc CSV và tạo sơ đồ")
    b.add_argument("input", type=Path)
    b.add_argument("-o", "--out", type=Path, default=Path("out"))
    b.add_argument("--open", action="store_true", help="mở sơ đồ bằng trình duyệt")
    b.set_defaults(run=run_build)

    u = commands.add_parser("ui", help="mở giao diện để nạp thư mục CSV, chỉ chạy trên máy này")
    u.add_argument("input", type=Path, nargs="?", help="thư mục CSV mở sẵn")
    u.add_argument("--port", type=int, default=0, help="mặc định tự chọn cổng trống")
    u.add_argument("--no-open", action="store_true", help="không tự mở trình duyệt")
    u.set_defaults(run=run_ui)

    k = commands.add_parser("lookup", help="tra cứu: gõ một bảng, xem nó đi từ đâu tới đâu qua Oracle, dbt, Python và Hadoop")
    k.add_argument("folders", type=Path, nargs="*", help="các thư mục code trên máy. Bỏ trống thì dùng lại lần trước")
    k.add_argument("--port", type=int, default=0, help="mặc định tự chọn cổng trống")
    k.add_argument("--no-open", action="store_true", help="không tự mở trình duyệt")
    k.set_defaults(run=run_lookup)

    e = commands.add_parser("explain", help="trả lời ngắn bằng chữ về một bảng (BANG) hoặc một cột (BANG.COT), để AI đọc cho ít tốn token")
    e.add_argument("name", help="BANG, SCHEMA.BANG, BANG.COT hoặc tên procedure")
    e.add_argument("-i", "--input", type=Path, nargs="+", dest="folders", default=[], help="mặc định dùng các thư mục của lệnh lookup lần trước")
    e.set_defaults(run=run_explain)

    s = commands.add_parser("show", help="in các bảng nối với một bảng")
    s.add_argument("table")
    s.add_argument("--depth", type=int, default=1, help="số bước tính từ bảng này (mặc định 1)")
    s.add_argument("--format", choices=["tree", "mermaid", "json"], default="tree")
    s.add_argument("--no-guess", action="store_true", help="bỏ các liên kết đoán")
    s.add_argument("-o", "--out", type=Path, default=Path("out"), help="thư mục do lệnh build tạo ra")
    s.set_defaults(run=run_show)

    p = commands.add_parser("path", help="tìm cách join giữa hai bảng")
    p.add_argument("start")
    p.add_argument("goal")
    p.add_argument("-o", "--out", type=Path, default=Path("out"), help="thư mục do lệnh build tạo ra")
    p.set_defaults(run=run_path)
    return parser


def load_schema(out: Path) -> dict:
    path = out / "schema.json"
    if not path.exists():
        raise InputError(f"Chưa có {path}. Chạy lệnh build trước.")
    return json.loads(path.read_text(encoding="utf-8"))


def run_queries(args: argparse.Namespace) -> int:
    for path in write_queries(args.schemas, args.out, args.dba):
        print(path)
    return 0


def run_build(args: argparse.Namespace) -> int:
    model = build(args.input)
    write_output(model, args.out)
    linked = {t for r in model.relations for t in (r.child, r.parent)}
    print(f"Bảng/view: {len(model.tables)}, chưa có liên kết: {len(model.tables) - len(linked)}")
    for kind, label in LABEL.items():
        print(f"  {kind:<10}{sum(r.kind == kind for r in model.relations):>6}  {label}")
    for warning in model.warnings:
        print(f"Lưu ý: {warning}")
    page = args.out / "graph.html"
    print(f"Mở {page} để xem. Duyệt liên kết trong {args.out / 'review.csv'}")
    if args.open:
        webbrowser.open(page.resolve().as_uri())
    return 0


def run_explain(args: argparse.Namespace) -> int:
    print(explain(Catalog(args.folders or remembered()), args.name), end="")
    return 0


def run_lookup(args: argparse.Namespace) -> int:
    folders = args.folders or remembered()
    print("Đang đọc code…", flush=True)
    server = LookupServer(folders, args.port)
    if args.folders:
        remember(folders)
    return serve(server, args)


def run_ui(args: argparse.Namespace) -> int:
    return serve(Server(args.input, args.port), args)


def serve(server: Server, args: argparse.Namespace) -> int:
    with server:
        print(f"Đang chạy ở {server.url} (chỉ máy này mở được). Bấm Ctrl+C để tắt.", flush=True)
        if not args.no_open:
            webbrowser.open(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nĐã tắt.")
    return 0


def run_show(args: argparse.Namespace) -> int:
    if args.depth < 1:
        raise InputError("--depth phải từ 1 trở lên.")
    data = load_schema(args.out)
    start = pick_table(data, args.table)
    steps = neighbourhood(data, start, args.depth, guesses=not args.no_guess)
    if args.format == "json":
        ids = {start, *(target for _, _, target, _ in steps)}
        print(json.dumps({
            "tables": [t for t in data["tables"] if t["id"] in ids],
            "relations": [r for _, _, _, r in steps],
        }, ensure_ascii=False, indent=2))
    else:
        print((mermaid_text if args.format == "mermaid" else tree_text)(start, steps))
    return 0


def run_path(args: argparse.Namespace) -> int:
    data = load_schema(args.out)
    start, goal = pick_table(data, args.start), pick_table(data, args.goal)
    steps = find_path(data, start, goal)
    if steps is None:
        print(f"Không có đường nối từ {start} tới {goal}.")
        return 1
    for step in steps:
        print(f"[{step['kind']}] {step['on']}")
    if any(CROSS in s["note"] for s in steps):
        print("Lưu ý: đường này đi qua nhiều database, không join được trong một câu SQL nếu không có db link.")
    if any(s["kind"] == GUESS for s in steps):
        print("Lưu ý: có liên kết đoán, cần kiểm lại trước khi dùng.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.run(args)
    except (InputError, OSError) as error:
        print(f"Lỗi: {error}", file=sys.stderr)
        return 2


def entry() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
