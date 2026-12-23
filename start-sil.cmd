@echo off
cd /d %~dp0
if not exist .venv\Scripts\python.exe (
    echo Installing locked Python dependencies...
    uv sync --frozen
)
.venv\Scripts\python.exe scripts\start_sil_demo.py %*
