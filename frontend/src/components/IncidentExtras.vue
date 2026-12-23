<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { ElButton, ElInput, ElMessage, ElMessageBox } from 'element-plus';
import { api, errorMessage } from '../api';
import { useLiveRevision } from '../composables/live';
import { shortTimeLabel } from '../display';
import type { AssignmentSummary, CouncilSession, PassportInfo, Postmortem } from '../types';

const props = defineProps<{ incidentId: string; status: string }>();
const terminal = new Set(['RESOLVED', 'FAILED', 'UNKNOWN', 'CANCELLED', 'ERROR', 'BLOCKED']);
const isTerminal = computed(() => terminal.has(props.status));
const eligibleForCouncil = computed(() => props.status === 'WAITING_APPROVAL' || isTerminal.value);

const assignment = ref<AssignmentSummary | null>(null);
const sessions = ref<CouncilSession[]>([]);
const postmortems = ref<Postmortem[]>([]);
const passport = ref<PassportInfo | null>(null);
const busy = ref('');
const error = ref('');
const summaryDraft = ref('');
let loadedId = '';

const latestCouncil = computed(() => sessions.value[0] ?? null);
const latestPm = computed(() => postmortems.value[0] ?? null);
const canActOnCouncil = computed(() => latestCouncil.value?.status === 'RUNNING');

function key(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

async function loadExtras() {
  if (!props.incidentId) return;
  try {
    const [assign, councilRows, pms, pass] = await Promise.all([
      api.incidentAssignment(props.incidentId).catch(() => null),
      api.councilSessions(props.incidentId).catch(() => [] as CouncilSession[]),
      api.incidentPostmortems(props.incidentId).catch(() => [] as Postmortem[]),
      api.latestPassport(props.incidentId).catch(() => null),
    ]);
    assignment.value = assign;
    sessions.value = councilRows;
    postmortems.value = pms;
    passport.value = pass;
    if (loadedId !== props.incidentId) {
      loadedId = props.incidentId;
      summaryDraft.value = pms[0]?.payload.summary ?? '';
    } else if (pms[0] && !summaryDraft.value) {
      summaryDraft.value = pms[0].payload.summary ?? '';
    }
  } catch (cause) {
    error.value = errorMessage(cause);
  }
}

useLiveRevision(() => {
  void loadExtras();
}, 4000);
onMounted(() => {
  void loadExtras();
});
watch(
  () => [props.incidentId, props.status],
  () => {
    void loadExtras();
  },
);

async function ack() {
  busy.value = 'ack';
  try {
    await api.ackIncident(props.incidentId, key('ack'));
    ElMessage.success('已接单');
    await loadExtras();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}
async function escalate() {
  busy.value = 'escalate';
  try {
    await api.escalateIncident(props.incidentId, key('esc'), 'SLA 升级');
    ElMessage.success('已升级到二线值班');
    await loadExtras();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

async function startCouncil() {
  busy.value = 'council';
  try {
    const r = await api.startCouncil(props.incidentId, key('council'));
    ElMessage.success(`会诊已启动（${r.provider}），结果以服务端记录为准。`);
    await loadExtras();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

async function generatePm() {
  busy.value = 'pm';
  try {
    const pm = await api.generatePostmortem(props.incidentId, key('pm'));
    ElMessage.success(
      pm.source === 'ai' ? 'AI 复盘草稿已生成（待你审核）' : '规则复盘草稿已生成（待你审核）',
    );
    summaryDraft.value = pm.payload.summary ?? '';
    await loadExtras();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

async function savePm() {
  const pm = latestPm.value;
  if (!pm) return;
  busy.value = 'save';
  try {
    await api.patchPostmortem(pm.id, { summary: summaryDraft.value });
    ElMessage.success('草稿摘要已保存');
    await loadExtras();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

async function publishPm() {
  const pm = latestPm.value;
  if (!pm) return;
  await ElMessageBox.confirm(
    '发布后复盘会写入知识库（workbench 范围），并不能再编辑；可重新生成新草稿。',
    '确认发布复盘',
    { type: 'warning' },
  );
  busy.value = 'publish';
  try {
    const r = await api.publishPostmortem(pm.id, key('pub'));
    ElMessage.success(`已发布为知识库文档 v${r.document?.version ?? '?'}`);
    await loadExtras();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

async function createPassport() {
  busy.value = 'passport';
  try {
    passport.value = await api.createPassport(props.incidentId, key('passport'));
    ElMessage.success('证据护照已生成（哈希链 + 可离线验证 zip）');
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

const roleLabels: Record<string, string> = {
  database_specialist: '数据库专家',
  cache_specialist: '缓存专家',
  gateway_specialist: '网关专家',
  evidence_auditor: '证据审计员',
  red_team: '红队',
  commander: '总指挥',
};
</script>

<template>
  <section class="extras">
    <div class="extras-head">
      <h2>全链路指挥与组织记忆 <span class="badge">AIOps 2.0</span></h2>
      <div class="extras-links">
        <RouterLink :to="`/incidents/${incidentId}/decision-card`">可解释决策卡 →</RouterLink>
        <RouterLink to="/command">指挥大屏 →</RouterLink>
        <RouterLink to="/field">现场端 →</RouterLink>
      </div>
    </div>
    <p v-if="error" class="err">{{ error }}</p>

    <div class="extras-grid">
      <article class="x-card">
        <h3>值班 · SLA</h3>
        <template v-if="assignment?.current">
          <div class="big">{{ assignment.current.assignee }}</div>
          <div class="muted">
            状态 {{ assignment.current.state }} · 截止
            {{ shortTimeLabel(assignment.current.sla_due_at) }}
          </div>
          <div class="sla" :class="{ overdue: assignment.current.overdue }">
            SLA 剩余 {{ Math.max(0, assignment.current.sla_remaining_s ?? 0) }}s
          </div>
          <div class="actions">
            <ElButton
              v-if="assignment.current.state === 'ASSIGNED'"
              size="small"
              type="primary"
              :loading="busy === 'ack'"
              @click="ack"
              >接单</ElButton
            >
            <ElButton
              v-if="assignment.current.state !== 'ESCALATED'"
              size="small"
              :loading="busy === 'escalate'"
              @click="escalate"
              >升级二线</ElButton
            >
          </div>
          <ol class="history">
            <li v-for="h in assignment.history" :key="h.id">
              {{ h.assignee }} · {{ h.state }} · {{ shortTimeLabel(h.assigned_at) }}
            </li>
          </ol>
        </template>
        <div v-else class="muted">尚未派单（需要值班席位；可在告警中心查看排班）</div>
      </article>

      <article class="x-card wide">
        <div class="card-head">
          <h3>专家会诊室 <span class="small">advisory · 不改变执行门禁</span></h3>
          <ElButton
            type="primary"
            size="small"
            :loading="busy === 'council'"
            :disabled="!eligibleForCouncil || canActOnCouncil"
            @click="startCouncil"
          >
            {{ canActOnCouncil ? '会诊中…' : '召开会诊' }}
          </ElButton>
        </div>
        <p v-if="!eligibleForCouncil" class="muted">
          只有等待审批或已终态的工单可以召开会诊。先提交诊断。
        </p>
        <template v-else-if="latestCouncil">
          <div class="council-meta">
            <span class="verdict" :class="latestCouncil.verdict ?? latestCouncil.status">{{
              latestCouncil.verdict ?? latestCouncil.status
            }}</span>
            <span class="muted"
              >{{ latestCouncil.provider }} · {{ latestCouncil.model || 'sil-rule-baseline' }} ·
              {{ latestCouncil.model_calls }} 次调用</span
            >
          </div>
          <p v-if="latestCouncil.synthesis" class="synthesis">
            {{ latestCouncil.synthesis.summary }}
          </p>
          <div v-if="latestCouncil.opinions.length" class="opinions">
            <div v-for="o in latestCouncil.opinions" :key="o.role" class="opinion">
              <div class="op-top">
                <b>{{ roleLabels[o.role] ?? o.role }}</b
                ><span>{{ o.root_cause }} · {{ Math.round(o.confidence * 100) }}%</span>
              </div>
              <p>{{ o.summary }}</p>
              <div class="chips">
                <span v-for="e in o.evidence_ids" :key="e">{{ e.slice(-10) }}</span>
              </div>
            </div>
          </div>
          <p v-if="latestCouncil.synthesis?.dissent_roles?.length" class="dissent">
            异议角色：{{ latestCouncil.synthesis?.dissent_roles?.join('、') }}。若 verdict=disagree
            且共识与诊断根因不同，批准时需勾选确认异议并填写意见。
          </p>
          <p
            v-if="latestCouncil.status === 'FAILED' || latestCouncil.status === 'PARTIAL'"
            class="dissent"
          >
            会诊未完全成功（{{ latestCouncil.status }}）；这不阻止正常审批，审批人仍对决定负责。
          </p>
        </template>
        <p v-else class="muted">
          尚未会诊。5 位专科专家 + 证据审计员 + 红队看同一份冻结证据，给出可核对的引用与总指挥
          verdict。
        </p>
      </article>

      <article class="x-card wide">
        <div class="card-head">
          <h3>AI 复盘官 <span class="small">草稿必须人审发布</span></h3>
          <ElButton
            type="primary"
            size="small"
            :loading="busy === 'pm'"
            :disabled="!isTerminal"
            @click="generatePm"
            >生成复盘草稿</ElButton
          >
        </div>
        <p v-if="!isTerminal" class="muted">只有终态工单可以生成复盘草稿（当前 {{ status }}）。</p>
        <template v-else-if="latestPm">
          <div class="pm-meta">
            <span class="src" :class="latestPm.source">{{
              latestPm.source === 'ai' ? `AI · ${latestPm.model}` : '规则基线'
            }}</span>
            <span class="muted"
              >{{ latestPm.status }} · {{ shortTimeLabel(latestPm.created_at) }}</span
            >
            <span v-if="latestPm.payload.ai_error" class="dissent"
              >AI 不可用：{{ latestPm.payload.ai_error.code }} — 已回落规则草稿</span
            >
          </div>
          <template v-if="latestPm.status === 'DRAFT'">
            <label class="field-label">摘要（可编辑）</label>
            <ElInput v-model="summaryDraft" type="textarea" :rows="2" />
            <div class="actions">
              <ElButton size="small" :loading="busy === 'save'" @click="savePm">保存摘要</ElButton>
              <ElButton size="small" type="primary" :loading="busy === 'publish'" @click="publishPm"
                >发布到知识库</ElButton
              >
            </div>
          </template>
          <p class="summary">{{ latestPm.payload.summary }}</p>
          <div class="pm-cols">
            <div>
              <b>贡献因素</b>
              <ul>
                <li v-for="x in latestPm.payload.contributing_factors ?? []" :key="x">{{ x }}</li>
              </ul>
            </div>
            <div>
              <b>可改进</b>
              <ul>
                <li v-for="x in latestPm.payload.what_to_improve ?? []" :key="x">{{ x }}</li>
              </ul>
            </div>
          </div>
          <div class="pm-cols">
            <div>
              <b>行动项</b>
              <ul>
                <li v-for="a in latestPm.payload.action_items ?? []" :key="a.title">
                  [{{ a.priority }}] {{ a.title }}
                </li>
              </ul>
            </div>
            <div>
              <b>提案</b>
              <ul>
                <li v-for="pid in latestPm.payload.proposal_ids ?? []" :key="pid">
                  {{ pid.slice(-8) }} — 到知识库人工 accept/reject
                </li>
              </ul>
            </div>
          </div>
          <RouterLink to="/knowledge" class="more">去知识库审阅提案 →</RouterLink>
        </template>
        <p v-else class="muted">
          尚未生成复盘。生成会产出结构化草稿、时间线投影与 Runbook 提案（需到知识库接受才生效）。
        </p>
      </article>

      <article class="x-card">
        <h3>证据护照</h3>
        <template v-if="passport && passport.exists">
          <div class="mono hash">{{ passport.root_hash?.slice(0, 24) }}…</div>
          <div class="muted">
            {{ passport.record_count }} 条审计 · 生成
            {{ passport.created_at ? shortTimeLabel(passport.created_at) : '—' }}
          </div>
        </template>
        <div v-else class="muted">尚未生成。护照把逐条审计记录做成 SHA-256 哈希链并打 zip。</div>
        <div class="actions">
          <ElButton
            size="small"
            type="primary"
            :loading="busy === 'passport'"
            @click="createPassport"
            >生成/刷新</ElButton
          >
          <a v-if="passport?.exists" class="dl" :href="api.passportDownloadUrl(incidentId)"
            >下载 zip</a
          >
        </div>
        <p class="hint">
          离线校验：<code>python scripts/verify_passport.py 护照.zip</code
          >。防静默篡改，不宣称可信时间戳。
        </p>
      </article>
    </div>
  </section>
</template>

<style scoped>
.extras {
  margin: 18px 0;
  background: #f8fafc;
  border: 1px solid #dbe5f0;
  border-radius: 12px;
  padding: 16px 18px;
}
.extras-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
}
.extras-head h2 {
  font-size: 17px;
  margin: 0;
  color: #0f172a;
}
.badge {
  font-size: 10px;
  background: #1d4ed8;
  color: #fff;
  border-radius: 3px;
  padding: 2px 5px;
  vertical-align: middle;
  margin-left: 6px;
  letter-spacing: 0.5px;
}
.extras-links {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 12px;
}
.extras-links a {
  color: #2563eb;
  text-decoration: none;
  font-weight: 600;
}
.extras-grid {
  display: grid;
  grid-template-columns: 1fr 1.5fr;
  gap: 12px;
  margin-top: 12px;
}
.x-card {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 12px 14px;
  min-width: 0;
}
.x-card.wide {
  grid-column: span 1;
}
.x-card h3 {
  margin: 0 0 8px;
  font-size: 14px;
  color: #1e293b;
}
.x-card .small {
  font-weight: 400;
  font-size: 11px;
  color: #94a3b8;
}
.card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.muted {
  color: #64748b;
  font-size: 12px;
  line-height: 1.5;
}
.big {
  font-size: 20px;
  font-weight: 700;
  color: #0f172a;
}
.sla {
  font-size: 12px;
  color: #15803d;
  margin: 3px 0;
}
.sla.overdue {
  color: #b91c1c;
  font-weight: 700;
}
.actions {
  display: flex;
  gap: 6px;
  margin-top: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.history {
  margin: 6px 0 0;
  padding-left: 16px;
  font-size: 11px;
  color: #64748b;
  line-height: 1.6;
}
.council-meta {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 5px;
  flex-wrap: wrap;
}
.verdict {
  font-size: 11px;
  font-weight: 800;
  padding: 2px 7px;
  border-radius: 4px;
  background: #e2e8f0;
  color: #334155;
}
.verdict.agree {
  background: #dcfce7;
  color: #166534;
}
.verdict.disagree {
  background: #fee2e2;
  color: #991b1b;
}
.verdict.split {
  background: #fef3c7;
  color: #92400e;
}
.synthesis {
  font-size: 12.5px;
  line-height: 1.6;
  background: #f1f5f9;
  border-left: 3px solid #3b82f6;
  padding: 6px 9px;
  border-radius: 4px;
  margin: 5px 0;
}
.opinions {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 7px;
}
.opinion {
  border: 1px solid #e2e8f0;
  border-radius: 7px;
  padding: 6px 8px;
}
.op-top {
  display: flex;
  justify-content: space-between;
  gap: 5px;
  font-size: 11px;
}
.op-top span {
  color: #2563eb;
}
.opinion p {
  font-size: 11.5px;
  color: #475569;
  margin: 4px 0;
  line-height: 1.5;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 3px;
}
.chips span {
  font-family: ui-monospace, monospace;
  font-size: 9px;
  background: #eff6ff;
  color: #1d4ed8;
  padding: 1px 4px;
  border-radius: 3px;
}
.dissent {
  font-size: 11.5px;
  color: #92400e;
  background: #fffbeb;
  padding: 5px 7px;
  border-radius: 4px;
  margin: 5px 0;
}
.pm-meta {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 5px;
  flex-wrap: wrap;
}
.src {
  font-size: 11px;
  font-weight: 700;
  border-radius: 4px;
  padding: 2px 6px;
  background: #e0f2fe;
  color: #0369a1;
}
.src.rule {
  background: #f1f5f9;
  color: #475569;
}
.field-label {
  font-size: 11px;
  color: #64748b;
  display: block;
  margin: 4px 0 2px;
}
.summary {
  font-size: 12.5px;
  line-height: 1.6;
  color: #334155;
  margin: 7px 0;
}
.pm-cols {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  font-size: 11.5px;
}
.pm-cols ul {
  margin: 3px 0 0;
  padding-left: 15px;
  line-height: 1.6;
  color: #475569;
}
.more {
  font-size: 12px;
  color: #2563eb;
  text-decoration: none;
  display: inline-block;
  margin-top: 5px;
}
.mono {
  font-family: ui-monospace, monospace;
  font-size: 12px;
  word-break: break-all;
}
.hash {
  color: #1e3a8a;
  background: #eff6ff;
  padding: 5px 6px;
  border-radius: 5px;
}
.dl {
  font-size: 12px;
  color: #2563eb;
  font-weight: 600;
  text-decoration: none;
}
.hint {
  font-size: 10.5px;
  color: #94a3b8;
  margin-top: 6px;
  line-height: 1.5;
}
.err {
  color: #b91c1c;
  font-size: 12px;
}
@media (max-width: 900px) {
  .extras-grid {
    grid-template-columns: 1fr;
  }
  .opinions,
  .pm-cols {
    grid-template-columns: 1fr;
  }
}
</style>
