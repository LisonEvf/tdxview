import type { Bar, Interval } from '../types';
import { rsi, sma } from './indicators';
import { INTERVAL_LABELS } from './format';

export type AlertKind =
  | 'price_above'
  | 'price_below'
  | 'pct_above'
  | 'pct_below'
  | 'rsi_above'
  | 'rsi_below'
  | 'close_above_ma'
  | 'close_below_ma';

export interface AlertRule {
  id: string;
  symbol: string;
  name: string;
  kind: AlertKind;
  threshold: number;
  /** Only used by indicator-based conditions. */
  interval: Interval;
  /** RSI / MA lookback window for indicator-based conditions. */
  period: number;
  enabled: boolean;
  createdAt: string;
  lastTriggeredAt: string | null;
  triggerCount: number;
  /** Result of the previous check; used for edge-triggered notifications. */
  lastState: boolean | null;
}

export interface AlertDraft {
  kind: AlertKind;
  threshold: number;
  interval: Interval;
  period: number;
}

export interface AlertContext {
  price: number | null;
  changePct: number | null;
  bars?: Bar[] | null;
}

export interface AlertKindMeta {
  label: string;
  unit: string;
  needsThreshold: boolean;
  needsBars: boolean;
  defaultThreshold: (price: number | null) => number;
}

export const ALERT_KIND_META: Record<AlertKind, AlertKindMeta> = {
  price_above: {
    label: '价格高于', unit: '元', needsThreshold: true, needsBars: false,
    defaultThreshold: (price) => (price != null && price > 0 ? Math.round(price * 1.02 * 100) / 100 : 10),
  },
  price_below: {
    label: '价格低于', unit: '元', needsThreshold: true, needsBars: false,
    defaultThreshold: (price) => (price != null && price > 0 ? Math.round(price * 0.98 * 100) / 100 : 9),
  },
  pct_above: {
    label: '涨跌幅高于（%）', unit: '%', needsThreshold: true, needsBars: false,
    defaultThreshold: () => 5,
  },
  pct_below: {
    label: '涨跌幅低于（%）', unit: '%', needsThreshold: true, needsBars: false,
    defaultThreshold: () => -5,
  },
  rsi_above: {
    label: 'RSI 高于', unit: '', needsThreshold: true, needsBars: true,
    defaultThreshold: () => 70,
  },
  rsi_below: {
    label: 'RSI 低于', unit: '', needsThreshold: true, needsBars: true,
    defaultThreshold: () => 30,
  },
  close_above_ma: {
    label: '收盘价站上 MA', unit: '', needsThreshold: false, needsBars: true,
    defaultThreshold: () => 20,
  },
  close_below_ma: {
    label: '收盘价跌破 MA', unit: '', needsThreshold: false, needsBars: true,
    defaultThreshold: () => 20,
  },
};

export const ALERT_KINDS = Object.keys(ALERT_KIND_META) as AlertKind[];
export const ALERT_STORAGE_KEY = 'tdxview.alerts.v1';
export const ALERT_MAX_RULES = 50;

const INTERVALS: Interval[] = ['intraday', '1m', '5m', '15m', '30m', '1h', '1D', '1W', '1M'];
const SYMBOL_RE = /^CN\.(SH|SZ|BJ)\.\d{6}$/;

export function alertNeedsBars(kind: AlertKind): boolean {
  return ALERT_KIND_META[kind].needsBars;
}

function lastFinite(values: Array<number | null>): number | null {
  for (let i = values.length - 1; i >= 0; i -= 1) {
    const value = values[i];
    if (value != null && Number.isFinite(value)) return value;
  }
  return null;
}

function finiteOrNull(value: number | null | undefined): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/**
 * Pure condition evaluator. Returns null when the required data is missing so
 * the caller can leave the previous state untouched instead of false-triggering.
 */
export function evaluateAlert(rule: AlertRule, ctx: AlertContext): boolean | null {
  const price = finiteOrNull(ctx.price);
  const changePct = finiteOrNull(ctx.changePct);
  switch (rule.kind) {
    case 'price_above':
      return price == null ? null : price > rule.threshold;
    case 'price_below':
      return price == null ? null : price < rule.threshold;
    case 'pct_above':
      return changePct == null ? null : changePct > rule.threshold;
    case 'pct_below':
      return changePct == null ? null : changePct < rule.threshold;
    case 'rsi_above':
    case 'rsi_below': {
      const bars = ctx.bars;
      if (!bars || bars.length <= rule.period) return null;
      const value = lastFinite(rsi(bars.map((b) => b.close), rule.period));
      if (value == null) return null;
      return rule.kind === 'rsi_above' ? value > rule.threshold : value < rule.threshold;
    }
    case 'close_above_ma':
    case 'close_below_ma': {
      const bars = ctx.bars;
      if (!bars || bars.length < rule.period + 1) return null;
      const closes = bars.map((b) => b.close);
      const average = lastFinite(sma(closes, rule.period));
      const lastClose = lastFinite(closes);
      if (average == null || lastClose == null) return null;
      return rule.kind === 'close_above_ma' ? lastClose > average : lastClose < average;
    }
    default:
      return null;
  }
}

export function describeAlert(rule: AlertRule): string {
  const meta = ALERT_KIND_META[rule.kind];
  if (!meta.needsThreshold) {
    const period = Number.isFinite(rule.period) ? rule.period : 20;
    return `${meta.label === '收盘价站上 MA' ? '收盘价 >' : '收盘价 <'} MA(${period}) · ${INTERVAL_LABELS[rule.interval] || rule.interval}`;
  }
  const threshold = Number.isFinite(rule.threshold) ? rule.threshold : 0;
  if (rule.kind.startsWith('rsi_')) {
    return `RSI(${rule.period}) ${rule.kind === 'rsi_above' ? '>' : '<'} ${threshold} · ${INTERVAL_LABELS[rule.interval] || rule.interval}`;
  }
  return `${meta.label} ${threshold}${meta.unit}`;
}

export function makeAlertRule(input: {
  symbol: string;
  name: string;
  kind: AlertKind;
  threshold: number;
  interval: Interval;
  period: number;
}): AlertRule {
  const id =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `alert-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
  return {
    id,
    symbol: input.symbol,
    name: input.name || input.symbol,
    kind: input.kind,
    threshold: input.threshold,
    interval: input.interval,
    period: Math.round(input.period),
    enabled: true,
    createdAt: new Date().toISOString(),
    lastTriggeredAt: null,
    triggerCount: 0,
    lastState: null,
  };
}

/** Tolerant parser for localStorage: invalid rules are dropped, never trusted. */
export function sanitizeAlertRules(raw: unknown): AlertRule[] {
  if (!Array.isArray(raw)) return [];
  const result: AlertRule[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const value = item as Record<string, unknown>;
    if (typeof value.symbol !== 'string' || !SYMBOL_RE.test(value.symbol)) continue;
    if (!ALERT_KINDS.includes(value.kind as AlertKind)) continue;
    const kind = value.kind as AlertKind;
    const threshold = Number(value.threshold);
    if (!Number.isFinite(threshold)) continue;
    const periodRaw = Number(value.period);
    const period = Number.isFinite(periodRaw) ? Math.max(2, Math.min(250, Math.round(periodRaw))) : 14;
    const interval = INTERVALS.includes(value.interval as Interval) ? (value.interval as Interval) : '1D';
    const lastState = typeof value.lastState === 'boolean' ? value.lastState : null;
    result.push({
      id: typeof value.id === 'string' && value.id ? value.id : `alert-restored-${result.length}`,
      symbol: value.symbol,
      name: typeof value.name === 'string' && value.name.trim() ? value.name.trim().slice(0, 40) : value.symbol,
      kind,
      threshold,
      interval,
      period,
      enabled: value.enabled !== false,
      createdAt: typeof value.createdAt === 'string' ? value.createdAt : new Date().toISOString(),
      lastTriggeredAt: typeof value.lastTriggeredAt === 'string' ? value.lastTriggeredAt : null,
      triggerCount: Number.isFinite(Number(value.triggerCount)) ? Math.max(0, Math.floor(Number(value.triggerCount))) : 0,
      lastState,
    });
    if (result.length >= ALERT_MAX_RULES) break;
  }
  return result;
}

export function formatTriggerTime(value: string | null): string {
  if (!value) return '尚未触发';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}
