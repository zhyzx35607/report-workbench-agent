"""Run exactly forty deterministic offline runtime contract cases."""
from pathlib import Path
import argparse
import subprocess
import sys
import tempfile
from time import perf_counter
import xml.etree.ElementTree as ET


def select_cases(nodes):
    sql = [node for node in nodes if "::test_sql_sandbox_rejects_non_allowlisted_statements[" in node]
    malformed_json = [node for node in nodes if "::test_json_rejects_invalid_records[" in node]
    statistics = [node for node in nodes if any(token in node for token in (
        "::test_describe_exact_core_statistics[", "::test_describe_percentiles_iqr_skew_and_kurtosis"))]
    visual = [node for node in nodes if any(token in node for token in (
        "::test_all_chart_kinds_render_standalone_light_dark_and_escape_text",
        "::test_finance_template_produces_reconciled_bridge",
        "::test_ab_template_calculates_two_proportion_test_and_interval",
        "::test_risk_template_uses_explicit_data_and_reports_missing_owner_and_risk"))]
    app_agent = [node for node in nodes if any(token in node for token in (
        "::test_report_persists_numeric_faithfulness_for_model",
        "::test_retry_creates_linked_new_report",
        "::test_batch_dependency_cycle_rejected",
        "::test_batch_dependency_orders_dependent_job",
        "::test_independent_chart_catalog_and_svg_endpoint",
        "::test_no_progress_guard_and_trace_observability",
        "::test_model_round_limit_is_enforced"))]
    cases = sql + malformed_json + statistics + visual + app_agent
    if (len(sql), len(malformed_json), len(statistics), len(visual), len(app_agent), len(cases)) != (16, 6, 6, 4, 7, 39):
        raise RuntimeError(f"Runtime inventory changed unexpectedly: {len(sql)} SQL, {len(malformed_json)} JSON, {len(statistics)} statistics, {len(visual)} visual, {len(app_agent)} app/protocol cases")
    jsonl = next((node for node in nodes if "::test_jsonl_preserves_physical_source_lines" in node), None)
    if jsonl is None:
        raise RuntimeError("JSONL physical-line contract is missing")
    cases.append(jsonl)
    if len(cases) != 40 or len(set(cases)) != 40:
        raise RuntimeError("Runtime evaluation must contain exactly 40 distinct tests")
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("docs/eval-runtime-40.md"))
    parser.add_argument("--base-url", help="Optional OpenAI-compatible endpoint; live evaluation is outside the offline suite.")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.base_url:
        raise SystemExit("Live model evaluation export is not implemented; the deterministic offline suite never calls an external model.")
    started = perf_counter()
    files = ["tests/test_v2_data.py", "tests/test_visual_v2.py", "tests/test_app_v2.py",
             "tests/test_agent.py", "tests/test_v02.py"]
    collection = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", *files],
                                cwd=root, text=True, capture_output=True, check=False)
    if collection.returncode:
        raise RuntimeError(collection.stdout + collection.stderr)
    nodes = [line.strip() for line in collection.stdout.splitlines() if line.startswith("tests/") and "::" in line]
    cases = select_cases(nodes)
    with tempfile.TemporaryDirectory(prefix="report-runtime-eval-") as directory:
        junit = Path(directory) / "results.xml"
        result = subprocess.run([sys.executable, "-m", "pytest", "-q", *cases, "--junitxml=" + str(junit)],
                                cwd=root, check=False)
        entries = []
        if junit.exists():
            for case in ET.parse(junit).iter("testcase"):
                state = "failed" if case.find("failure") is not None or case.find("error") is not None else "skipped" if case.find("skipped") is not None else "passed"
                entries.append({"name": case.attrib["name"], "status": state,
                                "seconds": float(case.attrib.get("time", 0))})
    passed = sum(entry["status"] == "passed" for entry in entries)
    status = "passed" if result.returncode == 0 and len(entries) == 40 and passed == 40 else "failed"
    lines = ["# Runtime Evaluation · 40 Offline Scenarios", "",
             "Scope: deterministic local fixtures and mocked model transports; no live model endpoint is called. Each row maps to an actual pytest assertion case.", "",
             f"**Result: {passed}/40 passed** · elapsed {perf_counter()-started:.2f}s · status **{status}**", "",
             "| # | Scenario / test | Status | Seconds |", "|---:|---|---|---:|"]
    for index, entry in enumerate(entries, 1):
        lines.append(f"| {index} | `{entry['name']}` | {entry['status']} | {entry['seconds']:.3f} |")
    lines.append("")
    output = args.output if args.output.is_absolute() else root / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines), encoding="utf-8")
    print(f"{status.upper()}: {passed}/40 runtime cases; {output}")
    raise SystemExit(0 if status == "passed" else 1)


if __name__ == "__main__":
    main()
