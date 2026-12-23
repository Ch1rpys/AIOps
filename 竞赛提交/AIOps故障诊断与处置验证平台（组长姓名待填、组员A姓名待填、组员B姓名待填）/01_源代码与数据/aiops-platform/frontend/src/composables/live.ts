import { onMounted, onUnmounted, ref } from 'vue';

/**
 * 订阅后端 SSE revision 流：后端只发 audit_records 的最大 rowid（不含敏感内容）。
 * 组件收到 revision 后自行重新拉取自己的只读接口；SSE 不可用时以 2s 轮询兜底。
 */
export function useLiveRevision(onChange: () => void, fallbackMs = 2000) {
  const revision = ref(0);
  const connected = ref(false);
  let source: EventSource | null = null;
  let poll: ReturnType<typeof setInterval> | null = null;
  let stopped = false;
  let lastCall = 0;

  function fire(rowid: number) {
    const now = Date.now();
    revision.value = rowid;
    if (now - lastCall < 150) return;
    lastCall = now;
    onChange();
  }

  function connect() {
    if (stopped || typeof EventSource === 'undefined') return;
    source = new EventSource('/api/stream');
    source.onopen = () => {
      connected.value = true;
    };
    source.onerror = () => {
      connected.value = false;
    };
    source.addEventListener('revision', (event) => {
      try {
        const data = JSON.parse((event as MessageEvent).data) as { audit_rowid: number };
        fire(data.audit_rowid);
      } catch {
        /* ignore malformed heartbeat */
      }
    });
  }

  onMounted(() => {
    connect();
    poll = setInterval(() => {
      if (document.visibilityState !== 'visible') return;
      onChange();
    }, fallbackMs);
  });

  onUnmounted(() => {
    stopped = true;
    if (source) source.close();
    if (poll) clearInterval(poll);
  });

  return { revision, connected };
}
