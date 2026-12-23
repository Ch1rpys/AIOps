#!/bin/bash
# macOS 双击：AIOps SIL 软件在环演示（不需要 Docker / 模型密钥）。
cd "$(dirname "$0")"
set -euo pipefail
if [[ ! -x .venv/bin/python ]]; then
    echo "首次运行：安装锁定 Python 依赖（需要 uv）……"
    if ! command -v uv >/dev/null 2>&1; then
        echo "未找到 uv。请先安装 https://docs.astral.sh/uv/ ，再双击本文件。"
        read -r -p "按回车关闭..."
        exit 1
    fi
    uv sync --frozen
fi
.venv/bin/python scripts/start_sil_demo.py "$@"
