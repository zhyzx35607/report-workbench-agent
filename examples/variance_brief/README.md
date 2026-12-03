# Variance brief synthetic periods

These labeled, fictional transaction rows are provided for a reproducible demonstration; they are not real business data. `baseline.csv` represents 2026 Q1 and `current.csv` represents 2026 Q2. Each row records one transaction with its product, region, team, units, and revenue.

Using sum aggregation, revenue rises from 350 to 415 (+65). Grouped by region, contributions are North +50, East -25, South 0, and West +40. West is a newly appearing segment. The segment contributions reconcile to the total change: +50 - 25 + 0 + 40 = +65. These observed changes do not establish why revenue changed.

Run the command-line brief from the repository root:

```bash
python -m report_workbench_agent.variance_brief compare examples/variance_brief/baseline.csv examples/variance_brief/current.csv --metric revenue --group-by region --out .smoke/variance-brief
```

Use the same files in the app's Variance Brief page for a browser workflow: upload baseline and current data, map `revenue` and `region`, choose `sum`, inspect the region rows and source transactions, edit the commentary, and export the brief.
