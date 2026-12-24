import { useEffect, useMemo, useState } from 'react';
import { Check, CircleAlert, Info, Lock, ShieldCheck, Snowflake, Unlock } from 'lucide-react';

interface StrictScreenCandidate {
  id: string;
  name: string;
  kind?: string;
  status: string;
  direction: number;
  train?: { icMean?: number | null; icir?: number | null };
  validation?: { icMean?: number | null; icir?: number | null };
  validationBacktest?: {
    excessTotalReturn?: number | null;
    tradabilitySelected?: { selectedRows?: number; entryLimitUpSelected?: number; exitLimitDownSelected?: number; unknownNameSelected?: number } | null;
  };
  validationBacktestEntryConstrained?: { excessTotalReturn?: number | null; totalReturn?: number | null } | null;
  validationBacktestEntryExitStress?: { excessTotalReturn?: number | null; totalReturn?: number | null; sharpe?: number | null; maxDrawdown?: number | null } | null;
  validationBacktestExitDelayed1d?: { excessTotalReturn?: number | null; totalReturn?: number | null; sharpe?: number | null; maxDrawdown?: number | null } | null;
  validationBacktestExitDelayed?: { excessTotalReturn?: number | null; totalReturn?: number | null; sharpe?: number | null; maxDrawdown?: number | null } | null;
  tradabilityShadow?: { passed?: boolean; checks?: Array<{ key: string; passed: boolean }> } | null;
  validationStats?: {
    days?: number;
    hac?: { t?: number | null; pOneSided?: number | null } | null;
    bootstrap?: { lower?: number | null; pOneSided?: number | null } | null;
    bhQ?: number | null;
    bootstrapBhQ?: number | null;
    dsr?: { dsr?: number | null; nTrials?: number } | null;
  };
  gate?: { passed: boolean; failed?: string[] };
  maxGrade?: string;
}

interface StrictScreen {
  batchId: string;
  stage: string;
  snapshotKey: string;
  asOf: string;
  dataVersion: string;
  counts: { evaluated: number; screened: number; rejected: number; combinationCount?: number; screenedCombinations?: number };
  pbo?: { pbo?: number | null; splits?: number; combinations?: number; periods?: number } | null;
  cpcv?: { meanBestOosSharpe?: number | null; positivePathShare?: number | null; paths?: number } | null;
  tradabilityExposure?: { affectedRows?: number; evaluatedRows?: number; affectedShare?: number | null; entryLimitUpRows?: number; exitLimitDownRows?: number; appliedToBacktest?: boolean } | null;
  split?: { train?: { start: string; end: string; days: number }; validation?: { start: string; end: string; days: number } };
  candidates?: StrictScreenCandidate[];
  method?: { scope?: string; status?: string; maxGrade?: string };
}

interface StrictReveal {
  batchId: string;
  stage: string;
  holdout?: { start: string; end: string; days: number };
  counts: { evaluated: number; researchCandidate: number; rejected: number };
  candidates?: Array<{
    id: string; factor: string; kind?: string; status: string;
    holdout?: { icMean?: number | null; icir?: number | null };
    holdoutBacktest?: { excessTotalReturn?: number | null };
    holdoutStats?: {
      days?: number;
      hac?: { t?: number | null; pOneSided?: number | null } | null;
      bootstrap?: { lower?: number | null; pOneSided?: number | null } | null;
      bhQ?: number | null;
      bootstrapBhQ?: number | null;
      dsr?: { dsr?: number | null; nTrials?: number } | null;
    };
    gate?: { passed: boolean; failed?: string[] };
  }>;
  maxGrade?: string;
}

interface StrictDetail {
  batchId: string;
  manifest?: { params?: Record<string, unknown>; asOf?: string };
  screen?: StrictScreen | null;
  freeze?: { candidateIds?: string[] } | null;
  reveal?: StrictReveal | null;
}

interface StrictHoldout {
  consumed: boolean;
  reason?: string | null;
  consumedByBatch?: string | null;
  snapshotKey?: string;
}

interface StrictBatchSummary {
  batchId: string; createdAt?: string; asOf?: string; stage: string;
  evaluated?: number | null; screened?: number | null; frozen?: number | null;
  researchCandidate?: number | null;
}

interface StrictBrief {
  asOf?: string;
  snapshotKey?: string;
  actions?: Array<{ code: string; title: string; detail: string; owner?: string; blocked?: boolean }>;
  doNot?: string[];
  dueHypothesisCount?: number;
  dueHypotheses?: Array<{ hypothesisId: string; title: string }>;
}

interface StrictMemory {
  count?: number;
  rejectedCount?: number;
  hypotheses?: Array<{
    hypothesisKey: string;
    name?: string;
    latestStatus: string;
    attemptCount: number;
    everRejected: boolean;
  }>;
}

interface StrictHypothesisList {
  count?: number;
  dueCount?: number;
  hypotheses?: Array<{
    hypothesisId: string; title: string; thesis: string; status: string; falsify?: string[];
    due?: boolean; factorIds?: string[]; horizon?: number; priorSign?: number;
  }>;
}

interface StrictG0b {
  g0bReady?: boolean;
  missing?: string[];
}

interface StrictTradability {
  partial?: boolean;
  appliedToBacktest?: boolean;
  limitUpCandidates?: number;
  limitDownCandidates?: number;
}

export interface StrictResearchPayload {
  factors: string[];
  horizon: number;
  window: number;
  topPct: number;
  costBps: number;
  trainRatio: number;
  validationRatio: number;
  universeSize: number;
  minTrainIc: number;
  minTrainIcir: number;
  minValidationIc: number;
  minValidationIcir: number;
  minHoldoutIc: number;
  minCoverage: number;
  maxCorrelation: number;
  requireTradability?: boolean;
  hypothesisId?: string;
}

interface StrictResearchPanelProps {
  open: boolean;
  payload: StrictResearchPayload;
  onApplyHypothesis?: (hypothesis: { factorIds?: string[]; horizon?: number; priorSign?: number }) => void;
}

function cleanError(error: unknown): string {
  const text = error instanceof Error ? error.message : String(error);
  return text.replace(/^Error invoking remote method '[^']+': (?:Error: )?/, '');
}

function pct(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return `${(value * 100).toFixed(2)}%`;
}

function num(value: number | null | undefined, digits = 4): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return value.toFixed(digits);
}

function pval(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return value < 0.0001 ? '<0.0001' : value.toFixed(4);
}

export function StrictResearchPanel({ open, payload, onApplyHypothesis }: StrictResearchPanelProps) {
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [detail, setDetail] = useState<StrictDetail | null>(null);
  const [batches, setBatches] = useState<StrictBatchSummary[]>([]);
  const [holdout, setHoldout] = useState<StrictHoldout | null>(null);
  const [brief, setBrief] = useState<StrictBrief | null>(null);
  const [memory, setMemory] = useState<StrictMemory | null>(null);
  const [hypotheses, setHypotheses] = useState<StrictHypothesisList | null>(null);
  const [g0b, setG0b] = useState<StrictG0b | null>(null);
  const [tradability, setTradability] = useState<StrictTradability | null>(null);
  const [confirmReveal, setConfirmReveal] = useState(false);
  const [requireTradability, setRequireTradability] = useState(Boolean(payload.requireTradability));
  const [screenHypothesisId, setScreenHypothesisId] = useState(payload.hypothesisId || '');
  const [snapshotNotice, setSnapshotNotice] = useState<string | null>(null);
  const [hypTitle, setHypTitle] = useState('');
  const [hypThesis, setHypThesis] = useState('');
  const [hypFactors, setHypFactors] = useState(payload.factors.join(', '));
  const [hypSign, setHypSign] = useState(1);
  const [hypHorizon, setHypHorizon] = useState(payload.horizon);
  const [hypFalsify, setHypFalsify] = useState('');
  const [hypNextCheck, setHypNextCheck] = useState('next_snapshot');
  const [hypBusy, setHypBusy] = useState(false);
  const [hypError, setHypError] = useState<string | null>(null);
  const [revHypId, setRevHypId] = useState('');
  const [revOutcome, setRevOutcome] = useState('inconclusive');
  const [revNote, setRevNote] = useState('');
  const [revBatch, setRevBatch] = useState('');
  const [revNextCheck, setRevNextCheck] = useState('');
  const [revBusy, setRevBusy] = useState(false);
  const [revError, setRevError] = useState<string | null>(null);

  const refresh = async (batchId?: string | null) => {
    const [list, status, nextBrief, nextMemory, nextHypotheses, nextG0b, nextTradability] = await Promise.all([
      window.tdxview.request<{ count: number; batches: StrictBatchSummary[] }>('factor_research_p2_list', {}),
      window.tdxview.request<StrictHoldout>('factor_research_p2_holdout_status', {}),
      window.tdxview.request<StrictBrief>('factor_research_p2_brief', {}),
      window.tdxview.request<StrictMemory>('factor_research_p2_memory', {}),
      window.tdxview.request<StrictHypothesisList>('factor_research_hypothesis_list', {}),
      window.tdxview.request<StrictG0b>('factor_research_g0b_audit', {}),
      window.tdxview.request<StrictTradability>('factor_research_tradability_diagnostics', {}),
    ]);
    setBatches(list.batches || []);
    setHoldout(status);
    setBrief(nextBrief);
    setMemory(nextMemory);
    setHypotheses(nextHypotheses);
    setG0b(nextG0b);
    setTradability(nextTradability);
    if (batchId) {
      const next = await window.tdxview.request<StrictDetail>('factor_research_p2_detail', { batchId });
      setDetail(next);
    }
  };

  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.all([
      window.tdxview.request<{ count: number; batches: StrictBatchSummary[] }>('factor_research_p2_list', {}),
      window.tdxview.request<StrictHoldout>('factor_research_p2_holdout_status', {}),
      window.tdxview.request<StrictBrief>('factor_research_p2_brief', {}),
      window.tdxview.request<StrictMemory>('factor_research_p2_memory', {}),
      window.tdxview.request<StrictHypothesisList>('factor_research_hypothesis_list', {}),
      window.tdxview.request<StrictG0b>('factor_research_g0b_audit', {}),
      window.tdxview.request<StrictTradability>('factor_research_tradability_diagnostics', {}),
    ])
      .then(async ([list, status, nextBrief, nextMemory, nextHypotheses, nextG0b, nextTradability]) => {
        if (cancelled) return;
        setBatches(list.batches || []);
        setHoldout(status);
        setBrief(nextBrief);
        setMemory(nextMemory);
        setHypotheses(nextHypotheses);
        setG0b(nextG0b);
        setTradability(nextTradability);
        if (list.batches?.length) {
          const next = await window.tdxview.request<StrictDetail>('factor_research_p2_detail', { batchId: list.batches[0].batchId });
          if (!cancelled) setDetail(next);
        } else {
          setDetail(null);
        }
      })
      .catch((err) => { if (!cancelled) setError(cleanError(err)); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [open]);

  useEffect(() => { setConfirmReveal(false); }, [detail?.batchId]);
  useEffect(() => {
    if (!brief?.asOf) return;
    try {
      const key = 'tdxview.strictResearch.lastSeenAsOf';
      const previous = window.localStorage.getItem(key);
      if (previous && previous < brief.asOf) {
        setSnapshotNotice(`检测到新数据快照 ${previous} → ${brief.asOf}。旧留出不能复用；请重新严格预筛并冻结。`);
      }
      if (!previous || previous < brief.asOf) window.localStorage.setItem(key, brief.asOf);
    } catch {
      // Local storage may be unavailable in restricted renderer contexts; the notice is optional.
    }
  }, [brief?.asOf]);
  useEffect(() => {
    if (!revHypId && hypotheses?.hypotheses?.length) setRevHypId(hypotheses.hypotheses[0].hypothesisId);
  }, [hypotheses, revHypId]);

  const registerHypothesis = async () => {
    if (hypBusy) return;
    const factors = Array.from(new Set(
      hypFactors.split(/[\s,，;；]+/).map((item) => item.trim().toUpperCase()).filter(Boolean),
    ));
    const falsify = hypFalsify.split(/\n|;|；/).map((item) => item.trim()).filter(Boolean);
    if (hypTitle.trim().length < 2 || hypThesis.trim().length < 5) {
      setHypError('请填写标题（≥2 字）和假设说明（≥5 字）。');
      return;
    }
    if (!factors.length || !falsify.length) {
      setHypError('至少填写一个因子 ID 和一条可计算的证伪条件。');
      return;
    }
    setHypBusy(true);
    setHypError(null);
    setNotice(null);
    try {
      const result = await window.tdxview.request<{ hypothesisId: string }>('factor_research_hypothesis_register', {
        title: hypTitle.trim(),
        thesis: hypThesis.trim(),
        factorIds: factors,
        priorSign: hypSign,
        horizon: hypHorizon,
        falsify,
        nextCheck: hypNextCheck.trim() || 'next_snapshot',
      });
      setNotice(`已登记人工假设卡 ${result.hypothesisId}（idea）；它只是预注册意图，不是证据，也不改变 gate。`);
      setHypTitle('');
      setHypThesis('');
      setHypFalsify('');
      await refresh(detail?.batchId);
    } catch (err) {
      setHypError(cleanError(err));
    } finally {
      setHypBusy(false);
    }
  };

  const reviewHypothesis = async () => {
    if (revBusy) return;
    if (!revHypId || revNote.trim().length < 2) {
      setRevError('请选择假设并填写至少 2 字复核理由。');
      return;
    }
    setRevBusy(true);
    setRevError(null);
    setNotice(null);
    try {
      await window.tdxview.request('factor_research_hypothesis_review', {
        hypothesisId: revHypId,
        outcome: revOutcome,
        note: revNote.trim(),
        evidenceBatchId: revBatch.trim() || undefined,
        nextCheck: revNextCheck.trim() || undefined,
      });
      setNotice(`已追加 ${revHypId} 的复核记录（${revOutcome}）；历史仍保留，不改任何 gate。`);
      setRevNote('');
      setRevNextCheck('');
      await refresh(detail?.batchId);
    } catch (err) {
      setRevError(cleanError(err));
    } finally {
      setRevBusy(false);
    }
  };

  const run = async (method: string, params: Record<string, unknown>, after?: (result: any) => void) => {
    if (busy) return;
    setBusy(method);
    setError(null);
    setNotice(null);
    try {
      const result = await window.tdxview.request<any>(method, params);
      after?.(result);
      await refresh(result?.batchId || detail?.batchId);
    } catch (err) {
      setError(cleanError(err));
      await refresh(detail?.batchId).catch(() => undefined);
    } finally {
      setBusy(null);
    }
  };

  const screen = detail?.screen;
  const freeze = detail?.freeze;
  const reveal = detail?.reveal;
  const candidates = useMemo<StrictScreenCandidate[]>(() => screen?.candidates || [], [screen]);
  const screenedCount = screen?.counts?.screened ?? 0;
  const isRevealed = Boolean(reveal);
  const consumedByOther = Boolean(holdout?.consumed && !isRevealed);
  const consumedText = holdout?.reason === 'legacy_auto'
    ? '当前快照的留出已被 legacy 自动研究查看（legacy_auto）'
    : '当前快照的留出已被严格揭盲';

  return (
    <section className="strict-panel" data-testid="strict-research-panel">
      <div className="strict-panel-head">
        <div>
          <span className="strict-kicker">P2 · Strict Batch</span>
          <h3><Lock size={15} /> 严格研究批次 <span>先预筛，再冻结，最后一次性揭盲</span></h3>
          <p>只用 train + validation 预筛，不看留出。默认还要求验证窗 block bootstrap 下界 &gt; 0、HAC p 的 BH q ≤ 0.10；DSR/PBO 只作诊断。冻结核对后，同一数据快照的留出只能用一次。</p>
        </div>
        {holdout && (
          <span className={`strict-holdout ${holdout.consumed ? 'consumed' : 'clean'}`}>
            {holdout.consumed ? <Unlock size={12} /> : <Lock size={12} />}
            {holdout.consumed ? '当前快照留出已消费' : '当前快照留出未被严格查看'}
          </span>
        )}
      </div>

      {loading && <div className="strict-note">正在读取严格批次…</div>}
      {snapshotNotice && <div className="strict-snapshot-notice"><CircleAlert size={14} /> {snapshotNotice}</div>}
      {holdout?.consumed && (
        <div className="strict-warning">
          <CircleAlert size={14} />
          <span>{consumedText}（{holdout.reason || 'consumed'}）。同快照仍可做开发用 screen，但不能再获得严格留出结果；需要等新快照。</span>
        </div>
      )}
      {error && <div className="strict-error"><CircleAlert size={14} /> {error}</div>}
      {notice && <div className="strict-notice">{notice}</div>}
      {brief?.actions?.length ? (
        <div className={`strict-next ${brief.actions[0].blocked ? 'blocked' : ''}`}>
          <b>下一步：{brief.actions[0].title}</b>
          <span>{brief.actions[0].detail}</span>
          {brief.dueHypothesisCount ? <em>到期假设 {brief.dueHypothesisCount} 张待复核</em> : null}
        </div>
      ) : null}

      {g0b && !g0b.g0bReady ? (
        <div className="strict-g0b">
          <CircleAlert size={13} />
          <span>
            G0b 未就绪：{ (g0b.missing || []).join(' · ') || '数据缺口未补齐' }。最高只能到 research_candidate，不能宣称 research_ready 或交易信号。
            {tradability ? <em>原始日线诊断：涨停候选 {tradability.limitUpCandidates ?? '—'} · 跌停候选 {tradability.limitDownCandidates ?? '—'}；partial，尚未接入回测/gate。</em> : null}
          </span>
        </div>
      ) : null}

      <label className="strict-trad-gate-toggle">
        <input
          type="checkbox"
          data-strict-trad-gate="requireTradability"
          checked={requireTradability}
          disabled={Boolean(busy)}
          onChange={(event) => setRequireTradability(event.target.checked)}
        />
        <span>把约束影子门纳入正式 gate：entry 涨停买受限 + exit 跌停顺延后验证超额均 &gt; 0（默认关；ST/IPO/停牌规则未补齐）</span>
      </label>

      <label className="strict-hyp-link">
        <span>本次预筛对应的人工假设卡（可选）</span>
        <select
          data-strict-hypothesis-link="1"
          value={screenHypothesisId}
          disabled={Boolean(busy)}
          onChange={(event) => setScreenHypothesisId(event.target.value)}
        >
          <option value="">不关联假设卡</option>
          {(hypotheses?.hypotheses || []).map((item) => (
            <option key={item.hypothesisId} value={item.hypothesisId}>{item.hypothesisId} · {item.title}</option>
          ))}
        </select>
      </label>

      <div className="strict-actions">
        <button
          type="button"
          className="btn btn-primary btn-small"
          disabled={Boolean(busy) || payload.factors.length === 0}
          onClick={() => void run('factor_research_p2_screen', {
            ...payload, requireTradability,
            ...(screenHypothesisId ? { hypothesisId: screenHypothesisId } : {}),
          }, () => {
            setNotice('预筛完成：返回结果不含留出日期或留出指标。请核对候选，再决定是否冻结。');
          })}
        >
          {busy === 'factor_research_p2_screen' ? '严格预筛中…' : '严格预筛（仅训练/验证）'}
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-small"
          disabled={Boolean(busy) || !detail?.batchId || !screen || screenedCount === 0 || Boolean(freeze)}
          onClick={() => void run('factor_research_p2_freeze', { batchId: detail?.batchId }, () => {
            setNotice('已冻结本批 screened 候选。冻结后不能更换候选集合。');
          })}
        >
          <Snowflake size={12} /> {busy === 'factor_research_p2_freeze' ? '冻结中…' : freeze ? '已冻结' : `冻结 ${screenedCount} 个候选`}
        </button>
        {!confirmReveal ? (
          <button
            type="button"
            className="btn btn-secondary btn-small strict-reveal-btn"
            disabled={Boolean(busy) || !freeze || isRevealed || consumedByOther}
            onClick={() => setConfirmReveal(true)}
          >
            <Unlock size={12} /> {isRevealed ? '留出已揭盲' : '准备一次性揭盲…'}
          </button>
        ) : (
          <span className="strict-confirm">
            <b>这会永久消费本快照留出并揭示全部冻结候选，确认？</b>
            <button
              type="button"
              className="btn btn-primary btn-small"
              disabled={Boolean(busy)}
              onClick={() => {
                setConfirmReveal(false);
                void run('factor_research_p2_reveal', { batchId: detail?.batchId }, () => {
                  setNotice('留出已一次性揭示。该快照的留出配额现已消费；结果最高 research_candidate。');
                });
              }}
            >确认揭盲</button>
            <button type="button" className="btn btn-secondary btn-small" onClick={() => setConfirmReveal(false)}>取消</button>
          </span>
        )}
      </div>

      {!detail && !loading && (
        <div className="strict-empty">
          <Info size={14} /> 还没有严格批次。用左侧当前候选与参数点击「严格预筛」；不会自动看留出。
        </div>
      )}

      {detail && screen && (
        <div className="strict-batch">
          <div className="strict-batch-head">
            <div>
              <b>{screen.batchId}</b>
              <span>{screen.asOf} · {screen.dataVersion} · {screen.stage} → {freeze ? 'frozen' : '待冻结'} → {reveal ? 'revealed' : '未揭盲'}</span>
            </div>
            <span className="strict-counts">
              预筛 {screen.counts.screened} / {screen.counts.evaluated}（{screen.counts.combinationCount ?? 0} 组合）· 冻结 {freeze?.candidateIds?.length || 0} · 严格候选 {reveal?.counts.researchCandidate ?? '—'}
            </span>
          </div>
          <div className="strict-split">
            <span>训练 {screen.split?.train?.start} → {screen.split?.train?.end}（{screen.split?.train?.days} 日）</span>
            <span>验证 {screen.split?.validation?.start} → {screen.split?.validation?.end}（{screen.split?.validation?.days} 日）</span>
            {reveal?.holdout && <span>留出 {reveal.holdout.start} → {reveal.holdout.end}（{reveal.holdout.days} 日）</span>}
            {screen.pbo?.pbo != null && <span>验证期 PBO {num(screen.pbo.pbo, 3)}（{screen.pbo.periods} 期 · {screen.pbo.combinations} 组合）</span>}
            {screen.cpcv?.meanBestOosSharpe != null && <span>CPCV 最佳 OOS Sharpe 均值 {num(screen.cpcv.meanBestOosSharpe, 3)} · 正路径 {pct(screen.cpcv.positivePathShare)}（{screen.cpcv.paths} 路径）</span>}
            {screen.tradabilityExposure?.affectedShare != null && <span>验证窗涨跌停暴露 {pct(screen.tradabilityExposure.affectedShare)}（买受限 {screen.tradabilityExposure.entryLimitUpRows ?? 0} · 卖受限 {screen.tradabilityExposure.exitLimitDownRows ?? 0}；仅诊断，未剔除）</span>}
          </div>
          <div className="strict-candidate-list">
            {candidates.map((candidate) => (
              <div className={`strict-candidate ${candidate.status}`} key={candidate.id} data-candidate-id={candidate.id}>
                <span className={`strict-status ${candidate.status}`}>
                  {candidate.status === 'screened' ? <Check size={11} /> : <CircleAlert size={11} />}
                  {candidate.status === 'screened' ? '通过预筛' : '未通过'}
                </span>
                <b>{candidate.name} <em>{candidate.kind === 'combination' ? '组合' : '单因子'} · {candidate.direction < 0 ? '反向' : '正向'}</em></b>
                <span>训练 IC {num(candidate.train?.icMean)} / ICIR {num(candidate.train?.icir, 2)}</span>
                <span>验证 IC {num(candidate.validation?.icMean)} / ICIR {num(candidate.validation?.icir, 2)} · 验证超额 {pct(candidate.validationBacktest?.excessTotalReturn)}</span>
                {candidate.validationBacktest?.tradabilitySelected ? <span>选中行受限：涨停买 {candidate.validationBacktest.tradabilitySelected.entryLimitUpSelected ?? 0} · 跌停卖 {candidate.validationBacktest.tradabilitySelected.exitLimitDownSelected ?? 0} · 规则未知 {candidate.validationBacktest.tradabilitySelected.unknownNameSelected ?? 0} / {candidate.validationBacktest.tradabilitySelected.selectedRows ?? 0}（仅统计，未改 base）</span> : null}
                {candidate.validationBacktestEntryConstrained ? <span>次日涨停买受限后超额 {pct(candidate.validationBacktestEntryConstrained.excessTotalReturn)}（仅敏感性，未进 gate）</span> : null}
                {candidate.validationBacktestEntryExitStress ? <span>叠加 exit 跌停再跌一日压力后超额 {pct(candidate.validationBacktestEntryExitStress.excessTotalReturn)} · 回撤 {pct(candidate.validationBacktestEntryExitStress.maxDrawdown)}（仅压力，未进 gate）</span> : null}
                {candidate.validationBacktestExitDelayed1d ? <span>exit 跌停延迟一日卖出后超额 {pct(candidate.validationBacktestExitDelayed1d.excessTotalReturn)} · Sharpe {num(candidate.validationBacktestExitDelayed1d.sharpe, 3)}（仅敏感性，未进 gate）</span> : null}
                {candidate.validationBacktestExitDelayed ? <span>exit 跌停顺延至可卖后超额 {pct(candidate.validationBacktestExitDelayed.excessTotalReturn)} · Sharpe {num(candidate.validationBacktestExitDelayed.sharpe, 3)}（仅敏感性，未进 gate）</span> : null}
                {candidate.tradabilityShadow ? <span>约束影子门 {candidate.tradabilityShadow.passed ? '通过' : '未通过'}（entry 受限 + 规则未知剔除 + exit 顺延后超额均 &gt; 0；不改正式 status）</span> : null}
                <span className="strict-stats">
                  HAC p {pval(candidate.validationStats?.hac?.pOneSided)} · 块 bootstrap p {pval(candidate.validationStats?.bootstrap?.pOneSided)} · BH q {pval(candidate.validationStats?.bhQ)}
                  {candidate.validationStats?.dsr ? ` · DSR ${num(candidate.validationStats.dsr.dsr, 3)}` : ''}
                </span>
                {candidate.gate?.failed?.length ? <small>失败：{candidate.gate.failed.join(' · ')}</small> : null}
              </div>
            ))}
          </div>
          {reveal && (
            <div className="strict-reveal-result">
              <h4><ShieldCheck size={13} /> 严格留出结果 <span>最高 {reveal.maxGrade || 'research_candidate'}；不是可交易信号</span></h4>
              {reveal.candidates?.map((candidate) => (
                <div className={`strict-candidate ${candidate.status}`} key={candidate.id}>
                  <span className={`strict-status ${candidate.status}`}>{candidate.status === 'research_candidate' ? '候选' : '拒绝'}</span>
                  <b>{candidate.factor} <em>{candidate.kind === 'combination' ? '组合' : '单因子'}</em></b>
                  <span>留出 IC {num(candidate.holdout?.icMean)} / ICIR {num(candidate.holdout?.icir, 2)}</span>
                  <span>留出扣费超额 {pct(candidate.holdoutBacktest?.excessTotalReturn)}</span>
                  <span className="strict-stats">
                    HAC p {pval(candidate.holdoutStats?.hac?.pOneSided)} · 块 bootstrap p {pval(candidate.holdoutStats?.bootstrap?.pOneSided)} · BH q {pval(candidate.holdoutStats?.bhQ)}
                    {candidate.holdoutStats?.dsr ? ` · DSR ${num(candidate.holdoutStats.dsr.dsr, 3)}` : ''}
                  </span>
                  {candidate.gate?.failed?.length ? <small>失败：{candidate.gate.failed.join(' · ')}</small> : null}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {memory?.hypotheses?.length ? (
        <div className="strict-memory">
          <span>失败 / 尝试记忆 {memory.rejectedCount ?? 0} / {memory.count ?? memory.hypotheses.length}</span>
          {memory.hypotheses.slice(0, 4).map((item) => (
            <div className={`strict-memory-row ${item.everRejected ? 'rejected' : ''}`} key={item.hypothesisKey}>
              <b>{item.name || item.hypothesisKey}</b>
              <em>{item.latestStatus} · {item.attemptCount} 次尝试 · 不会自动删除或解禁</em>
            </div>
          ))}
        </div>
      ) : null}

      {hypotheses?.hypotheses?.length ? (
        <div className="strict-memory strict-hypotheses">
          <span>人工假设卡 {hypotheses.count ?? hypotheses.hypotheses.length} 张 · 到期 {hypotheses.dueCount ?? 0} 张（预注册意图，不是证据）</span>
          {hypotheses.hypotheses.slice(0, 4).map((item) => (
            <div className="strict-memory-row" key={item.hypothesisId}>
              <b>{item.hypothesisId} · {item.title}</b>
              <span className="strict-hyp-pick-wrap">
                <em>{item.status}{item.due ? ' · 到期' : ''} · 证伪条件 {item.falsify?.length ?? 0} 条</em>
                <button
                  type="button"
                  className="strict-hyp-pick"
                  disabled={Boolean(busy)}
                  onClick={() => {
                    setScreenHypothesisId(item.hypothesisId);
                    onApplyHypothesis?.(item);
                    setNotice(`已带入假设卡 ${item.hypothesisId} 的因子与持有期；方向仍由训练窗决定，请核对后手动预筛。`);
                  }}
                >设为本次预筛假设</button>
              </span>
            </div>
          ))}
        </div>
      ) : null}

      <details className="strict-hyp-form">
        <summary>登记人工假设卡（预注册，不是证据）</summary>
        <form onSubmit={(event) => { event.preventDefault(); void registerHypothesis(); }}>
          <div className="strict-hyp-grid">
            <label>
              <span>标题</span>
              <input data-hyp-field="title" value={hypTitle} onChange={(event) => setHypTitle(event.target.value)} disabled={hypBusy} placeholder="例如：短期成交额拥挤导致反转" />
            </label>
            <label>
              <span>因子 ID（逗号/空格分隔）</span>
              <div className="strict-hyp-factors">
                <input data-hyp-field="factors" value={hypFactors} onChange={(event) => setHypFactors(event.target.value)} disabled={hypBusy} />
                <button type="button" onClick={() => setHypFactors(payload.factors.join(', '))} disabled={hypBusy}>用左侧当前候选</button>
              </div>
            </label>
            <label>
              <span>先验方向</span>
              <select data-hyp-field="priorSign" value={hypSign} onChange={(event) => setHypSign(Number(event.target.value))} disabled={hypBusy}>
                <option value={1}>正向 (+1)</option>
                <option value={-1}>反向 (-1)</option>
              </select>
            </label>
            <label>
              <span>持有期</span>
              <select data-hyp-field="horizon" value={hypHorizon} onChange={(event) => setHypHorizon(Number(event.target.value))} disabled={hypBusy}>
                {[1, 5, 10, 20, 40].map((value) => <option key={value} value={value}>{value} 日</option>)}
              </select>
            </label>
            <label>
              <span>下一次检查</span>
              <input data-hyp-field="nextCheck" value={hypNextCheck} onChange={(event) => setHypNextCheck(event.target.value)} disabled={hypBusy} placeholder="next_snapshot 或 YYYY-MM-DD" />
            </label>
          </div>
          <label className="strict-hyp-wide">
            <span>假设说明（机制、为什么该因子应该有效）</span>
            <textarea data-hyp-field="thesis" rows={2} value={hypThesis} onChange={(event) => setHypThesis(event.target.value)} disabled={hypBusy} />
          </label>
          <label className="strict-hyp-wide">
            <span>证伪条件（每行/分号一条，必须可计算）</span>
            <textarea data-hyp-field="falsify" rows={2} value={hypFalsify} onChange={(event) => setHypFalsify(event.target.value)} disabled={hypBusy} placeholder="例如：验证窗 HAC p 的 BH q > 0.10；验证窗 block bootstrap 下界 <= 0" />
          </label>
          {hypError && <div className="strict-error"><CircleAlert size={13} /> {hypError}</div>}
          <div className="strict-hyp-actions">
            <button type="submit" className="btn btn-secondary btn-small" disabled={hypBusy}>
              <Check size={12} /> {hypBusy ? '登记中…' : '登记为 idea（不可覆盖）'}
            </button>
            <span>只追加假设，不是证据；不会改变任何 gate。</span>
          </div>
        </form>
      </details>

      <details className="strict-hyp-form">
        <summary>记录人工复核结论（追加，不覆盖历史）</summary>
        <form onSubmit={(event) => { event.preventDefault(); void reviewHypothesis(); }}>
          <div className="strict-hyp-grid">
            <label>
              <span>假设卡</span>
              <select data-review-field="hypothesisId" value={revHypId} onChange={(event) => setRevHypId(event.target.value)} disabled={revBusy}>
                {(hypotheses?.hypotheses || []).map((item) => <option key={item.hypothesisId} value={item.hypothesisId}>{item.hypothesisId} · {item.title}</option>)}
              </select>
            </label>
            <label>
              <span>复核结论</span>
              <select data-review-field="outcome" value={revOutcome} onChange={(event) => setRevOutcome(event.target.value)} disabled={revBusy}>
                <option value="inconclusive">inconclusive（证据不足）</option>
                <option value="still_open">still_open（仍待验证）</option>
                <option value="supported">supported（支持）</option>
                <option value="falsified">falsified（证伪）</option>
              </select>
            </label>
            <label>
              <span>证据批次（可选）</span>
              <input data-review-field="evidenceBatchId" value={revBatch} onChange={(event) => setRevBatch(event.target.value)} disabled={revBusy} placeholder="例如 B-..." />
            </label>
            <label>
              <span>更新下一次检查（可选）</span>
              <input data-review-field="nextCheck" value={revNextCheck} onChange={(event) => setRevNextCheck(event.target.value)} disabled={revBusy} placeholder="next_snapshot 或 2027-02-01" />
            </label>
          </div>
          <label className="strict-hyp-wide">
            <span>复核理由（至少 2 字，必须写证据/缺口）</span>
            <textarea data-review-field="note" rows={2} value={revNote} onChange={(event) => setRevNote(event.target.value)} disabled={revBusy} />
          </label>
          {revError && <div className="strict-error"><CircleAlert size={13} /> {revError}</div>}
          <div className="strict-hyp-actions">
            <button type="submit" className="btn btn-secondary btn-small" disabled={revBusy || !hypotheses?.hypotheses?.length}>
              <Check size={12} /> {revBusy ? '追加中…' : '追加复核记录'}
            </button>
            <span>不覆盖旧结论；falsified / supported 后不再显示到期。</span>
          </div>
        </form>
      </details>

      {batches.length > 0 && (
        <div className="strict-history">
          <span>最近严格批次</span>
          {batches.slice(0, 4).map((batch) => (
            <button
              type="button"
              key={batch.batchId}
              className={batch.batchId === detail?.batchId ? 'active' : ''}
              disabled={Boolean(busy)}
              onClick={() => void refresh(batch.batchId)}
            >
              {batch.batchId} · {batch.stage}
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
