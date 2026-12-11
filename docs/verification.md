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
