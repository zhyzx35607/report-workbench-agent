# 纸页 · 本地报告工作台

把 CSV、JSON、SQLite 快照和 Markdown/TXT 笔记整理成有数据依据、可编辑、可追溯的报告。默认使用本地规则分析，不需要模型账号；也可配置兼容接口，让模型基于已解析的证据补充解读。

[![测试](https://github.com/zhyzx35607/report-workbench-agent/actions/workflows/test.yml/badge.svg)](https://github.com/zhyzx35607/report-workbench-agent/actions/workflows/test.yml)

![报告工作台界面](docs/screenshots/v02-workbench.jpg)

## 产品流程

1. **准备资料**：上传或粘贴 CSV、JSON、JSONL、SQLite、`.sheets` 工作表集合、Markdown 或 TXT；也可以先用页面内的合成样例。
2. **生成报告**：选择学习复盘、数据对比、资料综述、经营归因、A/B 检验或项目风险模板。规则模式会计算输入中的实际统计、索引标题并摘录原文；不会把 Markdown/TXT 摘录冒充全文语义摘要，也不会推断数据未提供的因果。
3. **核对和协作**：在 Markdown 编辑器中修改报告、保存版本、比较差异；可继续整理章节、核对引用和清单，或邀请他人通过审阅链接提交意见。
4. **交付报告**：导出 Markdown、HTML 或 PowerPoint；可在打印预览中用浏览器打印或另存为 PDF。报告表格还可单独导出为 Excel，批次可打包已完成报告。

## 快速启动

需要 Python 3.11 或更高版本。在仓库根目录运行对应命令：

Windows PowerShell：

```powershell
./start.ps1
```

macOS / Linux：

```bash
sh start.sh
```

启动后打开 <http://127.0.0.1:8767>。脚本会在系统临时目录创建并复用虚拟环境；首次运行会安装依赖，因此需要网络。之后规则模式可在无模型服务的情况下本地使用。按 `Ctrl+C` 停止服务。

### 三分钟体验

1. 打开工作台，点击“学习记录 CSV”载入合成样例；默认的“学习复盘”和规则模式可直接使用。
2. 按需修改报告标题和分析目标，点击“生成报告”。
3. 在结果中检查统计与来源，再展开 Markdown 编辑器修改内容并保存；可下载 Markdown/HTML，或打开打印预览。

样例用于演示，不代表真实业务数据。更完整的演示步骤见[三分钟演示说明](docs/resume.md)。

### 快速导出 Markdown 改动摘要

1. 打开已完成的报告，在“编辑报告 Markdown”中填写版本名称并点击“保存编辑”；修改报告后用另一个名称再次保存。
2. 在“保存版本对比”中选择较早和较新的版本，点击“比较整份报告”，按需勾选“只看变化”。
3. 点击“下载 Markdown 改动摘要”保存摘要文件。完整操作和接口说明见[报告保存版本对比](docs/report-version-compare.md)。

### 从版本差异恢复误删段落

1. 为报告初稿和修改稿分别保存版本，在“保存版本对比”中选择两版并点击“比较整份报告”。
2. 在删除内容旁点击“恢复此段：{章节标题}”，预览原文和插入位置；若位置不确定，请在下拉框中手选章节位置、报告开头或末尾。取消不会修改正文。
3. 确认后检查编辑稿，将恢复结果填写为新版本名称并点击“保存编辑”。恢复不会覆盖已有版本；完整三章示例见[报告保存版本对比](docs/report-version-compare.md)。

### 引用报告资料来源

1. 打开已完成的报告，展开“编辑报告 Markdown”。在正文中选中要添加引用的文字，或将光标放到要插入引用的位置。
2. 在“引用资料来源”中选择来源，点击“插入 / 替换选中内容”；工具会插入对应的 `[^source-N]` 标记。正文已引用来源会显示在下方。完成后点击“保存编辑”。
3. Markdown、HTML 导出，以及报告预览和打印，会把有效标记转换为正文编号链接和“资料来源”列表；列表只包含正文实际引用的来源，并提供返回正文的链接。来源 URL 仅在为有效的 HTTP(S) 地址时显示为链接。
4. PowerPoint（PPTX）导出也支持来源注脚：有效引用会显示为可点击的编号，点击后跳转到“资料来源”页；被引用的来源旁有返回链接，可跳回首次引用该来源的幻灯片。有效的 HTTP(S) 来源 URL 也可点击打开。

### 从同一张报告表格生成两张图

1. 在已完成的报告中展开“编辑报告 Markdown”。打开[区域经营月报示例](examples/report-table-chart/示例-区域经营月报.md)的源文（在 GitHub 上点 `Raw`），复制 `## 区域经营数据` 和下方整张表格（含表头和分隔行），粘贴到正文末尾，前面留一空行，点击“保存编辑”。已有表格可直接从下一步开始，无需上传文件。
2. 在“报告表格”中找到“区域经营数据”下的 6 行表格，点击旁边的“生成图表”。分类列选“区域”，数值列选“销售额（万元）”，汇总方式选“求和”，按“数值从高到低”绘制柱状图，标题填“各区域销售额”，单位填“万元”。展开“预览底层汇总表”，核对华东为 182.4，再点“插入当前报告”。
3. 再点同一张表旁的“生成图表”，仍按“区域”求和，数值列改为“新增客户（人）”，按“原始顺序”绘制折线图，标题填“各区域新增客户”，单位填“人”。东北的 `—` 表示缺失，折线应在此断开。再次点“插入当前报告”，再点“保存编辑”。
4. 重新打开报告，确认两张图都在来源表格所在的章节。试把源表中东北的 `—` 改为 `35`，在编辑器里核对折线补上了该点、销售额柱状图不变。也可点“刷新表格与图表”立即重算。点击“保存编辑”后，在报告预览中检查结果再导出。

**来源变动时**，缺失值不会补成零，计数也只统计有效数值。编辑表格时请保留上方的 `<!-- report-table:… -->` 标记。若删除来源、复制出重复标记或移除所选列，图表会说明原因，不会猜测来源或沿用旧值。在原图上点“编辑”，重新选择来源表格和列，再点“保存图表修改”→“保存编辑”，不必删除重建。

**导出格式**：报告预览、打印和导出的 HTML 都在来源表格下方显示静态 SVG 图和汇总表。点击“制作演示文稿”并勾选图表，PowerPoint（PPTX）会嵌入对应的 PNG 图片。Markdown 保留图表说明和汇总表，Excel 工作簿只导出勾选的源表。

## 配置与安全

| 环境变量 | 用途 | 默认值 |
| --- | --- | --- |
| `REPORT_DATA_DIR` | SQLite 持久化目录 | `data`（数据库为 `reports.sqlite3`） |
| `REPORT_QUEUE_CONCURRENCY` | 并发任务数，范围 1–4 | `1` |
| `REPORT_MODEL_BASE_URL` | 兼容 `/chat/completions` 的模型接口根地址 | 未设置 |
| `REPORT_MODEL_NAME` | 接口支持的模型名称 | 未设置 |
| `REPORT_MODEL_API_KEY` | 可选的 Bearer 密钥 | 未设置 |

配置模型后重启服务，页面才会启用模型模式。例如本机的 OpenAI 兼容服务：

```bash
export REPORT_MODEL_BASE_URL="http://127.0.0.1:1234/v1"
export REPORT_MODEL_NAME="你的模型名称"
# 如需认证，在本机安全设置 REPORT_MODEL_API_KEY；不要提交密钥。
sh start.sh
```

Windows PowerShell 可用 `$env:REPORT_MODEL_BASE_URL = '...'` 等语法设置环境变量。报告智能体模式还要求接口支持工具调用。模型模式会发送分析目标、文件名与哈希、CSV 统计和文档的有限摘录，不会发送未摘录的文档全文；模型文字与确定性证据分开展示，仍应人工核验。规则模式不调用模型。

服务默认只监听本机 `127.0.0.1`。应用没有内置用户账户认证；浏览器使用 `X-Workspace-Id` 区分工作区，但该标识不是认证或授权边界。不要把服务直接暴露到互联网或不可信网络；确需远程访问时，应在可信网络及具备认证、TLS 和访问控制的部署环境中运行。审阅链接持有者可查看报告并提交意见，应像凭据一样妥善保管。

## 开发与测试

安装测试依赖并运行主要测试：

```bash
python -m pip install -e '.[test]'
python -m pytest -q
python -m pytest -q report_workbench_agent/variance_brief/tests
node --test tests/ui-races.test.cjs
```

GitHub Actions 在 Python 3.11 和 3.12 上运行上述 Python 与 JavaScript 测试。固定离线评测可选运行 `python scripts/evaluate_runtime.py`；它使用本地夹具，不调用真实模型。验证范围及已知限制见[验证记录](docs/verification.md)和[离线评测结果](docs/eval-runtime-40.md)。

要实际验证表格建图和导出，请确保系统有 Chromium 和中文字体（如思源黑体或 Noto Sans CJK SC），再运行以下命令。脚本会在临时工作区启动应用，通过模板接口导入样例，在浏览器中建图、保存、重开并修改华东的数据，然后从页面下载 HTML 和 PPTX，重新打开文件核对中文标签、数值和缺失处的断线。若使用 Playwright 自带的浏览器，可省略 `--browser-path` 参数。

```bash
python -m pip install -e '.[test,slide-smoke]'
python scripts/smoke_report_table_chart.py --browser-path /路径/到/chromium
```

## 深入阅读

- [报告模板操作指南](docs/report-templates-walkthrough.md)
- [报告版本比较](docs/report-version-compare.md)
- [报告刷新流程](docs/report-refresh-walkthrough.md)
- [KPI 场景预测](docs/scenario-forecast-walkthrough.md)
- [预算差异分析](docs/budget-variance-walkthrough.md)
- [章节大纲导出](docs/outline-export-walkthrough.md)
- [示例数据与专项说明](examples/)

项目采用 MIT 许可证，详见 [LICENSE](LICENSE)。
