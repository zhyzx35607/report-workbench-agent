# 纸页 · 本地报告工作台

把 CSV、JSON、SQLite 快照和 Markdown/TXT 笔记整理成有数据依据、可编辑、可追溯的报告。默认使用本地规则分析，不需要模型账号；也可配置兼容接口，让模型基于已解析的证据补充解读。

[![测试](https://github.com/zhyzx35607/report-workbench-agent/actions/workflows/test.yml/badge.svg)](https://github.com/zhyzx35607/report-workbench-agent/actions/workflows/test.yml)

![报告工作台界面](docs/screenshots/v02-workbench.jpg)

## 产品流程

1. **准备资料**：上传或粘贴 CSV、JSON、JSONL、SQLite、`.sheets` 工作表集合、Markdown 或 TXT；也可以先用页面内的合成样例。
2. **生成报告**：选择学习复盘、数据对比、资料综述、经营归因、A/B 检验或项目风险模板。规则模式会计算输入中的实际统计、索引标题并摘录原文；不会把 Markdown/TXT 摘录冒充全文语义摘要，也不会推断数据未提供的因果。
3. **核对和协作**：在 Markdown 编辑器中修改报告、保存版本、比较差异；可继续整理章节、核对引用和清单，或邀请他人通过审阅链接提交意见。
4. **交付报告**：导出 Markdown、HTML、[离线 HTML](#下载离线-html)、PDF、PowerPoint 或所选保存版本的 Word；PDF 导出会应用保存的打印版式。报告表格还可单独导出为 Excel，批次可打包已完成报告。

## 快速启动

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

### 安装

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

### 三分钟体验

1. 打开工作台，点击“学习记录 CSV”载入合成样例；默认的“学习复盘”和规则模式可直接使用。
2. 按需修改报告标题和分析目标，点击“生成报告”。
3. 在结果中检查统计与来源，再展开 Markdown 编辑器修改内容并保存；可下载 Markdown/HTML，或打开打印预览。

样例用于演示，不代表真实业务数据。更完整的演示步骤见[三分钟演示说明](docs/resume.md)。

### 下载离线 HTML

1. 打开已完成的报告。如果修改过报告正文，先点击“保存编辑”。按需调整“显示章节目录”。
2. 在“报告与证据”标题旁点击 **下载离线 HTML**，将 `报告-<报告编号前 8 位>.offline.html` 文件下载到本地。
3. 双击下载的文件，在浏览器中打开。停止工作台并断开网络后，仍可查看报告正文、表格、内嵌图表和通过报告编辑器插入的图片。目录和来源引用可以在文件内跳转，访问外部来源网页需要联网。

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

### 快速导出 Markdown 改动摘要

1. 打开已完成的报告，在“编辑报告 Markdown”中填写版本名称并点击“保存编辑”；修改报告后用另一个名称再次保存。
2. 在“保存版本对比”中选择较早和较新的版本，点击“比较整份报告”，按需勾选“只看变化”。
3. 点击“下载 Markdown 改动摘要”保存摘要文件。完整操作和接口说明见[报告保存版本对比](docs/report-version-compare.md)。

### 并排核对同一报告的两个版本

在同一份已完成报告中，展开“编辑报告 Markdown”，填写版本名称（如“初稿”）并点击“保存编辑”；修改标题、正文或表格后，再填写另一个名称（如“修订稿”）并保存。报告详情下方的“保存版本对比”会列出这份报告的已保存版本；选择较早和较新的版本并点击“比较整份报告”，即可按章节查看新增、删除、修改和未变化内容。新增或删除的整章会在相应一侧显示内容、另一侧标记为空；修改章节会并排显示修改前后的文字、表格或图片。勾选“只看变化”可隐藏未变化章节，点击变化项可跳转到正文对应位置。比较只读取已保存版本，不会保存当前未保存的编辑内容。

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

### 引用报告资料来源

1. 打开已完成的报告，展开“编辑报告 Markdown”。在正文中选中要添加引用的文字，或将光标放到要插入引用的位置。
2. 在“引用资料来源”中选择来源，点击“插入 / 替换选中内容”；工具会插入对应的 `[^source-N]` 标记。正文已引用来源会显示在下方。完成后点击“保存编辑”。
3. Markdown、HTML 导出，以及报告预览和打印，会把有效标记转换为正文编号链接和“资料来源”列表；列表只包含正文实际引用的来源，并提供返回正文的链接。来源 URL 仅在为有效的 HTTP(S) 地址时显示为链接。
4. PowerPoint（PPTX）导出也支持来源注脚：有效引用会显示为可点击的编号，点击后跳转到“资料来源”页；被引用的来源旁有返回链接，可跳回首次引用该来源的幻灯片。有效的 HTTP(S) 来源 URL 也可点击打开。

报告完成后，可在报告详情页按章节查看正文引用来源清单，并点击“下载 Markdown”下载报告。清单只包含正文实际引用的来源；来源名称没有链接时仅显示名称，不会据此猜测或生成 URL。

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

### 浏览器依赖准备

浏览器冒烟脚本需要 Playwright 和与其版本匹配的 Chromium。请在运行脚本的同一 Python 环境中安装依赖，并提前准备浏览器：

```bash
python -m pip install -e '.[slide-smoke]'
python -m playwright install chromium
```

首次安装需要网络；已有匹配的 Playwright Chromium 时，可跳过第二条命令。冒烟脚本本身不会下载浏览器；支持浏览器路径参数的脚本也可使用已有的 Chromium 可执行文件。

### 版本历史与导出验证

如需通过本地 API 冒烟验证整份报告的版本历史，可运行以下命令。脚本使用临时数据库和合成资料，验证保存命名修订、恢复初始版本，以及恢复后仍保留原有版本；无需 Playwright 或 Chromium：

```bash
python scripts/smoke_report_revision_history.py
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
