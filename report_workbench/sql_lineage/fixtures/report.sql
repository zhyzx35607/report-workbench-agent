WITH selected AS (
  SELECT region, total FROM regional_totals
)
SELECT region, total * 1.1 AS forecast FROM selected
