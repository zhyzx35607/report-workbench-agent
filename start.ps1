$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$tempRoot = if ($env:TMPDIR) { $env:TMPDIR } else { $env:TEMP }
$venvRoot = Join-Path $tempRoot 'venv'
$venvPath = Join-Path $venvRoot 'report-workbench-agent'
$pythonPath = Join-Path $venvPath 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    New-Item -ItemType Directory -Force -Path $venvRoot | Out-Null
    python -m venv $venvPath
    if ($LASTEXITCODE -ne 0) { throw '无法创建 Python 虚拟环境' }
}
& $pythonPath -c "import importlib.util, sys; sys.exit(0 if all(importlib.util.find_spec(name) for name in ['fastapi', 'uvicorn', 'report_workbench', 'multipart', 'markdown_it', 'httpx']) else 1)"
if ($LASTEXITCODE -ne 0) {
    & $pythonPath -m pip install -e .
    if ($LASTEXITCODE -ne 0) { throw '依赖安装失败' }
}
& $pythonPath -m uvicorn report_workbench.app:app --host 127.0.0.1 --port 8767
