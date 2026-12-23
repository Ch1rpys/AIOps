#!/usr/bin/env python3
"""按比赛要求组装提交包：竞赛提交/<项目名称>（<组长>、<组员>）/ + 同名 zip。

用法：
    .venv/bin/python scripts/build_submission.py \
        --leader "张三" --members "李四、王五" --name "AIOps故障诊断与处置验证平台"

不传姓名时用安全占位符（组长姓名待填 / 组员A姓名待填 / 组员B姓名待填），
方便先检查结构；正式提交前必须重新用真实姓名生成（文件夹命名是评分材料的一部分）。
"""

from __future__ import annotations

import argparse
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMP = ROOT / "competition"
DOCS = COMP / "deliverables"
BUILD_ROOT = ROOT / "竞赛提交"
DEFAULT_PROJECT = "AIOps故障诊断与处置验证平台"


def ignore_for_source(directory: str, names: list[str]) -> set[str]:
    directory = Path(directory)
    skipped = set()
    root_level = {
        ".git",
        ".venv",
        "node_modules",
        "data",
        "competition",
        "竞赛提交",
        ".cache",
        ".tools",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".DS_Store",
        ".idea",
        ".vscode",
        "coverage",
        "htmlcov",
        "tmp",
    }
    for name in names:
        if name in root_level:
            skipped.add(name)
        elif name == ".env" or (name.startswith(".env.") and name != ".env.example"):
            skipped.add(name)
        elif name.endswith((".pyc", ".pyo", ".log")) or name == "platform.lock":
            skipped.add(name)
        elif directory == ROOT and name in {"dist"}:
            skipped.add(name)
        elif directory == ROOT / "docs" and name in {"video", "项目书"}:
            # 大体积成片与既有项目书在其他交付目录中单独提供，源码包保持干净。
            skipped.add(name)
    return skipped


def copy_file(src: Path, dst: Path) -> None:
    if not src.exists():
        raise SystemExit(f"缺少文件：{src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def main() -> int:
    parser = argparse.ArgumentParser(description="组装竞赛提交包")
    parser.add_argument("--name", default=DEFAULT_PROJECT)
    parser.add_argument("--leader", default="组长姓名待填")
    parser.add_argument("--members", default="组员A姓名待填、组员B姓名待填")
    parser.add_argument("--no-zip", action="store_true")
    args = parser.parse_args()

    persons = "、".join(p for p in [args.leader, *args.members.split("、")] if p.strip())
    label = f"{args.name}（{persons}）"
    if any(ch in label for ch in '<>:"/\\|?*'):
        raise SystemExit("项目名或姓名里包含不能用于文件夹名的字符，请调整。")
    if BUILD_ROOT.resolve().parent != ROOT.resolve():
        raise SystemExit("内部错误：提交目录不在仓库根下")
    dest = BUILD_ROOT / label
    if dest.exists():
        assert dest.parent.resolve() == BUILD_ROOT.resolve()
        shutil.rmtree(dest)
    dest.mkdir(parents=True)

    # 01 源代码与数据 -------------------------------------------------------------
    print("复制源代码（clean tree）……")
    shutil.copytree(ROOT, dest / "01_源代码与数据" / "aiops-platform", ignore=ignore_for_source)
    db_dst = dest / "01_源代码与数据" / "database"
    shutil.copytree(COMP / "database", db_dst, ignore=shutil.ignore_patterns("platform.lock"))
    copy_file(COMP / "assets" / "er-diagram.png", db_dst / "er-diagram.png")
    copy_file(
        COMP / "assets" / "er-diagram-v5-operations.png", db_dst / "er-diagram-v5-operations.png"
    )

    # 02 项目文档 -----------------------------------------------------------------
    docs_dst = dest / "02_项目文档"
    for suffix in ("pdf", "docx"):
        copy_file(
            DOCS / f"AIOps故障诊断与处置验证平台_项目参赛说明书.{suffix}",
            docs_dst / f"AIOps故障诊断与处置验证平台_项目参赛说明书.{suffix}",
        )
        copy_file(
            DOCS / f"AIOps故障诊断与处置验证平台_需求规格说明书.{suffix}",
            docs_dst / f"AIOps故障诊断与处置验证平台_需求规格说明书.{suffix}",
        )
        copy_file(
            DOCS / f"AIOps故障诊断与处置验证平台_数据库设计说明书.{suffix}",
            docs_dst / f"AIOps故障诊断与处置验证平台_数据库设计说明书.{suffix}",
        )
        copy_file(
            ROOT / "docs/项目书" / f"AIOps故障诊断与处置验证平台_技术设计与实现说明.{suffix}",
            docs_dst / f"AIOps故障诊断与处置验证平台_技术设计与实现说明.{suffix}",
        )
    copy_file(ROOT / "docs/项目书/assets" / "fig-1-1-four-rights.png", docs_dst / "图_四权分立.png")
    copy_file(COMP / "assets" / "er-diagram.png", docs_dst / "数据库ER图.png")
    copy_file(COMP / "assets" / "er-diagram-v5-operations.png", docs_dst / "数据库ER图_2.0扩展.png")
    copy_file(ROOT / "docs/使用手册.md", docs_dst / "AIOps故障诊断与处置验证平台_使用手册.md")
    copy_file(ROOT / "docs/功能清单.md", docs_dst / "功能清单.md")
    copy_file(COMP / "sources" / "06_评审验收对照表.md", docs_dst / "评审验收对照表.md")

    # 03 演示与视频 ---------------------------------------------------------------
    demo_dst = dest / "03_演示与视频"
    demo_src = ROOT / "docs/video"
    for name in (
        "AIOps_故障诊断与处置验证平台_五分钟演示.mp4",
        "AIOps_故障诊断与处置验证平台_五分钟演示.srt",
        "README.md",
        "解说脚本与时间码.md",
    ):
        copy_file(demo_src / name, demo_dst / name)
    for suffix in ("pdf", "docx"):
        copy_file(
            DOCS / f"AIOps故障诊断与处置验证平台_现场演示操作卡.{suffix}",
            demo_dst / f"AIOps故障诊断与处置验证平台_现场演示操作卡.{suffix}",
        )
    copy_file(demo_src / "poster-title.jpg", demo_dst / "poster-title.jpg")

    # 04 答辩 ---------------------------------------------------------------------
    defense_dst = dest / "04_答辩"
    copy_file(
        DOCS / "AIOps故障诊断与处置验证平台_答辩.pptx",
        defense_dst / "AIOps故障诊断与处置验证平台_答辩.pptx",
    )
    copy_file(
        DOCS / "AIOps故障诊断与处置验证平台_答辩.pdf",
        defense_dst / "AIOps故障诊断与处置验证平台_答辩.pdf",
    )
    copy_file(
        DOCS / "AIOps故障诊断与处置验证平台_答辩_学术版.pptx",
        defense_dst / "AIOps故障诊断与处置验证平台_答辩_学术版.pptx",
    )
    copy_file(
        DOCS / "AIOps故障诊断与处置验证平台_答辩_学术版.pdf",
        defense_dst / "AIOps故障诊断与处置验证平台_答辩_学术版.pdf",
    )
    copy_file(
        COMP / "academic-ppt" / "out" / "qa_report.json",
        defense_dst / "AIOps故障诊断与处置验证平台_答辩_学术版_QA报告.json",
    )
    for suffix in ("pdf", "docx"):
        copy_file(
            DOCS / f"AIOps故障诊断与处置验证平台_答辩讲稿与预设问答.{suffix}",
            defense_dst / f"AIOps故障诊断与处置验证平台_答辩讲稿与预设问答.{suffix}",
        )

    # 05 AI 使用记录 ---------------------------------------------------------------
    ai_dst = dest / "05_AI使用记录"
    copy_file(COMP / "ai" / "智程AI使用记录表.csv", ai_dst / "智程AI使用记录表.csv")
    copy_file(COMP / "ai" / "智程AI实操提示词卡.md", ai_dst / "智程AI实操提示词卡.md")
    ai_readme = (
        "# 智程 AI 使用记录（提交前按真实过程回填）\n\n"
        "- `智程AI使用记录表.csv`：每一条真实使用记录一行；提示词写脱敏摘要，不要贴密钥或真实数据。\n"
        "- 表格字段：编号 · 日期时间 · 阶段 · 使用场景 · 提示词摘要 · AI 产出摘要 · 采纳内容 · 修改/未采纳原因 · 核验方式 · 核验结果 · 关联文件 · 证据截图 · 记录人。\n"
        "- 规范与模板见 `02_项目文档/AIOps故障诊断与处置验证平台_项目参赛说明书` 第 6 章。\n"
        "- 红线：不编造未发生的使用；不提交解释不了 AI 代码；不把 AI 写的测试当作真实运行结果。\n"
    )
    (ai_dst / "README.md").write_text(ai_readme, encoding="utf-8")

    # 00 提交清单与说明 -------------------------------------------------------------
    placeholder_flag = "待填" in label
    checklist = f"""# AIOps 平台 · 竞赛提交包说明

**提交文件夹**：`{label}`　　**生成日期**：2026-12-23　　**项目版本**：AIOps 2.0 参赛版

> 本目录由 `scripts/build_submission.py` 自动组装；改完源文档/PPT 后重跑脚本即可同步。
> {"⚠️ 当前文件夹名含占位符「待填」。正式提交前请用 `--leader` 与 `--members` 真实姓名重新生成。" if placeholder_flag else "✅ 文件夹名已使用传入的真实姓名；提交前再核对一次「组长、组员」顺序。"}

## 一、目录结构

| 目录 | 内容 | 对应提交要求 |
| --- | --- | --- |
| `01_源代码与数据/aiops-platform/` | 清洁源码树（含 `uv.lock`、`package-lock.json`、`.env.example`、前后端源码、测试、启动器）；不含 `.env`、`.venv`、`node_modules`、`data/` 缓存 | 源代码包 |
| `01_源代码与数据/database/` | `schema.sql`；`aiops_platform_schema.sqlite3`（空库 user_version=5）；`data_dictionary.json/.md`（23 项）；`demo_data/`（SIL 4 条已恢复工单 + 会诊/复盘/提案/护照演示库 + 检查点库）；`er-diagram.png`（核心 10 表）+ `er-diagram-v5-operations.png`（2.0 扩展 12 表 + FTS） | 数据库及其数据文件、ER 图 |
| `02_项目文档/` | 项目参赛说明书（21 页，§2.5 2.0）、需求规格说明书（25 页，FR-15..20）、数据库设计说明书（19 页，schema v5 + 两张横版 ER 图）、技术设计与实现说明（71 页 PDF+DOCX）、使用手册、功能清单、评审验收对照表、四权分立图、ER 图 | 需求、设计、数据库 ER 等文档 |
| `03_演示与视频/` | 4 分 05 秒 1080p 演示成片 + SRT + 解说词 + 海报 + 现场演示操作卡（PDF+DOCX） | 项目录屏（5 分钟以内） |
| `04_答辩/` | 答辩 PPT 视觉版（17 页正文 + 4 页备用，第 21 页 2.0）+ 学术规范版（24 页，academic-ppt-ops，QA 0 error，含 QA 报告；第 12 页 2.0）+ 5 分钟讲稿与 22 道预设问答（PDF+DOCX） | 答辩 PPT |
| `05_AI使用记录/` | 智程 AI 使用记录表 CSV（模板）与说明 | 工具运用过程材料 |
| `00_提交清单与说明.md` | 本文件 | — |

## 二、提交前必须做的事（逐项勾）

- [ ] 用真实姓名重生成：`.venv/bin/python scripts/build_submission.py --leader "组长" --members "组员A、组员B"`（1 人组可写 `--members ""`）。
- [ ] 替换三份 DOCX/PDF 与 PPT 里的 **【待填：...】** 占位符（团队、AI 使用记录、分工）并重新导出 PDF；或直接改交付文件并核对一致。
- [ ] 按真实使用回填 `05_AI使用记录/智程AI使用记录表.csv`（示例行提交前删除）。
- [ ] 在提交包根目录搜索 `.env`、`sk-`、真实 token（本包不应包含 `.env`；`sil-demo-token` 是本机演示用固定口令，不是秘密）。
- [ ] 解压/打开校验：PDF 能离线打开；PPTX 能编辑；MP4 时长 ≤5 分钟；数据库可用 SQLite 打开（`PRAGMA user_version` = 5；`incidents.mode` 全是 `SIL` 或 TEST）；demo 库 4 条 RESOLVED + 1 场会诊/1 复盘/1 护照/1 已接受提案。
- [ ] 上传百度网盘 → 生成**永久有效**分享链接（带提取码）→ 换一台设备打开验证 → 把链接和提取码按老师要求发送。
- [ ] 截止口径：**《选题和作品提交说明》写 2026-12-28 24:00 前微信私发王佳老师（13174834509）**；《培训活动方案（学生版）》写 12-30 12:00 前发活动指定邮箱。**先在活动群确认**，本包按更早的 **12-28 24:00** 准备。
- [ ] 答辩带：U 盘（PPT PDF + 视频 + 本包）、可离线运行 SIL 的笔记本（或已跑通的 REAL 环境）；打印《现场演示操作卡》与《答辩讲稿》。

## 三、快速验证本次交付口径（可选，在源仓库执行）

```bash
.venv/bin/python -m pytest -q                 # 417 passed（含 26 条 2.0 新测试）
.venv/bin/ruff check .                         # 0 errors
cd frontend && npm run lint && npm run typecheck && npm run build && cd ..
.venv/bin/python scripts/start_sil_demo.py --fresh --no-browser   # http://127.0.0.1:8000, token: sil-demo-token
```

**口径提醒**：演示库是 `mode=SIL` 的软件在环仿真（本地规则基线，不是真实大模型）；2.0 的会诊/复盘本次只在 SIL 跑过（provider=`sil-rule-baseline`，source=rule），REAL 模型会诊/复盘没有重跑；3 场景 REAL 闭环 / 23 次影子试修 / 90.48% 保真度来自 2026-11-19 项目书记录，本次没有重跑；详见《项目参赛说明书》§2.5/§3.2 与《需求规格说明书》FR-14..20。
"""
    (dest / "00_提交清单与说明.md").write_text(checklist, encoding="utf-8")

    # 安全检查：不得出现 .env 或明显密钥 --------------------------------------------------
    offenders = []
    for path in dest.rglob("*"):
        if path.is_file() and path.name == ".env":
            offenders.append(str(path.relative_to(dest)))
    if offenders:
        raise SystemExit(f"提交包中发现 .env：{offenders}")

    # 统计大小
    total_files = sum(1 for p in dest.rglob("*") if p.is_file())
    total_bytes = sum(p.stat().st_size for p in dest.rglob("*") if p.is_file())
    print(f"submission folder: {dest}")
    print(f"files: {total_files}, size: {total_bytes / 1024 / 1024:.1f} MB")

    if not args.no_zip:
        zip_path = BUILD_ROOT / f"{label}.zip"
        if zip_path.exists():
            zip_path.unlink()
        print("zipping …")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path in sorted(dest.rglob("*")):
                if path.is_file():
                    archive.write(path, Path(label) / path.relative_to(dest))
        print(f"zip: {zip_path} ({zip_path.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
