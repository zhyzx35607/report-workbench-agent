# Reusable report templates walkthrough

The walkthrough exercises the running workbench over its HTTP API. It generates a source report through the normal report-saving flow, edits its reusable structure and field markers, then saves it as a template with text/date/choice fields. It creates two reports with different clients, reopens and edits one, checks the other and template are unchanged, then exports and imports the template. It also creates, reopens, edits, and renders a report from each original gallery template.

Start the workbench in one terminal:

```bash
python -m uvicorn report_workbench.app:app --host 127.0.0.1 --port 8767
```

Run the walkthrough from the repository root in another terminal:

```bash
python scripts/report-templates-walkthrough.py
```

To use another local address:

```bash
python scripts/report-templates-walkthrough.py --base-url http://127.0.0.1:9000
```

The script prints the saved template ID and each report ID after the report is reopened and rendered. It uses a fresh workspace ID per run, so its reports appear in that workbench workspace's history for review.

Run the focused functional checks with the repository's existing test command:

```bash
python -m pytest -q tests/test_report_templates.py
```
