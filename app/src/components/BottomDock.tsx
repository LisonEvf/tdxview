import { ArrowUpRight, ChevronDown, ChevronUp, Database, FlaskConical, Play } from 'lucide-react';
import type { BottomTab, FactorCatalog, Health } from '../types';
import { StrategyTester } from './StrategyTester';

interface BottomDockProps {
  open: boolean;
  tab: BottomTab;
  health: Health | null;
  catalog: FactorCatalog | null;
  catalogLoading: boolean;
  onTabChange: (tab: BottomTab) => void;
  onToggleOpen: () => void;
  onOpenFactor: (factorId?: string) => void;
  onNotify: (message: string, kind?: 'info' | 'error' | 'success') => void;
}

const TABS: { key: BottomTab; label: string; icon: React.ReactNode }[] = [
  { key: 'overview', label: '因子速览', icon: <FlaskConical size={13} /> },
  { key: 'strategy', label: '策略测试', icon: <Play size={12} /> },
  { key: 'data', label: '数据仓库', icon: <Database size={13} /> },
];

function formatInt(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return new Intl.NumberFormat('zh-CN').format(value);
}

function OverviewTab({
  catalog,
  catalogLoading,
  onOpenFactor,
}: Pick<BottomDockProps, 'catalog' | 'catalogLoading' | 'onOpenFactor'>) {
  return (
    <div className="dock-body overview-body">
      <div className="overview-hero">
        <div className="overview-hero-eyebrow">内置因子引擎</div>
        <div className="overview-big-number">
          <strong>{catalog?.count ?? 158}</strong>
          <span>Alpha158<br />原始特征</span>
        </div>
        <p>
          Microsoft Qlib {catalog?.qlibVersion ?? '0.9.7'} 的日频因子定义，直接运行在本地
          Parquet 行情上；不依赖 Qlib 运行时，不访问网络。
        </p>
        <button className="btn btn-primary btn-small overview-open-btn" onClick={() => onOpenFactor('ROC20')}>
          打开因子实验室 <ArrowUpRight size={13} />
        </button>
      </div>

      <div className="overview-groups">
        {(catalog?.groups ?? []).map((group) => (
          <button
            key={group.id}
            className="overview-group"
            title={`${group.label}：${group.description}`}
            onClick={() => onOpenFactor(group.factors[0]?.id)}
          >
            <div className="overview-group-head">
              <span className="overview-group-label">{group.label}</span>
              <span className="overview-group-count">{group.count}</span>
            </div>
            <div className="overview-group-ids">{group.factors.slice(0, 4).map((f) => f.id).join(' · ')}</div>
            <div className="overview-group-desc">{group.description}</div>
          </button>
        ))}
        {catalogLoading &&
          Array.from({ length: 6 }).map((_, i) => (
            <div className="overview-group skeleton" key={i}>
              <span className="sk" style={{ width: '44%', height: 14 }} />
              <span className="sk" style={{ width: '86%', height: 10, marginTop: 10 }} />
              <span className="sk" style={{ width: '66%', height: 10, marginTop: 7 }} />
            </div>
          ))}
      </div>
    </div>
  );
}

function DataTab({
  health,
  onNotify,
}: Pick<BottomDockProps, 'health' | 'onNotify'>) {
  const items = [
    { label: '日线记录', value: formatInt(health?.dailyBars), sub: `${health?.firstDate ?? '—'} → ${health?.lastDate ?? '—'}` },
    { label: '分钟记录', value: formatInt(health?.minuteRows), sub: `${health?.minuteFirstDate ?? '—'} → ${health?.minuteLastDate ?? '—'}` },
    { label: '标的数量', value: formatInt(health?.universeCount), sub: `${formatInt(health?.dailySymbols)} 只含日线` },
    { label: '交易日', value: formatInt(health?.tradingDays), sub: `${health?.minuteDays ?? 0} 天含分钟线` },
    { label: 'Parquet 表', value: formatInt(health?.tableCount), sub: 'md / ref / ops 分层' },
    { label: '内置因子', value: formatInt(health?.factorCount), sub: `Qlib ${health?.qlibVersion ?? '0.9.7'} · MIT` },
  ];

  const openFolder = async () => {
    try {
      const result = await window.tdxview.openDataFolder();
      if (!result.ok) onNotify(result.error || '无法打开数据目录', 'error');
    } catch (err) {
      onNotify(err instanceof Error ? err.message : String(err), 'error');
    }
  };

  return (
    <div className="dock-body data-body">
      <div className="data-stats-grid">
        {items.map((item) => (
          <div className="data-stat-card" key={item.label}>
            <span className="data-stat-label">{item.label}</span>
            <strong className="data-stat-value num">{item.value}</strong>
            <span className="data-stat-sub">{item.sub}</span>
          </div>
        ))}
      </div>

      <div className="data-info">
        <div className="data-info-title">零端口 · 本地只读链路</div>
        <div className="pipeline-row" aria-label="数据读取链路">
          <span>Parquet</span><i>→</i><span>DuckDB</span><i>→</i><span>stdio JSONL</span><i>→</i><span>Electron IPC</span>
        </div>
        <p>
          运行时不启动 HTTP 服务、TDX Socket 监听或后台回源。渲染进程被沙箱隔离，只能调用预加载脚本暴露的只读查询方法。
        </p>
        <div className="data-path-row">
          <code title={health?.warehouseRoot}>{health?.warehouseRoot || '正在定位行情仓库…'}</code>
          <button className="btn btn-secondary btn-small" onClick={() => void openFolder()}>
            打开数据目录 <ArrowUpRight size={12} />
          </button>
        </div>
        <div className="data-info-foot">
          <span>当前价格：{health?.adjustType === 'none' ? '未复权' : health?.adjustType ?? '—'}</span>
          <span className="dot-sep">·</span>
          <span>缓存目录隔离于用户数据目录</span>
          <span className="dot-sep">·</span>
          <span>无实时推送</span>
        </div>
      </div>
    </div>
  );
}

export function BottomDock({
  open,
  tab,
  health,
  catalog,
  catalogLoading,
  onTabChange,
  onToggleOpen,
  onOpenFactor,
  onNotify,
}: BottomDockProps) {
  const caption =
    tab === 'overview'
      ? 'Microsoft Qlib Alpha158 · 158 因子 · 内置计算'
      : tab === 'strategy'
        ? '截面因子轮动 · 本地历史回测'
        : '只读 Parquet 仓库 · 不监听端口';

  return (
    <section className={`bottom-dock ${open ? 'open' : 'closed'}`} aria-label="研究面板">
      <div className="bottom-dock-header">
        <div className="dock-tabs" role="tablist" aria-label="研究面板标签">
          {TABS.map((item) => (
            <button
              key={item.key}
              role="tab"
              aria-selected={tab === item.key}
              className={`dock-tab ${tab === item.key ? 'active' : ''}`}
              onClick={() => {
                onTabChange(item.key);
                if (!open) onToggleOpen();
              }}
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </div>
        <span className="dock-caption">{caption}</span>
        <div className="dock-spacer" />
        <button className="iconbtn dock-collapse" title={open ? '收起研究面板' : '展开研究面板'} aria-label={open ? '收起研究面板' : '展开研究面板'} onClick={onToggleOpen}>
          {open ? <ChevronDown size={16} /> : <ChevronUp size={16} />}
        </button>
      </div>

      {open && tab === 'overview' && (
        <OverviewTab catalog={catalog} catalogLoading={catalogLoading} onOpenFactor={onOpenFactor} />
      )}
      {open && tab === 'strategy' && <StrategyTester catalog={catalog} onOpenFactor={onOpenFactor} />}
      {open && tab === 'data' && <DataTab health={health} onNotify={onNotify} />}
    </section>
  );
}
