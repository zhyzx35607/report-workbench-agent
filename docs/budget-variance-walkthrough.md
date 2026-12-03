# Budget variance walkthrough

This walkthrough uses the synthetic budget and actual exports in `examples/`. The values are USD and the two files intentionally use different column names so each source must be mapped independently.

## Open and map the two exports

1. Start the report workbench with `sh start.sh`, then open the top-of-page **预算与实际支出** card (Budget Variance).
2. Choose `examples/budget-plan.csv` as the budget file and `examples/budget-actual.csv` as the actual-spend file, then select **读取列名**.
3. Map the budget fields to `Month`, `Cost Center`, and `Planned Spend (USD)`. Map actuals to `Period`, `Department`, and `Actual Spend (USD)`.
4. Review both file previews and check the mappings. To correct a mapping, change the relevant dropdown and select **生成差异预览** again. A useful check is to make sure the selected amount fields contain currency values while the period and category fields show dates and cost-center names.
5. Select **低于预算更有利** because these are spending amounts, then select **生成差异预览**. The chart and tables show amount variance (actual minus budget), percentage variance, category/period totals, and the selected favorability assessment for each pair.

The examples expose three different data conditions. `2027-01 / Facilities` has an actual value of `0`, which is a recorded zero. `2027-02 / Facilities` has no actual row, so it is missing rather than a recorded zero. `2027-01 / Cloud Services` appears only in actuals and is an unmatched actual category. `2027-01 / Innovation` has a budget of `0`; its amount difference can be shown, but a percentage variance is undefined because there is no nonzero budget denominator.

## Review direction, notes, and exports

1. Switch favorability to **Higher is favorable** and confirm that the favorable/unfavorable assessments reverse while the underlying amounts remain the same. Switch back to **Lower is favorable** for this spend report.
2. Add a short explanation under **报告说明**, then select **保存说明**. For example: “January Facilities actuals were recorded as zero after the maintenance contract moved to February. Cloud Services was a one-time migration expense and was not included in the approved plan.” The saved note returns with this report after a page reload.
3. Review the largest deviations in the chart and table. The largest matched deviation is February Marketing, where actual spending is recorded as zero against a 13,000 budget. The separate notes distinguish this from the missing February Facilities actual.
4. Select **CSV** for spreadsheet review and **独立 HTML** for sharing or archiving. Open the downloaded HTML file directly in a browser; it contains the chart, category/period summaries, detail table, and edited note without requiring the workbench to remain open.

## Source data

The planned spend totals 47,300 across both periods. Recorded actual rows total 30,750, including the unbudgeted Cloud Services line. The actual export has no `2027-02 / Facilities` row; do not read that omission as evidence that the actual spend was zero.
