import { ChevronRight, FlaskConical } from 'lucide-react';
import type { FactorSnapshot, Health, SymbolItem } from '../types';
import { fmtAmount, fmtCompact, fmtFactorValue, fmtPct, fmtPrice, fmtVolume, marketClass, marketLabel, signClass } from '../lib/format';
import { Sparkline } from './Charts';

interface RightSidebarProps {
  quote: SymbolItem | null;
  loading: boolean;
  health: Health | null;
  snapshot: FactorSnapshot | null;
  snapshotLoading: boolean;
  snapshotError: string | null;
  onOpenFactor: (factorId?: string) => void;
  onRetrySnapshot: () => void;
}

function Stat({ label, value, className = '' }: { label: string; value: string; className?: string }) {
  return (
    <div className="detail-stat">
      <span className="detail-stat-label">{label}</span>
      <span className={`detail-stat-value num ${className}`}>{value}</span>
    </div>
  );
}

function zTone(z: number | null | undefined): { label: string; cls: string } {
  if (z == null || !Number.isFinite(z)) return { label: '—', cls: 'neutral' };
  if (z >= 1) return { label: '偏高', cls: 'high' };
  if (z <= -1) return { label: '偏低', cls: 'low' };
  return { label: '中性', cls: 'neutral' };
}

export function RightSidebar({
  quote,
  loading,
  health,
  snapshot,
  snapshotLoading,
  snapshotError,
  onOpenFactor,
  onRetrySnapshot,
}: RightSidebarProps) {
  const direction = signClass(quote?.changePct);
  const low = quote?.week52Low ?? null;
  const high = quote?.week52High ?? null;
  const rangePct =
    low != null && high != null && high > low && quote?.price != null
      ? Math.max(0, Math.min(100, ((quote.price - low) / (high - low)) * 100))
      : null;
  const liveClock = quote?.live && quote.fetchedAt ? quote.fetchedAt.slice(11, 19) : null;

  return (
    <aside className="right-sidebar">
      <div className="rs-header">
        <div>
          <span className="rs-eyebrow">标的详情</span>
          <span className="rs-dot" />
          <span className="rs-header-sub">
            {quote?.live ? `实时 · ${liveClock || '更新中'}` : `${quote?.tradeDate || health?.asOf || '—'} 收盘`}
          </span>
        </div>
      </div>

      <div className="rs-scroll">
        {!quote && loading && (
          <div className="rs-skeleton" aria-hidden="true">
            <span className="sk" style={{ width: '46%', height: 18 }} />
            <span className="sk" style={{ width: '30%', height: 12, marginTop: 8 }} />
            <span className="sk" style={{ width: '58%', height: 34, marginTop: 22 }} />
            <div className="rs-skeleton-grid">
              {Array.from({ length: 8 }).map((_, i) => (
                <span className="sk" key={i} style={{ height: 38 }} />
              ))}
            </div>
          </div>
        )}

        {quote && (
          <>
            <section className="rs-company">
              <div className="rs-company-head">
                <span className={`rs-avatar ${marketClass(quote.market)}`}>{marketLabel(quote.market)}</span>
                <div className="rs-company-name-wrap">
                  <h2>{quote.name}</h2>
                  <div className="rs-company-code">
                    {quote.market}.{quote.code}
                    {quote.rawName && quote.rawName !== quote.name && <span title="行情仓库中的原始简称"> · 原始简称 {quote.rawName}</span>}
                  </div>
                </div>
              </div>
              <div className="rs-quote-line">
                <span className={`rs-big-price num ${direction}`}>{fmtPrice(quote.price)}</span>
                <span className={`rs-big-change num ${direction}`}>
                  {quote.change != null && `${quote.change > 0 ? '+' : ''}${quote.change.toFixed(2)}`}
                  <em>{fmtPct(quote.changePct)}</em>
                </span>
              </div>
              <div className="rs-quote-note">
                {quote.live ? 'A 股 · TDX 上游实时快照 · 未复权' : 'A 股 · 主板/注册制 · 本地日线快照 · 未复权'}
              </div>
            </section>

            <section className="rs-section">
              <div className="rs-section-title">
                <span>交易统计</span>
                <span className="rs-section-date">
                  {quote.live ? `实时 ${liveClock || '—'}` : quote.tradeDate || health?.asOf}
                </span>
              </div>
              <div className="detail-stats-grid">
                <Stat label="今开" value={fmtPrice(quote.open)} />
                <Stat label="最高" value={fmtPrice(quote.high)} className={quote.high != null && quote.prevClose != null && quote.high > quote.prevClose ? 'up' : ''} />
                <Stat label="最低" value={fmtPrice(quote.low)} className={quote.low != null && quote.prevClose != null && quote.low < quote.prevClose ? 'down' : ''} />
                <Stat label="昨收" value={fmtPrice(quote.prevClose)} />
                <Stat label="成交量" value={fmtVolume(quote.volume)} />
                <Stat label="成交额" value={fmtAmount(quote.amount)} />
                <Stat label="振幅" value={quote.amplitudePct != null ? `${quote.amplitudePct.toFixed(2)}%` : '—'} />
                <Stat label="换手率" value={quote.turnoverPct != null ? `${quote.turnoverPct.toFixed(2)}%` : '—'} />
              </div>
              {low != null && high != null && rangePct != null && (
                <div className="rs-range">
                  <div className="rs-range-head">
                    <span>52 周区间</span>
                    <span>
                      {fmtPrice(low)} — {fmtPrice(high)}
                    </span>
                  </div>
                  <div className="rs-range-track">
                    <span className="rs-range-marker" style={{ left: `${rangePct}%` }} />
                  </div>
                  <div className="rs-range-foot">
                    <span>52周低</span>
                    <span>当前 {quote.price != null ? fmtPrice(quote.price) : '—'}</span>
                    <span>52周高</span>
                  </div>
                </div>
              )}
            </section>

            <section className="rs-section rs-factor-section">
              <div className="rs-section-title">
                <span className="rs-factor-heading">
                  <FlaskConical size={14} /> Qlib Alpha158 因子快照
                </span>
                <button className="rs-link" onClick={() => onOpenFactor()}>
                  因子实验室 <ChevronRight size={12} />
                </button>
              </div>
              <p className="rs-factor-desc">
                {quote.live
                  ? `因子值仍来自本地快照 ${health?.asOf || '—'} · 实时行情不改写因子/回测输入`
                  : '单标的最新因子值 · 近 250 日标准化分位'}
              </p>

              {snapshotLoading && (
                <div className="rs-factor-grid" aria-hidden="true">
                  {Array.from({ length: 8 }).map((_, i) => (
                    <div className="factor-mini-card skeleton" key={i}>
                      <span className="sk" style={{ width: '44%', height: 10 }} />
                      <span className="sk" style={{ width: '64%', height: 18, marginTop: 8 }} />
                    </div>
                  ))}
                </div>
              )}

              {snapshotError && !snapshotLoading && (
                <div className="rs-factor-error">
                  <span>因子快照暂不可用：{snapshotError}</span>
                  <button className="btn btn-secondary btn-small" onClick={onRetrySnapshot}>重试</button>
                </div>
              )}

              {snapshot && !snapshotLoading && (
                <div className="rs-factor-grid">
                  {snapshot.items.map((item) => {
                    const tone = zTone(item.zscore);
                    return (
                      <button
                        className="factor-mini-card"
                        key={item.id}
                        title={`${item.title}\n${item.expression}\nZ-score ${item.zscore == null ? '—' : item.zscore.toFixed(2)} · 历史分位 ${item.percentile == null ? '—' : item.percentile.toFixed(0) + '%'}`}
                        onClick={() => onOpenFactor(item.id)}
                      >
                        <div className="factor-mini-top">
                          <span className="factor-mini-id">{item.id}</span>
                          <span className={`factor-mini-tone ${tone.cls}`}>{tone.label}</span>
                        </div>
                        <div className="factor-mini-value-row">
                          <span className="factor-mini-value num">{fmtFactorValue(item.value)}</span>
                          <Sparkline values={item.spark.map((p) => p.value)} width={44} height={19} />
                        </div>
                        <div className="factor-mini-foot">
                          <span className="factor-mini-name">{item.title}</span>
                          <span>{item.percentile == null ? '—' : `${item.percentile.toFixed(0)}%`}</span>
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}

              <div className="rs-factor-note">
                因子仅描述历史统计特征，不提供买卖信号或收益承诺。点击任意卡片查看表达式、IC 与截面排名。
              </div>
            </section>
          </>
        )}
      </div>

      <div className="rs-footer">
        <span>{health ? `${fmtCompact(health.dailyBars, 0)} 根日线` : '—'}</span>
        <span className="dot-sep">·</span>
        <span>数据截至 {health?.asOf || '—'}</span>
      </div>
    </aside>
  );
}
