#!/usr/bin/env python3
"""SIL 零依赖比赛演示：一个 8000 端口同时提供 API 与已构建的 Vue 控制台。

不需要 Docker、不需要模型密钥、不需要联网。启动后打开 http://127.0.0.1:8000 ，
在右上角「设置」粘贴本机演示令牌 sil-demo-token 即可注入故障、诊断、审批、复测。
页面与工单全程标注 SIL（软件在环仿真），不冒充真实 Docker 或真实大模型结果。
"""

from __future__ import annotations

import argparse
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.3)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def ensure_frontend(rebuild: bool) -> bool:
    dist = ROOT / "frontend" / "dist" / "index.html"
    if dist.exists() and not rebuild:
        return True
    npm = shutil.which("npm")
    if npm is None:
        return False
    print("正在构建前端（npm run build）……", flush=True)
    if not (ROOT / "frontend" / "node_modules").exists():
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=ROOT / "frontend", check=True)
    subprocess.run([npm, "run", "build"], cwd=ROOT / "frontend", check=True)
    return dist.exists()


def wait_ready(url: str, seconds: float = 30.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return True
        except OSError:
            time.sleep(0.25)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="AIOps SIL 零依赖比赛演示")
    parser.add_argument("--port", type=int, default=8000, help="本机端口（默认 8000）")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--rebuild", action="store_true", help="强制重新构建前端")
    parser.add_argument(
        "--fresh", action="store_true", help="清空 data/sil 后重新开始（会删除演示历史）"
    )
    args = parser.parse_args()

    data_dir = (ROOT / "data" / "sil").resolve()
    if args.fresh and data_dir == (ROOT / "data" / "sil").resolve():
        if data_dir.exists():
            shutil.rmtree(data_dir)
            print("已清空 data/sil（仅 SIL 演示库）。")

    if port_in_use(args.port):
        print(f"端口 {args.port} 已被占用。请先关闭占用它的程序，或改用 --port 8010。")
        return 2

    built = ensure_frontend(args.rebuild)
    if not built:
        print(
            "未找到 frontend/dist 且无法运行 npm。将只启动 API："
            f"http://127.0.0.1:{args.port}/docs ；请另开终端在 frontend 下执行 npm run build。",
            flush=True,
        )

    from app.config import Settings
    from app.sil.app import SIL_ADMIN_TOKEN, create_sil_app

    settings = Settings(
        _env_file=None,
        data_dir=ROOT / "data" / "sil",
        admin_token=SIL_ADMIN_TOKEN,
        verification_interval=0.05,
        fault_confirmation_interval=0.05,
    )
    app = create_sil_app(settings)
    url = f"http://127.0.0.1:{args.port}/"
    print("=" * 72)
    print("AIOps SIL 软件在环演示（零 Docker / 零模型密钥）")
    print(f"  控制台：{url}" + ("" if built else f"（未构建前端，API 文档：{url}docs）"))
    print(f"  管理员令牌：{SIL_ADMIN_TOKEN}   ← 在页面右上角「设置」粘贴")
    print("  说明：容器/探针为进程内仿真，诊断与规划为本地规则基线（非大模型）。")
    print("  演示数据目录：data/sil    设置 --fresh 可重新开始")
    print("=" * 72, flush=True)

    if not args.no_browser:

        def open_later() -> None:
            if wait_ready(url + "api/health", 30):
                webbrowser.open(url)

        threading.Thread(target=open_later, daemon=True).start()

    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
