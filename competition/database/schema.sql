-- AIOps 故障诊断与处置验证平台 · SQLite schema
-- schema version: 5  (PRAGMA user_version)
-- 由 competition/build/export_database.py 从 SQLAlchemy 实际建出的库自动导出；请勿手改
-- 说明：SQLite 的 JSON 列以 TEXT 存储；布尔以 INTEGER 0/1 表示。
PRAGMA foreign_keys = ON;

CREATE TABLE incidents (
	id VARCHAR NOT NULL, 
	scenario_key VARCHAR NOT NULL, 
	mode VARCHAR NOT NULL, 
	status VARCHAR NOT NULL, 
	created_at VARCHAR NOT NULL, 
	updated_at VARCHAR NOT NULL, 
	finished_at VARCHAR, 
	detail JSON NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE request_receipts (
	"key" VARCHAR NOT NULL, 
	scope VARCHAR NOT NULL, 
	fingerprint VARCHAR NOT NULL, 
	response JSON NOT NULL, 
	PRIMARY KEY ("key")
);

CREATE TABLE evaluation_runs (
	id VARCHAR NOT NULL, 
	arm VARCHAR NOT NULL, 
	truth_scenario VARCHAR NOT NULL, 
	snapshot_hash VARCHAR NOT NULL, 
	evidence_json JSON NOT NULL, 
	diagnosis_json JSON NOT NULL, 
	correct INTEGER, 
	rejected INTEGER NOT NULL, 
	fault_present INTEGER, 
	model_calls INTEGER, 
	latency_ms INTEGER, 
	token_usage JSON, 
	created_at VARCHAR NOT NULL, 
	cohort VARCHAR NOT NULL, 
	recipe_id VARCHAR, 
	signature_json JSON, 
	score_json JSON, 
	PRIMARY KEY (id)
);

CREATE TABLE recipes (
	id VARCHAR NOT NULL, 
	canonical_hash VARCHAR NOT NULL, 
	body_json JSON NOT NULL, 
	signature_json JSON, 
	holdout INTEGER NOT NULL, 
	canonical_scene VARCHAR, 
	calibrated_at VARCHAR, 
	compiler_version INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (canonical_hash)
);

CREATE TABLE twin_trials (
	id VARCHAR NOT NULL, 
	incident_id VARCHAR, 
	evaluation_run_id VARCHAR, 
	recipe_id VARCHAR NOT NULL, 
	action_id VARCHAR NOT NULL, 
	before_json JSON NOT NULL, 
	after_json JSON NOT NULL, 
	skipped INTEGER NOT NULL, 
	elapsed_ms INTEGER NOT NULL, 
	created_at VARCHAR NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE twin_certificates (
	id VARCHAR NOT NULL, 
	incident_id VARCHAR NOT NULL, 
	trial_id VARCHAR, 
	predicted_json JSON NOT NULL, 
	observed_json JSON NOT NULL, 
	match_rate FLOAT, 
	created_at VARCHAR NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE evaluation_arms (
	id VARCHAR NOT NULL, 
	snapshot_hash VARCHAR NOT NULL, 
	model VARCHAR NOT NULL, 
	prompt_version VARCHAR NOT NULL, 
	max_tokens INTEGER, 
	timeout_s INTEGER, 
	arm VARCHAR NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE evaluation_lease (
	id INTEGER NOT NULL, 
	holder VARCHAR NOT NULL, 
	acquired_at VARCHAR NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE alert_rules (
	id VARCHAR NOT NULL, 
	name VARCHAR NOT NULL, 
	source VARCHAR NOT NULL, 
	service VARCHAR, 
	signal VARCHAR NOT NULL, 
	threshold FLOAT NOT NULL, 
	window_s INTEGER NOT NULL, 
	severity VARCHAR NOT NULL, 
	suggested_scene VARCHAR, 
	enabled INTEGER NOT NULL, 
	config_json JSON NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE alerts (
	id VARCHAR NOT NULL, 
	fingerprint VARCHAR NOT NULL, 
	rule_id VARCHAR, 
	source VARCHAR NOT NULL, 
	service VARCHAR, 
	title VARCHAR NOT NULL, 
	summary VARCHAR NOT NULL, 
	severity VARCHAR NOT NULL, 
	status VARCHAR NOT NULL, 
	count INTEGER NOT NULL, 
	first_seen_at VARCHAR NOT NULL, 
	last_seen_at VARCHAR NOT NULL, 
	resolved_at VARCHAR, 
	group_id VARCHAR, 
	labels_json JSON NOT NULL, 
	raw_json JSON NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE alert_groups (
	id VARCHAR NOT NULL, 
	group_key VARCHAR NOT NULL, 
	title VARCHAR NOT NULL, 
	service VARCHAR, 
	severity VARCHAR NOT NULL, 
	status VARCHAR NOT NULL, 
	alert_count INTEGER NOT NULL, 
	rule_count INTEGER NOT NULL, 
	first_seen_at VARCHAR NOT NULL, 
	last_seen_at VARCHAR NOT NULL, 
	suggested_scene VARCHAR, 
	incident_id VARCHAR, 
	summary VARCHAR NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE oncall_shifts (
	id VARCHAR NOT NULL, 
	role VARCHAR NOT NULL, 
	display_name VARCHAR NOT NULL, 
	starts_at VARCHAR NOT NULL, 
	ends_at VARCHAR NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE knowledge_docs (
	id VARCHAR NOT NULL, 
	slug VARCHAR NOT NULL, 
	kind VARCHAR NOT NULL, 
	title VARCHAR NOT NULL, 
	content VARCHAR NOT NULL, 
	version INTEGER NOT NULL, 
	status VARCHAR NOT NULL, 
	scope VARCHAR NOT NULL, 
	tags_json JSON NOT NULL, 
	source_ref VARCHAR NOT NULL, 
	sha256 VARCHAR NOT NULL, 
	created_at VARCHAR NOT NULL, 
	updated_at VARCHAR NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE knowledge_proposals (
	id VARCHAR NOT NULL, 
	incident_id VARCHAR NOT NULL, 
	postmortem_id VARCHAR NOT NULL, 
	kind VARCHAR NOT NULL, 
	target_doc_id VARCHAR, 
	title VARCHAR NOT NULL, 
	proposed_content VARCHAR NOT NULL, 
	rationale VARCHAR NOT NULL, 
	status VARCHAR NOT NULL, 
	created_at VARCHAR NOT NULL, 
	decided_at VARCHAR, 
	decided_by VARCHAR, 
	PRIMARY KEY (id)
);

CREATE TABLE drill_templates (
	id VARCHAR NOT NULL, 
	name VARCHAR NOT NULL, 
	description VARCHAR NOT NULL, 
	steps_json JSON NOT NULL, 
	builtin INTEGER NOT NULL, 
	created_at VARCHAR NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE drill_runs (
	id VARCHAR NOT NULL, 
	template_id VARCHAR, 
	name VARCHAR NOT NULL, 
	steps_json JSON NOT NULL, 
	status VARCHAR NOT NULL, 
	current_step INTEGER NOT NULL, 
	incident_ids_json JSON NOT NULL, 
	started_at VARCHAR, 
	finished_at VARCHAR, 
	score_json JSON, 
	error_json JSON, 
	created_at VARCHAR NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE audit_records (
	id VARCHAR NOT NULL, 
	incident_id VARCHAR, 
	kind VARCHAR NOT NULL, 
	created_at VARCHAR NOT NULL, 
	payload JSON NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(incident_id) REFERENCES incidents (id)
);

CREATE TABLE lab_lease (
	id INTEGER NOT NULL, 
	incident_id VARCHAR NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(incident_id) REFERENCES incidents (id)
);

CREATE TABLE incident_assignments (
	id VARCHAR NOT NULL, 
	incident_id VARCHAR NOT NULL, 
	assignee VARCHAR NOT NULL, 
	role VARCHAR NOT NULL, 
	state VARCHAR NOT NULL, 
	assigned_at VARCHAR NOT NULL, 
	acked_at VARCHAR, 
	escalated_at VARCHAR, 
	sla_due_at VARCHAR NOT NULL, 
	note VARCHAR NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(incident_id) REFERENCES incidents (id)
);

CREATE TABLE council_sessions (
	id VARCHAR NOT NULL, 
	incident_id VARCHAR NOT NULL, 
	snapshot_hash VARCHAR NOT NULL, 
	snapshot_json JSON NOT NULL, 
	status VARCHAR NOT NULL, 
	provider VARCHAR NOT NULL, 
	model VARCHAR NOT NULL, 
	roles_json JSON NOT NULL, 
	opinions_json JSON NOT NULL, 
	synthesis_json JSON, 
	verdict VARCHAR, 
	model_calls INTEGER NOT NULL, 
	latency_ms INTEGER, 
	token_usage_json JSON, 
	created_at VARCHAR NOT NULL, 
	finished_at VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(incident_id) REFERENCES incidents (id)
);

CREATE TABLE postmortems (
	id VARCHAR NOT NULL, 
	incident_id VARCHAR NOT NULL, 
	status VARCHAR NOT NULL, 
	source VARCHAR NOT NULL, 
	model VARCHAR NOT NULL, 
	payload_json JSON NOT NULL, 
	created_at VARCHAR NOT NULL, 
	updated_at VARCHAR NOT NULL, 
	published_at VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(incident_id) REFERENCES incidents (id)
);

CREATE TABLE evidence_passports (
	id VARCHAR NOT NULL, 
	incident_id VARCHAR NOT NULL, 
	record_count INTEGER NOT NULL, 
	root_hash VARCHAR NOT NULL, 
	manifest_sha256 VARCHAR NOT NULL, 
	manifest_json JSON NOT NULL, 
	created_at VARCHAR NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(incident_id) REFERENCES incidents (id)
);

CREATE VIRTUAL TABLE knowledge_fts USING fts5(doc_id UNINDEXED, title, body, tokenize='trigram');

CREATE INDEX ix_evaluation_runs_snapshot_hash ON evaluation_runs (snapshot_hash);

CREATE INDEX ix_evaluation_arms_snapshot_hash ON evaluation_arms (snapshot_hash);

CREATE INDEX ix_alerts_fingerprint ON alerts (fingerprint);

CREATE INDEX ix_alerts_group_id ON alerts (group_id);

CREATE INDEX ix_alert_groups_group_key ON alert_groups (group_key);

CREATE INDEX ix_knowledge_docs_slug ON knowledge_docs (slug);

CREATE INDEX ix_audit_records_incident_id ON audit_records (incident_id);

CREATE INDEX ix_incident_assignments_incident_id ON incident_assignments (incident_id);

CREATE INDEX ix_council_sessions_incident_id ON council_sessions (incident_id);

CREATE INDEX ix_postmortems_incident_id ON postmortems (incident_id);

CREATE INDEX ix_evidence_passports_incident_id ON evidence_passports (incident_id);

PRAGMA user_version = 5;
