import re
from pathlib import Path


def test_python_smoke_scripts_referenced_by_ci_exist():
    repository_root = Path(__file__).resolve().parents[1]
    workflow = repository_root / ".github" / "workflows" / "test.yml"
    content = workflow.read_text(encoding="utf-8")
    script_paths = re.findall(
        r"^\s+run:\s+python\s+(scripts/[^\s]+\.py)\s*$",
        content,
        flags=re.MULTILINE,
    )

    assert script_paths, "CI 工作流中未找到 Python 冒烟脚本步骤"

    missing = [path for path in script_paths if not (repository_root / path).is_file()]
    assert not missing, f"CI 工作流引用了不存在的冒烟脚本：{', '.join(missing)}"
