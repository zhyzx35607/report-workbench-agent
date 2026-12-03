# Refresh a saved report

The saved template in `examples/report_refresh/template.json` stores the prior file name, semantic column mappings, a closed-status filter, two KPI definitions, a bar chart, a narrative block, and HTML export settings. The prior and current CSVs share the mapped fields. The current period also adds a `region` column, which appears in the refresh preview.

Run the CLI preview and write a comparative HTML report:

```bash
python -m report_workbench_agent.report_refresh --template examples/report_refresh/template.json --input examples/report_refresh/current.csv --export /tmp/refreshed-report.html
```

The filtered revenue KPI changes from 250 to 305, a difference of 55 or 22 percent. The report retains the selected “Revenue by product” chart and narrative block, and places previous and current values side by side. The open-status Draft rows are excluded in both periods.

Add PDF output and open the HTML in the default browser with:

```bash
python -m report_workbench_agent.report_refresh --template examples/report_refresh/template.json --input examples/report_refresh/current.csv --export /tmp/refreshed-report.html --pdf /tmp/refreshed-report.pdf --open
```

The CLI exports a preview without replacing the saved baseline. After reviewing the column and KPI comparison, add `--confirm` to promote the uploaded period. The old baseline is archived before replacement. Start the browser flow with:

```bash
python -m report_workbench_agent.report_refresh --web --template examples/report_refresh/template.json
```

The web flow accepts an upload, previews changed columns and KPIs, allows source remapping, and asks for confirmation before saving the new baseline. It presents both periods and provides HTML and PDF downloads.
