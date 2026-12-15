from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from report_workbench_agent.reusable_blocks import (
    matches_reusable_block,
    normalize_reusable_block,
)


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
            if 'section_checklists' not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN section_checklists TEXT NOT NULL DEFAULT '[]'")
            if 'brand_kit' not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN brand_kit TEXT NOT NULL DEFAULT 'null'")
            conn.execute('''CREATE TABLE IF NOT EXISTS report_resources (
                id TEXT NOT NULL, report_id TEXT NOT NULL, workspace TEXT NOT NULL,
                filename TEXT NOT NULL, media_type TEXT NOT NULL, content BLOB NOT NULL,
                PRIMARY KEY (id, report_id, workspace))''')
            conn.execute('CREATE INDEX IF NOT EXISTS report_resources_report ON report_resources(report_id, workspace)')
            conn.execute('''CREATE TABLE IF NOT EXISTS report_source_contents (
                report_id TEXT NOT NULL, workspace TEXT NOT NULL, source_index INTEGER NOT NULL,
                name TEXT NOT NULL, kind TEXT NOT NULL, content BLOB NOT NULL,
                PRIMARY KEY (report_id, workspace, source_index))''')
            conn.execute('''CREATE TABLE IF NOT EXISTS report_print_layouts (
                report_id TEXT NOT NULL, workspace TEXT NOT NULL, settings TEXT NOT NULL,
                updated_at TEXT NOT NULL, PRIMARY KEY (report_id, workspace))''')
            conn.execute('''CREATE TABLE IF NOT EXISTS print_layout_styles (
                id TEXT PRIMARY KEY, workspace TEXT NOT NULL, name TEXT NOT NULL,
                settings TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                UNIQUE(workspace, name))''')
            conn.execute('CREATE INDEX IF NOT EXISTS print_layout_styles_workspace ON print_layout_styles(workspace, updated_at)')
            conn.execute('''CREATE TABLE IF NOT EXISTS report_versions (
                id TEXT PRIMARY KEY, report_id TEXT NOT NULL, workspace TEXT NOT NULL,
                name TEXT NOT NULL, saved_at TEXT NOT NULL, title TEXT NOT NULL,
                markdown TEXT NOT NULL, chart_blocks TEXT NOT NULL DEFAULT '[]')''')
            version_columns = {row['name'] for row in conn.execute('PRAGMA table_info(report_versions)')}
            if 'section_checklists' not in version_columns:
                conn.execute("ALTER TABLE report_versions ADD COLUMN section_checklists TEXT NOT NULL DEFAULT '[]'")
            conn.execute('CREATE INDEX IF NOT EXISTS report_versions_report ON report_versions(report_id, workspace, saved_at)')
            conn.execute('''CREATE TABLE IF NOT EXISTS executive_summary_versions (
                id TEXT PRIMARY KEY, report_id TEXT NOT NULL, workspace TEXT NOT NULL,
                title TEXT NOT NULL, markdown TEXT NOT NULL, selected_sections TEXT NOT NULL,
                saved_at TEXT NOT NULL)''')
            conn.execute('''CREATE INDEX IF NOT EXISTS executive_summary_versions_report
                ON executive_summary_versions(report_id, workspace, saved_at)''')
            conn.execute('''CREATE TABLE IF NOT EXISTS section_rewrites (
                id TEXT NOT NULL, report_id TEXT NOT NULL, workspace TEXT NOT NULL,
                payload TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
                PRIMARY KEY (id, report_id, workspace))''')
            conn.execute('''CREATE INDEX IF NOT EXISTS section_rewrites_report
                ON section_rewrites(report_id, workspace, status, created_at)''')
            conn.execute('''CREATE TABLE IF NOT EXISTS report_version_resources (
                version_id TEXT NOT NULL, id TEXT NOT NULL, filename TEXT NOT NULL,
                media_type TEXT NOT NULL, content BLOB NOT NULL,
                PRIMARY KEY (version_id, id))''')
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
            conn.execute('''CREATE TABLE IF NOT EXISTS brand_kits (
                id TEXT PRIMARY KEY, workspace TEXT NOT NULL, payload TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')
            conn.execute('CREATE INDEX IF NOT EXISTS brand_kits_workspace ON brand_kits(workspace, updated_at)')
            conn.execute('''CREATE TABLE IF NOT EXISTS reusable_blocks (
                id TEXT PRIMARY KEY, workspace TEXT NOT NULL, name TEXT NOT NULL,
                category TEXT NOT NULL, body TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')
            conn.execute('CREATE INDEX IF NOT EXISTS reusable_blocks_workspace ON reusable_blocks(workspace, updated_at)')
            conn.execute("UPDATE jobs SET status='cancelled', stage='服务重启，任务已中止', updated_at=? WHERE status IN ('queued','running')", (now(),))
            for report in conn.execute("SELECT * FROM jobs WHERE status='completed' AND NOT EXISTS (SELECT 1 FROM report_versions WHERE report_id=jobs.id AND workspace=jobs.workspace)").fetchall():
                self._snapshot_report(conn, report, '初始版本', report['updated_at'])

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def create(self, job_id, workspace, title, mode, sources, template='study', batch_id=None, retry_of=None,
               brand_kit=None, original_sources=None):
        timestamp = now()
        with self.connect() as conn:
            conn.execute("INSERT INTO jobs(id,workspace,title,mode,status,stage,sources,created_at,updated_at,template,batch_id,retry_of,brand_kit) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (job_id, workspace, title, mode, "queued", "等待队列", json.dumps(sources, ensure_ascii=False), timestamp, timestamp, template, batch_id, retry_of, json.dumps(brand_kit, ensure_ascii=False)))
            self._insert_report_source_contents(conn, job_id, workspace, original_sources)

    @staticmethod
    def _insert_report_source_contents(conn, report_id, workspace, sources):
        if not sources:
            return
        from .engine import source_bytes

        conn.executemany('''INSERT INTO report_source_contents(
            report_id,workspace,source_index,name,kind,content
        ) VALUES(?,?,?,?,?,?)''', [
            (report_id, workspace, index, source.name, source.kind, source_bytes(source))
            for index, source in enumerate(sources, start=1)
        ])

    def create_batch(self, batch_id, workspace, title, jobs, brand_kit=None):
        timestamp = now()
        with self.connect() as conn:
            conn.execute('INSERT INTO batches VALUES (?,?,?,?)', (batch_id, workspace, title, timestamp))
            for job_id, request in jobs:
                from .engine import metadata
                conn.execute("INSERT INTO jobs(id,workspace,title,mode,status,stage,sources,created_at,updated_at,template,batch_id,dependencies,brand_kit) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (job_id, workspace, request.title, request.mode, 'queued', '等待队列', json.dumps([metadata(s) for s in request.sources], ensure_ascii=False), timestamp, timestamp, request.template, batch_id, json.dumps([]), json.dumps(brand_kit, ensure_ascii=False)))
                self._insert_report_source_contents(conn, job_id, workspace, request.sources)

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
        for key in ('trace', 'evidence', 'faithfulness', 'dependencies', 'chart_blocks', 'import_summary', 'section_checklists', 'brand_kit'):
            if key in item:
                item[key] = json.loads(item[key])
        return item

    def get(self, job_id, workspace):
        with self.connect() as conn:
            return self.decode(conn.execute("SELECT * FROM jobs WHERE id=? AND workspace=?", (job_id, workspace)).fetchone())

    def history(self, workspace):
        with self.connect() as conn:
            rows = conn.execute("SELECT id,title,mode,status,stage,progress,sources,error,created_at,updated_at,template,batch_id,attempt,retry_of,section_checklists,brand_kit FROM jobs WHERE workspace=? ORDER BY created_at DESC LIMIT 100", (workspace,)).fetchall()
            return [self.decode(r) for r in rows]

    def save_brand_kit(self, kit_id, workspace, payload):
        timestamp = now()
        with self.connect() as conn:
            conn.execute('INSERT INTO brand_kits VALUES (?,?,?,?,?)', (
                kit_id, workspace, json.dumps(payload, ensure_ascii=False), timestamp, timestamp,
            ))

    def brand_kit(self, kit_id, workspace):
        with self.connect() as conn:
            row = conn.execute('SELECT payload FROM brand_kits WHERE id=? AND workspace=?',
                               (kit_id, workspace)).fetchone()
        return json.loads(row['payload']) if row else None

    def brand_kits(self, workspace):
        with self.connect() as conn:
            rows = conn.execute('SELECT payload FROM brand_kits WHERE workspace=? ORDER BY updated_at DESC, created_at DESC',
                                (workspace,)).fetchall()
        return [json.loads(row['payload']) for row in rows]

    def update_brand_kit(self, kit_id, workspace, payload):
        with self.connect() as conn:
            cursor = conn.execute('UPDATE brand_kits SET payload=?,updated_at=? WHERE id=? AND workspace=?',
                                  (json.dumps(payload, ensure_ascii=False), now(), kit_id, workspace))
        return cursor.rowcount == 1

    def delete_brand_kit(self, kit_id, workspace):
        with self.connect() as conn:
            cursor = conn.execute('DELETE FROM brand_kits WHERE id=? AND workspace=?', (kit_id, workspace))
        return cursor.rowcount == 1

    def update_job_brand_kit(self, job_id, workspace, payload):
        with self.connect() as conn:
            cursor = conn.execute('UPDATE jobs SET brand_kit=?,updated_at=? WHERE id=? AND workspace=?',
                                  (json.dumps(payload, ensure_ascii=False), now(), job_id, workspace))
        return cursor.rowcount == 1

    def update(self, job_id, **fields):
        allowed = {"status", "stage", "progress", "markdown", "error", "trace", "evidence", "faithfulness", "attempt"}
        if not fields or not fields.keys() <= allowed:
            raise ValueError("Invalid update")
        fields["updated_at"] = now()
        with self.connect() as conn:
            cursor = conn.execute(f"UPDATE jobs SET {','.join(k + '=?' for k in fields)} WHERE id=? AND status NOT IN ('completed','failed','cancelled')", (*fields.values(), job_id))
            if cursor.rowcount == 1 and fields.get('status') == 'completed':
                report = conn.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
                self._snapshot_report(conn, report, '初始版本', fields['updated_at'])

    @staticmethod
    def _snapshot_report(conn, report, name, saved_at=None):
        if report is None:
            return None
        count = conn.execute('SELECT COUNT(*) FROM report_versions WHERE report_id=? AND workspace=?',
                             (report['id'], report['workspace'])).fetchone()[0]
        version_name = (name or '').strip() or ('初始版本' if count == 0 else f'版本 {count + 1}')
        saved_at = saved_at or now()
        version_id = str(uuid4())
        conn.execute('''INSERT INTO report_versions(
            id,report_id,workspace,name,saved_at,title,markdown,chart_blocks,section_checklists
        ) VALUES(?,?,?,?,?,?,?,?,?)''', (
            version_id, report['id'], report['workspace'], version_name, saved_at,
            report['title'], report['markdown'], report['chart_blocks'], report['section_checklists'],
        ))
        resource_ids = set(re.findall(r'/resources/([^/?#)]+)', report['markdown']))
        if resource_ids:
            resources = conn.execute('''SELECT id,filename,media_type,content FROM report_resources
                WHERE report_id=? AND workspace=?''', (report['id'], report['workspace'])).fetchall()
            conn.executemany('''INSERT INTO report_version_resources(
                version_id,id,filename,media_type,content
            ) VALUES(?,?,?,?,?)''', [
                (version_id, resource['id'], resource['filename'], resource['media_type'], resource['content'])
                for resource in resources if resource['id'] in resource_ids
            ])
        return version_id

    def report_versions(self, report_id, workspace):
        with self.connect() as conn:
            return [dict(row) for row in conn.execute('''SELECT id,name,saved_at,title
                FROM report_versions WHERE report_id=? AND workspace=? ORDER BY saved_at,rowid''',
                                                      (report_id, workspace))]

    def report_version(self, report_id, workspace, version_id):
        with self.connect() as conn:
            row = conn.execute('''SELECT id,name,saved_at,title,markdown,chart_blocks,section_checklists
                FROM report_versions WHERE id=? AND report_id=? AND workspace=?''',
                               (version_id, report_id, workspace)).fetchone()
            if row is None:
                return None
            resources = [dict(resource) for resource in conn.execute('''SELECT id,filename,media_type,content
                FROM report_version_resources WHERE version_id=? ORDER BY rowid''', (version_id,))]
        version = dict(row)
        version['chart_blocks'] = json.loads(version['chart_blocks'])
        version['section_checklists'] = json.loads(version['section_checklists'])
        version['resources'] = resources
        return version

    def save_executive_summary(self, version_id, report_id, workspace, title, markdown, selected_sections):
        saved_at = now()
        with self.connect() as conn:
            conn.execute('''INSERT INTO executive_summary_versions(
                id,report_id,workspace,title,markdown,selected_sections,saved_at
            ) VALUES(?,?,?,?,?,?,?)''', (
                version_id, report_id, workspace, title, markdown,
                json.dumps(selected_sections, ensure_ascii=False), saved_at,
            ))
        return self.executive_summary_version(report_id, workspace, version_id)

    def executive_summary_versions(self, report_id, workspace):
        with self.connect() as conn:
            rows = conn.execute('''SELECT id,title,selected_sections,saved_at
                FROM executive_summary_versions WHERE report_id=? AND workspace=?
                ORDER BY saved_at DESC,rowid DESC''', (report_id, workspace)).fetchall()
        versions = [dict(row) for row in rows]
        for version in versions:
            version['selected_sections'] = json.loads(version['selected_sections'])
        return versions

    def executive_summary_version(self, report_id, workspace, version_id):
        with self.connect() as conn:
            row = conn.execute('''SELECT id,title,markdown,selected_sections,saved_at
                FROM executive_summary_versions
                WHERE id=? AND report_id=? AND workspace=?''',
                (version_id, report_id, workspace)).fetchone()
        if row is None:
            return None
        version = dict(row)
        version['selected_sections'] = json.loads(version['selected_sections'])
        return version

    def latest_executive_summary(self, report_id, workspace):
        with self.connect() as conn:
            row = conn.execute('''SELECT id,title,markdown,selected_sections,saved_at
                FROM executive_summary_versions WHERE report_id=? AND workspace=?
                ORDER BY saved_at DESC,rowid DESC LIMIT 1''', (report_id, workspace)).fetchone()
        if row is None:
            return None
        version = dict(row)
        version['selected_sections'] = json.loads(version['selected_sections'])
        return version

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

    def list_reusable_blocks(self, workspace, query=''):
        with self.connect() as conn:
            rows = conn.execute('''SELECT id,name,category,body,created_at,updated_at
                FROM reusable_blocks WHERE workspace=? ORDER BY updated_at DESC,rowid DESC''',
                                (workspace,)).fetchall()
        blocks = [dict(row) for row in rows]
        return [block for block in blocks if matches_reusable_block(block, query)]

    def create_reusable_block(self, workspace, name, category, body):
        name, category, body = normalize_reusable_block(name, category, body)
        block_id = str(uuid4())
        timestamp = now()
        with self.connect() as conn:
            conn.execute('''INSERT INTO reusable_blocks(
                id,workspace,name,category,body,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?)''', (block_id, workspace, name, category, body, timestamp, timestamp))
        return {'id': block_id, 'name': name, 'category': category, 'body': body,
                'created_at': timestamp, 'updated_at': timestamp}

    def update_reusable_block(self, workspace, block_id, name, category, body):
        name, category, body = normalize_reusable_block(name, category, body)
        timestamp = now()
        with self.connect() as conn:
            cursor = conn.execute('''UPDATE reusable_blocks SET name=?,category=?,body=?,updated_at=?
                WHERE id=? AND workspace=?''', (name, category, body, timestamp, block_id, workspace))
            if cursor.rowcount != 1:
                raise ValueError('找不到该常用片段')
            row = conn.execute('''SELECT id,name,category,body,created_at,updated_at
                FROM reusable_blocks WHERE id=? AND workspace=?''', (block_id, workspace)).fetchone()
        return dict(row)

    def delete_reusable_block(self, workspace, block_id):
        with self.connect() as conn:
            cursor = conn.execute('DELETE FROM reusable_blocks WHERE id=? AND workspace=?',
                                  (block_id, workspace))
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
            report = conn.execute('SELECT * FROM jobs WHERE id=? AND workspace=?', (report_id, workspace)).fetchone()
            self._snapshot_report(conn, report, '初始版本', timestamp)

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
            report = conn.execute('SELECT * FROM jobs WHERE id=? AND workspace=?', (report_id, workspace)).fetchone()
            self._snapshot_report(conn, report, '初始版本', timestamp)

    def report_resources(self, report_id, workspace):
        with self.connect() as conn:
            rows = conn.execute('''SELECT id,filename,media_type,content FROM report_resources
                WHERE report_id=? AND workspace=? ORDER BY rowid''', (report_id, workspace)).fetchall()
        return [dict(row) for row in rows]

    def report_source_content(self, report_id, workspace, source_index):
        with self.connect() as conn:
            row = conn.execute('''SELECT source_index,name,kind,content FROM report_source_contents
                WHERE report_id=? AND workspace=? AND source_index=?''',
                (report_id, workspace, source_index)).fetchone()
        return dict(row) if row else None

    def report_print_layout(self, report_id, workspace):
        with self.connect() as conn:
            row = conn.execute('''SELECT settings FROM report_print_layouts
                WHERE report_id=? AND workspace=?''', (report_id, workspace)).fetchone()
        return json.loads(row['settings']) if row else None

    def save_report_print_layout(self, report_id, workspace, settings):
        with self.connect() as conn:
            conn.execute('''INSERT INTO report_print_layouts(report_id,workspace,settings,updated_at)
                VALUES(?,?,?,?) ON CONFLICT(report_id,workspace) DO UPDATE SET
                settings=excluded.settings,updated_at=excluded.updated_at''',
                (report_id, workspace, json.dumps(settings, ensure_ascii=False), now()))

    def print_layout_styles(self, workspace):
        with self.connect() as conn:
            rows = conn.execute('''SELECT id,name,settings,created_at,updated_at
                FROM print_layout_styles WHERE workspace=? ORDER BY updated_at DESC,name COLLATE NOCASE''',
                                (workspace,)).fetchall()
        styles = [dict(row) for row in rows]
        for style in styles:
            style['settings'] = json.loads(style['settings'])
        return styles

    def print_layout_style(self, style_id, workspace):
        with self.connect() as conn:
            row = conn.execute('''SELECT id,name,settings,created_at,updated_at
                FROM print_layout_styles WHERE id=? AND workspace=?''',
                               (style_id, workspace)).fetchone()
        if row is None:
            return None
        style = dict(row)
        style['settings'] = json.loads(style['settings'])
        return style

    def save_print_layout_style(self, workspace, name, settings):
        timestamp = now()
        style_id = str(uuid4())
        with self.connect() as conn:
            conn.execute('''INSERT INTO print_layout_styles(
                id,workspace,name,settings,created_at,updated_at
            ) VALUES(?,?,?,?,?,?) ON CONFLICT(workspace,name) DO UPDATE SET
                settings=excluded.settings,updated_at=excluded.updated_at''', (
                style_id, workspace, name, json.dumps(settings, ensure_ascii=False), timestamp, timestamp,
            ))
            row = conn.execute('''SELECT id,name,settings,created_at,updated_at
                FROM print_layout_styles WHERE workspace=? AND name=?''', (workspace, name)).fetchone()
        style = dict(row)
        style['settings'] = json.loads(style['settings'])
        return style

    def delete_print_layout_style(self, style_id, workspace):
        with self.connect() as conn:
            cursor = conn.execute('DELETE FROM print_layout_styles WHERE id=? AND workspace=?',
                                  (style_id, workspace))
        return cursor.rowcount == 1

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

    def update_completed_report(self, report_id, workspace, title, markdown, chart_blocks,
                                version_name=None, section_checklists=None, expected_markdown=None,
                                expected_updated_at=None):
        timestamp = now()
        with self.connect() as conn:
            updates = ['title=?', 'markdown=?', 'chart_blocks=?', 'updated_at=?']
            values = [title, markdown, json.dumps(chart_blocks, ensure_ascii=False), timestamp]
            if section_checklists is not None:
                updates.append('section_checklists=?')
                values.append(json.dumps(section_checklists, ensure_ascii=False))
            values.extend((report_id, workspace))
            expected = ""
            if expected_markdown is not None:
                expected = ' AND markdown=?'
                values.append(expected_markdown)
            if expected_updated_at is not None:
                expected += ' AND updated_at=?'
                values.append(expected_updated_at)
            cursor = conn.execute(f'''UPDATE jobs SET {','.join(updates)}
                WHERE id=? AND workspace=? AND status='completed'{expected}''', values)
            if cursor.rowcount == 1:
                report = conn.execute('SELECT * FROM jobs WHERE id=? AND workspace=?', (report_id, workspace)).fetchone()
                self._snapshot_report(conn, report, version_name, timestamp)
        return cursor.rowcount == 1

    @staticmethod
    def _section_rewrite_spans(markdown):
        """Return raw Markdown body spans in the same order as extract_sections."""
        from markdown_it import MarkdownIt
        from report_workbench_agent.executive_summary import extract_sections

        normalized = (markdown or "").replace("\r\n", "\n").replace("\r", "\n")
        lines = normalized.split("\n")
        front_matter = None
        first_nonempty = next((index for index, line in enumerate(lines) if line.strip()), None)
        if first_nonempty is not None and lines[first_nonempty].strip() in {"---", "+++"}:
            marker = lines[first_nonempty].strip()
            closing = {marker, "..."} if marker == "---" else {marker}
            for index in range(first_nonempty + 1, len(lines)):
                if lines[index].strip() in closing:
                    front_matter = (first_nonempty, index + 1)
                    break
        if front_matter is not None:
            start, end = front_matter
            lines[start:end] = [""] * (end - start)

        parsed = MarkdownIt("commonmark", {"html": False}).parse("\n".join(lines))
        headings = []
        for index, token in enumerate(parsed[:-1]):
            if token.type == "heading_open" and token.map:
                headings.append((token.map[0], token.map[1]))

        raw_lines = (markdown or "").splitlines(keepends=True)
        if markdown and not raw_lines:
            raw_lines = [markdown]
        offsets = [0]
        for line in raw_lines:
            offsets.append(offsets[-1] + len(line))

        spans = []
        first_heading = headings[0][0] if headings else len(lines)
        preamble = "\n".join(lines[:first_heading]).strip()
        if preamble:
            start_line = front_matter[1] if front_matter else 0
            spans.append((offsets[min(start_line, len(raw_lines))], offsets[min(first_heading, len(raw_lines))]))

        for index, (_, heading_end) in enumerate(headings):
            end_line = headings[index + 1][0] if index + 1 < len(headings) else len(lines)
            spans.append((offsets[min(heading_end, len(raw_lines))], offsets[min(end_line, len(raw_lines))]))

        sections = extract_sections(markdown or "")
        if len(spans) != len(sections):
            return []
        return [(section, span) for section, span in zip(sections, spans)]

    def save_section_rewrite(self, rewrite_id, report_id, workspace, proposal):
        created_at = proposal["created_at"]
        payload = {key: value for key, value in proposal.items() if key not in {"status", "created_at"}}
        with self.connect() as conn:
            conn.execute('''INSERT INTO section_rewrites(
                id,report_id,workspace,payload,status,created_at
            ) VALUES(?,?,?,?,?,?)''', (
                rewrite_id, report_id, workspace, json.dumps(payload, ensure_ascii=False),
                proposal["status"], created_at,
            ))

    @staticmethod
    def _decode_section_rewrite(row):
        if row is None:
            return None
        proposal = json.loads(row["payload"])
        proposal.update(status=row["status"], created_at=row["created_at"])
        return proposal

    def section_rewrite(self, report_id, workspace, rewrite_id):
        with self.connect() as conn:
            row = conn.execute('''SELECT payload,status,created_at FROM section_rewrites
                WHERE id=? AND report_id=? AND workspace=?''',
                               (rewrite_id, report_id, workspace)).fetchone()
        return self._decode_section_rewrite(row)

    def current_section_rewrite(self, report_id, workspace):
        with self.connect() as conn:
            row = conn.execute('''SELECT payload,status,created_at FROM section_rewrites
                WHERE report_id=? AND workspace=? AND status='draft'
                ORDER BY created_at DESC,rowid DESC LIMIT 1''', (report_id, workspace)).fetchone()
        return self._decode_section_rewrite(row)

    def discard_section_rewrite(self, report_id, workspace, rewrite_id):
        with self.connect() as conn:
            cursor = conn.execute('''UPDATE section_rewrites SET status='discarded'
                WHERE id=? AND report_id=? AND workspace=? AND status='draft' ''',
                                  (rewrite_id, report_id, workspace))
            if cursor.rowcount == 1:
                return "discarded"
            row = conn.execute('''SELECT status FROM section_rewrites
                WHERE id=? AND report_id=? AND workspace=?''',
                               (rewrite_id, report_id, workspace)).fetchone()
        return "not_found" if row is None else "not_draft"

    def apply_section_rewrite(self, report_id, workspace, rewrite_id):
        from report_workbench_agent.executive_summary import extract_sections

        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            report = conn.execute('SELECT * FROM jobs WHERE id=? AND workspace=?',
                                  (report_id, workspace)).fetchone()
            if report is None:
                return "not_found", None
            if report["status"] != "completed":
                return "report_not_completed", None
            proposal_row = conn.execute('''SELECT payload,status,created_at FROM section_rewrites
                WHERE id=? AND report_id=? AND workspace=?''',
                                        (rewrite_id, report_id, workspace)).fetchone()
            if proposal_row is None:
                return "not_found", None
            if proposal_row["status"] != "draft":
                return "not_draft", None

            proposal = self._decode_section_rewrite(proposal_row)
            spans = self._section_rewrite_spans(report["markdown"])
            matches = [
                (section, span)
                for section, span in spans
                if section["title"] == proposal["section_title"]
                and section["content"] == proposal["original_markdown"]
            ]
            if len(matches) != 1:
                return "section_conflict", None

            _, (start, end) = matches[0]
            original_body = report["markdown"][start:end]
            leading_length = len(original_body) - len(original_body.lstrip())
            trailing_length = len(original_body) - len(original_body.rstrip())
            if leading_length + trailing_length >= len(original_body):
                leading, trailing = original_body, ""
            else:
                leading = original_body[:leading_length]
                trailing = original_body[len(original_body) - trailing_length:] if trailing_length else ""
            replacement = (
                report["markdown"][:start] + leading + proposal["proposed_markdown"].strip()
                + trailing + report["markdown"][end:]
            )
            timestamp = now()
            cursor = conn.execute('''UPDATE jobs SET markdown=?,updated_at=?
                WHERE id=? AND workspace=? AND status='completed' AND markdown=? AND updated_at=?''', (
                replacement, timestamp, report_id, workspace, report["markdown"], report["updated_at"],
            ))
            if cursor.rowcount != 1:
                return "section_conflict", None
            updated_report = conn.execute('SELECT * FROM jobs WHERE id=? AND workspace=?',
                                          (report_id, workspace)).fetchone()
            self._snapshot_report(conn, updated_report, "章节改写", timestamp)
            conn.execute('''UPDATE section_rewrites SET status='applied'
                WHERE id=? AND report_id=? AND workspace=? AND status='draft' ''',
                         (rewrite_id, report_id, workspace))
            return "applied", self.decode(updated_report)

    def restore_completed_report_version(self, report_id, workspace, version_id):
        timestamp = now()
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            report = conn.execute('SELECT * FROM jobs WHERE id=? AND workspace=?',
                                  (report_id, workspace)).fetchone()
            if report is None or report['status'] != 'completed':
                return False
            version = conn.execute('''SELECT id,name,title,markdown,chart_blocks,section_checklists
                FROM report_versions WHERE id=? AND report_id=? AND workspace=?''',
                                   (version_id, report_id, workspace)).fetchone()
            if version is None:
                return None
            resources = conn.execute('''SELECT id,filename,media_type,content
                FROM report_version_resources WHERE version_id=? ORDER BY rowid''',
                                     (version_id,)).fetchall()

            self._snapshot_report(conn, report, '恢复前快照', timestamp)
            cursor = conn.execute('''UPDATE jobs SET title=?,markdown=?,chart_blocks=?,section_checklists=?,updated_at=?
                WHERE id=? AND workspace=? AND status='completed' ''', (
                version['title'], version['markdown'], version['chart_blocks'],
                version['section_checklists'], timestamp, report_id, workspace,
            ))
            if cursor.rowcount != 1:
                return False

            conn.execute('DELETE FROM report_resources WHERE report_id=? AND workspace=?',
                         (report_id, workspace))
            conn.executemany('''INSERT INTO report_resources(
                id,report_id,workspace,filename,media_type,content
            ) VALUES(?,?,?,?,?,?)''', [
                (resource['id'], report_id, workspace, resource['filename'],
                 resource['media_type'], resource['content'])
                for resource in resources
            ])
            restored = conn.execute('SELECT * FROM jobs WHERE id=? AND workspace=?',
                                    (report_id, workspace)).fetchone()
            self._snapshot_report(conn, restored, f"恢复：{version['name']}"[:80], timestamp)
        return self.decode(restored)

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
