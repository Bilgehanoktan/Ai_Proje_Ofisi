// Arka ucun yayınladığı adlandırılmış SSE olaylarının tek listesi. Adlandırılmış olaylar yalnız
// addEventListener ile yakalanır; listede olmayan olay tarayıcıda sessizce düşer.
export const SUPPORTED_SSE_EVENTS = [
  // Kernel outbox
  'InstallationBootstrapped',
  'ObjectiveCreated',
  'PlanCreated',
  'TaskCreated',
  'Migration087Verified',
  // Ofis sunucusu ve görev kuyruğu
  'OfficeLiveReady',
  'OfficeTaskQueued',
  'WorkerTaskClaimed',
  'WorkerTaskAccepted',
  'WorkerTaskRejected',
  'WorkerTaskError',
  // Ajan örnekleri ve CEO delegasyonu
  'AgentInstanceAssigned',
  'AgentInstanceAssignFailed',
  'AgentInstanceReleased',
  'CeoDelegatedSubtasks',
  'CeoFinalReportReady',
  'CeoRevisionDispatched',
  // Ürün hafızası (MOD-012)
  'MemoryCandidateCreated',
  'MemoryCandidateVerified',
  'MemoryPromoted',
  'MemoryRejected',
  'MemoryReproposed',
  'MemoryDeprecated',
  'MemorySummaryUpdated',
  // Bütçe ve dış etkiler (MOD-014)
  'BudgetSettled',
  'ExternalEffectCommitted',
  'ExternalEffectReverted',
  'ExternalEffectUnknown',
  'ExternalEffectReconciled',
];

export function createOfficeEventStream({
  tenantId,
  onEvent,
  onResyncRequired,
  onOpen,
  onError,
}) {
  let es = null;
  const storageKey = tenantId ? `office_sse_last_event_id_${tenantId}` : null;
  let lastEventId = 0;
  if (storageKey && typeof sessionStorage !== 'undefined') {
    const saved = Number.parseInt(sessionStorage.getItem(storageKey) || '0', 10);
    if (Number.isFinite(saved) && saved > 0) {
      lastEventId = saved;
    }
  }

  function connect() {
    if (!tenantId || typeof EventSource === 'undefined') return;
    if (es) es.close();
    const qs = new URLSearchParams({ tenant_id: tenantId, last_event_id: String(lastEventId) });
    es = new EventSource(`/api/events?${qs.toString()}`);

    es.onopen = () => {
      if (onOpen) onOpen();
    };

    const handleEvent = (ev) => {
      if (ev.lastEventId) {
        const parsed = Number.parseInt(ev.lastEventId, 10);
        if (Number.isFinite(parsed)) {
          if (parsed <= lastEventId) {
            return;
          }
          lastEventId = parsed;
          if (storageKey && typeof sessionStorage !== 'undefined') {
            sessionStorage.setItem(storageKey, String(lastEventId));
          }
        }
      }
      if (onEvent) onEvent(ev);
    };

    es.onmessage = handleEvent;
    SUPPORTED_SSE_EVENTS.forEach((eventType) => {
      es.addEventListener(eventType, handleEvent);
    });

    es.addEventListener('resync_required', () => {
      if (onResyncRequired) onResyncRequired();
    });

    es.onerror = () => {
      if (onError) onError(es?.readyState ?? 2);
    };
  }

  function close() {
    if (es) {
      es.close();
      es = null;
    }
  }

  function getState() {
    return es ? es.readyState : 2;
  }

  return { connect, close, getState };
}
