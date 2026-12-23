<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { ElAlert, ElButton, ElMessage, ElSkeleton, ElTag } from 'element-plus';
import { api, errorMessage } from '../api';
import { scenarioName, shortId, shortTimeLabel } from '../display';
import type { DrillRun, DrillTemplate, ScenarioKey } from '../types';

const templates = ref<DrillTemplate[]>([]);
const runs = ref<DrillRun[]>([]);
const current = ref<DrillRun | null>(null);
const loading = ref(true);
const error = ref('');
const busy = ref('');
let timer: ReturnType<typeof setInterval> | undefined;

function key(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}
const activeStatus = new Set(['RUNNING', 'PAUSED', 'WAITING_APPROVAL']);
const statusTone: Record<string, string> = {
  RUNNING: 'primary',
  WAITING_APPROVAL: 'warning',
  PAUSED: 'info',
  COMPLETED: 'success',
  ABORTED: 'danger',
  INTERRUPTED: 'danger',
  FAILED: 'danger',
};
const stepLabels: Record<string, string> = {
  inject: '注入故障',
  alert_burst: '告警风暴',
  wait_terminal: '等待终态',
  delay: '等待间隔',
};

function stepSummary(step: DrillRun['steps'][number]) {
  if (step.kind === 'inject')
    return `${stepLabels.inject} · ${step.scenario ? scenarioName(step.scenario as ScenarioKey) : '—'}`;
  if (step.kind === 'alert_burst')
    return `${stepLabels.alert_burst} · ${step.pattern} × ${step.count ?? 120}`;
  if (step.kind === 'wait_terminal')
    return `${stepLabels.wait_terminal} · ≤${step.timeout_s ?? 600}s`;
  if (step.kind === 'delay') return `${stepLabels.delay} · ${step.seconds ?? 1}s`;
  return step.kind;
}

async function refresh() {
  try {
    runs.value = await api.drillRuns();
    const id = current.value?.id;
    if (id) {
      try {
        current.value = await api.drillRun(id);
      } catch {
        current.value = null;
      }
    }
    if (!current.value && runs.value.length) current.value = runs.value[0];
    error.value = '';
  } catch (cause) {
    error.value = errorMessage(cause);
  } finally {
    loading.value = false;
  }
}

async function load() {
  try {
    templates.value = await api.drillTemplates();
  } catch (cause) {
    error.value = errorMessage(cause);
  }
  await refresh();
}

onMounted(() => {
  load();
  timer = setInterval(() => {
    if (current.value && activeStatus.has(current.value.status)) refresh();
  }, 1200);
});
onUnmounted(() => {
  if (timer) clearInterval(timer);
});

async function select(run: DrillRun) {
  current.value = await api.drillRun(run.id);
}

async function start(template: DrillTemplate) {
  busy.value = `start:${template.id}`;
  try {
    const run = await api.startDrill(template.id, key('drill'));
    current.value = run;
    ElMessage.success('演练已启动。注入后请在工单页人工诊断并批准 — 演练永不自动批准。');
    await refresh();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

async function control(action: 'pause' | 'resume' | 'abort') {
  if (!current.value) return;
  busy.value = action;
  try {
    const id = current.value.id;
    if (action === 'pause') current.value = await api.pauseDrill(id, key('dp'));
    else if (action === 'resume') current.value = await api.resumeDrill(id, key('dr'));
    else current.value = await api.abortDrill(id, key('da'));
    await refresh();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

async function downloadReport() {
  if (!current.value) return;
  try {
    const md = await api.drillReportMarkdown(current.value.id);
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${current.value.id}-drill-report.md`;
    a.click();
    URL.revokeObjectURL(url);
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  }
}

const progress = computed(() => {
  if (!current.value) return 0;
  return Math.round((current.value.current_step / Math.max(1, current.value.steps.length)) * 100);
});
</script>

<template>
  <div class="drills-page">
    <header class="page-head">
      <div>
        <h1>混沌演练日 · GameDay</h1>
        <p class="muted">
          白名单步骤只调用现有注入接口；进入 WAITING_APPROVAL
          时演练停下等人批准。记分牌只用审计时间戳。
        </p>
      </div>
      <ElButton @click="refresh">刷新</ElButton>
    </header>
    <ElAlert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <section class="template-grid">
      <article v-for="t in templates" :key="t.id" class="template">
        <div class="template-top">
          <h2>{{ t.name }}</h2>
          <ElTag size="small" type="info">内置</ElTag>
        </div>
        <p class="muted">{{ t.description }}</p>
        <ol class="template-steps">
          <li v-for="(s, i) in t.steps" :key="i">{{ stepSummary(s) }}</li>
        </ol>
        <ElButton
          type="primary"
          :loading="busy === `start:${t.id}`"
          :disabled="!!current && activeStatus.has(current.status)"
          @click="start(t)"
          >开始演练</ElButton
        >
      </article>
      <div v-if="!templates.length" class="empty">暂无模板</div>
    </section>

    <ElSkeleton v-if="loading" :rows="6" animated />
    <div v-else class="drill-layout">
      <section class="panel run-list">
        <h2>
          演练记录 <small>{{ runs.length }}</small>
        </h2>
        <button
          v-for="r in runs"
          :key="r.id"
          class="run-item"
          :class="{ on: current?.id === r.id }"
          @click="select(r)"
        >
          <div class="run-top">
            <strong>{{ r.name }}</strong
            ><ElTag size="small" :type="statusTone[r.status] as never">{{ r.status }}</ElTag>
          </div>
          <small
            >{{ shortId(r.id) }} · {{ shortTimeLabel(r.created_at) }} · 步骤 {{ r.current_step }}/{{
              r.steps.length
            }}</small
          >
        </button>
        <div v-if="!runs.length" class="empty">还没有演练。选一个模板开始。</div>
      </section>

      <section v-if="current" class="panel run-detail">
        <div class="run-head">
          <div>
            <h2>
              {{ current.name }}
              <ElTag :type="statusTone[current.status] as never">{{ current.status }}</ElTag>
            </h2>
            <p class="muted">
              {{ shortId(current.id) }} · 步骤 {{ current.current_step }}/{{
                current.steps.length
              }}
              · 开始 {{ current.started_at }}
            </p>
          </div>
          <div class="run-actions">
            <ElButton
              v-if="current.status === 'RUNNING' || current.status === 'WAITING_APPROVAL'"
              :loading="busy === 'pause'"
              @click="control('pause')"
              >暂停</ElButton
            >
            <ElButton
              v-if="current.status === 'PAUSED'"
              type="primary"
              :loading="busy === 'resume'"
              @click="control('resume')"
              >恢复</ElButton
            >
            <ElButton
              v-if="activeStatus.has(current.status)"
              type="danger"
              plain
              :loading="busy === 'abort'"
              @click="control('abort')"
              >中止</ElButton
            >
            <ElButton @click="downloadReport">下载报告 .md</ElButton>
          </div>
        </div>
        <div class="progress"><div class="bar" :style="{ width: progress + '%' }"></div></div>

        <div v-if="current.status === 'WAITING_APPROVAL'" class="waiting-banner">
          ⏸ 等待人工审批。演练不会替你点“批准”；请到
          <RouterLink
            v-if="current.latest_incident"
            :to="`/incidents/${current.latest_incident.id}`"
            >当前工单 →</RouterLink
          >
          完成审批与复测，演练会自动继续。
        </div>
        <ElAlert
          v-if="current.error"
          :title="`${current.error.code} · ${current.error.message}`"
          type="error"
          :closable="false"
          show-icon
        />

        <ol class="steps">
          <li
            v-for="(s, i) in current.steps"
            :key="i"
            :class="{ done: i < current.current_step, doing: i === current.current_step }"
          >
            <span class="step-no">{{ i + 1 }}</span>
            <span class="step-text">{{ stepSummary(s) }}</span>
            <span class="step-state">{{
              i < current.current_step ? 'DONE' : i === current.current_step ? 'NOW' : 'WAIT'
            }}</span>
          </li>
        </ol>

        <div v-if="current.incident_ids.length" class="incident-links">
          <span class="muted">本轮工单：</span>
          <RouterLink v-for="iid in current.incident_ids" :key="iid" :to="`/incidents/${iid}`"
            >{{ shortId(iid) }} →</RouterLink
          >
        </div>

        <div v-if="current.score" class="score-panel">
          <h3>
            透明记分牌 <small>{{ current.score.note }}</small>
          </h3>
          <div class="score-grid">
            <div>
              <strong>{{ current.score.resolved }} / {{ current.score.total }}</strong
              ><span>恢复通过率</span>
            </div>
            <div>
              <strong>{{ current.score.avg_time_to_approval_s ?? '—' }}<small> s</small></strong
              ><span>平均审批等待</span>
            </div>
            <div>
              <strong>{{ current.score.avg_time_to_resolve_s ?? '—' }}<small> s</small></strong
              ><span>平均恢复耗时</span>
            </div>
            <div>
              <strong>{{ current.score.total_rounds }}</strong
              ><span>复测轮次</span>
            </div>
          </div>
          <table v-if="current.score.per_incident?.length" class="score-table">
            <thead>
              <tr>
                <th>工单</th>
                <th>场景</th>
                <th>状态</th>
                <th>轮次</th>
                <th>审批等待 / s</th>
                <th>复测终判</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="p in current.score.per_incident" :key="p.incident_id">
                <td>
                  <RouterLink :to="`/incidents/${p.incident_id}`">{{
                    shortId(p.incident_id)
                  }}</RouterLink>
                </td>
                <td>{{ scenarioName(p.scenario) }}</td>
                <td>{{ p.status }}</td>
                <td>{{ p.rounds }}</td>
                <td>{{ p.time_to_approval_s ?? '—' }}</td>
                <td>{{ p.verification_verdict ?? '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section v-else class="panel"><div class="empty">选择左侧演练查看详情</div></section>
    </div>
  </div>
</template>

<style scoped>
.drills-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.page-head h1 {
  margin: 0 0 4px;
  font-size: 24px;
}
.muted {
  color: #64748b;
  font-size: 13px;
}
.template-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 12px;
}
.template {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 14px 16px;
}
.template-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.template h2 {
  margin: 0;
  font-size: 16px;
}
.template-steps {
  font-size: 12px;
  color: #475569;
  padding-left: 18px;
  line-height: 1.8;
}
.drill-layout {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}
.panel {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 14px 16px;
}
.panel h2 {
  font-size: 16px;
  margin: 0 0 8px;
}
.panel h2 small {
  font-weight: 400;
  color: #94a3b8;
  font-size: 12px;
}
.run-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.run-item {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 8px 10px;
  background: #fff;
  text-align: left;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.run-item.on {
  border-color: #3b82f6;
  background: #eff6ff;
}
.run-top {
  display: flex;
  justify-content: space-between;
  gap: 6px;
  align-items: center;
}
.run-item small {
  color: #94a3b8;
  font-size: 11px;
}
.run-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.run-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.progress {
  height: 6px;
  border-radius: 99px;
  background: #e2e8f0;
  overflow: hidden;
  margin: 8px 0 12px;
}
.progress .bar {
  height: 100%;
  background: linear-gradient(90deg, #3b82f6, #22d3ee);
  transition: width 0.4s;
}
.waiting-banner {
  background: #fff7ed;
  border: 1px solid #fdba74;
  color: #9a3412;
  padding: 9px 12px;
  border-radius: 8px;
  font-size: 13px;
  margin-bottom: 10px;
}
.waiting-banner a {
  color: #b45309;
  font-weight: 700;
}
.steps {
  list-style: none;
  padding: 0;
  margin: 8px 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.steps li {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 10px;
  border: 1px solid #e2e8f0;
  border-radius: 7px;
  font-size: 13px;
  color: #64748b;
}
.steps li.done {
  background: #f0fdf4;
  border-color: #86efac;
  color: #166534;
}
.steps li.doing {
  background: #eff6ff;
  border-color: #60a5fa;
  color: #1d4ed8;
  font-weight: 600;
}
.step-no {
  display: inline-flex;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  align-items: center;
  justify-content: center;
  background: #e2e8f0;
  font-size: 11px;
  font-weight: 700;
}
.step-text {
  flex: 1;
}
.step-state {
  font-size: 10px;
  letter-spacing: 0.5px;
}
.incident-links {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  margin: 8px 0;
  font-size: 12px;
}
.incident-links a {
  color: #2563eb;
  text-decoration: none;
  font-family: ui-monospace, monospace;
}
.score-panel {
  margin-top: 12px;
  border-top: 1px solid #e2e8f0;
  padding-top: 10px;
}
.score-panel h3 {
  font-size: 15px;
  margin: 0 0 8px;
}
.score-panel h3 small {
  font-weight: 400;
  font-size: 11px;
  color: #94a3b8;
}
.score-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
}
.score-grid > div {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
}
.score-grid strong {
  font-size: 20px;
  color: #0f172a;
}
.score-grid span {
  font-size: 11px;
  color: #64748b;
}
.score-table {
  width: 100%;
  border-collapse: collapse;
  margin-top: 10px;
  font-size: 12px;
}
.score-table th,
.score-table td {
  text-align: left;
  padding: 5px 6px;
  border-bottom: 1px solid #f1f5f9;
}
.score-table a {
  color: #2563eb;
  text-decoration: none;
}
.empty {
  color: #94a3b8;
  font-size: 13px;
  padding: 12px 0;
}
@media (max-width: 1000px) {
  .drill-layout {
    grid-template-columns: 1fr;
  }
  .score-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
