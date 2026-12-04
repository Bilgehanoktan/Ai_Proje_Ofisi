// UI-2: ofis durum modülü ve SSE olay listesi davranış testleri (node:test).
import assert from 'node:assert/strict';
import test from 'node:test';

import {
  RUN_STATE_LABELS,
  buildCandidateRoleDraft,
  buildDryRunPreview,
  buildPlanGraphStages,
  countPendingApprovals,
  deriveAgentSubstep,
} from '../../product/frontend/office/modules/office-state.js';
import { SUPPORTED_SSE_EVENTS } from '../../product/frontend/office/modules/sse-client.js';

test('bekleyen onay sayısı insan teslim onaylarını da içerir', () => {
  const snapshot = {
    memory_promotions: [{ state: 'VERIFIED' }, { state: 'PROMOTED' }],
    external_effects: [{ status: 'UNKNOWN' }, { status: 'COMMITTED' }],
    office_runs: [{ state: 'WAITING_HUMAN' }, { state: 'ACCEPTED' }],
  };
  assert.deepEqual(countPendingApprovals(snapshot), {
    pendingPromotions: 1,
    unknownEffects: 1,
    pendingHumanDeliveries: 1,
    total: 3,
  });
});

test('eksik veya hatalı anlık görüntü sıfır sayar, hata fırlatmaz', () => {
  const empty = { pendingPromotions: 0, unknownEffects: 0, pendingHumanDeliveries: 0, total: 0 };
  assert.deepEqual(countPendingApprovals({}), empty);
  assert.deepEqual(countPendingApprovals(null), empty);
  assert.deepEqual(countPendingApprovals({ office_runs: 'x', memory_promotions: 3 }), empty);
});

test('her görev durumunun Türkçe etiketi vardır', () => {
  for (const state of ['QUEUED', 'BLOCKED', 'RUNNING', 'WAITING_HUMAN', 'ACCEPTED', 'REJECTED', 'ERROR']) {
    assert.ok(RUN_STATE_LABELS.get(state), `${state} etiketi eksik`);
  }
  assert.equal(RUN_STATE_LABELS.get('WAITING_HUMAN'), 'İnsan onayı bekliyor');
});

test('SSE olay listesi arka ucun yayınladığı olayları kapsar ve tekrar etmez', () => {
  const required = [
    'ObjectiveCreated', 'PlanCreated', 'TaskCreated', 'InstallationBootstrapped',
    'Migration087Verified', 'OfficeLiveReady', 'OfficeTaskQueued',
    'WorkerTaskClaimed', 'WorkerTaskAccepted', 'WorkerTaskRejected', 'WorkerTaskError',
    'AgentInstanceAssigned', 'AgentInstanceAssignFailed', 'AgentInstanceReleased',
    'CeoDelegatedSubtasks', 'CeoFinalReportReady', 'CeoRevisionDispatched',
    'MemoryCandidateCreated', 'MemoryCandidateVerified', 'MemoryPromoted', 'MemoryRejected',
    'MemoryReproposed', 'MemoryDeprecated', 'MemorySummaryUpdated', 'BudgetSettled',
    'ExternalEffectCommitted', 'ExternalEffectReverted', 'ExternalEffectUnknown',
    'ExternalEffectReconciled',
  ];
  for (const name of required) {
    assert.ok(SUPPORTED_SSE_EVENTS.includes(name), `${name} dinlenmiyor`);
  }
  assert.equal(new Set(SUPPORTED_SSE_EVENTS).size, SUPPORTED_SSE_EVENTS.length);
});

test('0-token akış simülasyonu (dry-run) MGR-01 delegasyon ve tekil rol adımlarını üretir', () => {
  const ceo = buildDryRunPreview({ title: 'API denetimi', workType: 'SOFTWARE', roleId: 'MGR-01' });
  assert.equal(ceo.tokenCost, 0);
  assert.equal(ceo.authorityMode, 'SIMULATION_ONLY_NO_KERNEL_WRITE');
  assert.equal(ceo.steps.length, 4);
  assert.match(ceo.steps[0].label, /MGR-01/);

  const direct = buildDryRunPreview({ title: 'PDF özeti', workType: 'RESEARCH', roleId: 'EXP-02' });
  assert.equal(direct.steps.length, 3);
  assert.match(direct.steps[0].label, /EXP-02/);
});

test('canlı alt-adım rozeti yalnız RUNNING ajanlar için anlamlı adım döndürür', () => {
  assert.equal(deriveAgentSubstep({ state: 'IDLE', role_id: 'EXP-01' }, []), '');
  assert.equal(
    deriveAgentSubstep({ state: 'RUNNING', role_id: 'MGR-01', active_task_id: 't1' }, []),
    'Planlıyor ve delege ediyor',
  );
  assert.equal(
    deriveAgentSubstep(
      { state: 'RUNNING', role_id: 'EXP-02', active_task_id: 't2' },
      [{ task_id: 't2', work_type: 'RESEARCH', broker_receipt: { receipt_id: 'r1' } }],
    ),
    'Broker kaynağı okundu · sentezliyor',
  );
  assert.equal(
    deriveAgentSubstep({ state: 'RUNNING', role_id: 'QA-01', active_task_id: 't3' }, []),
    'Bağımsız doğrulama yürütüyor',
  );
});

test('087 aday rol tasarımcısı 60 satırı aşmayan ve grant üretmeyen taslak oluşturur', () => {
  const draft = buildCandidateRoleDraft({
    roleId: 'EXP-05',
    roleTitle: 'Maliyet Analisti',
    examples: 'Aylık gider özeti\nAnomali tespiti\nBütçe tahmini',
    ioScope: 'ofis-ciktilari/ altında salt okunur rapor',
    outputFormat: 'Türkçe, maddeli özet',
    forbidden: 'Ödeme yapma\nDosya silme',
    approvals: 'Dış API çağrısı',
  });
  assert.equal(draft.status, 'CANDIDATE_NOT_GRANT');
  assert.ok(draft.lineCount <= 60, `Taslak çok uzun: ${draft.lineCount}`);
  assert.match(draft.markdown, /EXP-05/);
  assert.match(draft.markdown, /YAPMA/);
  assert.match(draft.markdown, /CANDIDATE/);
});

test('tek sürümlü Kernel plan iş grafiği aşamaları ve plan bütünlüğünü hesaplar', () => {
  const parent = { task_id: 'p1', db_receipt: { plan_id: 'plan-42' } };
  const children = [
    { task_id: 'c1', role_id: 'EXP-01', state: 'ACCEPTED', db_receipt: { plan_id: 'plan-42' } },
    { task_id: 'c2', role_id: 'QA-01', state: 'RUNNING', depends_on_task_id: 'c1', db_receipt: { plan_id: 'plan-42' } },
  ];
  const graph = buildPlanGraphStages(parent, children);
  assert.equal(graph.planId, 'plan-42');
  assert.equal(graph.planConsistent, true);
  assert.equal(graph.stages.length, 2);
  assert.equal(graph.stages[0][0].task_id, 'c1');
  assert.equal(graph.stages[1][0].task_id, 'c2');

  const mismatched = buildPlanGraphStages(parent, [
    ...children,
    { task_id: 'c3', role_id: 'EXP-02', state: 'QUEUED', db_receipt: { plan_id: 'plan-other' } },
  ]);
  assert.equal(mismatched.planConsistent, false);
});
