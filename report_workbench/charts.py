"""Deterministic, escaped SVG from persisted numeric evidence; no model markup."""
from __future__ import annotations

import html
from decimal import Decimal, localcontext


def compare_reports(left: dict, right: dict) -> dict:
    """Match unique name/kind pairs; compare numeric facts, never model prose."""
    def index(job):
        groups = {}
        for item in job.get('evidence', []):
            key = (item['source']['name'], item['source']['kind'])
            groups.setdefault(key, []).append(item)
        return groups

    source_metrics = ('rows', 'characters', 'lines')
    numeric_metrics = ('total', 'mean', 'median', 'minimum', 'maximum', 'nonempty', 'missing',
                       'zeros', 'unique', 'count', 'variance', 'stddev', 'iqr', 'skewness',
                       'excess_kurtosis', 'kurtosis', 'q1', 'q3')
    field_summary = {status: [] for status in ('added', 'removed', 'changed', 'unchanged')}

    def analysis_value(item):
        analysis = item.get('analysis') if isinstance(item, dict) else None
        return analysis if isinstance(analysis, dict) else {}

    def table_entries(analysis):
        if not isinstance(analysis, dict):
            return []
        tables = analysis.get('tables') or [analysis]
        return [table for table in tables if isinstance(table, dict)] if isinstance(tables, list) else []

    def table_index(analysis):
        tables, duplicates = {}, set()
        names = analysis.get('table_names') or []
        for position, table in enumerate(table_entries(analysis)):
            fallback = names[position] if isinstance(names, list) and position < len(names) else ''
            name = str(table.get('table') or table.get('name') or fallback)
            if name in tables:
                duplicates.add(name)
            else:
                tables[name] = table
        for name in duplicates:
            tables.pop(name, None)
        return tables, duplicates

    def column_index(table):
        columns, duplicates = {}, set()
        raw_columns = table.get('columns', []) if isinstance(table, dict) else []
        if not isinstance(raw_columns, (list, tuple)):
            return columns, duplicates
        for column in raw_columns:
            if not isinstance(column, dict) or 'name' not in column:
                continue
            name = str(column['name'])
            if name in columns:
                duplicates.add(name)
            else:
                columns[name] = column
        for name in duplicates:
            columns.pop(name, None)
        return columns, duplicates

    def column_values(column):
        if not isinstance(column, dict):
            return {}
        values = {metric: column[metric] for metric in ('type', *numeric_metrics)
                  if metric in column and column[metric] is not None}
        quantiles = column.get('quantiles')
        if isinstance(quantiles, dict):
            values.update({f'quantiles.{name}': value for name, value in sorted(quantiles.items())
                           if value is not None})
        return values

    def numeric_delta(left_value, right_value):
        left_number, right_number = Decimal(str(left_value)), Decimal(str(right_value))
        if not left_number.is_finite() or not right_number.is_finite():
            raise ValueError('Comparison values must be finite')
        with localcontext() as context:
            context.prec = max(28, max(left_number.adjusted(), right_number.adjusted())
                               - min(left_number.as_tuple().exponent, right_number.as_tuple().exponent) + 2)
            return left_number == right_number, str(right_number - left_number)

    def add_field(source_name, table, column, metric, left_value, right_value,
                  left_present, right_present):
        if not left_present and not right_present:
            return
        if right_present and not left_present:
            status, delta = 'added', None
        elif left_present and not right_present:
            status, delta = 'removed', None
        elif metric == 'type':
            status, delta = ('unchanged' if left_value == right_value else 'changed'), None
        else:
            try:
                equal, delta = numeric_delta(left_value, right_value)
                status = 'unchanged' if equal else 'changed'
            except (ArithmeticError, TypeError, ValueError):
                status = 'unchanged' if str(left_value) == str(right_value) else 'changed'
                delta = None
        field_summary[status].append({
            'source': source_name,
            'table': table,
            'column': column,
            'metric': metric,
            'left': str(left_value) if left_present else None,
            'right': str(right_value) if right_present else None,
            'delta': delta,
        })

    def compare_fields(source_name, left_analysis, right_analysis):
        for metric in ('characters', 'lines'):
            add_field(source_name, '', '', metric, left_analysis.get(metric), right_analysis.get(metric),
                      left_analysis.get(metric) is not None, right_analysis.get(metric) is not None)

        left_tables, left_table_duplicates = table_index(left_analysis)
        right_tables, right_table_duplicates = table_index(right_analysis)
        for name in sorted(set(left_tables) | set(right_tables)):
            if name in left_table_duplicates or name in right_table_duplicates:
                continue
            left_table, right_table = left_tables.get(name, {}), right_tables.get(name, {})
            add_field(source_name, name, '', 'rows', left_table.get('rows'), right_table.get('rows'),
                      left_table.get('rows') is not None, right_table.get('rows') is not None)
            left_columns, left_column_duplicates = column_index(left_table)
            right_columns, right_column_duplicates = column_index(right_table)
            for column_name in sorted(set(left_columns) | set(right_columns)):
                if column_name in left_column_duplicates or column_name in right_column_duplicates:
                    continue
                left_values = column_values(left_columns.get(column_name))
                right_values = column_values(right_columns.get(column_name))
                for metric in sorted(left_values.keys() | right_values.keys()):
                    add_field(source_name, name, column_name, metric,
                              left_values.get(metric), right_values.get(metric),
                              metric in left_values, metric in right_values)

    a, b = index(left), index(right)
    sources, metrics = [], []
    for name, kind in sorted(a.keys() | b.keys()):
        la, rb = a.get((name, kind), []), b.get((name, kind), [])
        status = 'ambiguous' if len(la) > 1 or len(rb) > 1 else 'added' if not la else 'removed' if not rb else 'same' if la[0]['source']['sha256'] == rb[0]['source']['sha256'] else 'changed'
        sources.append({'name': name, 'kind': kind, 'status': status,
                        'left_sha256': la[0]['source']['sha256'] if len(la) == 1 else None,
                        'right_sha256': rb[0]['source']['sha256'] if len(rb) == 1 else None})
        if len(la) <= 1 and len(rb) <= 1:
            compare_fields(name, analysis_value(la[0]) if la else {}, analysis_value(rb[0]) if rb else {})
        if len(la) != 1 or len(rb) != 1:
            continue
        aa, bb = analysis_value(la[0]), analysis_value(rb[0])
        def add(column, metric, av, bv):
            if av is None or bv is None:
                return
            try:
                _, delta = numeric_delta(av, bv)
            except (ArithmeticError, TypeError, ValueError):
                return
            metrics.append({'source': name, 'column': column, 'metric': metric,
                            'left': str(av), 'right': str(bv), 'delta': delta})
        for metric in source_metrics:
            if metric in aa and metric in bb:
                add('', metric, aa[metric], bb[metric])
        ac = {c['name']: c for c in aa.get('columns', [])
              if isinstance(c, dict) and 'name' in c and c.get('type') == 'numeric'}
        bc = {c['name']: c for c in bb.get('columns', [])
              if isinstance(c, dict) and 'name' in c and c.get('type') == 'numeric'}
        for column in sorted(ac.keys() & bc.keys()):
            for metric in ('total', 'mean', 'median', 'minimum', 'maximum', 'nonempty', 'missing'):
                if metric in ac[column] and metric in bc[column]:
                    add(column, metric, ac[column][metric], bc[column][metric])
    return {'left': {'id': left['id'], 'title': left['title']}, 'right': {'id': right['id'], 'title': right['title']},
            'sources': sources, 'metrics': metrics, 'field_summary': field_summary,
            'note': '只比较持久化的确定性指标，差值为右侧减左侧。按唯一文件名与类型匹配；重复名称不配对。相同列名不保证单位、时间范围或样本可比；不比较模型文字。'}


CHART_NAMES = {
    'bar': '柱状图', 'line': '行序折线图', 'grouped-bar': '分组柱状图',
    'area': '多系列面积图', 'heatmap': 'Pearson 相关热力图', 'box': '箱线分布图',
    'pareto': '帕累托双轴图', 'scatter': '散点回归图', 'funnel': '漏斗转化图',
    'waterfall': '瀑布增减图',
}
THEMES = {
    'light': ('#ffffff', '#203b41', '#687d7b', '#dce6e5', '#176a61', '#64458c', '#a24628'),
    'dark': ('#17232a', '#f0f6f5', '#a9c0bf', '#405554', '#56c9ab', '#bdabfa', '#ffa67c'),
}
ZERO, ONE = Decimal(0), Decimal(1)


def _number(value):
    try:
        numeric = Decimal(str(value))
        if numeric.is_finite() and -300 <= numeric.adjusted() <= 300:
            return numeric
    except (ValueError, ArithmeticError):
        pass
    return None


def _label(value):
    return html.escape(str(value).translate({code: ' ' for code in range(32) if code not in {9, 10, 13}}))


def _pairs(left, right):
    return [(left[key], right[key]) for key in left if key in right]


def _fit(pairs):
    if len(pairs) < 2:
        return None
    count = len(pairs)
    mx = sum(x for x, _ in pairs) / count
    my = sum(y for _, y in pairs) / count
    xx = sum((x - mx)**2 for x, _ in pairs)
    yy = sum((y - my)**2 for _, y in pairs)
    if not xx:
        return None
    xy = sum((x - mx) * (y - my) for x, y in pairs)
    slope = xy / xx
    return slope, my - slope * mx, max(-ONE, min(ONE, xy / (xx * yy).sqrt())) if yy else None


def chart_specs(evidence: list[dict]) -> list[dict]:
    """Derive reproducible charts from bounded chart evidence; never parse model prose."""
    charts = []

    def add(kind, title, note, **data):
        charts.append({'id': str(len(charts) + 1), 'kind': kind, 'title': title, 'note': note, **data})

    for item in evidence:
        analysis = item.get('analysis', {})
        tables = analysis.get('tables') or [analysis]
        for table in tables:
            series = []
            title = str(table.get('name') or item.get('source', {}).get('name', ''))
            for chart in table.get('charts', [])[:3]:
                values = [dict(row=p['row'], value=_number(p['value'])) for p in chart['points'][:24]]
                if not any(p['value'] is not None for p in values):
                    continue
                series.append((chart['column'], values))
                note = f"{chart['note']} 实际展示 {len(values)} / {chart['rows']} 条记录；精确值见证据。"
                for kind in ('bar', 'line'):
                    add(kind, f"{chart['source']} / {chart['column']}", note, series=[(chart['column'], values)])
            if not series:
                continue
            shared_note = '根据图表证据中的前 24 条记录绘制。行序不代表时间；列名不保证单位可比。'
            if len(series) > 1:
                add('grouped-bar', title, shared_note, series=series)
                add('area', title, shared_note + ' 面积独立显示，不叠加。', series=series)
                mappings = [{p['row']: p['value'] for p in values if p['value'] is not None} for _, values in series]
                matrix = []
                for left in mappings:
                    row = []
                    for right in mappings:
                        result = _fit(_pairs(left, right))
                        row.append(result[2] if result else None)
                    matrix.append(row)
                add('heatmap', title, shared_note + ' 按有共同值的行配对；— 表示样本不足或某一列恒定。',
                    names=[name for name, _ in series], matrix=matrix)
                samples = _pairs(*mappings[:2])
                if samples:
                    fit = _fit(samples)
                    note = shared_note + (f' 斜率 {fit[0]:.6g}；R² {fit[2]**2:.6g}。' if fit and fit[2] is not None else ' 数据不足以计算 R²。')
                    add('scatter', title, note, names=[name for name, _ in series[:2]], pairs=samples, fit=fit)
            add('box', title, shared_note + ' 箱体为 P25–P75；须线限于 1.5×IQR，单点标出离群观测。', series=series)
            name, raw = series[0]
            points = [(p['row'], p['value']) for p in raw if p['value'] is not None]
            if len(points) >= 2:
                add('waterfall', f'{title} / {name}', shared_note + ' 以首个观测值为起点，后续条显示相邻有效记录的差值，末条为最终值。', points=points)
                if all(v >= 0 for _, v in points) and any(v > 0 for _, v in points):
                    add('pareto', f'{title} / {name}', shared_note + ' 仅展示非负观测值；右轴为本样本累计占比。', points=sorted(points, key=lambda p: -p[1]))
                if points[0][1] > 0 and all(r >= l >= 0 for (_, r), (_, l) in zip(points, points[1:])):
                    add('funnel', f'{title} / {name}', shared_note + ' 按非增行序展示首行保留率；业务阶段需由原始数据确认。', points=points)
    return charts


def _quantile(ordered, q):
    position = Decimal(len(ordered) - 1) * q
    i = int(position)
    return ordered[i] + (ordered[min(len(ordered) - 1, i + 1)] - ordered[i]) * (position - i)


def render_svg(spec: dict, theme: str = 'light') -> str:
    """Return a self-contained, accessible SVG with escaped source labels and tooltips."""
    paper, ink, muted, grid, *colors = THEMES[theme]
    kind = spec['kind']
    title = _label(f"{spec['title']} · {CHART_NAMES[kind]}")
    note = _label(spec.get('note', ''))
    width, height = 760, 282
    x0, x1, y0, y1 = 88, 682, 54, 220
    shapes = []

    def render_text(x, y, value, *, anchor='start', size=11, fill=muted):
        shapes.append(f'<text x="{x:.2f}" y="{y:.2f}" text-anchor="{anchor}" font-size="{size}" fill="{fill}">{_label(value)}</text>')

    def line(xa, ya, xb, yb, color=grid, attrs=''):
        shapes.append(f'<line x1="{xa:.2f}" y1="{ya:.2f}" x2="{xb:.2f}" y2="{yb:.2f}" stroke="{color}" {attrs}/>')

    def rect(x, y, w, h, color, tip='', attrs=''):
        shapes.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{max(w, 0):.2f}" height="{max(h, 0):.2f}" fill="{color}" {attrs}><title>{_label(tip)}</title></rect>')

    def dot(x, y, color, tip):
        shapes.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.5" fill="{color}"><title>{_label(tip)}</title></circle>')

    def relative(value, low, high):
        return float((value - low) / (high - low or ONE))

    def yscale(low, high):
        if low == high:
            high = low + max(abs(low) / 10, ONE)
        def y(value):
            return y1 - (y1 - y0) * relative(value, low, high)
        for step in range(5):
            tick = low + (high - low) * step / 4
            py = y(tick)
            line(x0, py, x1, py)
            render_text(x0 - 8, py + 3, f'{tick:.5g}', anchor='end', size=10)
        return y

    def x_axis(count):
        pitch = (x1 - x0) / max(1, count)
        return (lambda pos: x0 + pitch * (pos + .5)), pitch

    def mark_row(index, count, px, row):
        if index % max(1, (count + 7) // 8) == 0 or index == count - 1:
            render_text(px, y1 + 20, row, anchor='middle')

    render_text(x0, 28, f"{spec['title']} · {CHART_NAMES[kind]}", size=15, fill=ink)
    if kind in {'bar', 'line', 'grouped-bar', 'area', 'box'}:
        series = spec['series']
        values = [p['value'] for _, ps in series for p in ps if p['value'] is not None]
        low, high = (min(values), max(values)) if kind == 'box' else (min(ZERO, *values), max(ZERO, *values))
        y = yscale(low, high)
        length = max(len(ps) for _, ps in series)
        xpos, step = x_axis(length)
        if kind != 'box':
            line(x0, y(ZERO), x1, y(ZERO), muted)
        for s, (name, points) in enumerate(series):
            color = colors[s % len(colors)]
            if len(series) > 1 or kind == 'box':
                legx = x0 + (x1-x0) / len(series) * s
                rect(legx, 251, 8, 8, color, name)
                render_text(legx + 13, 259, str(name)[:23])
            if kind == 'box':
                ordered = sorted(p['value'] for p in points if p['value'] is not None)
                lo, med, hi = (_quantile(ordered, q) for q in (Decimal('.25'), Decimal('.50'), Decimal('.75')))
                iqr = (hi - lo) * Decimal('1.5')
                inliers = [v for v in ordered if lo - iqr <= v <= hi + iqr]
                box_x = x_axis(len(series))[0](s)
                yl, yu = y(min(inliers)), y(max(inliers))
                line(box_x, yu, box_x, yl, color)
                for py in (yl, yu):
                    line(box_x - 15, py, box_x + 15, py, color)
                rect(box_x - 25, y(hi), 50, max(1, y(lo) - y(hi)), color,
                     f'{name} · P25 {lo} · P50 {med} · P75 {hi}', 'opacity=".65"')
                line(box_x - 25, y(med), box_x + 25, y(med), ink)
                for point in points:
                    v = point['value']
                    if v is not None and (v < lo - iqr or v > hi + iqr):
                        dot(box_x, y(v), color, f"行 {point['row']}：{v}")
                continue
            prev = None
            for i, p in enumerate(points):
                v = p['value']
                px = xpos(i)
                if s == 0:
                    mark_row(i, length, px, p['row'])
                if v is None:
                    prev = None
                    continue
                py = y(v)
                tip = f"行 {p['row']}：{v}"
                if kind in {'bar', 'grouped-bar'}:
                    bw = min(32, step * .8 / len(series))
                    rect(px - bw * len(series) / 2 + bw * s, min(py, y(ZERO)), bw * .91, max(1, abs(py - y(ZERO))), color, f'{tip} · {name}')
                else:
                    if prev is not None:
                        if kind == 'area':
                            shapes.append(f'<polygon points="{prev[0]:.2f},{y(ZERO):.2f} {prev[0]:.2f},{prev[1]:.2f} {px:.2f},{py:.2f} {px:.2f},{y(ZERO):.2f}" fill="{color}" opacity=".25"/>')
                        line(*prev, px, py, color, 'stroke-width="2"' if kind == 'line' else '')
                    dot(px, py, color, tip)
                    prev = px, py
    elif kind == 'heatmap':
        names, matrix = spec['names'], spec['matrix']
        cell_w, cell_h = min(150, (x1 - x0) / len(names)), (y1 - y0) / len(names)
        for i, name in enumerate(names):
            render_text(x0 + (i+.5)*cell_w, y1+19, str(name)[:19], anchor='middle')
            render_text(x0-7, y0 + (i+.5)*cell_h, str(name)[:12], anchor='end')
        for i, row in enumerate(matrix):
            for j, val in enumerate(row):
                x, y = x0 + j*cell_w, y0 + i*cell_h
                color = grid if val is None else colors[0 if val >= 0 else 2]
                label = '—' if val is None else f'{val:.3f}'
                opacity = 1 if val is None else .13 + float(abs(val)) * .42
                rect(x, y, cell_w - 2, cell_h - 2, color, f'{names[i]} / {names[j]}: {label}', f'opacity="{opacity:.2f}"')
                render_text(x+cell_w/2, y+cell_h/2+3, label, anchor='middle', fill=ink)
    elif kind == 'scatter':
        pairs = spec['pairs']
        lo, hi = min(x for x, _ in pairs), max(x for x, _ in pairs)
        lo_y, hi_y = min(y for _, y in pairs), max(y for _, y in pairs)
        fit = spec['fit']
        if fit and lo < hi:
            left, right = (fit[0]*x + fit[1] for x in (lo, hi))
            lo_y, hi_y = min(lo_y, left, right), max(hi_y, left, right)
        y = yscale(lo_y, hi_y)
        def xscale(x):
            return x0 + (x1-x0) * relative(x, lo, hi) if lo != hi else (x0+x1)/2
        if fit and lo < hi:
            line(xscale(lo), y(left), xscale(hi), y(right), colors[1], 'stroke-dasharray="5 4"')
        for x, value in pairs:
            dot(xscale(x), y(value), colors[0], f'{spec["names"][0]}: {x}; {spec["names"][1]}: {value}')
        for i in range(5 if lo < hi else 1):
            val = lo + (hi-lo)*i/4
            render_text(xscale(val), y1+19, f'{val:.5g}', anchor='middle')
        render_text(x0, 45, spec['names'][1], fill=ink)
        render_text(x1, 258, spec['names'][0], anchor='end', fill=ink)
    elif kind == 'funnel':
        points = spec['points']
        base = points[0][1]
        pitch = (y1 - y0) / len(points)
        for i, (row, value) in enumerate(points):
            w = (x1-x0)*.66*float(value/base)
            y = y0+pitch*i
            rect((x0+x1-w)/2, y, w, max(1, pitch-2), colors[i % len(colors)], f'行 {row}：{value}')
            if len(points) <= 12 or i % 2 == 0 or i == len(points)-1:
                render_text(x0, y+min(pitch, 14)-1, f'行 {row}', size=min(11, max(7, pitch)))
                render_text(x1, y+min(pitch, 14)-1, f'{value/base:.1%}', anchor='end', size=min(11, max(7, pitch)), fill=ink)
        render_text(x1, 246, '相对首行保留率', anchor='end')
    else:
        points = spec['points']
        if kind == 'pareto':
            y = yscale(ZERO, max(v for _, v in points))
            xpos, step = x_axis(len(points))
            total, cumulative, prev = sum(v for _, v in points), ZERO, None
            for i, (row, v) in enumerate(points):
                px, py = xpos(i), y(v)
                rect(px - step*.32, py, step*.64, max(1, y1-py), colors[0], f'行 {row}：{v}')
                cumulative += v
                cy = y1-(y1-y0)*float(cumulative/total)
                if prev:
                    line(*prev, px, cy, colors[2])
                dot(px, cy, colors[2], f'行 {row} · 累计 {cumulative/total:.2%}')
                prev = px, cy
                mark_row(i, len(points), px, row)
            for i in range(5):
                render_text(x1+7, y1-(y1-y0)*i/4+3, f'{i*25}%', fill=colors[2])
        else:
            y = yscale(min(ZERO, *(v for _, v in points)), max(ZERO, *(v for _, v in points)))
            xpos, step = x_axis(len(points)+1)
            previous = ZERO
            for i, (row, v) in enumerate([*points, ('末值', points[-1][1])]):
                base = previous if isinstance(row, int) else ZERO
                if i and i < len(points):
                    line(xpos(i-1)+step*.31, y(base), xpos(i)-step*.31, y(base), muted, 'stroke-dasharray="3 3"')
                rect(xpos(i)-step*.31, min(y(v), y(base)), step*.62, max(1, abs(y(v)-y(base))),
                     colors[1 if i in {0, len(points)} else 0 if v >= base else 2],
                     f'行 {row} · 变化 {v-base} · 当前 {v}' if i < len(points) else f'末值 {v}')
                previous = v
                mark_row(i, len(points)+1, xpos(i), row)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{title}" '
            f'font-family="system-ui, sans-serif" data-kind="{kind}" data-theme="{theme}">'
            f'<title>{title}</title><desc>{note}</desc><rect width="{width}" height="{height}" fill="{paper}"/>'
            + ''.join(shapes) + '</svg>')


def render_charts(evidence: list[dict], theme: str = 'light') -> str:
    specs = chart_specs(evidence)
    if not specs:
        return ''
    figures = [f'<figure class="data-chart"><h3>{_label(spec["title"])} · {CHART_NAMES[spec["kind"]]}</h3>'
               f'{render_svg(spec, theme)}<figcaption>{_label(spec["note"])}</figcaption></figure>' for spec in specs]
    return '<section class="charts"><h2>可核对的数据图表</h2>' + ''.join(figures) + '</section>'
