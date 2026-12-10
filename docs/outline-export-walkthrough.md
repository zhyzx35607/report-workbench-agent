# 章节大纲浏览器验证

此流程在真实浏览器中从报告模板创建并打开一份已完成报告，检查章节大纲预览、章节跳转，以及 Markdown 和纯文本下载。使用独立数据目录启动工作台，避免冒烟报告写入日常数据：

```bash
REPORT_DATA_DIR=/tmp/report-workbench-outline-smoke \
  python -m uvicorn report_workbench.app:app --host 127.0.0.1 --port 8767
```

在浏览器中打开工作台并完成以下检查：

1. 从“报告模板”区域选择一个内置模板，填写字段并创建报告，等待报告详情显示已完成。
2. 在详情页的“章节大纲”区域检查条目层级和章节名称与报告正文标题一致，且预览只列标题、不包含正文段落。
3. 点击一个大纲章节标题，确认报告预览滚动/跳转到对应章节；检查预览 iframe 的 URL 片段与目标标题锚点一致。
4. 点击“Markdown 大纲”和“纯文本大纲”，分别检查下载文件的扩展名、标题层级/缩进及章节内容。确认正文段落未出现在任一文件中。

## 本轮真实浏览器结果

2026-12-10 使用 Playwright 管理的 Chromium，在独立数据目录 `/tmp/report-workbench-outline-smoke` 中从内置模板创建并打开了已完成报告 **Q4 Regional Delivery Review**。工作台返回 HTTP 200，章节大纲只显示以下四个标题，没有报告正文段落：

- Progress and next steps
  - Progress
  - Next steps
- Risks and decisions

点击“Progress”后，报告预览 iframe 的 URL 片段变为 `#progress`，章节跳转成功。页面无浏览器脚本错误。通过界面分别下载并检查了两个文件：

- `大纲-125d9e4d.md`（172 字节）：包含章节标题层级和锚点链接，不含正文。
- `大纲-125d9e4d.txt`（90 字节）：包含缩进后的章节标题，不含正文。

截图和下载副本保存在冒烟目录之外的 `/tmp/report-workbench-outline-smoke/browser-artifacts/`。仓库原有的 `.smoke-data-outline/reports.sqlite3` 经检查是临时冒烟库（12 张应用表均为空，SQLite 完整性检查通过），已从版本控制中移除；`.smoke-data-outline/` 已加入 `.gitignore`，防止再次纳入提交。本轮真实报告及其 SQLite 数据库也只保存在 `/tmp`。
