<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { ElAlert, ElButton, ElSkeleton } from 'element-plus';
import { api, errorMessage } from '../api';
import { useLiveRevision } from '../composables/live';
import {
  rootCauseName,
  scenarioName,
  shortId,
  statusLabels,
  statusTone,
  timeLabel,
} from '../display';
import type { CommandState, Status } from '../types';

function statusLabelAny(s: string) {
  return statusLabels[s as Status] ?? s;
}

const state = ref<CommandState | null>(null);
const error = ref('');
const loading = ref(false);
const updatedAt = ref('');
let timer: ReturnType<typeof setTimeout> | undefined;

async function load() {
  try {
    state.value = await api.commandState();
    updatedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false });
    error.value = '';
  } catch (cause) {
    error.value = errorMessage(cause);
  } finally {
    loading.value = false;
  }
}
function scheduleLoad() {
  if (timer) clearTimeout(timer);
  timer = setTimeout(load, 200);
}
const { connected } = useLiveRevision(scheduleLoad, 3000);

onMounted(load);

const inc = computed(() => state.value?.incident ?? null);
const probes = computed(() => state.value?.environment?.probes ?? []);
const services = computed(() => Object.entries(state.value?.environment?.services ?? {}));
const groups = computed(() => state.value?.alerts?.groups ?? []);
const council = computed(() => state.value?.council ?? null);
const drill = computed(() => state.value?.drill ?? null);
const assignment = computed(() => state.value?.assignment?.current ?? null);
const envTone = computed(() => (state.value?.environment?.healthy ? 'ok' : 'warn'));

function stepReached(status: string | undefined, order: string[]) {
  return order.indexOf(status ?? '') >= 0;
}
const chain = [
  'INJECTED',
  'COLLECTING',
  'DIAGNOSING',
  'WAITING_APPROVAL',
  'EXECUTING',
  'VERIFYING',
  'RESOLVED',
];
const chainLabels = ['注入', '采证', '诊断', '待审批', '执行', '复测', '终态'];
function chainActive(index: number) {
  const s = inc.value?.status ?? '';
  if (s === 'Planning') return index === 2;
  const target = s === 'PLANNING' ? 'DIAGNOSING' : s;
  return stepReached(target, chain) ? index <= Math.max(0, chain.indexOf(target)) : index === 0;
}
</script>

<template>
  <div class="command-wall" data-testid="command-wall">
    <header class="cw-head">
      <div>
        <div class="cw-kicker">AIOps · INCIDENT COMMAND</div>
        <h1>事故指挥中枢</h1>
      </div>
      <div class="cw-head-right">
        <span class="cw-live" :class="{ on: connected }">{{
          connected ? '● LIVE' : '○ 轮询中'
        }}</span>
        <span v-if="inc" class="cw-mode" :class="inc.mode">{{ inc.mode }}</span>
        <span class="cw-updated">{{ updatedAt && `刷新 ${updatedAt}` }}</span>
        <RouterLink to="/alerts"><ElButton size="small">告警中心</ElButton></RouterLink>
        <RouterLink to="/drills"><ElButton size="small">演练中心</ElButton></RouterLink>
      </div>
    </header>

    <ElAlert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <ElSkeleton v-if="loading && !state" :rows="6" animated />
    <template v-else-if="state">
      <section class="cw-top">
        <div class="cw-kpi">
          <div class="cw-kpi-label">当前工单</div>
          <div class="cw-kpi-main">
            <RouterLink v-if="inc" :to="`/incidents/${inc.id}`" class="cw-link">{{
              shortId(inc.id)
            }}</RouterLink>
            <span v-else>暂无工单</span>
          </div>
          <div class="cw-kpi-sub">
            {{ inc ? scenarioName(inc.scenario_key) : '从告警或故障实验开始' }}
          </div>
        </div>
        <div class="cw-kpi">
          <div class="cw-kpi-label">处置阶段</div>
          <div class="cw-kpi-main">
            <span
              class="cw-status"
              :data-tone="inc ? statusTone(inc.status as Status) : 'neutral'"
              >{{ inc ? statusLabelAny(inc.status) : '—' }}</span
            >
          </div>
          <div class="cw-kpi-sub">
            {{ inc ? `根因：${inc.root_cause ? rootCauseName(inc.root_cause) : '待诊断'}` : '—' }}
          </div>
        </div>
        <div class="cw-kpi">
          <div class="cw-kpi-label">告警压缩</div>
          <div class="cw-kpi-main">
            {{ Math.round((state.alerts.compression_ratio ?? 0) * 100) }}%
          </div>
          <div class="cw-kpi-sub">
            {{ state.alerts.total_alerts }} 条原始 / {{ state.alerts.group_count }} 组 /
            {{ state.alerts.fingerprints }} 指纹
          </div>
        </div>
        <div class="cw-kpi">
          <div class="cw-kpi-label">环境 · {{ state.environment.world || 'offline' }}</div>
          <div class="cw-kpi-main" :class="envTone">
            {{ state.environment.healthy ? '基线健康' : '基线异常' }}
          </div>
          <div class="cw-kpi-sub">
            {{ probes.filter((p) => p.verdict === 'PASS').length }} / {{ probes.length }} 探针 PASS
          </div>
        </div>
        <div class="cw-kpi">
          <div class="cw-kpi-label">值班与 SLA</div>
          <div class="cw-kpi-main">{{ assignment ? assignment.assignee : '未派单' }}</div>
          <div class="cw-kpi-sub">
            <template v-if="assignment">
              {{ assignment.state }} ·
              {{
                assignment.sla_remaining_s != null
                  ? `剩余 ${Math.max(0, assignment.sla_remaining_s)}s`
                  : 'SLA —'
              }}
            </template>
            <template v-else>等待值班席位</template>
          </div>
        </div>
      </section>

      <section class="cw-chain">
        <div
          v-for="(label, i) in chainLabels"
          :key="label"
          class="cw-chain-step"
          :class="{ active: chainActive(i), done: inc && ['RESOLVED'].includes(inc.status) }"
        >
          <span class="cw-chain-no">{{ i + 1 }}</span>
          <span>{{ label }}</span>
        </div>
      </section>

      <section class="cw-grid">
        <div class="cw-col">
          <div class="cw-panel">
            <h2>四个服务 · 实时状态</h2>
            <div class="cw-services">
              <div
                v-for="[name, svc] in services"
                :key="name"
                class="cw-service"
                :class="{ bad: svc.state !== 'running' || svc.health !== 'healthy' }"
              >
                <strong>{{ name.replace('demo-', '') }}</strong>
                <span>{{ svc.state }} / {{ svc.health }}</span>
              </div>
              <div v-if="!services.length" class="cw-empty">环境状态不可用</div>
            </div>
            <div class="cw-probes">
              <span v-for="p in probes" :key="p.name" class="cw-probe" :class="p.verdict">{{
                p.name
              }}</span>
            </div>
          </div>
          <div class="cw-panel">
            <h2>处置计划 · 等待人批准</h2>
            <template v-if="inc?.plan">
              <div class="cw-plan-action">{{ inc.plan.action_id }}</div>
              <div class="cw-muted">
                目标：{{ inc.plan.target }} · 预期检查：{{
                  (inc.plan.expected_checks as string[] | undefined)?.join(', ') || '—'
                }}
              </div>
              <div class="cw-quote">{{ inc.plan.reason }}</div>
              <RouterLink :to="`/incidents/${inc.id}`" class="cw-cta">进入工单审批 →</RouterLink>
            </template>
            <div v-else class="cw-empty">暂无待审批计划</div>
          </div>
          <div class="cw-panel">
            <h2>最近工单</h2>
            <div v-for="it in state.latest_incidents" :key="it.id" class="cw-row">
              <RouterLink :to="`/incidents/${it.id}`" class="cw-link">{{
                shortId(it.id)
              }}</RouterLink>
              <span>{{ scenarioName(it.scenario_key) }}</span>
              <span class="cw-status" :data-tone="statusTone(it.status as never)">{{
                statusLabels[it.status as never] ?? it.status
              }}</span>
            </div>
          </div>
        </div>

        <div class="cw-col wide">
          <div class="cw-panel">
            <h2>告警风暴 → 聚合组</h2>
            <div v-for="g in groups" :key="g.id" class="cw-alert-group">
              <div>
                <strong>{{ g.title }}</strong>
                <div class="cw-muted">
                  {{ g.alert_count }} 条原始告警 · {{ g.rule_count }} 条规则 → 1 组
                </div>
              </div>
              <div class="cw-alert-meta">
                <span class="cw-sev" :class="g.severity">{{ g.severity }}</span>
                <span class="cw-badge">{{ g.status }}</span>
                <RouterLink v-if="g.incident_id" :to="`/incidents/${g.incident_id}`" class="cw-link"
                  >工单 →</RouterLink
                >
              </div>
            </div>
            <div v-if="!groups.length" class="cw-empty">暂无告警组 — 可在告警中心模拟风暴</div>
          </div>
          <div class="cw-panel">
            <h2>
              实时告警流 <span class="cw-count">{{ state.alerts.alerts.length }}</span>
            </h2>
            <div class="cw-feed">
              <div v-for="a in state.alerts.alerts" :key="a.id" class="cw-feed-row">
                <span class="cw-sev" :class="a.severity">{{ a.severity }}</span>
                <span class="cw-source">{{ a.source }}</span>
                <span class="cw-feed-title">{{ a.title }}</span>
                <span class="cw-count">×{{ a.count }}</span>
              </div>
              <div v-if="!state.alerts.alerts.length" class="cw-empty">暂无告警</div>
            </div>
          </div>
        </div>

        <div class="cw-col">
          <div class="cw-panel">
            <h2>专家会诊室</h2>
            <template v-if="council">
              <div class="cw-verdict" :class="council.verdict || ''">
                {{ council.verdict || council.status }}
              </div>
              <div class="cw-muted">
                {{ council.provider }} · {{ council.opinions.length }} 份意见
              </div>
              <div v-for="o in council.opinions" :key="o.role" class="cw-opinion">
                <strong>{{ o.role }}</strong>
                <span
                  >{{ rootCauseName(o.root_cause) }} ·
                  {{ Math.round((o.confidence ?? 0) * 100) }}%</span
                >
              </div>
              <div v-if="council.synthesis" class="cw-quote">{{ council.synthesis.summary }}</div>
            </template>
            <div v-else class="cw-empty">等待工单进入待审批后在工单页召开会诊</div>
          </div>
          <div class="cw-panel">
            <h2>混沌演练日</h2>
            <template v-if="drill">
              <div class="cw-plan-action small">{{ drill.name }}</div>
              <div class="cw-muted">
                状态 {{ drill.status }} · 步骤 {{ drill.current_step }}/{{ drill.steps.length }}
              </div>
              <div v-if="drill.score" class="cw-score">
                通过 {{ drill.score.resolved }}/{{ drill.score.total }} · 平均恢复
                {{ drill.score.avg_time_to_resolve_s ?? '—' }}s
              </div>
            </template>
            <div v-else class="cw-empty">暂无演练 — 去演练中心开始</div>
            <RouterLink to="/drills" class="cw-cta">演练中心 →</RouterLink>
          </div>
          <div class="cw-panel">
            <h2>最近时间</h2>
            <div class="cw-muted">最近采样 {{ timeLabel(new Date().toISOString()) }}</div>
            <div class="cw-quote">
              本大屏只读；审批、拒绝和会诊均在工单页完成。数据来自 SSE revision 触发的只读查询。
            </div>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.command-wall {
  background: #07111f;
  color: #dbe7f5;
  margin: -20px;
  padding: 22px 26px 30px;
  min-height: calc(100vh - 48px);
  font-family: 'PingFang SC', 'Microsoft YaHei', Arial, sans-serif;
}
.cw-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  gap: 16px;
  border-bottom: 1px solid #1e3350;
  padding-bottom: 12px;
}
.cw-kicker {
  color: #4d8bd6;
  font-size: 11px;
  letter-spacing: 2px;
  font-weight: 700;
}
.cw-head h1 {
  font-size: 28px;
  margin: 4px 0 0;
  color: #f2f7ff;
  letter-spacing: 1px;
}
.cw-head-right {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
}
.cw-live {
  font-size: 12px;
  color: #8196ae;
}
.cw-live.on {
  color: #4ade80;
}
.cw-mode {
  padding: 2px 8px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 700;
  background: #1d4ed8;
  color: #fff;
}
.cw-mode.SIL {
  background: #b45309;
}
.cw-updated {
  color: #6f86a0;
  font-size: 12px;
}
.cw-top {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 10px;
  margin-top: 14px;
}
.cw-kpi {
  background: #0d1c2e;
  border: 1px solid #1c3350;
  border-radius: 6px;
  padding: 10px 12px;
  min-height: 76px;
}
.cw-kpi-label {
  color: #6f8bab;
  font-size: 12px;
}
.cw-kpi-main {
  font-size: 21px;
  font-weight: 700;
  color: #f2f7ff;
  margin: 4px 0;
}
.cw-kpi-main.ok {
  color: #4ade80;
}
.cw-kpi-main.warn {
  color: #fbbf24;
}
.cw-kpi-sub {
  font-size: 12px;
  color: #8095b0;
}
.cw-status {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 3px;
  font-size: 12px;
  background: #213a5c;
  color: #dbeafe;
}
.cw-status[data-tone='success'] {
  background: #14532d;
  color: #bbf7d0;
}
.cw-status[data-tone='warning'] {
  background: #78350f;
  color: #fde68a;
}
.cw-status[data-tone='danger'] {
  background: #7f1d1d;
  color: #fecaca;
}
.cw-chain {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: 6px;
  margin: 12px 0;
}
.cw-chain-step {
  display: flex;
  align-items: center;
  gap: 6px;
  background: #0d1c2e;
  border: 1px solid #1c3350;
  padding: 7px 10px;
  border-radius: 4px;
  color: #6f86a0;
  font-size: 13px;
}
.cw-chain-step.active {
  border-color: #3b82f6;
  color: #93c5fd;
  background: #102a4c;
}
.cw-chain-step.done {
  border-color: #15803d;
  color: #86efac;
}
.cw-chain-no {
  display: inline-flex;
  width: 20px;
  height: 20px;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: #1e3a5f;
  color: #dbeafe;
  font-size: 11px;
  font-weight: 700;
}
.cw-grid {
  display: grid;
  grid-template-columns: 1.1fr 1.25fr 1fr;
  gap: 12px;
}
.cw-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.cw-panel {
  background: #0b192b;
  border: 1px solid #1c3350;
  border-radius: 6px;
  padding: 12px 14px;
}
.cw-panel h2 {
  margin: 0 0 9px;
  font-size: 14px;
  color: #93c5fd;
  font-weight: 700;
  letter-spacing: 0.4px;
}
.cw-services {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
}
.cw-service {
  display: flex;
  justify-content: space-between;
  gap: 6px;
  font-size: 12px;
  background: #0f2238;
  padding: 6px 8px;
  border-radius: 4px;
  border-left: 3px solid #22c55e;
}
.cw-service.bad {
  border-left-color: #ef4444;
  color: #fca5a5;
}
.cw-service span {
  color: #8fa6c2;
}
.cw-probes {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 8px;
}
.cw-probe {
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 3px;
  background: #0f2238;
  color: #cbd5e1;
}
.cw-probe.FAIL {
  background: #4c1d1d;
  color: #fca5a5;
}
.cw-probe.UNKNOWN {
  background: #4a3209;
  color: #fde68a;
}
.cw-plan-action {
  font-size: 16px;
  font-weight: 700;
  color: #f2f7ff;
  word-break: break-all;
}
.cw-plan-action.small {
  font-size: 13px;
}
.cw-muted {
  color: #8095b0;
  font-size: 12px;
  margin: 3px 0;
  line-height: 1.5;
}
.cw-quote {
  color: #a9bdd5;
  font-size: 12px;
  line-height: 1.55;
  border-left: 2px solid #2f5786;
  padding-left: 8px;
  margin: 7px 0;
}
.cw-cta {
  display: inline-block;
  margin-top: 6px;
  color: #60a5fa;
  font-size: 12px;
  text-decoration: none;
}
.cw-link {
  color: #60a5fa;
  text-decoration: none;
}
.cw-row {
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 12px;
  padding: 4px 0;
  border-bottom: 1px dashed #18314f;
}
.cw-alert-group {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 0;
  border-bottom: 1px dashed #18314f;
  font-size: 13px;
}
.cw-alert-meta {
  display: flex;
  gap: 6px;
  align-items: center;
  white-space: nowrap;
}
.cw-sev {
  font-size: 10px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 3px;
  background: #334155;
}
.cw-sev.P1 {
  background: #991b1b;
  color: #fecaca;
}
.cw-sev.P2 {
  background: #854d0e;
  color: #fef3c7;
}
.cw-badge {
  font-size: 10px;
  color: #93c5fd;
}
.cw-feed {
  max-height: 300px;
  overflow: auto;
}
.cw-feed-row {
  display: flex;
  gap: 6px;
  align-items: center;
  font-size: 12px;
  padding: 4px 0;
  border-bottom: 1px solid #12273f;
}
.cw-source {
  color: #6f8bab;
  width: 42px;
  flex: none;
}
.cw-feed-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cw-count {
  color: #fbbf24;
  font-size: 11px;
}
.cw-verdict {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 3px;
  font-size: 12px;
  font-weight: 700;
  background: #1e3a5f;
  margin-bottom: 4px;
}
.cw-verdict.agree {
  background: #14532d;
  color: #bbf7d0;
}
.cw-verdict.disagree {
  background: #7f1d1d;
  color: #fecaca;
}
.cw-verdict.split {
  background: #78350f;
  color: #fde68a;
}
.cw-opinion {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  padding: 4px 0;
  border-bottom: 1px dashed #18314f;
}
.cw-opinion span {
  color: #94a3b8;
}
.cw-empty {
  color: #5f7994;
  font-size: 12px;
  padding: 5px 0;
}
.cw-score {
  color: #86efac;
  font-size: 12px;
  margin-top: 4px;
}
@media (max-width: 1200px) {
  .cw-top {
    grid-template-columns: repeat(2, 1fr);
  }
  .cw-grid {
    grid-template-columns: 1fr;
  }
  .cw-chain {
    grid-template-columns: repeat(4, 1fr);
  }
}
</style>
