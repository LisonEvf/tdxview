import { Plus, RefreshCw, Search, Star } from 'lucide-react';
import type { LeftPanel, SymbolItem } from '../types';
import { fmtCompact, fmtPct, fmtPrice, marketClass, marketLabel, signClass } from '../lib/format';

interface WatchlistPanelProps {
  panel: LeftPanel;
  items: SymbolItem[];
  loading: boolean;
  error: string | null;
  liveMode: boolean;
  liveState: 'idle' | 'connecting' | 'live' | 'error';
  selectedSymbol: string;
  favoriteSet: Set<string>;
  asOf: string | null;
  onSelectSymbol: (symbol: string) => void;
  onSelectPanel: (panel: LeftPanel) => void;
  onToggleFavorite: (symbol: string) => void;
  onOpenSearch: () => void;
  onRetry: () => void;
}

interface PanelMeta {
  title: string;
  subtitle: string;
  metricLabel: string;
  metricValue: (item: SymbolItem) => number | null | undefined;
  formatMetric: (value: number) => string;
  coloredMetric: boolean;
}

const PANEL_COPY: Record<LeftPanel, PanelMeta> = {
  watchlist: {
    title: '自选列表',
    subtitle: '我的关注',
    metricLabel: '涨跌幅',
    metricValue: (item) => item.changePct,
    formatMetric: (value) => fmtPct(value),
    coloredMetric: true,
  },
  hot: {
    title: '成交额榜',
    subtitle: '最新交易日成交额排行（全部 A 股）',
    metricLabel: '成交额',
    metricValue: (item) => item.amount,
    formatMetric: (value) => fmtCompact(value),
    coloredMetric: false,
  },
  gainers: {
    title: '涨幅榜',
    subtitle: '最新交易日涨幅排行',
    metricLabel: '涨跌幅',
    metricValue: (item) => item.changePct,
    formatMetric: (value) => fmtPct(value),
    coloredMetric: true,
  },
  losers: {
    title: '跌幅榜',
    subtitle: '最新交易日跌幅排行',
    metricLabel: '涨跌幅',
    metricValue: (item) => item.changePct,
    formatMetric: (value) => fmtPct(value),
    coloredMetric: true,
  },
  speed: {
    title: '涨速榜',
    subtitle: '最近 1 分钟涨速：最新价 / 1 分钟前 − 1',
    metricLabel: '涨速',
    metricValue: (item) => item.speedPct,
    formatMetric: (value) => fmtPct(value),
    coloredMetric: true,
  },
  gain5m: {
    title: '5分钟涨幅榜',
    subtitle: '最近 5 分钟累计涨幅：最新价 / 5 分钟前 − 1',
    metricLabel: '5分涨幅',
    metricValue: (item) => item.change5mPct,
    formatMetric: (value) => fmtPct(value),
    coloredMetric: true,
  },
  turnover: {
    title: '换手率榜',
    subtitle: '最新交易日换手率排行',
    metricLabel: '换手率',
    metricValue: (item) => item.turnoverPct,
    formatMetric: (value) => `${value.toFixed(2)}%`,
    coloredMetric: false,
  },
  amplitude: {
    title: '振幅榜',
    subtitle: '最新交易日振幅排行（(最高 − 最低) / 昨收）',
    metricLabel: '振幅',
    metricValue: (item) => item.amplitudePct,
    formatMetric: (value) => `${value.toFixed(2)}%`,
    coloredMetric: false,
  },
};

const PANEL_TABS: { key: LeftPanel; label: string }[] = [
  { key: 'watchlist', label: '自选' },
  { key: 'gainers', label: '涨幅' },
  { key: 'losers', label: '跌幅' },
  { key: 'speed', label: '涨速' },
  { key: 'gain5m', label: '5分涨幅' },
  { key: 'hot', label: '成交额' },
  { key: 'turnover', label: '换手' },
  { key: 'amplitude', label: '振幅' },
];

function SkeletonRows() {
  return (
    <div className="wl-skeleton" aria-hidden="true">
      {Array.from({ length: 10 }).map((_, i) => (
        <div className="wl-skeleton-row" key={i}>
          <span className="sk sk-avatar" />
          <span className="sk sk-name" style={{ width: `${38 + ((i * 13) % 28)}%` }} />
          <span className="sk sk-price" />
          <span className="sk sk-pct" />
        </div>
      ))}
    </div>
  );
}

export function WatchlistPanel({
  panel,
  items,
  loading,
  error,
  liveMode,
  liveState,
  selectedSymbol,
  favoriteSet,
  asOf,
  onSelectSymbol,
  onSelectPanel,
  onToggleFavorite,
  onOpenSearch,
  onRetry,
}: WatchlistPanelProps) {
  const copy = PANEL_COPY[panel];
  const isMomentumPanel = panel === 'speed' || panel === 'gain5m';
  const momentumAsOf = isMomentumPanel
    ? items.find((item) => item.lastMinuteAt)?.lastMinuteAt ?? null
    : null;
  const liveAsOf = panel === 'watchlist' ? items.find((item) => item.live)?.fetchedAt ?? null : null;
  const isLiveWatchlist = panel === 'watchlist' && liveMode;
  return (
    <aside className="watchlist-panel">
      <div className="wl-header">
        <div>
          <div className="wl-title-row">
            <h2>{copy.title}</h2>
            {items.length > 0 && <span className="wl-count">{items.length}</span>}
          </div>
          <p className="wl-subtitle">{copy.subtitle}</p>
        </div>
        <div className="wl-header-actions">
          {panel === 'watchlist' && (
            <button className="iconbtn" title="添加自选（搜索代码或名称）" aria-label="添加自选" onClick={onOpenSearch}>
              <Plus size={17} />
            </button>
          )}
          <button className="iconbtn" title="刷新列表" aria-label="刷新列表" onClick={onRetry} disabled={loading}>
            <RefreshCw size={14} className={loading ? 'spin' : ''} />
          </button>
        </div>
      </div>

      <div className="wl-mini-tabs" role="tablist" aria-label="列表类型">
        {PANEL_TABS.map(({ key, label }) => (
          <button
            key={key}
            role="tab"
            data-panel={key}
            aria-selected={panel === key}
            className={`wl-mini-tab ${panel === key ? 'active' : ''}`}
            onClick={() => onSelectPanel(key)}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="wl-columns">
        <span>标的</span>
        <span className="num">最新价</span>
        <span className="num">{copy.metricLabel}</span>
      </div>

      <div className="wl-scroll">
        {loading && items.length === 0 && <SkeletonRows />}
        {error && items.length === 0 && (
          <div className="panel-error">
            <p>列表加载失败</p>
            <span>{error}</span>
            <button className="btn btn-secondary btn-small" onClick={onRetry}>
              重试
            </button>
          </div>
        )}
        {!loading && !error && items.length === 0 && (
          <div className="wl-empty">
            <div className="wl-empty-icon">
              <Search size={22} />
            </div>
            <strong>{panel === 'watchlist' ? '自选列表还是空的' : '暂无符合条件的标的'}</strong>
            <p>{panel === 'watchlist' ? '搜索 A 股名称或代码，把关注的标的加入这里。' : '试试切换市场或刷新本地仓库。'}</p>
            {panel === 'watchlist' && (
              <button className="btn btn-primary btn-small" onClick={onOpenSearch}>
                <Plus size={14} /> 搜索并添加
              </button>
            )}
          </div>
        )}

        {items.map((item, index) => {
          const isSelected = item.symbol === selectedSymbol;
          const isFav = favoriteSet.has(item.symbol);
          const direction = signClass(item.changePct);
          const metricValue = copy.metricValue(item);
          const metricText =
            metricValue == null || !Number.isFinite(metricValue) ? '—' : copy.formatMetric(metricValue);
          const metricDirection = copy.coloredMetric ? signClass(metricValue) : 'neutral';
          const titleParts = [
            `${item.name} ${item.code}`,
            `最新 ${fmtPrice(item.price)}`,
            `涨跌幅 ${fmtPct(item.changePct)}`,
            `成交额 ${fmtCompact(item.amount)}`,
          ];
          if (item.speedPct != null) titleParts.push(`1分钟涨速 ${fmtPct(item.speedPct)}`);
          if (item.change5mPct != null) titleParts.push(`5分钟涨幅 ${fmtPct(item.change5mPct)}`);
          return (
            <button
              key={item.symbol}
              className={`wl-row ${isSelected ? 'selected' : ''}`}
              data-live={item.live ? 'true' : 'false'}
              onClick={() => onSelectSymbol(item.symbol)}
              title={titleParts.join(' · ')}
            >
              <span className="wl-rank">{String(index + 1).padStart(2, '0')}</span>
              <span className={`wl-avatar ${marketClass(item.market)}`}>{marketLabel(item.market)}</span>
              <span className="wl-ident">
                <span className="wl-name">{item.name}</span>
                <span className="wl-code">
                  {item.code}
                  <span className="wl-market-dot">·</span>
                  {item.market}
                </span>
              </span>
              <span className={`wl-price num ${direction}`}>{fmtPrice(item.price)}</span>
              <span
                className={`wl-change num ${metricDirection}`}
                data-metric-value={metricValue == null ? '' : String(metricValue)}
              >
                {metricText}
              </span>
              <span
                className={`wl-star ${isFav ? 'active' : ''}`}
                role="button"
                tabIndex={-1}
                title={isFav ? '移出自选' : '加入自选'}
                onClick={(event) => {
                  event.stopPropagation();
                  onToggleFavorite(item.symbol);
                }}
              >
                <Star size={12} fill={isFav ? 'currentColor' : 'none'} />
              </span>
            </button>
          );
        })}
      </div>

      <div className="wl-footer">
        {isLiveWatchlist ? (
          <>
            <span className={`wl-footer-dot ${liveState === 'live' ? 'live' : ''}`} />
            <span>{liveState === 'live' ? '实时行情' : liveState === 'error' ? '实时不可用' : '实时连接中'}</span>
            <span className="dot-sep">·</span>
            <span>
              {liveState === 'live' && liveAsOf
                ? `更新 ${liveAsOf.slice(11, 19)}`
                : liveState === 'error'
                  ? '显示本地快照'
                  : '正在连接…'}
            </span>
          </>
        ) : (
          <>
            <span className="wl-footer-dot" />
            <span>本地快照</span>
            <span className="dot-sep">·</span>
            <span>{momentumAsOf || `${asOf || '—'} 收盘`}</span>
          </>
        )}
      </div>
    </aside>
  );
}
