"""A bounded read-only SELECT grammar over an isolated in-memory workspace."""
from __future__ import annotations

import math
import sqlite3
import time
from contextlib import closing
from decimal import Decimal, Inexact, localcontext

from sqlglot import exp, parse
from sqlglot.errors import SqlglotError

from .analytics import PRECISION, decimal, decimal_text
from .connectors import identifier

MAX_SQL_BYTES = 4000
MAX_RESULT_ROWS = 200
MAX_RESULT_BYTES = 128 * 1024
MAX_VM_STEPS = 1_000_000
NUMERIC_POLICY = ("Decimal operations return exact decimal text for sums, products and terminating ratios "
                  "within the supported range; nonterminating ratios are rounded to 96 significant digits. "
                  "Use decimal_sum, decimal_avg, decimal_add, decimal_sub, decimal_mul, decimal_div and "
                  "decimal_cmp with quoted decimal literals. Ordinary text comparisons use SQLite text ordering.")

# An explicit allowlist rejects new syntax by default. SQLite's authorizer
# independently checks what the actual engine resolved, including table names.
_AST_KEYS = frozenset("""
    select with cte union intersect except distinct from table tablealias column
    identifier alias star literal null boolean tuple join where group having order ordered
    limit offset and or not eq neq gt gte lt lte is in between like exists paren
    case if count min max sum avg anonymous coalesce lower upper ltrim rtrim trim length
""".split())
_UDFS = {"decimal_sum", "decimal_avg", "decimal_add", "decimal_sub", "decimal_mul",
         "decimal_div", "decimal_cmp"}
_FUNCTIONS = frozenset({"count", "min", "max", "coalesce", "lower", "upper",
                        "trim", "ltrim", "rtrim", "length", *_UDFS})


def _validated(sql: str) -> str:
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError("A SELECT or WITH query is required")
    if len(sql.encode("utf-8")) > MAX_SQL_BYTES or "\x00" in sql:
        raise ValueError("Query is oversized or malformed")
    # Strip one optional terminator. The newline wrapping the query prevents
    # a trailing line comment from swallowing the enforced outer limit.
    sql = sql.strip().removesuffix(";").strip()
    try:
        statements = parse(sql, read="sqlite")
    except (SqlglotError, RecursionError, ValueError) as exc:
        raise ValueError("Invalid read-only SQL") from exc
    if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.SetOperation)):
        raise ValueError("Only a single SELECT or WITH query is permitted")
    for count, node in enumerate(statements[0].walk(), 1):
        if count > 400 or node.key not in _AST_KEYS:
            raise ValueError("SQL construct is outside the read-only allowlist")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise ValueError("Recursive queries are outside the read-only allowlist")
        if isinstance(node, exp.Anonymous) and node.name.lower() not in _FUNCTIONS:
            raise ValueError("SQL function is outside the read-only allowlist")
        if isinstance(node, exp.Literal) and node.is_number:
            # SQLite parses other numeric literals as binary floating point.
            if not node.this.isascii() or not node.this.isdigit() or int(node.this) > 2**63 - 1:
                raise ValueError("Quote fractional or large decimal literals")
    return sql


def _operand(value):
    # An intermediate exact sum or product can occupy the entire calculation
    # range, while external source inputs are bounded by decimal().
    if isinstance(value, str) and len(value) <= 192:
        try:
            converted = Decimal(value)
            if (converted.is_finite() and len(converted.as_tuple().digits) <= PRECISION
                    and -192 <= converted.as_tuple().exponent <= 192
                    and -192 <= converted.adjusted() <= 192
                    and all(c in "0123456789+-.Ee" for c in value)):
                return converted
        except ArithmeticError:
            pass
    return decimal(value)


def _exact_result(value, context):
    if context.flags[Inexact]:
        raise ValueError("Decimal operation exceeds exact precision")
    return decimal_text(value)


class _DecimalSum:
    def __init__(self):
        self.total = Decimal(0)
        self.count = 0

    def step(self, value):
        if value not in (None, ""):
            with localcontext() as context:
                context.prec = PRECISION
                context.clear_flags()
                self.total += _operand(value)
                _exact_result(self.total, context)
            self.count += 1

    def finalize(self):
        return decimal_text(self.total) if self.count else None


class _DecimalAverage(_DecimalSum):
    def finalize(self):
        with localcontext() as context:
            context.prec = PRECISION
            return decimal_text(self.total / self.count) if self.count else None


def _decimal_function(operation):
    def execute(left, right):
        if left in (None, "") or right in (None, ""):
            return None
        with localcontext() as context:
            context.prec = PRECISION
            context.clear_flags()
            a, b = _operand(left), _operand(right)
            if operation == "cmp":
                return (a > b) - (a < b)
            if operation == "div":
                return decimal_text(a / b) if b else None
            value = {"add": lambda: a + b, "sub": lambda: a - b, "mul": lambda: a * b}[operation]()
            return _exact_result(value, context)
    return execute


def describe_tables(tables):
    return [{"table": t.name, "source": t.source, "columns": list(t.columns), "rows": len(t.rows)}
            for t in tables]


def _sql_value(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        # Keep decimal cells as text; native SQLite REAL cannot round-trip them.
        return str(value)
    if isinstance(value, str) or value is None:
        return value
    raise ValueError("Unsupported SQLite staged value")


def run_readonly_query(tables, sql: str, *, limit: int = 100, timeout: float = 0.25,
                       cancelled=None) -> dict:
    """Execute against only these tables. Limits cover rows, bytes, elapsed time and VM steps."""
    if type(limit) is not int or not 1 <= limit <= MAX_RESULT_ROWS:
        raise ValueError(f"Result limit must be 1–{MAX_RESULT_ROWS}")
    if isinstance(timeout, bool) or not isinstance(timeout, (float, int)) or not math.isfinite(timeout) or not 0 < timeout <= 2:
        raise ValueError("Query timeout must be greater than zero and at most two seconds")
    if cancelled is not None and cancelled():
        raise ValueError("Read-only query cancelled")
    query = _validated(sql)
    tables = tuple(tables)
    names = frozenset(t.name for t in tables)
    if not names:
        raise ValueError("Add at least one tabular source before querying")

    with closing(sqlite3.connect(":memory:", isolation_level=None, cached_statements=0)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024 + 4096)
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_BYTES + 200)
        db.execute("BEGIN")
        for table in tables:
            if cancelled is not None and cancelled():
                raise ValueError("Read-only query cancelled")
            # No type affinity: retain original CSV/JSON decimal spellings and
            # SQLite snapshot integers; columns cannot silently convert either.
            db.execute(f"CREATE TABLE {identifier(table.name)} ({', '.join(map(identifier, table.columns))})")
            def values():
                for index, row in enumerate(table.rows):
                    if cancelled is not None and index % 512 == 0 and cancelled():
                        raise ValueError("Read-only query cancelled")
                    yield tuple(map(_sql_value, row))
            db.executemany(f"INSERT INTO {identifier(table.name)} VALUES ({','.join('?' for _ in table.columns)})",
                           values())
        db.execute("COMMIT")
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 12)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 64)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 100)
        db.create_aggregate("decimal_sum", 1, _DecimalSum)
        db.create_aggregate("decimal_avg", 1, _DecimalAverage)
        for operation in ("add", "sub", "mul", "div", "cmp"):
            db.create_function("decimal_" + operation, 2, _decimal_function(operation), deterministic=True)

        def authorize(action, arg1, arg2, database, origin):
            permitted = (action == sqlite3.SQLITE_SELECT
                         or (action == sqlite3.SQLITE_READ and arg1 in names and database in ("main", None))
                         or (action == sqlite3.SQLITE_FUNCTION and arg2 in _FUNCTIONS))
            return sqlite3.SQLITE_OK if permitted else sqlite3.SQLITE_DENY

        deadline = time.monotonic() + timeout
        steps = 0

        def progress():
            nonlocal steps
            steps += 100
            return int(steps >= MAX_VM_STEPS or time.monotonic() >= deadline
                       or (cancelled is not None and cancelled()))

        db.set_authorizer(authorize)
        db.set_progress_handler(progress, 100)
        rows = []
        byte_count = 0
        truncated = False
        try:
            cursor = db.execute(f"SELECT * FROM (\n{query}\n) LIMIT ?", (limit + 1,))
            columns = [info[0] for info in cursor.description]
            for row in cursor:
                if cancelled is not None and cancelled():
                    raise ValueError("Read-only query cancelled")
                if time.monotonic() >= deadline:
                    raise ValueError("Read-only query timed out or exceeded its work budget")
                byte_count += sum(len(str(value).encode()) for value in row)
                if len(rows) >= limit or byte_count > MAX_RESULT_BYTES:
                    truncated = True
                    break
                rows.append(list(row))
        except sqlite3.Error as exc:
            if cancelled is not None and cancelled():
                raise ValueError("Read-only query cancelled") from exc
            if time.monotonic() >= deadline or "interrupted" in str(exc).lower():
                raise ValueError("Read-only query timed out or exceeded its work budget") from exc
            raise ValueError("Read-only query was rejected or could not be evaluated") from exc
    return {"columns": columns, "rows": rows, "truncated": truncated, "numeric_policy": NUMERIC_POLICY}
