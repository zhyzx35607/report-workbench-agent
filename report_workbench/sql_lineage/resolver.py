"""Dependency and lineage analysis for a documented subset of SELECT SQL."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError


@dataclass(frozen=True)
class Catalog:
    """Catalog schemas and view definitions. Keys and column names are case-insensitive."""
    tables: dict[str, tuple[str, ...]]
    views: dict[str, str]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Catalog:
        tables = {str(k): tuple(v) for k, v in data.get("tables", {}).items()}
        views = {str(k): str(v) for k, v in data.get("views", {}).items()}
        return cls(tables, views)


class LineageResolver:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self._views = {k.casefold(): (k, v) for k, v in catalog.views.items()}
        self._tables = {k.casefold(): (k, tuple(c)) for k, c in catalog.tables.items()}

    def analyze(self, sql: str) -> dict[str, Any]:
        try:
            tree = parse_one(sql, read="sqlite")
        except (SqlglotError, ValueError, RecursionError) as exc:
            return {"query": sql, "tables": [], "columns": [], "expressions": [],
                    "diagnostics": [{"code": "parse_error", "message": str(exc)}], "impact": []}
        if not isinstance(tree, (exp.Select, exp.SetOperation)):
            return self._unsupported(sql, "Only SELECT queries are supported")
        state = {"tables": {}, "columns": [], "expressions": [], "diagnostics": [], "impact": []}
        self._query(tree, state, [], {})
        state["tables"] = sorted(state["tables"].values(), key=lambda x: x["name"].casefold())
        state["columns"].sort(key=lambda x: (x["table"].casefold(), x["column"].casefold(), x["location"]["line"], x["location"]["column"]))
        state["expressions"].sort(key=lambda x: (x["output"].casefold(), x["sql"]))
        state["diagnostics"] = sorted(state["diagnostics"], key=lambda x: (x["code"], x.get("identifier", ""), x.get("message", "")))
        state["query"] = sql
        return state

    def _unsupported(self, sql, message):
        return {"query": sql, "tables": [], "columns": [], "expressions": [],
                "diagnostics": [{"code": "unsupported_syntax", "message": message}], "impact": []}

    @staticmethod
    def _loc(node):
        meta = node.meta
        return {"line": int(meta.get("line", 1)), "column": int(meta.get("col", 1))}

    def _query(self, tree, state, path, inherited):
        ctes = dict(inherited)
        with_node = tree.args.get("with_")
        if with_node:
            for cte in with_node.expressions:
                ctes[cte.alias_or_name.casefold()] = cte.this
        sources = {}
        from_node = tree.args.get("from_")
        relation_nodes = []
        if from_node and from_node.this:
            relation_nodes.append(from_node.this)
        for join in tree.args.get("joins") or []:
            relation_nodes.append(join.this)
        for rel in relation_nodes:
            if isinstance(rel, exp.Subquery):
                self._query(rel.this, state, path, ctes)
                sources[rel.alias_or_name.casefold()] = (rel.alias_or_name, [])
                continue
            if not isinstance(rel, exp.Table):
                state["diagnostics"].append({"code": "unsupported_syntax", "message": f"Unsupported source: {rel.sql()}"})
                continue
            name = rel.name
            key = name.casefold()
            alias = (rel.alias or name).casefold()
            if key in ctes:
                self._query(ctes[key], state, path, ctes)
                sources[alias] = (name, self._projection_columns(ctes[key]))
            elif key in self._views:
                canonical, definition = self._views[key]
                if key in path:
                    cycle = path[path.index(key):] + [key]
                    state["diagnostics"].append({"code": "cycle", "identifier": canonical, "path": cycle})
                    sources[alias] = (canonical, [])
                else:
                    try:
                        view_ast = parse_one(definition, read="sqlite")
                        self._query(view_ast, state, path + [key], ctes)
                        columns = self._projection_columns(view_ast)
                    except (SqlglotError, ValueError):
                        columns = []
                        state["diagnostics"].append({"code": "invalid_view", "identifier": canonical})
                    sources[alias] = (canonical, columns)
                    state["tables"].setdefault(canonical.casefold(), {"name": canonical, "kind": "view", "path": [*path, key]})
            elif key in self._tables:
                canonical, columns = self._tables[key]
                sources[alias] = (canonical, list(columns))
                state["tables"].setdefault(canonical.casefold(), {"name": canonical, "kind": "table", "path": [*path, key]})
            else:
                state["diagnostics"].append({"code": "unresolved_table", "identifier": name, "location": self._loc(rel)})
                sources[alias] = (name, [])
        # Walk projection, predicates and grouping expressions while excluding source nodes and nested queries.
        for node in tree.walk():
            if isinstance(node, (exp.Select, exp.Subquery, exp.CTE, exp.Table)):
                continue
            if isinstance(node, exp.Column):
                qualifier = (node.table or "").casefold()
                col = node.name
                candidates = [sources[qualifier]] if qualifier in sources else list(sources.values())
                matches = [(table, columns) for table, columns in candidates if any(c.casefold() == col.casefold() for c in columns)]
                if len(matches) == 1:
                    table, _ = matches[0]
                    state["columns"].append({"table": table, "column": col, "location": self._loc(node), "path": [*path, table]})
                elif len(matches) > 1 or (not qualifier and len(sources) > 1 and not matches):
                    state["diagnostics"].append({"code": "ambiguous_column", "identifier": col, "location": self._loc(node), "candidates": sorted(t for t, _ in matches)})
                else:
                    table = candidates[0][0] if candidates else qualifier
                    state["diagnostics"].append({"code": "unresolved_column", "identifier": col, "table": table, "location": self._loc(node)})
        for projection in tree.expressions:
            if isinstance(projection, exp.Alias):
                state["expressions"].append({"output": projection.alias, "sql": projection.this.sql(dialect="sqlite"), "location": self._loc(projection)})

    @staticmethod
    def _projection_columns(tree):
        result = []
        for expression in getattr(tree, "expressions", []):
            name = expression.alias_or_name
            if name:
                result.append(name)
        return result

    def impact(self, table: str) -> list[str]:
        reverse = {}
        for view_name, sql in self.catalog.views.items():
            try:
                ast = parse_one(sql, read="sqlite")
            except SqlglotError:
                continue
            for node in ast.find_all(exp.Table):
                reverse.setdefault(node.name.casefold(), set()).add(view_name)
        result, pending, seen = [], [table.casefold()], set()
        while pending:
            current = pending.pop(0)
            if current in seen:
                continue
            seen.add(current)
            for dependent in sorted(reverse.get(current, ())):
                if dependent not in result:
                    result.append(dependent)
                    pending.append(dependent.casefold())
        return result


def analyze(sql: str, catalog: Catalog | dict[str, Any]) -> dict[str, Any]:
    if isinstance(catalog, dict):
        catalog = Catalog.from_dict(catalog)
    return LineageResolver(catalog).analyze(sql)
