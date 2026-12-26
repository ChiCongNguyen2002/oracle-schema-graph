"""Short answers in plain text about one table or one column, small enough to hand to an AI instead of the code itself."""
from __future__ import annotations

import re

from .catalog import KIND_NAME, Catalog, Program
from .models import InputError
from .scan import HADOOP

WHERE = {"oracle": "Oracle", HADOOP: "Hadoop"}


def numbers(lines: list[int], limit: int = 4) -> str:
    lines = sorted(set(lines))
    return "dòng " + ", ".join(map(str, lines[:limit])) + ("…" if len(lines) > limit else "")


def program_text(p: Program) -> str:
    jobs = f", lịch: {'; '.join(p.jobs[:2])}" if p.jobs else ""
    return f"{KIND_NAME.get(p.kind, p.kind)} {p.name}{jobs}"


def explain_table(catalog: Catalog, key: str, most: int = 8) -> str:
    entry = catalog.tables[key]
    out = [f"# {entry.path} (bảng {WHERE[entry.system]})" + (f": {entry.comment}" if entry.comment else "")]

    def section(title: str, items: list[str], none: str, most: int = most) -> None:
        out.append(f"\n{title}:")
        out.extend(f"- {i}" for i in items[:most])
        if len(items) > most:
            out.append(f"- … và {len(items) - most} nơi nữa")
        if not items:
            out.append(f"- {none}")

    makers = catalog.makers(key)
    notes = catalog.notes_about(key)
    own = [n for n in notes if n["own"]][:2]
    out.append("\nNghiệp vụ (do người viết ghi lại):")
    for n in own:
        text = re.sub(r"\A\s*#[^\n]*\n", "", n["text"]).strip()
        out.append(re.sub(r"\n{2,}", "\n", text[:1500]) + (f"\n… còn nữa trong {n['path']}" if len(text) > 1500 else ""))
    if not own:
        out.append("- chưa có ghi chú. Hãy hỏi người phụ trách, đừng tự suy ra ý nghĩa từ tên cột")
    section("Được ghi bởi", [f"{program_text(p)}" + "".join(f", trong {name.split('.')[-1]}" for name in dict.fromkeys(p.writer_names(key)) if p.parts) + f", {numbers(p.writes[key])}, file {p.path}" for p in makers], "không thấy trong code đã tải về")
    for p in makers[:2]:
        inputs = [catalog.tables[k] for k in catalog.inputs(p) if k != key]
        shown = [f"{e.path} ({WHERE[e.system]})" for e in inputs[:12]]
        out.append(f"\n{p.name} lấy từ: " + (", ".join(shown) or "không rõ") + (f" và {len(inputs) - 12} bảng nữa" if len(inputs) > 12 else ""))
        for caller in catalog.callers(p.id)[:3]:
            out.append(f"{p.name} được gọi bởi: {program_text(caller)}, {numbers(caller.calls[p.id])}, file {caller.path}")
    before = []
    for p in makers[:2]:
        for k in catalog.inputs(p):
            for m in catalog.makers(k)[:1]:
                if m.id != p.id and k != key:
                    before.append(f"{catalog.tables[k].path} ← {program_text(m)}, file {m.path}")
    if before:
        section("Bước trước đó", list(dict.fromkeys(before)), "")
    section("Được dùng ở", [f"{program_text(p)}, {numbers(p.reads[key])}" for p in catalog.users(key)] + [f"{program_text(p)}, {numbers(p.reads[key])}, chính nó cũng ghi bảng này" for p in makers if key in p.reads], "không thấy")
    formulas = column_origins(catalog, key)
    if formulas:
        section("Cách tính từng cột (công thức gốc, chưa kể chỗ sửa lại)", formulas, "", 40)
    if len(notes) > len(own):
        section("Ghi chú khác có nhắc tới bảng này", [f"{n['title']}: {n['path']}" for n in notes if n not in own], "")
    twins = [e.path for e in catalog.tables.values() if e.name == entry.name and e.system != entry.system]
    if twins:
        out.append(f"\nLưu ý: hệ thống khác cũng có bảng cùng tên ({', '.join(twins)}), không phải cùng một bảng.")
    for p in makers[:3]:
        for warning in p.notes[:3]:
            out.append(f"Lưu ý {p.name}: {warning}")
    return "\n".join(out) + "\n"


def step_index(model) -> tuple[dict, dict]:
    steps = {s["id"]: (p, s) for p in model.pipelines for s in p["steps"]}
    pages = {p["id"]: p["result"] for p in model.pipelines if p.get("result")}
    return steps, pages


def formula(column: dict, most: int) -> str:
    """The code of a column on one line, without its comments, and marked when it is cut."""
    said = []
    for code in column.get("code") or column["exprs"]:
        # A quoted text may hold two dashes; a comment ends with its line.
        code = re.sub(r"('(?:[^']|'')*')|--[^\n]*|/\*.*?\*/", lambda m: m[1] or " ", code, flags=re.S)
        said.append(" ".join(code.split()))
    text = " | ".join(dict.fromkeys(said))
    return text if len(text) <= most else text[:most].rstrip() + " … (còn nữa, mở code ở dòng này)"


def place(pipeline: dict, step: dict, column: dict) -> str:
    lines = [n + pipeline.get("offset", 0) for n in column.get("lines") or [step["line"]]]
    return f"{pipeline['name']}, {numbers(lines)}"


def real_name(catalog: Catalog, node: str) -> str:
    """A table as it is called where it lives: the viewer calls every source of dbt DBT.NAME."""
    kind, _, name = node.partition(".")
    if kind == "DBT" and f"dbt:{name}" not in catalog.programs:
        found = [e.path for e in catalog.tables.values() if e.system == HADOOP and e.name == name]
        return f"{found[0]} (Hadoop)" if len(found) == 1 else f"{name} (Hadoop)"
    return f"{name} (Hadoop)" if kind == "HADOOP" else node


def doubt_text(catalog: Catalog, column: dict) -> str:
    """Which names the code uses without saying their table."""
    said = []
    for name, nodes in column.get("unsure", [])[:6]:
        where = " hoặc ".join(dict.fromkeys(real_name(catalog, n) for n in nodes))
        said.append(f"{name} thuộc {where}" if nodes else f"{name} là gì")
    return "; ".join(said)


def column_origins(catalog: Catalog, key: str) -> list[str]:
    """One line for each column: the formulas nearest to the result on every branch, with the place to check them."""
    entry, makers = catalog.tables[key], [p for p in catalog.makers(key) if p.area != "python"]
    if not makers:
        return []
    steps, pages = step_index(catalog.steps(catalog.near(makers[0].id, key, limit=10)))
    start, out = pages.get(entry.path) or pages.get(f"DBT.{entry.name}"), []
    for column in steps[start][1]["columns"] if start in steps else []:
        if column["name"] == "*":
            continue
        queue, seen, said = [(start, column["name"])], set(), []
        while queue:
            at, name = queue.pop(0)
            if (at, name) in seen or name == "#rows":
                continue
            seen.add((at, name))
            if at not in steps:
                if pages.get(at, at) != at:
                    queue.append((pages[at], name))
                elif name != "*":
                    said.append(f"lấy nguyên từ {real_name(catalog, at)}, cột {name}" + python_line(catalog, at, name))
                continue
            pipeline, step = steps[at]
            found = next((c for c in step["columns"] if c["name"] == name), None) or next((c for c in step["columns"] if c["name"] == "*"), None)
            if found is None or step.get("verb") == "update":
                continue
            if found.get("unsure"):
                said.append(f"{formula(found, 160)} ({place(pipeline, step, found)}), CHƯA RÕ {doubt_text(catalog, found)}")
            elif found["how"] == "calc" and not at.endswith("#bảng"):
                said.append(f"{formula(found, 160)} ({place(pipeline, step, found)})")
                continue
            queue += [(node, name if used == "*" else used) for node, used in found["uses"]]
        said = list(dict.fromkeys(said))
        out.append(f"{column['name']}: " + (" | ".join(said[:4]) + (f" | và {len(said) - 4} chỗ nữa" if len(said) > 4 else "") if said else "chưa rõ, xem code"))
    return out


def python_line(catalog: Catalog, table: str, column: str) -> str:
    """How a Python file fills this column of the table, when one line of it says so."""
    for p in [m for m in catalog.makers(f"oracle:{table}") if m.area == "python"][:1]:
        for n, text in enumerate(p.text.split("\n"), 1):
            if re.search(rf"\bAS\s+{re.escape(column)}\s*,?\s*$", text, re.I):
                return f"; ở đó là {text.strip().rstrip(',')} ({p.name}, dòng {n})"
        return f", bảng này do {p.name} ghi"
    return ""


def around(step: dict, used: set[str]) -> list[str]:
    """What a step does to the rows: which are kept, and how its tables are joined. A join that can drop rows counts too."""
    said = []
    for arm in step["arms"]:
        joins = [f"{i['name']} ({' và '.join(' '.join(x.split()) for x in i['on'])})" for i in arm["inputs"]
                 if i.get("on") and (i["node"] in used or not re.search(r"LEFT|FULL", i["join"]))]
        for title, text in (("ghép", "; ".join(joins)), ("chỉ lấy dòng", " và ".join(" ".join(w.split()) for w in arm["where"]))):
            if text:
                said.append(f"  {title}: {text[:700]}" + (" … (còn nữa, mở code)" if len(text) > 700 else ""))
    said = list(dict.fromkeys(said))
    said = said[:8] + ([f"  … còn {len(said) - 8} điều kiện ở các nhánh khác, mở code"] if len(said) > 8 else [])
    return said + (["  câu này có nhánh {% if %} của dbt, tool chỉ đọc một nhánh"] if step.get("branch") else [])


def one_branch(steps: list[dict], texts: list[str]) -> str:
    """The column that a formula uses to pick rows out of a UNION. Then not every source below really counts."""
    said = " ".join(texts)
    for step in steps:
        for column in step["columns"] if len(step["arms"]) > 1 else []:
            if column["name"] != "*" and re.search(rf"(?<![\w$#]){re.escape(column['name'])}\s*(?:=|IN\s*\(|LIKE)\s*'", said, re.I):
                return column["name"]
    return ""


def explain_column(catalog: Catalog, key: str, column: str, most: int = 45) -> str:
    """Follow one column back: every formula it goes through, and the tables it starts from."""
    column, entry = column.upper(), catalog.tables[key]
    makers = [p for p in catalog.makers(key) if p.area != "python"]
    if not makers:
        return explain_python(catalog, key, column) or f"Không thấy procedure hay model nào ghi {entry.path}, nên không lần được cột {column}.\n"
    model = catalog.steps(catalog.near(makers[0].id, key, limit=10))
    steps, pages = step_index(model)
    start = pages.get(entry.path) or pages.get(f"DBT.{entry.name}")
    if start is None or not any(c["name"] == column for c in steps[start][1]["columns"]):
        names = sorted(c["name"] for c in steps[start][1]["columns"]) if start else []
        raise InputError(f"Không thấy cột {column} trong {entry.path}." + (f" Có: {', '.join(names[:60])}" if names else ""))
    out, sources, seen, queue, hidden, doubts = [f"# {entry.path}.{column} được tính thế nào, đi ngược từ kết quả"], {}, set(), [(start, column)], 0, False
    visited: dict[str, dict] = {}
    texts: list[str] = []
    while queue:  # the way is followed to its end, also when not every step is told
        at, name = queue.pop(0)
        if (at, name) in seen:
            continue
        seen.add((at, name))
        if at not in steps:
            if at in pages and pages[at] != at:
                queue.append((pages[at], name))
            else:
                sources.setdefault(at, set()).add(name)
            continue
        pipeline, step = steps[at]
        if name == "#rows":  # counting rows: go on to where the rows come from
            queue += [(node, "#rows") for node in dict.fromkeys(node for c in step["columns"] for node, _ in c["uses"])]
            continue
        found = next((c for c in step["columns"] if c["name"] == name), None) or next((c for c in step["columns"] if c["name"] == "*"), None)
        if found is None:
            continue
        rows = [] if at in visited or at.endswith("#bảng") else around(step, {node for node, _ in found["uses"]})
        visited[at] = step
        texts += rows
        if found["name"] == "*" and rows and len(out) < most:
            out += [f"- {pipeline['name']}, dòng {step['line'] + pipeline.get('offset', 0)}, bước {step['name']}: {name} giữ nguyên", *rows]
        if not at.endswith("#bảng") and found["name"] != "*":
            unsure = doubt_text(catalog, found)
            doubts = doubts or bool(unsure)
            if len(out) < most:
                out.append(f"- {place(pipeline, step, found)}, bước {step['name']}: {name} = {formula(found, 1200)}")
                out += [f"  CHƯA RÕ {unsure}, vì code không ghi tên bảng trước cột"] if unsure else []
                out += rows
                texts.append(formula(found, 5000))
            else:
                hidden += 1
        queue += [(node, name if used == "*" else used) for node, used in found["uses"]]
    if hidden:
        out.append(f"- … còn {hidden} bước nữa, mở giao diện để xem hết")
    if doubts:
        out.append("\nCó chỗ chưa rõ cột thuộc bảng nào. Xuất thêm columns.csv (câu 01_columns.sql) thì tool tự xác định được.")
    elif not sources:
        out.append("\nKhông lấy từ cột nào của bảng: là hằng số, giờ hệ thống hoặc tham số truyền vào.")
    picks = one_branch(list(visited.values()), texts) if len(sources) > 1 else ""
    if picks:
        out.append(f"\nLưu ý: công thức chỉ lấy một số dòng theo {picks}, sau khi nhiều nhánh UNION được gộp lại. Danh sách dưới có thể gồm cả nguồn của nhánh không dùng.")
    if sources:
        out.append("\nBắt đầu từ" + (" (phần đã rõ):" if doubts else ":"))
    for table_id, names in sorted(sources.items()):
        shown = sorted("số dòng" if n == "#rows" else n for n in names if n != "*") or ["không rõ cột"]
        out.append(f"- {real_name(catalog, table_id)}: {', '.join(shown)}")
        source = f"oracle:{table_id}"
        for name in names if source in catalog.tables else []:
            more = explain_python(catalog, source, name)
            if more:
                out.append("  " + more.strip().replace("\n", "\n  "))
    return "\n".join(out) + "\n"


def explain_python(catalog: Catalog, key: str, column: str) -> str:
    """The lines of the Python file that fills a table where this column is named."""
    out = []
    for p in [m for m in catalog.makers(key) if m.area == "python"][:2]:
        lines = [(n, t.strip()) for n, t in enumerate(p.text.split("\n"), 1) if re.search(rf"(?<!\w){re.escape(column)}(?!\w)", t, re.I)]
        out.append(f"{catalog.tables[key].path} do {program_text(p)} ghi (file {p.path})" + (f", chỗ nhắc tới {column}:" if lines else f", không thấy chữ {column} trong file"))
        out += [f"  dòng {n}: {t[:200]}" for n, t in lines[:6]]
    return "\n".join(out) + ("\n" if out else "")


def explain(catalog: Catalog, name: str) -> str:
    """name is TABLE, OWNER.TABLE, or either of them followed by a column."""
    # A procedure of a package goes by its own name, unless something else has exactly that name.
    path = name.split(":")[-1].upper()
    found = [] if name in catalog.tables or name in catalog.programs else catalog.search(path, 60)
    part = next((x for x in found if x.get("open") and x["open"].endswith(("." + path, ":" + path))), None)
    if part and not any(x["name"].upper() == path and not x.get("open") for x in found):
        return explain_part(catalog, catalog.programs[part["id"]], part["name"].split(".")[-1])
    # TABLE.COLUMN of a table that exists is that column, whatever else looks like the name.
    table, _, column = path.rpartition(".")
    whole = [e for e in catalog.tables.values() if e.path == path or e.path.endswith("." + path)]
    owner = [e.key for e in catalog.tables.values() if table and (e.path == table or e.path.endswith("." + table)) and (":" not in name or name.upper().startswith(e.system.upper() + ":"))]
    if len(owner) == 1 and not whole and name not in catalog.programs:
        return explain_column(catalog, owner[0], column)
    try:
        key = catalog.resolve(name)
    except InputError as error:
        table, _, column = name.rpartition(".")
        if not table:
            raise
        try:
            key = catalog.resolve(table)
        except InputError:
            raise error from None
        if key not in catalog.tables:
            raise
        return explain_column(catalog, key, column)
    if key in catalog.tables:
        return explain_table(catalog, key)
    return explain_program(catalog, key)


def explain_part(catalog: Catalog, p: Program, name: str) -> str:
    """One procedure of a package: the lines to open, and what those lines touch."""
    at = next(i for i, x in enumerate(p.parts) if x[2] == name)
    first, last = p.parts[at][0], p.parts[at + 1][0] - 1 if at + 1 < len(p.parts) else p.lines
    inside = lambda lines: [n for n in lines if first <= n <= last]  # noqa: E731
    out = [f"# {p.parts[at][1].lower()} {name} trong package {p.name}, dòng {first} tới {last}, file {p.path}"]
    code = "\n".join(p.text.split("\n")[first - 1:last])
    bare = [re.sub(r"--.*", "", x) for x in code.split("\n")]
    found = {other: [first + n for n, x in enumerate(bare) if re.search(rf"(?<![\w$#.]){re.escape(other)}(?![\w$#])", x, re.I)] for _, _, other in p.parts if other != name}
    calls = [f"{other}, {numbers(lines)}" for other, lines in found.items() if lines]
    for title, items in (("Đọc", [f"{catalog.tables[k].path}, {numbers(inside(at))}" for k, at in p.reads.items() if inside(at)]),
                         ("Ghi", [f"{catalog.tables[k].path}, {numbers(inside(at))}" for k, at in p.writes.items() if inside(at)]), ("Gọi trong cùng package", calls),
                         ("Package được gọi bởi", [f"{program_text(c)}, file {c.path}" for c in catalog.callers(p.id)])):
        if items:
            out += [f"\n{title}:", *(f"- {i}" for i in items[:20])]
    return "\n".join(out) + "\n"


def explain_program(catalog: Catalog, key: str) -> str:
    p = catalog.programs[key]
    out = [f"# {program_text(p)}, {p.lines} dòng, file {p.path}"]
    for title, items in (("Đọc", [f"{catalog.tables[k].path}, {numbers(p.reads[k])}" for k in catalog.inputs(p)] + [f"{catalog.tables[k].path}, {numbers(p.reads[k])}, chính nó cũng ghi" for k in p.reads if k not in catalog.inputs(p)]),
                         ("Ghi", [f"{catalog.tables[k].path}, {numbers(at)}" for k, at in p.writes.items()]),
                         ("Gọi", [f"{', '.join(sorted(p.called[i]))}, {numbers(at)}" for i, at in p.calls.items()]),
                         ("Được gọi bởi", [f"{program_text(c)}, file {c.path}" for c in catalog.callers(key)])):
        if items:
            out += [f"\n{title}:", *(f"- {i}" for i in items[:20])]
            if len(items) > 20:
                out.append(f"- … và {len(items) - 20} nữa")
    return "\n".join(out + [f"Lưu ý: {n}" for n in p.notes[:5]]) + "\n"
