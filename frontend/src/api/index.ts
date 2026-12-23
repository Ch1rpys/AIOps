import { adminToken } from '../composables/session';
import type {
  AlertsOverview,
  Assignment,
  AssignmentSummary,
  Attachment,
  CommandState,
  CouncilSession,
  DissentGate,
  DrillRun,
  DrillTemplate,
  EvaluationArm,
  ImpactGraph,
  IncidentReview,
  EvaluationRunDetail,
  EvaluationRunRow,
  EvaluationSummary,
  Health,
  Incident,
  IncidentSummary,
  KnowledgeDoc,
  KnowledgeProposal,
  KnowledgeSearchResult,
  PassportInfo,
  Postmortem,
  PostmortemActionItem,
  RecipeSummary,
  Scenario,
  ScenarioKey,
  Status,
  TwinStatus,
  TwinSearchResult,
  TwinTrial,
} from '../types';

async function request<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  key?: string,
  admin = false,
  timeoutMs = 45_000,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  // 令牌只发给确实需要管理员权限的请求：写操作与评测视图。
  // 普通只读接口不带令牌，凭据不必铺满所有请求。
  if (admin && adminToken.value) headers['X-Admin-Token'] = adminToken.value;
  if (key) headers['Idempotency-Key'] = key;
  try {
    const response = await fetch(`/api${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!response.headers.get('content-type')?.includes('application/json')) {
      throw new Error(`服务未返回有效数据（HTTP ${response.status}），请检查后端连接。`);
    }
    const payload = await response.json();
    if (!response.ok) {
      if (payload.error?.code === 'FORBIDDEN') {
        // 令牌只保存在页面内存，刷新即失效；错误提示需直接指出下一步。
        throw new Error(
          'FORBIDDEN · 令牌不匹配或已失效，请在右上角「设置」中重新粘贴 .env 里 ADMIN_TOKEN= 后面的值',
        );
      }
      throw new Error(
        `${payload.error?.code ?? response.status} · ${payload.error?.message ?? '请求失败'}`,
      );
    }
    return payload as T;
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error('无法连接平台 API，请检查后端服务或 SSH 转发后重新自检。');
    }
    if (error instanceof DOMException && error.name === 'TimeoutError') {
      throw new Error('请求超时。操作结果可能已保存，请先刷新工单；重试将沿用幂等键。');
    }
    throw error;
  }
}

export const api = {
  health: () => request<Health>('/health'),
  actionCatalog: () => request<{ count: number; note: string }>('/action-catalog'),
  scenarios: () => request<Scenario[]>('/scenarios'),
  incidents: (
    filters: { status?: Status; scenario?: ScenarioKey; limit?: number; offset?: number } = {},
  ) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined) query.set(key, String(value));
    }
    return request<IncidentSummary[]>(`/incidents?${query}`);
  },
  incident: (id: string) => request<Incident>(`/incidents/${encodeURIComponent(id)}`),
  inject: (scenario: ScenarioKey, key: string, poison = false) =>
    request<{ incident_id: string }>(
      `/scenarios/${encodeURIComponent(scenario)}/inject`,
      'POST',
      { confirm: true, poison },
      key,
      true,
    ),
  reset: (key: string) => request('/lab/reset', 'POST', { confirm: true }, key, true),
  diagnose: (id: string) =>
    request(`/incidents/${encodeURIComponent(id)}/diagnose`, 'POST', undefined, undefined, true),
  approve: (
    id: string,
    planId: string,
    decision: 'approve' | 'reject',
    comment: string,
    acknowledgeDissent = false,
  ) =>
    request(
      `/incidents/${encodeURIComponent(id)}/approval`,
      'POST',
      { plan_id: planId, decision, comment, acknowledge_dissent: acknowledgeDissent },
      `${planId}-${decision}${acknowledgeDissent ? '-dissent' : ''}`,
      true,
    ),
  addAttachment: (id: string, filename: string, contentBase64: string, note = '') =>
    request<Attachment>(
      `/incidents/${encodeURIComponent(id)}/attachments`,
      'POST',
      { filename, content_base64: contentBase64, note },
      undefined,
      true,
    ),
  incidentAttachments: (id: string) =>
    request<Attachment[]>(`/incidents/${encodeURIComponent(id)}/attachments`),
  incidentImpact: (id: string) =>
    request<ImpactGraph>(`/incidents/${encodeURIComponent(id)}/impact`),
  incidentReview: (id: string) =>
    request<IncidentReview>(`/incidents/${encodeURIComponent(id)}/review`),
  evaluationRuns: (options: { limit?: number; offset?: number; evaluationView?: boolean } = {}) => {
    const query = new URLSearchParams();
    if (options.limit !== undefined) query.set('limit', String(options.limit));
    if (options.offset !== undefined) query.set('offset', String(options.offset));
    if (options.evaluationView) query.set('view', 'evaluation');
    return request<EvaluationRunRow[]>(
      `/evaluation/runs?${query}`,
      'GET',
      undefined,
      undefined,
      !!options.evaluationView,
    );
  },
  evaluationSummary: () => request<EvaluationSummary>('/evaluation/summary'),
  evaluationRun: (id: string, evaluationView = false) =>
    request<EvaluationRunDetail>(
      `/evaluation/runs/${encodeURIComponent(id)}${evaluationView ? '?view=evaluation' : ''}`,
      'GET',
      undefined,
      undefined,
      evaluationView,
    ),
  triggerEvaluation: (
    scenario: ScenarioKey | null,
    arms: EvaluationArm[],
    key: string,
    attachmentIds: string[] = [],
    cohort: 'standard' | 'adversarial' | 'unseen' = 'standard',
    recipeId?: string,
  ) =>
    request<{
      accepted: boolean;
      scenario: string | null;
      arms: EvaluationArm[];
      cohort: string;
      status: string;
    }>(
      '/evaluation/runs',
      'POST',
      {
        scenario: scenario ?? undefined,
        arms,
        confirm: true,
        attachment_ids: attachmentIds,
        cohort,
        recipe_id: recipeId,
      },
      key,
      true,
    ),
  compileInject: (key: string, recipeId?: string) =>
    request<{ incident_id: string; recipe_id: string; recipe_title: string }>(
      '/scenarios/compile/inject',
      'POST',
      recipeId ? { confirm: true, recipe_id: recipeId } : { confirm: true, random: 'seen' },
      key,
      true,
    ),
  worlds: () => request<{ primary: TwinStatus; twin: TwinStatus }>('/worlds'),
  worldLogs: (world: 'primary' | 'twin', service: string) =>
    request<{ world: string; service: string; text: string }>(
      `/worlds/${world}/logs/${encodeURIComponent(service)}`,
    ),
  compilerRecipes: (view?: 'seen' | 'holdout') => {
    const query = new URLSearchParams();
    if (view) query.set('view', view);
    return request<{
      recipes: RecipeSummary[];
      recipe_pool_size: number | null;
      holdout_size: number | null;
      enumerated_size: number | null;
      total_rows: number;
    }>(`/compiler/recipes?${query}`, 'GET', undefined, undefined, view === 'holdout');
  },
  compilerRecipe: (id: string) =>
    request<Record<string, unknown>>(`/compiler/recipes/${encodeURIComponent(id)}`),
  compilerCalibrate: (key: string, recipeId: string) =>
    request(
      `/compiler/calibrate?recipe_id=${encodeURIComponent(recipeId)}`,
      'POST',
      undefined,
      key,
      true,
    ),
  twinEnsure: (key: string) => request('/twin/ensure', 'POST', undefined, key, true),
  twinReset: (key: string) => request('/twin/reset', 'POST', undefined, key, true),
  twinTrials: () => request<{ trials: TwinTrial[] }>('/twin/trials'),
  twinSearch: (key: string, recipeId: string, limit = 5) =>
    request<TwinSearchResult>(
      `/twin/search?recipe_id=${encodeURIComponent(recipeId)}&limit=${limit}`,
      'POST',
      undefined,
      key,
      true,
      180_000,
    ),
  unseenSummary: () =>
    request<{
      unseen_n: number | null;
      unseen_signature_recall: number | null;
      unseen_signature_precision: number | null;
      unseen_drift_excluded: number | null;
      note?: string;
    }>('/evaluation/unseen/summary'),
  uploadEvaluationAttachment: (filename: string, contentBase64: string, note = '') =>
    request<{
      id: string;
      filename: string;
      observed_at: string | null;
      observed_at_known: boolean;
      anomalies: { description: string }[];
      uncertain: string[];
    }>(
      '/evaluation/attachments',
      'POST',
      { filename, content_base64: contentBase64, note },
      undefined,
      true,
    ),
  // ---- 2.0: alerts / command / oncall ----
  alertsOverview: () => request<AlertsOverview>('/alerts'),
  alertGroup: (id: string) =>
    request<{ group: AlertsOverview['groups'][number]; alerts: AlertsOverview['alerts'] }>(
      `/alert-groups/${encodeURIComponent(id)}`,
    ),
  alertGroups: () => request<AlertsOverview['groups']>('/alert-groups'),
  alertRules: () => request<{ rules: Record<string, unknown>[] }>('/alert-rules'),
  simulateAlerts: (
    pattern: string,
    key: string,
    options: { count?: number; seed?: number; autoLink?: boolean } = {},
  ) =>
    request<
      AlertsOverview & {
        pattern: string;
        scenario: string;
        seed: number;
        requested_count: number;
        simulated_raw_count: number;
        incident_id: string | null;
        compression_ratio: number;
        group: AlertsOverview['groups'][number];
      }
    >(
      '/alerts/simulate',
      'POST',
      {
        pattern,
        count: options.count ?? 120,
        seed: options.seed ?? 7,
        auto_link: options.autoLink ?? false,
      },
      key,
      true,
    ),
  alertGroupToIncident: (groupId: string, key: string) =>
    request<{ group: AlertsOverview['groups'][number]; incident_id: string }>(
      `/alert-groups/${encodeURIComponent(groupId)}/to-incident`,
      'POST',
      undefined,
      key,
      true,
    ),
  oncallRoster: () =>
    request<{
      captured_at: string;
      shifts: {
        id: string;
        role: string;
        display_name: string;
        starts_at: string;
        ends_at: string;
        active: boolean;
      }[];
    }>('/oncall/roster'),
  commandState: () => request<CommandState>('/command/state'),
  incidentAssignment: (id: string) =>
    request<AssignmentSummary>(`/incidents/${encodeURIComponent(id)}/assignment`),
  assignIncident: (id: string, key: string, assignee?: string) =>
    request<Assignment>(
      `/incidents/${encodeURIComponent(id)}/assignment`,
      'POST',
      { assignee: assignee ?? null, note: '', severity: 'P2' },
      key,
      true,
    ),
  ackIncident: (id: string, key: string) =>
    request<Assignment>(`/incidents/${encodeURIComponent(id)}/ack`, 'POST', undefined, key, true),
  escalateIncident: (id: string, key: string, note = '') =>
    request<{ previous: Assignment; current: Assignment }>(
      `/incidents/${encodeURIComponent(id)}/escalate`,
      'POST',
      { note },
      key,
      true,
    ),

  // ---- 2.0: council / decision card ----
  startCouncil: (id: string, key: string) =>
    request<{
      session_id: string;
      incident_id: string;
      status: string;
      provider: string;
      reused?: boolean;
    }>(`/incidents/${encodeURIComponent(id)}/council`, 'POST', undefined, key, true),
  councilSessions: (id: string) =>
    request<CouncilSession[]>(`/incidents/${encodeURIComponent(id)}/council`),
  councilSession: (sessionId: string) =>
    request<CouncilSession>(`/council/${encodeURIComponent(sessionId)}`),
  getDissent: (id: string) => request<DissentGate>(`/incidents/${encodeURIComponent(id)}/dissent`),
  decisionCard: (id: string) =>
    request<Record<string, unknown>>(`/incidents/${encodeURIComponent(id)}/decision-card`),
  decisionCardMarkdown: async (id: string) => {
    const res = await fetch(`/api/incidents/${encodeURIComponent(id)}/decision-card.md`);
    if (!res.ok) throw new Error(`无法下载决策卡（HTTP ${res.status}）`);
    return res.text();
  },

  // ---- 2.0: postmortem / knowledge ----
  generatePostmortem: (id: string, key: string) =>
    request<Postmortem>(
      `/incidents/${encodeURIComponent(id)}/postmortem`,
      'POST',
      undefined,
      key,
      true,
    ),
  incidentPostmortems: (id: string) =>
    request<Postmortem[]>(`/incidents/${encodeURIComponent(id)}/postmortem`),
  patchPostmortem: (
    postmortemId: string,
    body: Partial<{
      summary: string;
      contributing_factors: string[];
      what_went_well: string[];
      what_to_improve: string[];
      action_items: PostmortemActionItem[];
      scope: 'general' | 'workbench';
    }>,
  ) =>
    request<Postmortem>(
      `/postmortems/${encodeURIComponent(postmortemId)}`,
      'PATCH',
      body,
      undefined,
      true,
    ),
  publishPostmortem: (postmortemId: string, key: string, scope?: 'general' | 'workbench') =>
    request<Postmortem>(
      `/postmortems/${encodeURIComponent(postmortemId)}/publish${scope ? `?scope=${scope}` : ''}`,
      'POST',
      undefined,
      key,
      true,
    ),
  postmortemProposals: (postmortemId: string) =>
    request<KnowledgeProposal[]>(`/postmortems/${encodeURIComponent(postmortemId)}/proposals`),
  knowledgeDocs: (options: { scope?: string; includeArchived?: boolean } = {}) => {
    const query = new URLSearchParams();
    if (options.scope) query.set('scope', options.scope);
    if (options.includeArchived) query.set('include_archived', 'true');
    return request<KnowledgeDoc[]>(`/knowledge/docs?${query}`);
  },
  knowledgeSearch: (q: string, scope?: string) => {
    const query = new URLSearchParams({ q });
    if (scope) query.set('scope', scope);
    return request<KnowledgeSearchResult>(`/knowledge/search?${query}`);
  },
  knowledgeReindex: () =>
    request<{ indexed: number; fts: boolean; documents: number }>(
      '/knowledge/reindex',
      'POST',
      undefined,
      undefined,
      true,
    ),
  knowledgeProposals: () => request<KnowledgeProposal[]>('/knowledge/proposals'),
  decideProposal: (id: string, decision: 'accept' | 'reject', key: string, comment = '') =>
    request<{ proposal: KnowledgeProposal; document: KnowledgeDoc | null }>(
      `/knowledge/proposals/${encodeURIComponent(id)}/decision`,
      'POST',
      { decision, comment },
      key,
      true,
    ),

  // ---- 2.0: drills ----
  drillTemplates: () => request<DrillTemplate[]>('/drills/templates'),
  startDrill: (templateId: string, key: string) =>
    request<DrillRun>('/drills/runs', 'POST', { template_id: templateId }, key, true),
  drillRuns: () => request<DrillRun[]>('/drills/runs'),
  drillRun: (id: string) => request<DrillRun>(`/drills/runs/${encodeURIComponent(id)}`),
  pauseDrill: (id: string, key: string) =>
    request<DrillRun>(`/drills/runs/${encodeURIComponent(id)}/pause`, 'POST', undefined, key, true),
  resumeDrill: (id: string, key: string) =>
    request<DrillRun>(
      `/drills/runs/${encodeURIComponent(id)}/resume`,
      'POST',
      undefined,
      key,
      true,
    ),
  abortDrill: (id: string, key: string) =>
    request<DrillRun>(
      `/drills/runs/${encodeURIComponent(id)}/abort`,
      'POST',
      { note: '操作员中止' },
      key,
      true,
    ),
  drillReportMarkdown: async (id: string) => {
    const res = await fetch(`/api/drills/runs/${encodeURIComponent(id)}/report.md`);
    if (!res.ok) throw new Error(`无法下载演练报告（HTTP ${res.status}）`);
    return res.text();
  },

  // ---- 2.0: passport ----
  createPassport: (id: string, key: string) =>
    request<PassportInfo>(
      `/incidents/${encodeURIComponent(id)}/passport`,
      'POST',
      undefined,
      key,
      true,
    ),
  latestPassport: (id: string) =>
    request<PassportInfo>(`/incidents/${encodeURIComponent(id)}/passport`),
  passportDownloadUrl: (id: string) => `/api/incidents/${encodeURIComponent(id)}/passport.zip`,
};

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '请求失败，请检查后端连接。';
}
