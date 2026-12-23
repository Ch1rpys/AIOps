# 数据库数据字典（自动导出）

- `PRAGMA user_version = 5`（当前 schema 版本）
- 共 23 张表（含 FTS5 虚表 knowledge_fts，不含其 shadow 表）；由 `competition/build/export_database.py` 读取空 schema 库生成。
- 类型为 SQLite 声明类型；`JSON` 在 SQLite 中以 TEXT 存储，由应用层序列化。
- `row_count` 来自空 schema 库，全为 0（演示数据见 `demo_data/`）。

## 表清单

| 表 | 用途 | 列数 | 行数 |
| --- | --- | ---: | ---: |
| `incidents` | 工单主表：一次故障注入 ↔ 诊断 ↔ 审批 ↔ 执行 ↔ 复测的聚合根 | 8 | 0 |
| `request_receipts` | 写请求幂等回执：Idempotency-Key → 请求指纹 → 响应/待定 | 4 | 0 |
| `evaluation_runs` | 盲诊评测记录：每个实验臂一行，真值列与模型上下文隔离 | 17 | 0 |
| `recipes` | 故障编译器配方目录：规范哈希、原语、签名与 holdout 标记 | 8 | 0 |
| `twin_trials` | 影子世界试修记录：动作执行前后签名与耗时 | 10 | 0 |
| `twin_certificates` | 影子预测与真环境复测的逐探针对照证书 | 7 | 0 |
| `evaluation_arms` | 评测实验臂配置快照：模型、提示版本、超时与快照指纹 | 7 | 0 |
| `evaluation_lease` | 评测租约（单行）：与 lab_lease 互斥，避免评测与工作台并发注入 | 3 | 0 |
| `alert_rules` | 告警规则：场景强/辅助规则与噪声规则（均不直接动环境） | 11 | 0 |
| `alerts` | 告警明细：fingerprint 去重，同一指纹只累加 count | 16 | 0 |
| `alert_groups` | 告警风暴聚合组：OPEN / NOISE / LINKED；只有带场景的 OPEN 组能转工单 | 13 | 0 |
| `oncall_shifts` | 虚拟值班席位：primary / secondary / approver / commander（业务元数据，不是安全身份） | 5 | 0 |
| `knowledge_docs` | 组织记忆文档及历史版本：(slug, version) 唯一，ACTIVE / ARCHIVED | 13 | 0 |
| `knowledge_proposals` | Runbook 提案：PROPOSED → ACCEPTED/REJECTED；只有人工 accept 才建新版本 | 12 | 0 |
| `drill_templates` | GameDay 演练模板：白名单步骤 DSL（inject/alert_burst/wait_terminal/delay） | 6 | 0 |
| `drill_runs` | 演练运行记录：进度、关联工单、透明记分牌 score_json 与中止原因 | 12 | 0 |
| `audit_records` | 只追加审计流水：注入、证据、步骤、审批、执行、复测、报告事件 | 5 | 0 |
| `lab_lease` | 工作台实验租约（单行，主键恒为 1）：同一时刻只允许一个实验占用环境 | 2 | 0 |
| `incident_assignments` | 工单派单与 SLA：ASSIGNED → ACKED / ESCALATED；保留每次指派行 | 10 | 0 |
| `council_sessions` | 专家会诊会话：冻结证据快照、各角色结构化意见与总指挥合成 verdict | 16 | 0 |
| `postmortems` | 终态工单复盘：DRAFT/PUBLISHED；source=rule|ai 明示来源 | 9 | 0 |
| `evidence_passports` | 证据护照：审计链根哈希、manifest 哈希与完整 manifest（可选 HMAC） | 7 | 0 |
| `knowledge_fts` | FTS5 虚拟表（trigram）：doc_id/title/body；不可用时搜索走 LIKE+打分回退（shadow 表不导出） | 3 | 0 |

## `incidents`

工单主表：一次故障注入 ↔ 诊断 ↔ 审批 ↔ 执行 ↔ 复测的聚合根

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `scenario_key` | VARCHAR | 是 | — |  |  |
| `mode` | VARCHAR | 是 | — |  | REAL / SIL / TEST/MOCK；SIL 为软件在环演示，绝不混入真实口径 |
| `status` | VARCHAR | 是 | — |  | 状态机：CREATED→INJECTED→…→WAITING_APPROVAL→…→RESOLVED / FAILED / UNKNOWN / ERROR / BLOCKED / CANCELLED |
| `created_at` | VARCHAR | 是 | — |  |  |
| `updated_at` | VARCHAR | 是 | — |  |  |
| `finished_at` | VARCHAR | 否 | — |  |  |
| `detail` | JSON | 是 | — |  | JSON：基线、诊断、计划、plan_id、复测、复盘等投影所需明细 |

**索引**：`sqlite_autoindex_incidents_1` (id, UNIQUE)

## `request_receipts`

写请求幂等回执：Idempotency-Key → 请求指纹 → 响应/待定

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `key` | VARCHAR | 是 | — | 是 |  |
| `scope` | VARCHAR | 是 | — |  |  |
| `fingerprint` | VARCHAR | 是 | — |  | 同 key 不同请求体时返回 409 的判定依据 |
| `response` | JSON | 是 | — |  | 首次请求的响应或 pending / error；重放不重复执行 |

**索引**：`sqlite_autoindex_request_receipts_1` (key, UNIQUE)

## `evaluation_runs`

盲诊评测记录：每个实验臂一行，真值列与模型上下文隔离

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `arm` | VARCHAR | 是 | — |  | 实验臂：A 单次诊断 / B 多 Agent 复核 / C 视觉证据 / L 闭环 / R 影子搜索 / M 盲诊专家会诊 |
| `truth_scenario` | VARCHAR | 是 | — |  | 评测真值：默认接口不返回，只在评测视图/统计中使用 |
| `snapshot_hash` | VARCHAR | 是 | — |  | 同一文本证据快照的指纹；A/B/C 同指纹才可比 |
| `evidence_json` | JSON | 是 | — |  |  |
| `diagnosis_json` | JSON | 是 | — |  |  |
| `correct` | INTEGER | 否 | — |  |  |
| `rejected` | INTEGER | 是 | — |  | 因预算超限、契约违规等被剔除的标记（不混入正确率） |
| `fault_present` | INTEGER | 否 | — |  |  |
| `model_calls` | INTEGER | 否 | — |  |  |
| `latency_ms` | INTEGER | 否 | — |  |  |
| `token_usage` | JSON | 否 | — |  |  |
| `created_at` | VARCHAR | 是 | — |  |  |
| `cohort` | VARCHAR | 是 | — |  | standard / adversarial / abstain / unseen 分表，不混分母 |
| `recipe_id` | VARCHAR | 否 | — |  |  |
| `signature_json` | JSON | 否 | — |  |  |
| `score_json` | JSON | 否 | — |  |  |

**索引**：`ix_evaluation_runs_snapshot_hash` (snapshot_hash)；`sqlite_autoindex_evaluation_runs_1` (id, UNIQUE)

## `recipes`

故障编译器配方目录：规范哈希、原语、签名与 holdout 标记

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `canonical_hash` | VARCHAR | 是 | — |  | 配方规范 JSON 的内容哈希（唯一） |
| `body_json` | JSON | 是 | — |  | 配方标题、原语列表、可恢复/负例/投毒等主体字段 |
| `signature_json` | JSON | 否 | — |  | 校准后的失效探针签名；未见故障认证使用 |
| `holdout` | INTEGER | 是 | — |  | 1 = 冻结 holdout，只用于评测抽题 |
| `canonical_scene` | VARCHAR | 否 | — |  |  |
| `calibrated_at` | VARCHAR | 否 | — |  |  |
| `compiler_version` | INTEGER | 是 | — |  |  |

**索引**：`sqlite_autoindex_recipes_2` (canonical_hash, UNIQUE)；`sqlite_autoindex_recipes_1` (id, UNIQUE)

## `twin_trials`

影子世界试修记录：动作执行前后签名与耗时

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `incident_id` | VARCHAR | 否 | — |  | 逻辑关联 incidents.id（可为空：校准批次不挂在工单上） |
| `evaluation_run_id` | VARCHAR | 否 | — |  |  |
| `recipe_id` | VARCHAR | 是 | — |  | 逻辑关联 recipes.id（未声明数据库外键） |
| `action_id` | VARCHAR | 是 | — |  |  |
| `before_json` | JSON | 是 | — |  |  |
| `after_json` | JSON | 是 | — |  |  |
| `skipped` | INTEGER | 是 | — |  |  |
| `elapsed_ms` | INTEGER | 是 | — |  |  |
| `created_at` | VARCHAR | 是 | — |  |  |

**索引**：`sqlite_autoindex_twin_trials_1` (id, UNIQUE)

## `twin_certificates`

影子预测与真环境复测的逐探针对照证书

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `incident_id` | VARCHAR | 是 | — |  |  |
| `trial_id` | VARCHAR | 否 | — |  | 逻辑关联 twin_trials.id |
| `predicted_json` | JSON | 是 | — |  | 批准前影子给出的逐探针预测 |
| `observed_json` | JSON | 是 | — |  | 执行后真环境实际复测观测 |
| `match_rate` | FLOAT | 否 | — |  | 预测与观测一致比例（0–1，可空） |
| `created_at` | VARCHAR | 是 | — |  |  |

**索引**：`sqlite_autoindex_twin_certificates_1` (id, UNIQUE)

## `evaluation_arms`

评测实验臂配置快照：模型、提示版本、超时与快照指纹

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `snapshot_hash` | VARCHAR | 是 | — |  | 该臂配置对应的证据快照指纹（逻辑关联 evaluation_runs） |
| `model` | VARCHAR | 是 | — |  |  |
| `prompt_version` | VARCHAR | 是 | — |  |  |
| `max_tokens` | INTEGER | 否 | — |  |  |
| `timeout_s` | INTEGER | 否 | — |  |  |
| `arm` | VARCHAR | 是 | — |  |  |

**索引**：`ix_evaluation_arms_snapshot_hash` (snapshot_hash)；`sqlite_autoindex_evaluation_arms_1` (id, UNIQUE)

## `evaluation_lease`

评测租约（单行）：与 lab_lease 互斥，避免评测与工作台并发注入

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | INTEGER | 是 | — | 是 |  |
| `holder` | VARCHAR | 是 | — |  | 评测持有者标识；超过 TTL 视为陈旧租约 |
| `acquired_at` | VARCHAR | 是 | — |  |  |

## `alert_rules`

告警规则：场景强/辅助规则与噪声规则（均不直接动环境）

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `name` | VARCHAR | 是 | — |  |  |
| `source` | VARCHAR | 是 | — |  |  |
| `service` | VARCHAR | 否 | — |  |  |
| `signal` | VARCHAR | 是 | — |  |  |
| `threshold` | FLOAT | 是 | — |  |  |
| `window_s` | INTEGER | 是 | — |  |  |
| `severity` | VARCHAR | 是 | — |  |  |
| `suggested_scene` | VARCHAR | 否 | — |  |  |
| `enabled` | INTEGER | 是 | — |  |  |
| `config_json` | JSON | 是 | — |  |  |

**索引**：`sqlite_autoindex_alert_rules_1` (id, UNIQUE)

## `alerts`

告警明细：fingerprint 去重，同一指纹只累加 count

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `fingerprint` | VARCHAR | 是 | — |  | 去重指纹：相同指纹只累加 count，不新增行 |
| `rule_id` | VARCHAR | 否 | — |  |  |
| `source` | VARCHAR | 是 | — |  |  |
| `service` | VARCHAR | 否 | — |  |  |
| `title` | VARCHAR | 是 | — |  |  |
| `summary` | VARCHAR | 是 | — |  |  |
| `severity` | VARCHAR | 是 | — |  |  |
| `status` | VARCHAR | 是 | — |  |  |
| `count` | INTEGER | 是 | — |  |  |
| `first_seen_at` | VARCHAR | 是 | — |  |  |
| `last_seen_at` | VARCHAR | 是 | — |  |  |
| `resolved_at` | VARCHAR | 否 | — |  |  |
| `group_id` | VARCHAR | 否 | — |  |  |
| `labels_json` | JSON | 是 | — |  |  |
| `raw_json` | JSON | 是 | — |  |  |

**索引**：`ix_alerts_group_id` (group_id)；`ix_alerts_fingerprint` (fingerprint)；`sqlite_autoindex_alerts_1` (id, UNIQUE)

## `alert_groups`

告警风暴聚合组：OPEN / NOISE / LINKED；只有带场景的 OPEN 组能转工单

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `group_key` | VARCHAR | 是 | — |  |  |
| `title` | VARCHAR | 是 | — |  |  |
| `service` | VARCHAR | 否 | — |  |  |
| `severity` | VARCHAR | 是 | — |  |  |
| `status` | VARCHAR | 是 | — |  | OPEN / NOISE / LINKED；NOISE 或没有 suggested_scene 的组不能转工单 |
| `alert_count` | INTEGER | 是 | — |  |  |
| `rule_count` | INTEGER | 是 | — |  |  |
| `first_seen_at` | VARCHAR | 是 | — |  |  |
| `last_seen_at` | VARCHAR | 是 | — |  |  |
| `suggested_scene` | VARCHAR | 否 | — |  |  |
| `incident_id` | VARCHAR | 否 | — |  |  |
| `summary` | VARCHAR | 是 | — |  |  |

**索引**：`ix_alert_groups_group_key` (group_key)；`sqlite_autoindex_alert_groups_1` (id, UNIQUE)

## `oncall_shifts`

虚拟值班席位：primary / secondary / approver / commander（业务元数据，不是安全身份）

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `role` | VARCHAR | 是 | — |  |  |
| `display_name` | VARCHAR | 是 | — |  |  |
| `starts_at` | VARCHAR | 是 | — |  |  |
| `ends_at` | VARCHAR | 是 | — |  |  |

**索引**：`sqlite_autoindex_oncall_shifts_1` (id, UNIQUE)

## `knowledge_docs`

组织记忆文档及历史版本：(slug, version) 唯一，ACTIVE / ARCHIVED

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `slug` | VARCHAR | 是 | — |  |  |
| `kind` | VARCHAR | 是 | — |  |  |
| `title` | VARCHAR | 是 | — |  |  |
| `content` | VARCHAR | 是 | — |  |  |
| `version` | INTEGER | 是 | — |  |  |
| `status` | VARCHAR | 是 | — |  | ACTIVE / ARCHIVED；插入新版本时旧 ACTIVE 自动归档 |
| `scope` | VARCHAR | 是 | — |  |  |
| `tags_json` | JSON | 是 | — |  |  |
| `source_ref` | VARCHAR | 是 | — |  |  |
| `sha256` | VARCHAR | 是 | — |  |  |
| `created_at` | VARCHAR | 是 | — |  |  |
| `updated_at` | VARCHAR | 是 | — |  |  |

**索引**：`ix_knowledge_docs_slug` (slug)；`sqlite_autoindex_knowledge_docs_1` (id, UNIQUE)

## `knowledge_proposals`

Runbook 提案：PROPOSED → ACCEPTED/REJECTED；只有人工 accept 才建新版本

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `incident_id` | VARCHAR | 是 | — |  |  |
| `postmortem_id` | VARCHAR | 是 | — |  |  |
| `kind` | VARCHAR | 是 | — |  |  |
| `target_doc_id` | VARCHAR | 否 | — |  |  |
| `title` | VARCHAR | 是 | — |  |  |
| `proposed_content` | VARCHAR | 是 | — |  |  |
| `rationale` | VARCHAR | 是 | — |  |  |
| `status` | VARCHAR | 是 | — |  | PROPOSED / ACCEPTED / REJECTED；只有人工 accept 才新建 Runbook 版本 |
| `created_at` | VARCHAR | 是 | — |  |  |
| `decided_at` | VARCHAR | 否 | — |  |  |
| `decided_by` | VARCHAR | 否 | — |  |  |

**索引**：`sqlite_autoindex_knowledge_proposals_1` (id, UNIQUE)

## `drill_templates`

GameDay 演练模板：白名单步骤 DSL（inject/alert_burst/wait_terminal/delay）

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `name` | VARCHAR | 是 | — |  |  |
| `description` | VARCHAR | 是 | — |  |  |
| `steps_json` | JSON | 是 | — |  |  |
| `builtin` | INTEGER | 是 | — |  |  |
| `created_at` | VARCHAR | 是 | — |  |  |

**索引**：`sqlite_autoindex_drill_templates_1` (id, UNIQUE)

## `drill_runs`

演练运行记录：进度、关联工单、透明记分牌 score_json 与中止原因

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `template_id` | VARCHAR | 否 | — |  |  |
| `name` | VARCHAR | 是 | — |  |  |
| `steps_json` | JSON | 是 | — |  |  |
| `status` | VARCHAR | 是 | — |  | RUNNING / WAITING_APPROVAL / PAUSED / COMPLETED / ABORTED / INTERRUPTED |
| `current_step` | INTEGER | 是 | — |  |  |
| `incident_ids_json` | JSON | 是 | — |  |  |
| `started_at` | VARCHAR | 否 | — |  |  |
| `finished_at` | VARCHAR | 否 | — |  |  |
| `score_json` | JSON | 否 | — |  | 只含审计可计算的通过率、MTTA、MTTR、轮次与逐工单明细；不造综合分 |
| `error_json` | JSON | 否 | — |  |  |
| `created_at` | VARCHAR | 是 | — |  |  |

**索引**：`sqlite_autoindex_drill_runs_1` (id, UNIQUE)

## `audit_records`

只追加审计流水：注入、证据、步骤、审批、执行、复测、报告事件

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `incident_id` | VARCHAR | 否 | — |  |  |
| `kind` | VARCHAR | 是 | — |  |  |
| `created_at` | VARCHAR | 是 | — |  |  |
| `payload` | JSON | 是 | — |  | JSON：事件载荷；按 rowid 排序即审计时间线，记录不可更新 |

**外键**：`incident_id` → `incidents.id`

**索引**：`ix_audit_records_incident_id` (incident_id)；`sqlite_autoindex_audit_records_1` (id, UNIQUE)

## `lab_lease`

工作台实验租约（单行，主键恒为 1）：同一时刻只允许一个实验占用环境

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | INTEGER | 是 | — | 是 |  |
| `incident_id` | VARCHAR | 是 | — |  | 被实验锁定的工单 ID；置空/删除行即释放 |

**外键**：`incident_id` → `incidents.id`

## `incident_assignments`

工单派单与 SLA：ASSIGNED → ACKED / ESCALATED；保留每次指派行

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `incident_id` | VARCHAR | 是 | — |  |  |
| `assignee` | VARCHAR | 是 | — |  |  |
| `role` | VARCHAR | 是 | — |  |  |
| `state` | VARCHAR | 是 | — |  | ASSIGNED / ACKED / ESCALATED；每次升级新增一行 owner |
| `assigned_at` | VARCHAR | 是 | — |  |  |
| `acked_at` | VARCHAR | 否 | — |  |  |
| `escalated_at` | VARCHAR | 否 | — |  |  |
| `sla_due_at` | VARCHAR | 是 | — |  |  |
| `note` | VARCHAR | 是 | — |  |  |

**外键**：`incident_id` → `incidents.id`

**索引**：`ix_incident_assignments_incident_id` (incident_id)；`sqlite_autoindex_incident_assignments_1` (id, UNIQUE)

## `council_sessions`

专家会诊会话：冻结证据快照、各角色结构化意见与总指挥合成 verdict

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `incident_id` | VARCHAR | 是 | — |  |  |
| `snapshot_hash` | VARCHAR | 是 | — |  |  |
| `snapshot_json` | JSON | 是 | — |  | 冻结的证据与初步诊断上下文；模型只能看这份快照 |
| `status` | VARCHAR | 是 | — |  |  |
| `provider` | VARCHAR | 是 | — |  |  |
| `model` | VARCHAR | 是 | — |  |  |
| `roles_json` | JSON | 是 | — |  |  |
| `opinions_json` | JSON | 是 | — |  |  |
| `synthesis_json` | JSON | 否 | — |  |  |
| `verdict` | VARCHAR | 否 | — |  | agree / disagree / split；disagree 且共识根因与诊断冲突时审批需显式确认异议 |
| `model_calls` | INTEGER | 是 | — |  |  |
| `latency_ms` | INTEGER | 否 | — |  |  |
| `token_usage_json` | JSON | 否 | — |  |  |
| `created_at` | VARCHAR | 是 | — |  |  |
| `finished_at` | VARCHAR | 否 | — |  |  |

**外键**：`incident_id` → `incidents.id`

**索引**：`ix_council_sessions_incident_id` (incident_id)；`sqlite_autoindex_council_sessions_1` (id, UNIQUE)

## `postmortems`

终态工单复盘：DRAFT/PUBLISHED；source=rule|ai 明示来源

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `incident_id` | VARCHAR | 是 | — |  |  |
| `status` | VARCHAR | 是 | — |  |  |
| `source` | VARCHAR | 是 | — |  |  |
| `model` | VARCHAR | 是 | — |  |  |
| `payload_json` | JSON | 是 | — |  |  |
| `created_at` | VARCHAR | 是 | — |  |  |
| `updated_at` | VARCHAR | 是 | — |  |  |
| `published_at` | VARCHAR | 否 | — |  |  |

**外键**：`incident_id` → `incidents.id`

**索引**：`ix_postmortems_incident_id` (incident_id)；`sqlite_autoindex_postmortems_1` (id, UNIQUE)

## `evidence_passports`

证据护照：审计链根哈希、manifest 哈希与完整 manifest（可选 HMAC）

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `id` | VARCHAR | 是 | — | 是 |  |
| `incident_id` | VARCHAR | 是 | — |  |  |
| `record_count` | INTEGER | 是 | — |  |  |
| `root_hash` | VARCHAR | 是 | — |  | 按 audit_records rowid 逐条 canonical JSON SHA-256 链接的末端哈希 |
| `manifest_sha256` | VARCHAR | 是 | — |  |  |
| `manifest_json` | JSON | 是 | — |  |  |
| `created_at` | VARCHAR | 是 | — |  |  |

**外键**：`incident_id` → `incidents.id`

**索引**：`ix_evidence_passports_incident_id` (incident_id)；`sqlite_autoindex_evidence_passports_1` (id, UNIQUE)

## `knowledge_fts`

FTS5 虚拟表（trigram）：doc_id/title/body；不可用时搜索走 LIKE+打分回退（shadow 表不导出）

| 列 | 类型 | 非空 | 默认 | 主键 | 说明 |
| --- | --- | :---: | --- | :---: | --- |
| `doc_id` | — | 否 | — |  |  |
| `title` | — | 否 | — |  |  |
| `body` | — | 否 | — |  |  |
