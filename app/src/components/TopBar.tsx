import {
  Activity,
  Bell,
  Bot,
  Camera,
  Database,
  FlaskConical,
  Microscope,
  Minus,
  Search,
  Settings,
  Square,
  X,
} from 'lucide-react';
import type { Health, SymbolItem } from '../types';

export type NavKey = 'chart' | 'factor' | 'rotation' | 'research' | 'agent' | 'strategy' | 'data';

interface TopBarProps {
  health: Health | null;
  quote: SymbolItem | null;
  activeNav: NavKey;
  liveMode: boolean;
  liveState: 'idle' | 'connecting' | 'live' | 'error';
  liveUpdatedAt: string | null;
  liveError: string | null;
  onToggleLive: () => void;
  maximized: boolean;
  onNavigate: (key: NavKey) => void;
  onOpenSearch: () => void;
  onScreenshot: () => void;
  alertCount: number;
  onOpenAlerts: () => void;
  onOpenSettings: () => void;
  onMinimize: () => void;
  onToggleMaximize: () => void;
  onClose: () => void;
}

const NAVS: { key: NavKey; label: string; icon: React.ReactNode }[] = [
  { key: 'chart', label: '图表', icon: null },
  { key: 'factor', label: '因子库', icon: <FlaskConical size={13} strokeWidth={1.8} /> },
  { key: 'rotation', label: '因子轮动', icon: <Activity size={13} strokeWidth={1.8} /> },
  { key: 'research', label: '自动研究', icon: <Microscope size={13} strokeWidth={1.8} /> },
  { key: 'agent', label: 'AI 研究', icon: <Bot size={13} strokeWidth={1.8} /> },
  { key: 'strategy', label: '策略测试', icon: null },
  { key: 'data', label: '数据', icon: <Database size={13} strokeWidth={1.8} /> },
];

export function TopBar({
  health,
  quote,
  activeNav,
  liveMode,
  liveState,
  liveUpdatedAt,
  liveError,
  onToggleLive,
  maximized,
  onNavigate,
  onOpenSearch,
  onScreenshot,
  alertCount,
  onOpenAlerts,
  onOpenSettings,
  onMinimize,
  onToggleMaximize,
  onClose,
}: TopBarProps) {
  const liveClock = liveUpdatedAt ? liveUpdatedAt.slice(11, 19) : null;
  const liveText = !liveMode
    ? '本地快照'
    : liveState === 'error'
      ? '实时不可用'
      : liveState === 'live'
        ? '实时行情'
        : '实时连接中';
  const liveDate = liveMode && liveState === 'live' && liveClock ? liveClock : health ? health.asOf : '读取中…';
  const liveTitle = !liveMode
    ? '当前显示本地历史快照。点击通过 TDX 上游 TCP 开启可选的实时行情'
    : liveState === 'error'
      ? `实时上游不可用：${liveError || '未知错误'}；正在显示本地快照。点击关闭实时模式`
      : liveState === 'live'
        ? `实时行情来自 TDX 上游 TCP，更新于 ${liveUpdatedAt || '—'}。因子与回测仍使用本地快照。点击切回本地快照`
        : '正在连接 TDX 上游 TCP… 点击可切回本地快照';

  return (
    <header className="topbar">
      <button className="brand" onClick={() => onNavigate('chart')} title="返回行情图表" aria-label="TDXView 首页">
        <span className="brand-mark" aria-hidden="true">
          <svg viewBox="0 0 28 28" width="26" height="26">
            <defs>
              <linearGradient id="brand-grad" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stopColor="#4c8dff" />
                <stop offset="1" stopColor="#1c52e8" />
              </linearGradient>
            </defs>
            <rect x="1" y="1" width="26" height="26" rx="7" fill="url(#brand-grad)" />
            <path d="M7 19.5V15M11 19.5V10M15 19.5V13M19 19.5V7.5" stroke="#fff" strokeWidth="2.4" strokeLinecap="round" />
            <path d="M5.5 17.5L10 14L14 16L21.5 8.5" stroke="#fff" strokeOpacity=".75" strokeWidth="1.5" fill="none" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </span>
        <span className="brand-name">TDXView</span>
        <span className="brand-tag">LOCAL</span>
      </button>

      <button className="topbar-search" onClick={onOpenSearch} title="搜索 A 股代码或名称（Ctrl+K）">
        <Search size={15} />
        <span className="topbar-search-symbol">{quote?.name || '搜索标的'}</span>
        <span className="topbar-search-code">{quote?.code || ''}</span>
        <span className="topbar-search-hint">
          <kbd>Ctrl</kbd>
          <kbd>K</kbd>
        </span>
      </button>

      <nav className="topnav" aria-label="主导航">
        {NAVS.map((item) => (
          <button
            key={item.key}
            className={`topnav-item ${activeNav === item.key ? 'active' : ''}`}
            onClick={() => onNavigate(item.key)}
          >
            {item.icon}
            {item.label}
          </button>
        ))}
      </nav>

      <div className="topbar-spacer" />

      <button
        type="button"
        className={`datastate-pill ${liveMode ? 'live' : ''} live-${liveState}`}
        aria-pressed={liveMode}
        aria-label={`实时行情开关：${liveText}`}
        data-live-state={liveState}
        title={liveTitle}
        onClick={onToggleLive}
      >
        <span className="datastate-dot" />
        <span className="datastate-text">{liveText}</span>
        <span className="datastate-sep" />
        <span className="datastate-date">{liveDate}</span>
      </button>

      <button className="iconbtn topbar-icon btn-screenshot" title="保存当前窗口快照（PNG）" aria-label="保存快照" onClick={onScreenshot}>
        <Camera size={17} />
      </button>
      <button
        className="iconbtn topbar-icon alert-bell-btn"
        title={alertCount > 0 ? `价格与指标预警（${alertCount} 条启用中）` : '价格与指标预警'}
        aria-label="预警"
        onClick={onOpenAlerts}
      >
        <Bell size={17} />
        {alertCount > 0 && <span className="alert-bell-badge">{alertCount > 99 ? '99+' : alertCount}</span>}
      </button>
      <button className="iconbtn topbar-icon" title="设置与关于" aria-label="设置" onClick={onOpenSettings}>
        <Settings size={17} />
      </button>

      <div className="window-controls">
        <button className="window-btn" title="最小化" aria-label="最小化" onClick={onMinimize}>
          <Minus size={15} />
        </button>
        <button className="window-btn" title={maximized ? '还原' : '最大化'} aria-label="最大化或还原" onClick={onToggleMaximize}>
          {maximized ? (
            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
              <rect x="1.5" y="3.5" width="7" height="7" fill="none" stroke="currentColor" strokeWidth="1.2" rx="1" />
              <path d="M3.5 3.5V1.5h7v7h-2" fill="none" stroke="currentColor" strokeWidth="1.2" />
            </svg>
          ) : (
            <Square size={12} />
          )}
        </button>
        <button className="window-btn window-btn-close" title="关闭" aria-label="关闭" onClick={onClose}>
          <X size={16} />
        </button>
      </div>
    </header>
  );
}
