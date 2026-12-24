import { useEffect, useRef, useState } from 'react';
import { FlaskConical, Info, Play } from 'lucide-react';
import type { BacktestResult, FactorCatalog } from '../types';
import { MiniLineChart } from './Charts';
import { fmtDecimalPct, fmtFactorValue, fmtNumber, signClass } from '../lib/format';

interface StrategyTesterProps {
  catalog: FactorCatalog | null;
  onOpenFactor: (factorId?: string) => void;
}

const HORIZONS = [5, 10, 20];
const TOP_PCTS = [0.1, 0.2, 0.3];
const COSTS = [0, 10, 20, 40];

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function StrategyTester({ catalog, onOpenFactor }: StrategyTesterProps) {
  const [factor, setFactor] = useState('ROC20');
  const [horizon, setHorizon] = useState(5);
  const [topPct, setTopPct] = useState(0.2);
  const [costBps, setCostBps] = useState(20);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const seqRef = useRef(0);
  const ranOnceRef = useRef(false);

  const run = async (overrides?: Partial<{ factor: string; horizon: number; topPct: number; costBps: number }>) => {
    const seq = ++seqRef.current;
    const payload = {
      factor: overrides?.factor ?? factor,
      horizon: overrides?.horizon ?? horizon,
      topPct: overrides?.topPct ?? topPct,
      costBps: overrides?.costBps ?? costBps,
      universeSize: 300,
      window: 120,
    };
    setLoading(true);
    setError(null);
    try {
      const response = await window.tdxview.request<BacktestResult>('backtest', payload);
      if (seq !== seqRef.current) return;
      setResult(response);
    } catch (err) {
      if (seq !== seqRef.current) return;
      setError(errorText(err));
      setResult(null);
    } finally {
      if (seq === seqRef.current) setLoading(false);
    }
  };

  useEffect(() => {
    if (!ranOnceRef.current) {
      ranOnceRef.current = true;
      void run();
    }
    return () => {
      seqRef.current += 1;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const changeFactor = (value: string) => {
    setFactor(value);
  };

  const metricItems = result
    ? [
        { label: '区间收益', value: fmtDecimalPct(result.metrics.totalReturn), raw: result.metrics.totalReturn, hint: '策略累计收益（扣成本）' },
        { label: '年化收益', value: fmtDecimalPct(result.metrics.annualizedReturn), raw: result.metrics.annualizedReturn, hint: '按 252 个交易日年化' },
        { label: '超额收益', value: fmtDecimalPct(result.metrics.excessTotalReturn), raw: result.metrics.excessTotalReturn, hint: '相对等权基准的累计超额' },
        { label: '最大回撤', value: fmtDecimalPct(result.metrics.maxDrawdown), raw: result.metrics.maxDrawdown, hint: '净值曲线最大峰谷回撤' },
        { label: '夏普比率', value: fmtNumber(result.metrics.sharpe, 2), raw: result.metrics.sharpe, hint: '无风险利率按 0 假设' },
        { label: '年化波动', value: fmtDecimalPct(result.metrics.annualizedVolatility), raw: result.metrics.annualizedVolatility, hint: '策略收益年化波动率' },
      ]
    : [];

  const labels = result?.equityCurve.map((p) => p.date.slice(5)) ?? [];
  const strategyValues = result?.equityCurve.map((p) => p.equity) ?? [];
  const benchmarkValues = result?.equityCurve.map((p) => p.benchmark) ?? [];

  return (
    <div className="strategy-body">
      <div className="strategy-controls">
        <div className="strategy-control">
          <span>Qlib 因子</span>
          <select
            className="dock-select strategy-factor-select"
            value={factor}
            onChange={(event) => changeFactor(event.target.value)}
            disabled={!catalog}
            aria-label="回测因子"
          >
            {!catalog && <option value={factor}>{factor}</option>}
            {catalog?.groups.map((group) => (
              <optgroup key={group.id} label={group.label}>
                {group.factors.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.id} · {item.title}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </div>
        <div className="strategy-control">
          <span>调仓周期</span>
          <select className="dock-select" value={horizon} onChange={(event) => setHorizon(Number(event.target.value))} aria-label="调仓周期">
            {HORIZONS.map((value) => (
              <option key={value} value={value}>{value} 日</option>
            ))}
          </select>
        </div>
        <div className="strategy-control">
          <span>多头范围</span>
          <select className="dock-select" value={topPct} onChange={(event) => setTopPct(Number(event.target.value))} aria-label="多头范围">
            {TOP_PCTS.map((value) => (
              <option key={value} value={value}>Top {Math.round(value * 100)}%</option>
            ))}
          </select>
        </div>
        <div className="strategy-control">
          <span>往返成本</span>
          <select className="dock-select" value={costBps} onChange={(event) => setCostBps(Number(event.target.value))} aria-label="交易成本">
            {COSTS.map((value) => (
              <option key={value} value={value}>{value} bp</option>
            ))}
          </select>
        </div>
        <button className="btn btn-primary btn-small strategy-run" onClick={() => void run()} disabled={loading || !catalog}>
          <Play size={13} fill="currentColor" /> {loading ? '计算中…' : '运行回测'}
        </button>
        <button className="iconbtn" title="在因子实验室查看当前因子" aria-label="查看当前因子" onClick={() => onOpenFactor(factor)}>
          <FlaskConical size={15} />
        </button>
      </div>

      <div className="strategy-content">
        {loading && !result && (
          <div className="dock-loading">
            <div className="loader-ring small" />
            <div>
              <strong>正在运行因子轮动回测</strong>
              <span>计算因子、持有期收益与交易成本，本地完成，不上传任何数据。</span>
            </div>
          </div>
        )}
        {error && !loading && (
          <div className="dock-error">
            <strong>回测未完成</strong>
            <span>{error}</span>
            <button className="btn btn-secondary btn-small" onClick={() => void run()}>重新运行</button>
          </div>
        )}
        {result && (
          <>
            <div className="strategy-metrics">
              {metricItems.map((item) => (
                <div className="strategy-metric" key={item.label} title={item.hint}>
                  <span>{item.label}</span>
                  <strong className={signClass(item.raw)}>{item.value}</strong>
                </div>
              ))}
            </div>

            <div className="strategy-chart-wrap">
              <div className="strategy-chart-head">
                <span>净值曲线</span>
                <div className="strategy-legend">
                  <span><i className="strategy-dot" />策略</span>
                  <span><i className="strategy-dot benchmark" />基准</span>
                  <span className="strategy-param-tag">
                    {result.params.horizon}日 · Top {Math.round(result.params.topPct * 100)}% · {result.params.universeSize}只 · 成本{result.params.costBps}bp
                  </span>
                </div>
              </div>
              <MiniLineChart
                height={116}
                labels={labels}
                series={[
                  { name: '策略', color: '#4c8dff', values: strategyValues, fill: true },
                  { name: '基准', color: '#7d879c', values: benchmarkValues, dashed: true },
                ]}
                formatValue={(v) => v.toFixed(2)}
                includeZero={false}
                yLabelWidth={40}
              />
            </div>

            <div className="strategy-holdings" title={result.method.portfolio}>
              <div className="strategy-holdings-head">
                <span>最近一期入选</span>
                <span className="strategy-holdings-count">前 {result.latestHoldings.length} 名</span>
              </div>
              <div className="strategy-holdings-list">
                {result.latestHoldings.slice(0, 5).map((item) => (
                  <div className="strategy-holding" key={item.symbol}>
                    <span className="strategy-holding-name">{item.name || item.symbol}</span>
                    <span className="strategy-holding-value num">{fmtFactorValue(item.factorValue)}</span>
                  </div>
                ))}
              </div>
              <div className="strategy-holdings-note">
                信号日因子值排名 · 历史回测
              </div>
            </div>
          </>
        )}
      </div>

      {result && (
        <div className="strategy-footnote" title={result.method.warning}>
          <Info size={11} />
          历史 PIT 每日成交额前 300 只 · 后复权 · 不含涨跌停/停牌约束 · 退市缺失，仅供本地研究
          <span className="strategy-footnote-right">
            胜率 {result.metrics.winRate == null ? '—' : `${(result.metrics.winRate * 100).toFixed(1)}%`} · 跑赢基准{' '}
            {result.metrics.beatBenchmarkRate == null ? '—' : `${(result.metrics.beatBenchmarkRate * 100).toFixed(1)}%`}
          </span>
        </div>
      )}
    </div>
  );
}
