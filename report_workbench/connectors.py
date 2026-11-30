"""Bounded tabular ingestion. No connector accepts paths supplied by users."""
from __future__ import annotations

import base64
import binascii
import csv
import io
import json
import re
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

MAX_TABLES = 24
MAX_ROWS = 50_000
MAX_COLUMNS = 100
MAX_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 4 * MAX_BYTES
TABULAR_KINDS = frozenset(("csv", "json", "jsonl", "csv_collection", "sheets", "sqlite"))


@dataclass(frozen=True)
class Table:
    name: str
    source: str
    columns: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]
    line_numbers: tuple[int, ...]

    def records(self):
        return (dict(zip(self.columns, row)) for row in self.rows)


def identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def table_name(label: str) -> str:
    result = re.sub(r"[^\w]+", "_", label.casefold()).strip("_")[:80] or "data"
    if result[0].isdigit() or result.startswith("sqlite_"):
        result = f"data_{result}"
    return result


def _columns(values) -> tuple[str, ...]:
    columns = tuple(values)
    if not 1 <= len(columns) <= MAX_COLUMNS:
        raise ValueError("Table requires 1–100 columns")
    if any(not isinstance(c, str) or not c.strip() or len(c) > 160
           or any(ord(ch) < 32 for ch in c) for c in columns):
        raise ValueError("Invalid column name")
    if len({c.casefold() for c in columns}) != len(columns):
        raise ValueError("Duplicate column name")
    return columns


def _table(label, source, columns, rows, lines) -> Table:
    columns = _columns(columns)
    if not rows:
        raise ValueError("Table must contain at least one data row")
    if len(rows) > MAX_ROWS:
        raise ValueError("Table exceeds 50000 rows")
    return Table(table_name(label), source, columns, tuple(rows), tuple(lines))


def csv_table(label: str, source: str, content: str) -> Table:
    reader = csv.reader(io.StringIO(content.lstrip("\ufeff"), newline=""), strict=True)
    try:
        header = _columns(c.strip() for c in next(reader, []))
        rows = []
        lines = []
        while True:
            line = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            if not row or not any(c.strip() for c in row):
                continue
            if len(row) != len(header):
                raise ValueError(f"CSV 第 {line} 行列数与表头不一致")
            rows.append(tuple(c.strip() or None for c in row))
            lines.append(line)
            if len(rows) > MAX_ROWS:
                raise ValueError("Table exceeds 50000 rows")
    except csv.Error as exc:
        raise ValueError("Invalid CSV") from exc
    return _table(label, source, header, rows, lines)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError(f"Non-finite JSON number: {value}")


def _json(content):
    try:
        return json.loads(content, parse_float=Decimal, parse_int=Decimal,
                          parse_constant=_invalid_constant, object_pairs_hook=_unique_pairs)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid JSON input") from exc


def json_table(label: str, source: str, content: str, *, lines: bool = False) -> Table:
    if lines:
        records = []
        for index, line in enumerate(content.lstrip("\ufeff").splitlines(), 1):
            if line.strip():
                records.append((index, _json(line)))
                if len(records) > MAX_ROWS:
                    raise ValueError("Table exceeds 50000 rows")
    else:
        value = _json(content.lstrip("\ufeff"))
        if isinstance(value, dict):
            value = [value]
        if not isinstance(value, list):
            raise ValueError("JSON requires a record or an array of records")
        records = list(enumerate(value, 1))
    if len(records) > MAX_ROWS:
        raise ValueError("Table exceeds 50000 rows")
    keys: dict[str, None] = {}
    for _, row in records:
        if not isinstance(row, dict) or any(isinstance(v, (dict, list)) for v in row.values()):
            raise ValueError("JSON rows must be objects with scalar cells")
        keys.update(dict.fromkeys(row))
        if len(keys) > MAX_COLUMNS:
            raise ValueError("Table exceeds 100 columns")
    columns = _columns(keys)
    return _table(label, source, columns,
                  [tuple(rec.get(k) for k in columns) for _, rec in records], [i for i, _ in records])


def _sqlite_tables(source: str, content: str) -> list[Table]:
    try:
        raw = base64.b64decode(content, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("SQLite snapshot must be base64 encoded") from exc
    if len(raw) > MAX_BYTES or not raw.startswith(b"SQLite format 3\x00"):
        raise ValueError("Invalid SQLite snapshot")
    with TemporaryDirectory(prefix="report-snapshot-") as directory:
        path = Path(directory) / "snapshot.db"
        path.write_bytes(raw)
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA temp_store=MEMORY")
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_BYTES)
                end = time.monotonic() + 1
                db.set_progress_handler(lambda: int(time.monotonic() >= end), 1000)
                # table_list identifies virtual and shadow tables without parsing CREATE text.
                names = sorted(name for schema, name, kind, *_ in db.execute("PRAGMA table_list")
                               if schema == "main" and kind == "table" and not name.lower().startswith("sqlite_"))
                if not 1 <= len(names) <= MAX_TABLES:
                    raise ValueError("Snapshot requires 1–24 ordinary tables")
                tables = []
                budget = MAX_TOTAL_BYTES
                for name in names:
                    cols = db.execute("SELECT name FROM pragma_table_xinfo(?) WHERE hidden = 0 ORDER BY cid", (name,))
                    columns = _columns(row[0] for row in cols)
                    fields = ", ".join(map(identifier, columns))
                    rows = []
                    for row in db.execute(f"SELECT {fields} FROM main.{identifier(name)} LIMIT ?", (MAX_ROWS + 1,)):
                        if any(isinstance(c, bytes) for c in row):
                            raise ValueError("SQLite BLOB cells are not supported")
                        if any(isinstance(c, float) for c in row):
                            raise ValueError("SQLite REAL cells are inexact; export decimal values as TEXT")
                        budget -= sum(len(str(c).encode()) for c in row)
                        if budget < 0:
                            raise ValueError("Snapshot exceeds decoded cell budget")
                        rows.append(row)
                    if rows:
                        table = _table(name, f"{source} / {name}", columns, rows, range(1, len(rows) + 1))
                    else:
                        table = Table(table_name(name), f"{source} / {name}", columns, (), ())
                    tables.append(table)
                return tables
        except (sqlite3.Error, UnicodeError) as exc:
            raise ValueError("Invalid or oversized SQLite snapshot") from exc


def tables_for_source(source) -> list[Table]:
    """Read a source with name, kind and content attributes (or mapping keys)."""
    name, kind, content = ((getattr(source, key) if not isinstance(source, dict) else source[key])
                           for key in ("name", "kind", "content"))
    if kind not in TABULAR_KINDS:
        return []
    if len(content.encode("utf-8")) > (MAX_BYTES * 4 // 3 + 4 if kind == "sqlite" else MAX_BYTES):
        raise ValueError("Source exceeds the size limit")
    stem = name.rsplit(".", 1)[0]
    if kind == "csv":
        return [csv_table(stem, name, content)]
    if kind in ("json", "jsonl"):
        return [json_table(stem, name, content, lines=kind == "jsonl")]
    if kind == "sqlite":
        return _sqlite_tables(name, content)
    sheets = _json(content.lstrip("\ufeff"))
    if not isinstance(sheets, dict) or not 1 <= len(sheets) <= MAX_TABLES:
        raise ValueError("CSV collection must map 1–24 sheet names to CSV text")
    if any(not key.strip() or len(key) > 160 or any(ord(c) < 32 for c in key)
           or not isinstance(value, str) for key, value in sheets.items()):
        raise ValueError("Invalid CSV sheet name or content")
    return [csv_table(sheet, f"{name} / {sheet}", value) for sheet, value in sheets.items()]


def load_tables(sources) -> list[Table]:
    result = []
    used = set()
    content_bytes = 0
    for source in sources:
        content = source["content"] if isinstance(source, dict) else source.content
        kind = source["kind"] if isinstance(source, dict) else source.kind
        content_bytes += len(base64.b64decode(content, validate=True)) if kind == "sqlite" else len(content.encode())
        if content_bytes > MAX_TOTAL_BYTES:
            raise ValueError("Sources exceed 4 MiB")
        for table in tables_for_source(source):
            if len(result) >= MAX_TABLES:
                raise ValueError("A workspace supports at most 24 tables")
            name = table.name
            serial = 2
            while name in used:
                name = f"{table.name}_{serial}"
                serial += 1
            result.append(replace(table, name=name))
            used.add(name)
    return result
