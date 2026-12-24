import { useEffect, useMemo, useRef, useState } from 'react';
import { Activity, Info, Play, RotateCcw, X } from 'lucide-react';
import type { FactorRotationResult, FactorRotationRollingFactor } from '../types';
import { MiniLineChart } from './Charts';
import { fmtDecimalPct, fmtNumber, signClass } from '../lib/format';

export const ROTATION_FACTOR_PRESETS = [
  'ROC20',
  'RSQR20',
  'BETA20',
  'STD20',
  'CORR20',
  'VSUMP20',
  'VSUMD20',
  'CNTP20',
  'QTLU20',
  'RSV20',
  'RANK20',
  'MA20',
  'WVMA20',
  'VSTD20',
  'KMID',
  'KLEN',
];

const ROTATION_COLORS = [
  '#4c8dff', '#f5c84c', '#e071c9', '#58d6e8', '#26a69a', '#ff9f43', '#ef5350', '#c284ff',
  '#8bc34a', '#ff8fa3', '#4dd0e1', '#ffd166', '#a78bfa', '#5eead4', '#f97316', '#93c5fd',
  '#f472b6', '#22d3ee', '#fde047', '#84cc16', '#fb923c', '#60a5fa', '#d946ef', '#2dd4bf',
];

interface RotationForm {
  factors: string;
  horizon: number;
  topPct: number;
  costBps: number;
  rollingWindow: number;
  topKFactors: number;
  signalLag: number;
  windowDays: number;
}

const DEFAULT_FORM: RotationForm = {
  factors: ROTATION_FACTOR_PRESETS.join(', '),
  horizon: 5,
  topPct: 0.2,
  costBps: 20,
  rollingWindow: 40,
  topKFactors: 3,
  signalLag: 2,
  windowDays: 240,
};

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

function defaultVisibleFactors(factors: FactorRotationRollingFactor[]): Set<string> {
  const ranked = [...factors].sort((a, b) => {
    if (b.timesSelected !== a.timesSelected) return b.timesSelected - a.timesSelected;
    return Math.abs(b.latestIcir ?? 0) - Math.abs(a.latestIcir ?? 0);
  });
  return new Set(ranked.slice(0, 5).map((item) => item.id));
}

interface FactorRotationModalProps {
  open: boolean;
  onClose: () => void;
}

export function FactorRotationModal({ open, onClose }: FactorRotationModalProps) {
  const [form, setForm] = useState<RotationForm>(DEFAULT_FORM);
  const [result, setResult] = useState<FactorRotationResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [visibleFactors, setVisibleFactors] = useState<Set<string>>(new Set());
  const runSeq = useRef(0);

  const run = async () => {
    const factors = parseFactorInput(form.factors);
    if (factors.length === 0) {
      setError('至少输入一个候选因子 ID');
      return;
    }
    if (factors.length > 24) {
      setError('候选因子最多 24 个');
      return;
    }
    const seq = ++runSeq.current;
    setLoading(true);
    setError(null);
    try {
      const next = await window.tdxview.request<FactorRotationResult>('factor_rotation', {
        factors,
        horizon: form.horizon,
        topPct: form.topPct,
        costBps: form.costBps,
        universeSize: 300,
        rollingWindow: form.rollingWindow,
        topKFactors: form.topKFactors,
        signalLag: form.signalLag,
        window: form.windowDays,
      });
      if (seq !== runSeq.current) return;
      setResult(next);
      setVisibleFactors(defaultVisibleFactors(next.rolling.factors));
    } catch (err) {
      if (seq !== runSeq.current) return;
      setError(cleanError(err));
    } finally {
      if (seq === runSeq.current) setLoading(false);
    }
  };

  // First open computes the default run (usually cached in the worker after
  // that). Reopening keeps the last result instead of firing another run.
  useEffect(() => {
    if (!open) return;
    if (!result && !loading) void run();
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

  const orderedFactors = useMemo(() => {
    if (!result) return [];
    return [...result.rolling.factors].sort((a, b) => {
      if (b.timesSelected !== a.timesSelected) return b.timesSelected - a.timesSelected;
      return Math.abs(b.latestIcir ?? 0) - Math.abs(a.latestIcir ?? 0);
    });
  }, [result]);

  const colorOf = (factorId: string): string => {
    const idx = orderedFactors.findIndex((item) => item.id === factorId);
    return ROTATION_COLORS[(idx >= 0 ? idx : 0) % ROTATION_COLORS.length];
  };

  const shownFactors = orderedFactors.filter((item) => visibleFactors.has(item.id));
  const rollingLabels = result ? result.rolling.dates.map((d) => d.slice(5)) : [];
  const icSeries = shownFactors.map((item) => ({
    name: item.id,
    color: colorOf(item.id),
    values: item.ic,
  }));
  const icirSeries = shownFactors.map((item) => ({
    name: item.id,
    color: colorOf(item.id),
    values: item.icir,
  }));
  const equitySeries = result
    ? [
        {
          name: '错位轮动',
          color: '#4c8dff',
          fill: true,
          values: result.equityCurve.map((p) => p.equity),
        },
        {
          name: '等权基准',
          color: '#8e9bb3',
          dashed: true,
          values: result.equityCurve.map((p) => p.benchmark),
        },
      ]
    : [];
  const equityLabels = result ? result.equityCurve.map((p) => p.date.slice(5)) : [];

  const toggleFactor = (id: string) => {
    setVisibleFactors((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const resetForm = () => {
    setForm(DEFAULT_FORM);
    setError(null);
  };

  if (!open) return null;

  const metrics = result?.metrics;
  const params = result?.params;

  return (
    <div className="factor-modal rotation-modal" role="dialog" aria-modal="true" aria-label="因子轮动 · 错位回测">
      <header className="factor-header rotation-header">
        <div className="factor-header-title">
          <span className="factor-header-icon"><Activity size={20} /></span>
          <div>
            <div className="factor-header-kicker">滚动 IC / ICIR · 错位因子选择</div>
            <h1>因子轮动 <span>Walk-forward Rotation</span></h1>
          </div>
        </div>
        <div className="rotation-header-note">
          <span>只看到截至 <b>调仓日前 N 个交易日</b> 的 IC</span>
          <span>不把未来 IC 用于选因子</span>
        </div>
        <button className="iconbtn rotation-close" title="关闭因子轮动（Esc）" aria-label="关闭因子轮动" onClick={onClose}>
          <X size={19} />
        </button>
      </header>

      <div className="rotation-body">
        <section className="rotation-params">
          <div className="rotation-params-head">
            <div>
              <h3>参数</h3>
              <span>候选因子按日度 RankIC / ICIR 滚动检验，每个调仓日重新选择</span>
            </div>
            <button className="rotation-reset" onClick={resetForm} title="恢复默认参数与候选因子">
              <RotateCcw size={12} /> 恢复默认
            </button>
          </div>
          <label className="rotation-factor-input">
            <span>候选因子 IDs（逗号或空格分隔，最多 24 个；市值/行业等候选集未包含）</span>
            <textarea
              className="rotation-factors"
              value={form.factors}
              spellCheck={false}
              rows={2}
              onChange={(event) => setForm((prev) => ({ ...prev, factors: event.target.value }))}
            />
          </label>
          <div className="rotation-controls">
            <label className="rotation-control">
              <span>调仓周期</span>
              <select value={form.horizon} onChange={(event) => setForm((prev) => ({ ...prev, horizon: Number(event.target.value) }))}>
                {[1, 5, 10, 20, 40].map((v) => <option key={v} value={v}>{v} 交易日</option>)}
              </select>
            </label>
            <label className="rotation-control">
              <span>股票持有比例</span>
              <select value={form.topPct} onChange={(event) => setForm((prev) => ({ ...prev, topPct: Number(event.target.value) }))}>
                {[0.1, 0.2, 0.3, 0.5].map((v) => <option key={v} value={v}>Top {Math.round(v * 100)}%</option>)}
              </select>
            </label>
            <label className="rotation-control">
              <span>IC 滚动窗口</span>
              <select value={form.rollingWindow} onChange={(event) => setForm((prev) => ({ ...prev, rollingWindow: Number(event.target.value) }))}>
                {[10, 20, 30, 40, 60].map((v) => <option key={v} value={v}>{v} 日</option>)}
              </select>
            </label>
            <label className="rotation-control">
              <span>每期选择因子数</span>
              <select value={form.topKFactors} onChange={(event) => setForm((prev) => ({ ...prev, topKFactors: Number(event.target.value) }))}>
                {[1, 2, 3, 4, 5].map((v) => <option key={v} value={v}>Top {v}</option>)}
              </select>
            </label>
            <label className="rotation-control">
              <span>信号错位</span>
              <select value={form.signalLag} onChange={(event) => setForm((prev) => ({ ...prev, signalLag: Number(event.target.value) }))}>
                {[2, 3, 5, 10].map((v) => <option key={v} value={v}>{v} 交易日</option>)}
              </select>
            </label>
            <label className="rotation-control">
              <span>回测区间</span>
              <select value={form.windowDays} onChange={(event) => setForm((prev) => ({ ...prev, windowDays: Number(event.target.value) }))}>
                {[120, 180, 240, 300, 360].map((v) => <option key={v} value={v}>最近 {v} 日</option>)}
              </select>
            </label>
            <label className="rotation-control">
              <span>调仓成本</span>
              <select value={form.costBps} onChange={(event) => setForm((prev) => ({ ...prev, costBps: Number(event.target.value) }))}>
                {[0, 10, 20, 40].map((v) => <option key={v} value={v}>{v} bp</option>)}
              </select>
            </label>
            <button className="btn btn-primary btn-small rotation-run" onClick={() => void run()} disabled={loading}>
              <Play size={13} /> {loading ? '计算中…' : '运行错位回测'}
            </button>
          </div>
          <div className="rotation-fixed-note">
            历史 PIT：每日成交额前 N 只 A 股 · 后复权 · 仓库仅含当前上市标的，未建模停牌/涨跌停/ST · 仅本地研究
          </div>
        </section>

        {loading && (
          <div className="rotation-loading">
            <div className="loader-ring" />
            <div>
              <strong>正在计算滚动 IC / ICIR 与错位轮动</strong>
            <span>耗时取决于因子数与窗口；首次会加载历史 PIT 面板，相同参数会被 worker 缓存。</span>
            </div>
          </div>
        )}

        {error && !loading && (
          <div className="rotation-error">
            <Info size={16} />
            <div>
              <strong>计算失败</strong>
              <p>{error}</p>
            </div>
          </div>
        )}

        {!loading && result && metrics && params && (
          <div className="rotation-results">
            <div className="rotation-summary-line">
              <span className="rotation-pill">{params.startDate} → {params.endDate}</span>
              <span>· {params.rebalanceCount} 个调仓期（{params.activeRebalanceCount} 期持仓 / {params.cashRebalanceCount} 期现金）</span>
              <span>· 候选 {params.factors.length} 个因子</span>
              <span>· 错位 {params.signalLag} 交易日（IC cutoff 与调仓日分离）</span>
              <span>· 计算 {result.durationMs} ms</span>
            </div>

            <div className="rotation-metrics">
              <div className="rotation-metric"><span>策略总收益</span><strong className={signClass(metrics.totalReturn)}>{fmtDecimalPct(metrics.totalReturn)}</strong></div>
              <div className="rotation-metric"><span>等权基准收益</span><strong className={signClass(metrics.benchmarkTotalReturn)}>{fmtDecimalPct(metrics.benchmarkTotalReturn)}</strong></div>
              <div className="rotation-metric"><span>超额收益</span><strong className={signClass(metrics.excessTotalReturn)}>{fmtDecimalPct(metrics.excessTotalReturn)}</strong></div>
              <div className="rotation-metric"><span>年化收益</span><strong className={signClass(metrics.annualizedReturn)}>{fmtDecimalPct(metrics.annualizedReturn)}</strong></div>
              <div className="rotation-metric"><span>最大回撤</span><strong className="down">{fmtDecimalPct(metrics.maxDrawdown)}</strong></div>
              <div className="rotation-metric"><span>夏普比率</span><strong>{fmtNumber(metrics.sharpe, 2)}</strong></div>
              <div className="rotation-metric"><span>信息比率</span><strong>{fmtNumber(metrics.informationRatio, 2)}</strong></div>
              <div className="rotation-metric"><span>每期平均选中因子</span><strong>{fmtNumber(metrics.averageSelectedFactors, 2)}</strong></div>
              <div className="rotation-metric"><span>因子切换</span><strong>{params.factorSwitchCount} 次</strong></div>
            </div>

            <section className="rotation-section">
              <div className="rotation-section-head">
                <div>
                  <h3>各个候选因子的滚动 IC / ICIR</h3>
                  <p>{result.rolling.metric} · 窗口 {result.rolling.window} 日 · 点击图例显示/隐藏因子</p>
                </div>
                <div className="rotation-legend-actions">
                  <button onClick={() => setVisibleFactors(new Set(orderedFactors.filter((f) => f.timesSelected > 0).map((f) => f.id)))}>
                    只看被选中
                  </button>
                  <button onClick={() => setVisibleFactors(new Set(orderedFactors.map((f) => f.id)))}>显示全部</button>
                </div>
              </div>
              <div className="rotation-factor-legend">
                {orderedFactors.map((factor) => {
                  const active = visibleFactors.has(factor.id);
                  return (
                    <button
                      key={factor.id}
                      className={`rotation-legend-item ${active ? 'active' : ''}`}
                      data-factor={factor.id}
                      aria-pressed={active}
                      onClick={() => toggleFactor(factor.id)}
                      title={`${factor.title || factor.id} · ${factor.expression || ''}`}
                    >
                      <i style={{ background: colorOf(factor.id) }} />
                      <b>{factor.id}</b>
                      <span>IC {fmtNumber(factor.latestIc, 3)}</span>
                      <span>IR {fmtNumber(factor.latestIcir, 2)}</span>
                      <em>选中 {factor.timesSelected} 期</em>
                    </button>
                  );
                })}
              </div>
              <div className="rotation-charts">
                <div className="rotation-chart-card">
                  <div className="rotation-chart-title">滚动 IC <span>（RankIC 窗口均值）</span></div>
                  <MiniLineChart series={icSeries} labels={rollingLabels} height={196} includeZero formatValue={(v) => fmtNumber(v, 3)} />
                </div>
                <div className="rotation-chart-card">
                  <div className="rotation-chart-title">滚动 ICIR <span>（均值 ÷ 标准差，未年化）</span></div>
                  <MiniLineChart series={icirSeries} labels={rollingLabels} height={196} includeZero formatValue={(v) => fmtNumber(v, 2)} />
                </div>
              </div>
            </section>

            <section className="rotation-section">
              <div className="rotation-section-head">
                <div>
                  <h3>错位轮动净值</h3>
                  <p>每个调仓日只使用 cutoff 日及之前的 IC；若没有滚动 IC &gt; 0 的因子则当期现金。</p>
                </div>
              </div>
              <div className="rotation-chart-card rotation-equity-card">
                <div className="rotation-chart-title">
                  策略净值 <span className="rotation-chart-legend"><i className="rotation-line-key strategy" /> 错位轮动　<i className="rotation-line-key benchmark" /> 等权基准</span>
                </div>
                <MiniLineChart series={equitySeries} labels={equityLabels} height={210} formatValue={(v) => fmtNumber(v, 2)} />
              </div>
            </section>

            <section className="rotation-section">
              <div className="rotation-section-head">
                <div>
                  <h3>调仓记录与因子选择</h3>
                  <p>“IC cutoff” 是选因子时最后允许看到的 IC 日期；每个调仓日都滞后于该日期。</p>
                </div>
              </div>
              <div className="rotation-table-wrap">
                <table className="rotation-table">
                  <thead>
                    <tr>
                      <th>调仓日</th>
                      <th>IC cutoff</th>
                      <th>选中因子（滚动 IC / ICIR）</th>
                      <th className="num">持仓数</th>
                      <th className="num">策略</th>
                      <th className="num">基准</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...result.periods].reverse().map((period) => (
                      <tr key={period.date}>
                        <td>{period.date}</td>
                        <td>{period.cutoffDate}</td>
                        <td>
                          <div className="rotation-selected-factors">
                            {period.selectedFactors.length === 0 && <span className="rotation-cash">现金</span>}
                            {period.selectedFactors.map((item) => (
                              <span className="rotation-factor-chip" key={item.factor}>
                                {item.factor} <em>{fmtNumber(item.rollingIc, 3)} / {fmtNumber(item.rollingIcir, 2)}</em>
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="num">{period.selectedCount}</td>
                        <td className={`num ${signClass(period.netReturn)}`}>{fmtDecimalPct(period.netReturn)}</td>
                        <td className={`num ${signClass(period.benchmarkReturn)}`}>{fmtDecimalPct(period.benchmarkReturn)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="rotation-method">
              <h3><Info size={14} /> 口径与防前视</h3>
              <p>{result.method.selection}</p>
              <p>{result.method.whyCutoff}</p>
              <p>{result.method.portfolio}</p>
              <p>{result.method.execution}</p>
              <p>{result.method.warning}</p>
            </section>
          </div>
        )}

        {!loading && !result && !error && (
          <div className="rotation-empty">
            <Info size={16} />
            <span>等待计算，或调整参数后点击「运行错位回测」。</span>
          </div>
        )}
      </div>
    </div>
  );
}
