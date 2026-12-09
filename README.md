# 纸页 · 本地报告工作台

一个有界工具调用的个人报告 Agent：输入学习笔记、开源项目数据或个人记录，由模型选择检查资料、比较真实指标，再生成附带来源的结构化报告。后端采用 FastAPI 与 SQLite，前端是无需构建的原生浏览器界面。

[![Tests](https://github.com/zhyzx35607/report-workbench-agent/actions/workflows/test.yml/badge.svg)](https://github.com/zhyzx35607/report-workbench-agent/actions/workflows/test.yml)

![多模板批次、CSV 图表与报告对比页面](docs/screenshots/v02-workbench.jpg)

默认规则模式不需要 API Key，也不访问外网。CSV 的行数、缺失值、零值、数值合计/均值/中位数/极值与文本高频值来自实际输入。Markdown/TXT 提供字符统计、标题索引和原文摘录，明确标为**规则提要，不是全文语义摘要**。可选模型模式在确定性证据之后补充解释；接口失败会使任务失败，不生成虚构报告。

## 功能亮点

- 用规则模式离线生成报告，也可选用模型解读或有界报告智能体检查来源与比较指标。
- 支持六种报告模板、多种表格和文档来源、确定性统计、SVG 图表、批量任务及任务取消。
- 在报告编辑器中修改 Markdown、插入 CSV 汇总、核对章节、记录审阅意见；也可从报告详情选择同一报告的两个已保存版本，并排查看增删改后返回编辑器。
- 检查正文引用是否对应参考来源，定位缺失或无效的引用标记及未被引用的来源条目；可按章节跳转，并在打印或导出前复查。
- 在当前工作区保存团队封面与页脚样式，包含封面文字、文字或图片标识、页脚信息和颜色；可预览后套用到新报告或已有报告，再逐项编辑。HTML、打印预览和 PowerPoint 导出会呈现报告已保存的样式。

v2.0 已实现六种报告模板、多表只读 SQL、确定性统计与 SVG 图表、并发受控 DAG 批次、单任务取消、完成报告 ZIP 和已完成报告指标对比。模板实际改变目标提示与报告区块；同一份输入可按模板生成差异化结构的报告。

报告编辑器还支持把 CSV 汇总直接插入当前报告。选择分类列、数值列、求和或计数、排序方式及柱状图或折线图后即可预览；标题、单位和数据说明可编辑，汇总表可展开查看。区块与完整汇总数据会随报告保存，重新打开后仍可编辑，并随 Markdown、HTML、打印预览和 PowerPoint 导出。

### 按章节核对报告并打印完成清单

1. 在历史记录中打开一份已完成的报告，展开“编辑报告 Markdown”，在编辑区下方找到“章节核对清单”。章节下拉框会列出正文中的 Markdown 标题；没有标题时可选“报告正文”。填写核对内容并点击“添加核对项”。
2. 直接编辑清单项文字，逐项勾选已完成内容，或删除不再需要的项目。每个章节和整份清单都会显示完成进度及未完成数量。选择“仅未完成”可集中查看待办，选择“全部”可显示完整清单。正文标题调整后，也可通过章节下拉框更改清单项所属章节；合并到已有章节时会保留两组项目。
3. 点击“保存编辑”后，清单与勾选状态会随报告保存；重新打开报告即可继续核对。导出前先保存编辑，再点击报告上方的“↓ Markdown”、“↓ HTML”或“制作演示文稿”。导出的报告会在末尾附加清单章节，列出所属章节、完成进度及每项的勾选状态。
4. 点击“打印预览”查看包含清单及当前完成状态的页面，再使用浏览器打印或另存为 PDF。筛选只影响编辑器中的显示，打印和导出会包含全部清单项。

### 检查报告引用

打开已完成报告后，在报告编辑器中点击“检查当前草稿引用”。检查器按 `[1]`、`[1, 2]` 识别正文引用；请在“参考来源”或“参考文献”等标题下用 `[1] 来源说明` 编号列出来源。结果会分别列出缺少对应来源的引用、格式或编号无效的引用标记，以及未被正文引用的来源条目，并标明所属章节。点击条目旁的“定位章节”可跳到对应正文位置，补齐或修正内容后可再次检查。

编辑器入口检查当前草稿；打印预览和导出入口会在操作前检查已保存的报告内容。若编辑器中还有未保存修改，请先点击“保存编辑”，再打印或导出，以确保检查对象与输出内容一致。该检查用于发现引用对应关系问题，不会判断来源内容本身是否真实或可靠。

提供三种清晰区分的模式：

| 模式 | 行为 | 需要模型 |
|---|---|---|
| 规则模式 | 确定性统计、原文摘录、来源与导出 | 否 |
| 直接模型解读 | 一次请求解读已解析证据，不声称有工具规划 | 是 |
| 报告智能体 | 模型选择工具 → 严格校验 → 执行工具 → 回传结果 → 继续或完成 | 是，接口必须支持函数工具 |

智能体不是把一次摘要请求换个名字：它有标准 `tool_calls` 协议、4 个工具白名单、严格参数校验、有限轮次、取消传播及持久化动作轨迹。没有实际检查过证据的最终回答会被拒绝。

本项目专注于轻量、可验证的报告工作流，使用本地 SQLite 持久化与纯原生前端交互，无需外部服务即可开箱体验。

## 本机启动

需要 Python 3.11 或更高版本。

Windows PowerShell：

```powershell
./start.ps1
```

macOS / Linux：

```bash
sh start.sh
```

在项目根目录运行对应系统的一条命令即可启动。脚本会创建 `.venv`、安装项目依赖并运行服务，启动后可在浏览器访问 `http://127.0.0.1:8767`。首次安装依赖需要网络；之后规则模式可离线运行。也可手动操作：

```bash
python -m venv .venv
# 激活虚拟环境后
python -m pip install -e '.[test]'
python -m uvicorn report_workbench.app:app --host 127.0.0.1 --port 8767
```

在页面添加 UTF-8 `.csv`、`.md` 或 `.txt` 文件，或直接粘贴内容；两个按钮提供明确标注的合成样例。生成后可以查看进度、取消任务、打开历史报告，并导出 Markdown、可打印 HTML 或 PowerPoint 幻灯片。选中已完成报告后点击“↓ PowerPoint”下载精简 `.pptx` 文件；标题、章节、表格数据与来源说明会保留。打印预览打开独立报告页面，再使用浏览器打印功能保存为 PDF。

### 团队样式

1. 在左侧导航进入“团队样式”，填写样式名称、封面标题与副标题、封面说明、标识文字或图片、页脚信息、主色和强调色。封面标题留空时使用报告标题；标识图片支持 PNG、JPEG、WebP 和 GIF，大小不超过 1 MiB。
2. 点击“预览”检查封面和页脚。点击“保存为新样式”后，样式会保存在当前浏览器工作区。之后可从“已保存样式”选择一项修改，点击“保存修改”更新；选择“移除标识图片”可改用标识文字。团队样式只在当前工作区的报告和新建报告表单中可见。
3. 新建报告时，在表单的“团队样式”下拉框选择样式。已有报告则在报告编辑器的“报告封面与页脚”区域选择样式，点击“套用所选样式”。套用后可逐项调整报告自己的封面文字、标识、页脚和颜色，再点击“保存样式到报告”。
4. 团队样式会复制到报告中保存。之后修改团队样式不会改动已套用的报告；需要更新某份报告时，重新选择并套用该样式。对报告封面与页脚的单独编辑也只影响这份报告。套用样式会保留原有 Markdown 正文、图表和核对清单。
5. 打开报告的“打印预览”可查看样式后的页面，并通过浏览器打印或另存为 PDF。HTML 导出、打印预览和 PowerPoint 导出会包含报告中已保存的封面、标识、颜色与页脚。Markdown 导出保留报告正文文本。

### 导入 Word 报告

在报告工作台选择“导入 Word 报告”并上传 `.docx` 文件。导入完成后会创建报告并直接打开编辑器，页面会显示转换摘要及未保留内容的说明。可在 Markdown 编辑区修改正文、标题、列表和表格，再保存；内嵌图片作为报告资源保存，重新打开报告后仍可查看。选择“插入图片”可上传新图片并插入到光标位置，删除原图片标记后保存即可替换图片。完成编辑后可使用现有 HTML 导出入口下载报告。

首版支持标题层级、段落、基础粗体与斜体、项目符号和编号列表、普通表格及内嵌图片。复杂页面布局和视觉样式会转换为可编辑的线性内容。浮动图片、分栏与复杂排版、修订及批注不会保留，也不支持修订合并或版式复刻。

可用 [示例 Word 报告](examples/docx-import/示例-春日公园观察报告.docx)体验导入。

### 报告审阅意见

打开一份已完成的报告，在“章节审阅意见”区域从“意见位置”选择报告正文、具体章节或图表内容块，再填写署名和反馈并添加意见。意见及回复会显示作者和时间，并保存在本地 SQLite 中；刷新页面或重新打开报告后，讨论内容和处理状态仍会保留。作者可以回复、编辑意见或回复，并将意见标记为已处理；需要继续讨论时可重新打开，原讨论不会丢失。

报告负责人可切换“仅未处理 / 全部意见”，并查看未处理数量、总数和处理进度。导出 Markdown、HTML 或打印预览（可另存为 PDF）前，勾选“在导出和打印版中附加审阅意见”即可在报告末尾加入意见及讨论记录；制作 PowerPoint 时也可使用同一选项决定是否加入意见附录。默认不附加意见，适合对外分享的报告。

### 比较报告版本

在“比较报告版本”中选择两份已保存报告，可按章节标题配对并查看段落的新增、删除和编辑。标题改名后，可以手动修正未匹配的章节；每个章节都可打开两侧原报告，也可下载独立 HTML 对照报告。标出的数值变化只表示文本不同，不代表业务结论。此功能对照报告文字，与下方基于持久化统计和来源哈希的指标比较用途不同。

### 从报告详情比较同一报告的已保存版本

已完成报告会自动保存初始快照。编辑报告后，可在编辑器的“版本名称”中填写名称并点击“保存编辑”，保存正文及图片快照。打开报告详情，在“保存版本对比”区域选择“较早版本”和“较新版本”，点击“比较版本”即可并排查看文字、表格和图片变化。新增或删除的章节会在对应一侧显示，修改内容会标出前后差异；勾选“只看变化”可隐藏未修改章节。点击“返回报告编辑器”即可回到正文编辑区。也可下载包含版本名称、保存时间和章节差异的独立 HTML 清单，并离线查看。比较读取所选快照，不会改写当前报告；复杂图表不做内部语义比较。连续保存“初稿”“数据修订”“定稿”的实际浏览器操作步骤见[报告版本对比操作说明](docs/report-version-compare.md)。

## 每周业务简报

可用合成销售 CSV 直接生成一份包含周总额、环比变化、品类排名与图表的简报。下面的一条命令会同时写出独立 HTML 和 Markdown 文件：

```bash
python -m report_workbench_agent.weekly_brief examples/weekly-sales.csv --date date --metric revenue --group category --week 2027-03-15 --output weekly-brief.html
```

用浏览器打开 `weekly-brief.html` 查看图表并编辑简报叙述。应用中的“每周简报”页面也支持上传 CSV、预览字段、选择日期/分类/指标/报告周，并下载 HTML、Markdown 或 PowerPoint；幻灯片文件名为 `weekly-business-brief.pptx`，保留简报章节、关键数字与 CSV 来源说明。

### 品牌邮件简报

应用的“邮件简报”构建器可从已保存报告和周度简报中选择内容区块、品牌主题与收件人，预览桌面和手机布局，并下载包含 HTML 与纯文本替代内容的 `.eml`。可填写计划发送时间作为邮件元数据；配置 SMTP 后也可立即发送。配置项为 `REPORT_SMTP_HOST`、`REPORT_SMTP_PORT`、`REPORT_SMTP_USERNAME`、`REPORT_SMTP_PASSWORD`、`REPORT_SMTP_STARTTLS` 和 `REPORT_EMAIL_FROM`。

可用合成报告运行端到端邮件生成与检查，命令会写出 `.eml` 并核验两种正文和来源链接：

```bash
python -m report_workbench_agent.email_digest --output email-digest.eml
```

## 预算与实际支出对比

**预算差异**页面支持分别上传预算和实际 CSV、独立映射期间/分类/金额列，并查看按分类与期间连接的差异、有利方向和可编辑说明。缺失记录与记录为零的金额会明确区分；零预算的百分比差异显示为未定义。报告可导出为独立 HTML 和 CSV。合成输入及从上传到导出的完整演示见[预算差异操作说明](docs/budget-variance-walkthrough.md)，样例文件为 `examples/budget-plan.csv` 与 `examples/budget-actual.csv`。

## KPI 场景预测

页面可以上传含日期和数值指标的 CSV，自动识别日、周或月频率，查看透明基线，并调整增长、季节性和成本假设，对比乐观与自定义情景。图表和假设表可加入报告构建器并导出为 Markdown 或 HTML。使用合成销售样例的完整流程见[情景预测操作说明](docs/scenario-forecast-walkthrough.md)，文件为 `examples/scenario-sales.csv`。

## 刷新已保存的报告

`report_refresh` 命令行工具可复用 JSON 模板中的来源映射、筛选条件、KPI 定义、图表选择、叙述区块和导出设置。示例使用 `prior.csv` 作为基准，并用 `current.csv` 更新：

```bash
python -m report_workbench_agent.report_refresh --template examples/report_refresh/template.json --input examples/report_refresh/current.csv --export artifacts/refreshed-report.html
```

命令会先预览新增或移除的列并比较各项 KPI，再导出并排 HTML。添加 `--pdf artifacts/refreshed-report.pdf` 可同时导出 PDF。预览不会替换已保存的基准数据；检查结果后添加 `--confirm`，即可归档旧版本并提升新期间。也可以启动浏览器流程，完成列映射、确认、比较和下载：

```bash
python -m report_workbench_agent.report_refresh --web --template examples/report_refresh/template.json
```

运行完整示例并在默认浏览器中打开 HTML 报告：

```bash
python -m report_workbench_agent.report_refresh --template examples/report_refresh/template.json --input examples/report_refresh/current.csv --export artifacts/refreshed-report.html --pdf artifacts/refreshed-report.pdf --open
```

样例数据与已保存的映射位于 `examples/report_refresh/`，完整操作说明见 [报告刷新流程](docs/report-refresh-walkthrough.md)。

## 模板、图表与批次

| 模板 | 实际报告内容 |
|---|---|
| 学习复盘 | 本次记录概况、投入与资料证据、需要本人补充的复盘问题 |
| 数据对比 | 多份 CSV 同名数值列并排统计、逐份来源、单位和样本口径核验 |
| 资料综述 | 来源覆盖范围、资料索引与有限原文依据、资料缺口 |

只有一份 CSV 时，数据对比模板明确说明没有可配对资料，不虚构对照。图表从每份表格的有界数值证据生成，每列包含柱状图与行序折线图；缺失值保持缺失并断开折线，负数以零基线呈现。图表不推断日期、单位或趋势因果，报告同时提供精确数据表。浏览器预览、单份 HTML 与 ZIP 内 HTML 使用同一个 SVG 渲染函数；Markdown 导出保留数据表。

勾选最多 6 种不同模板后点击“创建多模板批次”。单份与批次任务共用可由 REPORT_QUEUE_CONCURRENCY 配置为 1–4 的并发队列，每个工作区最多 9 个未结束任务、整个进程最多 16 个。可取消任一等待中或运行中的任务；一个任务失败不阻断后面的任务。批次全部结束且至少一份成功时，ZIP 打包已完成报告的 Markdown/HTML，并附包含所有任务状态的 `manifest.json`。没有将失败或取消任务伪装为完整报告。

图表库可生成十类 SVG，每张图支持浅色/深色主题独立导出。财务模板拆解数值变动，A/B 模板计算两比例检验和区间，风险模板汇总里程碑与阻塞字段。模型数字通过 Decimal 证据索引核对，报告保留逐项来源与未匹配警示。

页面底部可选择两份已完成报告，对比持久化的数值统计与来源哈希。按唯一文件名和类型配对，重复同名来源标为歧义；仅比较两侧都存在的数值列，差值为右侧减左侧。它不从模型文章抽取数据，也不把同名列当作单位和样本口径必然一致。

`examples/` 还提供两份用于比较的合成学习记录和一份项目笔记，供开箱演示使用。三分钟演示流程与功能说明见 [docs/resume.md](docs/resume.md)。

## 多数据源与专业分析

数据摄取支持 CSV、JSON 数组、JSONL、多工作表 CSV 集合（.sheets）和 SQLite 快照。只读 SQL 沙盒仅接受 SELECT/WITH，使用语法白名单和 SQLite authorizer，并限制执行时间、VM 步数、结果行数与字节数。Decimal SQL 函数保留精确十进制文本；SQLite REAL 列拒绝导入。

统计引擎提供百分位数、偏度、峰度、IQR、Z/MAD 异常检测、Pearson/Spearman、同比/环比、Pareto ABC、回归残差和移动平均。财务、A/B 与风险模板分别提供数字变动桥、双比例检验和里程碑列表。模型数字逐项与证据比对。

## 可选模型配置

支持提供 `/chat/completions` 端点的通用接口。配置由服务端环境变量读取，不在网页保存或返回密钥。例如 PowerShell：

```powershell
$env:REPORT_MODEL_BASE_URL = 'http://127.0.0.1:1234/v1'
$env:REPORT_MODEL_NAME = 'your-local-model'
# 如接口需要认证，在当前终端设置 REPORT_MODEL_API_KEY；不要提交该值。
./start.ps1
```

| 变量 | 作用 | 默认值 |
|---|---|---|
| `REPORT_MODEL_BASE_URL` | 模型接口根路径，通常以 `/v1` 结尾 | 未设置 |
| `REPORT_MODEL_NAME` | 接口实际支持的模型标识 | 未设置 |
| `REPORT_MODEL_API_KEY` | 可选 Bearer 密钥 | 未设置 |
| `REPORT_DATA_DIR` | SQLite 数据目录 | 当前目录的 `data` |

模型模式发送分析目标、文件名/哈希、CSV 统计和文档的有限摘录；不发送没有被摘录的文档全文。模型解释与确定性证据分开展示，解释仍需人工核验。没有模型服务时，规则模式保持可用。

## 智能体工具与执行约束

| 工具 | 参数 | 实际操作 |
|---|---|---|
| `list_sources` | 无参数 | 列出本次输入的 ID、文件名、类型、字节数与哈希 |
| `inspect_source` | `source_id` | 返回对应资料的确定性统计或有限文档摘录 |
| `compare_metrics` | `source_ids`、`metric`，列指标另需 `column` | 比较同一指标并计算相对第一份资料的差值 |

比较支持 CSV 行数/列数、文档字符数/行数，以及 CSV 指定列的合计、均值、极值、非空或缺失数量。工具只操作当前任务的已解析证据，不提供任意 Python、Shell、文件路径或数据库访问。SQL 单独经只读 AST 白名单与内存数据库执行。来源 ID 必须存在，额外参数、错误类型、缺失列、重复 ID、非法工具名都会使任务明确失败。

每个智能体任务最多 **6 轮模型请求**，每轮最多 **3 次工具调用**；工具参数最多 4096 字符、单次结果最多 24000 字符、累计模型上下文最多 120000 字符。达到上限仍未 final 时任务失败，不能把中间产物当作成功报告。最终回答之前必须至少完成一次 `inspect_source`、`compare_metrics` 或 `run_readonly_query`。

已经成功执行的同一工具、规范化参数和不可变证据指纹再次出现时，运行时以 `no_progress` 失败结束，防止反复获取相同证据。检查另一份来源仍是合法的新动作。

公开轨迹记录轮次、工具名称、白名单参数、状态、结果摘要、证据指纹和步骤耗时；模型调用只记录供应商实际返回的合法整数 `usage`，缺失或非法时为 `null`，不估算 token。页面可查看并导出轨迹 JSON。取消终态优先保存，因此取消时不保证仍在等待的步骤会补写耗时。

模型响应中的 `reasoning_content` 等隐藏思维字段和工具调用前的自由文本不持久化、不展示。模型最终报告作为公开输出保存。

## 能力边界

- 单个输入最多 1 MiB，最多 8 份，总计最多 4 MiB；HTTP 请求体最多 8 MiB。表格支持 CSV、JSON、JSONL、多工作表集合（.sheets）与不超过 1 MiB 的 SQLite 快照；文本文件须为 UTF-8。
- CSV 使用逗号分隔，必须有唯一且非空的表头，至少一行数据，最多 50000 行、100 列。完全空白行忽略；列数不一致会明确失败。
- 数值列要求所有非空值均可解析为有限十进制数。缺失值不参与统计；精确合计使用 Decimal；非终止比率使用有限精度。分析器按 Decimal 的确定性精度边界接受数值。不会推断列的单位、金额意义、比例或因果。
- 文档模式依次摘录前 5 个非标题段落，每段最多 420 字符，展示前 12 个 Markdown 标题；长文后部可能未包含在摘录中。
- 直接模型解读模式最多发送 60000 字符的证据 JSON；智能体模式使用上述分步预算。每次模型请求超时为 90 秒，连接超时为 10 秒。
- 进度是实际处理阶段与输入完成比例，不是假装逐字生成。模型调用期间显示等待状态。取消会关闭本地等待并阻止保存报告，远端供应商可能仍完成已接收的请求。
- 报告保存最终 Markdown、来源元数据、确定性统计、图表的有限数值采样、文档有限摘录、任务/批次状态与公开轨迹；不另存上传原件。SQLite 默认位于 `data/reports.sqlite3`，旧数据库自动增列并保留历史。旧报告没有持久化 evidence 时仍能查看和导出，但不能参与新指标对比。
- 来源 SHA-256 和字节数针对实际参与分析的 UTF-8 文本计算；上传时剔除 UTF-8 BOM，因此带 BOM 文件的原始字节哈希可能不同。
- 工作区 UUID 保存在浏览器 localStorage；不同工作区的历史、导出、预览和取消操作均隔离。它是单机使用的访问标识，不是多人账户认证。创建新工作区不会删除旧数据；清除浏览器存储会失去原工作区标识。默认仅监听本机。
- 单进程运行。服务重启后，未完成任务会标记取消，不恢复队列或自动重试付费请求。取消不能强杀已进入 `asyncio.to_thread` 的解析线程，线程可能短暂继续，但不能再保存成功报告。

## 架构

```mermaid
flowchart TD
    UI[浏览器：输入、进度、动作轨迹] --> API[FastAPI：校验、任务与工作区]
    API --> E[确定性解析与来源 SHA-256]
    E --> R[规则模式]
    E --> A[有界智能体循环]
    E --> M[一次模型解读]
    A --> L[模型选择工具或 final]
    L --> V[工具名、参数、轮次与上下文校验]
    V --> T[list_sources / inspect_source / compare_metrics]
    T --> L
    L --> F[最终解释]
    R --> D[合并确定性证据与报告]
    M --> D
    F --> D
    D --> DB[(SQLite：报告、来源、动作摘要)]
    DB --> X[Markdown / 安全 HTML]
    API --> SSE[SSE：真实阶段与动作]
    SSE --> UI
    API --> C[取消：终止等待及后续工具调用]
```

核心文件：`connectors.py` 与 `sql_sandbox.py` 负责多源摄取和只读查询；`analytics.py` 实现统计；`faithfulness.py` 核验模型数字；`report_workbench/agent.py` 实现工具协议与有限循环；`engine.py` 负责模板、输入、统计和模型网关；`charts.py` 从持久化证据生成 SVG 与指标对比；`store.py` 负责参数化 SQLite 存取；`brand_kit/` 提供团队样式的规范化与预览；`app.py` 负责有界并发与 DAG 任务队列、批次、隔离、SSE、上传和导出；`static/` 包含界面。

新增接口均使用 `X-Workspace-Id`：`POST/GET /api/batches`、`GET /api/batches/{id}`、`GET /api/batches/{id}/export/zip`、`GET /api/compare?left={id}&right={id}`、`GET /api/jobs/{id}/trace`。单份任务请求增加 `template`，批次请求使用不重复的 `templates` 列表。已完成报告还可通过 `GET /api/jobs/{id}/export/pptx` 下载 PowerPoint 文件。

## 验证

```bash
python -m pip install -e '.[test]'
python -m pytest -q
python -m pytest -q report_workbench_agent/variance_brief/tests
node --test tests/ui-races.test.cjs
# 可选：运行固定离线评测
python scripts/evaluate_runtime.py
```

Python 测试覆盖连接器、SQL 沙盒、统计精度、忠实度、六模板、图表、并发 DAG、取消、重试、持久化、API、章节核对清单保存/重开/导出、周度 CSV 简报与 PowerPoint 导出。模型测试使用 HTTP MockTransport，不访问真实供应商或消耗额度。GitHub Actions 在 Python 3.11 / 3.12 上运行上述安装、Python 测试和 JavaScript 测试命令。

采用 MIT 许可证。

另有 **31 项 JavaScript 测试通过**，覆盖历史/批次选择、工作区切换、SSE、取消、对比、模板依赖、忠实度与下载竞态。

固定离线运行时评测为 **40/40 通过**，场景结果写入 [docs/eval-runtime-40.md](docs/eval-runtime-40.md)。评测使用本地夹具，不调用真实模型，也不衡量模型回答质量。

## 相关项目

- [Warehouse Modeling Agent](https://github.com/zhyzx35607/warehouse-modeling-agent) — 基于 LangGraph 的数仓分层建模、SQL 编译校验与本地 CSV 实验室
- [Knowledge Navigator Agent](https://github.com/zhyzx35607/knowledge-navigator-agent) — 有界搜索和阅读工具、SQLite FTS5 混合召回与实时过期引用核验
- [Report Workbench Agent](https://github.com/zhyzx35607/report-workbench-agent) — 确定性 CSV 统计和图表、多模板批次队列、SSE 进度与可追溯报告导出
- [TraceForge](https://github.com/zhyzx35607/TraceForge) — 证据驱动的代码故障调查、绑定 SHA-256 审批的补丁与隔离回归验证工作台
