import { useEffect, useRef, useState } from 'react';
import {
  Check,
  CircleAlert,
  Clock3,
  FlaskConical,
  Info,
  Layers,
  Microscope,
  Play,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  X,
  XCircle,
} from 'lucide-react';
import type {
  FactorResearchCandidate,
  FactorResearchGateCheck,
  FactorResearchParams,
  FactorResearchRound,
  FactorResearchState,
  FactorRotationResult,
} from '../types';
import { fmtDecimalPct, fmtNumber, signClass } from '../lib/format';
import { buildAutoDecision, eligibleRotationFactors, type AutoDecisionResult } from '../lib/autoDecision';
import { StrictResearchPanel, type StrictResearchPayload } from './StrictResearchPanel';

const DEFAULT_RESEARCH_FACTORS = [
  'KMID', 'KLEN', 'KUP', 'KLOW',
  'ROC5', 'ROC20', 'ROC60', 'RANK20', 'RSV20', 'SUMP20',
  'MA20', 'MA60', 'BETA20', 'RSQR20', 'CORR20', 'RESI20',
  'STD5', 'STD20', 'STD60', 'VSTD20', 'WVMA20', 'CORD20',
  'CNTP20', 'VMA20', 'VSUMP20', 'VWAP0',
];

const FALLBACK_PARAMS: FactorResearchParams = {
  factors: DEFAULT_RESEARCH_FACTORS,
  horizon: 5,
  window: 240,
  trainRatio: 0.5,
  validationRatio: 0.25,
  universeSize: 300,
  costBps: 20,
  topPct: 0.2,
  maxCombinations: 12,
  comboSeedCount: 5,
  minTrainIc: 0.01,
  minTrainIcir: 0.05,
  minValidationIc: 0.01,
  minValidationIcir: 0.05,
  minHoldoutIc: 0.005,
  minCoverage: 0.5,
  maxCorrelation: 0.8,
};

interface ResearchForm {
  factors: string;
  horizon: number;
  window: number;
  topPct: number;
  costBps: number;
  maxCombinations: number;
  comboSeedCount: number;
  minValidationIc: number;
  minValidationIcir: number;
  minHoldoutIc: number;
  maxCorrelation: number;
}

function formFromParams(params: FactorResearchParams): ResearchForm {
  return {
    factors: params.factors.join(', '),
    horizon: params.horizon,
    window: params.window,
    topPct: params.topPct,
    costBps: params.costBps,
    maxCombinations: params.maxCombinations,
    comboSeedCount: params.comboSeedCount,
    minValidationIc: params.minValidationIc,
    minValidationIcir: params.minValidationIcir,
    minHoldoutIc: params.minHoldoutIc,
    maxCorrelation: params.maxCorrelation,
  };
}

function cleanError(error: unknown): string {
  const text = error instanceof Error ? error.message : String(error);
  return text.replace(/^Error invoking remote method '[^']+': (?:Error: )?/, '');
}

function parseFactorInput(text: string): string[] {
  const ids: string[] = [];
  for (const part of text.split(/[\s,，;；]+/)) {
    const id = part.trim().toUpperCase();
    if (id && !ids.includes(id)) ids.push(id);
  }
  return ids;
}

function fmtIc(value: number | null | undefined, digits = 4): string {
  return fmtNumber(value, digits);
}

function checkValue(check: FactorResearchGateCheck): string {
  if (check.value == null) return '—';
  if (check.key === 'coverage') return `${(check.value * 100).toFixed(1)}%`;
  if (check.key === 'holdoutBacktestExcess') return fmtDecimalPct(check.value);
  if (check.key === 'trainIcir' || check.key === 'validationIcir') return fmtNumber(check.value, 2);
  return fmtNumber(check.value, 4);
}

interface ResearchModalProps {
  open: boolean;
  onClose: () => void;
}

export function ResearchModal({ open, onClose }: ResearchModalProps) {
  const [form, setForm] = useState<ResearchForm>(() => formFromParams(FALLBACK_PARAMS));
  const [state, setState] = useState<FactorResearchState | null>(null);
  const [round, setRound] = useState<FactorResearchRound | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [autoDecision, setAutoDecision] = useState<AutoDecisionResult | null>(null);
  const [autoDecisionRunning, setAutoDecisionRunning] = useState(false);
  const [autoDecisionError, setAutoDecisionError] = useState<string | null>(null);
  const defaultsRef = useRef<FactorResearchParams>(FALLBACK_PARAMS);
  const seqRef = useRef(0);
  const autoRef = useRef(false);

  const runRound = async (draft: ResearchForm): Promise<FactorResearchRound | null> => {
    const factors = parseFactorInput(draft.factors);
    if (factors.length === 0) {
      setError('至少输入一个候选因子 ID。');
      return null;
    }
    if (factors.length > 40) {
      setError('自动研究候选因子最多 40 个；可分批探索。');
      return null;
    }
    const base = defaultsRef.current;
    const numeric = [
      draft.horizon, draft.window, draft.topPct, draft.costBps,
      draft.maxCombinations, draft.comboSeedCount, draft.minValidationIc,
      draft.minValidationIcir, draft.minHoldoutIc, draft.maxCorrelation,
    ];
    if (numeric.some((value) => !Number.isFinite(value))) {
      setError('参数必须是有限数字。');
      return null;
    }
    const payload = {
      factors,
      horizon: draft.horizon,
      window: draft.window,
      topPct: draft.topPct,
      costBps: draft.costBps,
      maxCombinations: draft.maxCombinations,
      comboSeedCount: draft.comboSeedCount,
      minValidationIc: draft.minValidationIc,
      minValidationIcir: draft.minValidationIcir,
      minHoldoutIc: draft.minHoldoutIc,
      maxCorrelation: draft.maxCorrelation,
      trainRatio: base.trainRatio,
      validationRatio: base.validationRatio,
      universeSize: base.universeSize,
      minTrainIc: base.minTrainIc,
      minTrainIcir: base.minTrainIcir,
      minCoverage: base.minCoverage,
    };
    const seq = ++seqRef.current;
    setRunning(true);
    setError(null);
    setNotice(null);
    try {
      const result = await window.tdxview.request<FactorResearchRound>('factor_research_round', payload);
      if (seq !== seqRef.current) return null;
      setRound(result);
      setExpandedId(null);
      setShowAll(false);
      const nextState = await window.tdxview.request<FactorResearchState>('factor_research_state', { limit: 8 });
      if (seq !== seqRef.current) return null;
      setState(nextState);
      setNotice(
        result.reused
          ? '同一数据快照与参数已有结果，复用既有轮次，未重复计 trial。'
          : result.counts.gatePassed > 0
            ? `本轮 ${result.counts.gatePassed} 个候选通过验证闸门；仍需人工审阅，未自动晋级到轮动或策略池。`
            : '本轮没有候选通过验证闸门。详细失败原因已写入台账；不将就、不自动晋级。',
      );
      return result;
    } catch (err) {
      if (seq === seqRef.current) setError(cleanError(err));
      return null;
    } finally {
      if (seq === seqRef.current) setRunning(false);
    }
  };

  const runAutoDecision = async (draft: ResearchForm) => {
    if (autoDecisionRunning) return;
    setAutoDecisionRunning(true);
    setAutoDecisionError(null);
    setAutoDecision(null);
    try {
      const roundResult = await runRound(draft);
      if (!roundResult) return;
      const rotationFactors = eligibleRotationFactors(roundResult);
      let rotation: FactorRotationResult | null = null;
      if (rotationFactors.length) {
        rotation = await window.tdxview.request<FactorRotationResult>('factor_rotation', {
          factors: rotationFactors,
          horizon: roundResult.params.horizon,
          topPct: roundResult.params.topPct,
          costBps: roundResult.params.costBps,
          universeSize: roundResult.params.universeSize,
          rollingWindow: 40,
          topKFactors: Math.min(3, rotationFactors.length),
          signalLag: 2,
          window: roundResult.params.window,
        });
      }
      const decision = buildAutoDecision(roundResult, rotation);
      setAutoDecision(decision);
      setNotice(decision.headline);
    } catch (err) {
      setAutoDecisionError(cleanError(err));
    } finally {
      setAutoDecisionRunning(false);
    }
  };

  useEffect(() => {
    if (!open) return undefined;
    autoRef.current = false;
    const seq = ++seqRef.current;
    setLoading(true);
    setRunning(false);
    setError(null);
    setNotice(null);
    setExpandedId(null);
    setShowAll(false);
    setAutoDecision(null);
    setAutoDecisionError(null);
    setAutoDecisionRunning(false);
    window.tdxview
      .request<FactorResearchState>('factor_research_state', { limit: 8 })
      .then((next) => {
        if (seq !== seqRef.current) return;
        defaultsRef.current = next.defaults;
        const nextForm = formFromParams(next.defaults);
        setForm(nextForm);
        setState(next);
        setRound(next.latest);
        setLoading(false);
        if (!next.latest && !autoRef.current) {
          autoRef.current = true;
          void runRound(nextForm);
        }
      })
      .catch((err) => {
        if (seq !== seqRef.current) return;
        setError(cleanError(err));
        setLoading(false);
      });
    return () => {
      if (seq === seqRef.current) seqRef.current += 1;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [open, onClose]);

  if (!open) return null;

  const updateForm = (patch: Partial<ResearchForm>) => {
    setForm((prev) => ({ ...prev, ...patch }));
  };

  const resetForm = () => {
    setForm(formFromParams(defaultsRef.current));
    setError(null);
    setAutoDecision(null);
    setAutoDecisionError(null);
    setNotice('已恢复默认研究参数；点击「运行研究轮次」执行。');
  };

  const viewHistory = async (roundId: string) => {
    if (round?.id === roundId) return;
    setError(null);
    try {
      const detail = await window.tdxview.request<FactorResearchRound>('factor_research_round_detail', { roundId });
      setRound(detail);
      setExpandedId(null);
      setShowAll(false);
      setNotice(`正在查看历史轮次 ${detail.id}（${detail.createdAt}）。`);
    } catch (err) {
      setError(cleanError(err));
    }
  };

  const viewLatest = () => {
    if (state?.latest) {
      setRound(state.latest);
      setExpandedId(null);
      setShowAll(false);
      setNotice(null);
    }
  };

  const candidates = round?.candidates ?? [];
  const shownCandidates = showAll ? candidates : candidates.slice(0, 12);
  const viewingHistory = Boolean(state?.latest && round && state.latest.id !== round.id);
  const strictPayload: StrictResearchPayload = {
    factors: parseFactorInput(form.factors),
    horizon: form.horizon,
    window: form.window,
    topPct: form.topPct,
    costBps: form.costBps,
    trainRatio: defaultsRef.current.trainRatio,
    validationRatio: defaultsRef.current.validationRatio,
    universeSize: defaultsRef.current.universeSize,
    minTrainIc: defaultsRef.current.minTrainIc,
    minTrainIcir: defaultsRef.current.minTrainIcir,
    minValidationIc: form.minValidationIc,
    minValidationIcir: form.minValidationIcir,
    minHoldoutIc: form.minHoldoutIc,
    minCoverage: defaultsRef.current.minCoverage,
    maxCorrelation: form.maxCorrelation,
  };

  return (
    <div className="factor-modal research-modal" role="dialog" aria-modal="true" aria-label="自动因子研究">
      <header className="factor-header research-header">
        <div className="factor-header-title">
          <span className="factor-header-icon"><Microscope size={20} /></span>
          <div>
            <div className="factor-header-kicker">Legacy auto · 训练/验证/留出一次看完 · 不是严格留出验收</div>
            <h1>自动研究（Legacy） <span>Auto Research Loop</span></h1>
          </div>
        </div>
        <div className="research-header-note">
          <span>方向只看训练窗</span>
          <span>验证窗过闸</span>
          <span>旧结果仅供对照</span>
        </div>
        <button className="iconbtn research-close" title="关闭自动研究（Esc）" aria-label="关闭自动研究" onClick={onClose}>
          <X size={19} />
        </button>
      </header>

      <div className="research-body">
        <aside className="research-side">
          <form className="research-form" onSubmit={(event) => { event.preventDefault(); void runRound(form); }}>
            <div className="research-side-head">
              <div>
                <h3>研究参数</h3>
            <p>无 LLM 的确定性引擎，耗时取决于窗口与机器负载</p>
              </div>
              <button type="button" className="research-reset" onClick={resetForm} title="恢复默认参数与候选因子">
                <RotateCcw size={12} /> 默认
              </button>
            </div>

            <label className="research-field">
              <span>候选因子 ID（空格/逗号分隔，最多 40 个）</span>
              <textarea
                className="research-factors"
                value={form.factors}
                onChange={(event) => updateForm({ factors: event.target.value })}
                rows={5}
                spellCheck={false}
                disabled={running}
              />
            </label>

            <div className="research-form-grid">
              <label className="research-field">
                <span>持有周期</span>
            <select data-research-horizon="1" value={form.horizon} onChange={(event) => updateForm({ horizon: Number(event.target.value) })} disabled={running}>
                  {[1, 5, 10, 20, 40].map((value) => <option key={value} value={value}>{value} 个交易日</option>)}
                </select>
              </label>
              <label className="research-field">
                <span>有效窗口（日）</span>
                <input type="number" min={120} max={500} step={10} value={form.window} onChange={(event) => updateForm({ window: Number(event.target.value) })} disabled={running} />
              </label>
              <label className="research-field">
                <span>多头比例</span>
                <select value={form.topPct} onChange={(event) => updateForm({ topPct: Number(event.target.value) })} disabled={running}>
                  {[0.1, 0.2, 0.3, 0.5].map((value) => <option key={value} value={value}>{Math.round(value * 100)}%</option>)}
                </select>
              </label>
              <label className="research-field">
                <span>成本（bp / 次）</span>
                <input type="number" min={0} max={200} step={5} value={form.costBps} onChange={(event) => updateForm({ costBps: Number(event.target.value) })} disabled={running} />
              </label>
              <label className="research-field">
                <span>最多组合数</span>
                <input type="number" min={0} max={20} step={1} value={form.maxCombinations} onChange={(event) => updateForm({ maxCombinations: Number(event.target.value) })} disabled={running} />
              </label>
              <label className="research-field">
                <span>组合种子数</span>
                <input type="number" min={2} max={8} step={1} value={form.comboSeedCount} onChange={(event) => updateForm({ comboSeedCount: Number(event.target.value) })} disabled={running} />
              </label>
              <label className="research-field">
                <span>验证 IC 下限</span>
                <input type="number" step={0.001} value={form.minValidationIc} onChange={(event) => updateForm({ minValidationIc: Number(event.target.value) })} disabled={running} />
              </label>
              <label className="research-field">
                <span>验证 ICIR 下限</span>
                <input type="number" step={0.01} value={form.minValidationIcir} onChange={(event) => updateForm({ minValidationIcir: Number(event.target.value) })} disabled={running} />
              </label>
              <label className="research-field">
                <span>留出 IC 下限</span>
                <input type="number" step={0.001} value={form.minHoldoutIc} onChange={(event) => updateForm({ minHoldoutIc: Number(event.target.value) })} disabled={running} />
              </label>
              <label className="research-field">
                <span>相关上限 |ρ|</span>
                <input type="number" step={0.05} min={0} max={1} value={form.maxCorrelation} onChange={(event) => updateForm({ maxCorrelation: Number(event.target.value) })} disabled={running} />
              </label>
            </div>

            <div className="research-fixed-note">
              历史 PIT 每日成交额前 {defaultsRef.current.universeSize} 只 · 后复权 · 仓库仅含当前上市标的；训练 {Math.round(defaultsRef.current.trainRatio * 100)}% → purge 后验证 {Math.round(defaultsRef.current.validationRatio * 100)}% → 其余留出；仍缺退市/交易约束/行业市值控制。
            </div>

            <button
              type="button"
              className="btn btn-primary btn-small auto-decision-run"
              data-auto-decision-run="1"
              disabled={running || autoDecisionRunning}
              onClick={() => void runAutoDecision(form)}
            >
              <Sparkles size={13} /> {autoDecisionRunning ? '正在研究并轮动…' : '一键自动决策'}
            </button>
            <button type="submit" className="btn btn-primary btn-small research-run" disabled={running || autoDecisionRunning}>
              <Play size={13} /> {running ? '正在筛选、验证、组合…' : '运行研究轮次'}
            </button>
            <div className="research-side-note">
              一键自动决策 = 运行本轮研究 → 取通过闸门的正向成员 → 自动跑错位轮动 → 给出「用/空仓/不启用」结论；不会下单。
              这是 legacy auto 入口：一次调用已看过留出，只能作自动闸门；严格留出请用顶部 P2 批次。
            </div>
          </form>

          <section className="research-history">
            <div className="research-side-head">
              <div>
                <h3>研究台账</h3>
                <p>{state ? `${state.roundCount} 轮 · 累计 ${state.trialCount} 个 trial` : '读取中…'}</p>
              </div>
              {viewingHistory && (
                <button type="button" className="research-latest-link" onClick={viewLatest}>回到最新</button>
              )}
            </div>
            {state?.rounds.length === 0 && <div className="research-history-empty">还没有轮次。</div>}
            {state?.rounds.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`research-history-row ${round?.id === item.id ? 'active' : ''}`}
                data-round-id={item.id}
                onClick={() => void viewHistory(item.id)}
                title={item.stopReason}
              >
                <span className="research-history-top">
                  <b>{item.dataAsOf}</b>
                  <em className={item.gatePassed > 0 ? 'ok' : 'none'}>{item.gatePassed > 0 ? `通过 ${item.gatePassed}` : '未通过'}</em>
                </span>
                <span className="research-history-meta">{item.createdAt.replace('T', ' ').slice(0, 19)} · {item.evaluated} 个候选 · {item.trialCount} 累计 trial</span>
              </button>
            ))}
            {state && state.roundCount > state.rounds.length && (
              <div className="research-history-more">只显示最近 {state.rounds.length} 轮 / 共 {state.roundCount} 轮；旧轮次仍在 ledger。</div>
            )}
          </section>
        </aside>

        <main className="research-main">
          {autoDecisionError && (
            <div className="auto-decision-error" role="alert">
              <CircleAlert size={14} />
              <span>自动决策中断：{autoDecisionError}</span>
            </div>
          )}

          {autoDecision && (
            <section className={`auto-decision action-${autoDecision.action}`} data-auto-decision={autoDecision.action}>
              <div className="auto-decision-head">
                <span className="auto-decision-kicker"><Sparkles size={12} /> 一键自动决策</span>
                <strong>{autoDecision.headline}</strong>
              </div>
              <p className="auto-decision-detail">{autoDecision.detail}</p>
              <div className="auto-decision-chain">
                <span>挖因子：{autoDecision.research.evaluated} 个候选 → {autoDecision.research.gatePassed} 个通过自动闸门</span>
                <span>送轮动：{autoDecision.rotationCandidates.length ? autoDecision.rotationCandidates.join(' / ') : '无正向可用成员'}</span>
                {autoDecision.rotation && (
                  <span>
                    最新调仓：{autoDecision.rotation.periodDate}（cutoff {autoDecision.rotation.cutoffDate}）· 选中 {autoDecision.rotation.selectedFactors.length} 个 ·
                    历史超额 {fmtDecimalPct(autoDecision.rotation.excessTotalReturn)} · 最大回撤 {fmtDecimalPct(autoDecision.rotation.maxDrawdown)}
                  </span>
                )}
              </div>
              {autoDecision.rotation && autoDecision.rotation.selectedFactors.length > 0 && (
                <div className="auto-decision-factors">
                  {autoDecision.rotation.selectedFactors.map((item) => (
                    <span key={item.factor}><b>{item.factor}</b> · ICIR {fmtNumber(item.rollingIcir, 2)}</span>
                  ))}
                </div>
              )}
              <div className="auto-decision-next"><b>下一次怎么重算：</b>{autoDecision.nextCheck}</div>
              <small className="auto-decision-limits">{autoDecision.limits}</small>
            </section>
          )}
          <StrictResearchPanel
            open={open}
            payload={strictPayload}
            onApplyHypothesis={(hypothesis) => {
              const patch: Partial<ResearchForm> = {};
              if (hypothesis.factorIds?.length) patch.factors = hypothesis.factorIds.join(', ');
              if (hypothesis.horizon) patch.horizon = hypothesis.horizon;
              if (Object.keys(patch).length) updateForm(patch);
            }}
          />
          {(error || loading || running || autoDecisionRunning) && (
            <div className={`research-banner ${error ? 'error' : (running || autoDecisionRunning) ? 'running' : 'loading'}`}>
              {error ? <CircleAlert size={14} /> : (running || autoDecisionRunning) ? <Clock3 size={14} /> : <Info size={14} />}
              <span>
                {error || (running
              ? '正在自动筛选、验证、搜索组合；首轮可能需数分钟，结果会写入研究台账。'
                  : autoDecisionRunning
                    ? '正在把通过闸门的正向因子送入错位轮动并生成自动决策…'
                  : '正在读取研究台账…')}
              </span>
            </div>
          )}

          {notice && !running && (
            <div className="research-notice" role="status">
              <span>{notice}</span>
              {viewingHistory && <button type="button" onClick={viewLatest}>查看最新</button>}
            </div>
          )}

          {!round && !loading && !running && !error && (
            <div className="research-empty">
              <Microscope size={22} />
              <h3>还没有研究轮次</h3>
              <p>调整左侧参数，点击「运行研究轮次」。第一次会从候选因子池做训练→验证→留出筛选，并生成等权 rank 组合。</p>
            </div>
          )}

          {round && (
            <div className={`research-result ${running ? 'stale' : ''}`}>
              <div className="research-round-head">
                <div>
                  <div className="research-round-kicker">Round {round.id} · {round.createdAt.replace('T', ' ').slice(0, 19)}</div>
                  <h2>本轮研究 {round.reused ? '（复用已有结果）' : ''}</h2>
                  <p>数据截至 {round.asOf} · 耗时 {(round.durationMs / 1000).toFixed(1)} 秒 · “验证”用于选择；“留出”只做最终闸门。</p>
                </div>
                <div className={`research-decision ${round.counts.gatePassed > 0 ? 'ok' : 'warn'}`} data-gate-passed={round.counts.gatePassed}>
                  {round.counts.gatePassed > 0 ? <ShieldCheck size={15} /> : <CircleAlert size={15} />}
                  <div>
                    <strong>{round.counts.gatePassed > 0 ? `${round.counts.gatePassed} 个候选通过闸门` : '本轮没有候选通过闸门'}</strong>
                    <span>{round.counts.gatePassed > 0 ? '只是研究候选，仍需人工晋级' : '不将就、不自动晋级；原因已记录'}</span>
                  </div>
                </div>
              </div>

              <div className="research-summary-grid">
                <div data-metric="evaluated"><span>本轮候选</span><strong>{round.counts.evaluated}</strong><em>{round.counts.singleCount} 单因子 + {round.counts.combinationCount} 组合</em></div>
                <div data-metric="passed"><span>通过闸门</span><strong className={round.counts.gatePassed > 0 ? 'up' : ''}>{round.counts.gatePassed}</strong><em>{round.counts.validatedSingles} 单因子 · {round.counts.validatedCombinations} 组合</em></div>
                <div data-metric="trials"><span>累计 trial</span><strong>{round.counts.totalTrials}</strong><em>本轮 {round.counts.evaluated} 个；失败也计数</em></div>
                <div data-metric="seeds"><span>组合种子</span><strong>{round.counts.comboSeeds}</strong><em>{round.counts.comboSeedFactors.join(' / ') || '—'}</em></div>
                <div data-metric="validation"><span>验证 IC 门槛</span><strong>{round.params.minValidationIc}</strong><em>ICIR ≥ {round.params.minValidationIcir}</em></div>
                <div data-metric="holdout"><span>留出窗</span><strong>{round.split.holdout.days} 日</strong><em>purge {round.split.purgeDays} 日</em></div>
              </div>

              <div className="research-split">
                <div className="research-split-title"><Layers size={13} /> 时间切分 <span>holdout 不参与方向/候选生成</span></div>
                <div className="research-split-bar">
                  <div className="research-split-cell train"><b>训练</b><span>{round.split.train.start} → {round.split.train.end}</span><em>{round.split.train.days} 日</em></div>
                  <div className="research-split-gap" title={`purge ${round.split.purgeDays} 日，防止标签窗口重叠`}>purge<br />{round.split.purgeDays}日</div>
                  <div className="research-split-cell validation"><b>验证</b><span>{round.split.validation.start} → {round.split.validation.end}</span><em>{round.split.validation.days} 日</em></div>
                  <div className="research-split-gap" title={`purge ${round.split.purgeDays} 日，防止标签窗口重叠`}>purge<br />{round.split.purgeDays}日</div>
                  <div className="research-split-cell holdout"><b>留出</b><span>{round.split.holdout.start} → {round.split.holdout.end}</span><em>{round.split.holdout.days} 日</em></div>
                </div>
                <p>{round.split.note}</p>
              </div>

              {round.counts.gatePassed > 0 && round.leader && (
                <div className="research-leader-card">
                  <div className="research-leader-icon"><ShieldCheck size={17} /></div>
                  <div>
                    <div className="research-leader-kicker">本轮通过闸门的领跑候选</div>
                    <strong>{round.leader.displayName}</strong>
                    <span>
                      验证 IC {fmtIc(round.leader.validation.icMean)} · ICIR {fmtNumber(round.leader.validation.icir, 2)} · 留出 IC {fmtIc(round.leader.holdout.icMean)} · 留出扣费超额 {fmtDecimalPct(round.leader.holdoutBacktest.excessTotalReturn)}
                    </span>
                  </div>
                </div>
              )}

              <section className="research-section">
                <div className="research-section-head">
                  <div>
                    <h3>候选与闸门详情</h3>
                    <p>点击一行展开：表达式、分段 IC、所有 check 的数值和留出窗回测。未通过也完整保留。</p>
                  </div>
                  <span className="research-count-note">显示 {shownCandidates.length} / {candidates.length}</span>
                </div>
                <div className="research-candidate-table">
                  <div className="research-candidate-head">
                    <span>候选</span>
                    <span>类型</span>
                    <span className="num">验证 IC</span>
                    <span className="num">验证 ICIR</span>
                    <span className="num">留出 IC</span>
                    <span className="num">留出超额</span>
                    <span>闸门</span>
                  </div>
                  {shownCandidates.map((candidate) => {
                    const expanded = expandedId === candidate.id;
                    return (
                      <div className={`research-candidate-block ${expanded ? 'open' : ''}`} key={candidate.id}>
                        <button
                          type="button"
                          className="research-candidate-row"
                          data-candidate-id={candidate.id}
                          data-status={candidate.status}
                          aria-expanded={expanded}
                          onClick={() => setExpandedId(expanded ? null : candidate.id)}
                        >
                          <span className="research-candidate-name"><b>{candidate.displayName}</b><em>{candidate.family}</em></span>
                          <span className={`research-kind ${candidate.kind}`}>{candidate.kind === 'combination' ? '组合' : '单因子'}</span>
                          <span className={`num ${signClass(candidate.validation.icMean)}`}>{fmtIc(candidate.validation.icMean)}</span>
                          <span className={`num ${signClass(candidate.validation.icir)}`}>{fmtNumber(candidate.validation.icir, 2)}</span>
                          <span className={`num ${signClass(candidate.holdout.icMean)}`}>{fmtIc(candidate.holdout.icMean)}</span>
                          <span className={`num ${signClass(candidate.holdoutBacktest.excessTotalReturn)}`}>{fmtDecimalPct(candidate.holdoutBacktest.excessTotalReturn)}</span>
                          <span className={`research-status ${candidate.gate.passed ? 'ok' : 'fail'}`}>
                            {candidate.gate.passed ? <Check size={11} /> : <XCircle size={11} />}
                            {candidate.gate.passed ? '通过' : `未通过 · ${candidate.gate.failed.length} 项`}
                          </span>
                        </button>
                        {expanded && (
                          <CandidateDetail candidate={candidate} horizon={round.params.horizon} topPct={round.params.topPct} />
                        )}
                      </div>
                    );
                  })}
                </div>
                {candidates.length > 12 && (
                  <button type="button" className="research-show-all" onClick={() => setShowAll((value) => !value)}>
                    {showAll ? '只显示前 12 个' : `显示全部 ${candidates.length} 个候选`}
                  </button>
                )}
              </section>

              <section className="research-method">
                <h3><Info size={14} /> 口径、防前视与限制</h3>
                <div className="research-method-grid">
                  {Object.entries(round.method).map(([key, value]) => (
                    <p key={key}><b>{key}</b>{value}</p>
                  ))}
                </div>
                <p className="research-threshold-line">
                  门槛：训练 IC ≥ {round.thresholds.minTrainIc} / ICIR ≥ {round.thresholds.minTrainIcir}；
                  验证 IC ≥ {round.thresholds.minValidationIc} / ICIR ≥ {round.thresholds.minValidationIcir}；
                  留出 IC ≥ {round.thresholds.minHoldoutIc}；覆盖 ≥ {Math.round(round.thresholds.minCoverage * 100)}%；|相关| &lt; {round.thresholds.maxCorrelation}；
                  留出扣费 Top {Math.round(round.params.topPct * 100)}% 超额 &gt; 0。
                </p>
              </section>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}

function CandidateDetail({
  candidate,
  horizon,
  topPct,
}: {
  candidate: FactorResearchCandidate;
  horizon: number;
  topPct: number;
}) {
  const backtest = candidate.holdoutBacktest;
  return (
    <div className="research-candidate-detail">
      <div className="research-detail-top">
        <div className="research-expression">
          <h4><FlaskConical size={12} /> 表达式 / 构成</h4>
          <code>{candidate.expression}</code>
          <div className="research-members">
            {candidate.members.map((member) => (
              <span key={member.factor}>
                {member.factor} {member.direction < 0 ? '反向' : '正向'} · 权重 {fmtNumber(member.weight, 3)}
              </span>
            ))}
          </div>
          <p>{candidate.source} · 方向在训练窗学得 · 来源 {candidate.kind === 'combination' ? '等权 rank 组合' : 'Alpha158 目录'}</p>
        </div>
        <div className="research-seg-table">
          <h4>分段表现</h4>
          <table>
            <thead>
              <tr><th>阶段</th><th className="num">RankIC</th><th className="num">ICIR</th><th className="num">胜率</th><th className="num">天数</th></tr>
            </thead>
            <tbody>
              {(['train', 'validation', 'holdout'] as const).map((part) => {
                const metric = candidate[part];
                return (
                  <tr key={part}>
                    <td>{part === 'train' ? '训练' : part === 'validation' ? '验证' : '留出'}</td>
                    <td className={`num ${signClass(metric.icMean)}`}>{fmtIc(metric.icMean)}</td>
                    <td className={`num ${signClass(metric.icir)}`}>{fmtNumber(metric.icir, 2)}</td>
                    <td className="num">{metric.icWinRate == null ? '—' : `${(metric.icWinRate * 100).toFixed(1)}%`}</td>
                    <td className="num">{metric.days}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="research-coverage-line">
            覆盖率（验证）：{candidate.coverage.validation == null ? '—' : `${(candidate.coverage.validation * 100).toFixed(1)}%`}
            {candidate.incrementalValidationIc != null && ` · 相对最佳成员增量 IC ${fmtIc(candidate.incrementalValidationIc)}`}
          </p>
        </div>
      </div>

      <div className="research-gate-block">
        <h4>逐项闸门 <span>{candidate.gate.passedChecks} / {candidate.gate.totalChecks} 通过</span></h4>
        <div className="research-gate-checks">
          {candidate.gate.checks.map((check) => (
            <span key={check.key} className={`research-gate-chip ${check.passed ? 'ok' : 'fail'}`} title={check.label}>
              {check.passed ? <Check size={11} /> : <XCircle size={11} />}
              <span>{check.label}</span>
              <code>{checkValue(check)}</code>
            </span>
          ))}
        </div>
        {candidate.gate.failedLabels.length > 0 && (
          <div className="research-fail-reason">
            未通过：{candidate.gate.failedLabels.join('；')}
          </div>
        )}
      </div>

      <div className="research-backtest-block">
        <h4><Clock3 size={12} /> 留出窗 Top-{Math.round(topPct * 100)}% 多头回测 <span>{backtest.periods} 个调仓期 · {candidate.kind === 'combination' ? '本组合' : '本因子'} · 扣费</span></h4>
        <div className="research-backtest-metrics">
          <div><span>组合收益</span><strong className={signClass(backtest.totalReturn)}>{fmtDecimalPct(backtest.totalReturn)}</strong></div>
          <div><span>等权基准</span><strong className={signClass(backtest.benchmarkTotalReturn)}>{fmtDecimalPct(backtest.benchmarkTotalReturn)}</strong></div>
          <div><span>超额</span><strong className={signClass(backtest.excessTotalReturn)}>{fmtDecimalPct(backtest.excessTotalReturn)}</strong></div>
          <div><span>最大回撤</span><strong className="down">{fmtDecimalPct(backtest.maxDrawdown)}</strong></div>
          <div><span>夏普</span><strong>{fmtNumber(backtest.sharpe, 2)}</strong></div>
          <div><span>换手（每期）</span><strong>{backtest.averageTurnover == null ? '—' : `${(backtest.averageTurnover * 100).toFixed(0)}%`}</strong></div>
        </div>
        <div className="research-backtest-curve">
          {backtest.equityCurve.map((point) => (
            <span key={point.date} title={`${point.date} · 组合 ${fmtDecimalPct(point.netReturn)} · 基准 ${fmtDecimalPct(point.benchmarkReturn)}`}>
              <i style={{ height: `${Math.max(3, Math.min(100, 50 + ((point.netReturn ?? 0) * 340)))}%` }} className={signClass(point.netReturn)} />
            </span>
          ))}
        </div>
        <p>每 {horizon} 个交易日调仓，做多分数最高的 {Math.round(topPct * 100)}%，相对同窗等权基准；样本期较短，仅作闸门证据，不单独用于决策。</p>
      </div>
    </div>
  );
}
