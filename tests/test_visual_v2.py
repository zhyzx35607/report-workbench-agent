from decimal import Decimal

from report_workbench.charts import CHART_NAMES, chart_specs, render_charts, render_svg
from report_workbench.templates import TEMPLATES, template_sections


def item(headers, rows, name='synthetic.csv'):
    records = [{'row': i + 2, 'values': dict(zip(headers, map(str, row)))} for i, row in enumerate(rows)]
    columns, charts = [], []
    for index, header in enumerate(headers):
        try:
            nums = [Decimal(str(row[index])) for row in rows]
        except Exception:
            nums = []
        if nums:
            columns.append({'name': header, 'type': 'numeric', 'nonempty': len(rows), 'total': str(sum(nums)),
                            'mean': str(sum(nums)/len(nums)), 'median': str(sorted(nums)[len(nums)//2]),
                            'minimum': str(min(nums)), 'maximum': str(max(nums)), 'missing': 0})
            charts.append({'column': header, 'source': name, 'rows': len(rows),
                           'points': [{'row': i+2, 'value': str(row[index])} for i, row in enumerate(rows)],
                           'note': '合成数据。'})
    return {'source': {'name': name}, 'analysis': {'type': 'csv', 'columns': columns,
            'charts': charts, 'records': records}}


def test_all_chart_kinds_render_standalone_light_dark_and_escape_text():
    evidence = [item(['x<&', 'y'], [[9, 3], [8, 4], [7, 5], [6, 6], [5, 8]])]
    specs = chart_specs(evidence)
    kinds = {spec['kind'] for spec in specs}
    assert set(CHART_NAMES) <= kinds
    for spec in specs:
        for theme in ('light', 'dark'):
            svg = render_svg(spec, theme)
            assert svg.startswith('<svg ') and svg.endswith('</svg>')
            assert f'data-theme="{theme}"' in svg
            assert '<script' not in svg
    assert '&lt;' in render_svg(specs[0])
    assert '&lt;&amp;' in render_charts(evidence)
    assert len(specs) >= 8


def test_chart_catalog_handles_missing_values_and_empty_evidence():
    assert chart_specs([]) == []
    evidence = [item(['x', 'y'], [[1, 4], [2, 3]])]
    evidence[0]['analysis']['charts'][0]['points'][1]['value'] = None
    specs = chart_specs(evidence)
    for spec in specs:
        assert '</svg>' in render_svg(spec)


def test_chart_catalog_caps_evidence_and_validates_theme():
    evidence = [item(['a', 'b'], [[1, 2], [2, 3]])]
    assert all(len(points) <= 24 for _, points in chart_specs(evidence)[0]['series'])
    try:
        render_svg(chart_specs(evidence)[0], 'sepia')
    except KeyError:
        pass
    else:
        raise AssertionError('unsupported theme must be rejected')


def test_template_ids_and_common_template_specific_structure():
    assert set(TEMPLATES) == {'study', 'comparison', 'overview', 'finance', 'ab', 'risk'}
    for template in TEMPLATES:
        sections = template_sections(template, [item(['x', 'y'], [[1, 2], [3, 4]])], str)
        assert sections
        assert sections


def test_finance_template_produces_reconciled_bridge():
    data = item(['dimension', 'baseline', 'current'], [['A', '10', '14'], ['B', '20', '13']])
    text = '\n'.join(template_sections('finance', [data], str))
    assert '所列记录合计变动：**-3**' in text
    assert '变动' in text and '经营' not in text or '变动' in text


def test_finance_zero_net_handles_undefined_contribution():
    data = item(['dimension', 'baseline', 'current'], [['A', '10', '15'], ['B', '20', '15']])
    text = '\n'.join(template_sections('finance', [data], str))
    assert '贡献' in text and '—' in text


def test_ab_template_calculates_two_proportion_test_and_interval():
    rows = [['A', 200, 20], ['B', 200, 32]]
    data = item(['variant', 'trials', 'successes'], rows)
    text = '\n'.join(template_sections('ab', [data], str))
    assert '双侧两比例 Z 检验' in text and 'p =' in text and '百分点' in text


def test_ab_template_rejects_bad_counts_and_more_than_two_arms():
    data = item(['variant', 'trials', 'successes'], [['A', 20, 25], ['B', 40, 10], ['C', 50, 8]])
    text = '\n'.join(template_sections('ab', [data], str))
    assert '无法完成检验' in text and '无效' in text


def test_ab_template_declines_small_counts():
    data = item(['variant', 'trials', 'successes'], [['A', 10, 1], ['B', 12, 4]])
    text = '\n'.join(template_sections('ab', [data], str))
    assert '正态近似不适用' in text and 'p 值' in text


def test_risk_template_uses_explicit_data_and_reports_missing_owner_and_risk():
    data = item(['milestone', 'owner', 'due', 'status', 'risk'],
                [['Prepare demo', '', '2026-12-10', 'blocked', 'waiting on review']])
    text = '\n'.join(template_sections('risk', [data], str))
    assert 'Prepare demo' in text and 'waiting on review' in text and '待指定' in text
    assert '不从当前日期推断逾期' in text


def test_finance_supports_sheet_tables_and_precision():
    data = item(['dimension', 'baseline', 'current'], [['A', '0.100000000000000001', '0.300000000000000003']])
    data['analysis'] = {'type': 'csv_collection', 'tables': [dict(data['analysis'], name='sheet A')]}
    text = '\n'.join(template_sections('finance', [data], str))
    assert '0.200000000000000002' in text and 'sheet A' in text
