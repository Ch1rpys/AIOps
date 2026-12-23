# 答辩 PPT · 学术规范版（academic-ppt-ops 生成）

本目录是按 `academic-ppt-ops` 技能工作流生成的**学术答辩版** PPT（`theme: academic_blue`，`scenario: defense`），
与 `competition/deliverables/…_答辩.pptx`（视觉叙事版，21 页）互为备份；两版的事实口径一致，讲的内容相同，只是版式与页序不同。

## 文件

| 文件 | 说明 |
| --- | --- |
| `outline.md` | 唯一可编辑源（YAML front matter + 24 个页型小节 + 每页 notes）；改它再重建 |
| `out/academic-defense.pptx` | 原生可编辑 PPTX，24 页（21 页正文 + 3 页备用），16:9 |
| `out/academic-defense.pdf` | 同一份的 PDF 渲染（LibreOffice） |
| `out/qa_content.json` / `out/qa_layout.json` / `out/qa_report.json` | 三层 QA：内容层 / 布局层 / 汇总 + 人工目检记录 |
| `out/page_map.md` | 24 页的页码—页型—标题对照 |
| `out/render/contact_sheet.png` + `p-01..24.png` | 全页渲染拼图与单页 PNG（目检用） |
| `out/academic-defense.build_log.json` | 构建日志（每页 warnings / theme） |
| `shot-*.png` | 复制进来的截图资产（真实环境、SIL 模式） |

最终副本同时放在 `../deliverables/AIOps故障诊断与处置验证平台_答辩_学术版.pptx` 与 `.pdf`。

## QA 结果（2026-12-23）

- **qa_content**：0 error；2 条 warn（均为 F1「答辩骨架建议 result_* 各 4 页以上」；本短答辩共 3 张 result_image + 1 张 result_chart，有意压缩）。
- **qa_layout**：**0 error**；4 条 warn 逐条确认接受：
  - R09 p2（目录页 5 个条目的圆+文字共 12 个元素）——模板固有；
  - R09 p5（六步流程 6×名称/说明 + 标题/页码/注 = 15 个元素）——模板固有；
  - R10 p5（流程框文字内边距导致 0.08in 偏差）——目检正常；
  - R09 p17（讨论页 3 栏标题+要点 8 个元素）——模板固有。
- **视觉目检**：全 24 页渲染为 PNG 并看 contact_sheet；第 5/12/13/16/17 页以 110dpi 复核（第 12 页为新增 2.0 页），无截断、无非预期重叠；流程图换行已调整（步骤名 ≤4 字、说明 ≤5 字）。
- **备注**：逐页都有 notes，无骨架占位；总计 2196 字 ≈ 9.2 分钟（含备份页）。因是 5 分钟短答辩，单页备注短于 180–260 字/页的 20 分钟答辩模板标准，属预期差异。
- **标题与正文**：26pt 标题、18pt 正文、12/14pt 仅用于来源/轴标/流程说明（符合 R01/R03）。

## 页序（21 正文 + 3 备用）

| 页 | 页型 | 标题 |
| ---: | --- | --- |
| 1 | cover | AIOps 故障诊断与处置验证平台 |
| 2 | toc | 目录 |
| 3 | background | 运维现场两难：不敢让 AI 直接修，只写总结又不够 |
| 4 | two_col | 选题：谁用、原来怎么做、现在怎么做 |
| 5 | framework | 一次 MySQL 故障：六步闭环，每一步都有门禁 |
| 6 | method | 四权分立：判断、批准、执行、判决，彼此不越界 |
| 7 | method | 证据约束的诊断：根因必须引用证据，输出必须过契约 |
| 8 | method | 白名单内的规划：模型只选编号，执行前还要过四道门 |
| 9 | method | 独立复测：谁来宣布“好了”？不是模型，是探针 |
| 10 | method | 深度：影子世界、故障编译器与盲诊评测 |
| 11 | method | SIL 软件在环：没有 Docker 和密钥，也能诚实演示 |
| 12 | method | AIOps 2.0：从单工单闭环到全链路应急指挥 |
| 13 | result_image | 真实工单停在等待审批，批准前环境零副作用 |
| 14 | result_image | 修复对比：同轮双探针 PASS 才算恢复，失败也保留 |
| 15 | result_image | SIL 模式实拍：同一套状态机，口径写在最显眼处 |
| 16 | result_chart | 测试覆盖：动作目录 64 条、场景 56 条，417 项全部通过 |
| 17 | table_page | 交付与验证：每条比赛要求都有可核对的证据 |
| 18 | discussion | 讨论：这套闭环为什么成立，边界又在哪里 |
| 19 | conclusion | 结论：把处置做成可执行、可审计、可证伪的实验 |
| 20 | limitation | 边界与下一步：先把闭环做可信，再把场景做大 |
| 21 | thanks | 谢谢各位评委，欢迎提问 |
| 22 | backup | 备份：评分维度与证据索引 |
| 23 | backup | 备份：核心 10 表 + 2.0 的 12 表 + FTS，证据只追加，真值单独存 |
| 24 | backup | 备份：现场演示的三手准备与常见故障 |


> `04_答辩讲稿与预设问答` 的页码对应的是**视觉叙事版**（21 页，17 正文 + 4 备用）；讲学术版时用本表或 `out/page_map.md` 对照即可。新增第 12 页「AIOps 2.0：从单工单闭环到全链路应急指挥」。

## 重建命令（仓库根目录）

```bash
SK=/Users/ch1rpy/.dsh/skills/academic-ppt-ops
PY=/Users/ch1rpy/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3
D=competition/academic-ppt/out/academic-defense.pptx
BL=competition/academic-ppt/out/academic-defense.build_log.json

$PY "$SK/scripts/build_deck.py" competition/academic-ppt/outline.md -o "$D"
$PY "$SK/scripts/qa_content.py" "$D" --build-log "$BL" --outline competition/academic-ppt/outline.md -o competition/academic-ppt/out/qa_content.json
$PY "$SK/scripts/qa_layout.py"  "$D" --build-log "$BL" --outline competition/academic-ppt/outline.md -o competition/academic-ppt/out/qa_layout.json
# 用 DSH 的 document_convert 转 PDF，再 pdftoppm 渲染目检（见 out/render/）
```

## 说明

- 封面写 `AIOps 项目组`（没有写占位姓名，以免触发 R07 占位词 error）。要加真实姓名，改 `outline.md` 的 cover `presenter` 后重建即可。
- 图表数据来自真实本地运行：`pytest -q` → 417 passed；`pytest --collect-only -q` 统计出前 6 个测试文件的条目数 64/56/32/30/29/18。来源行已标日期与命令。
- 历史口径数字（6291/102/27、23 次/90.48%、三场景 REAL 闭环）均注明来自仓库与 2026-11-19 项目书记录；本次未重跑 REAL。
- 该版与视觉版的取舍：本版是“教授式答辩”版（克制、表格/流程图多、每页字少）；视觉版更偏产品发布感（四权分立卡片、深色封面、截图大图）。提交时可任选一版或两版都带。
