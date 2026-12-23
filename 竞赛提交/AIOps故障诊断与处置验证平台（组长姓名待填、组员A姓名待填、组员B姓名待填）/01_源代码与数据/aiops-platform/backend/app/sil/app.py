"""SIL 应用的装配入口：与 REAL 共用 create_app、Store、Workflow 和 Vue 控制台。"""

from __future__ import annotations

import json

from fastapi import HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from app.agents.evidence import EvidenceAgent
from app.config import ROOT, Settings
from app.graph.workflow import Workflow
from app.main import create_app
from app.repositories.store import RecipeRow, Store
from app.services.attachments import AttachmentService
from app.services.evaluation import EvaluationService
from app.services.executor import ActionExecutor
from app.services.platform import Platform
from app.sil.providers import RuleBaselineDiagnosis, RuleBaselinePlanner
from app.sil.world import SIL_MODE, SimulatedWorld

SIL_ADMIN_TOKEN = "sil-demo-token"
SIL_DATA_DIR = "data/sil"


def seed_compiler_catalog(store: Store) -> int:
    """把仓库随附的静态配方目录写进 SIL 演示库，让 /compiler 页面有真实可浏览的条目。

    只读 knowledge/compiler 的静态文件；写入的条目标记与文件一致，不伪造校准结果、
    不生成签名。SIL 下不能注入配方（需要影子世界），这里只做目录展示。
    """
    with store.session() as session:
        existing = session.scalar(select(func.count()).select_from(RecipeRow)) or 0
    if existing:
        return 0
    compiler = ROOT / "knowledge/compiler"
    generated = compiler / "generated.jsonl"
    if not generated.exists():
        return 0
    holdout_file = compiler / "holdout.json"
    holdout_ids: set[str] = set()
    if holdout_file.exists():
        holdout_ids = set(json.loads(holdout_file.read_text(encoding="utf-8")).get("ids") or [])
    calibrated: dict[str, str | None] = {}
    calibrated_file = compiler / "calibrated.jsonl"
    if calibrated_file.exists():
        for line in calibrated_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = json.loads(line)
                calibrated[record["id"]] = record.get("calibrated_at")
    rows: list[RecipeRow] = []
    for line in generated.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        body = {
            key: value
            for key, value in record.items()
            if key not in {"holdout", "calibrated_at", "signature", "compiler_version"}
        }
        rows.append(
            RecipeRow(
                id=record["id"],
                canonical_hash=record["canonical_hash"],
                body_json=body,
                signature_json=None,
                holdout=int(record["id"] in holdout_ids),
                canonical_scene=record.get("canonical_scene"),
                calibrated_at=calibrated.get(record["id"]),
                compiler_version=1,
            )
        )
    with store.session() as session, session.begin():
        session.add_all(rows)
    return len(rows)


def build_sil_factory():
    """返回 create_app 的 factory；factory.sil 持有本次装配的仿真世界。"""

    def factory(settings, store, saver, client):
        world = SimulatedWorld(settings)
        factory.sil = world  # type: ignore[attr-defined]
        try:
            factory.seeded = seed_compiler_catalog(store)  # type: ignore[attr-defined]
        except Exception:  # 目录展示不影响闭环演示；库里的种子失败不能让启动失败
            factory.seeded = 0  # type: ignore[attr-defined]
        evidence = EvidenceAgent(settings, world, world)
        diagnosis = RuleBaselineDiagnosis()
        planner = RuleBaselinePlanner()
        workflow = Workflow(
            store,
            evidence,
            diagnosis,
            planner,
            ActionExecutor(store, world),
            world,
            saver,
            settings,
            twin=None,
        )
        attachments = AttachmentService(settings, world)
        platform = Platform(
            settings,
            store,
            world,
            world,
            evidence,
            workflow,
            client,
            mode=SIL_MODE,
            attachments=attachments,
            twin=None,
        )
        evaluation = EvaluationService(
            settings,
            store,
            world,
            world,
            evidence,
            diagnosis,
            attachments=attachments,
            planner=planner,
            twin=None,
        )
        return platform, evaluation

    factory.sil = None  # type: ignore[attr-defined]
    factory.seeded = 0  # type: ignore[attr-defined]
    return factory


def sil_settings(settings: Settings | None = None) -> Settings:
    if settings is not None:
        return settings
    return Settings(
        _env_file=None,
        data_dir=ROOT / SIL_DATA_DIR,
        admin_token=SIL_ADMIN_TOKEN,
        verification_interval=0.05,
        fault_confirmation_interval=0.05,
    )


def create_sil_app(settings: Settings | None = None):
    """创建 SIL 模式的 FastAPI 应用（供启动脚本与测试使用）。"""
    app = create_app(sil_settings(settings), build_sil_factory())
    app.state.sil_console = mount_built_console(app)
    return app


def mount_built_console(app) -> bool:
    """若 frontend/dist 已构建（npm run build），由同一个 8000 端口提供整站。

    这样现场演示只需要一个后端进程，不依赖 Vite；API 仍然是同源 /api。
    未构建时返回 False，仍可用 `npm run dev` 的 5173 控制台。
    """
    dist = ROOT / "frontend" / "dist"
    index = dist / "index.html"
    if not index.exists():
        return False
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="sil-console-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def sil_console(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (dist / full_path).resolve()
        if candidate.is_file() and dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)

    return True


__all__ = [
    "SIL_ADMIN_TOKEN",
    "build_sil_factory",
    "create_sil_app",
    "mount_built_console",
    "seed_compiler_catalog",
    "sil_settings",
]
