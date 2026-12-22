import {
  Activity,
  BarChart3,
  Database,
  FlaskConical,
  HelpCircle,
  Percent,
  Star,
  Timer,
  TrendingDown,
  TrendingUp,
  Zap,
} from 'lucide-react';
import type { LeftPanel } from '../types';

interface IconRailProps {
  leftPanel: LeftPanel;
  onSelectPanel: (panel: LeftPanel) => void;
  onOpenFactor: () => void;
  onOpenData: () => void;
  onOpenSettings: () => void;
  watchlistCount: number;
}

const TOP_ITEMS: { key: LeftPanel; label: string; icon: React.ReactNode }[] = [
  { key: 'watchlist', label: '自选列表', icon: <Star size={18} /> },
  { key: 'gainers', label: '涨幅榜', icon: <TrendingUp size={18} /> },
  { key: 'losers', label: '跌幅榜', icon: <TrendingDown size={18} /> },
  { key: 'speed', label: '涨速榜（最近 1 分钟）', icon: <Zap size={18} /> },
  { key: 'gain5m', label: '5分钟涨幅榜', icon: <Timer size={18} /> },
  { key: 'hot', label: '成交额榜', icon: <BarChart3 size={18} /> },
  { key: 'turnover', label: '换手率榜', icon: <Percent size={18} /> },
  { key: 'amplitude', label: '振幅榜', icon: <Activity size={18} /> },
];

export function IconRail({
  leftPanel,
  onSelectPanel,
  onOpenFactor,
  onOpenData,
  onOpenSettings,
  watchlistCount,
}: IconRailProps) {
  return (
    <aside className="rail" aria-label="工具导航">
      <div className="rail-group">
        {TOP_ITEMS.map((item) => (
          <button
            key={item.key}
            className={`rail-btn ${leftPanel === item.key ? 'active' : ''}`}
            title={item.label}
            aria-label={item.label}
            onClick={() => onSelectPanel(item.key)}
          >
            {item.icon}
            {item.key === 'watchlist' && watchlistCount > 0 && <span className="rail-badge">{Math.min(watchlistCount, 99)}</span>}
          </button>
        ))}
      </div>
      <div className="rail-sep" />
      <div className="rail-group">
        <button className="rail-btn rail-factor" title="Qlib Alpha158 因子实验室" aria-label="因子实验室" onClick={onOpenFactor}>
          <FlaskConical size={18} />
        </button>
        <button className="rail-btn" title="数据仓库状态" aria-label="数据仓库状态" onClick={onOpenData}>
          <Database size={18} />
        </button>
      </div>
      <div className="rail-spacer" />
      <div className="rail-group rail-bottom">
        <button className="rail-btn" title="关于与帮助" aria-label="关于与帮助" onClick={onOpenSettings}>
          <HelpCircle size={18} />
        </button>
      </div>
    </aside>
  );
}
