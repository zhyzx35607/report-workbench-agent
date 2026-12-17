import json

import pytest

from report_workbench_agent.report_templates.local import (
    create_local_template,
    get_local_template,
    list_local_templates,
    render_local_template,
)


def test_local_template_captures_source_and_excludes_asset_sections(tmp_path):
    template = create_local_template(
        "项目报告",
        source_markdown=(
            "## 概况\n摘要内容\n\n"
            "## 附件\n[下载](private.csv)\n\n"
            "## 结论\n结论正文"
        ),
        directory=tmp_path,
    )

    assert [section["title"] for section in template["sections"]] == ["概况", "结论"]
    rendered = render_local_template("项目报告", directory=tmp_path)
    assert "摘要内容" in rendered["markdown"]
    assert "结论正文" in rendered["markdown"]
    assert "private.csv" not in rendered["markdown"]


def test_repeated_empty_sections_and_instructions_are_rendered(tmp_path):
    template = create_local_template(
        "复盘",
        section_titles=["进展", "进展"],
        instructions="用简体中文撰写，并列出风险。",
        directory=tmp_path,
    )

    assert [section["id"] for section in template["sections"]] == ["section", "section-2", "section-3"]
    assert [section["title"] for section in template["sections"]] == ["进展", "进展", "写作要求"]
    rendered = render_local_template("复盘", directory=tmp_path)
    assert rendered["markdown"].count("## 进展") == 2
    assert "## 写作要求\n\n用简体中文撰写，并列出风险。" in rendered["markdown"]


def test_local_template_round_trip_duplicate_and_safe_filename(tmp_path):
    created = create_local_template("../unsafe name", section_titles=["总结"], directory=tmp_path)

    assert get_local_template("../unsafe name", tmp_path) == created
    assert list_local_templates(tmp_path) == [created]
    assert len(list(tmp_path.glob("*.json"))) == 1
    assert not (tmp_path.parent / "unsafe name.json").exists()
    with pytest.raises(ValueError, match="已存在"):
        create_local_template("../unsafe name", section_titles=["其他"], directory=tmp_path)
    with pytest.raises(ValueError, match="找不到"):
        get_local_template("不存在", tmp_path)


def test_corrupt_local_template_json_has_clear_error(tmp_path):
    template = create_local_template("待损坏", section_titles=["内容"], directory=tmp_path)
    path = next(tmp_path.glob("*.json"))
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(ValueError, match="JSON 已损坏"):
        get_local_template(template["name"], tmp_path)
    with pytest.raises(ValueError, match="JSON 已损坏"):
        list_local_templates(tmp_path)


def test_local_template_uses_xdg_config_home_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    create_local_template("XDG 模板", section_titles=["摘要"])

    stored = tmp_path / "report-workbench" / "templates"
    assert json.loads(next(stored.glob("*.json")).read_text(encoding="utf-8"))["name"] == "XDG 模板"


def test_local_template_reports_unwritable_storage_location(tmp_path):
    storage_file = tmp_path / "not-a-directory"
    storage_file.write_text("占用路径", encoding="utf-8")

    with pytest.raises(ValueError, match="无法保存本地模板"):
        create_local_template("无法保存", section_titles=["摘要"], directory=storage_file)
