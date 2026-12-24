/**
 * Pure one-trigger decision helper.
 *
 * It turns a legacy auto-research round plus an optional walk-forward
 * rotation result into a single explicit decision. It is intentionally
 * deterministic: no hidden LLM call, no trade, and no promotion of factors
 * that did not pass the research gate.
 */

export interface AutoDecisionResearchCandidate {
  id: string;
  name: string;
  kind?: string;
  gate: { passed: boolean };
  members?: Array<{ factor: string; direction: number }>;
  validation?: { icMean?: number | null; icir?: number | null };
  holdoutBacktest?: { excessTotalReturn?: number | null };
}

export interface AutoDecisionResearchRound {
  asOf?: string;
  counts: { evaluated: number; gatePassed: number };
  candidates: AutoDecisionResearchCandidate[];
  params?: { horizon?: number; topPct?: number; costBps?: number; window?: number };
}

export interface AutoDecisionRotationResult {
  asOf?: string;
  params?: {
    rebalanceCount?: number;
    activeRebalanceCount?: number;
    horizon?: number;
    topPct?: number;
  };
  metrics?: {
    totalReturn?: number | null;
    excessTotalReturn?: number | null;
    maxDrawdown?: number | null;
    sharpe?: number | null;
  };
  periods?: Array<{
    date: string;
    cutoffDate: string;
    selectedFactors: Array<{ factor: string; rollingIc?: number | null; rollingIcir?: number | null }>;
    active?: boolean;
    selectedCount?: number;
  }>;
}

export interface AutoDecisionResult {
  action: 'use' | 'cash' | 'observe' | 'blocked';
  headline: string;
  detail: string;
  research: {
    evaluated: number;
    gatePassed: number;
    leaderId: string | null;
    leaderName: string | null;
  };
  rotationCandidates: string[];
  rotation: null | {
    periodDate: string;
    cutoffDate: string;
    selectedFactors: Array<{ factor: string; rollingIc?: number | null; rollingIcir?: number | null }>;
    totalReturn: number | null;
    excessTotalReturn: number | null;
    maxDrawdown: number | null;
    sharpe: number | null;
    activeRebalanceCount: number | null;
    rebalanceCount: number | null;
  };
  nextCheck: string;
  limits: string;
}

/**
 * The existing rotation engine ranks raw factor values long-only and only
 * selects factors with positive rolling IC. Negative-direction research
 * winners therefore must not be silently fed into it as if they were positive.
 */
export function eligibleRotationFactors(round: AutoDecisionResearchRound): string[] {
  const passed = (round.candidates || []).filter((candidate) => candidate.gate?.passed);
  const factors: string[] = [];
  for (const candidate of passed) {
    for (const member of candidate.members || []) {
      if (member.direction <= 0) continue;
      const id = String(member.factor || '').trim().toUpperCase();
      if (id && !factors.includes(id)) factors.push(id);
    }
  }
  return factors.slice(0, 24);
}

export function buildAutoDecision(
  round: AutoDecisionResearchRound,
  rotation: AutoDecisionRotationResult | null,
): AutoDecisionResult {
  const passed = (round.candidates || []).filter((candidate) => candidate.gate?.passed);
  const leader = passed[0] || null;
  const eligible = eligibleRotationFactors(round);
  const periods = rotation?.periods || [];
  const last = periods.length ? periods[periods.length - 1] : null;
  const selected = last?.selectedFactors || [];
  const rotationSummary = rotation && last
    ? {
        periodDate: last.date,
        cutoffDate: last.cutoffDate,
        selectedFactors: selected,
        totalReturn: rotation.metrics?.totalReturn ?? null,
        excessTotalReturn: rotation.metrics?.excessTotalReturn ?? null,
        maxDrawdown: rotation.metrics?.maxDrawdown ?? null,
        sharpe: rotation.metrics?.sharpe ?? null,
        activeRebalanceCount: rotation.params?.activeRebalanceCount ?? null,
        rebalanceCount: rotation.params?.rebalanceCount ?? null,
      }
    : null;
  const base = {
    research: {
      evaluated: round.counts.evaluated,
      gatePassed: round.counts.gatePassed,
      leaderId: leader ? leader.id : null,
      leaderName: leader ? leader.name : null,
    },
    rotationCandidates: eligible,
    limits: 'legacy auto 本轮已看过留出，不是严格 G4；G0b 尚未 ready，退市/停牌/历史 ST/完整交易约束仍不完整；这里只产出研究决策，不生成个股持仓，不构成投资建议。',
  };

  if (!passed.length) {
    return {
      ...base,
      action: 'observe',
      headline: '自动决策：本轮不启用因子，继续观察',
      detail: `研究阶段 ${round.counts.evaluated} 个候选 → 0 个通过自动闸门；不进入轮动，不将就。`,
      rotation: null,
      nextCheck: '调整候选因子池或参数后可再次触发；出现新快照时重新研究。',
    };
  }
  if (!eligible.length) {
    return {
      ...base,
      action: 'blocked',
      headline: '自动决策：暂不启用（通过候选没有正向可用成员）',
      detail: `有 ${passed.length} 个候选通过自动闸门，但它们只有负向因子；当前轮动引擎只对正向因子做多，不会把负向方向偷偷当成正向使用。`,
      rotation: null,
      nextCheck: '若要使用负向因子，需要接入方向感知的轮动/组合层；当前先用正向候选或继续保持观察。',
    };
  }
  if (!rotation || !last) {
    return {
      ...base,
      action: 'blocked',
      headline: '自动决策：已通过研究，但轮动阶段没有返回结果',
      detail: `研究与资格筛选已完成（${eligible.length} 个正向因子），但缺少轮动结果，因此不给出“使用”结论。`,
      rotation: null,
      nextCheck: '查看轮动错误或调整窗口参数后重新触发。',
    };
  }
  if (!selected.length) {
    return {
      ...base,
      action: 'cash',
      headline: '自动决策：本期空仓，等待下一次轮动',
      detail: `研究有 ${passed.length} 个候选通过；送入轮动 ${eligible.length} 个正向因子。最新调仓日 ${last.date}（IC cutoff ${last.cutoffDate}）没有滚动 IC > 0 的因子，轮动当期为现金。`,
      rotation: rotationSummary,
      nextCheck: '下一次触发时重算滚动 ICIR；若滚动 IC 转正，轮动会重新选因子。',
    };
  }
  const ids = selected.map((item) => item.factor).join(' / ');
  return {
    ...base,
    action: 'use',
    headline: `自动决策：本期按轮动使用 ${selected.length} 个因子`,
    detail: `研究 ${round.counts.evaluated} 个候选 → ${passed.length} 个通过自动闸门；取其中 ${eligible.length} 个正向成员送入错位轮动。最新调仓日 ${last.date}（IC cutoff ${last.cutoffDate}）选中：${ids}。`,
    rotation: rotationSummary,
    nextCheck: '下一次触发时重算滚动 ICIR；若选中因子滚动 IC 不再为正或跌出 topK，轮动会转现金或切换。',
  };
}
