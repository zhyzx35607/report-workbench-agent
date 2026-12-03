from __future__ import annotations

import copy
import json
import shutil
import uuid
import webbrowser
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response

from .core import build_refresh, export_pdf, inspect_csv, load_template

_UNSET = object()


def _history_path(template_path: Path) -> Path:
    return template_path.parent / ".report_refresh" / f"{template_path.stem}.json"


def _read_history(template_path: Path) -> dict[str, Any]:
    path = _history_path(template_path)
    if not path.exists():
        return {"versions": []}
    try:
        history = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Saved report history is invalid JSON: {path}") from exc
    if not isinstance(history, dict) or not isinstance(history.get("versions"), list):
        raise TypeError(f"Saved report history has an invalid structure: {path}")
    return history


def load_baseline(
    template_path: Path,
    template: dict[str, Any],
    override_path: Path | None = None,
    *,
    include_mapping: bool = False,
) -> tuple:
    """Load the last confirmed CSV or the template's original prior file."""
    template_path = template_path.resolve()
    if override_path is not None:
        source_path = override_path.resolve()
        text = source_path.read_text(encoding="utf-8-sig")
        mapping = template["source_mapping"]
        name = source_path.name
    else:
        history = _read_history(template_path)
        if history["versions"]:
            version = history["versions"][-1]
            source_path = _history_path(template_path).parent / version["input_file"]
            text = source_path.read_text(encoding="utf-8-sig")
            mapping = version.get("source_mapping", template["source_mapping"])
            template["source_mapping"] = copy.deepcopy(mapping)
            name = version["source_name"]
        else:
            prior_file = template.get("prior_file")
            if not prior_file:
                raise ValueError("Template must set prior_file or have a confirmed report version")
            source_path = Path(prior_file)
            if not source_path.is_absolute():
                source_path = template_path.parent / source_path
            text = source_path.read_text(encoding="utf-8-sig")
            mapping = template["source_mapping"]
            name = source_path.name
    if include_mapping:
        return text, name, copy.deepcopy(mapping)
    return text, name


def ensure_filter_mappings(template: dict[str, Any]) -> dict[str, Any]:
    """Give each unmapped filter column a semantic mapping the web flow can edit."""
    mapping = template["source_mapping"]
    semantic_names = set(mapping["dimensions"]) | set(mapping["metrics"])
    for index, rule in enumerate(template.get("filters", []), start=1):
        column = rule["column"]
        if column in semantic_names:
            continue
        existing = next(
            (
                semantic
                for group in ("dimensions", "metrics")
                for semantic, source_column in mapping[group].items()
                if source_column == column
            ),
            None,
        )
        if existing is None:
            existing = f"filter_{index}"
            while existing in semantic_names:
                existing += "_field"
            mapping["dimensions"][existing] = column
            semantic_names.add(existing)
        rule["column"] = existing
    return template


def _write_version(
    template_path: Path,
    *,
    source_name: str,
    source_text: str,
    source_mapping: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    root = _history_path(template_path).parent
    version_id = uuid.uuid4().hex[:12]
    version_dir = root / "versions" / version_id
    version_dir.mkdir(parents=True, exist_ok=False)
    try:
        (version_dir / "input.csv").write_text(source_text, encoding="utf-8")
        (version_dir / "report.html").write_text(result["html"], encoding="utf-8")
        export_pdf(result, version_dir / "report.pdf")
    except Exception:
        shutil.rmtree(version_dir, ignore_errors=True)
        raise
    metrics = [
        {"id": item["id"], "label": item["label"], "value": item["current"]}
        for item in result["kpis"]
    ]
    return {
        "id": version_id,
        "source_name": source_name,
        "committed_at": datetime.now(UTC).isoformat(),
        "input_file": f"versions/{version_id}/input.csv",
        "html_file": f"versions/{version_id}/report.html",
        "pdf_file": f"versions/{version_id}/report.pdf",
        "source_mapping": source_mapping,
        "kpis": metrics,
    }


def _atomic_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def archive_refresh(
    template_path: Path,
    template: dict[str, Any],
    prior_text: str,
    current_text: str,
    *,
    prior_name: str,
    current_name: str,
    result: dict[str, Any],
    save_mapping: bool = False,
    current_mapping: dict[str, Any] | None = None,
    expected_latest_id: Any = _UNSET,
) -> list[dict[str, Any]]:
    """Archive the baseline and confirmed report before advancing its version."""
    template_path = template_path.resolve()
    history = _read_history(template_path)
    versions = list(history["versions"])
    latest_id = versions[-1]["id"] if versions else None
    if expected_latest_id is not _UNSET and expected_latest_id != latest_id:
        raise ValueError("The saved baseline changed after this preview. Preview the upload again.")

    selected_mapping = copy.deepcopy(current_mapping or template["source_mapping"])
    created_dirs: list[Path] = []
    history_saved = False
    original_template_text: str | None = None
    template_saved = False
    try:
        if not versions:
            baseline = build_refresh(
                template,
                prior_text,
                prior_text,
                prior_name=prior_name,
                current_name=prior_name,
            )
            baseline_version = _write_version(
                template_path,
                source_name=prior_name,
                source_text=prior_text,
                source_mapping=copy.deepcopy(template["source_mapping"]),
                result=baseline,
            )
            versions.append(baseline_version)
            created_dirs.append(
                _history_path(template_path).parent / "versions" / baseline_version["id"]
            )

        current_version = _write_version(
            template_path,
            source_name=current_name,
            source_text=current_text,
            source_mapping=selected_mapping,
            result=result,
        )
        versions.append(current_version)
        created_dirs.append(_history_path(template_path).parent / "versions" / current_version["id"])
        history["versions"] = versions
        if save_mapping and current_mapping is not None:
            original_template_text = template_path.read_text(encoding="utf-8")
            template["source_mapping"] = selected_mapping
            temporary = template_path.with_name(f"{template_path.name}.{uuid.uuid4().hex}.tmp")
            temporary.write_text(json.dumps(template, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temporary.replace(template_path)
            template_saved = True
        _atomic_json(_history_path(template_path), history)
        history_saved = True
        return versions
    except Exception:
        if not history_saved:
            for directory in created_dirs:
                shutil.rmtree(directory, ignore_errors=True)
            if template_saved and original_template_text is not None:
                temporary = template_path.with_name(f"{template_path.name}.{uuid.uuid4().hex}.tmp")
                temporary.write_text(original_template_text, encoding="utf-8")
                temporary.replace(template_path)
        raise


def _version_by_id(template_path: Path, version_id: str) -> dict[str, Any]:
    for version in _read_history(template_path)["versions"]:
        if version["id"] == version_id:
            return version
    raise HTTPException(status_code=404, detail="Report version was not found")


def create_app(template_file: Path) -> FastAPI:
    template_path = template_file.resolve()
    pending: dict[str, dict[str, Any]] = {}
    app = FastAPI(title="Report Refresh")
    static_dir = Path(__file__).parent / "static"

    @app.get("/", response_class=HTMLResponse)
    async def home() -> str:
        return (static_dir / "index.html").read_text(encoding="utf-8")

    @app.get("/static/{asset}")
    async def static_asset(asset: str) -> FileResponse:
        if asset not in {"app.js", "style.css"}:
            raise HTTPException(status_code=404, detail="Asset was not found")
        path = static_dir / asset
        return FileResponse(path)

    @app.get("/api/template")
    async def template_info() -> dict[str, Any]:
        template = load_template(template_path)
        prior_text, _ = load_baseline(template_path, template)
        ensure_filter_mappings(template)
        return {
            "name": template.get("name", template_path.stem),
            "source_mapping": template["source_mapping"],
            "prior_columns": inspect_csv(prior_text)["columns"],
            "export_settings": template.get("export_settings", {}),
        }

    @app.get("/api/history")
    async def history_list() -> list[dict[str, Any]]:
        versions = _read_history(template_path)["versions"]
        return [
            {
                "id": item["id"],
                "source_name": item["source_name"],
                "committed_at": item["committed_at"],
                "kpis": item.get("kpis", []),
                "html_url": f"/api/history/{item['id']}/html",
                "pdf_url": f"/api/history/{item['id']}/pdf",
            }
            for item in reversed(versions)
        ]

    @app.post("/api/inspect")
    async def inspect_upload(file: UploadFile = File(...)) -> dict[str, Any]:  # noqa: B008
        text = (await file.read()).decode("utf-8-sig")
        try:
            return inspect_csv(text)
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/preview")
    async def preview_upload(
        file: UploadFile = File(...),  # noqa: B008
        current_mapping_json: str = Form(""),
    ) -> dict[str, Any]:
        try:
            current_text = (await file.read()).decode("utf-8-sig")
            template = load_template(template_path)
            prior_text, prior_name = load_baseline(template_path, template)
            ensure_filter_mappings(template)
            current_mapping = (
                json.loads(current_mapping_json)
                if current_mapping_json
                else copy.deepcopy(template["source_mapping"])
            )
            latest = _read_history(template_path)["versions"]
            expected_latest_id = latest[-1]["id"] if latest else None
            result = build_refresh(
                template,
                prior_text,
                current_text,
                prior_name=prior_name,
                current_name=file.filename or "upload.csv",
                current_mapping=current_mapping,
            )
        except (TypeError, UnicodeDecodeError, json.JSONDecodeError, OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        token = uuid.uuid4().hex
        pending[token] = {
            "template": template,
            "prior_text": prior_text,
            "current_text": current_text,
            "prior_name": prior_name,
            "current_name": file.filename or "upload.csv",
            "current_mapping": current_mapping,
            "expected_latest_id": expected_latest_id,
            "result": result,
        }
        return {
            "token": token,
            "columns": result["columns"],
            "changed_columns": result["changed_columns"],
            "kpis": result["kpis"],
            "html_url": f"/api/preview/{token}/html",
            "pdf_url": f"/api/preview/{token}/pdf",
        }

    @app.get("/api/preview/{token}/html")
    async def preview_html(token: str) -> Response:
        item = pending.get(token)
        if item is None:
            raise HTTPException(status_code=404, detail="Preview has expired")
        return Response(item["result"]["html"], media_type="text/html; charset=utf-8")

    @app.get("/api/preview/{token}/pdf")
    async def preview_pdf(token: str) -> Response:
        item = pending.get(token)
        if item is None:
            raise HTTPException(status_code=404, detail="Preview has expired")
        preview_dir = _history_path(template_path).parent / "previews"
        preview_dir.mkdir(parents=True, exist_ok=True)
        path = preview_dir / f"{token}.pdf"
        try:
            export_pdf(item["result"], path)
            pdf_data = path.read_bytes()
        except Exception:
            path.unlink(missing_ok=True)
            raise
        path.unlink(missing_ok=True)
        try:
            preview_dir.rmdir()
        except OSError:
            pass
        return Response(
            pdf_data,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="refreshed-report.pdf"'},
        )

    @app.post("/api/confirm")
    async def confirm_refresh(token: str = Form(...)) -> dict[str, Any]:
        item = pending.get(token)
        if item is None:
            raise HTTPException(status_code=404, detail="Preview has expired")
        try:
            versions = archive_refresh(
                template_path,
                item["template"],
                item["prior_text"],
                item["current_text"],
                prior_name=item["prior_name"],
                current_name=item["current_name"],
                result=item["result"],
                save_mapping=True,
                current_mapping=item["current_mapping"],
                expected_latest_id=item["expected_latest_id"],
            )
        except (OSError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        pending.pop(token, None)
        version = versions[-1]
        return {
            "message": "Refresh confirmed and saved as the new baseline.",
            "version": version,
            "html_url": f"/api/history/{version['id']}/html",
            "pdf_url": f"/api/history/{version['id']}/pdf",
        }

    @app.get("/api/history/{version_id}/html")
    async def history_html(version_id: str) -> FileResponse:
        version = _version_by_id(template_path, version_id)
        path = _history_path(template_path).parent / version["html_file"]
        return FileResponse(path, media_type="text/html", filename="refreshed-report.html")

    @app.get("/api/history/{version_id}/pdf")
    async def history_pdf(version_id: str) -> FileResponse:
        version = _version_by_id(template_path, version_id)
        path = _history_path(template_path).parent / version["pdf_file"]
        return FileResponse(path, media_type="application/pdf", filename="refreshed-report.pdf")

    return app


def run_web(template_path: Path, host: str, port: int, *, open_browser: bool = True) -> None:
    import uvicorn

    app = create_app(template_path)
    if open_browser:
        app.add_event_handler("startup", lambda: webbrowser.open(f"http://{host}:{port}"))
    uvicorn.run(app, host=host, port=port)
