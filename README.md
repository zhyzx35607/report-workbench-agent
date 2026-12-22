# 纸页 · 本地报告工作台

把 CSV、JSON、SQLite 快照和 Markdown/TXT 笔记整理成有数据依据、可编辑、可追溯的报告。默认使用本地规则分析，不需要模型账号；也可配置兼容接口，让模型基于已解析的证据补充解读。报告完成后，还可按章节查看正文实际引用的资料来源，并导出 Markdown 来源清单。

[![测试](https://github.com/zhyzx35607/report-workbench-agent/actions/workflows/test.yml/badge.svg)](https://github.com/zhyzx35607/report-workbench-agent/actions/workflows/test.yml)

![报告工作台界面](docs/screenshots/v02-workbench.jpg)

## 功能亮点

- **本地优先分析**：规则模式可在不配置模型账号的情况下生成报告；需要时可配置兼容接口，让模型基于已解析的资料补充解读。
- **可核对、可编辑**：报告支持 Markdown 编辑、版本保存与比较，也可按章节查看正文实际引用的资料来源。
- **多格式交付**：支持 Markdown、HTML、单文件离线 HTML、PDF、PowerPoint 和 Word；表格可另存为 Excel。
- **离线分享**：可从已有 Markdown 报告通过命令行导出单文件 HTML，用浏览器打开、搜索正文、阅读和打印。
- **按需导出章节**可按编号选取 Markdown 报告的章节，生成精简 Markdown 或单文件离线 HTML。 [操作示例](#按章节导出-markdown-报告)

## 产品流程

1. **准备资料**：上传或粘贴 CSV、JSON、JSONL、SQLite、`.sheets` 工作表集合、Markdown 或 TXT；也可以先用页面内的合成样例。
2. **生成报告**：选择学习复盘、数据对比、资料综述、经营归因、A/B 检验或项目风险模板。规则模式会计算输入中的实际统计、索引标题并摘录原文；不会把 Markdown/TXT 摘录冒充全文语义摘要，也不会推断数据未提供的因果。
3. **核对和协作**：在 Markdown 编辑器中修改报告、保存版本、比较差异；可继续拖拽整理章节、按章节查看报告实际引用的来源、核对引用和清单，或邀请他人通过审阅链接提交意见。
4. **交付报告**：导出 Markdown、HTML、[离线 HTML](#下载离线-html)、PDF、PowerPoint 或所选保存版本的 Word；PDF 导出会应用保存的打印版式。报告表格还可单独导出为 Excel，批次可打包已完成报告。

## 安装与运行

### 一键运行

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

### 手动安装依赖与启动

也可以在系统临时目录自行创建虚拟环境并安装。macOS / Linux：

```bash
report_workbench_venv="${TMPDIR:-/tmp}/venv/report-workbench-agent"
python3 -m venv "$report_workbench_venv"
. "$report_workbench_venv/bin/activate"
python -m pip install -e .
python -m report_workbench
```

Windows PowerShell：

```powershell
$reportWorkbenchTemp = if ($env:TMPDIR) { $env:TMPDIR } else { $env:TEMP }
$reportWorkbenchVenv = Join-Path $reportWorkbenchTemp 'venv\report-workbench-agent'
py -3.11 -m venv $reportWorkbenchVenv
& (Join-Path $reportWorkbenchVenv 'Scripts\Activate.ps1')
python -m pip install -e .
python -m report_workbench
```

启动后同样访问 <http://127.0.0.1:8767>；结束服务按 `Ctrl+C`。

### 按章节导出 Markdown 报告

在已激活的 Python 3.11 或更高版本的环境中，从仓库根目录安装项目并列出示例报告的章节。 [试点复盘报告示例](examples/selected_chapters/report.md)

```bash
python -m pip install -e .
python -m report_workbench report-sections "examples/selected_chapters/report.md"
```

选择编号 `1` 的“试点概况”和编号 `4` 的第二个“复盘记录”，分别导出为 Markdown 和离线 HTML。也可把示例路径换成自己的 Markdown 报告。

```bash
python -m report_workbench export-sections "examples/selected_chapters/report.md" --section 1 --section 4 --format markdown --output "artifacts/selected-chapters/节选.md"
python -m report_workbench export-sections "examples/selected_chapters/report.md" --section 1 --section 4 --format offline-html --output "artifacts/selected-chapters/节选.offline.html"
```

章节编号以当前报告的标题层级和顺序为准，例如 `1.1` 表示第一章下的第一个小节。重复指定 `--section` 可选多章，选择父章节会包含其所有子章节。导出内容按源报告顺序排列，重叠部分只写入一次。两种格式默认根据节选内容生成目录，可加 `--no-toc` 省略。命令在本机只读源稿，并自动创建所需的输出目录。

可用支持 Markdown 的编辑器预览 `节选.md`，也可双击 `节选.offline.html` 在浏览器中阅读。断网时仍可使用 HTML 文件的目录和正文搜索。

**敏感内容**会随所选章节的正文一并导出，节选不会自动脱敏。分享前请手动脱敏并核对生成的文件。

使用上面的基础安装即可从仓库根目录运行命令行冒烟验证。

```bash
python scripts/smoke_report_selected_chapters.py
```

脚本通过 `report-workbench` 验证章节列表、导出顺序、重叠去重和两种格式，并逐字节核对源稿。脚本在系统临时目录下创建 `report-selected-chapters-*` 子目录，保存 `selected-report.md`、`selected-report.offline.html` 和 `smoke-output.log`，并打印实际路径。可用 `--output-dir DIR` 指定父目录。

在断网的 Chromium 中核对目录跳转和正文搜索，可运行选装的浏览器验证。 [浏览器依赖准备](#浏览器依赖准备)

### 三分钟体验

1. 打开工作台，点击“学习记录 CSV”载入合成样例；默认的“学习复盘”和规则模式可直接使用。
2. 按需修改报告标题和分析目标，点击“生成报告”。
3. 在结果中检查统计与来源，再展开 Markdown 编辑器修改内容并保存；可下载 Markdown/HTML，或打开打印预览。

样例用于演示，不代表真实业务数据。更完整的演示步骤见[三分钟演示说明](docs/resume.md)。

### 下载离线 HTML

1. 打开已完成的报告。如果修改过报告正文，先点击“保存编辑”。按需调整“显示章节目录”。
2. 在“报告与证据”区域点击 **↓ HTML** 下载普通 HTML，或点击 **下载离线 HTML** 获取单文件版本。离线文件名为 `报告-<报告编号前 8 位>.offline.html`。
3. 双击下载的 HTML 文件即可在本地浏览器中打开。离线版本在工作台停止、断网时仍可查看和搜索报告正文、表格与代码，也可查看内嵌图表和通过报告编辑器插入的图片；目录和来源引用可以在文件内跳转，访问外部来源网页需要联网。

已有 Markdown 报告也可以直接通过命令行导出，无需启动工作台，也不会调用模型。仓库根目录且项目依赖已安装时，可用[脱敏离线报告示例](examples/offline_report/report.md)导出可搜索的单文件；输出目录不存在时会自动创建：

```bash
python -m report_workbench export-report "examples/offline_report/report.md" --format offline-html --output "./exports/report.offline.html"
```

命令完成后，在文件管理器中打开仓库根目录下的 `exports` 文件夹，双击 `report.offline.html`，即可用本地浏览器阅读或打印：

- 在正文搜索框输入中文词语（例如“复核”），即可查找正文、表格单元格和代码块中的文字；搜索不会只匹配标题。
- 查看命中数，使用“上一处”“下一处”逐个跳转；当前命中会以不同的高亮标出，便于确认所在位置。
- 点击“清空”移除搜索结果和高亮，恢复正常目录导航。目录及指向文件内来源说明的链接仍可在断网时跳转。

搜索完全在浏览器内进行，不上传报告内容，也不需要启动工作台或新增服务。离线文件内含所需脚本和样式，不依赖外部脚本、样式表、字体或其他网络资源；报告正文、目录、表格和代码块都保存在该文件中。远程图片不会被下载或打包，导出时会以提示文字代替并标出原图地址；普通外部来源链接仍保留，但访问目标网页需要联网。

可在仓库根目录运行以下冒烟验证，通过正式导出命令生成报告，再检查断网浏览器中的搜索和目录跳转。验证需要 Playwright 与已安装的 Chromium，脚本复用本机浏览器，不自动下载：

```bash
python scripts/smoke_report_offline_search.py
```

### 从离线 HTML 分别下载表格 CSV

离线报告中的每张表都可以单独下载为 CSV。先安装项目和 Playwright 冒烟验证依赖，再用正式 CLI 导出[表格 CSV 示例报告](examples/offline_table_csv/report.md)：

```bash
python -m pip install -e '.[slide-smoke]'
python -m report_workbench export-report "examples/offline_table_csv/report.md" --format offline-html --output "./exports/offline-table-report.offline.html"
```

在浏览器中打开生成的 `exports/offline-table-report.offline.html`，每张表下方都有“下载此表 CSV”按钮；点击按钮只会下载对应的那张表。示例共有两张表：第 1 张“区域复核”表头为 `区域`、`复核说明`、`状态`，第 2 张“渠道跟进”表头为 `渠道`、`跟进记录`、`负责人`。下载后用 CSV 读取器解析，关键单元格应为：

- 第 1 张表“华东”行的复核说明是 `客户备注含中文逗号，先核凭证，再核金额。`；“华南”行保留英文逗号，值为 `原文包含英文逗号, 用于区分字段中的逗号。`。
- 第 1 张表“西南”行的复核说明是 `首行：库存数量\n次行：入库凭证`；第 2 张表“电商”行的跟进记录是 `平台服务费：待核验\n优惠券：需补凭证`。这里的 `\n` 表示 CSV 解析后单元格值中的换行符；Markdown 表格使用 `&#10;` 表示单元格内换行。
- 第 2 张表“直营网点”行的跟进记录是 `记录显示 "已核对"，仍需抽查。`，其中双引号应保留；负责人字段使用脱敏标识“复核组A”和“复核组B”。

可在仓库根目录运行离线下载冒烟验证。它通过正式 CLI 导出，再在断网 Chromium 中分别下载两张表，并在搜索高亮前后核对 CSV 内容。验证需要 Playwright 和本机已缓存的 Chromium；脚本不会下载浏览器：

```bash
python -m playwright install chromium
python scripts/smoke_report_offline_table_csv.py
```

如果出现 `No module named 'playwright'`，请在运行脚本的同一 Python 环境安装项目及浏览器冒烟依赖：`python -m pip install -e '.[slide-smoke]'`。如果提示找不到 Chromium，再运行 `python -m playwright install chromium`。脚本会复用 Playwright 缓存中的浏览器，并把 HTML 与 CSV 样本保留在系统临时目录中。

### 从 Markdown 报告导出表格 CSV

安装项目后，在仓库根目录运行这组命令。命令只在本机读取报告并写出 CSV，不启动工作台、不调用模型，也不会修改原报告。输出写入 `TMPDIR` 下的新目录，默认使用 `/tmp`。 [脱敏中文多章节示例](examples/report_tables/脱敏中文多章节示例.md)

```bash
report_table_sample="examples/report_tables/脱敏中文多章节示例.md"
report_table_output="$(mktemp -d "${TMPDIR:-/tmp}/report-table-csv.XXXXXX")"
report-workbench report-tables "$report_table_sample"
report-workbench export-table-csv "$report_table_sample" --table 2 --output "$report_table_output/渠道复核.csv"
report-workbench export-table-csv "$report_table_sample" --all --output-dir "$report_table_output/全部表格"
```

也可把命令开头的 `report-workbench` 替换成 `python -m report_workbench`。表格按文档顺序从 1 开始编号，清单显示每张表的标题、章节路径、表头和数据行数。示例中的第 1 张和第 2 张表使用相同的表头，可凭章节路径区分。`--table 2` 将第 2 张表写入 `渠道复核.csv`。`--all` 在 `全部表格` 目录生成 `表格-01.csv`、`表格-02.csv` 和 `表格-03.csv`。

CSV 采用带 BOM 的 UTF-8 编码，保留同名表头和空字段。含逗号或双引号的字段用双引号包裹，字段内的双引号写成两个。Markdown 中的 `A\|B` 导出为 `A|B`。`00123`、`12.50`、`-3.00` 等数字及符合数值格式的千分位、百分比和科学计数法均保留原写法。在 Excel 等表格软件中，可通过“导入 CSV/文本”指定列类型，例如将“记录编号”设为文本以保留前导零。

导出时，表头和数据中的公式样式文本会加上前置单引号，例如 `=SUM(1,2)` 的 CSV 字段值为 `'=SUM(1,2)`。判断时会跳过前导空白并检查 `=`、`+`、`-` 或 `@` 前缀，前导空白中的制表符、回车和换行也会触发这一处理。

可在仓库根目录运行冒烟验证，检查清单、单表 CSV 和错误路径，并逐字节核对源报告。脚本将导出文件和 `cli.log` 保存在系统临时目录下的 `report-table-csv-export-*` 子目录，并打印实际路径。可用 `--output-dir DIR` 指定父目录。

```bash
python scripts/smoke_report_table_csv_export.py
```

另可运行 `python scripts/smoke_report_table_csv.py` 验证错误提示和离线 HTML 导出。

### 从报告提取待办并导出清单

命令按行读取 UTF-8 Markdown 报告，用本地规则生成可勾选清单，不启动工作台、不调用模型。识别线索包括未勾选任务项（`- [ ]`）、负责人或截止日期字段、任务正文行首的 `@陈敏` 负责人标记，以及“请核实库存”等明确任务语气。建议明确写出 `负责人：陈敏；截止日期：2026-12-28`；普通人名不会自动成为负责人，也不会根据上下文补齐信息或把“本月底”等日期换算为具体日期，结果仍需人工核对。

例如，`- @陈敏 补齐预算说明` 可独立识别为任务，但正文中途出现的 `@陈敏` 不会单独触发识别。明确未勾选的 `- [ ] 核查已完成任务的交付凭证` 也会保留，不会因包含“已完成”等状态字样而丢失。

例如，将以下内容保存为 `报告.md`：

```markdown
# 月度经营报告

## 后续安排

- [ ] 复核华东销售数据；负责人：陈敏；截止日期：2026-12-28
- [ ] 核实南区库存
```

在仓库根目录、项目依赖已安装时运行。第一条在终端查看清单，第二条写入 Markdown 文件；`--output` 可简写为 `-o`，安装项目后也可将 `python -m report_workbench` 换成 `report-workbench`：

```bash
python -m report_workbench export-action-items 报告.md
python -m report_workbench export-action-items 报告.md --output 待办清单.md
```

上述示例生成的清单如下。每项保留章节路径和从 1 开始的源文件行号（包含空行）；缺失的负责人或截止日期显示为“未注明”，不会因此丢弃任务。没有标题时，章节显示为“未分章”。

```markdown
# 待办清单

> 来源报告：`报告.md`

共识别到 2 项待办：

## 1. 月度经营报告 / 后续安排

- [ ] 复核华东销售数据；负责人：陈敏；截止日期：2026-12-28
  - 负责人：陈敏
  - 截止日期：2026-12-28
  - 原文位置：月度经营报告 / 后续安排，第 5 行

## 2. 月度经营报告 / 后续安排

- [ ] 核实南区库存
  - 负责人：未注明
  - 截止日期：未注明
  - 原文位置：月度经营报告 / 后续安排，第 6 行
```

报告为空或没有识别到待办时，清单会明确显示“未在报告中识别到待办项”。命令只读原稿；指定输出时会创建所需目录，并可覆盖已有清单，但拒绝覆盖原报告。

可在仓库根目录运行真实命令行冒烟验证，核对任务字段、缺失信息、章节和行号、空清单及原稿不变：

```bash
python scripts/smoke_report_action_items_export.py
```

### 汇编多份 Markdown 报告

至少提供两份 Markdown 报告；命令按输入顺序合并正文、生成章节目录与来源索引，并在输出目录不存在时自动创建目录。命令只读取原文件并写入汇编稿，不会修改输入文件。安装项目后也可将 `python -m report_workbench` 换为 `report-workbench`：

```bash
python -m report_workbench bundle-reports "examples/edition_compare/edition-1.md" "examples/edition_compare/edition-2.md" --output "exports/报告汇编.md"
```

### 三分钟演示提纲

以下流程使用页面内的“学习记录 CSV”和“项目笔记 MD”合成样例，全程保持规则模式，不需要模型账号。

- **0:00—0:40，生成批次。** 添加两个合成样例，保留“学习复盘”“数据对比”和“资料综述”模板，点击“创建多模板批次”。打开已完成的三份报告，比较它们的报告目标和区块。
- **0:40—1:30，核验数据。** 在学习复盘中检查投入分钟合计 260、均值 52、中位数 50，以及柱状图、行序折线图和精确值表。打开同一批次的两份报告进行对比，说明来源哈希相同且差值为 0。
- **1:30—2:10，交付报告。** 下载批次中的完成报告 ZIP，打开其中的 Markdown、HTML 和 `manifest.json`，说明压缩包只包含成功完成的报告，取消和失败状态仍保留在清单中。
- **2:10—3:00，说明边界。** 运行 `python scripts/evaluate_runtime.py`，说明 40 个固定场景用于验证安全和运行时行为，不代表模型准确率。配置了支持工具调用的接口后，再演示工具选择、公开动作记录和取消。未配置时只展示规则模式与自动化测试结果。

启动命令、预期画面和报告智能体模式的讲解见[三分钟演示说明](docs/resume.md)。

### 一页式执行摘要

报告完成后，在报告详情页找到“一页式执行摘要”。摘要版本独立保存，不会改写原报告正文。

1. 在“选择纳入摘要的报告章节”中勾选需要纳入的章节，点击“生成摘要”。摘要会整理所选章节的结论、关键数据、风险、建议和下一步行动。调整章节后需要再次点击“重新生成摘要”。
2. 在“摘要正文（Markdown）”编辑器中直接修改内容。点击“复制摘要”即可复制完整摘要；浏览器不允许自动复制时，页面会选中摘要正文，按 `Ctrl+C`（macOS 使用 `Cmd+C`）完成复制。
3. 点击“保存为新版本”保存当前摘要。选择“已保存版本”中的版本后点击“载入版本”，可以恢复该版本继续编辑。
4. 使用摘要区域的“下载 Markdown”“下载 HTML”或“打印预览”导出当前摘要。导出前如果有未保存修改，工作台会自动保存为新版本，再导出当前载入的摘要版本。修改章节选择后，需要先重新生成摘要，保存和导出按钮才会重新启用。

三种导出方式都会保留已生成和手动编辑的摘要正文。执行摘要版本与报告版本独立管理。

### 导出 Word 报告

以下用虚构的《青禾社区服务简报》演示。先在工作台点击“学习记录 CSV”，再点击“生成报告”；报告完成后展开“编辑报告 Markdown”，将编辑器内容替换为[青禾服务简报示例](examples/docx-export/示例-青禾服务简报.md)的全文。可在仓库中打开示例复制；在 GitHub 上请打开该文件并点击 `Raw` 后复制源文，不要把 Markdown 文件当作输入资料上传。

1. 在编辑器的“版本名称”中填写“青禾简报-演示版”，点击“保存编辑”。确认保存成功后，暂时在正文末尾添加“未保存草稿核验”，但不要保存这次修改。
2. 在“保存版本对比”区域的“导出 Word 版本”下拉框中选择“青禾简报-演示版”，点击“下载 Word（.docx）”。只有一个保存版本时也可直接导出，不必先比较版本。
3. 打开下载的 Word 文件，核对标题、两级中文标题、列表和表格。文件应不含刚才未保存的“未保存草稿核验”；如需继续演示，可撤销这项临时编辑。

Word 导出只读取下拉框中所选的**已保存版本**，不会导出当前未保存草稿。导出的 `.docx` 是从该版本的 Markdown 生成的可继续编辑文档：支持标题（1–6 级）、普通段落、粗体和斜体、有序及无序列表、简单表格、引用段落、代码块和嵌入图片。有效的 HTTP(S) 和 `mailto:` 普通链接会生成可点击的 Word 超链接；不支持的链接仅保留显示文字。此功能不是原始 Word 版式还原；不保留复杂页面布局、脚注、页眉页脚或其他特殊排版。

### 从 CSV 更新报告表格

打开已完成的报告，在结果区的“报告表格”区域选择 CSV 和要更新的目标表格，先预览结果，再确认更新。取消预览不会写入报告；确认后只更新所选表格，周围正文保持不变，并自动保存一个新版本。

这与[报告刷新流程](docs/report-refresh-walkthrough.md)不同：报告刷新根据已保存的模板和新 CSV 重新计算并生成报告；这里是在现有报告中更新指定表格。

### 按关联键比较两期报表

在首页打开“两期报表对比”，上传[上期样例 CSV](examples/period_comparison/baseline.csv)和[本期样例 CSV](examples/period_comparison/current.csv)，分别选择关联键列和数值列，即可按键核对两期变化，并下载 Markdown 或 CSV 结果。选择“项目”作为关联键、“金额”作为数值列。示例数据为虚构内容。

在仓库根目录且项目依赖已安装时，也可复制以下命令，通过正式命令行入口比较这两份样例：

```bash
python -m report_workbench compare-csv \
  "examples/period_comparison/baseline.csv" \
  "examples/period_comparison/current.csv" \
  --previous-key-column "项目" \
  --previous-value-column "金额" \
  --current-key-column "项目" \
  --current-value-column "金额" \
  --output "两期报表对比.md"
```

结果会写入 `两期报表对比.md`：南桥咖啡增加 30，青禾点心减少 20，展陈服务不变；春日礼盒为本期新增，停产礼包为上期退出。

### 计算目标完成率与缺口

在首页打开“目标达成分析”，分别上传实际值 CSV 和目标值 CSV，点击“读取列名”查看两份表的列名与数据预览，再为两份表各自选择关联键列和数值列，最后点击“生成达成分析”。两侧映射独立设置，因此列名可以不同；用于配对的键值需要一致。每份表中的关联键必须唯一，重复键会被拒绝，不会合并重复行。

可将以下两段虚构数据分别保存为 `实际值.csv` 和 `目标值.csv` 试用：

实际值 CSV：

```csv
产品,已完成数量
青禾点心,120
南桥咖啡,75
```

目标值 CSV：

```csv
目标产品,计划数量
青禾点心,100
南桥咖啡,100
```

实际值表选择“产品”和“已完成数量”，目标值表选择“目标产品”和“计划数量”。匹配到的记录按 **完成率 = 实际值 ÷ 目标值 × 100%** 计算完成率，按 **缺口 = 目标值 − 实际值** 计算缺口。以上样例中，青禾点心完成率为 120%、缺口为 -20，表示已超过目标；南桥咖啡完成率为 75%、缺口为 25。负缺口表示实际值超过目标，正缺口表示尚未达到目标。目标值为 0 时完成率不可计算，但仍显示可计算的数值缺口。

只出现在一份表中的关联键不会被当作另一侧的 0；任一侧数值为空也不会被当作 0。这些记录不能据此算出完整的完成率和缺口，请先核对两份 CSV 中的关联键和数值，再重新生成结果。

确认结果后，可从首页结果区点击“下载 Markdown”导出 `.md` 报告，或点击“下载独立 HTML”导出单文件报告。下载的 HTML 可直接用浏览器打开，无需工作台服务或联网。

### 生成分组期间对比报告

分别上传基期和对比期的原始 CSV，并为两个期间各自映射分组字段和指标字段。预览会按组展示基期值、对比期值、差值和变化方向，并标明新增组、退出组或指标缺失。确认后可将结果保存为工作台中的真实报告，再使用现有报告预览及导出功能查看和交付。

在仓库根目录运行以下命令，可通过真实 HTTP 流程验证期间对比报告：

```bash
python scripts/smoke_grouped_csv_comparison.py
```

### 导出 KPI 差异简报所选分组明细

在首页的“KPI 差异简报”中上传基准期间和当前期间 CSV，映射各自的 KPI 数值列与分组列并生成简报。点击正向或负向贡献中的分组，或在“所有分组贡献”中点击“查看来源行”，选中要核对的分组后，点击“↓ CSV 明细”导出该组的基准期间和当前期间原始明细。导出内容跟随当前选中的分组，包含期间、来源 CSV 行号、指标原值及对应的原始 CSV 列。

也可以点击“↓ 导出所选分组 HTML”，独立导出包含简报总体指标、所选分组贡献、基准期间和当前期间来源明细的 HTML 文件。导出会沿用当前选中的分组；若所选分组没有匹配数据，HTML 中会显示提示。文件包含内嵌样式，无需安装应用或联网即可在浏览器中打开。

在仓库根目录运行以下命令，可验证所选分组的明细 CSV 导出：

```bash
python scripts/smoke_filtered_report_export.py
```

使用真实浏览器验证 HTML 下载、所选分组两期明细及未知分组提示：

```bash
python scripts/smoke_standalone_report_export.py
```

### 按字段汇总单份 CSV

“CSV 分组汇总”只需要一份 CSV，可按一个或两个字段分组，统计各组的记录数、合计和平均值，并查看总体记录数、合计和平均值。计算使用本地确定性规则，不依赖外部模型算术；它与“期间分组汇总对比”相互独立，不需要准备两个期间的数据。

准备 Python 3.11 或更高版本，在仓库根目录一键启动。Windows PowerShell：

```powershell
./start.ps1
```

macOS / Linux：

```bash
sh start.sh
```

首次启动需要联网安装依赖；之后此功能不需要模型服务。启动后按以下步骤体验：

1. 打开 <http://127.0.0.1:8767>，在首页导航进入“CSV 分组汇总”。
2. 在“数据 CSV”中上传[脱敏样例 `examples/grouped_summary.csv`](examples/grouped_summary.csv)。
3. **分组字段**选择“部门”，**数值字段**选择“金额”。若要同时按部门和渠道拆分，再将可选的**第二分组字段**设为“渠道”；两个分组字段不能相同。
4. 点击“生成分组汇总”，查看各组统计及“总计”。选择“部门＋渠道”时应有 **5 组、6 条记录，总计金额为 203**；其中“市场部＋直营”为 2 条，合计 100.25。只按“部门”分组时，市场部合计 130.35、运营部合计 67.65、空部门合计 5，总计仍为 203。
5. 确认结果后，点击“下载独立 HTML”即可下载可离线打开的单文件报告（默认文件名为 `CSV分组汇总.html`）。也可点击“下载 Markdown”导出 `.md` 报告，或使用“下载 CSV”“下载 Excel（.xlsx）”和“下载 PDF”交付结果。PDF 包含报告标题、各组的记录数/合计/平均值，以及列出总体记录数、合计和平均值的总计行。

以上样例按“部门”与“渠道”分组并以“金额”计算，点击“下载独立 HTML”会直接重新读取当前上传的 CSV，并按当前选择生成报告。下载内容是这次汇总结果的静态副本，包含分组记录数、合计、平均值和总计，可在没有工作台服务或网络时用浏览器打开、阅读和打印；它不包含原始 CSV 明细，也不支持在文件中更改字段或交互式重算。若修改 CSV、分组字段或数值字段，请重新生成汇总并再次下载 HTML。

分组字段为空的记录会保留，并以“（空白）”显示；样例中同时包含空部门和空渠道，可用来核对这些记录没有被丢弃。金额可为负数或小数。所选数值字段中只要出现无法识别的值、空值或非有限值（如 `NaN`、`Infinity`），就会提示真实 CSV 行号和列名，不生成部分汇总，也不会修改输入文件。请按提示修正原文件后重新上传；缺少可用表头或所选字段时也需修正后重试。没有成功生成汇总时，导出不可用，不会生成空白报告。

在已安装项目依赖的 Python 环境中，于仓库根目录运行以下命令，可通过本地 HTTP 流程验证分组汇总报告：

```bash
python scripts/smoke_grouped_summary_report.py
```

PDF 导出另有独立验证：除项目依赖外，还需安装 Poppler 的 `pdftotext` 命令。运行以下命令会通过真实 HTTP 请求下载 PDF，并重新读取 PDF 核对内容：

```bash
python scripts/smoke_report_pdf_export.py
```

### 按行列交叉汇总 CSV

1. 在工作台首页点击“CSV 交叉汇总”，导入一份 CSV。
2. 选择不同的**行字段**和**列字段**，再选择汇总方式：“数量（记录数）”统计每个行列组合中的记录数；选择“合计”时，再选择要相加的**数值字段**。
3. 点击“生成交叉汇总”查看预览，核对结果后点击“下载 CSV”导出。

交叉汇总适合同时比较两个分类维度，例如按区域和渠道统计订单数量或销售额。可将以下合成数据保存为 CSV 试用：

```csv
区域,渠道,金额
华东,直营,10
华东,代理,20
华南,直营,30
华南,代理,40
```

行字段选“区域”、列字段选“渠道”，按“金额”进行“合计”：华东合计 30、华南合计 70，直营合计 40、代理合计 60，总合计为 100。切换为“数量（记录数）”时，每个组合为 1，总合计为 4。

行或列分类为空的记录会跳过；“合计”只累计有限数值，还会跳过空白、无法识别或非有限值（如 `NaN`、`Infinity`）。页面会显示跳过行数；未出现的行列组合补 `0`，预览和导出的 CSV 均包含行合计、列合计和总合计。

在仓库根目录运行交叉汇总与 CSV 导出的本地 HTTP 验证：

```bash
python scripts/smoke_csv_cross_tab.py
```

分类组合超过 10 万格时，请改选分类更少的字段。

在仓库根目录安装并启动本地工作台：

```bash
python -m pip install -e '.[test]'
python -m report_workbench --host 127.0.0.1 --port 8767
```

启动后打开 <http://127.0.0.1:8767>。

### 快速导出 Markdown 改动摘要

1. 打开已完成的报告，在“编辑报告 Markdown”中填写版本名称并点击“保存编辑”；修改报告后用另一个名称再次保存。
2. 在“保存版本对比”中选择较早和较新的版本，点击“比较整份报告”，按需勾选“只看变化”。
3. 点击“下载 Markdown 改动摘要”保存摘要文件。完整操作和接口说明见[报告保存版本对比](docs/report-version-compare.md)。

### 用命令行比较两份已导出的报告

作者和审核者可以用此命令核对两份已保存的 Markdown 或 TXT 报告，不必来回翻阅。比较只在本机读取输入并写入审阅稿，不调用模型、不需要模型密钥，也不会上传或改写原报告。结果按章节列出新增、删除、修改和未变化项；修改章节会保留修改前后正文、两侧原文行号及逐行差异。章节位置使用完整标题路径，同一路径下的重复标题按出现顺序区分；这里展示的是文本差异，不代表对内容含义作出判断。指定 `--output` 可将同一份结果显示在终端并导出为可继续编辑的 Markdown 审阅稿。

仓库提供两份脱敏中文示例：[旧稿](examples/report_compare/旧稿.md)和[新稿](examples/report_compare/新稿.md)，覆盖新增、删除、修改和未变化章节。在仓库根目录安装项目后，直接运行完整比较及导出命令：

```bash
python -m pip install -e '.[test]'
report-workbench compare-report \
  "examples/report_compare/旧稿.md" \
  "examples/report_compare/新稿.md" \
  --output "./exports/北区运营报告-审阅稿.md"
```

输出目录不存在时会自动创建。审阅稿会列出新增的“本周改进”、删除的“风险跟进”、修改的“经营概况”和未变化的“服务情况”，并在章节及段落旁标出两版原文行号。两份报告相同时会明确提示未发现变化，并列出未变化章节。生成的 Markdown 与终端结果一致。

也可以比较自己的报告文件：

```bash
report-workbench compare-report ./reports/初稿.md ./reports/修订稿.md \
  --output ./审阅稿/修订对比.md
```

可用以下冒烟脚本在临时目录生成多章节中文样例，通过已安装的正式命令行入口实跑新增、删除、修改、重复标题、层级定位、相同文件比较，并核对终端输出与导出稿一致且输入未改变：

```bash
python scripts/smoke_report_revision_comparison.py
```

也可用仓库中的两份示例运行针对原文行号的真实 CLI 冒烟验证：

```bash
python scripts/smoke_report_section_compare.py
```

### 保存并复用报告模板

安装项目后，可用命令行将章节结构保存为模板，再生成 Markdown 报告：

```bash
report-workbench template create "月度经营复盘" \
  --section "经营概览" --section "风险与建议" \
  --instructions "总结主要指标及其变化" --directory ./report-templates
report-workbench template list --directory ./report-templates
report-workbench template apply "月度经营复盘" \
  --output ./reports/月度经营复盘.md --directory ./report-templates
```

也可以从已有 Markdown 文件创建模板：

```bash
report-workbench template create "季度复盘" \
  --source ./reports/季度复盘.md --directory ./report-templates
```

不指定 `--directory` 时，模板保存在默认本地目录：`$XDG_CONFIG_HOME/report-workbench/templates`；未设置 `XDG_CONFIG_HOME` 时为 `~/.config/report-workbench/templates`。`create`、`list` 和 `apply` 使用同一默认目录。指定 `--directory` 可将模板隔离到其他目录；列出或应用该目录中的模板时，也要传入相同目录。目录之间不会互相搜索。`apply` 会把生成的 Markdown 报告写入 `--output` 指定的文件。

### 查看报告各章节字数

无需启动工作台，可在命令行查看 Markdown 报告各章节和全文正文的字数：

```bash
python -m report_workbench report-section-word-count ./reports/月度复盘.md
```

统计只读取报告，不会改写正文。Markdown 标题及语法标记、标点不计入；汉字按单字计数，连续的字母或数字串按一个词计数。链接文字、列表、表格和代码中的可读内容会计入。章节正文只归属其下最近的标题；子章节独立统计，不重复计入父章节。首个一级标题视为报告标题而非正文，标题之前的正文会单列为“未归属章节正文”。没有可统计正文时会显示 0 字及简体中文提示，空章节也会明确标记。

可用隔离临时文件实跑模板生成、多章节、空章节和空报告场景：

```bash
python scripts/smoke_report_section_word_count.py
```

### 并排核对同一报告的两个版本

在同一份已完成报告中，展开“编辑报告 Markdown”，填写版本名称（如“初稿”）并点击“保存编辑”；修改标题、正文或表格后，再填写另一个名称（如“修订稿”）并保存。报告详情下方的“保存版本对比”会列出这份报告的已保存版本；选择较早和较新的版本并点击“比较整份报告”，即可按章节查看新增、删除、修改和未变化内容。新增或删除的整章会在相应一侧显示内容、另一侧标记为空；修改章节会并排显示修改前后的文字、表格或图片。勾选“只看变化”可隐藏未变化章节，点击变化项可跳转到正文对应位置。比较只读取已保存版本，不会保存当前未保存的编辑内容。

### 比较两份不同的已完成报告

如果要比较两份不同报告，而不是同一报告的保存版本，使用工作台顶部导航中的“比较报告版本”。分别在“较早版本”和“较新版本”中选择已完成报告，点击“比较版本”查看按章节标题自动配对的变化；若章节改名或配对不正确，可在未匹配章节中手动配对并更新比较。勾选“只看有变化章节”可隐藏未变化章节，点击“↓ 下载独立 HTML”可导出可单独打开的比较报告。此入口比较两份报告，不读取同一报告的保存版本历史；完整说明见[报告保存版本对比](docs/report-version-compare.md)。

可用[合成的两版报告示例](examples/edition_compare/)和真实浏览器冒烟脚本验证此流程：

```bash
python scripts/smoke-edition-compare.py
```

### 比较两次报告运行

在工作台独立的“已完成报告对比”卡片中，分别选择同一工作区的“基线报告”和“对照报告”，点击“比较指标”。这里比较两份不同的已完成报告运行所保存的统计与来源，不是顶部“比较报告版本”的章节正文比较。

结果按字段列出**新增、减少、变化、未变化**四类汇总，并展示来源、表格、列、指标、左值、右值和差值。新增表示字段只在右侧报告中存在，减少表示只在左侧存在，不是数值的涨跌；只有两侧都有数值时才计算“右侧减左侧”，缺失字段不会当作零值。勾选“只看新增、减少或变化的字段”可隐藏未变化行，展开“来源匹配与快照哈希”可核对来源。

点击“↓ 下载对比摘要 CSV”，可保存包含**两侧报告 ID、标题、四类汇总及全部字段明细**的 CSV，便于继续筛选或核对；导出不受页面的“只看变化”筛选影响。比较按唯一的来源文件名与类型、表名及列名匹配，同名歧义不会强行配对。相同名称不保证单位、时间范围或样本可比，结果只表示持久化统计的差异，**不构成业务结论，也不会改写原报告**。

可用以下两份合成 CSV 体验：先运行 `mkdir -p 旧版 新版` 创建目录，再分别保存为 `旧版/运行样例.csv` 和 `新版/运行样例.csv`；**文件名保持相同，但分两次上传生成报告**。

旧版：

```csv
项目,金额,固定值,旧指标
甲,100,5,1
乙,200,5,2
```

新版：

```csv
项目,金额,固定值,新指标
甲,120,5,3
乙,230,5,4
```

1. 在“准备资料”中只保留旧版 CSV，填写“报告标题”为“合成基线运行”，“生成方式”选“规则模式 · 无需 API Key”，点击“生成报告”并等待完成。
2. 点击输入资料列表中旧 CSV 旁的“×”将其移除，再选择新版 CSV（不会删除已完成的基线报告）。将标题改为“合成对照运行”，保持规则模式，再生成一次并等待完成；两次运行保持在同一工作区。
3. 在“已完成报告对比”卡片将“基线报告”设为“合成基线运行”、“对照报告”设为“合成对照运行”，点击“比较指标”。可核对“旧指标”减少、“新指标”新增、“金额”合计从 300 变为 350（差值 50）及“固定值”相关指标未变化，再点击“↓ 下载对比摘要 CSV”保存结果。

也可在仓库根目录运行以下命令自动验证完整流程。脚本需要安装项目的 `slide-smoke` 依赖，并复用 Playwright 缓存中的 Chromium（未安装时可运行 `python -m pip install -e '.[slide-smoke]'`，再运行 `python -m playwright install chromium`）。脚本创建临时合成样例，启动真实本地服务，验证运行比较与 CSV 导出，不需要外部服务：

```bash
python scripts/smoke_report_run_compare.py
```

选择比较方式时请区分：`compare-report` 比较两份 Markdown/TXT 文件的文本；`compare-csv` 按关联键比较两期 CSV 数据；“保存版本对比”比较同一报告的历史快照；这里的独立运行比较核对两次已完成运行的持久化统计与来源。运行比较的 API 和工作区说明见[报告保存版本对比](docs/report-version-compare.md#三种比较入口)。

### 查看和恢复整份报告的保存版本

1. 打开已完成的报告，在“编辑报告 Markdown”中填写版本名称（如“初稿”）并点击“保存编辑”；修改报告后再以“修订稿”等名称保存。
2. 在报告详情的“保存版本对比”区域，找到“整版版本历史”。从“所有保存版本”中选择一个版本，即可在“版本正文预览”中查看它保存的完整 Markdown 正文。
3. 确认选中的版本后点击“恢复此版本”，再在确认对话框中确认操作。此操作会立即恢复并保存整份报告，同时新增“恢复前快照”和“恢复：所选版本名称”两条版本记录；原有版本不会被覆盖。

恢复整份报告会将所选版本保存的标题、Markdown 正文、图表配置、章节清单和上传资源恢复到当前报告，但不会回退封面、页脚等品牌设置；尚未保存的品牌修改会在恢复时丢弃。恢复前快照只包含当前已保存的报告，**不会保留编辑器中尚未保存的正文修改；确认恢复后，这些草稿内容会被覆盖**。如需保留这些修改，请先点击“保存编辑”，再恢复旧版。

恢复整份报告与恢复章节不同：前者会立即替换并保存整份报告；后者仅针对比较中选定的章节，按较早版本恢复该章节，或在较早版本中不存在时将其移除。章节恢复只会修改编辑器草稿，检查后还需另行保存。

版本记录保存在 `REPORT_DATA_DIR` 指定目录下的 SQLite 数据库（默认 `data/reports.sqlite3`）。停止并重启工作台时继续使用原来的数据目录，再打开同一报告，即可在“保存版本对比”中继续查看、比较和恢复此前保存的版本；若更换或清空数据目录，则不会读取原目录里的报告和版本。

可用真实浏览器冒烟脚本验证创建报告、保存两版、查看章节差异及重启后的版本读取。首次运行前请先完成[浏览器依赖准备](#浏览器依赖准备)：

```bash
python -m pip install -e '.[test,slide-smoke]'
python scripts/smoke_report_version_compare.py
```

脚本会复用已有的 Playwright Chromium，并将数据库、日志和验证结果写入系统临时目录；不会下载浏览器。

### 从版本差异恢复章节

以下用虚构的《青禾社区图书角运行简报》演示完整流程。先创建含“运行现状”“阶段结论”“下一步安排”三章的报告；第二章包含两段：“本月开展三次亲子共读活动，登记参与 42 人次。”以及“周末亲子共读最受欢迎；现有签到记录显示，活动后借阅人数也有所增加。”。填写版本名称“初稿”并点击“保存编辑”。

1. 模拟误删：只删除第二段结论，保留“本月开展三次亲子共读活动，登记参与 42 人次。”；同时把第三章改为“下月继续安排周末共读，并新增一次绘本交换活动；活动后记录参与人数和借阅情况。”。填写“误删修订”并点击“保存编辑”。
2. 在“保存版本对比”选择“初稿”和“误删修订”，点击“比较整份报告”，在“阶段结论”章节卡片中点击“恢复较早版本章节”。此操作会将整个“阶段结论”章节恢复到“初稿”的内容，而不是只插入单个段落；第三章的修改不会受影响。
3. 恢复结果会立即放入编辑器草稿，但不会自动保存。检查第二章内容和第三章修改后，填写新版本名称“恢复结论”并点击“保存编辑”；这会新增版本，不会覆盖“初稿”或“误删修订”。
4. 重新打开同一报告，确认三章顺序、第二章两段结论及第三章修改都正确，并确认三个命名版本仍可选择。完整示例和界面细节见[报告保存版本对比](docs/report-version-compare.md)。

### 章节排序与成稿预览

报告生成后，可以先在编辑器中调整章节结构，预览确认后再保存为一个新版本：

1. 打开已完成的报告，展开“编辑报告 Markdown”。在“章节结构调整”中，将章节拖到目标章节前或后可改变顺序，拖到目标章节中间可将其设为子章节。也可以使用“上移”“下移”“缩进”“取消缩进”按钮；操作有误时点击“撤销上一步”。
2. 调整后会按新的顺序和层级自动更新阿拉伯数字编号。例如将原第 2 章“现金流质量”及其子节移到原第 3 章“风险与建议”之后，编号会变为“2. 风险与建议”“3. 现金流质量”和“3.1 核心现金流”。章节锚点和正文中的 Markdown 章节链接也会同步更新。
3. 按需填写“版本名称”，点击“预览成稿”，核对“调整前目录”“调整后目录”和草稿正文。点击“返回继续调整”可保留草稿继续编辑；检查无误后点击“确认并保存”，保存为一个新版本。
4. 拖拽、撤销和成稿预览均不会自动保存。确认保存后重新打开报告，核对新顺序和层级，再通过“章节大纲”、报告预览及 Markdown/HTML 导出检查目录和正文内部跳转。报告预览和导出读取的是已保存内容，不会提前应用未确认的调整。

### 导出 HTML 自动生成章节目录

从 Markdown 报告导出 HTML 时，默认会根据章节标题生成可点击的目录，目录项跳转到 HTML 正文中的对应标题。普通 HTML 和单文件离线 HTML 都支持目录跳转，离线文件在本地浏览器中打开时也可使用。

```bash
python -m report_workbench export-report 报告.md
python -m report_workbench export-report 报告.md --format offline-html
```

如需省略目录，可添加 `--no-toc`；如果 Markdown 中没有章节标题，导出文件会保留正文且不生成空目录。可用 `--output 导出目录/分享版.html` 指定输出位置。

```bash
python -m report_workbench export-report 报告.md --no-toc
```

### 引用报告资料来源

1. 打开已完成的报告，展开“编辑报告 Markdown”。在正文中选中要添加引用的文字，或将光标放到要插入引用的位置。
2. 在“引用资料来源”中选择来源，点击“插入 / 替换选中内容”；工具会插入对应的 `[^source-N]` 标记。正文已引用来源会显示在下方。完成后点击“保存编辑”。
3. Markdown、HTML 导出，以及报告预览和打印，会把有效标记转换为正文编号链接和“资料来源”列表；列表只包含正文实际引用的来源，并提供返回正文的链接。来源 URL 仅在为有效的 HTTP(S) 地址时显示为链接。
4. PowerPoint（PPTX）导出也支持来源注脚：有效引用会显示为可点击的编号，点击后跳转到“资料来源”页；被引用的来源旁有返回链接，可跳回首次引用该来源的幻灯片。有效的 HTTP(S) 来源 URL 也可点击打开。

### 按章节查看报告来源清单

此功能随工作台一同提供，无需额外安装依赖或配置模型。按[上面的安装与运行说明](#安装与运行)启动工作台并生成报告后，在“报告与证据”区域找到“报告来源清单”。清单按报告章节分组，只列出该章节正文中实际引用的资料来源。

例如，报告正文可以这样引用两份资料：

```markdown
## 销售表现
本季度销售情况见季度销售表。[^source-1]

## 客户反馈
访谈反馈显示客户更关注配送时效。[^source-2]
```

完成报告后，来源清单会分别在“销售表现”和“客户反馈”下显示对应来源。点击 **↓ Markdown 来源清单** 可下载独立的 Markdown 清单；来源 URL 只有在为有效 HTTP(S) 地址时才会显示为链接，没有有效链接的来源只显示名称，不会猜测或生成 URL。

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

运行 Python 测试需要 Python 3.11 或更高版本；JavaScript 界面测试需要 Node.js 22。以下命令与 GitHub Actions 中的主要验证步骤一致：

```bash
python -m pip install -e '.[test,slide-smoke]'
python -m pytest -q
python -m pytest -q report_workbench_agent/variance_brief/tests
node --test tests/ui-races.test.cjs
```

只运行 Python 测试时，可跳过最后一条 Node.js 命令。需要验证具体浏览器交互或导出流程时，再按下文准备 Playwright 和 Chromium，并运行对应的冒烟脚本。

### 本次 CI 故障复现与真实报告生成验证

在仓库根目录使用与 CI 相同的完整 Python 测试命令复现或核对测试结果：

```bash
python -m pytest -q
```

如需分别核对 CI 使用的 Python 3.11 和 3.12，可改用对应解释器（Windows PowerShell 可使用 `py -3.11`、`py -3.12`）：

```bash
python3.11 -m pytest -q
python3.12 -m pytest -q
```

安装好项目及测试依赖后，运行下列脚本通过真实报告生成流程实跑并验证结果：

```bash
python scripts/smoke_current_head_ci_recovery.py
```

这是当前版本的补充真实 CLI 冒烟，不替代 CI 的完整测试矩阵。脚本使用隔离的样例数据生成并核对 HTML、Markdown 和贡献 CSV；样例与产物只写入系统临时目录，结束后自动清理，不会改动仓库中的业务数据。

### 方差简报命令行实跑

安装项目依赖后，可用示例 CSV 通过真实命令行入口生成 HTML、Markdown 和贡献明细 CSV。输出目录放在临时目录中，不会污染仓库：

```bash
python -m report_workbench_agent.variance_brief compare \
  examples/variance_brief/baseline.csv \
  examples/variance_brief/current.csv \
  --metric revenue --group-by region --aggregation sum \
  --out "${TMPDIR:-/tmp}/variance-brief"
```

此示例的基准总额为 350、当前总额为 415、变化为 +65；各区域贡献合计也应为 +65。输出目录包含 `brief.html`、`brief.md` 和 `contributions.csv`。专项测试覆盖汇总、平均值、计数、贡献对账、输入校验及 API 导出：

```bash
python -m pytest -q report_workbench_agent/variance_brief/tests
```

### 方差简报回归冒烟

要验证报告 CLI 的真实汇总与产物，可运行：

```bash
python scripts/smoke_report_current_head.py
```

脚本只在 `$TMPDIR` 中创建合成 CSV，并调用上面的真实命令行入口。输入覆盖基准值 `1e38` 与当前值 `1e38 + 1e-38`，逐项核对总额、细微变化、华东分组贡献、报告关键文字，以及 HTML、Markdown 和贡献 CSV 三个产物；不会调用模拟生成器或改动仓库数据。

#### 本次矩阵验证（2026-12-17）

此前官方成功运行 [50015834390](https://github.com/zhyzx35607/report-workbench-agent/actions/runs/50015834390) 的基线是 `99c5798642435650b7dfc477ba49da4cba1ba960`，不是本轮提交；其作业元数据中两个 Python 矩阵的全部步骤均成功，但日志下载接口返回 HTTP 403。本轮验证代码基线为 `7d05417`，分别在隔离的 Python 3.11.18、3.12.16 环境中使用 Node 22.23.1，逐项执行 `.github/workflows/test.yml` 的全部原始命令：

```bash
python -m pip install -e '.[test]'
python -m pytest -q
python -m pytest -q report_workbench_agent/variance_brief/tests
node --test tests/ui-races.test.cjs
```

| 本地矩阵环境 | 安装 `.[test]` | 完整 pytest | 方差简报专项 pytest | Node 测试 | 额外真实 CLI 冒烟 |
| --- | --- | --- | --- | --- | --- |
| Python 3.11.18 / Node 22.23.1 | 成功 | 360 passed | 9 passed | 60 passed，0 failed / skipped | 通过 |
| Python 3.12.16 / Node 22.23.1 | 成功 | 360 passed | 9 passed | 60 passed，0 failed / skipped | 通过 |

两版 pytest 均只有同一条 Starlette 测试客户端弃用警告；没有失败或跳过测试。本轮未修改工作流、减少矩阵或用专项测试替代完整测试，原有依赖安装、完整 pytest、专项 pytest、Node 测试在两个 Python 环境均已覆盖。

新增脚本的完整内容见 [`scripts/smoke_current_head_ci_recovery.py`](scripts/smoke_current_head_ci_recovery.py)。它使用 `TemporaryDirectory` 在系统临时目录生成两份本地 CSV（基准 East/West 为 `100/200`，当前为 `130/190`），再通过 `subprocess.run([sys.executable, "-m", "report_workbench_agent.variance_brief", "compare", ...])` 调用真实报告入口，而非模拟生成器。脚本断言命令成功、三个产物文件存在、贡献 CSV 恰有两个分组，且每行的基准总额为 `300`、当前总额为 `320`、变化为 `20`、East/West 贡献为 `30/-10`；同时核对 CLI 对账摘要以及 HTML、Markdown 的标题、分组与数值内容。该验证只使用隔离样例，不读取或覆盖仓库业务数据。

两版 Python 均额外执行 `python scripts/smoke_current_head_ci_recovery.py`，实际输出一致：

```text
当前版本的真实报告 CLI 冒烟验证通过
已生成并核验 HTML、Markdown 和贡献 CSV 文件（300 → 320；增加 20）。
```

#### 历史失败复现与修复对应关系

官方失败运行 [49965567852](https://github.com/zhyzx35607/report-workbench-agent/actions/runs/49965567852) 对应旧提交 `624ce05ce7d2c68399b21e006374ef214dca71ea`，不是当前 HEAD。作业元数据和官方页面注解分别确认：

| 官方矩阵作业 | 失败步骤 | 官方关键错误及最终状态 | 后续步骤 |
| --- | --- | --- | --- |
| `test (3.11)` | 依赖安装成功后，步骤 6 `Run python -m pytest -q` 失败 | `Process completed with exit code 2.`；job 最终为 cancelled | 专项 pytest 和 Node 均跳过 |
| `test (3.12)` | 依赖安装成功后，步骤 6 `Run python -m pytest -q` 失败 | `Process completed with exit code 2.`；job 最终为 failure | 专项 pytest 和 Node 均跳过 |

官方注解还明确 Python 3.11 作业因 Python 3.12 失败而被矩阵策略取消；最终状态差异不代表两版 Python 有不同根因。

完整日志下载接口返回 HTTP 403（需要仓库管理员权限），所以官方可读记录只确认失败步骤、退出码和状态；以下语法错误与收集错误数量来自旧提交的本地复现，不冒充官方 traceback。

使用 `git archive 624ce05ce7d2c68399b21e006374ef214dca71ea` 将精确旧源码快照解包到临时目录，并分别以 Python 3.11、3.12 在该目录运行 `python -m pytest -q`，两次都以退出码 2 在测试收集阶段报告 `36 errors`。两者首个错误相同：`report_workbench/app.py:56` 出现未解决的合并标记 `<<<<<<< HEAD`，抛出 `SyntaxError: invalid syntax`；测试尚未读取 CSV 或调用报告 CLI。因此是相同源码语法错误，不是 Python 3.11/3.12 行为差异，历史失败输入是源码快照而非业务 CSV。

旧提交 `624ce05` 是与当前主线分叉的合并提交；它在 `report_workbench/app.py` 中合并筛选分组 HTML 导出时留下 `<<<<<<< HEAD`、`=======`、`>>>>>>> origin/ai/auto-20280216-report-workbench-html-share`。修复对应关系是主线提交 `d484382` 提供的无冲突功能实现：正确导入 `render_filtered_html` 和 `render_group_html` 并提供相应路由，而不是在旧分叉上再做一次清理合并标记的提交。当前 HEAD 继承这一干净实现；`683c881` 另为方差简报数值导出增加 CLI 回归覆盖，但与旧合并标记无关。由于旧失败源码不在当前主线祖先中、当前生产代码已是无冲突实现，本轮只补充验证证据，不重复改生产逻辑；`7d05417` 已新增上述隔离样例真实入口冒烟脚本，本轮复跑完整原有 CI 矩阵并补充逐版本结果，确认现状全绿。

### 浏览器依赖准备

浏览器冒烟脚本需要 Playwright 和与其版本匹配的 Chromium。请在运行脚本的同一 Python 环境中安装依赖，并提前准备浏览器：

```bash
python -m pip install -e '.[slide-smoke]'
python -m playwright install chromium
```

首次安装需要网络；已有匹配的 Playwright Chromium 时，可跳过第二条命令。冒烟脚本本身不会下载浏览器；支持浏览器路径参数的脚本也可使用已有的 Chromium 可执行文件。

从仓库根目录运行以下命令，可在断网的 Chromium 中验证节选 HTML 的目录跳转与正文搜索。

```bash
python scripts/smoke_selected_chapters_browser.py
```

离线 HTML 专项验收会通过正式 CLI 导出示例报告，再以断网模式通过 `file://` 打开并点击目录；可在已安装上述 Playwright 依赖、且 Chromium 已存在于 Playwright 缓存的环境中运行。脚本会复用 `PLAYWRIGHT_BROWSERS_PATH` 指定的缓存目录（未设置时使用 `~/.cache/ms-playwright`），不会下载浏览器，并在 `examples/offline_report/` 保留导出页面、目录跳转截图和完整执行日志：

```bash
python scripts/smoke_report_offline_html.py
```

还可用合成报告验证整份 Markdown 的 HTML 导出，包括断网阅读、重名章节的目录跳转、打印布局和脚本样例按文本显示。在仓库根目录、已激活的 Python 环境中运行以下命令。

```bash
python -m pip install -e '.[test,slide-smoke]'
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
python scripts/smoke_report_html_export.py
```

`PLAYWRIGHT_BROWSERS_PATH` 指向已有的 Playwright Chromium 缓存。脚本使用本地浏览器和合成资料，把结果保留在 `TMPDIR`（默认为系统临时目录）下的 `report-html-export-*` 目录，并打印实际路径。`中文离线报告.offline.html` 可打开阅读，`report-reading.png` 和 `report-print.png` 分别用于核对阅读与打印样式。

### 版本历史与导出验证

如需通过本地 API 冒烟验证整份报告的版本历史，可运行以下命令。脚本使用临时数据库和合成资料，验证保存命名修订、恢复初始版本，以及恢复后仍保留原有版本；无需 Playwright 或 Chromium：

```bash
python scripts/smoke_report_revision_history.py
```

### 章节重排验证

从真实报告详情页验证章节拖拽、自动编号、成稿预览、返回继续调整、确认保存、重开及 Markdown/HTML 导出，并检查确认前不会写入已保存报告。运行前请完成[浏览器依赖准备](#浏览器依赖准备)；脚本使用临时 SQLite 和合成资料，复用现有 Chromium，不下载浏览器、不调用模型：

```bash
python scripts/smoke_report_section_order.py
```

离线 HTML 冒烟脚本从报告详情页下载文件，停止应用后在断网的 Chromium 中检查报告内容、目录、引用和图片。以下命令使用 uv 在系统临时目录创建虚拟环境，并沿用已设置的 `UV_CACHE_DIR`。运行前需准备与 Playwright 版本匹配的 Chromium。

```bash
UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv/report-workbench-offline-smoke" \
  uv run --extra slide-smoke python scripts/smoke_offline_html_export.py
```

要从真实应用入口验证一页式执行摘要生成、复制剪贴板内容，以及普通报告 Markdown 导出是否保留已保存摘要，可安装 Playwright 冒烟依赖并运行：

```bash
python -m pip install -e '.[slide-smoke]'
python scripts/smoke_executive_summary.py
```

脚本使用临时数据库和 `examples/weekly-sales.csv`，启动本地应用并通过浏览器操作报告详情页。脚本复用已有 Playwright Chromium，不会下载浏览器；临时数据库和导出文件会在运行结束后清理。

GitHub Actions 在 Python 3.11 和 3.12 上运行上述 Python 与 JavaScript 测试。固定离线评测可选运行 `python scripts/evaluate_runtime.py`；它使用本地夹具，不调用真实模型。验证范围及已知限制见[验证记录](docs/verification.md)和[离线评测结果](docs/eval-runtime-40.md)。

要实际验证表格建图和导出，请确保系统有 Chromium 和中文字体（如思源黑体或 Noto Sans CJK SC），再运行以下命令。脚本会在临时工作区启动应用，通过模板接口导入样例，在浏览器中建图、保存、重开并修改华东的数据，然后从页面下载 HTML 和 PPTX，重新打开文件核对中文标签、数值和缺失处的断线。若使用 Playwright 自带的浏览器，可省略 `--browser-path` 参数。

```bash
python -m pip install -e '.[test,slide-smoke]'
python scripts/smoke_report_table_chart.py --browser-path /路径/到/chromium
```

要验证 Word 保存版本导出，可运行：

```bash
python -m pip install -e '.[test,slide-smoke]'
python scripts/smoke_export_docx.py
```

脚本通过 Playwright 和 Chromium 检查保存版本导出的 `.docx` 内容与未保存草稿隔离，并将证据写入 `TMPDIR` 下的临时目录。默认使用现有 Playwright Chromium 缓存；若已有其他 Chromium 可执行文件，可指定路径：

```bash
python scripts/smoke_export_docx.py --browser /路径/到/chromium
```

也可用 `--output-dir` 指定证据目录，但目录必须位于 `TMPDIR` 下。脚本不会重新下载 Chromium；若环境没有可用浏览器，请自行提供 Chromium。

要实际验证同一报告两个保存版本的标题、正文和表格并排比较及变化位置跳转，可运行：

```bash
python -m pip install -e '.[slide-smoke]'
python scripts/smoke_compare_report_versions.py
```

脚本复用 Playwright 缓存中已安装的 Chromium；如果尚未安装 Playwright 浏览器，先运行 `python -m playwright install chromium`（需要网络）。

## 深入阅读

- [报告模板操作指南](docs/report-templates-walkthrough.md)
- [报告版本比较](docs/report-version-compare.md)
- [报告刷新流程](docs/report-refresh-walkthrough.md)
- [KPI 场景预测](docs/scenario-forecast-walkthrough.md)
- [预算差异分析](docs/budget-variance-walkthrough.md)
- [章节大纲导出](docs/outline-export-walkthrough.md)
- [示例数据与专项说明](examples/)

项目采用 MIT 许可证，详见 [LICENSE](LICENSE)。
