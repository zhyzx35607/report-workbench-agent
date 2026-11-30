"""Report layouts and deterministic, evidence-linked domain tables."""
from __future__ import annotations

import math
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal

TemplateId = Literal['study', 'comparison', 'overview', 'finance', 'ab', 'risk']
TEMPLATES = {
    'study': {'name': '学习复盘', 'goal': '核对学习投入、资料覆盖和记录缺口，提出需要本人补充的复盘问题。',
              'section': '投入与资料证据', 'next': '复盘问题',
              'questions': ['哪些记录对应已完成的练习或产出？请结合原文补充。', '投入变化是否有记录范围或单位变化？', '下次计划如何验证学习结果？规则模式不代替本人评价效果。']},
    'comparison': {'name': '数据对比', 'goal': '比较同名数值列的确定性统计，保留资料来源；不假设单位和样本可比。',
                   'section': '逐份统计与对比依据', 'next': '可比性核验',
                   'questions': ['同名列的单位、采样时间与口径是否一致？', '缺失行、记录数变化是否影响总量比较？', '差值仅反映所提交数据，不证明趋势或因果。']},
    'overview': {'name': '资料综述', 'goal': '整理资料目录、标题和有限摘录，列出覆盖范围与未核验信息。',
                 'section': '资料索引与原文依据', 'next': '资料缺口',
                 'questions': ['哪些结论只出现在未摘录的后文？请回看原文件。', '不同资料是否存在互相矛盾的定义或记录？规则模式不自动判断。', '继续分析前需补充哪些日期、背景或来源说明？']},
    'finance': {'name': '财务 / 经营异动归因', 'goal': '量化基准与本期差异，在口径一致的维度上拆解净变动。',
                'section': '经营指标与原始凭据', 'next': '归因核验与经营动作',
                'questions': ['维度是否互斥且覆盖全部样本？', '基准和本期的币种、含税口径与统计边界是否一致？', '业务原因需用原始事件和负责人复核。']},
    'ab': {'name': '实验 A/B 检验', 'goal': '核对分组分母、转化率和实验假设，计算两独立比例的双侧检验。',
           'section': '实验输入与样本证据', 'next': '实验决策与复验条件',
           'questions': ['是否提前确定主指标、样本窗口和停止条件？', '是否存在重复用户、分流异常、同时比较多项指标？', '统计显著性不能代替对实际业务价值与负面指标的评估。']},
    'risk': {'name': '项目风险与里程碑周报', 'goal': '整理里程碑的负责人、日期和状态，提升风险跟踪的可核验性。',
             'section': '项目资料与更新依据', 'next': '管理动作与下周核对',
             'questions': ['请明确阻塞事项的解除条件与决策负责人。', '请确认里程碑日期、资源依赖和最新状态。', '新出现的风险是否需要升级或改变下周计划？']},
}

_FIELDS = {
    'dimension': {'dimension', 'category', 'segment', '维度', '类别', '分组'},
    'baseline': {'baseline', 'previous', '基准', '上期', '预算'},
    'current': {'current', 'actual', '本期', '实际'},
    'variant': {'variant', 'group', '版本', '组别', '实验组'},
    'trials': {'trials', 'sample_size', 'users', '样本数', '曝光数'},
    'successes': {'successes', 'conversions', '转化数', '成功数'},
    'milestone': {'milestone', 'task', '里程碑', '任务'},
    'owner': {'owner', 'assignee', '负责人'},
    'due': {'due', 'deadline', '计划日期', '截止日期'},
    'status': {'status', '状态'},
    'risk': {'risk', 'blocker', '风险', '阻塞'},
}


def _field(values, field):
    matches = [value for label, value in values.items() if str(label).strip().casefold() in _FIELDS[field]]
    return matches[0] if len(matches) == 1 else None


def _decimal(value):
    if value is None:
        return None
    try:
        n = Decimal(str(value))
        return n if n.is_finite() and abs(n) <= Decimal('1e100') and n.as_tuple().exponent >= -100 else None
    except InvalidOperation:
        return None


def _source_records(items):
    for item in items:
        analysis = item['analysis']
        for table in analysis.get('tables') or [analysis]:
            name = item['source']['name']
            if table.get('name'):
                name += f" / {table['name']}"
            for record in table.get('records', []):
                yield f"{name} · 行 {record['row']}", record['values']


def _table(headers, rows, cell):
    return ['| ' + ' | '.join(headers) + ' |', '|' + '---|' * len(headers),
            *['| ' + ' | '.join(cell(value) for value in row) + ' |' for row in rows]]


def _finance(records, cell):
    changes = []
    for source, values in records:
        baseline = _decimal(_field(values, 'baseline'))
        current = _decimal(_field(values, 'current'))
        if baseline is not None and current is not None:
            dimension = _field(values, 'dimension') or '未命名维度'
            changes.append((source, dimension, baseline, current, current - baseline))
    lines = ['', '## 基准与本期的变动桥', '',
             '读取证据样本中的 baseline/基准 和 current/本期 列；此处的归因是变动的算术拆解。']
    if not changes:
        return lines + ['', '没有发现可配对的基准值与本期值；请补充 dimension、baseline、current 列。']
    net = sum(row[4] for row in changes)
    lines.extend(['', f'所列记录合计变动：**{net}**。净额为零时无贡献率；相反方向变动会使贡献率超出 0%–100%。', ''])
    changes.sort(key=lambda row: abs(row[4]), reverse=True)
    return lines + _table(['证据', '维度', '基准', '本期', '变动', '对净变动贡献'],
                          [(*row, f'{row[4]/net:.2%}' if net else '—') for row in changes], cell)


def _ab(records, cell):
    lines = ['', '## 样本、转化与显著性', '', '读取证据样本中的 variant、trials、successes（或对应中文列）。两组顺序采用版本标签排序；差值为第二组减第一组。', '']
    variants = defaultdict(lambda: [0, 0, []])
    rejected = []
    for source, values in records:
        variant = _field(values, 'variant')
        n, s = (_decimal(_field(values, k)) for k in ('trials', 'successes'))
        if variant is None and n is None and s is None:
            continue
        if not variant or n is None or s is None or n != int(n) or s != int(s) or not 0 <= s <= n or n <= 0:
            rejected.append(source)
            continue
        total = variants[str(variant)]
        total[0] += int(n)
        total[1] += int(s)
        total[2].append(source)
    if variants:
        lines.extend(_table(['版本', '样本', '转化', '观察转化率', '来源'],
                            [(variant, n, s, f'{Decimal(s)/n:.4%}', '；'.join(refs))
                             for variant, (n, s, refs) in sorted(variants.items())], cell))
    if rejected:
        lines.extend(['', '实验列不完整或样本/转化数无效：' + '；'.join(cell(ref) for ref in rejected)])
    if rejected or len(variants) != 2:
        return lines + ['', '双侧检验需要恰好两组有效的独立样本；当前证据无法完成检验。']
    (_, (na, sa, _)), (_, (nb, sb, _)) = sorted(variants.items())
    delta = Decimal(sb)/nb - Decimal(sa)/na
    lines.extend(['', f'转化率差：**{delta*100:.4f} 个百分点**。'])
    if min(sa, na-sa, sb, nb-sb) < 5:
        return lines + ['', '任一组的成功或失败少于 5；正态近似不适用，未计算 p 值。']
    pa, pb = Decimal(sa)/na, Decimal(sb)/nb
    pooled = Decimal(sa+sb)/(na+nb)
    se = (pooled*(1-pooled)*(Decimal(1)/na+Decimal(1)/nb)).sqrt()
    z = delta/se
    p = math.erfc(float(abs(z))/math.sqrt(2))
    margin = Decimal('1.959963984540054') * (pa*(1-pa)/na + pb*(1-pb)/nb).sqrt()
    return lines + ['', f'双侧两比例 Z 检验：**z = {z:.5g}，p = {p:.5g}**。',
                    f'未合并正态近似 95% 区间（百分点）：**[{(delta-margin)*100:.4f}, {(delta+margin)*100:.4f}]**。',
                    '上述检验假设两组中的观测相互独立；如跨资料汇总，需人工确认记录互不重叠。']


def _risk(records, cell):
    planned, exceptions = [], []
    for source, values in records:
        milestone = _field(values, 'milestone')
        if not milestone:
            continue
        owner, due, status, risk = (_field(values, k) for k in ('owner', 'due', 'status', 'risk'))
        planned.append((source, milestone, owner or '待指定', due or '待确认', status or '待确认'))
        if risk or str(status).strip().casefold() in {'blocked', 'at risk', '阻塞', '风险'} or not owner or not due:
            exceptions.append((source, milestone, owner or '待指定', risk or ('缺少负责人或日期' if not owner or not due else status)))
    lines = ['', '## 里程碑看板', '', '以下重列证据中的里程碑、负责人、日期与状态，不从当前日期推断逾期。', '']
    if not planned:
        return lines + ['未找到含 milestone / 里程碑 的记录；可补充 owner、due、status、risk 列。']
    lines.extend(_table(['证据', '事项', '负责人', '计划日期', '状态'], planned, cell))
    return lines + ['', '## 阻塞与待协调事项', ''] + (
        _table(['证据', '事项', '负责人', '风险 / 数据缺口'], exceptions, cell)
        if exceptions else ['样本中没有显式阻塞或缺失负责人/日期的里程碑。'])


def template_sections(template: TemplateId, items: list[dict], cell) -> list[str]:
    """Return template-specific Markdown sections for the current evidence."""
    if template == 'study':
        documents = sum(item['analysis']['type'] == 'document' for item in items)
        return ['', '## 本次记录概况', '', f'本次包含 {len(items)-documents} 份表格和 {documents} 份文字资料。统计描述投入记录，不评价学习成效。']
    if template == 'overview':
        return ['', '## 覆盖范围', '', f'本次 {len(items)} 份资料；文档仅取前 5 段、每段最多 420 字符，不能代替全文综述。']
    if template == 'comparison':
        groups = defaultdict(list)
        for item in items:
            for col in item['analysis'].get('columns', []):
                if col['type'] == 'numeric':
                    groups[col['name']].append((item['source']['name'], col))
        rows = [(name, source, col['nonempty'], col['total'], col['mean'], col['median'])
                for name, group in groups.items() if len(group) > 1 for source, col in group]
        return ['', '## 同名数值列对照', '', '仅并排展示同名列；单位、时间范围、样本口径须人工确认。', ''] + (
            _table(['列', '来源', '非空数', '合计', '平均值', '中位数'], rows, cell)
            if rows else ['没有两份表共同具备同名数值列；保留各自统计。'])
    records = list(_source_records(items))
    with localcontext() as context:
        context.prec = 220
        return {'finance': _finance, 'ab': _ab, 'risk': _risk}[template](records, cell)
