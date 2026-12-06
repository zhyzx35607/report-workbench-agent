from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "reports.sqlite3"
        with self.connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, workspace TEXT NOT NULL, title TEXT NOT NULL,
                mode TEXT NOT NULL, status TEXT NOT NULL, stage TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0, sources TEXT NOT NULL,
                markdown TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
            conn.execute("CREATE INDEX IF NOT EXISTS jobs_workspace ON jobs(workspace, created_at)")
            columns = {row['name'] for row in conn.execute('PRAGMA table_info(jobs)')}
            if 'trace' not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN trace TEXT NOT NULL DEFAULT '[]'")
            for name, definition in {'template': "TEXT NOT NULL DEFAULT 'study'", 'batch_id': 'TEXT',
                                     'evidence': "TEXT NOT NULL DEFAULT '[]'", 'faithfulness': "TEXT NOT NULL DEFAULT 'null'",
                                     'dependencies': "TEXT NOT NULL DEFAULT '[]'", 'attempt': 'INTEGER NOT NULL DEFAULT 0',
                                     'retry_of': 'TEXT'}.items():
                if name not in columns:
                    conn.execute(f'ALTER TABLE jobs ADD COLUMN {name} {definition}')
            if 'chart_blocks' not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN chart_blocks TEXT NOT NULL DEFAULT '[]'")
            if 'import_summary' not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN import_summary TEXT NOT NULL DEFAULT '{}'")
            conn.execute('''CREATE TABLE IF NOT EXISTS report_resources (
                id TEXT NOT NULL, report_id TEXT NOT NULL, workspace TEXT NOT NULL,
                filename TEXT NOT NULL, media_type TEXT NOT NULL, content BLOB NOT NULL,
                PRIMARY KEY (id, report_id, workspace))''')
            conn.execute('CREATE INDEX IF NOT EXISTS report_resources_report ON report_resources(report_id, workspace)')
            conn.execute('''CREATE TABLE IF NOT EXISTS report_versions (
                id TEXT PRIMARY KEY, report_id TEXT NOT NULL, workspace TEXT NOT NULL,
                name TEXT NOT NULL, saved_at TEXT NOT NULL, snapshot TEXT NOT NULL)''')
            conn.execute('CREATE INDEX IF NOT EXISTS report_versions_report ON report_versions(report_id, workspace, saved_at)')
            legacy_reports = conn.execute('''SELECT jobs.id,jobs.workspace,jobs.title,jobs.markdown,
                    jobs.chart_blocks,jobs.updated_at FROM jobs
                WHERE jobs.status='completed' AND NOT EXISTS (
                    SELECT 1 FROM report_versions WHERE report_versions.report_id=jobs.id
                        AND report_versions.workspace=jobs.workspace
                )''').fetchall()
            for report in legacy_reports:
                self._insert_report_version(
                    conn, report['id'], report['workspace'], '初始版本', report['title'],
                    report['markdown'], json.loads(report['chart_blocks']), report['updated_at'],
                )
            conn.execute('CREATE TABLE IF NOT EXISTS batches (id TEXT PRIMARY KEY, workspace TEXT NOT NULL, title TEXT NOT NULL, created_at TEXT NOT NULL)')
            conn.execute('''CREATE TABLE IF NOT EXISTS budget_variance (
                id TEXT PRIMARY KEY, workspace TEXT NOT NULL, payload TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')
            conn.execute('CREATE INDEX IF NOT EXISTS budget_variance_workspace ON budget_variance(workspace, created_at)')
            conn.execute('''CREATE TABLE IF NOT EXISTS variance_briefs (
                id TEXT PRIMARY KEY, workspace TEXT NOT NULL, payload TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')
            conn.execute('CREATE INDEX IF NOT EXISTS variance_briefs_workspace ON variance_briefs(workspace, created_at)')

            conn.execute('''CREATE TABLE IF NOT EXISTS weekly_briefs (
                id TEXT PRIMARY KEY, workspace TEXT NOT NULL, title TEXT NOT NULL,
                payload TEXT NOT NULL, created_at TEXT NOT NULL)''')
            conn.execute('CREATE INDEX IF NOT EXISTS weekly_briefs_workspace ON weekly_briefs(workspace, created_at)')
            conn.execute('''CREATE TABLE IF NOT EXISTS report_templates (
                id TEXT PRIMARY KEY, workspace TEXT NOT NULL, payload TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')
            conn.execute('CREATE INDEX IF NOT EXISTS report_templates_workspace ON report_templates(workspace, updated_at)')
            conn.execute("UPDATE jobs SET status='cancelled', stage='服务重启，任务已中止', updated_at=? WHERE status IN ('queued','running')", (now(),))

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def create(self, job_id, workspace, title, mode, sources, template='study', batch_id=None, retry_of=None):
        timestamp = now()
        with self.connect() as conn:
            conn.execute("INSERT INTO jobs(id,workspace,title,mode,status,stage,sources,created_at,updated_at,template,batch_id,retry_of) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         (job_id, workspace, title, mode, "queued", "等待队列", json.dumps(sources, ensure_ascii=False), timestamp, timestamp, template, batch_id, retry_of))

    def create_batch(self, batch_id, workspace, title, jobs):
        timestamp = now()
        with self.connect() as conn:
            conn.execute('INSERT INTO batches VALUES (?,?,?,?)', (batch_id, workspace, title, timestamp))
            for job_id, request in jobs:
                from .engine import metadata
                conn.execute("INSERT INTO jobs(id,workspace,title,mode,status,stage,sources,created_at,updated_at,template,batch_id,dependencies) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                             (job_id, workspace, request.title, request.mode, 'queued', '等待队列', json.dumps([metadata(s) for s in request.sources], ensure_ascii=False), timestamp, timestamp, request.template, batch_id, json.dumps([])))

    def attach_dependencies(self, workspace, jobs):
        with self.connect() as conn:
            conn.executemany("UPDATE jobs SET dependencies=? WHERE workspace=? AND id=?",
                             [(json.dumps(parents), workspace, job_id) for job_id, parents in jobs])

    def batch(self, batch_id, workspace):
        with self.connect() as conn:
            row = conn.execute('SELECT id,title,created_at FROM batches WHERE id=? AND workspace=?', (batch_id, workspace)).fetchone()
            if row is None:
                return None
            jobs = [self.decode(job) for job in conn.execute('SELECT * FROM jobs WHERE batch_id=? AND workspace=? ORDER BY rowid', (batch_id, workspace))]
        return {**dict(row), 'jobs': jobs, 'terminal': all(j['status'] in {'completed','failed','cancelled'} for j in jobs),
                'completed': sum(j['status'] == 'completed' for j in jobs)}

    def batches(self, workspace):
        with self.connect() as conn:
            return [dict(row) for row in conn.execute('SELECT id,title,created_at FROM batches WHERE workspace=? ORDER BY created_at DESC LIMIT 50', (workspace,))]

    def pending(self, workspace):
        with self.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM jobs WHERE workspace=? AND status IN ('queued','running')", (workspace,)).fetchone()[0]

    @staticmethod
    def decode(row):
        if row is None:
            return None
        item = dict(row)
        item.pop("workspace", None)
        item["sources"] = json.loads(item["sources"])
        for key in ('trace', 'evidence', 'faithfulness', 'dependencies', 'chart_blocks', 'import_summary'):
            if key in item:
                item[key] = json.loads(item[key])
        return item

    def get(self, job_id, workspace):
        with self.connect() as conn:
            return self.decode(conn.execute("SELECT * FROM jobs WHERE id=? AND workspace=?", (job_id, workspace)).fetchone())

    def history(self, workspace):
        with self.connect() as conn:
            rows = conn.execute("SELECT id,title,mode,status,stage,progress,sources,error,created_at,updated_at,template,batch_id,attempt,retry_of FROM jobs WHERE workspace=? ORDER BY created_at DESC LIMIT 100", (workspace,)).fetchall()
            return [self.decode(r) for r in rows]

    def update(self, job_id, **fields):
        allowed = {"status", "stage", "progress", "markdown", "error", "trace", "evidence", "faithfulness", "attempt"}
        if not fields or not fields.keys() <= allowed:
            raise ValueError("Invalid update")
        fields["updated_at"] = now()
        with self.connect() as conn:
            current = conn.execute('SELECT workspace,title,chart_blocks FROM jobs WHERE id=?', (job_id,)).fetchone()
            cursor = conn.execute(f"UPDATE jobs SET {','.join(k + '=?' for k in fields)} WHERE id=? AND status NOT IN ('completed','failed','cancelled')", (*fields.values(), job_id))
            if cursor.rowcount == 1 and fields.get('status') == 'completed' and 'markdown' in fields and current:
                self._insert_report_version(
                    conn, job_id, current['workspace'], '初始版本', current['title'], fields['markdown'],
                    json.loads(current['chart_blocks']), fields['updated_at'],
                )

    def save_report_template(self, template_id, workspace, payload):
        timestamp = now()
        with self.connect() as conn:
            conn.execute('INSERT INTO report_templates VALUES (?,?,?,?,?)',
                         (template_id, workspace, json.dumps(payload, ensure_ascii=False), timestamp, timestamp))

    def report_template(self, template_id, workspace):
        with self.connect() as conn:
            row = conn.execute('SELECT payload FROM report_templates WHERE id=? AND workspace=?',
                               (template_id, workspace)).fetchone()
        return json.loads(row['payload']) if row else None

    def report_templates(self, workspace):
        with self.connect() as conn:
            rows = conn.execute('SELECT payload FROM report_templates WHERE workspace=? ORDER BY updated_at DESC',
                                (workspace,)).fetchall()
        return [json.loads(row['payload']) for row in rows]

    def update_report_template(self, template_id, workspace, payload):
        with self.connect() as conn:
            cursor = conn.execute('UPDATE report_templates SET payload=?,updated_at=? WHERE id=? AND workspace=?',
                                  (json.dumps(payload, ensure_ascii=False), now(), template_id, workspace))
        return cursor.rowcount == 1

    def create_template_report(self, report_id, workspace, title, markdown, template_id):
        timestamp = now()
        with self.connect() as conn:
            conn.execute('''INSERT INTO jobs(
                id,workspace,title,mode,status,stage,progress,sources,markdown,error,
                created_at,updated_at,template,batch_id,trace,evidence,faithfulness,dependencies,attempt,retry_of
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (
                report_id, workspace, title, 'rules', 'completed', '报告已保存', 100, '[]', markdown, '',
                timestamp, timestamp, f'report-template:{template_id}', None, '[]', '[]', 'null', '[]', 0, None,
            ))
            self._insert_report_version(conn, report_id, workspace, '初始版本', title, markdown, [], timestamp)

    def create_imported_report(self, report_id, workspace, title, markdown, source, summary, resources):
        timestamp = now()
        with self.connect() as conn:
            conn.execute('''INSERT INTO jobs(
                id,workspace,title,mode,status,stage,progress,sources,markdown,error,
                created_at,updated_at,template,batch_id,trace,evidence,faithfulness,dependencies,
                attempt,retry_of,chart_blocks,import_summary
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (
                report_id, workspace, title, 'rules', 'completed', 'Word 报告已导入', 100,
                json.dumps([source], ensure_ascii=False), markdown, '', timestamp, timestamp,
                'docx-import', None, '[]', '[]', 'null', '[]', 0, None, '[]',
                json.dumps(summary, ensure_ascii=False),
            ))
            conn.executemany('''INSERT INTO report_resources(
                id,report_id,workspace,filename,media_type,content
            ) VALUES(?,?,?,?,?,?)''', [
                (resource['id'], report_id, workspace, resource['filename'],
                 resource['media_type'], resource['content'])
                for resource in resources
            ])
            self._insert_report_version(conn, report_id, workspace, '初始版本', title, markdown, [], timestamp)

    @staticmethod
    def _insert_report_version(conn, report_id, workspace, name, title, markdown, chart_blocks, timestamp):
        snapshot = json.dumps({
            'title': title,
            'markdown': markdown,
            'chart_blocks': chart_blocks,
        }, ensure_ascii=False)
        conn.execute('''INSERT INTO report_versions(id,report_id,workspace,name,saved_at,snapshot)
            VALUES(?,?,?,?,?,?)''', (uuid4().hex, report_id, workspace, name, timestamp, snapshot))

    def report_resources(self, report_id, workspace):
        with self.connect() as conn:
            rows = conn.execute('''SELECT id,filename,media_type,content FROM report_resources
                WHERE report_id=? AND workspace=? ORDER BY rowid''', (report_id, workspace)).fetchall()
        return [dict(row) for row in rows]

    def report_resource(self, report_id, resource_id, workspace):
        with self.connect() as conn:
            row = conn.execute('''SELECT id,filename,media_type,content FROM report_resources
                WHERE report_id=? AND id=? AND workspace=?''', (report_id, resource_id, workspace)).fetchone()
        return dict(row) if row else None

    def save_report_resource(self, report_id, workspace, resource):
        with self.connect() as conn:
            conn.execute('''INSERT INTO report_resources(
                id,report_id,workspace,filename,media_type,content
            ) VALUES(?,?,?,?,?,?)''', (
                resource['id'], report_id, workspace, resource['filename'],
                resource['media_type'], resource['content'],
            ))

    def update_completed_report(self, report_id, workspace, title, markdown, chart_blocks, version_name=None):
        timestamp = now()
        with self.connect() as conn:
            cursor = conn.execute('''UPDATE jobs SET title=?,markdown=?,chart_blocks=?,updated_at=?
                WHERE id=? AND workspace=? AND status='completed' ''',
                                  (title, markdown, json.dumps(chart_blocks, ensure_ascii=False), timestamp, report_id, workspace))
            if cursor.rowcount == 1:
                version_count = conn.execute(
                    'SELECT COUNT(*) FROM report_versions WHERE report_id=? AND workspace=?',
                    (report_id, workspace),
                ).fetchone()[0]
                name = (version_name or '').strip() or f'版本 {version_count + 1}'
                self._insert_report_version(conn, report_id, workspace, name, title, markdown, chart_blocks, timestamp)
        return cursor.rowcount == 1

    def report_versions(self, report_id, workspace):
        with self.connect() as conn:
            rows = conn.execute('''SELECT id,name,saved_at FROM report_versions
                WHERE report_id=? AND workspace=? ORDER BY saved_at,id''', (report_id, workspace)).fetchall()
        return [dict(row) for row in rows]

    def ensure_report_version(self, report_id, workspace, title, markdown, chart_blocks):
        with self.connect() as conn:
            exists = conn.execute('SELECT 1 FROM report_versions WHERE report_id=? AND workspace=? LIMIT 1',
                                  (report_id, workspace)).fetchone()
            if exists is None:
                self._insert_report_version(conn, report_id, workspace, '初始版本', title, markdown,
                                            chart_blocks, now())

    def report_version(self, report_id, workspace, version_id):
        with self.connect() as conn:
            row = conn.execute('''SELECT id,name,saved_at,snapshot FROM report_versions
                WHERE report_id=? AND workspace=? AND id=?''',
                               (report_id, workspace, version_id)).fetchone()
        if row is None:
            return None
        return {"id": row["id"], "name": row["name"], "saved_at": row["saved_at"],
                **json.loads(row["snapshot"])}

    def save_budget_variance(self, report_id, workspace, payload):
        timestamp = now()
        with self.connect() as conn:
            conn.execute('INSERT INTO budget_variance(id,workspace,payload,created_at,updated_at) VALUES(?,?,?,?,?)',
                         (report_id, workspace, json.dumps(payload, ensure_ascii=False), timestamp, timestamp))

    def budget_variance(self, report_id, workspace):
        with self.connect() as conn:
            row = conn.execute('SELECT payload,notes FROM budget_variance WHERE id=? AND workspace=?',
                               (report_id, workspace)).fetchone()
        if row is None:
            return None
        return {**json.loads(row['payload']), 'notes': row['notes']}

    def update_budget_variance_notes(self, report_id, workspace, notes):
        with self.connect() as conn:
            cursor = conn.execute('UPDATE budget_variance SET notes=?,updated_at=? WHERE id=? AND workspace=?',
                                  (notes, now(), report_id, workspace))
        return cursor.rowcount == 1

    def save_variance_brief(self, report_id, workspace, payload):
        timestamp = now()
        with self.connect() as conn:
            conn.execute('INSERT INTO variance_briefs(id,workspace,payload,created_at,updated_at) VALUES(?,?,?,?,?)',
                         (report_id, workspace, json.dumps(payload, ensure_ascii=False), timestamp, timestamp))

    def variance_brief(self, report_id, workspace):
        with self.connect() as conn:
            row = conn.execute('SELECT payload FROM variance_briefs WHERE id=? AND workspace=?',
                               (report_id, workspace)).fetchone()
        return json.loads(row['payload']) if row else None

    def update_variance_brief(self, report_id, workspace, payload):
        with self.connect() as conn:
            cursor = conn.execute('UPDATE variance_briefs SET payload=?,updated_at=? WHERE id=? AND workspace=?',
                                  (json.dumps(payload, ensure_ascii=False), now(), report_id, workspace))
        return cursor.rowcount == 1

    def save_weekly_brief(self, report_id, workspace, title, payload):
        timestamp = now()
        with self.connect() as conn:
            conn.execute('INSERT INTO weekly_briefs(id,workspace,title,payload,created_at) VALUES(?,?,?,?,?)',
                         (report_id, workspace, title, json.dumps(payload, ensure_ascii=False, default=str), timestamp))

    def weekly_brief(self, report_id, workspace):
        with self.connect() as conn:
            row = conn.execute('SELECT id,title,payload,created_at FROM weekly_briefs WHERE id=? AND workspace=?',
                               (report_id, workspace)).fetchone()
        if row is None:
            return None
        return {**dict(row), **json.loads(row['payload'])}

    def weekly_briefs(self, workspace):
        with self.connect() as conn:
            rows = conn.execute('SELECT id,title,created_at FROM weekly_briefs WHERE workspace=? ORDER BY created_at DESC LIMIT 100',
                                (workspace,)).fetchall()
        return [dict(row) for row in rows]
