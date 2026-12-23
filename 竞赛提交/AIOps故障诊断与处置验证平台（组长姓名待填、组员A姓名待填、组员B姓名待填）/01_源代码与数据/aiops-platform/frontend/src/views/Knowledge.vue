<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import {
  ElAlert,
  ElButton,
  ElInput,
  ElMessage,
  ElMessageBox,
  ElOption,
  ElSelect,
  ElSkeleton,
} from 'element-plus';
import { api, errorMessage } from '../api';
import { shortTimeLabel } from '../display';
import type { KnowledgeDoc, KnowledgeProposal, KnowledgeSearchResult } from '../types';

const docs = ref<KnowledgeDoc[]>([]);
const proposals = ref<KnowledgeProposal[]>([]);
const search = ref('');
const result = ref<KnowledgeSearchResult | null>(null);
const loading = ref(true);
const error = ref('');
const busy = ref('');
const activeDoc = ref<KnowledgeDoc | null>(null);
const scope = ref('');
const tab = ref<'docs' | 'proposals'>('docs');

function key(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

async function load() {
  loading.value = true;
  try {
    docs.value = await api.knowledgeDocs({ includeArchived: true });
    proposals.value = await api.knowledgeProposals();
    if (!activeDoc.value && docs.value.length)
      activeDoc.value = docs.value.find((d) => d.status === 'ACTIVE') ?? null;
    error.value = '';
  } catch (cause) {
    error.value = errorMessage(cause);
  } finally {
    loading.value = false;
  }
}
onMounted(load);

async function runSearch() {
  busy.value = 'search';
  try {
    result.value = await api.knowledgeSearch(search.value, scope.value || undefined);
    tab.value = 'docs';
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

const shownDocs = computed(() => docs.value.filter((d) => !scope.value || d.scope === scope.value));
const pendingProposals = computed(() => proposals.value.filter((p) => p.status === 'PROPOSED'));

async function decide(p: KnowledgeProposal, decision: 'accept' | 'reject') {
  if (decision === 'accept') {
    await ElMessageBox.confirm(
      '接受提案会新建或追加 Runbook 版本，旧版归档；此操作可追溯但不可撤销。',
      '确认接受提案',
      { type: 'warning' },
    );
  }
  busy.value = p.id;
  try {
    await api.decideProposal(p.id, decision, key('prop'));
    ElMessage.success(decision === 'accept' ? '提案已接受，Runbook 新版本已生效' : '提案已拒绝');
    await load();
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

async function reindex() {
  busy.value = 'reindex';
  try {
    const r = await api.knowledgeReindex();
    ElMessage.success(`已重建索引：${r.documents} 篇文档（${r.fts ? 'FTS5' : 'LIKE 回退'}）`);
  } catch (cause) {
    ElMessage.error(errorMessage(cause));
  } finally {
    busy.value = '';
  }
}

const kindLabel: Record<string, string> = {
  runbook: 'Runbook',
  postmortem: '复盘',
  policy: '制度/手册',
};
</script>

<template>
  <div class="knowledge-page">
    <header class="page-head">
      <div>
        <h1>组织记忆 · 知识库</h1>
        <p class="muted">
          只有人审发布才会进入知识库；Runbook 提案只有人工 accept 才生成新版本（旧版归档）。
        </p>
      </div>
      <ElButton :loading="busy === 'reindex'" @click="reindex">重建 FTS 索引</ElButton>
    </header>
    <ElAlert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <section class="search-bar">
      <ElInput
        v-model="search"
        placeholder="搜索 Runbook / 复盘 / 手册，例如：MySQL 恢复、探针"
        clearable
        @keyup.enter="runSearch"
      />
      <ElSelect v-model="scope" placeholder="全部范围" style="width: 170px">
        <ElOption label="全部范围" value="" />
        <ElOption label="通用 general" value="general" />
        <ElOption label="工作台 workbench" value="workbench" />
      </ElSelect>
      <ElButton type="primary" :loading="busy === 'search'" @click="runSearch">检索</ElButton>
    </section>
    <div class="tabs">
      <button :class="{ on: tab === 'docs' }" @click="tab = 'docs'">
        文档库 <b>{{ docs.length }}</b>
      </button>
      <button :class="{ on: tab === 'proposals' }" @click="tab = 'proposals'">
        Runbook 提案 <b>{{ pendingProposals.length }} 待审</b>
      </button>
    </div>

    <ElSkeleton v-if="loading" :rows="5" animated />

    <template v-else-if="tab === 'docs'">
      <section v-if="result" class="panel">
        <h2>
          检索结果
          <small
            >「{{ result.query }}」· {{ result.fts ? 'FTS5' : '可解释打分 / LIKE 回退' }}</small
          >
        </h2>
        <div v-if="!result.items.length" class="empty">
          没有命中；知识库可能还没有已发布复盘或 Runbook。
        </div>
        <div
          v-for="it in result.items"
          :key="it.doc_id"
          class="hit"
          @click="activeDoc = docs.find((d) => d.id === it.doc_id) ?? null"
        >
          <strong
            >{{ it.title }} <small>v{{ it.version }}</small></strong
          >
          <p>{{ it.snippet }}</p>
          <span class="meta"
            >{{ it.kind }} · {{ it.scope }} · score {{ it.score }} ·
            {{ it.sha256.slice(0, 10) }}</span
          >
        </div>
      </section>

      <div class="doc-layout">
        <section class="panel doc-list">
          <h2>
            文档 <small>{{ shownDocs.length }} 篇 · 含归档版本</small>
          </h2>
          <button
            v-for="d in shownDocs"
            :key="d.id"
            class="doc-item"
            :class="{ on: activeDoc?.id === d.id }"
            @click="activeDoc = d"
          >
            <span class="doc-kind">{{ kindLabel[d.kind] ?? d.kind }}</span>
            <strong>{{ d.title }}</strong>
            <small
              >v{{ d.version }} · {{ d.scope }} · {{ d.status }} ·
              {{ shortTimeLabel(d.updated_at) }}</small
            >
          </button>
          <div v-if="!shownDocs.length" class="empty">暂无文档</div>
        </section>
        <section class="panel doc-view">
          <template v-if="activeDoc">
            <div class="doc-meta">
              <span class="doc-kind">{{ kindLabel[activeDoc.kind] ?? activeDoc.kind }}</span>
              <span>v{{ activeDoc.version }} · {{ activeDoc.status }} · {{ activeDoc.scope }}</span>
              <span class="mono">{{ activeDoc.sha256.slice(0, 16) }}…</span>
            </div>
            <h2>{{ activeDoc.title }}</h2>
            <p class="muted">
              来源：{{ activeDoc.source_ref || '—' }} · 更新 {{ activeDoc.updated_at }}
            </p>
            <pre class="doc-content">{{ activeDoc.content }}</pre>
          </template>
          <div v-else class="empty">选择左侧文档查看全文</div>
        </section>
      </div>
    </template>

    <section v-else class="panel">
      <h2>知识提案 <small>人工 accept 前绝不生效</small></h2>
      <div v-if="!proposals.length" class="empty">
        暂无提案。终态工单生成复盘时，AI/规则复盘官可能提出 Runbook 增补。
      </div>
      <article v-for="p in proposals" :key="p.id" class="proposal" :class="p.status.toLowerCase()">
        <div class="proposal-head">
          <strong>{{ p.title }}</strong>
          <span class="status">{{ p.status }}</span>
        </div>
        <p class="muted">{{ p.rationale }}</p>
        <details>
          <summary>查看提案内容</summary>
          <pre class="doc-content">{{ p.proposed_content || '（空）' }}</pre>
        </details>
        <div class="proposal-foot">
          <span class="muted"
            >来源工单 {{ p.incident_id.slice(-8) }} · {{ shortTimeLabel(p.created_at) }}</span
          >
          <span v-if="p.status === 'PROPOSED'" class="proposal-actions">
            <ElButton
              size="small"
              type="primary"
              :loading="busy === p.id"
              @click="decide(p, 'accept')"
              >接受并生成新版本</ElButton
            >
            <ElButton size="small" :loading="busy === p.id" @click="decide(p, 'reject')"
              >拒绝</ElButton
            >
          </span>
        </div>
      </article>
    </section>
  </div>
</template>

<style scoped>
.knowledge-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.page-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: flex-start;
}
.page-head h1 {
  margin: 0 0 4px;
  font-size: 24px;
}
.muted {
  color: #64748b;
  font-size: 13px;
}
.search-bar {
  display: flex;
  gap: 8px;
  align-items: center;
}
.search-bar :deep(.el-input) {
  max-width: 520px;
}
.tabs {
  display: flex;
  gap: 8px;
}
.tabs button {
  border: 1px solid #cbd5e1;
  background: #fff;
  padding: 6px 14px;
  border-radius: 99px;
  cursor: pointer;
  font-size: 13px;
}
.tabs button.on {
  background: #0f172a;
  color: #fff;
  border-color: #0f172a;
}
.panel {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 14px 16px;
}
.panel h2 {
  font-size: 15px;
  margin: 0 0 8px;
}
.panel h2 small {
  font-weight: 400;
  color: #94a3b8;
  font-size: 12px;
}
.doc-layout {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}
.doc-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 640px;
  overflow: auto;
}
.doc-item {
  border: 1px solid #e2e8f0;
  background: #fff;
  border-radius: 8px;
  text-align: left;
  padding: 8px 10px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.doc-item.on {
  border-color: #3b82f6;
  background: #eff6ff;
}
.doc-item strong {
  font-size: 13px;
}
.doc-item small {
  color: #94a3b8;
  font-size: 11px;
}
.doc-kind {
  font-size: 10px;
  color: #2563eb;
  font-weight: 700;
  text-transform: uppercase;
}
.doc-view h2 {
  font-size: 20px;
}
.doc-meta {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11px;
  color: #64748b;
  margin-bottom: 4px;
}
.mono {
  font-family: ui-monospace, monospace;
}
.doc-content {
  white-space: pre-wrap;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 14px;
  font-size: 12.5px;
  line-height: 1.65;
  max-height: 520px;
  overflow: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}
.hit {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 8px 10px;
  margin-bottom: 6px;
  cursor: pointer;
}
.hit strong {
  font-size: 13px;
}
.hit strong small {
  color: #94a3b8;
  font-weight: 400;
}
.hit p {
  margin: 4px 0;
  font-size: 12px;
  color: #475569;
}
.hit .meta {
  font-size: 11px;
  color: #94a3b8;
}
.proposal {
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 10px 12px;
  margin-bottom: 10px;
}
.proposal.accepted {
  border-color: #86efac;
  background: #f0fdf4;
}
.proposal.rejected {
  opacity: 0.65;
}
.proposal-head {
  display: flex;
  justify-content: space-between;
  gap: 10px;
}
.proposal-head .status {
  font-size: 11px;
  font-weight: 700;
  color: #b45309;
}
.proposal-foot {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  align-items: center;
  margin-top: 8px;
}
.proposal-actions {
  display: flex;
  gap: 6px;
}
details summary {
  cursor: pointer;
  font-size: 12px;
  color: #2563eb;
  margin: 4px 0;
}
.empty {
  color: #94a3b8;
  font-size: 13px;
  padding: 12px 0;
}
@media (max-width: 1000px) {
  .doc-layout {
    grid-template-columns: 1fr;
  }
}
</style>
