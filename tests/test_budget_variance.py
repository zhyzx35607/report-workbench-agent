from decimal import Decimal

import pytest

from report_workbench_agent.budget_variance import calculate_variance


def test_variance_join_keeps_missing_distinct_from_zero_and_aggregates():
    budget = "month,team,planned\nJan,North,100\nJan,South,0\nFeb,North,50\n"
    actual = "period,category,spent\nJan,North,120\nJan,South,0\nFeb,West,30\n"
    columns = {
        "budget": {"period": "month", "category": "team", "amount": "planned"},
        "actual": {"period": "period", "category": "category", "amount": "spent"},
    }

    lower = calculate_variance(budget, actual, columns, "lower")
    north_jan = next(row for row in lower["rows"] if row["period"] == "Jan" and row["category"] == "North")
    south_jan = next(row for row in lower["rows"] if row["category"] == "South")
    north_feb = next(row for row in lower["rows"] if row["period"] == "Feb")
    assert north_jan["amount_variance"] == "20" and north_jan["percent_variance"] == "20"
    assert north_jan["favorable"] is False
    assert south_jan["budget_present"] and south_jan["actual_present"]
    assert south_jan["budget"] == south_jan["actual"] == "0"
    assert south_jan["percent_status"] == "zero_budget" and south_jan["percent_variance"] is None
    assert north_feb["budget_present"] and not north_feb["actual_present"]
    assert north_feb["actual"] is None and north_feb["percent_status"] == "missing_side"
    assert lower["totals"]["budget"] == "150"
    assert lower["totals"]["actual"] == "150"
    assert lower["totals"]["amount_variance"] is None
    assert lower["totals"]["percent_status"] == "missing_side"
    assert lower["totals"]["missing_budget_count"] == 1
    assert lower["totals"]["missing_actual_count"] == 1
    higher = calculate_variance(budget, actual, columns, "higher")
    assert next(row for row in higher["rows"] if row["category"] == "North" and row["period"] == "Jan")["favorable"] is True


def test_duplicate_keys_sum_and_blank_amount_is_not_a_recorded_zero():
    columns = {
        "budget": {"period": "period", "category": "category", "amount": "amount"},
        "actual": {"period": "period", "category": "category", "amount": "amount"},
    }
    result = calculate_variance(
        "period,category,amount\nQ1,A,0\nQ1,A,2.50\n",
        "period,category,amount\nQ1,A,3.75\n",
        columns,
    )
    assert result["rows"][0]["budget"] == "2.5"
    assert result["rows"][0]["amount_variance"] == "1.25"
    assert Decimal(result["totals"]["amount_variance"]) == Decimal("1.25")
    with pytest.raises(ValueError, match="use 0 for a recorded zero"):
        calculate_variance("period,category,amount\nQ1,A,\n", "period,category,amount\nQ1,A,0\n", columns)
