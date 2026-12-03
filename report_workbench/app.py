from __future__ import annotations

import asyncio
import base64
import csv
import html
import io
import json
import os
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from markdown_it import MarkdownIt
from pydantic import ValidationError

from report_workbench_agent.weekly_brief import build_brief

from . import agent, engine
from .charts import chart_specs, compare_reports, render_charts, render_svg
from .connectors import load_tables
from .faithfulness import verify_numbers
from .store import Store

STATIC = Path(__file__).parent / "static"
TERMINAL = {"completed", "failed", "cancelled"}


class BodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > 8 * 1024 * 1024:
                await Response("请求超过 8 MiB 上限", status_code=413)(scope, receive, send)
                return
            if not message.get("more_body", False):
                break
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def normalize_workspace(value: str | None) -> str:
    try:
        return str(UUID(value or ""))
    except (ValueError, AttributeError) as exc:
        raise HTTPException(400, "需要有效的工作区标识") from exc


def export_html(markdown: str, title: str, evidence: list[dict] | None = None) -> str:
    rendered = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table").render(markdown)
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
<title>{html.escape(title)}</title><style>body{{font-family:system-ui,sans-serif;max-width:960px;margin:48px auto;padding:0 24px;color:#172a35;line-height:1.75}}table{{border-collapse:collapse;width:100%;font-size:.88rem;display:block;overflow:auto}}td,th{{padding:8px 12px;border:1px solid #ccd8dc;text-align:left}}th{{background:#eef5f5}}pre{{white-space:pre-wrap}}code{{overflow-wrap:anywhere}}blockquote{{border-left:3px solid #2e8b85;padding-left:18px;color:#475d67}}.data-chart{{margin:20px 0;border:1px solid #dce6e1;padding:16px;border-radius:10px;break-inside:avoid}}.data-chart svg{{width:100%;height:auto}}figcaption{{font-size:12px;color:#61756c}}@media print{{body{{margin:0;max-width:none}}table{{font-size:9pt}}}}</style><article>{render_charts(evidence or [])}{rendered}</article></html>"""


def create_app(data_dir: Path | None = None) -> FastAPI:
    tasks: dict[str, asyncio.Task] = {}
    retry_requests = OrderedDict()

    @asynccontextmanager
    async def lifespan(app):
        try:
            concurrency = int(os.getenv("REPORT_QUEUE_CONCURRENCY", "1"))
        except ValueError as exc:
            raise ValueError("REPORT_QUEUE_CONCURRENCY must be an integer from 1 to 4") from exc
        if not 1 <= concurrency <= 4:
            raise ValueError("REPORT_QUEUE_CONCURRENCY must be an integer from 1 to 4")
        app.state.queue_concurrency = concurrency
        app.state.queue_slot = asyncio.Semaphore(concurrency)
        app.state.store = Store(data_dir or Path(os.getenv("REPORT_DATA_DIR", "data")))
        yield
        for task in list(tasks.values()):
            task.cancel()
        if tasks:
            await asyncio.gather(*list(tasks.values()), return_exceptions=True)

    app = FastAPI(title="Report Workbench Agent", lifespan=lifespan)
    app.add_middleware(BodyLimitMiddleware)

    async def process(job_id: str, request: engine.ReportRequest):
        store = app.state.store
        trace = []
        attempt = 1

        async def record_step(entry):
            trace.append({**entry, "attempt": attempt})
            store.update(job_id, trace=json.dumps(trace, ensure_ascii=False), stage=entry['summary'],
                         progress=60 + min(entry['round'], agent.MAX_ROUNDS) * 4)
            await asyncio.sleep(0)

        for attempt in range(1, request.retries + 2):
            try:
                store.update(job_id, status="running", stage="读取与校验输入", progress=5, attempt=attempt)
                evidence = []
                for i, source in enumerate(request.sources):
                    store.update(job_id, stage=f"分析 {source.name}", progress=10 + int(i / len(request.sources) * 50))
                    evidence.append(await asyncio.to_thread(engine.analyze_source, source))
                model_text = None
                tool_results = []
                if request.mode == "model":
                    store.update(job_id, stage="等待模型分析统计与摘录", progress=65)
                    model_text = await engine.call_model(engine.effective_instruction(request), engine.model_evidence(evidence))
                elif request.mode == "agent":
                    tables = await asyncio.to_thread(load_tables, request.sources)
                    model_text = await agent.run_agent(engine.effective_instruction(request), engine.model_evidence(evidence),
                                                       record_step, tables, tool_results)
                store.update(job_id, stage="核验数值并整理报告", progress=90)
                audit = await asyncio.to_thread(verify_numbers, model_text, evidence, tool_results) if model_text is not None else None
                report = await asyncio.to_thread(engine.compose_report, request, evidence, model_text, trace, audit)
                store.update(job_id, status="completed", stage="报告已保存", progress=100, markdown=report,
                             faithfulness=json.dumps(audit, ensure_ascii=False), evidence=json.dumps(evidence, ensure_ascii=False))
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                error = str(exc) if isinstance(exc, ValueError) else "内部处理错误，未生成报告"
                if trace:
                    trace.append({"attempt": attempt, "round": trace[-1]['round'], "kind": "error", "status": "failed", "summary": error})
                if attempt > request.retries:
                    store.update(job_id, status="failed", stage="处理失败", error=error, trace=json.dumps(trace, ensure_ascii=False))
                    return
                store.update(job_id, stage=f"第 {attempt} 次尝试失败，等待重试", trace=json.dumps(trace, ensure_ascii=False))
                await asyncio.sleep(0.1 * attempt)

    async def queued_process(job_id, request, workspace, prerequisites):
        store = app.state.store
        try:
            if prerequisites:
                store.update(job_id, stage="等待前置任务")
                for parent_id, done in prerequisites:
                    await done.wait()
                    if store.get(parent_id, workspace)["status"] != "completed":
                        store.update(job_id, status="failed", stage="前置任务未完成", error="前置任务未成功，未运行此报告")
                        return
            async with app.state.queue_slot:
                await process(job_id, request)
        except asyncio.CancelledError:
            store.update(job_id, status='cancelled', stage='已取消', error='')
            raise

    def enqueue(job_id, request, workspace, prerequisites=(), done=None):
        retry_requests[job_id] = request
        while len(retry_requests) > 16:
            retry_requests.popitem(last=False)
        task = asyncio.create_task(queued_process(job_id, request, workspace, prerequisites))
        tasks[job_id] = task

        def finished(_):
            tasks.pop(job_id, None)
            if done is not None:
                done.set()

        task.add_done_callback(finished)

    def check_capacity(workspace, count, mode):
        if mode in {'model', 'agent'} and not engine.model_configured():
            raise HTTPException(400, '模型模式尚未配置；请使用规则模式或配置模型环境变量')
        if len(tasks) + count > 16 or app.state.store.pending(workspace) + count > 9:
            raise HTTPException(429, '队列已满：每工作区最多 9 个未结束任务，全局最多 16 个')

    def owned_batch(batch_id, workspace):
        batch = app.state.store.batch(batch_id, workspace)
        if batch is None:
            raise HTTPException(404, '找不到该工作区的批次')
        return batch

    def owned(job_id, workspace):
        job = app.state.store.get(job_id, workspace)
        if job is None:
            raise HTTPException(404, "找不到该工作区的报告")
        return job

    @app.get("/api/config")
    def config():
        return {"model_available": engine.model_configured(), "max_source_bytes": engine.MAX_SOURCE_BYTES,
                "max_total_bytes": engine.MAX_TOTAL_BYTES, "max_sources": 8, "agent_max_rounds": agent.MAX_ROUNDS,
                'templates': engine.TEMPLATES, 'queue_concurrency': app.state.queue_concurrency, 'version': '2.0.0'}

    @app.post("/api/uploads")
    async def upload(file: UploadFile = File(...), x_workspace_id: str | None = Header(default=None)):
        normalize_workspace(x_workspace_id)
        filename = (file.filename or "").replace("\\", "/").split("/")[-1]
        kind = Path(filename).suffix.lower().lstrip(".")
        kind = {"sqlite3": "sqlite", "db": "sqlite"}.get(kind, kind)
        if kind not in {"md", "txt", "csv", "json", "jsonl", "csv_collection", "sheets", "sqlite"}:
            await file.close()
            raise HTTPException(415, "支持 .md、.txt、.csv、.json、.jsonl、.sheets 与 SQLite 快照")
        raw = await file.read(engine.MAX_SOURCE_BYTES + 1)
        await file.close()
        if len(raw) > engine.MAX_SOURCE_BYTES:
            raise HTTPException(413, "单个输入不得超过 1 MiB")
        try:
            text = base64.b64encode(raw).decode("ascii") if kind == "sqlite" else raw.decode("utf-8-sig")
            source = engine.Source(name=filename, kind=kind, content=text)
            if kind not in {"md", "txt"}:
                await asyncio.to_thread(load_tables, [source])
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "文件必须使用 UTF-8 编码") from exc
        except (ValidationError, ValueError) as exc:
            message = "输入无效、为空或超过限制" if isinstance(exc, ValidationError) else str(exc)
            raise HTTPException(422, message) from exc
        return source.model_dump()

    @app.post("/api/weekly-brief/columns")
    async def weekly_brief_columns(file: UploadFile = File(...)):
        filename = (file.filename or "").replace("\\", "/").split("/")[-1]
        if Path(filename).suffix.lower() != ".csv":
            await file.close()
            raise HTTPException(415, "请选择 CSV 文件")
        raw = await file.read(engine.MAX_SOURCE_BYTES + 1)
        await file.close()
        if len(raw) > engine.MAX_SOURCE_BYTES:
            raise HTTPException(413, "CSV 文件不得超过 1 MiB")
        try:
            rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")))
            columns = next(rows, None)
        except (UnicodeDecodeError, csv.Error) as exc:
            raise HTTPException(422, "CSV 必须使用 UTF-8 编码且格式有效") from exc
        if not columns or not any(column.strip() for column in columns):
            raise HTTPException(422, "CSV 必须包含列名行")
        preview = []
        row_count = 0
        for row in rows:
            if not any(value.strip() for value in row):
                continue
            row_count += 1
            if len(preview) < 8:
                preview.append(row)
        return {"filename": filename, "columns": columns, "preview": preview, "row_count": row_count}

    @app.post("/api/weekly-brief")
    async def create_weekly_brief(
        file: UploadFile = File(...),
        date_column: str = Form(...),
        metric_column: str = Form(...),
        group_column: str = Form(...),
        week_start: str = Form(...),
        narrative: str = Form(""),
    ):
        filename = (file.filename or "").replace("\\", "/").split("/")[-1]
        if Path(filename).suffix.lower() != ".csv":
            await file.close()
            raise HTTPException(415, "请选择 CSV 文件")
        raw = await file.read(engine.MAX_SOURCE_BYTES + 1)
        await file.close()
        if len(raw) > engine.MAX_SOURCE_BYTES:
            raise HTTPException(413, "CSV 文件不得超过 1 MiB")
        try:
            csv_text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "CSV 必须使用 UTF-8 编码") from exc
        try:
            return await asyncio.to_thread(
                build_brief, csv_text, date_column, metric_column, group_column, week_start,
                source_name=filename, narrative=narrative.strip() or None,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/jobs", status_code=202)
    async def create_job(request: engine.ReportRequest, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        check_capacity(workspace, 1, request.mode)
        job_id = str(uuid4())
        app.state.store.create(job_id, workspace, request.title, request.mode, [engine.metadata(s) for s in request.sources], request.template)
        enqueue(job_id, request, workspace)
        return {"id": job_id}

    @app.post('/api/batches', status_code=202)
    async def create_batch(request: engine.BatchRequest, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        check_capacity(workspace, len(request.templates), request.mode)
        batch_id = str(uuid4())
        jobs = [(str(uuid4()), engine.ReportRequest(**{**request.model_dump(exclude={'templates', 'dependencies'}),
                 'template': template, 'title': request.title[:108] + ' · ' + engine.TEMPLATES[template]['name']}))
                for template in request.templates]
        app.state.store.create_batch(batch_id, workspace, request.title, jobs)
        nodes = {value.template: (job_id, asyncio.Event()) for job_id, value in jobs}
        for job_id, value in jobs:
            prerequisites = [nodes[parent] for parent in request.dependencies.get(value.template, [])]
            enqueue(job_id, value, workspace, prerequisites, nodes[value.template][1])
        app.state.store.attach_dependencies(workspace, [(job_id, [parent for parent, _ in
            [nodes[t] for t in request.dependencies.get(value.template, [])]]) for job_id, value in jobs])
        return {'id': batch_id, 'job_ids': [job_id for job_id, _ in jobs]}

    @app.get('/api/batches')
    def batches(x_workspace_id: str | None = Header(default=None)):
        return app.state.store.batches(normalize_workspace(x_workspace_id))

    @app.get('/api/batches/{batch_id}')
    def batch(batch_id: str, x_workspace_id: str | None = Header(default=None)):
        result = owned_batch(batch_id, normalize_workspace(x_workspace_id))
        for job in result['jobs']:
            for key in ('markdown', 'evidence', 'faithfulness'):
                job.pop(key, None)
        return result

    @app.get('/api/batches/{batch_id}/export/zip')
    def batch_zip(batch_id: str, x_workspace_id: str | None = Header(default=None)):
        result = owned_batch(batch_id, normalize_workspace(x_workspace_id))
        if not result['terminal']:
            raise HTTPException(409, '请等待批次全部结束后导出，或取消未完成任务')
        if not result['completed']:
            raise HTTPException(409, '批次没有已完成报告可导出')
        buffer = io.BytesIO()
        manifest = {'batch_id': batch_id, 'title': result['title'], 'jobs': []}
        with ZipFile(buffer, 'w', compression=ZIP_DEFLATED) as archive:
            for job in result['jobs']:
                # Entry names use server UUIDs only, never titles or uploaded filenames.
                prefix = str(UUID(job['id']))
                files = []
                if job['status'] == 'completed':
                    for suffix, content in [('md', job['markdown']), ('html', export_html(job['markdown'], job['title'], job['evidence']))]:
                        filename = prefix + '.' + suffix
                        archive.writestr(filename, content)
                        files.append(filename)
                manifest['jobs'].append({'id': job['id'], 'title': job['title'], 'template': job['template'], 'status': job['status'], 'files': files})
            archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
        return Response(buffer.getvalue(), media_type='application/zip', headers={'Content-Disposition': f'attachment; filename="batch-{batch_id[:8]}.zip"', 'X-Content-Type-Options': 'nosniff'})

    @app.get('/api/compare')
    def compare(left: str, right: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        if left == right:
            raise HTTPException(422, '请选择两份不同报告')
        a, b = owned(left, workspace), owned(right, workspace)
        if a['status'] != 'completed' or b['status'] != 'completed':
            raise HTTPException(409, '只能比较已完成报告')
        if not a['evidence'] or not b['evidence']:
            raise HTTPException(409, '旧版报告缺少指标快照，请重新生成后比较')
        return compare_reports(a, b)

    @app.get("/api/jobs")
    def history(x_workspace_id: str | None = Header(default=None)):
        return app.state.store.history(normalize_workspace(x_workspace_id))

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, x_workspace_id: str | None = Header(default=None)):
        return owned(job_id, normalize_workspace(x_workspace_id))

    @app.get('/api/jobs/{job_id}/trace')
    def trace_export(job_id: str, x_workspace_id: str | None = Header(default=None)):
        job = owned(job_id, normalize_workspace(x_workspace_id))
        return Response(json.dumps({'job_id': job['id'], 'status': job['status'], 'mode': job['mode'],
                                    'template': job['template'], 'trace': job['trace']}, ensure_ascii=False, indent=2),
                        media_type='application/json', headers={'Content-Disposition': f'attachment; filename="trace-{job_id[:8]}.json"', 'X-Content-Type-Options': 'nosniff'})

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] in TERMINAL:
            raise HTTPException(409, "任务已经结束")
        task = tasks.get(job_id)
        if task:
            task.cancel()
        trace = job.get('trace', [])
        if trace:
            trace.append({"round": trace[-1]['round'], "kind": "cancel", "status": "cancelled", "summary": "任务已取消，停止后续模型与工具调用"})
        app.state.store.update(job_id, status="cancelled", stage="已取消", trace=json.dumps(trace, ensure_ascii=False))
        return owned(job_id, workspace)

    @app.post("/api/jobs/{job_id}/retry", status_code=202)
    async def retry(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        previous = owned(job_id, workspace)
        request = retry_requests.get(job_id)
        if previous["status"] not in {"failed", "cancelled"} or request is None:
            raise HTTPException(409, "只能重试当前服务会话中仍保留输入的失败或取消任务")
        check_capacity(workspace, 1, request.mode)
        new_id = str(uuid4())
        app.state.store.create(new_id, workspace, request.title, request.mode, previous["sources"], request.template,
                               retry_of=job_id)
        enqueue(new_id, request, workspace)
        return {"id": new_id}

    @app.get("/api/jobs/{job_id}/charts")
    def charts(job_id: str, x_workspace_id: str | None = Header(default=None)):
        job = owned(job_id, normalize_workspace(x_workspace_id))
        if job["status"] != "completed":
            raise HTTPException(409, "报告尚未完成")
        return [{key: spec[key] for key in ("id", "kind", "title")} for spec in chart_specs(job["evidence"])]

    @app.get("/api/jobs/{job_id}/charts/{chart_id}.svg")
    def chart(job_id: str, chart_id: str, theme: str = Query("light", pattern="^(light|dark)$"),
              download: bool = False, x_workspace_id: str | None = Header(default=None)):
        job = owned(job_id, normalize_workspace(x_workspace_id))
        if job["status"] != "completed":
            raise HTTPException(409, "报告尚未完成")
        spec = next((spec for spec in chart_specs(job["evidence"]) if spec["id"] == chart_id), None)
        if spec is None:
            raise HTTPException(404, "找不到图表")
        headers = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"}
        if download:
            headers["Content-Disposition"] = 'attachment; filename="report-chart.svg"'
        return Response(render_svg(spec, theme=theme), media_type="image/svg+xml", headers=headers)

    @app.get("/api/jobs/{job_id}/events")
    async def events(job_id: str, workspace: str = Query(...)):
        owner = normalize_workspace(workspace)
        owned(job_id, owner)

        async def stream():
            previous = None
            while True:
                job = owned(job_id, owner)
                job.pop("markdown", None)
                job.pop('evidence', None)
                job.pop('faithfulness', None)
                text = json.dumps(job, ensure_ascii=False)
                if text != previous:
                    yield f"event: progress\ndata: {text}\n\n"
                    previous = text
                if job["status"] in TERMINAL:
                    break
                await asyncio.sleep(0.2)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/jobs/{job_id}/export/{format}")
    def export(job_id: str, format: str, x_workspace_id: str | None = Header(default=None)):
        job = owned(job_id, normalize_workspace(x_workspace_id))
        if job['status'] != 'completed':
            raise HTTPException(409, "只有完成的报告可以导出")
        if format not in {"md", "html"}:
            raise HTTPException(400, "只支持 md 或 html 导出")
        headers = {"Content-Disposition": f'attachment; filename="report-{job_id[:8]}.{format}"', "X-Content-Type-Options": "nosniff"}
        if format == "md":
            return Response(job['markdown'], media_type="text/markdown; charset=utf-8", headers=headers)
        return HTMLResponse(export_html(job['markdown'], job['title'], job['evidence']), headers=headers)

    @app.get("/api/jobs/{job_id}/preview")
    def preview(job_id: str, workspace: str = Query(...)):
        job = owned(job_id, normalize_workspace(workspace))
        if job['status'] != 'completed':
            raise HTTPException(409, "报告尚未完成")
        return HTMLResponse(export_html(job['markdown'], job['title'], job['evidence']))

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
