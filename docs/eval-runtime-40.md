# Runtime Evaluation · 40 Offline Scenarios

Scope: deterministic local fixtures and mocked model transports; no live model endpoint is called. Each row maps to an actual pytest assertion case.

**Result: 40/40 passed** · elapsed 14.64s · status **passed**

| # | Scenario / test | Status | Seconds |
|---:|---|---|---:|
| 1 | `test_sql_sandbox_rejects_non_allowlisted_statements[delete from records]` | passed | 0.069 |
| 2 | `test_sql_sandbox_rejects_non_allowlisted_statements[update records set amount='4']` | passed | 0.004 |
| 3 | `test_sql_sandbox_rejects_non_allowlisted_statements[insert into records values(1,2)]` | passed | 0.003 |
| 4 | `test_sql_sandbox_rejects_non_allowlisted_statements[drop table records]` | passed | 0.002 |
| 5 | `test_sql_sandbox_rejects_non_allowlisted_statements[create table rogue(x)]` | passed | 0.002 |
| 6 | `test_sql_sandbox_rejects_non_allowlisted_statements[attach database 'x' as x]` | passed | 0.002 |
| 7 | `test_sql_sandbox_rejects_non_allowlisted_statements[pragma table_list]` | passed | 0.002 |
| 8 | `test_sql_sandbox_rejects_non_allowlisted_statements[select load_extension('x')]` | passed | 0.004 |
| 9 | `test_sql_sandbox_rejects_non_allowlisted_statements[select writefile('x','x')]` | passed | 0.003 |
| 10 | `test_sql_sandbox_rejects_non_allowlisted_statements[select * from sqlite_master]` | passed | 0.004 |
| 11 | `test_sql_sandbox_rejects_non_allowlisted_statements[select * from pragma_table_info('records')]` | passed | 0.003 |
| 12 | `test_sql_sandbox_rejects_non_allowlisted_statements[select 1; select 2]` | passed | 0.002 |
| 13 | `test_sql_sandbox_rejects_non_allowlisted_statements[with recursive x as(select 1 union all select 1 from x) select * from x]` | passed | 0.003 |
| 14 | `test_sql_sandbox_rejects_non_allowlisted_statements[select random() from records]` | passed | 0.002 |
| 15 | `test_sql_sandbox_rejects_non_allowlisted_statements[select 1.25 from records]` | passed | 0.003 |
| 16 | `test_sql_sandbox_rejects_non_allowlisted_statements[select 9223372036854775808]` | passed | 0.004 |
| 17 | `test_json_rejects_invalid_records[1]` | passed | 0.002 |
| 18 | `test_json_rejects_invalid_records[null]` | passed | 0.001 |
| 19 | `test_json_rejects_invalid_records[[]]` | passed | 0.002 |
| 20 | `test_json_rejects_invalid_records[[{"x":{"z":1}}]]` | passed | 0.002 |
| 21 | `test_json_rejects_invalid_records[[{"a":1,"a":2}]]` | passed | 0.001 |
| 22 | `test_json_rejects_invalid_records[[NaN]]` | passed | 0.001 |
| 23 | `test_describe_exact_core_statistics[values0-1-1]` | passed | 0.002 |
| 24 | `test_describe_exact_core_statistics[values1-3-1.5]` | passed | 0.002 |
| 25 | `test_describe_exact_core_statistics[values2-6-2]` | passed | 0.002 |
| 26 | `test_describe_exact_core_statistics[values3-0-0]` | passed | 0.002 |
| 27 | `test_describe_exact_core_statistics[values4-0.3-0.15]` | passed | 0.002 |
| 28 | `test_describe_percentiles_iqr_skew_and_kurtosis` | passed | 0.001 |
| 29 | `test_all_chart_kinds_render_standalone_light_dark_and_escape_text` | passed | 0.075 |
| 30 | `test_finance_template_produces_reconciled_bridge` | passed | 0.002 |
| 31 | `test_ab_template_calculates_two_proportion_test_and_interval` | passed | 0.002 |
| 32 | `test_risk_template_uses_explicit_data_and_reports_missing_owner_and_risk` | passed | 0.001 |
| 33 | `test_report_persists_numeric_faithfulness_for_model` | passed | 0.249 |
| 34 | `test_retry_creates_linked_new_report` | passed | 0.208 |
| 35 | `test_batch_dependency_cycle_rejected` | passed | 0.002 |
| 36 | `test_batch_dependency_orders_dependent_job` | passed | 0.253 |
| 37 | `test_independent_chart_catalog_and_svg_endpoint` | passed | 0.216 |
| 38 | `test_model_round_limit_is_enforced` | passed | 0.413 |
| 39 | `test_no_progress_guard_and_trace_observability` | passed | 0.236 |
| 40 | `test_jsonl_preserves_physical_source_lines` | passed | 0.001 |
