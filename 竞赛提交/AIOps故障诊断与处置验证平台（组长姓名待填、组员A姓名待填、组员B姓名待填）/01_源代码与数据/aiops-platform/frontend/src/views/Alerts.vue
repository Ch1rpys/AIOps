<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import {
  ElAlert,
  ElButton,
  ElCheckbox,
  ElInputNumber,
  ElMessage,
  ElOption,
  ElSelect,
  ElSkeleton,
} from 'element-plus';
import { api, errorMessage } from '../api';
import { shortTimeLabel } from '../display';
import type { AlertsOverview, OncallShift } from '../types';

const overview = ref<AlertsOverview | null>(null);
const shifts = ref<OncallShift[]>([]);
const loading = ref(true);
const error = ref('');
const busy = ref(false);
const pattern = ref('mysql_burst');
const count = ref(120);
const autoLink = ref(true);
const selectedGroup = ref<string>('');

const patterns = [
  { value: 'mysql_burst', label: 'MySQL 停止' },
  { value: 'redis_burst', label: 'Redis 停止' },
  { value: 'nginx_502_burst', label: 'Nginx 502' },
  { value: 'nginx_upstream_burst', label: 'Nginx 上游错误' },
  { value: 'app_500_burst', label: '应用 500' },
  { value: 'dual_burst', label: 'MySQL + Redis 双故障' },
];
const activeShifts = computed(() => shifts.value.filter((s) => s.active));
const selected = computed(
  () => overview.value?.groups.find((g) => g.id === selectedGroup.value) ?? null,
);
const selectedAlerts = computed(
  () => overview.value?.alerts.filter((x) => x.group_id === selectedGroup.value) ?? [],
);

function key(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

async function load() {
  loading.value = true;
  try {
    overview.value = await api.alertsOverview();
    shifts.value = (await api.oncallRoster()).shifts;
    error.value = '';
  } catch (cause) {
    error.value = errorMessage(cause);
  } finally {
    loading.value = false;
  }
}
onMounted(load);

async function simulate() {
  busy.value = true;
  try {
    const result = await api.simulateAlerts(pattern.value, key('sim'), {
      count: count.value,
      autoLink: autoLink.value,
    });
    ElMessage.success(
      result.incident_id
        ? `已生成 ${result.simulated_raw_count} 条原始告警并转成工单 ${result.incident_id.slice(-8)}`
        : `已生成 ${result.simulated_raw_count} 条告警，聚合为 ${result.group_count} 组`,
    );
    await load();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = false;
  }
}

async function convert(groupId: string) {
  busy.value = true;
  try {
    const result = await api.alertGroupToIncident(groupId, key('conv'));
    ElMessage.success(`已转工单 ${result.incident_id.slice(-8)}（仍走基线健康与故障确认门禁）`);
    await load();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = false;
  }
}

async function openGroup(id: string) {
  selectedGroup.value = selectedGroup.value === id ? '' : id;
}
</script>

<template>
  <div class="alerts-page">
    <header class="page-head">
      <div>
        <h1>告警聚合中心</h1>
        <p class="muted">
          告警只是怀疑。指纹去重 → 风暴聚合 → 健康门禁 → 真实工单；噪声组永不自动成单。
        </p>
      </div>
      <ElButton :loading="loading" @click="load">刷新</ElButton>
    </header>
    <ElAlert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <section class="panel sim-panel">
      <h2>模拟告警风暴 <span class="tag">可重复 · 确定性 seed</span></h2>
      <div class="sim-row">
        <ElSelect v-model="pattern" style="width: 200px">
          <ElOption v-for="p in patterns" :key="p.value" :label="p.label" :value="p.value" />
        </ElSelect>
        <ElInputNumber v-model="count" :min="10" :max="1000" :step="10" />
        <span class="muted">条原始告警</span>
        <ElCheckbox v-model="autoLink">自动转工单（仍要过健康/故障确认门禁）</ElCheckbox>
        <ElButton type="primary" :loading="busy" @click="simulate">生成风暴</ElButton>
      </div>
      <p class="hint">
        模拟器按 70% 强规则 / 20% 辅助规则 / 10% 噪声生成；同一 fingerprint 只累加 count，初始带 4
        个虚拟值班席位。
      </p>
    </section>

    <ElSkeleton v-if="loading && !overview" :rows="5" animated />
    <template v-else-if="overview">
      <section class="stat-grid">
        <div class="stat">
          <span>原始告警</span><strong>{{ overview.total_alerts }}</strong
          ><em>count 求和</em>
        </div>
        <div class="stat">
          <span>指纹去重</span><strong>{{ overview.fingerprints }}</strong
          ><em>唯一 fingerprint</em>
        </div>
        <div class="stat">
          <span>告警组</span><strong>{{ overview.group_count }}</strong
          ><em>风暴塌缩</em>
        </div>
        <div class="stat highlight">
          <span>压缩比</span><strong>{{ Math.round(overview.compression_ratio * 100) }}%</strong
          ><em>1 − 组 / 原始条数</em>
        </div>
      </section>

      <section class="panel">
        <h2>
          告警组 <span class="tag">{{ overview.groups.length }} 组</span>
        </h2>
        <div class="group-table">
          <div class="group-head">
            <span>告警组</span><span>级别</span><span>原始 / 规则</span><span>状态</span
            ><span>建议场景</span><span>操作</span>
          </div>
          <template v-for="g in overview.groups" :key="g.id">
            <div class="group-row" :class="{ open: selectedGroup === g.id }">
              <button class="group-title" @click="openGroup(g.id)">
                <strong>{{ g.title }}</strong>
                <small>{{ g.summary }}</small>
              </button>
              <span class="sev" :class="g.severity">{{ g.severity }}</span>
              <span>{{ g.alert_count }} / {{ g.rule_count }}</span>
              <span class="state" :class="g.status">{{ g.status }}</span>
              <span>{{ g.suggested_scene ?? '—噪声/无场景—' }}</span>
              <span class="actions">
                <RouterLink v-if="g.incident_id" :to="`/incidents/${g.incident_id}`"
                  >查看工单 →</RouterLink
                >
                <ElButton
                  v-else-if="g.status === 'OPEN' && g.suggested_scene"
                  size="small"
                  type="primary"
                  :loading="busy"
                  @click="convert(g.id)"
                  >转工单</ElButton
                >
                <span v-else class="muted">不可成单</span>
              </span>
            </div>
          </template>
          <div v-if="!overview.groups.length" class="empty">暂无告警组。先模拟一场风暴。</div>
        </div>
      </section>

      <section v-if="selected" class="panel">
        <h2>{{ selected.title }} · {{ selected.alert_count }} 条</h2>
        <div class="alert-list">
          <div v-for="a in selectedAlerts" :key="a.id" class="alert-row">
            <span class="sev" :class="a.severity">{{ a.severity }}</span>
            <span class="source">{{ a.source }}</span>
            <span class="title">{{ a.title }}</span>
            <span class="muted">×{{ a.count }} · {{ shortTimeLabel(a.last_seen_at) }}</span>
          </div>
        </div>
      </section>

      <section class="panel">
        <h2>
          值班席位 <span class="tag">{{ activeShifts.length }} 人当前在岗</span>
        </h2>
        <div class="shifts">
          <div v-for="s in shifts" :key="s.id" class="shift" :class="{ active: s.active }">
            <span class="dot"></span>
            <strong>{{ s.display_name }}</strong>
            <span class="muted">{{ s.role }}</span>
            <span class="muted">{{ s.active ? '在岗' : '未在岗' }}</span>
          </div>
        </div>
        <p class="hint">
          工单创建时自动派给 primary 值班员；SLA
          超时由值班长在工单页升级。值班是业务元数据，不是安全身份。
        </p>
      </section>
    </template>
  </div>
</template>

<style scoped>
.alerts-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}
.page-head h1 {
  margin: 0 0 4px;
  font-size: 24px;
}
.muted {
  color: #64748b;
  font-size: 13px;
}
.hint {
  color: #94a3b8;
  font-size: 12px;
  margin: 6px 0 0;
}
.panel {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 16px 18px;
}
.panel h2 {
  font-size: 15px;
  margin: 0 0 10px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.tag {
  font-size: 11px;
  font-weight: 500;
  background: #eff6ff;
  color: #2563eb;
  padding: 2px 7px;
  border-radius: 99px;
}
.sim-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
}
.stat {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.stat span {
  font-size: 12px;
  color: #64748b;
}
.stat strong {
  font-size: 26px;
  color: #0f172a;
}
.stat em {
  font-size: 11px;
  color: #94a3b8;
  font-style: normal;
}
.stat.highlight {
  border-color: #7dd3fc;
  background: #f0f9ff;
}
.group-head,
.group-row {
  display: grid;
  grid-template-columns: minmax(220px, 1.8fr) 60px 100px 90px 140px minmax(120px, 0.8fr);
  gap: 8px;
  align-items: center;
  padding: 8px 6px;
}
.group-head {
  font-size: 12px;
  color: #64748b;
  border-bottom: 1px solid #e2e8f0;
}
.group-row {
  border-bottom: 1px solid #f1f5f9;
  font-size: 13px;
}
.group-row.open {
  background: #f8fafc;
}
.group-title {
  background: none;
  border: none;
  text-align: left;
  padding: 0;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.group-title strong {
  font-size: 13px;
  color: #0f172a;
}
.group-title small {
  font-size: 11px;
  color: #94a3b8;
}
.sev {
  display: inline-block;
  width: fit-content;
  font-size: 11px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 4px;
  background: #e2e8f0;
  color: #334155;
}
.sev.P1 {
  background: #fee2e2;
  color: #b91c1c;
}
.sev.P2 {
  background: #fef3c7;
  color: #b45309;
}
.sev.P3 {
  background: #e0f2fe;
  color: #0369a1;
}
.state {
  font-size: 12px;
  font-weight: 600;
  color: #475569;
}
.state.OPEN {
  color: #b45309;
}
.state.LINKED {
  color: #15803d;
}
.state.NOISE {
  color: #94a3b8;
}
.actions a {
  color: #2563eb;
  text-decoration: none;
  font-weight: 600;
}
.shifts {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.shift {
  display: flex;
  gap: 6px;
  align-items: center;
  border: 1px solid #e2e8f0;
  padding: 6px 10px;
  border-radius: 8px;
  font-size: 13px;
}
.shift .dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #cbd5e1;
}
.shift.active .dot {
  background: #22c55e;
}
.alert-row {
  display: flex;
  gap: 10px;
  align-items: center;
  font-size: 13px;
  padding: 5px 0;
  border-bottom: 1px dashed #e2e8f0;
}
.alert-row .source {
  width: 50px;
  color: #64748b;
}
.alert-row .title {
  flex: 1;
}
.source {
  color: #64748b;
}
.empty {
  color: #94a3b8;
  font-size: 13px;
  padding: 10px 0;
}
@media (max-width: 1100px) {
  .stat-grid {
    grid-template-columns: repeat(2, 1fr);
  }
  .group-head {
    display: none;
  }
  .group-row {
    grid-template-columns: 1fr 60px;
  }
}
</style>
