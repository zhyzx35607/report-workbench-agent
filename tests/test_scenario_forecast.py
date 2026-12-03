from report_workbench_agent.scenario_forecast import (
    aggregate_timeseries_csv,
    build_forecast,
    inspect_timeseries_csv,
)


def test_csv_inspection_and_auto_monthly_aggregation():
    text = "month,sales\n2024-01-01,10\n2024-01-15,5\n2024-02-01,20\n"
    inspected = inspect_timeseries_csv(text)
    assert inspected["date_columns"] == ["month"]
    assert inspected["numeric_columns"] == ["sales"]
    result = aggregate_timeseries_csv(text, "month", "sales")
    assert result["frequency"] == "month"
    assert result["periods"] == ["2024-01", "2024-02"]
    assert result["values"] == [15.0, 20.0]


def test_baseline_growth_and_cost_assumptions_are_explicit():
    rows = "\n".join(f"2024-{month:02d}-01,{100 + month * 10}" for month in range(1, 7))
    result = build_forecast("month,sales\n" + rows, "month", "sales", horizon=2,
                            assumptions={"growth_pct": 10, "cost_change_pct": -10})
    assert result["forecast_periods"] == ["2024-07", "2024-08"]
    assert result["baseline"] == [170.0, 180.0]
    assert result["optimistic"] == [178.5, 198.45]
    assert result["custom"] == [168.3, 196.02]
    assert "mean change over the last six observed periods" in result["formula"]


def test_monthly_seasonality_uses_within_year_ratios():
    rows = []
    for year in (2023, 2024):
        for month in range(1, 13):
            # One repeatable annual pattern with a rising year-over-year level.
            amount = (100 if month == 1 else 200) * (1 if year == 2023 else 2)
            rows.append(f"{year}-{month:02d}-01,{amount}")
    result = build_forecast("month,sales\n" + "\n".join(rows), "month", "sales", horizon=2,
                            assumptions={"seasonality": True})
    assert result["forecast_periods"] == ["2025-01", "2025-02"]
    assert result["seasonal_factors"][0] < 1
    assert result["seasonal_factors"][1] > 1
    assert result["custom"][0] < result["baseline"][0]
    assert result["custom"][1] > result["baseline"][1]
