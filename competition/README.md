# 智程 AI 辅助软件开发项目实践 · 比赛材料

本目录把现有的 **AIOps 故障诊断与处置验证平台** 改造成符合「智程 AI 辅助软件开发项目实践」要求的参赛版本：补齐 **答辩 PPT、需求规格、数据库设计 + ER 图、参赛说明书、答辩讲稿、现场演示操作卡、AI 使用记录模板、提交包组装脚本**，新增 **零依赖 SIL 软件在环演示模式**，解决现场没有 Docker / 模型密钥时的可演示风险；随后完成 **AIOps 2.0 全链路扩展**（告警聚合、值班 SLA、专家会诊 + 可解释决策卡、复盘官 / 知识库、GameDay 演练、证据护照、SSE 指挥大屏、手机现场端）。

> 首要提醒：全文里 **【待填：...】** 都是必须替换的团队信息占位符；**智程 AI 使用记录必须按真实过程回填**，不能编造。提交截止时间两份材料不一致，见 `sources/06_评审验收对照表.md`。

## 一、已产出的交付件（`deliverables/`）

| 文件 | 页数 | 用途 |
| --- | ---: | --- |
| `AIOps故障诊断与处置验证平台_项目参赛说明书.docx/.pdf` | 21 | 选题定位、方案与创新（含 §2.5 AIOps 2.0）、工程、分工、AI 使用规范、评审自证、交付地图 |
| `AIOps故障诊断与处置验证平台_需求规格说明书.docx/.pdf` | 25 | 角色、流程、FR-01..20（含 2.0 六项新增需求）、NFR、数据/接口/状态、验收标准、追踪矩阵 |
| `AIOps故障诊断与处置验证平台_数据库设计说明书.docx/.pdf` | 19（含 2 页横版 ER） | schema v5：核心 10 表列级设计 + 2.0 扩展 12 表摘要 + knowledge_fts；双 ER 图、迁移 v1→v5、关键写路径、护照 hash chain、安全与生命周期 |
| `AIOps故障诊断与处置验证平台_答辩.pptx/.pdf` | 21（17 正文 + 4 备用） | 答辩用，含演讲者备注与「备用 D · AIOps 2.0 全链路」页（第 21 页）；PDF 便于离线放映 |
| `AIOps故障诊断与处置验证平台_答辩_学术版.pptx/.pdf` | 24（21 正文 + 3 备用，含第 12 页 2.0） | 按 `academic-ppt-ops` 生成的学术规范版：QA 0 error / 2 条 F1 warn + 4 条模板固有 warn 已确认；源与 QA 报告在 `academic-ppt/` |
| `AIOps故障诊断与处置验证平台_答辩讲稿与预设问答.docx/.pdf` | 10 | 5 分钟逐页讲稿、3 分钟极简版、22 道问答（含 2.0 两问）、诚实话术 |
| `AIOps故障诊断与处置验证平台_现场演示操作卡.docx/.pdf` | 6 | 出发前检查、5 分钟点击路径与口播、SIL 速查、2.0 加时演示表、突发情况对照表 |

非 DOCX 的源文件与资产：

- `sources/01..06_*.md`：可编辑源文（修改后重生成 DOCX/PDF）。
- `assets/`：核心 ER 图 `er-diagram.png` + 2.0 扩展 ER 图 `er-diagram-v5-operations.png`（PNG + HTML）、SIL 横幅截图、从项目书复制的四权分立与真实界面截图。
- `database/`：`schema.sql`（v5）、空 schema 库、列级数据字典（JSON/MD，23 项）、`demo_data/`（SIL 4 张已恢复工单 + 会诊/复盘/提案/护照演示库 + 检查点库）。
- `ai/智程AI使用记录表.csv`：BOM UTF-8，可直接用 Excel/WPS 打开；含一行**示例**，提交前替换。
- `build/`：全部生成脚本（见下）。

## 一·补　AIOps 2.0 全链路扩展（2026-12-23 实现并 SIL 复跑）

| 能力 | 代码与数据 | 可核对实证（SIL，规则基线明示） |
| --- | --- | --- |
| 告警风暴聚合 | `services/alerts.py`、`api/extras.py`、`alerts/alert_groups/alert_rules` | `POST /api/alerts/simulate`（mysql_burst, 120, auto_link）→ 120 条原始 / 3 指纹 / 2 组（108 条场景组 + 12 条噪声组），压缩 98.33%；噪声组 409；转单走原 `Platform.inject` 门禁 |
| 值班与 SLA | `services/oncall.py`、`oncall_shifts/incident_assignments` | 4 个虚拟席位（primary/secondary/approver/commander）；创单自动派 primary；接单/升级二线保留历史；SLA P1/P2/P3=120/300/900s |
| 专家会诊室 + 决策卡 | `services/council.py`、`integrations/council.py`、`sil/providers.py::RuleBaselineCouncil`、`council_sessions` | 5 专科+证据审计员+红队+总指挥；意见引用必须真实；`verdict=agree`（SIL provider=sil-rule-baseline，6 次调用）；disagree+根因冲突 → 批准 409 `COUNCIL_DISSENT_UNACKNOWLEDGED`，需 `acknowledge_dissent=true`+非空 comment；决策卡 JSON/MD |
| 盲诊 M 臂 | `EvaluationService._arm_council`、`EvaluationRequest.arms` | 与 A 臂同一 `snapshot_hash`，`arms=["A","M"]` 返回 M=COMPLETED、6 calls；不进 unseen；原 A/B/C/L/R 口径不变 |
| 复盘官 + 知识库 | `services/postmortem.py`、`services/knowledge.py`、`integrations/postmortem.py`、`postmortems/knowledge_docs/knowledge_proposals/knowledge_fts` | 终态才可生成（DRAFT，SIL `source=rule`）→ 人审编辑 → 发布 → FTS5 检索（trigram，失败回落 LIKE 打分）；提案人工 accept → `runbook:mysql` 新版本（旧版 ARCHIVED） |
| 混沌演练日 | `services/drills.py`、`drill_templates/drill_runs`、`/drills` | 2 内置模板；白名单 DSL；`WAITING_APPROVAL` 停下等人；pause/resume/abort；重启 INTERRUPTED；透明记分牌（通过率/审批等待/恢复耗时/轮次） |
| 证据护照 | `services/passport.py`、`scripts/verify_passport.py`、`evidence_passports` | 按 audit rowid 的 SHA-256 链；manifest + snapshot 哈希 + 可选 HMAC；zip 内附 verify 脚本；原包 0 / 改 timeline、快照、manifest、DB 后 1 |
| 实时链路与两端 | `GET /api/stream` SSE、`/api/command/state`、`Command.vue`、`Alerts.vue`、`Field.vue`、`Knowledge.vue`、`Drills.vue`、`DecisionCardPage.vue`、`IncidentExtras.vue` | SSE 只发 audit max rowid（`event: revision`，15s 心跳，since/Last-Event-ID）；`/command` 只读大屏；`/field` 手机 PWA（manifest+最小 SW，全屏隐藏桌面 sidebar）；新增 6 条前端路由（合计 14） |

**2.0 自动验证**：`pytest -q` → **417 passed**（约 43 s；新增 26 条：`test_alerts.py` 6、`test_command_stream.py` 3、`test_council.py` 4、`test_postmortem.py` 3、`test_knowledge.py` 4、`test_drills.py` 3、`test_passport.py` 4，并更新 schema 测试到 v5）；Ruff `check`/`format --check` 通过；前端 `npm run lint` / `typecheck` / `build` 通过。`competition/build/export_database.py` 重导出：schema v5、23 个字典项（22 普通表 + `knowledge_fts`）；demo_data：4 条 RESOLVED、1 会诊、1 已发布复盘、1 已接受提案（Runbook v2）、1 护照（38 条审计链）、2 告警组/3 告警。可编辑文档：需求 25 页、数据库 19 页、说明书 21 页、讲稿 10 页、操作卡 6 页、视觉版 PPT 21 页；`sources/02` 含 FR-15..20，`sources/03` 含 v5 迁移与双 ER，`academic-ppt/outline.md` 同步 2.0 口径。

> 2.0 的会诊/复盘只在 SIL 跑过（规则基线）；REAL 模型会诊/复盘未重跑（本机无 Docker/模型密钥），文档与页面均明示。既有的 `docs/项目书` 71 页原文档与历史视频仍是 2026-11-19 口径，未被本次改动重写。

## 二、比赛要求 → 交付位置

| 要求 | 交付位置 |
| --- | --- |
| 源代码、数据库及其数据文件 | `../竞赛提交/<文件夹名>/01_源代码与数据/`（由 `scripts/build_submission.py` 组装） |
| 需求、设计文档、数据库 ER 图 | `deliverables/需求规格说明书`、`数据库设计说明书`、`../docs/项目书/...技术设计与实现说明`（71 页，原有） |
| 录屏 ≤5 分钟 | `../docs/video/AIOps_..._五分钟演示.mp4`（4:05，1080p，字幕烧录；原真实环境录屏） |
| 答辩 PPT | `deliverables/..._答辩.pptx` + PDF |
| 文件夹命名 | `scripts/build_submission.py --leader ... --members ...` 自动生成 `项目名称（组长、组员名称）` |
| 百度网盘链接、提交时间 | 见 `sources/06_评审验收对照表.md` 与组装后的 `00_提交清单与说明.md` |

## 三、本次「改成符合比赛」具体做了什么

1. **新增 SIL 零依赖演示模式**（`backend/app/sil/`、`scripts/start_sil_demo.py`、`start-sil.command`、`start-sil.cmd`）
   - 同一套 FastAPI + LangGraph 状态机 + 审批 + 执行器 + 复测 + SQLite + Vue 控制台；只替换外部世界（Docker→进程内状态机）与模型（HolmesGPT/Planner→本地规则基线）。
   - 一条命令、一个端口（8000）、一个本机令牌（`sil-demo-token`）；无需 Docker / 模型密钥 / 网络。
   - 全程口径标识：工单 `mode=SIL`、探针 `observed.mode=SIL`、页面 SIL 横幅、列表 SIL 徽标、健康检查 Holmes/Planner 如实 UNKNOWN；SIL 结果不进入 REAL 指标。
   - 6 个规范场景全部可在 SIL 下走完并 RESOLVED（10 条 SIL 回归测试）；`/compiler` 页可从仓库静态文件播种 6291 条目录供浏览（不含校准签名，不可注入）。
   - 前端改 5 个文件：`types.ts`、`Lab.vue`、`Environment.vue`、`IncidentDetail.vue`、`Incidents.vue`（SIL 标识与横幅）；后端 `main.py` 放宽为「任意本机端口的回环 Origin」以支持单端口 SIL。
2. **代码质量清零与验证**：修复 Ruff 62 条告警、格式化 28+ 文件；修复 `docker._reload_nginx` 未用变量与几处长行；新增 SIL 测试 → 比赛版首轮 390 passed；2.0 后 **417 passed**；前端 lint/typecheck/build 通过；Ruff **0**。
3. **比赛文档补齐**：参赛说明书（21 页）、需求规格（25 页）、数据库设计与双横版 ER（19 页）、讲稿与问答（10 页）、现场演示操作卡（6 页）——均已按 2.0 更新重建。
4. **答辩 PPT**：全新 16:9 设计，21 页（17 页正文含封面/结尾 + 4 页备用，新增备用 D「AIOps 2.0 全链路」），嵌入真实环境截图与真实数字；含演讲者备注，导出了 PDF 并检查新增页。
5. **学术规范版 PPT（academic-ppt-ops）**：按技能工作流从 `academic-ppt/outline.md` 生成 24 页原生可编辑 PPTX（主题 academic_blue、21 正文 + 3 备用，新增第 12 页 2.0）；三层 QA：qa_content 0 error / 2 条 F1 warn，qa_layout **0 error** / 4 条模板固有 warn，全 24 页渲染完成并目检新增页；产物与 `qa_report.json` 在 `academic-ppt/out/`。
6. **数据库交付**：从 SQLAlchemy 实库导出 `schema.sql`（v5）、`data_dictionary.md/json`、空 schema 库、核心+2.0 两张 ER 图；用 SIL 实跑 3 个规范场景 + 告警风暴自动成单，生成含会诊/复盘/提案/护照的 `demo_data/` 演示库（`mode=SIL`）。
7. **提交包组装**：`scripts/build_submission.py` 生成 `竞赛提交/项目名称（组长、组员名称）/` + 同名 zip（clean source、全部文档、视频、PPT、AI 记录、清单），排除 `.env`/缓存/依赖，自动做 `.env` 检查。

## 四、重新生成（改完源文/团队信息后）

环境：本机已装 uv + Python 3.11（`.venv` 已同步）。DOCX/PPT 需要带 `python-docx / python-pptx / pypdf / Pillow` 的 Python：本机用 DSH 自带解释器（下文 `$DOCPY`）。

```bash
export DOCPY=/Users/ch1rpy/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3

# 1) 数据库交付物（schema/字典/演示库）—— 会重建 competition/database/*
.venv/bin/python competition/build/export_database.py

# 2) ER 图（HTML→Chrome headless→PNG）
.venv/bin/python competition/build/make_er.py

# 3) 文档源改完后：构建 DOCX（第一遍 TOC 页码为空）
$DOCPY competition/build/build_docs.py
#    逐份用 DSH 的 document_convert 工具把 DOCX 转 PDF（或 LibreOffice），覆盖 deliverables/*.pdf；
#    再从第一遍 PDF 提取页码并重生成 DOCX、再转一次 PDF（让目录页码出现）：
$DOCPY competition/build/extract_toc.py 01 competition/sources/01_项目参赛说明书.md competition/deliverables/AIOps故障诊断与处置验证平台_项目参赛说明书.pdf
$DOCPY competition/build/build_docs.py --slug 01
#    … 02 / 03 同理；04、05 无目录，直接 build→convert 即可。

# 4) 答辩 PPT + PDF
$DOCPY competition/build/build_ppt.py
#    再用 document_convert 把 deliverables/…_答辩.pptx 转成同名 .pdf

# 5) 提交包（正式提交前务必传真实姓名！）
.venv/bin/python scripts/build_submission.py --leader "组长姓名" --members "组员A姓名、组员B姓名"
```

**本目录生成流程说明**：生成 PDF 使用的是 DSH 的 `document_convert` 工具（LibreOffice 内核），三份带目录的文档经过「建 DOCX → 转 PDF → pypdf 读页码 → 带页码重建 DOCX → 再转 PDF」两遍。PDF 的目录页码已校验与正文标题一致；若改源文增删内容，请务必重跑两遍流程。

**字体**：DOCX/PPT 使用「微软雅黑 / 宋体 / Arial」，PDF 转换时会以本机字体回退；Consolas 被替换（仅为代码块等宽字体）。用 PowerPoint 打开 PPTX 时系统若无微软雅黑会用苹方/等线替代，版式不溢出（视觉版 PDF 已检查新增第 21 页；此前 20 页已逐页渲染检查）。

## 五、必须人工完成的事项（本目录无法替你做）

| 事项 | 位置 | 说明 |
| --- | --- | --- |
| 填团队姓名 | 三份 DOCX/PDF 封面与分工页；PPT 封面/团队页；`build_docs.py` 的 `TEAM`、`build_ppt.py` 的 `TEAM` | 当前为【待填：组长姓名】等；重生成或直接改文档后同步 PDF |
| 回填智程 AI 使用记录 | `ai/智程AI使用记录表.csv`；参赛说明书 §6.4；PPT 第 13 页 | 只写真实发生的使用、提示词要点、采纳/未采纳与核验证据；示例行删除 |
| 确认提交口径 | 见 06 对照表 | 12-28 24:00 微信王佳老师（13174834509）vs 12-30 12:00 活动邮箱；**先在群内确认**，按较早的 12/28 倒排 |
| 上传网盘并发送 | 组装后 zip / 文件夹 | 百度网盘永久链接 + 提取码；按老师要求口径发；留发送截图 |
| 可选：重录视频 | 需要新录时 | 现有 4:05 真实环境录屏可用；若重录以 SIL 演示，务必口播「SIL 仿真、规则基线、不是真实大模型」并保持 ≤5 分钟 |

## 六、口径与诚实边界（答辩必读）

- **REAL 结果**：3 场景 Ubuntu 真实闭环、13 张截图/71 页项目书、4:05 录屏来自 2026-11-19 口径（仓库 README / 项目书）。**本次 12-23 改造没有重跑 REAL**（本机 Docker 未启动、无模型密钥）。
- **本次实测**：`pytest -q` **417 passed**（约 43 秒，含 26 条 2.0 新测试）；`pytest backend/tests/test_sil.py` 10 passed；`ruff check .` 0 errors、`ruff format --check .` 通过；前端 lint/typecheck/build 通过；SIL 服务实跑，`/api/health` mode=SIL，六场景 RESOLVED；2.0 的告警/会诊/复盘/演练/护照均有独立测试与演示数据。
- **SIL 不是真实能力**：规则基线不调用大模型；SIL 只证明流程与门禁在仿真环境下可复现。文档、页面、演示库与口播均已明确标识。
- **历史数字**：6291 / 102 / 27 / 23 次影子试修 / 90.48% 保真度来自仓库静态文件与 2026-11-19 项目书；不宣称本次跑出，也不宣称统计显著。
- **未纳入本次改造**：`docs/项目书/content` 原 71 页文档未改写（比赛版新增内容在参赛说明书/需求规格/数据库说明/PPT 中）；原视频未重录。

## 七、目录速览

```
competition/
├── README.md                       ← 本文件
├── sources/                        ← 可编辑 Markdown 源文（01–06）
├── assets/                         ← ER 图、SIL 横幅、截图、四权分立图
├── deliverables/                   ← DOCX/PDF/PPTX 成品（见上表）
├── database/                       ← schema.sql、空库、数据字典、demo_data（SIL）、
├── ai/                             ← 智程 AI 使用记录 CSV 模板
└── build/                          ← docx_kit.py / build_docs.py / build_ppt.py / make_er.py / export_database.py / extract_toc.py / pages/*.json
```
