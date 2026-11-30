"""Deterministic statistics calculated from bounded decimal inputs.

Quantiles use linear interpolation (type 7); variance, skew and kurtosis
are population moments. Undefined statistics are represented by None.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, localcontext
from functools import wraps

D = Decimal
PRECISION = 96
PERCENTILES = (10, 25, 50, 75, 90, 95, 99)
NUMERIC = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")


def decimal(value) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("Expected exact decimal input")
    if not isinstance(value, (Decimal, str, int)):
        raise ValueError("Expected exact decimal input")
    if isinstance(value, str):
        value = value.strip()
        if len(value) > 160 or not NUMERIC.fullmatch(value):
            raise ValueError("Invalid decimal input")
    try:
        result = D(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal input") from exc
    if (not result.is_finite() or result.adjusted() > 38
            or not -38 <= result.as_tuple().exponent <= 38):
        raise ValueError("Decimal input exceeds supported precision")
    return result


def _precise(fn):
    @wraps(fn)
    def execute(*args, **kwargs):
        with localcontext() as context:
            context.prec = PRECISION
            return fn(*args, **kwargs)
    return execute


def _quantile(ordered, fraction):
    location = (len(ordered) - 1) * fraction
    lower = int(location)
    if lower == len(ordered) - 1:
        return ordered[lower]
    return ordered[lower] + (location - lower) * (ordered[lower + 1] - ordered[lower])


@_precise
def describe(values):
    ordered = sorted(map(decimal, values))
    if not ordered:
        raise ValueError("At least one value is required")
    n = len(ordered)
    total = sum(ordered, D(0))
    mean = total / n
    moment2 = sum((v - mean) ** 2 for v in ordered) / n
    stddev = moment2.sqrt()
    quantiles = {f"p{p}": _quantile(ordered, D(p) / 100) for p in PERCENTILES}
    return {"count": n, "minimum": ordered[0], "maximum": ordered[-1], "total": total,
            "mean": mean, "median": quantiles["p50"], "variance": moment2, "stddev": stddev,
            "iqr": quantiles["p75"] - quantiles["p25"], "quantiles": quantiles,
            "skewness": (sum(((v - mean) / stddev) ** 3 for v in ordered) / n
                         if stddev else None),
            "excess_kurtosis": (sum(((v - mean) / stddev) ** 4 for v in ordered) / n - 3
                                if stddev else None)}


@_precise
def detect_outliers(records, column, *, method="iqr", threshold=None, line_numbers=None):
    """Locate outliers in original order with their input line and unmodified record."""
    defaults = {"iqr": D("1.5"), "zscore": D(3), "modified_zscore": D("3.5")}
    if method not in defaults:
        raise ValueError("Unknown anomaly method")
    threshold = defaults[method] if threshold is None else decimal(threshold)
    if threshold <= 0:
        raise ValueError("Threshold must be positive")
    records = list(records)
    lines = list(line_numbers) if line_numbers is not None else list(range(1, len(records) + 1))
    if len(lines) != len(records):
        raise ValueError("Each record needs a line number")
    rows = [(line, record, decimal(record[column])) for line, record in zip(lines, records)
            if record.get(column) is not None and record.get(column) != ""]
    if not rows:
        return []
    ordered = sorted(row[2] for row in rows)
    if method == "iqr":
        p25 = _quantile(ordered, D(".25"))
        p75 = _quantile(ordered, D(".75"))
        width = threshold * (p75 - p25)
        lower, upper = p25 - width, p75 + width

        def score(value):
            return (value - lower if value < lower else value - upper if value > upper else None)
    else:
        if method == "zscore":
            center = sum(ordered, D(0)) / len(ordered)
            scale = (sum((value - center) ** 2 for value in ordered) / len(ordered)).sqrt()
            factor = D(1)
        else:
            center = _quantile(ordered, D(".5"))
            scale = _quantile(sorted(abs(v - center) for v in ordered), D(".5"))
            factor = D(".6744897501960817")

        def score(value):
            if not scale:
                # With zero MAD, any value differing from the median is an outlier.
                return (value - center) or None
            z = factor * (value - center) / scale
            return z if abs(z) > threshold else None

    return [{"line": line, "record": record, "value": value, "score": result, "method": method}
            for line, record, value in rows if (result := score(value)) is not None]


def _rank(values):
    positions = sorted(range(len(values)), key=values.__getitem__)
    ranks = [D(0)] * len(values)
    i = 0
    while i < len(positions):
        j = i + 1
        while j < len(positions) and values[positions[i]] == values[positions[j]]:
            j += 1
        for index in positions[i:j]:
            ranks[index] = D(i + 1 + j) / 2
        i = j
    return ranks


def _correlation(xs, ys):
    if len(xs) < 2:
        return None
    mx, my = sum(xs, D(0)) / len(xs), sum(ys, D(0)) / len(ys)
    dx, dy = [x - mx for x in xs], [y - my for y in ys]
    xx, yy = sum(x * x for x in dx), sum(y * y for y in dy)
    if not xx or not yy:
        return None
    return max(D(-1), min(D(1), sum(x * y for x, y in zip(dx, dy)) / (xx * yy).sqrt()))


@_precise
def correlation_matrix(columns, *, method="pearson"):
    """Return pairwise-complete Pearson or tie-aware Spearman correlations."""
    if method not in {"pearson", "spearman"}:
        raise ValueError("Unknown correlation method")
    names = tuple(columns)
    series = {key: [None if v is None or v == "" else decimal(v) for v in columns[key]] for key in names}
    if len({len(v) for v in series.values()}) > 1:
        raise ValueError("Correlation columns must contain aligned rows")
    result = {key: {} for key in names}
    for i, left in enumerate(names):
        for right in names[i:]:
            pairs = [(x, y) for x, y in zip(series[left], series[right]) if x is not None and y is not None]
            xs, ys = zip(*pairs) if pairs else ((), ())
            if method == "spearman":
                xs, ys = _rank(xs), _rank(ys)
            result[left][right] = result[right][left] = _correlation(xs, ys)
    return result


@_precise
def period_changes(months):
    """MoM and YoY compare exact calendar months, preserving gaps and zero bases."""
    values = {}
    for period, value in months.items():
        if not isinstance(period, str) or not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", period):
            raise ValueError("Expected a calendar period in YYYY-MM format")
        year, month = (int(part) for part in period.split("-"))
        if not year:
            raise ValueError("Calendar year must be positive")
        values[year * 12 + month - 1] = (period, decimal(value))
    result = []
    for month, (period, value) in sorted(values.items()):
        row = {"period": period, "value": value}
        for label, interval in (("mom", 1), ("yoy", 12)):
            previous = values.get(month - interval)
            delta = value - previous[1] if previous else None
            row[label] = {"baseline": previous[0] if previous else None,
                          "baseline_value": previous[1] if previous else None, "delta": delta,
                          "rate": delta / previous[1] if previous and previous[1] else None}
        result.append(row)
    return result


@_precise
def pareto(contributions, *, a="0.8", b="0.95"):
    """Sort contribution descending; classify by coverage before each item."""
    a, b = decimal(a), decimal(b)
    if not 0 < a < b < 1:
        raise ValueError("ABC thresholds must increase between zero and one")
    rows = sorted(((str(k), decimal(v)) for k, v in contributions.items()),
                  key=lambda row: (-row[1], row[0]))
    if any(value < 0 for _, value in rows):
        raise ValueError("Pareto weights must be nonnegative")
    total = sum((value for _, value in rows), D(0))
    if not total:
        return []
    cumulative = D(0)
    result = []
    for key, value in rows:
        category = "A" if cumulative < a * total else "B" if cumulative < b * total else "C"
        cumulative += value
        result.append({"label": key, "value": value, "share": value / total,
                       "cumulative": cumulative / total, "class": category})
    return result


@_precise
def linear_regression(xs, ys):
    x, y = list(map(decimal, xs)), list(map(decimal, ys))
    if len(x) != len(y) or len(x) < 2:
        raise ValueError("Regression needs two aligned samples")
    mx, my = sum(x, D(0)) / len(x), sum(y, D(0)) / len(y)
    xx = sum((value - mx) ** 2 for value in x)
    if not xx:
        raise ValueError("Regression predictor cannot be constant")
    slope = sum((p - mx) * (q - my) for p, q in zip(x, y)) / xx
    intercept = my - slope * mx
    residuals = [{"x": p, "actual": q, "predicted": mxp, "residual": q - mxp}
                 for p, q in zip(x, y) if (mxp := my + slope * (p - mx)) is not None]
    yy = sum((value - my) ** 2 for value in y)
    return {"slope": slope, "intercept": intercept,
            "r_squared": 1 - sum(r["residual"] ** 2 for r in residuals) / yy if yy else None,
            "residuals": residuals}


@_precise
def moving_average(values, window):
    """Trailing average over complete windows; a missing point invalidates the window."""
    if type(window) is not int or window < 1:
        raise ValueError("Window must be a positive integer")
    series = [None if v is None or v == "" else decimal(v) for v in values]
    result, total, missing = [], D(0), 0
    for i, value in enumerate(series):
        if value is None:
            missing += 1
        else:
            total += value
        if i >= window:
            old = series[i - window]
            if old is None:
                missing -= 1
            else:
                total -= old
        result.append(total / window if i + 1 >= window and not missing else None)
    return result


def decimal_text(value):
    if value.is_zero():
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _jsonable(value):
    if isinstance(value, D):
        return decimal_text(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(v) for v in value]
    return value


def _snippet(value):
    return value[:160] if isinstance(value, str) else value


def analyze_table(table):
    """Produce report evidence; limit expensive cross-column and row-level summaries."""
    from collections import Counter
    from itertools import islice
    from json import dumps

    columns, charts = [], []
    detailed = {}
    for index, name in enumerate(table.columns):
        values = [row[index] for row in table.rows]
        present = [v for v in values if v is not None and v != ""]
        summary = {"name": name, "nonempty": len(present), "missing": len(values) - len(present)}
        nums = []
        try:
            nums = [decimal(v) for v in present]
        except ValueError:
            pass
        if nums:
            # Keep exact sums for every column; extended moments and comparisons
            # only run on the first three numeric columns.
            if len(detailed) < 3:
                detailed[name] = [decimal(v) if v is not None and v != "" else None for v in values]
                stats = describe(nums)
                charts.append({"column": name, "source": table.source, "rows": len(values),
                               "points": [{"row": row, "value": value} for row, value in
                                          zip(table.line_numbers[:24], detailed[name][:24])],
                               "note": "Source line order; missing values are gaps."})
            else:
                with localcontext() as context:
                    context.prec = PRECISION
                    ordered = sorted(nums)
                    total = sum(ordered, D(0))
                    stats = {"minimum": ordered[0], "maximum": ordered[-1], "total": total,
                             "mean": total / len(ordered), "median": _quantile(ordered, D(".5"))}
            summary.update(type="numeric", zeros=sum(v == 0 for v in nums), **stats)
        else:
            counts = Counter(present)
            summary.update(type="text", unique=len(counts),
                           top=[(_snippet(value), count) for value, count in counts.most_common(5)])
        columns.append(summary)

    evidence = {"scope": "First three numeric columns; maximum eight anomalies and 24 trend points per method.",
                "pearson": correlation_matrix(detailed),
                "spearman": correlation_matrix(detailed, method="spearman"),
                "series": {}}
    for name, points in detailed.items():
        # Compact records keep the working set small. Restore the original input
        # record only for the bounded findings returned in report evidence.
        records = [{name: value} for value in points]
        row_index = dict(zip(table.line_numbers, table.rows))
        findings = {}
        for method in ("iqr", "zscore", "modified_zscore"):
            outliers = detect_outliers(records, name, method=method, line_numbers=table.line_numbers)
            lossy = False
            for item in islice(outliers, 8):
                original = dict(zip(table.columns, row_index[item["line"]]))
                item["record"] = {k: _snippet(v) for k, v in islice(original.items(), 20)}
                lossy |= item["record"] != original
            findings[method] = {"count": len(outliers), "samples": outliers[:8],
                                "record_excerpt": lossy}
        trend = None
        observed = [(line, value) for line, value in zip(table.line_numbers, points) if value is not None]
        if len(observed) >= 2:
            x, y = zip(*observed)
            trend = linear_regression(x, y)
            trend["residual_count"] = len(trend["residuals"])
            trend["residuals"] = trend["residuals"][:24]
        evidence["series"][name] = {"anomalies": findings,
                                    "moving_average_3": moving_average(points, 3)[:24],
                                    "regression": trend}
    return _jsonable({"type": "csv", "table": table.name, "rows": len(table.rows), "columns": columns,
                      "charts": charts, "analytics": evidence})
