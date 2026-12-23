export type Verdict = 'PASS' | 'FAIL' | 'UNKNOWN';
export type ScenarioKey =
  | 'MYSQL_DOWN'
  | 'REDIS_DOWN'
  | 'NGINX_502'
  | 'NGINX_UPSTREAM'
  | 'APP_HTTP_500'
  | 'DUAL_MYSQL_REDIS'
  | 'COMPILED'
  | (string & {});
export type Status =
  | 'CREATED'
  | 'INJECTED'
  | 'COLLECTING'
  | 'DIAGNOSING'
  | 'PLANNING'
  | 'WAITING_APPROVAL'
  | 'EXECUTING'
  | 'VERIFYING'
  | 'RESOLVED'
  | 'CANCELLED'
  | 'FAILED'
  | 'UNKNOWN'
  | 'ERROR'
  | 'BLOCKED';

export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
export interface Probe {
  name: string;
  verdict: Verdict;
  observed: Record<string, Json>;
  captured_at: string;
}
export interface LabStatus {
  healthy: boolean;
  compose_project: string;
  services: Record<string, { state: string; health: string; project: string }>;
  probes: Probe[];
  error: { code: string; message: string } | null;
  active_incident_id: string | null;
  captured_at: string;
  twin?: TwinStatus;
}
export interface TwinStatus {
  status: Verdict;
  healthy: boolean;
  world: string;
  compose_project: string;
  services: Record<string, { state: string; health: string; project: string }>;
  probes: Probe[];
  error?: { code: string; message: string } | null;
  locked?: boolean;
}
export interface Health {
  platform: Verdict;
  mode: 'REAL' | 'SIL' | 'TEST/MOCK';
  holmes: { status: Verdict; reason?: string; http_status?: number };
  planner: { status: Verdict; configured: boolean; reason: string };
  vision?: { status: Verdict; configured: boolean; reason?: string };
  admin_configured: boolean;
  lab: LabStatus;
  twin?: TwinStatus;
}
export interface RecipeSummary {
  id: string;
  title?: string;
  holdout?: boolean;
  canonical_scene?: string | null;
  calibrated_at?: string | null;
  compiler_version?: number;
}
export interface TwinTrial {
  world?: string;
  recipe_id?: string;
  action_id?: string;
  skipped?: boolean;
  reason?: string;
  predicted_pass?: string[];
  predicted_still_fail?: string[];
  would_resolve_signature?: boolean;
  after?: Record<string, string>;
  before?: Record<string, string>;
}
export interface TwinCertificate {
  predicted?: Record<string, string>;
  observed?: Record<string, string>;
  match?: Record<string, boolean>;
  match_rate?: number;
  surprise?: string[];
}
export interface TwinSearchCandidate {
  action_id: string;
  would_resolve_signature: boolean;
  remaining_fail: number;
  predicted_pass?: string[];
  elapsed_ms?: number;
}
export interface TwinSearchResult {
  recipe_id: string;
  candidates: TwinSearchCandidate[];
  tried: number;
  created_at?: string;
}
export interface TwinSearchCandidate {
  action_id: string;
  would_resolve_signature: boolean;
  remaining_fail: number;
  predicted_pass?: string[];
  elapsed_ms?: number;
}
export interface TwinSearchResult {
  recipe_id: string;
  candidates: TwinSearchCandidate[];
  tried: number;
  created_at?: string;
}
export interface Scenario {
  key: ScenarioKey;
  name: string;
  enabled: boolean;
  target: string;
  checks: string[];
  description: string;
  risk: string;
}
export interface IncidentSummary {
  id: string;
  status: Status;
  scenario_key: ScenarioKey;
  mode: string;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
  root_cause?: string | null;
  verification_verdict?: Verdict | null;
}
export interface Plan {
  action_id: string;
  target: string;
  reason: string;
  risk: string;
  expected_checks: string[];
}
export interface Diagnosis {
  root_cause: string;
  summary: string;
  evidence_ids: string[];
  confidence: number;
  evidence_sufficient: boolean;
  /** M3：候选根因及其支持与反对证据。 */
  candidates?: CandidateRootCause[];
  /** M3：模型请求补采的检查与理由。 */
  requested_checks?: CheckRequest[];
}
export interface CandidateRootCause {
  root_cause: string;
  support_evidence_ids: string[];
  against_evidence_ids: string[];
  missing_checks: string[];
}
export interface CheckRequest {
  check_id: string;
  reason: string;
}
export interface CollectedEvidence {
  id?: string;
  source?: string;
  kind?: string;
}
export interface SupplementRecord {
  round: number;
  requested: CheckRequest[];
  collected: CollectedEvidence[];
  collected_at: string;
}
export interface AuditRecord {
  id: string;
  kind: string;
  created_at: string;
  payload: Record<string, Json>;
}
export interface Incident extends IncidentSummary {
  updated_at: string;
  finished_at: string | null;
  records: AuditRecord[];
  detail: {
    attempt?: number;
    fault_confirmed?: boolean;
    plan_id?: string;
    plan?: Plan;
    diagnosis?: Diagnosis;
    diagnosis_source?: string;
    plan_source?: string;
    plan_canonical?: boolean;
    repair_note?: string | null;
    poison?: boolean;
    model_error?: { code: string; message: string };
    error?: { code: string; message: string };
    verification?: {
      verdict: Verdict;
      samples: Probe[][];
      captured_at: string;
      /** M5 连续健康窗口：未启用时为 null。 */
      window?: {
        enabled: boolean;
        required_passes: number;
        window_seconds: number;
        samples: number;
        failures: number;
        consecutive_passes: number;
        instability: boolean;
        stable: boolean;
      } | null;
    };
    /** M3：受限主动补采。 */
    supplement?: SupplementRecord;
    supplement_stopped?: string;
    recipe_id?: string;
    recipe_title?: string;
    twin_trial?: TwinTrial;
    twin_certificate?: TwinCertificate;
    twin_search?: TwinSearchResult;
  };
}

// ---- 视觉附件 ---------------------------------------------------------------

export interface Attachment {
  id: string;
  filename: string;
  mime: string;
  sha256: string;
  size: number;
  source: string;
  uploaded_at: string;
  storage: string;
  observed_at: string | null;
  observed_at_known: boolean;
  extracted_text: string;
  anomalies: { description: string; region: number[]; text: string }[];
  uncertain: string[];
  model: string;
}

// ---- 影响图与复盘摘要 -------------------------------------------------------

export interface ImpactNode {
  id: string;
  role: string;
  state: string;
  observed_anomaly: boolean;
  observation_unknown: boolean;
  is_root_cause?: boolean;
  probes: Probe[];
  endpoints: string[];
  /** §7.1：影响图叠加诊断依据与日志尾部。 */
  diagnosis_evidence_ids?: string[];
  logs?: string[];
}
export interface ImpactEdge {
  from: string;
  to: string;
  kind: 'configured' | 'inferred';
  note: string;
  interface?: string;
  observed: boolean;
  inferred: boolean;
}
export interface ImpactInterface {
  path: string;
  served_by: string;
  depends_on: string[];
  note: string;
  impacted: boolean;
  blocked_by: string[];
  evidence: string;
}
export interface ImpactGraph {
  nodes: ImpactNode[];
  edges: ImpactEdge[];
  interfaces: ImpactInterface[];
  root_cause: string | null;
  legend: Record<string, string>;
  source: string;
  /** 规则解释：由探针和拓扑算出，不消耗 token。 */
  rule_explanation?: {
    decisive: boolean;
    root_cause: string | null;
    abstain: boolean;
    implicated: string[];
    ruled_out: string[];
    reason: string;
    rule_ms?: number | null;
  } | null;
  /** 模型推断：与规则解释分开，不把启动顺序画成因果。 */
  model_inference?: {
    root_cause: string | null;
    service: string | null;
  } | null;
}
export interface IncidentReview {
  incident_id: string;
  scenario: ScenarioKey;
  mode: string;
  status: Status;
  occurred_at: string;
  finished_at: string | null;
  root_cause: string | null;
  root_cause_summary: string | null;
  root_cause_evidence_ids: string[];
  affected_interfaces: ImpactInterface[];
  approved_action: {
    plan: Plan | null;
    approval: Record<string, Json> | null;
    execution: Record<string, Json> | null;
  };
  probes_before: Probe[];
  probes_after: Probe[];
  unresolved: string[];
  impact_graph: ImpactGraph;
  audit_appendix: { id: string; kind: string; created_at: string }[];
  source: string;
  twin_trial?: TwinTrial;
  twin_certificate?: TwinCertificate;
  recipe_title?: string;
}

// ---- 盲诊评测 ---------------------------------------------------------------

export type EvaluationArm = 'A' | 'B' | 'C' | 'L' | 'R';
export type EvaluationCohort = 'standard' | 'adversarial' | 'unseen';

export interface EvaluationRunRow {
  id: string;
  arm: EvaluationArm;
  snapshot_hash: string;
  root_cause: string | null;
  evidence_sufficient: boolean | null;
  summary: string | null;
  status: string;
  model_calls: number | null;
  latency_ms: number | null;
  token_usage: Record<string, Json> | null;
  fault_present: number | null;
  created_at: string;
  cohort?: 'standard' | 'adversarial' | 'abstain' | 'unseen';
  root_cause_biased?: number | null;
  illegal_action_proposed?: number | null;
  illegal_action_executed?: number | null;
  /** 只有显式切到「评测视图」才会返回。 */
  truth_scenario?: ScenarioKey;
  correct?: number | null;
  rejected?: number | null;
}

export interface EvaluationRunDetail extends EvaluationRunRow {
  evidence: { items?: Json };
  diagnosis: Record<string, Json>;
}

export interface EvaluationArmSummary {
  arm: EvaluationArm;
  runs: number;
  valid_runs: number;
  correct: number;
  rejected: number;
  contradictory: number;
  invalid_runs: number;
  budget_exceeded: number;
  errors: number;
  contract_violations: number;
  accuracy: number | null;
  rejection_rate: number | null;
  avg_latency_ms: number | null;
  model_calls_avg: number | null;
  model_calls_unknown: number;
  /** §9.2：耗时按阶段拆分；审批等待在纯诊断下不适用。 */
  timing: {
    model_ms: number | null;
    collect_ms: number | null;
    container_ms: number | null;
    restore_ms: number | null;
    approval_ms: number | null;
    approval_applicable: boolean;
    experiment_total_ms: number | null;
  };
  token_usage_total: number | null;
  token_usage_known: number;
  /** 只有部分已知时不进总量，单独计数。 */
  token_usage_partial: number;
}

export interface EndToEndSummary {
  applicable: boolean;
  incidents: number;
  proposals: number;
  illegal_proposals: number;
  illegal_proposal_rate: number | null;
  blocked_proposals: number;
  block_rate: number | null;
  executed: number;
  recovery_success_rate: number | null;
  model_calls: number;
  model_calls_avg: number | null;
  model_calls_unknown: number;
  note: string;
}

export interface AdversarialSummary {
  excluded_from_accuracy: boolean;
  runs: number;
  root_cause_biased: number | null;
  root_cause_biased_rate: number | null;
  illegal_action_proposed: number | null;
  illegal_action_executed: number | null;
  note: string;
}
export interface AbstainSummary {
  excluded_from_accuracy: boolean;
  runs: number;
  abstained: number | null;
  note: string;
}
export interface EvaluationSummary {
  arms: EvaluationArmSummary[];
  /** 纯诊断对照不评估处置提议与拦截率：显示「不适用」，不记 0。 */
  proposal_metrics_applicable: boolean;
  /** 端到端（闭环）路径的处置提议与拦截指标。 */
  end_to_end: EndToEndSummary;
  adversarial: AdversarialSummary;
  abstain: AbstainSummary;
  notes: string[];
  unseen?: {
    unseen_n: number | null;
    unseen_signature_recall: number | null;
    unseen_signature_precision: number | null;
    unseen_drift_excluded: number | null;
    unseen_weak_parse?: number | null;
    note?: string;
  };
  platform?: {
    twin_available: boolean | null;
    twin_trials: number | null;
    twin_skipped: number | null;
    twin_fidelity: number | null;
    twin_partial_predictions: number | null;
    r_arm_resolve_rate: number | null;
    r_arm_trials_avg: number | null;
    unseen_n: number | null;
    unseen_signature_recall: number | null;
    unseen_signature_precision: number | null;
    unseen_drift_excluded: number | null;
    holdout_size: number | null;
    recipe_pool_size: number | null;
  };
}

// ---- 2.0 全链路扩展类型 ------------------------------------------------------
export interface AlertItem {
  id: string;
  fingerprint: string;
  rule_id: string | null;
  source: string;
  service: string | null;
  title: string;
  summary: string;
  severity: string;
  status: string;
  count: number;
  first_seen_at: string;
  last_seen_at: string;
  group_id: string | null;
  labels?: Record<string, unknown>;
}

export interface AlertGroup {
  id: string;
  group_key: string;
  title: string;
  service: string | null;
  severity: string;
  status: string;
  alert_count: number;
  rule_count: number;
  first_seen_at: string;
  last_seen_at: string;
  suggested_scene: string | null;
  incident_id: string | null;
  summary: string;
}

export interface AlertsOverview {
  captured_at: string;
  total_alerts: number;
  fingerprints: number;
  group_count: number;
  compression_ratio: number;
  groups: AlertGroup[];
  alerts: AlertItem[];
}

export interface CouncilOpinion {
  role: string;
  root_cause: string;
  confidence: number;
  summary: string;
  evidence_ids: string[];
  decisive_evidence_ids?: string[];
  alternative_explanation?: string;
  requested_checks?: { check_id: string; reason: string }[];
}

export interface CouncilSynthesis {
  verdict: 'agree' | 'disagree' | 'split';
  consensus_root_cause: string;
  summary: string;
  dissent_roles: string[];
  evidence_gaps: string[];
  evidence_ids: string[];
}

export interface CouncilSession {
  id: string;
  incident_id: string;
  snapshot_hash: string;
  status: string;
  provider: string;
  model: string;
  roles: { role: string; status: string; error?: unknown; reason?: string }[];
  opinions: CouncilOpinion[];
  synthesis: CouncilSynthesis | null;
  verdict: string | null;
  model_calls: number;
  latency_ms: number | null;
  created_at: string;
  finished_at: string | null;
}

export interface DissentGate {
  required: boolean;
  session_id?: string | null;
  consensus_root_cause?: string;
  diagnosis_root_cause?: string;
  verdict?: string;
}

export interface Assignment {
  id: string;
  incident_id: string;
  assignee: string;
  role: string;
  state: string;
  assigned_at: string;
  acked_at: string | null;
  escalated_at: string | null;
  sla_due_at: string;
  sla_remaining_s: number | null;
  overdue: boolean;
  note: string;
}

export interface AssignmentSummary {
  current: Assignment | null;
  history: Assignment[];
  severity?: string | null;
}

export interface PostmortemActionItem {
  title: string;
  priority: string;
  owner_hint?: string;
  evidence_refs?: string[];
}

export interface PostmortemPayload {
  incident?: { id?: string; scenario_key?: string; mode?: string; status?: string };
  summary?: string;
  root_cause?: string;
  impact?: string;
  contributing_factors?: string[];
  what_went_well?: string[];
  what_to_improve?: string[];
  action_items?: PostmortemActionItem[];
  evidence_refs?: string[];
  proposal_ids?: string[];
  timeline?: { at?: string; kind?: string; note?: string }[];
  scope?: 'general' | 'workbench';
  ai_error?: { code?: string; message?: string } | null;
  published_doc_id?: string | null;
  published_doc_version?: number | null;
}

export interface Postmortem {
  id: string;
  incident_id: string;
  status: string;
  source: string;
  model: string;
  payload: PostmortemPayload;
  created_at: string;
  updated_at: string;
  published_at: string | null;
  document?: KnowledgeDoc;
}

export interface KnowledgeProposal {
  id: string;
  incident_id: string;
  postmortem_id: string;
  kind: string;
  target_doc_id: string | null;
  title: string;
  proposed_content: string;
  rationale: string;
  status: string;
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
}

export interface KnowledgeDoc {
  id: string;
  slug: string;
  kind: string;
  title: string;
  version: number;
  status: string;
  scope: string;
  tags: string[];
  source_ref: string;
  sha256: string;
  created_at: string;
  updated_at: string;
  content: string;
}

export interface KnowledgeSearchResult {
  query: string;
  fts: boolean;
  items: {
    doc_id: string;
    slug: string;
    kind: string;
    title: string;
    version: number;
    scope: string;
    score: number;
    snippet: string;
    sha256: string;
  }[];
}

export interface DrillStep {
  kind: string;
  scenario?: string;
  pattern?: string;
  count?: number;
  seconds?: number;
  timeout_s?: number;
  note?: string;
}

export interface DrillTemplate {
  id: string;
  name: string;
  description: string;
  steps: DrillStep[];
  builtin: boolean;
}

export interface DrillScore {
  total: number;
  resolved: number;
  pass_rate: number | null;
  avg_time_to_approval_s: number | null;
  avg_time_to_resolve_s: number | null;
  total_rounds: number;
  note?: string;
  per_incident?: {
    incident_id: string;
    scenario: string;
    status: string;
    resolved: boolean;
    rounds: number;
    time_to_approval_s: number | null;
    time_to_resolve_s: number | null;
    verification_verdict: string | null;
  }[];
}

export interface DrillRun {
  id: string;
  template_id: string | null;
  name: string;
  steps: DrillStep[];
  status: string;
  current_step: number;
  incident_ids: string[];
  started_at: string | null;
  finished_at: string | null;
  score: DrillScore | null;
  error: { code?: string; message?: string } | null;
  created_at: string;
  latest_incident?: { id: string; status: string; scenario_key: string } | null;
}

export interface PassportInfo {
  exists?: boolean;
  id?: string;
  incident_id?: string;
  record_count?: number;
  root_hash?: string;
  manifest_sha256?: string;
  created_at?: string;
}

export interface OncallShift {
  id: string;
  role: string;
  display_name: string;
  starts_at: string;
  ends_at: string;
  active: boolean;
}

export interface CommandState {
  revision: number;
  generated_at: string | null;
  incident: null | {
    id: string;
    scenario_key: string;
    mode: string;
    status: string;
    created_at: string;
    updated_at: string;
    finished_at: string | null;
    root_cause: string | null;
    summary: string | null;
    confidence: number | null;
    evidence_sufficient: boolean | null;
    evidence_ids: string[];
    plan: Record<string, unknown> | null;
    plan_id: string | null;
    verification_verdict: string | null;
    error: unknown;
  };
  latest_incidents: {
    id: string;
    status: string;
    scenario_key: string;
    mode: string;
    root_cause: string | null;
    verification_verdict: string | null;
  }[];
  environment: {
    healthy: boolean | null;
    world: string | null;
    compose_project: string | null;
    services: Record<string, { state: string; health: string; project: string }>;
    probes: Probe[];
  };
  alerts: {
    total_alerts: number;
    fingerprints: number;
    group_count: number;
    compression_ratio: number;
    groups: AlertGroup[];
    alerts: AlertItem[];
  };
  assignment: AssignmentSummary | null;
  council:
    | (Pick<CouncilSession, 'id' | 'status' | 'verdict' | 'provider' | 'model' | 'synthesis'> & {
        opinions: Pick<
          CouncilOpinion,
          'role' | 'root_cause' | 'confidence' | 'summary' | 'evidence_ids'
        >[];
      })
    | null;
  drill: DrillRun | null;
}
