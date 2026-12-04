// Ofis ekranının saf (DOM'suz) durum yardımcıları. Görsel durum yetki üretmez (MOD-011).

export const RUN_STATE_LABELS = new Map([
  ['QUEUED', 'Kuyrukta'],
  ['BLOCKED', 'Engellendi'],
  ['RUNNING', 'Çalışıyor'],
  ['WAITING_HUMAN', 'İnsan onayı bekliyor'],
  ['ACCEPTED', 'Kabul edildi'],
  ['REJECTED', 'Reddedildi'],
  ['ERROR', 'Hata'],
]);

function countWhere(items, predicate) {
  return Array.isArray(items) ? items.filter(predicate).length : 0;
}

/**
 * Onaylar sekmesi rozeti ve sol menü KPI kutusu aynı sayıyı göstermelidir; tek kaynak burasıdır.
 */
export function countPendingApprovals(snapshot) {
  const source = snapshot && typeof snapshot === 'object' ? snapshot : {};
  const pendingPromotions = countWhere(source.memory_promotions, (item) => item?.state === 'VERIFIED');
  const unknownEffects = countWhere(source.external_effects, (item) => item?.status === 'UNKNOWN');
  const pendingHumanDeliveries = countWhere(source.office_runs, (item) => item?.state === 'WAITING_HUMAN');
  return {
    pendingPromotions,
    unknownEffects,
    pendingHumanDeliveries,
    total: pendingPromotions + unknownEffects + pendingHumanDeliveries,
  };
}

/**
 * 0-token deterministik akış önizlemesi; LLM çağırmaz ve Kernel/PG yazımı yapmaz.
 */
export function buildDryRunPreview({ title = '', workType = 'SOFTWARE', roleId = 'MGR-01' } = {}) {
  const safeTitle = String(title || 'Örnek görev').trim() || 'Örnek görev';
  const safeWorkType = String(workType || 'SOFTWARE').trim().toUpperCase();
  const safeRole = String(roleId || 'MGR-01').trim().toUpperCase();
  const specialistByWork = {
    SOFTWARE: 'EXP-01',
    RESEARCH: 'EXP-02',
    SPREADSHEET: 'EXP-04',
    OBLIGATION: 'EXP-02',
  };
  const steps = safeRole === 'MGR-01'
    ? [
        { order: 1, label: 'MGR-01 (CEO) · Görev ayrıştırma ve delegasyon planı', detail: `${safeWorkType} işi alt görevlere bölünür.` },
        { order: 2, label: `${specialistByWork[safeWorkType] || 'EXP-01'} · Üretim / kaynak okuma`, detail: `"${safeTitle}" için yerel model ve Broker sınırında çıktı üretilir.` },
        { order: 3, label: 'QA-01 · Bağımsız doğrulama kapısı', detail: 'Üreticiden ayrı kimlikle çıktı kontrolü ve kanıt özeti çıkarılır.' },
        { order: 4, label: 'İnsan Sahip (Onaylar) · Nihai kabul & 012 hafıza terfisi', detail: 'Mühürlü sonuç Onaylar sekmesinde insan kararına sunulur.' },
      ]
    : [
        { order: 1, label: `${safeRole} · Doğrudan görev yürütme (${safeWorkType})`, detail: `Genel müdür atlanır; "${safeTitle}" doğrudan seçili role gider.` },
        { order: 2, label: 'Bağımsız doğrulayıcı · Çıktı ve makbuz kontrolü', detail: 'Üretici kendi çıktısına kabul veremez.' },
        { order: 3, label: 'Sonuç & Onaylar · Arşiv / insan incelemesi', detail: 'Kabul edilen çıktılar ürün hafızası adayı olarak önerilir.' },
      ];
  return {
    authorityMode: 'SIMULATION_ONLY_NO_KERNEL_WRITE',
    tokenCost: 0,
    title: safeTitle,
    workType: safeWorkType,
    roleId: safeRole,
    steps,
  };
}

/**
 * Yalnız RUNNING durumdaki ajanlar için gerçek görev bağından kısa canlı alt-adım üretir.
 */
export function deriveAgentSubstep(agent, runs = []) {
  if (!agent || agent.state !== 'RUNNING') return '';
  const list = Array.isArray(runs) ? runs : [];
  const activeRun = agent.active_task_id
    ? list.find((r) => r?.task_id === agent.active_task_id)
    : null;
  if (agent.role_id === 'MGR-01') return 'Planlıyor ve delege ediyor';
  if (agent.role_id === 'QA-01' || agent.role_id === 'SEC-QA-AUDITOR-01') {
    return 'Bağımsız doğrulama yürütüyor';
  }
  if (activeRun?.broker_receipt) return 'Broker kaynağı okundu · sentezliyor';
  if (activeRun?.work_type === 'RESEARCH') return 'Kaynak okuyor ve özetliyor';
  if (activeRun?.work_type === 'SPREADSHEET') return 'Tablo / formül analiz ediyor';
  if (activeRun?.work_type === 'OBLIGATION') return 'Yükümlülük maddelerini tarıyor';
  return 'Yerel modelde çıktı üretiyor';
}

/**
 * 6 soruluk iş görüşmesinden 087 kataloğu için <= 60 satırlık CANDIDATE rol taslağı üretir.
 * Bu taslak hiçbir zaman doğrudan yetki/grant vermez; insan onayı ve MOD-001 zorunludur.
 */
export function buildCandidateRoleDraft(input = {}) {
  const clean = (v, fallback) => String(v || '').trim() || fallback;
  const toBullets = (raw, fallback) => {
    const lines = String(raw || '')
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean)
      .slice(0, 5);
    return (lines.length ? lines : [fallback]).map((s) => `- ${s}`);
  };
  const roleId = clean(input.roleId, 'EXP-NEW-01').toUpperCase();
  const roleTitle = clean(input.roleTitle, 'Yeni Aday Uzman');
  const lines = [
    `# ${roleId} — ${roleTitle} (087 CANDIDATE Taslak)`,
    '',
    '## Kimsin ve Kime Çalışıyorsun',
    `- AI Proje Ofisi içinde ${roleTitle} (${roleId}) rolünde çalışırsın; tek insan sahibin hedeflerine bağlısın.`,
    '- Durum: CANDIDATE · Bu kart tek başına yetki (grant) üretmez; her işlem MOD-001 Kernel yetkisine tabidir.',
    '',
    '## Örnek Görevler',
    ...toBullets(input.examples, 'Verilen kapsamda doğrulanabilir taslak üret'),
    '',
    '## Dosya ve Kapsam Sınırı',
    `- ${clean(input.ioScope, 'Yalnız izinli çalışma alanı ve Broker okuma/yazma sınırları içinde kal.')}`,
    '',
    '## Çıktı Kuralları',
    `- ${clean(input.outputFormat, 'Türkçe, kısa, doğrulanabilir kanıt bağlantılı rapor.')}`,
    '',
    '## YAPMA (Kesin Yasaklar)',
    ...toBullets(input.forbidden, 'Yayınlama, ödeme, silme veya kapsam dışı dosya erişimi yapma'),
    '',
    '## Onay Gerektiren İşler',
    ...toBullets(input.approvals, 'Dış sistem çağrıları ve kalıcı üretim değişiklikleri'),
    '',
    '## Bitiş Raporu',
    '- Ne yapıldı, hangi kanıt/dosya üretildi ve insan onayı bekleyen adımlar nelerdir özetle.',
  ];
  const bounded = lines.slice(0, 60);
  return {
    status: 'CANDIDATE_NOT_GRANT',
    roleId,
    lineCount: bounded.length,
    markdown: bounded.join('\n'),
  };
}

/**
 * CEO alt görevlerini tek sürümlü Kernel planından (plan_id + depends_on_task_id) aşamalı iş grafiğine çevirir.
 */
export function buildPlanGraphStages(parentRun, childRuns = []) {
  const children = Array.isArray(childRuns) ? childRuns : [];
  const planId = parentRun?.db_receipt?.plan_id || null;
  const byId = new Map(children.map((c) => [c.task_id, c]));
  const memo = new Map();

  function stageOf(taskId, trail) {
    if (memo.has(taskId)) return memo.get(taskId);
    const node = byId.get(taskId);
    const dep = node?.depends_on_task_id;
    if (!dep || !byId.has(dep) || trail.has(dep)) {
      memo.set(taskId, 0);
      return 0;
    }
    const nextTrail = new Set(trail);
    nextTrail.add(taskId);
    const depth = 1 + stageOf(dep, nextTrail);
    memo.set(taskId, depth);
    return depth;
  }

  let planConsistent = Boolean(planId);
  const stages = [];
  for (const child of children) {
    const childPlanId = child?.db_receipt?.plan_id || null;
    if (!planId || childPlanId !== planId) {
      planConsistent = false;
    }
    const idx = stageOf(child.task_id, new Set([child.task_id]));
    while (stages.length <= idx) stages.push([]);
    stages[idx].push(child);
  }
  return { planId, planConsistent, stages };
}
