from datetime import date, datetime
from io import BytesIO
from uuid import uuid4

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from report_workbench.app import create_app


REPORT = """# 北区经营跟进报告

## 商机跟进
| 编号 | 客户 | 进度 |
| --- | --- | --- |
| 00123 | 星河科技 | 方案确认 |

## 销售表现
| 指标 | 金额 |
| --- | --- |
| 本月收入 | <span data-type=\"number\">1250.50</span> |
| 上月收入 | <span data-type=\"number\">749.50</span> |
| 原文比例 | 75.0 |

## 项目计划
| 事项 | 日期 |
| --- | --- |
| 验收 | <span data-type=\"date\">2026-12-11</span> |
| 会议记录中的日期 | 2026-12-12 |
"""


def _table_rows(sheet):
    return list(sheet.iter_rows(values_only=True))


def _find_table(sheet, headers):
    rows = _table_rows(sheet)
    expected = tuple(headers)
    for offset, row in enumerate(rows):
        if tuple(row[: len(expected)]) == expected:
            values = next((item for item in rows[offset + 1 :] if any(value is not None for value in item)), None)
            assert values is not None, f"工作表 {sheet.title} 缺少表头后的数据行"
            return dict(zip(expected, values))
    raise AssertionError(f"工作表 {sheet.title} 中找不到表头：{headers}")


def test_report_tables_download_as_typed_multisheet_workbook_without_changing_report(tmp_path):
    workspace = str(uuid4())
    report_id = str(uuid4())
    headers = {"X-Workspace-Id": workspace}

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "北区经营跟进报告", REPORT, "table-workbook-smoke"
        )

        before = client.get(f"/api/jobs/{report_id}", headers=headers)
        catalog = client.get(f"/api/jobs/{report_id}/tables", headers=headers)
        assert before.status_code == catalog.status_code == 200
        table_list = catalog.json()["tables"]
        assert len(table_list) == 3
        assert [table["section"] for table in table_list] == [
            "北区经营跟进报告 / 商机跟进",
            "北区经营跟进报告 / 销售表现",
            "北区经营跟进报告 / 项目计划",
        ]
        assert all(table["headers"] for table in table_list)

        downloaded = client.post(
            f"/api/jobs/{report_id}/tables/export",
            headers=headers,
            json={"table_ids": [table["id"] for table in table_list]},
        )
        assert downloaded.status_code == 200, downloaded.text
        assert "spreadsheetml.sheet" in downloaded.headers["content-type"]

        workbook = load_workbook(BytesIO(downloaded.content), data_only=False)
        assert len(workbook.sheetnames) == 3

        sheets_by_section = {
            section: next(
                sheet
                for sheet in workbook.worksheets
                if any(section in str(value) for row in _table_rows(sheet) for value in row if value is not None)
            )
            for section in ("商机跟进", "销售表现", "项目计划")
        }
        for sheet in workbook.worksheets:
            cell_text = " ".join(str(value) for row in _table_rows(sheet) for value in row if value is not None)
            assert "北区经营跟进报告" in cell_text

        pipeline = _find_table(sheets_by_section["商机跟进"], ["编号", "客户", "进度"])
        assert pipeline["编号"] == "00123"
        assert isinstance(pipeline["编号"], str)

        sales = sheets_by_section["销售表现"]
        rows = _table_rows(sales)
        header_offset = next(i for i, row in enumerate(rows) if tuple(row[:2]) == ("指标", "金额"))
        by_metric = {
            row[0]: row[1]
            for row in rows[header_offset + 1 :]
            if row and row[0] is not None
        }
        assert by_metric["本月收入"] == 1250.5
        assert by_metric["上月收入"] == 749.5
        assert sum((by_metric["本月收入"], by_metric["上月收入"])) == 2000
        assert by_metric["原文比例"] == "75.0"

        schedule = _find_table(sheets_by_section["项目计划"], ["事项", "日期"])
        assert schedule["日期"] == date(2026, 12, 11) or schedule["日期"] == datetime(2026, 12, 11)
        assert isinstance(schedule["日期"], (date, datetime))
        schedule_rows = _table_rows(sheets_by_section["项目计划"])
        schedule_header = next(i for i, row in enumerate(schedule_rows) if tuple(row[:2]) == ("事项", "日期"))
        meeting_date = next(
            row[1]
            for row in schedule_rows[schedule_header + 1 :]
            if row and row[0] == "会议记录中的日期"
        )
        assert meeting_date == "2026-12-12"

        after = client.get(f"/api/jobs/{report_id}", headers=headers)
        assert after.status_code == 200
        assert after.json()["markdown"] == before.json()["markdown"] == REPORT

        invalid_id = str(uuid4())
        client.app.state.store.create_template_report(
            invalid_id,
            workspace,
            "超精度报告",
            "| 指标 | 数值 |\n| --- | ---: |\n| 原值 | <span data-type=\"number\">1234567890123456</span> |",
            "table-workbook-precision-smoke",
        )
        invalid_catalog = client.get(f"/api/jobs/{invalid_id}/tables", headers=headers).json()
        rejected = client.post(
            f"/api/jobs/{invalid_id}/tables/export",
            headers=headers,
            json={"table_ids": [invalid_catalog["tables"][0]["id"]]},
        )
        assert rejected.status_code == 422
        assert "15 位有效数字" in rejected.json()["detail"]

