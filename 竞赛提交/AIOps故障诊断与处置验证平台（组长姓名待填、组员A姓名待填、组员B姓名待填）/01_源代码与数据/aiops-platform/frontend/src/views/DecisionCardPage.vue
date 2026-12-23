<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRoute } from 'vue-router';
import { ElAlert, ElButton, ElSkeleton } from 'element-plus';
import { api, errorMessage } from '../api';

interface CardOpinion {
  role: string;
  root_cause: string;
  confidence: number;
  summary: string;
  evidence_ids: string[];
  alternative_explanation?: string;
}
interface CardData {
  incident: {
    id: string;
    scenario_key: string;
    mode: string;
    status: string;
    created_at: string;
    finished_at?: string | null;
  };
  alert_group?: { title: string; alert_count: number; severity: string; summary: string } | null;
  assignment?: {
    current?: { assignee?: string; state?: string; sla_due_at?: string } | null;
  } | null;
  diagnosis?: {
    root_cause?: string;
    summary?: string;
    confidence?: number;
    evidence_sufficient?: boolean;
    evidence_ids?: string[];
    affected_services?: string[];
    failing_check_ids?: string[];
  };
  evidence?: {
    id: string;
    source?: string;
    kind?: string;
    captured_at?: string;
    observed?: unknown;
  }[];
  council?: {
    id: string;
    verdict?: string;
    provider?: string;
    model?: string;
    opinions?: CardOpinion[];
    synthesis?: {
      consensus_root_cause?: string;
      summary?: string;
      dissent_roles?: string[];
      evidence_gaps?: string[];
    } | null;
  } | null;
  plan?: {
    action_id?: string;
    target?: string;
    reason?: string;
    expected_checks?: string[];
    risk?: string;
  };
  approvals?: {
    plan_id?: string;
    decision?: string;
    comment?: string;
    acknowledge_dissent?: boolean;
    created_at?: string;
  }[];
  verification?: { verdict?: string; samples?: { name?: string; verdict?: string }[][] };
  verdict?: string | null;
  residual_risks?: string[];
  what_would_change_mind?: string[];
}

const route = useRoute();
const id = computed(() => String(route.params.id));
const card = ref<CardData | null>(null);
const error = ref('');
const loading = ref(true);

async function load() {
  loading.value = true;
  try {
    card.value = (await api.decisionCard(id.value)) as unknown as CardData;
    error.value = '';
  } catch (cause) {
    error.value = errorMessage(cause);
  } finally {
    loading.value = false;
  }
}
onMounted(load);

async function downloadMd() {
  try {
    const md = await api.decisionCardMarkdown(id.value);
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${id.value}-decision-card.md`;
    a.click();
    URL.revokeObjectURL(url);
  } catch (cause) {
    error.value = errorMessage(cause);
  }
}

const evidenceById = computed(() => new Map((card.value?.evidence ?? []).map((e) => [e.id, e])));
function printCard() {
  window.print();
}
function verdictClass(v?: string | null) {
  if (v === 'agree' || v === 'PASS' || v === 'RESOLVED') return 'good';
  if (v === 'disagree' || v === 'FAIL') return 'bad';
  return 'neutral';
}
</script>

<template>
  <div class="card-page">
    <div class="card-toolbar no-print">
      <RouterLink :to="`/incidents/${id}`" class="back">← 返回工单</RouterLink>
      <div class="tools">
        <ElButton @click="load">刷新</ElButton>
        <ElButton @click="downloadMd">下载 Markdown</ElButton>
        <ElButton type="primary" @click="printCard">打印 / 导出 PDF</ElButton>
      </div>
    </div>
    <ElAlert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <ElSkeleton v-if="loading" :rows="8" animated />

    <article v-if="card" class="dossier">
      <header class="dossier-head">
        <div class="brandline">AIOps · EXPLAINABLE DECISION CARD</div>
        <h1>可解释决策卡</h1>
        <div class="meta">
          <span
            >工单 <b>{{ card.incident.id }}</b></span
          >
          <span
            >场景 <b>{{ card.incident.scenario_key }}</b></span
          >
          <span
            >模式 <b>{{ card.incident.mode }}</b></span
          >
          <span
            >状态 <b>{{ card.incident.status }}</b></span
          >
          <span v-if="card.verdict"
            >复测 <b :class="verdictClass(card.verdict)">{{ card.verdict }}</b></span
          >
        </div>
      </header>

      <section class="lead">
        <div>
          <div class="section-label">根因</div>
          <div class="root">{{ card.diagnosis?.root_cause ?? '未形成诊断' }}</div>
          <p>{{ card.diagnosis?.summary ?? '—' }}</p>
        </div>
        <div class="confidence-box">
          <div class="section-label">置信度</div>
          <strong>{{
            card.diagnosis?.confidence != null
              ? Math.round(card.diagnosis.confidence * 100) + '%'
              : '—'
          }}</strong>
          <span>证据充分：{{ card.diagnosis?.evidence_sufficient ? '是' : '否' }}</span>
        </div>
      </section>

      <section v-if="card.alert_group" class="section">
        <div class="section-label">告警聚合</div>
        <p>
          {{ card.alert_group.title }} · {{ card.alert_group.alert_count }} 条原始告警压成一组 ·
          {{ card.alert_group.severity }}
        </p>
      </section>

      <section class="section">
        <div class="section-label">证据引用（{{ card.diagnosis?.evidence_ids?.length ?? 0 }}）</div>
        <div class="chips">
          <span
            v-for="eid in card.diagnosis?.evidence_ids ?? []"
            :key="eid"
            class="chip"
            :class="{ unknown: !evidenceById.has(eid) }"
            :title="evidenceById.get(eid)?.source ?? '未找到证据'"
            >{{ eid }}</span
          >
        </div>
        <p class="hint">
          每一项 ID 都对应工单审计记录中的真实 evidence；不存在“模型编造”的引用（否则会触发
          EVIDENCE_CONFLICT 契约）。
        </p>
      </section>

      <section v-if="card.council" class="section">
        <div class="section-label">
          专家会诊 · {{ card.council.provider }} ·
          <span :class="verdictClass(card.council.verdict)">{{ card.council.verdict ?? '—' }}</span>
        </div>
        <p v-if="card.council.synthesis" class="synthesis">{{ card.council.synthesis.summary }}</p>
        <div class="opinions">
          <div v-for="o in card.council.opinions ?? []" :key="o.role" class="opinion">
            <div class="op-head">
              <strong>{{ o.role }}</strong
              ><span>{{ o.root_cause }} · {{ Math.round(o.confidence * 100) }}%</span>
            </div>
            <p>{{ o.summary }}</p>
            <p v-if="o.alternative_explanation" class="alt">
              反方：{{ o.alternative_explanation }}
            </p>
            <div class="chips small">
              <span v-for="e in o.evidence_ids" :key="e" class="chip">{{ e }}</span>
            </div>
          </div>
        </div>
        <p v-if="card.council.synthesis?.evidence_gaps?.length" class="hint">
          证据缺口：{{ card.council.synthesis?.evidence_gaps?.join('；') }}
        </p>
      </section>

      <section v-if="card.plan?.action_id" class="section">
        <div class="section-label">处置计划</div>
        <div class="plan-grid">
          <div>
            <small>动作</small><b>{{ card.plan.action_id }}</b>
          </div>
          <div>
            <small>目标</small><b>{{ card.plan.target }}</b>
          </div>
          <div>
            <small>风险</small><b>{{ card.plan.risk ?? '—' }}</b>
          </div>
        </div>
        <p>{{ card.plan.reason }}</p>
        <p class="hint">预期检查：{{ card.plan.expected_checks?.join('、') || '—' }}</p>
      </section>

      <section class="section">
        <div class="section-label">审批记录</div>
        <p v-if="!card.approvals?.length" class="hint">尚无审批</p>
        <div v-for="(a, i) in card.approvals ?? []" :key="i" class="approval">
          <b>{{ a.decision }}</b> · {{ a.created_at }} · plan {{ a.plan_id }}<br />
          <span>{{ a.comment || '无审批意见' }}</span>
          <span v-if="a.acknowledge_dissent" class="ack">已明确确认会诊异议</span>
        </div>
      </section>

      <section class="section">
        <div class="section-label">复测判决</div>
        <div v-if="card.verification?.samples?.length" class="samples">
          <div v-for="(sample, i) in card.verification.samples" :key="i" class="sample">
            <small>采样 {{ i + 1 }}</small>
            <span v-for="p in sample" :key="p.name" :class="verdictClass(p.verdict)"
              >{{ p.name }}={{ p.verdict }}</span
            >
          </div>
        </div>
        <p v-else class="hint">尚未复测</p>
      </section>

      <div class="two-col">
        <section class="section">
          <div class="section-label">残余风险</div>
          <ul>
            <li v-for="r in card.residual_risks ?? []" :key="r">{{ r }}</li>
          </ul>
        </section>
        <section class="section">
          <div class="section-label">什么证据会改变结论</div>
          <ul>
            <li v-for="r in card.what_would_change_mind ?? []" :key="r">{{ r }}</li>
          </ul>
        </section>
      </div>

      <footer class="foot">
        本卡只投影已保存的审计记录，不重新探测或执行动作。证据护照可独立校验时间线哈希链。
      </footer>
    </article>
  </div>
</template>

<style scoped>
.card-page {
  max-width: 980px;
  margin: 0 auto;
}
.card-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}
.back {
  color: #2563eb;
  text-decoration: none;
  font-size: 13px;
}
.tools {
  display: flex;
  gap: 6px;
}
.dossier {
  background: #fff;
  color: #0f172a;
  border: 1px solid #cbd5e1;
  border-radius: 16px;
  padding: 34px 42px;
  box-shadow: 0 10px 40px rgba(15, 23, 42, 0.08);
}
.dossier-head {
  border-bottom: 3px solid #0f172a;
  padding-bottom: 14px;
  margin-bottom: 16px;
}
.brandline {
  font-size: 11px;
  letter-spacing: 2.5px;
  color: #2563eb;
  font-weight: 800;
}
.dossier-head h1 {
  font-size: 34px;
  margin: 6px 0 12px;
  letter-spacing: 2px;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  font-size: 12px;
  color: #475569;
}
.meta b {
  color: #0f172a;
}
.lead {
  display: flex;
  justify-content: space-between;
  gap: 24px;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 18px 22px;
  background: #f8fafc;
}
.root {
  font-size: 27px;
  font-weight: 800;
  letter-spacing: 0.6px;
  margin: 3px 0 8px;
}
.lead p {
  margin: 0;
  font-size: 14px;
  line-height: 1.7;
  color: #334155;
}
.confidence-box {
  min-width: 140px;
  text-align: center;
  border-left: 1px solid #cbd5e1;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  justify-content: center;
}
.confidence-box strong {
  font-size: 34px;
  color: #1d4ed8;
}
.confidence-box span {
  font-size: 12px;
  color: #64748b;
}
.section {
  margin-top: 20px;
  border-top: 1px solid #e2e8f0;
  padding-top: 14px;
}
.section-label {
  font-size: 12px;
  letter-spacing: 1.6px;
  font-weight: 800;
  color: #2563eb;
  margin-bottom: 7px;
  text-transform: uppercase;
}
.section p {
  font-size: 13px;
  line-height: 1.65;
  color: #334155;
  margin: 4px 0;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.chip {
  font-family: ui-monospace, monospace;
  font-size: 10px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  border-radius: 4px;
  padding: 2px 5px;
}
.chip.unknown {
  background: #fee2e2;
  border-color: #fca5a5;
  color: #b91c1c;
}
.chips.small .chip {
  font-size: 9px;
}
.hint {
  font-size: 11px !important;
  color: #64748b !important;
}
.opinions {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.opinion {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 8px 10px;
  background: #fcfdff;
}
.op-head {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}
.op-head span {
  color: #1d4ed8;
  font-weight: 600;
}
.opinion p {
  font-size: 12px !important;
  margin: 4px 0 !important;
}
.alt {
  color: #b45309 !important;
}
.synthesis {
  background: #f1f5f9;
  border-left: 3px solid #2563eb;
  padding: 8px 10px;
  border-radius: 4px;
}
.plan-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
  margin-bottom: 6px;
}
.plan-grid > div {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 7px;
  padding: 7px 9px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.plan-grid small {
  font-size: 10px;
  color: #64748b;
  letter-spacing: 0.6px;
}
.plan-grid b {
  font-size: 12px;
  word-break: break-all;
}
.approval {
  font-size: 12px;
  padding: 6px 0;
  border-bottom: 1px dashed #e2e8f0;
  color: #334155;
}
.ack {
  display: inline-block;
  margin-left: 6px;
  background: #fef3c7;
  color: #92400e;
  padding: 1px 5px;
  border-radius: 3px;
  font-size: 10px;
  font-weight: 700;
}
.samples {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.sample {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 11px;
  align-items: center;
}
.sample small {
  color: #64748b;
  width: 50px;
}
.good {
  color: #15803d;
}
.bad {
  color: #b91c1c;
}
.neutral {
  color: #475569;
}
.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 24px;
}
.two-col ul {
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.7;
  color: #334155;
}
.foot {
  margin-top: 24px;
  border-top: 1px solid #e2e8f0;
  padding-top: 10px;
  font-size: 10px;
  color: #94a3b8;
  text-align: center;
  letter-spacing: 0.4px;
}
@media (max-width: 800px) {
  .opinions,
  .two-col {
    grid-template-columns: 1fr;
  }
  .dossier {
    padding: 20px;
  }
  .lead {
    flex-direction: column;
  }
  .confidence-box {
    border-left: none;
    border-top: 1px solid #cbd5e1;
    padding-left: 0;
    padding-top: 10px;
  }
}
@media print {
  .no-print {
    display: none !important;
  }
  .dossier {
    box-shadow: none;
    border: none;
    padding: 0;
  }
  .card-page {
    max-width: none;
  }
}
</style>
