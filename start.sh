#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
venv_root="${TMPDIR:-/tmp}/venv"
venv_dir="$venv_root/report-workbench-agent"
if [ ! -x "$venv_dir/bin/python" ]; then
  mkdir -p "$venv_root"
  python3 -m venv "$venv_dir"
fi
if ! "$venv_dir/bin/python" -c 'import fastapi, uvicorn, report_workbench, multipart, markdown_it, httpx' 2>/dev/null; then
  "$venv_dir/bin/python" -m pip install -e .
fi
exec "$venv_dir/bin/python" -m uvicorn report_workbench.app:app --host 127.0.0.1 --port 8767
