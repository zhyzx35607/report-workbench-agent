# 验证记录

日期：2026-11-30。Linux，Python 3.12 isolated environment; the application supports Python 3.11+.

| 检查 | 结果 |
|---|---|
| `python -m pytest -q` | 165 项通过；覆盖多源数据、SQL、统计、六模板、图表、忠实度、DAG、取消、重试和导出 |
| `node --test tests/ui-races.test.cjs` | 31 项通过；覆盖历史/批次选择、工作区切换、DAG、SSE、取消、对比和导出竞态 |
| `python scripts/evaluate_runtime.py` | 固定离线场景 40/40 通过；结果为 `docs/eval-runtime-40.md`，不调用真实模型 |
| Python、JavaScript、PowerShell 语法 | 通过 |
| 浏览器真实操作 | Edge、独立验收端口 8768：加载两份合成样例，创建多模板批次并观察 3/3 已完成；打开学习复盘，展示 5 行记录、分钟合计 260、均值 52、中位数 50、练习数 15，以及两数值列的柱状/行序折线图 |
| 浏览器实际对比 | 选择同批次学习复盘与数据对比报告，来源哈希均相同，所有已显示数值差值为 0；非零变化 80→120、差值40由 API 测试验证 |
| 浏览器 ZIP 下载 | 点击下载，文件实际落盘；核验 3 份 Markdown、3 份 HTML 和 manifest 共7文件，各 HTML 含4个 SVG，三任务均为 completed。下载事件监听曾超时，已按浏览器实际下载目录核验文件 |
| 模型工具调用测试 | HTTP MockTransport 驱动四轮工具链，工具实际计算两份 CSV 合计 90、150 和差值 60 |

前端交叉审查实际复现了“选 A 后选 B，A 的迟到响应覆盖 B 预览”的问题，现已修复并加入回归测试。显示内容、当前选择和下载文件保持一致。

v2.0 同样保护批次轮询、创建响应与工作区归属；在发起创建后选择另一个批次，迟到的创建响应不会抢走当前选择。批次加载期间不允许导出旧 ZIP。队列测试用受控模型等待占用执行位，验证排队取消不会进入执行、一个任务失败后下一个仍能完成。

无进展检测测试使用同一合法工具与规范化后等价的参数，证明第二次调用在执行前被阻断。usage 分别覆盖真实整数、缺失和非法字段；步骤耗时来自实际墙钟。中位数、零值、负数、缺失折线断开、HTML转义、24点限制、preview/export一致及旧库迁移均有用例。

当前截图见 `screenshots/v02-workbench.jpg`，保留 v0.1 的 `screenshots/report-workbench.png`。截图来自实际页面，未使用模拟数据替换页面；输入自身明确标注为合成样例。没有调用真实模型供应商，协议测试不等于联网模型效果验收；没有测量生产规模、吞吐、模型准确率或费用收益。

本次 Python 套件有 1 条 Starlette TestClient/httpx 兼容弃用提示，无失败。服务保持单进程设计；重启会取消未完成任务，不恢复队列；旧报告缺少持久化 evidence 时不能比较；取消时底层解析线程可能短暂继续但不会保存成功报告。

GitHub Actions 配置在 Python 3.11/3.12 上执行 Python 与 JavaScript 测试，实际远程状态以仓库 Actions 为准。

## 报告审阅分享实际验证（2026-12-11）

本轮通过真实 Uvicorn 服务和 Chromium 浏览器验证邀请同事审阅并集中处理意见的完整流程。脚本以临时数据目录启动服务，作者和审阅者使用独立浏览器上下文；命令与最终验证结果将在本轮执行后补录。

## 常用报告段落真实浏览器冒烟（2026-12-11）

执行 `/tmp/report-reusable-blocks-venv/bin/python scripts/smoke_reusable_blocks.py --browser /root/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome`。脚本启动真实 Uvicorn 应用和 Chromium 159.0.8154.6，以随机工作区及临时数据库创建两份合成报告；启动子进程前会移除所有 `REPORT_MODEL_*` 环境变量。无真实报告或模型凭据参与验证。

冒烟实际选中来源报告中的文字并保存为常用片段，在另一份报告中搜索、插入、修改正文并保存；随后从历史记录重开两份报告，确认已保存正文及版本快照一致，并在打印预览页确认片段正文存在。最后编辑并保存片段名称、分类与正文，再删除片段。完整流程通过，页面异常和 API 错误均为 0。未新增 Mock 测试。

`/tmp/report-reusable-blocks-venv/bin/python -m pytest -q tests/test_reusable_blocks_api.py`、`/tmp/report-reusable-blocks-venv/bin/python -m py_compile scripts/smoke_reusable_blocks.py` 和 `git diff --check` 均通过。`gitleaks detect --no-git --source . --redact --no-banner` 扫描整个工作区，结果为 `no leaks found`。

## 报告来源注脚实跑（2026-12-12）

在隔离虚拟环境运行 README 的 `sh start.sh`（Python 3.12.3、python-pptx 1.0.2，`include-system-site-packages=false`），没有注入运行时符号；`-I` 模式可直接导入 `report_workbench.app`、PPTX 导出函数及 `pptx.oxml.xmlchemy.OxmlElement`。示例报告同时添加两份合成来源（先上传客户访谈、再上传运营台账），用报告编辑器选择并插入来源 2、2、1 的注脚，保存后刷新并从历史重新打开，正文与引用列表不变。

Chromium 159 的真实界面实点预览、打印预览、Markdown（由项目 Markdown 渲染器实际渲染）和 HTML 中的三个注脚。重复引用“合计 120 单”两次均跳至运营台账来源，满意度声明跳至客户访谈来源；逐一点击来源回链均返回对应正文首引位置。各页面均检查了浏览器 `:target`、来源编号和来源名称。页面实际下载 PPTX 后，用 LibreOffice 24.2 转为 PDF 核对幻灯片内容，并解析实际文件内的超链接与关系：幻灯片 3、4、5、6 上的五个正文注脚均指向第 8 页；第 8 页对应编号 1 为运营台账、编号 2 为客户访谈；两条回链均指向正文首次引用的第 3 页。脚注编号遵循正文首次引用顺序，并非来源列表序号。浏览器页面异常及 API 错误为 0。

本轮引用检查冒烟测试只增加了一个输入标记，没有删改断言。相对 `origin/main` 的单行差异为：

```diff
-同比提升[1]。预算数字[99]。
+同比提升[1]。预算数字[99]。资料来源注脚[^source-1]。
```

`tests/test_citation_checker_smoke.py` 原有缺失编号、两个非法编号、未引用来源及 `citation_count == 3` 等断言仍在；修改输入不改变这些计数和问题列表。Python 3.11/3.12 均按工作流原顺序执行安装、完整 pytest、variance_brief pytest 和 Node UI 竞态测试；两组命令均通过。全工作区 gitleaks 脱敏扫描无泄漏。
