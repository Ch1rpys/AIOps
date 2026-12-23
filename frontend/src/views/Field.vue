<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue';
import { ElAlert, ElButton, ElMessage, ElSkeleton } from 'element-plus';
import { api, errorMessage } from '../api';
import { adminToken } from '../composables/session';
import { scenarioName, shortId, statusLabels } from '../display';
import type { AssignmentSummary, Incident, IncidentSummary } from '../types';

interface Card {
  item: IncidentSummary;
  detail: Incident | null;
  assignment: AssignmentSummary | null;
}

const cards = ref<Card[]>([]);
const loading = ref(true);
const error = ref('');
const busyId = ref('');
let timer: ReturnType<typeof setInterval> | undefined;

const terminal = new Set(['RESOLVED', 'FAILED', 'UNKNOWN', 'CANCELLED', 'ERROR', 'BLOCKED']);

function newKey(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

async function load() {
  try {
    const list = (await api.incidents({ limit: 60 }))
      .filter((i) => !terminal.has(i.status))
      .slice(0, 8);
    const next: Card[] = [];
    for (const item of list) {
      try {
        const detail = await api.incident(item.id);
        let assignment: AssignmentSummary | null = null;
        try {
          assignment = await api.incidentAssignment(item.id);
        } catch {
          assignment = null;
        }
        next.push({ item, detail, assignment });
      } catch {
        /* vanished */
      }
    }
    cards.value = next;
    error.value = '';
  } catch (cause) {
    error.value = errorMessage(cause);
  } finally {
    loading.value = false;
  }
}
onMounted(() => {
  load();
  timer = setInterval(load, 5000);
});
onUnmounted(() => {
  if (timer) clearInterval(timer);
});

async function ack(id: string) {
  busyId.value = id;
  try {
    await api.ackIncident(id, newKey('ack'));
    ElMessage.success('已接单');
    await load();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busyId.value = '';
  }
}

async function decide(id: string, planId: string, decision: 'approve' | 'reject') {
  if (!adminToken.value) {
    ElMessage.warning('请在右上角设置里粘贴 ADMIN_TOKEN 后再审批');
    return;
  }
  if (
    decision === 'approve' &&
    !window.confirm('确认按当前计划执行？会诊有异议时会提示你到工单页确认。')
  )
    return;
  busyId.value = id;
  try {
    await api.approve(
      id,
      planId,
      decision,
      decision === 'approve' ? '手机现场端批准' : '手机现场端拒绝',
    );
    ElMessage.success(decision === 'approve' ? '已批准，等待服务端复测' : '已拒绝');
    await load();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busyId.value = '';
  }
}
</script>

<template>
  <div class="field-page">
    <header class="field-head">
      <div class="field-brand">⚡ AIOps 现场端</div>
      <RouterLink to="/lab" class="field-link">工作台 →</RouterLink>
    </header>
    <ElAlert
      v-if="!adminToken"
      title="当前为只读：请在电脑端右上角「设置」获取 ADMIN_TOKEN，再在手机端同位置粘贴。"
      type="warning"
      :closable="false"
      show-icon
      class="field-alert"
    />
    <ElAlert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <ElSkeleton v-if="loading" :rows="4" animated />

    <template v-else>
      <div v-if="!cards.length" class="field-empty">
        现在没有待处理工单。可在告警中心模拟风暴生成工单。
      </div>
      <article v-for="c in cards" :key="c.item.id" class="field-card">
        <div class="field-card-top">
          <div>
            <div class="field-scenario">{{ scenarioName(c.item.scenario_key) }}</div>
            <RouterLink :to="`/incidents/${c.item.id}`" class="field-id">{{
              shortId(c.item.id)
            }}</RouterLink>
          </div>
          <span class="field-status">{{ statusLabels[c.item.status] ?? c.item.status }}</span>
        </div>

        <div v-if="c.assignment" class="field-row">
          <span
            >值班：<strong>{{ c.assignment.current?.assignee ?? '未派单' }}</strong></span
          >
          <span
            v-if="c.assignment.current"
            class="field-sla"
            :class="{ overdue: c.assignment.current.overdue }"
          >
            SLA 剩余 {{ Math.max(0, c.assignment.current.sla_remaining_s ?? 0) }}s
          </span>
        </div>

        <div v-if="c.detail?.detail.diagnosis" class="field-diag">
          根因：<strong>{{ c.detail.detail.diagnosis.root_cause }}</strong>
          <div class="field-summary">{{ c.detail.detail.diagnosis.summary }}</div>
        </div>

        <div class="field-actions">
          <ElButton
            v-if="c.assignment?.current?.state === 'ASSIGNED'"
            type="primary"
            :loading="busyId === c.item.id"
            @click="ack(c.item.id)"
            >接单</ElButton
          >
          <template v-if="c.item.status === 'WAITING_APPROVAL' && c.detail?.detail.plan_id">
            <ElButton
              type="success"
              :loading="busyId === c.item.id"
              @click="decide(c.item.id, c.detail.detail.plan_id, 'approve')"
              >批准并执行</ElButton
            >
            <ElButton
              type="danger"
              plain
              :loading="busyId === c.item.id"
              @click="decide(c.item.id, c.detail.detail.plan_id, 'reject')"
              >拒绝</ElButton
            >
          </template>
          <RouterLink :to="`/incidents/${c.item.id}`" class="field-more">{{
            c.item.status === 'WAITING_APPROVAL' ? '看会诊/异议 →' : '查看详情 →'
          }}</RouterLink>
        </div>
        <div v-if="c.item.status === 'WAITING_APPROVAL'" class="field-note">
          若专家会诊与诊断不一致，后端要求到工单页显式确认异议并填写意见。
        </div>
      </article>
    </template>
  </div>
</template>

<style scoped>
.field-page {
  max-width: 560px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-bottom: 32px;
}
.field-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 4px 2px 8px;
  border-bottom: 1px solid #e2e8f0;
}
.field-brand {
  font-size: 20px;
  font-weight: 800;
  letter-spacing: 0.3px;
}
.field-link,
.field-more {
  color: #2563eb;
  text-decoration: none;
  font-size: 13px;
  font-weight: 600;
}
.field-card {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  padding: 14px;
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
}
.field-card-top {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: flex-start;
}
.field-scenario {
  font-size: 17px;
  font-weight: 700;
}
.field-id {
  font-size: 12px;
  color: #64748b;
  text-decoration: none;
  font-family: ui-monospace, monospace;
}
.field-status {
  font-size: 12px;
  background: #eff6ff;
  color: #1d4ed8;
  border-radius: 99px;
  padding: 3px 10px;
  white-space: nowrap;
}
.field-row {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
  margin-top: 10px;
  color: #475569;
}
.field-sla.overdue {
  color: #dc2626;
  font-weight: 700;
}
.field-diag {
  margin-top: 10px;
  font-size: 13px;
  background: #f8fafc;
  border-left: 3px solid #60a5fa;
  padding: 8px 10px;
  border-radius: 4px;
}
.field-summary {
  color: #64748b;
  font-size: 12px;
  margin-top: 4px;
  line-height: 1.5;
}
.field-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
  align-items: center;
}
.field-more {
  margin-left: auto;
}
.field-note {
  color: #b45309;
  font-size: 11px;
  margin-top: 8px;
}
.field-empty {
  text-align: center;
  color: #94a3b8;
  padding: 40px 0;
  font-size: 14px;
}
.field-alert {
  font-size: 12px;
}
</style>
