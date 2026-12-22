import type { BottomTab, LeftPanel } from '../types';

/**
 * Single source of truth for TDXView's three navigation surfaces.
 *
 *  - PRIMARY_NAV       TopBar global workspaces (always visible, one entry each)
 *  - LEFT_PANEL_TABS   the watchlist panel's list-type tabs
 *  - DOCK_TABS         the chart workspace's bottom research-dock tabs
 *
 * Deep links that carry context (a specific factor id, the current backtest
 * factor) live next to the content they describe and are intentionally not
 * part of these registries.  Do not add a second global shortcut for a
 * destination that already exists in PRIMARY_NAV.
 */

export type PrimaryNavKey = 'chart' | 'factor' | 'rotation' | 'research' | 'agent';

export const PRIMARY_NAV: readonly { key: PrimaryNavKey; label: string }[] = [
  { key: 'chart', label: '图表' },
  { key: 'factor', label: '因子库' },
  { key: 'rotation', label: '因子轮动' },
  { key: 'research', label: '自动研究' },
  { key: 'agent', label: 'AI 研究' },
];

export const LEFT_PANEL_TABS: readonly { key: LeftPanel; label: string }[] = [
  { key: 'watchlist', label: '自选' },
  { key: 'gainers', label: '涨幅' },
  { key: 'losers', label: '跌幅' },
  { key: 'speed', label: '涨速' },
  { key: 'gain5m', label: '5分涨幅' },
  { key: 'hot', label: '成交额' },
  { key: 'turnover', label: '换手' },
  { key: 'amplitude', label: '振幅' },
];

export const DOCK_TABS: readonly { key: BottomTab; label: string }[] = [
  { key: 'overview', label: '因子速览' },
  { key: 'strategy', label: '策略测试' },
  { key: 'data', label: '数据仓库' },
];
