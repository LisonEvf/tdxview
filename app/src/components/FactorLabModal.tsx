import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpRight, Download, FlaskConical, Info, RefreshCw, Search, X } from 'lucide-react';
import type { FactorCatalog, FactorDetail, FactorMeta, FactorSeries } from '../types';
import { MiniLineChart, QuantileBars, Sparkline } from './Charts';
import {
  fmtDecimalPct,
  fmtFactorValue,
  fmtNumber,
  fmtPct,
  fmtPrice,
  signClass,
} from '../lib/format';

interface FactorLabModalProps {
  open: boolean;
  catalog: FactorCatalog | null;
  catalogLoading: boolean;
  initialFactor: string | null;
  symbol: string;
  symbolName: string | null;
  onPickSymbol: (symbol: string) => void;
  onClose: () => void;
  onNotify: (message: string, kind?: 'info' | 'error' | 'success') => void;
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function csvCell(value: unknown): string {
  if (value == null) return '';
  const text = String(value);
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function DetailSkeleton() {
  return (
    <div className="factor-detail-skeleton" aria-hidden="true">
      <div className="factor-skeleton-head">
        <span className="sk" style={{ width: 110, height: 30 }} />
        <span className="sk" style={{ width: 180, height: 18, marginLeft: 16 }} />
      </div>
      <span className="sk" style={{ width: '46%', height: 13, marginTop: 16 }} />
      <span className="sk" style={{ width: '88%', height: 42, marginTop: 18 }} />
      <div className="factor-skeleton-metrics">
        {Array.from({ length: 5 }).map((_, i) => (
          <span className="sk" key={i} style={{ height: 74 }} />
        ))}
      </div>
      <div className="factor-skeleton-charts">
        <span className="sk" style={{ height: 196 }} />
        <span className="sk" style={{ height: 196 }} />
      </div>
    </div>
  );
}

export function FactorLabModal({
  open,
  catalog,
  catalogLoading,
  initialFactor,
  symbol,
  symbolName,
  onPickSymbol,
  onClose,
  onNotify,
}: FactorLabModalProps) {
  const [selectedId, setSelectedId] = useState(initialFactor || 'ROC20');
  const [category, setCategory] = useState<string>('all');
  const [search, setSearch] = useState('');
  const [detail, setDetail] = useState<FactorDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [series, setSeries] = useState<FactorSeries | null>(null);
  const [seriesLoading, setSeriesLoading] = useState(false);
  const [seriesError, setSeriesError] = useState<string | null>(null);
  const [retryKey, setRetryKey] = useState(0);
  const detailCache = useRef<Map<string, FactorDetail>>(new Map());
  const detailSeq = useRef(0);
  const seriesSeq = useRef(0);
  const searchRef = useRef<HTMLInputElement | null>(null);

  const factorMeta: FactorMeta | null = useMemo(() => {
    if (catalog) return catalog.factors.find((f) => f.id === selectedId) || null;
    return null;
  }, [catalog, selectedId]);

  const categoryLabel = useMemo(() => {
    const map: Record<string, string> = {};
    catalog?.groups.forEach((group) => {
      map[group.id] = group.label;
    });
    return map;
  }, [catalog]);

  // Reset the selection when the modal opens via a specific factor.
  useEffect(() => {
    if (!open) return;
    const target = initialFactor || 'ROC20';
    setSelectedId(target);
    setSearch('');
    const meta = catalog?.factors.find((f) => f.id === target);
    setCategory(meta?.category || 'all');
    setDetail(null);
    setDetailError(null);
    window.setTimeout(() => searchRef.current?.focus(), 80);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialFactor]);

  // Reload detail when the selected factor, or a retry, changes.
  useEffect(() => {
    if (!open) return undefined;
    const seq = ++detailSeq.current;
    const cached = detailCache.current.get(selectedId);
    if (cached) {
      setDetail(cached);
      setDetailLoading(false);
      setDetailError(null);
      return undefined;
    }
    setDetail(null);
    setDetailLoading(true);
    setDetailError(null);
    window.tdxview
      .request<FactorDetail>('factor_detail', {
        factor: selectedId,
        universeSize: 300,
        window: 120,
        limit: 30,
      })
      .then((response) => {
        if (seq !== detailSeq.current) return;
        detailCache.current.set(selectedId, response);
        setDetail(response);
        setDetailLoading(false);
      })
      .catch((err) => {
        if (seq !== detailSeq.current) return;
        setDetailError(errorText(err));
        setDetailLoading(false);
      });
    return () => {
      // The sequence check above guards against out-of-order responses.
    };
  }, [open, selectedId, retryKey]);

  // The factor series is specific to the current chart symbol.
  useEffect(() => {
    if (!open) return undefined;
    const seq = ++seriesSeq.current;
    setSeries(null);
    setSeriesLoading(true);
    setSeriesError(null);
    window.tdxview
      .request<FactorSeries>('factor_series', { symbol, factor: selectedId, limit: 250 })
      .then((response) => {
        if (seq !== seriesSeq.current) return;
        setSeries(response);
        setSeriesLoading(false);
      })
      .catch((err) => {
        if (seq !== seriesSeq.current) return;
        setSeriesError(errorText(err));
        setSeriesLoading(false);
      });
    return undefined;
  }, [open, symbol, selectedId]);

  useEffect(() => {
    if (!open) return undefined;
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [open, onClose]);

  const visibleFactors = useMemo(() => {
    if (!catalog) return [];
    const needle = search.trim().toLowerCase();
    return catalog.factors.filter((factor) => {
      if (category !== 'all' && factor.category !== category) return false;
      if (!needle) return true;
      return (
        factor.id.toLowerCase().includes(needle) ||
        factor.title.toLowerCase().includes(needle) ||
        factor.description.toLowerCase().includes(needle) ||
        factor.expression.toLowerCase().includes(needle)
      );
    });
  }, [catalog, category, search]);

  const selectFactor = (id: string) => {
    setSelectedId(id);
    const meta = catalog?.factors.find((f) => f.id === id);
    if (meta && category !== 'all' && category !== meta.category) setCategory('all');
  };

  const exportCsv = async () => {
    if (!detail) return;
    const header = ['rank', 'symbol', 'code', 'name', 'price', 'change_pct', 'factor_value', 'zscore', 'percentile'];
    const lines = [
      header.join(','),
      ...detail.ranking.map((row) =>
        [
          row.rank,
          row.symbol,
          row.code,
          row.name ?? '',
          row.price ?? '',
          row.changePct ?? '',
          row.factorValue ?? '',
          row.zscore ?? '',
          row.percentile ?? '',
        ]
          .map(csvCell)
          .join(','),
      ),
    ];
    try {
      const saved = await window.tdxview.saveCsv({
        content: lines.join('\r\n'),
        defaultName: `TDXView_${selectedId}_${detail.sample.latestDate}.csv`,
      });
      if (saved.saved) onNotify(`已导出到 ${saved.filePath}`, 'success');
    } catch (err) {
      onNotify(errorText(err), 'error');
    }
  };

  if (!open) return null;

  const evaluation = detail?.metrics;
  const icLabels = detail?.icSeries.map((p) => p.date.slice(5)) ?? [];
  const icValues = detail?.icSeries.map((p) => p.cum) ?? [];
  const seriesLabels = series?.points.map((p) => p.date.slice(5)) ?? [];
  const seriesValues = series?.points.map((p) => p.value) ?? [];

  return (
    <div className="factor-modal" role="dialog" aria-modal="true" aria-label="Qlib Alpha158 因子实验室">
      <header className="factor-header">
        <div className="factor-header-title">
          <span className="factor-header-icon"><FlaskConical size={20} /></span>
          <div>
            <div className="factor-header-kicker">内置因子库 · Qlib Alpha158</div>
            <h1>因子实验室 <span>Factor Lab</span></h1>
          </div>
        </div>
        <div className="factor-header-search">
          <Search size={15} />
          <input
            ref={searchRef}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="搜索因子 ID、标题或表达式，例如 ROC20 / 动量 / Ref"
            spellCheck={false}
            aria-label="搜索因子"
          />
          {search && (
            <button className="factor-search-clear" title="清空搜索" aria-label="清空搜索" onClick={() => setSearch('')}>
              <X size={14} />
            </button>
          )}
        </div>
        <div className="factor-header-meta">
          <span className="factor-source-pill">{catalog?.source ?? 'Microsoft Qlib Alpha158'}</span>
          <span className="factor-source-sub">{catalog?.count ?? 158} 因子 · v{catalog?.qlibVersion ?? '0.9.7'} · {catalog?.license ?? 'MIT'}</span>
        </div>
        <button className="iconbtn factor-close" title="关闭因子实验室（Esc）" aria-label="关闭因子实验室" onClick={onClose}>
          <X size={19} />
        </button>
      </header>

      <div className="factor-category-tabs" role="tablist" aria-label="因子分类">
        <button
          className={`factor-cat-tab ${category === 'all' ? 'active' : ''}`}
          onClick={() => setCategory('all')}
        >
          全部 <span>{catalog?.count ?? 158}</span>
        </button>
        {catalog?.groups.map((group) => (
          <button
            key={group.id}
            className={`factor-cat-tab ${category === group.id ? 'active' : ''}`}
            onClick={() => setCategory(group.id)}
            title={group.description}
          >
            {group.label} <span>{group.count}</span>
          </button>
        ))}
        {catalogLoading && <span className="factor-cat-loading">正在载入因子目录…</span>}
      </div>

      <div className="factor-main">
        <aside className="factor-catalog">
          <div className="factor-catalog-head">
            <span>因子目录</span>
            <span>{visibleFactors.length} 项</span>
          </div>
          <div className="factor-list">
            {catalogLoading && !catalog && (
              <div className="factor-list-skeleton">
                {Array.from({ length: 16 }).map((_, i) => (
                  <span className="sk" key={i} style={{ height: 38, marginBottom: 6 }} />
                ))}
              </div>
            )}
            {visibleFactors.map((factor) => (
              <button
                key={factor.id}
                className={`factor-list-item ${selectedId === factor.id ? 'active' : ''}`}
                onClick={() => selectFactor(factor.id)}
                title={factor.description}
              >
                <span className="factor-list-main">
                  <strong>{factor.id}</strong>
                  <span>{factor.title}</span>
                </span>
                <span className={`factor-cat-dot cat-${factor.category}`} />
              </button>
            ))}
            {!catalogLoading && catalog && visibleFactors.length === 0 && (
              <div className="factor-list-empty">没有匹配的因子<br /><span>换一个关键词或切回「全部」</span></div>
            )}
          </div>
          <div className="factor-catalog-foot">
            <span>窗口</span>
            <span>{catalog?.windows.join(' / ') ?? '5 / 10 / 20 / 30 / 60'} 日</span>
          </div>
        </aside>

        <section className="factor-content">
          {detailLoading && !detail && <DetailSkeleton />}
          {detailError && !detailLoading && (
            <div className="factor-error">
              <div className="factor-error-icon"><Info size={22} /></div>
              <strong>因子评价暂不可用</strong>
              <p>{detailError}</p>
              <button className="btn btn-secondary btn-small" onClick={() => setRetryKey((k) => k + 1)}>
                <RefreshCw size={13} /> 重新计算
              </button>
            </div>
          )}

          {detail && (
            <>
              <section className="factor-summary">
                <div className="factor-summary-head">
                  <div className="factor-id-block">
                    <span className="factor-id-big">{detail.factor.id}</span>
                    <span className={`factor-cat-chip cat-${detail.factor.category}`}>{categoryLabel[detail.factor.category] || detail.factor.category}</span>
                    {detail.factor.window != null && <span className="factor-window-chip">窗口 {detail.factor.window} 日</span>}
                  </div>
                  <div className="factor-summary-title">{detail.factor.title}</div>
                </div>
                <p className="factor-summary-desc">{detail.factor.description}</p>
                <div className="factor-expression-row">
                  <span className="factor-expression-label">Qlib 表达式</span>
                  <code>{detail.factor.expression}</code>
                  <span className="factor-expression-note">raw feature · 原始特征层</span>
                </div>
              </section>

              <section className="factor-metrics-grid" aria-label="因子评价指标">
                <div className="factor-metric-card" title="日频截面 Spearman RankIC 的均值">
                  <span>RankIC 均值</span>
                  <strong className={signClass(evaluation?.rankIc)}>{evaluation?.rankIc == null ? '—' : evaluation.rankIc.toFixed(4)}</strong>
                  <small>{detail.sample.evalDays} 个有效截面</small>
                </div>
                <div className="factor-metric-card" title="RankIC 均值 ÷ RankIC 标准差（未年化）">
                  <span>ICIR</span>
                  <strong className={signClass(evaluation?.icir)}>{evaluation?.icir == null ? '—' : evaluation.icir.toFixed(3)}</strong>
                  <small>IC 标准差 {evaluation?.icStd == null ? '—' : evaluation.icStd.toFixed(3)}</small>
                </div>
                <div className="factor-metric-card" title="RankIC 为正的交易日占比">
                  <span>IC 胜率</span>
                  <strong>{evaluation?.positiveRate == null ? '—' : `${(evaluation.positiveRate * 100).toFixed(1)}%`}</strong>
                  <small>正 IC 交易日占比</small>
                </div>
                <div className="factor-metric-card" title="每日 Q5 平均标签收益减去 Q1 平均标签收益">
                  <span>多空日均</span>
                  <strong className={signClass(evaluation?.longShortDaily)}>{fmtDecimalPct(evaluation?.longShortDaily)}</strong>
                  <small>Q5 − Q1 · Qlib 标签</small>
                </div>
                <div className="factor-metric-card" title="最新交易日有有效因子值的样本占比">
                  <span>最新覆盖率</span>
                  <strong>{evaluation?.coverage == null ? '—' : `${(evaluation.coverage * 100).toFixed(1)}%`}</strong>
                  <small>{detail.sample.latestCrossSectionCount} / {detail.sample.size} 只</small>
                </div>
              </section>

              <div className="factor-two-col">
                <section className="factor-card">
                  <div className="factor-card-head">
                    <div>
                      <h3>IC 累积曲线</h3>
                      <p>日频 RankIC 的累计和 · {detail.sample.firstEvalDate} → {detail.sample.lastEvalDate}</p>
                    </div>
                    <span className="factor-card-tag">Spearman</span>
                  </div>
                  <MiniLineChart
                    height={166}
                    labels={icLabels}
                    series={[{ name: 'IC 累积', color: '#4c8dff', values: icValues, fill: true }]}
                    formatValue={(v) => v.toFixed(2)}
                    includeZero
                  />
                </section>

                <section className="factor-card">
                  <div className="factor-card-head">
                    <div>
                      <h3>五分组次日收益</h3>
                      <p>按因子值从小到大分为 Q1–Q5 · 等权平均</p>
                    </div>
                    <span className="factor-card-tag">Qlib label</span>
                  </div>
                  <div className="factor-quantile-wrap">
                    <QuantileBars
                      items={detail.quantiles.map((q) => ({ label: q.label, value: q.avgReturn, count: q.count }))}
                      formatValue={(v) => fmtDecimalPct(v, 2)}
                    />
                    <div className="factor-quantile-foot">
                      <span>多空日均 <b className={signClass(evaluation?.longShortDaily)}>{fmtDecimalPct(evaluation?.longShortDaily)}</b></span>
                      <span>Q5 − Q1 等权组合，未扣成本</span>
                    </div>
                  </div>
                </section>
              </div>

              <div className="factor-two-col factor-bottom-grid">
                <section className="factor-card factor-ranking-card">
                  <div className="factor-card-head">
                    <div>
                      <h3>最新截面 · 因子值排名</h3>
                      <p>{detail.sample.latestDate} · {detail.sample.universeLabel}</p>
                    </div>
                    <button className="btn btn-secondary btn-small factor-export" onClick={() => void exportCsv()}>
                      <Download size={13} /> 导出 CSV
                    </button>
                  </div>
                  <div className="factor-table-wrap">
                    <table className="factor-table">
                      <thead>
                        <tr>
                          <th>#</th>
                          <th>标的</th>
                          <th className="num">最新价</th>
                          <th className="num">涨跌幅</th>
                          <th className="num">因子值</th>
                          <th className="num">截面分位</th>
                        </tr>
                      </thead>
                      <tbody>
                        {detail.ranking.map((row) => (
                          <tr
                            key={row.symbol}
                            className="factor-rank-row"
                            tabIndex={0}
                            title={`在图表中打开 ${row.name || row.symbol}`}
                            onClick={() => onPickSymbol(row.symbol)}
                            onKeyDown={(event) => {
                              if (event.key === 'Enter' || event.key === ' ') {
                                event.preventDefault();
                                onPickSymbol(row.symbol);
                              }
                            }}
                          >
                            <td className="factor-rank-index">{row.rank}</td>
                            <td>
                              <div className="factor-rank-name">{row.name || row.code}</div>
                              <div className="factor-rank-code">{row.code}</div>
                            </td>
                            <td className="num">{fmtPrice(row.price)}</td>
                            <td className={`num ${signClass(row.changePct)}`}>{fmtPct(row.changePct)}</td>
                            <td className="num factor-value-cell">{fmtFactorValue(row.factorValue)}</td>
                            <td className="num">
                              <div className="factor-pct-cell">
                                <span className="factor-pct-track"><i style={{ width: `${Math.max(0, Math.min(100, row.percentile ?? 0))}%` }} /></span>
                                <span>{row.percentile == null ? '—' : `${row.percentile.toFixed(0)}%`}</span>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>

                <div className="factor-side-stack">
                  <section className="factor-card factor-series-card">
                    <div className="factor-card-head">
                      <div>
                        <h3>当前标的因子序列</h3>
                        <p>{series?.name || symbolName || ''} · {symbol}</p>
                      </div>
                      <button className="iconbtn" title="关闭因子实验室并返回图表" aria-label="返回图表" onClick={onClose}>
                        <ArrowUpRight size={15} />
                      </button>
                    </div>
                    {seriesLoading && <span className="sk factor-series-skeleton" />}
                    {seriesError && !seriesLoading && <div className="factor-side-error">{seriesError}</div>}
                    {series && !seriesLoading && (
                      <>
                        <div className="factor-series-value-row">
                          <strong className={signClass(series.stats.last != null && series.stats.last - 1 > 0 ? 0.01 : 0)}>
                            {fmtFactorValue(series.stats.last)}
                          </strong>
                          <span>最新值 · {series.stats.latestDate || '—'}</span>
                          <Sparkline values={series.points.map((p) => p.value ?? 0)} width={76} height={24} color="#4c8dff" />
                        </div>
                        <MiniLineChart
                          height={136}
                          labels={seriesLabels}
                          series={[{ name: selectedId, color: '#4c8dff', values: seriesValues, fill: true }]}
                          formatValue={(v) => fmtNumber(v, Math.abs(v) >= 10 ? 2 : 3)}
                          yLabelWidth={48}
                        />
                        <div className="factor-series-stats">
                          <span>均值 <b>{fmtFactorValue(series.stats.mean)}</b></span>
                          <span>最大 <b>{fmtFactorValue(series.stats.max)}</b></span>
                          <span>最小 <b>{fmtFactorValue(series.stats.min)}</b></span>
                          <span>覆盖 <b>{series.coverage == null ? '—' : `${(series.coverage * 100).toFixed(1)}%`}</b></span>
                        </div>
                      </>
                    )}
                  </section>

                  <section className="factor-card factor-method-card">
                    <div className="factor-card-head">
                      <div>
                        <h3>方法与口径</h3>
                        <p>所有数据均在本地计算 · 可复现</p>
                      </div>
                    </div>
                    <dl className="factor-method-list">
                      <div>
                        <dt>样本池</dt>
                        <dd>{detail.sample.universeLabel}</dd>
                      </div>
                      <div>
                        <dt>标签</dt>
                        <dd>{detail.method.label}</dd>
                      </div>
                      <div>
                        <dt>IC</dt>
                        <dd>{detail.method.ic}</dd>
                      </div>
                      <div>
                        <dt>分组</dt>
                        <dd>{detail.method.quantiles}</dd>
                      </div>
                    </dl>
                    <div className="factor-warning">
                      <Info size={13} />
                      <span>{detail.method.warning}</span>
                    </div>
                  </section>
                </div>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
