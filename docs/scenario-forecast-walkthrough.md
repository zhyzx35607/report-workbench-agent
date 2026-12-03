# Scenario forecast walkthrough

This walkthrough uses the synthetic monthly sales export in `examples/scenario-sales.csv`. The fixture has 36 monthly observations with a rising revenue trend, a repeatable month-of-year pattern, and cost values. All amounts are synthetic USD values.

## Upload and choose the series

1. If the dependencies are already installed, start the workbench with `python -m uvicorn report_workbench.app:app --host 127.0.0.1 --port 8767` and open `http://127.0.0.1:8767`. For a fresh environment, create the virtual environment under the temporary directory, then install and start:

   ```bash
   python3 -m venv "${TMPDIR:-/tmp}/venv"
   "${TMPDIR:-/tmp}/venv/bin/python" -m pip install -e '.[test]'
   "${TMPDIR:-/tmp}/venv/bin/python" -m uvicorn report_workbench.app:app --host 127.0.0.1 --port 8767
   ```
2. In **KPI 情景预测**, upload `examples/scenario-sales.csv`.
3. Select `month` as the date/period column and `revenue_usd` as the KPI. The preview should identify monthly observations and show 36 historical periods.
4. Set **预测期数** to `6` and select **更新情景预测**. The baseline carries forward the mean absolute change across the last six observed periods. This transparent baseline is a planning projection, not a promise or causal estimate.

## Compare and edit scenarios

The forecast chart displays the baseline alongside an optimistic projection and a custom projection. The optimistic scenario compounds a fixed 5% growth assumption each period. In **自定义每期增长率 (%)**, enter `3`, turn on **季节性**, and keep **成本变化 (%)** at `0`; select **更新情景预测** and review the custom line against the baseline and optimistic scenario. Then change growth to `6` and update again. The custom projection and assumptions table should change, while the baseline and optimistic scenario remain visible for comparison.

To inspect the cost assumption, select `cost_usd` as the KPI and enter `-5` in **成本变化 (%)**. Update the forecast to see a 5% reduction applied to custom projected costs. Seasonality can be switched off to compare a smooth growth projection with the observed monthly pattern.

## Export a report section

Select **↓ Markdown** and **↓ HTML** to download the scenario section directly. Both exports include the selected KPI, forecast periods, assumptions, and historical/forecast values; the HTML also renders the comparison chart. To use the scenario values in a full workbench report, select **添加为报告资料**; the scenario is added to the existing **准备资料** builder as a Markdown source. Create the report there, then use its Markdown or HTML export. Change custom growth once more, update the forecast, and export again to verify the direct scenario report reflects the latest values.

The fixture can also be selected from the local filesystem with the page's CSV upload control. No model service or external data is required.
