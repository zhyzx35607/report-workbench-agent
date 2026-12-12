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

## 深入阅读

- [报告模板操作指南](docs/report-templates-walkthrough.md)
- [报告版本比较](docs/report-version-compare.md)
- [报告刷新流程](docs/report-refresh-walkthrough.md)
- [KPI 场景预测](docs/scenario-forecast-walkthrough.md)
- [预算差异分析](docs/budget-variance-walkthrough.md)
- [章节大纲导出](docs/outline-export-walkthrough.md)
- [示例数据与专项说明](examples/)

项目采用 MIT 许可证，详见 [LICENSE](LICENSE)。
