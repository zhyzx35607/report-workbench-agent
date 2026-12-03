from __future__ import annotations

import csv
import hashlib
import html
import io
import re
import zipfile
from collections import defaultdict
from pathlib import Path


_INTRO_MARKER = "CLIENT_PACK_EDITABLE_INTRODUCTION"

_COLUMN_ALIASES = {
    "client": {"client", "customer", "client_name", "customer_name", "account", "客户", "客户名称"},
    "project": {"project", "project_name", "initiative", "workstream", "项目", "项目名称"},
    "status": {"status", "project_status", "state", "状态", "项目状态"},
    "note": {"note", "notes", "update", "updates", "project_note", "comment", "备注", "更新说明"},
    "due": {"due", "due_date", "deadline", "target_date", "截止日期", "到期日"},
}


def inspect_csv(csv_text: str) -> dict:
    """Return the CSV headers and up to five source rows for column mapping."""
    reader = csv.DictReader(io.StringIO(csv_text))
    columns = reader.fieldnames or []
    _validate_headers(columns)
    preview = []
    row_count = 0
    for source_row, row in enumerate(reader, start=2):
        if None in row:
            raise ValueError(f"CSV row {source_row} has more values than headers")
        row_count += 1
        if len(preview) < 5:
            preview.append({
                "source_row": source_row,
                "values": {column: row.get(column) or "" for column in columns},
            })
    return {"columns": columns, "preview": preview, "row_count": row_count}


def build_client_packs(
    csv_text: str,
    *,
    client_column: str,
    project_column: str,
    status_column: str,
    note_column: str | None = None,
    due_column: str | None = None,
    introduction: str = "",
    source_name: str = "status.csv",
) -> dict:
    """Group CSV records by client and render one evidence-linked brief per client."""
    reader = csv.DictReader(io.StringIO(csv_text))
    columns = reader.fieldnames or []
    _validate_headers(columns)
    for role, column in (("client", client_column), ("project", project_column), ("status", status_column)):
        if column not in columns:
            raise ValueError(f"CSV is missing selected {role} column: {column}")
    for role, column in (("note", note_column), ("due", due_column)):
        if column is not None and column not in columns:
            raise ValueError(f"CSV is missing selected {role} column: {column}")

    grouped: dict[str, list[dict]] = defaultdict(list)
    for source_row, row in enumerate(reader, start=2):
        if None in row:
            raise ValueError(f"CSV row {source_row} has more values than headers")
        values = {column: row.get(column) or "" for column in columns}
        client = values[client_column].strip()
        if not client:
            raise ValueError(f"CSV row {source_row} has an empty client value")
        grouped[client].append({"source_row": source_row, "values": values})

    if not grouped:
        raise ValueError("CSV contains no client rows")

    clients = []
    used_filenames: set[str] = set()
    for client in sorted(grouped, key=lambda value: (value.casefold(), value)):
        filename = _client_filename(client, used_filenames)
        rows = grouped[client]
        markdown = _render_markdown(
            client,
            project_column,
            status_column,
            note_column,
            due_column,
            rows,
            introduction,
            source_name,
        )
        title = f"{client} · Project Status Brief"
        rendered_markdown = _render_markdown(
            client,
            project_column,
            status_column,
            note_column,
            due_column,
            rows,
            _INTRO_MARKER,
            source_name,
        )
        from report_workbench.app import export_html

        rendered_html = export_html(rendered_markdown, title)
        editable_intro = html.escape(introduction).replace("\n", "<br>")
        rendered_html = rendered_html.replace(
            f"<p>{_INTRO_MARKER}</p>",
            f'<p contenteditable="true" aria-label="Editable introduction">{editable_intro}</p>',
            1,
        )
        clients.append({
            "client": client,
            "filename": filename,
            "row_count": len(rows),
            "rows": rows,
            "markdown": markdown,
            "html": rendered_html,
        })

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for pack in clients:
            bundle.writestr(f"{pack['filename']}.html", pack["html"])
            bundle.writestr(f"{pack['filename']}.md", pack["markdown"])
    return {"clients": clients, "zip_bytes": archive.getvalue(), "source_name": source_name}


def _validate_headers(columns: list[str]) -> None:
    if not columns:
        raise ValueError("CSV must include a header row")
    if len(columns) != len(set(columns)):
        raise ValueError("CSV header names must be unique")
    if any(not column.strip() for column in columns):
        raise ValueError("CSV header names must not be blank")


def infer_column(columns: list[str], role: str, requested: str | None = None) -> str | None:
    """Select an explicitly named column or a unique conventional header."""
    if requested is not None:
        if requested not in columns:
            raise ValueError(f"CSV has no {role} column named {requested!r}")
        return requested
    aliases = _COLUMN_ALIASES[role]
    matches = [column for column in columns if column.strip().casefold() in aliases]
    if len(matches) > 1:
        raise ValueError(f"More than one {role} column matches common headers; select one explicitly")
    return matches[0] if matches else None


def _render_markdown(
    client: str,
    project_column: str,
    status_column: str,
    note_column: str | None,
    due_column: str | None,
    rows: list[dict],
    introduction: str,
    source_name: str,
) -> str:
    lines = [
        f"# {_markdown_cell(client)} · Project Status Brief",
        "",
        f"Source file: {_markdown_cell(source_name)} · {len(rows)} project row(s)",
        "",
        "## Introduction",
        "",
        introduction.strip(),
        "",
        "## Project status and source rows",
        "",
        "| Project | Status | Notes | Due date | Source row |",
        "| --- | --- | --- | --- | ---: |",
    ]
    for row in rows:
        values = row["values"]
        note = values[note_column] if note_column else ""
        due = values[due_column] if due_column else ""
        cells = [
            _markdown_cell(values[project_column]),
            _markdown_cell(values[status_column]),
            _markdown_cell(note or "—"),
            _markdown_cell(due or "—"),
            str(row["source_row"]),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "Source row numbers refer to data rows in the uploaded CSV, with the header on row 1.", ""])
    return "\n".join(lines)


def _markdown_cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _client_filename(client: str, used: set[str]) -> str:
    slug = re.sub(r"[^\w-]+", "-", client.casefold(), flags=re.UNICODE).strip("-_.") or "client"
    filename = f"client-{slug}"
    if filename.casefold() in used:
        suffix = hashlib.sha256(client.encode("utf-8")).hexdigest()[:8]
        filename = f"{filename}-{suffix}"
    used.add(filename.casefold())
    return filename


def write_client_packs(result: dict, output: Path) -> Path:
    """Write each format and a combined archive under the requested directory."""
    output.mkdir(parents=True, exist_ok=True)
    for pack in result["clients"]:
        (output / f"{pack['filename']}.html").write_text(pack["html"], encoding="utf-8")
        (output / f"{pack['filename']}.md").write_text(pack["markdown"], encoding="utf-8")
    archive_path = output / "client-packs.zip"
    archive_path.write_bytes(result["zip_bytes"])
    return archive_path
