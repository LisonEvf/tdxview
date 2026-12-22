export type IndicatorKey =
  | 'ma5'
  | 'ma10'
  | 'ma20'
  | 'ma60'
  | 'ema20'
  | 'boll20'
  | 'vwap'
  | 'volume'
  | 'macd'
  | 'rsi'
  | 'kdj'
  | 'atr';

export interface IndicatorConfig {
  enabled: boolean;
  params: Record<string, number>;
}

export type IndicatorState = Record<IndicatorKey, IndicatorConfig>;

export interface IndicatorParamDef {
  key: string;
  label: string;
  min: number;
  max: number;
  step: number;
  default: number;
}

export interface IndicatorDefinition {
  key: IndicatorKey;
  label: string;
  short: string;
  group: 'overlay' | 'pane';
  description: string;
  swatch?: string;
  params: IndicatorParamDef[];
  labelFor?: (params: Record<string, number>) => string;
}

function param(
  key: string,
  label: string,
  fallback: number,
  min: number,
  max: number,
  step = 1,
): IndicatorParamDef {
  return { key, label, default: fallback, min, max, step };
}

const periodParam = (fallback: number) => [param('period', '周期', fallback, 2, 250)];

export const INDICATOR_DEFINITIONS: IndicatorDefinition[] = [
  {
    key: 'ma5', label: 'MA 5', short: 'MA5', group: 'overlay', description: '简单移动平均（周期可调）', swatch: '#f5c84c',
    params: periodParam(5), labelFor: (p) => `MA ${p.period}`,
  },
  {
    key: 'ma10', label: 'MA 10', short: 'MA10', group: 'overlay', description: '简单移动平均（周期可调）', swatch: '#de79cf',
    params: periodParam(10), labelFor: (p) => `MA ${p.period}`,
  },
  {
    key: 'ma20', label: 'MA 20', short: 'MA20', group: 'overlay', description: '简单移动平均（周期可调）', swatch: '#5aa7ff',
    params: periodParam(20), labelFor: (p) => `MA ${p.period}`,
  },
  {
    key: 'ma60', label: 'MA 60', short: 'MA60', group: 'overlay', description: '简单移动平均（周期可调）', swatch: '#b18cff',
    params: periodParam(60), labelFor: (p) => `MA ${p.period}`,
  },
  {
    key: 'ema20', label: 'EMA 20', short: 'EMA20', group: 'overlay', description: '指数移动平均（周期可调）', swatch: '#ff9f43',
    params: periodParam(20), labelFor: (p) => `EMA ${p.period}`,
  },
  {
    key: 'boll20', label: 'BOLL (20, 2)', short: 'BOLL', group: 'overlay', description: '布林带：周期与标准差倍数可调', swatch: '#7c8cff',
    params: [param('period', '周期', 20, 2, 250), param('stdDev', '倍数', 2, 0.5, 5, 0.5)],
    labelFor: (p) => `BOLL (${p.period}, ${p.stdDev})`,
  },
  {
    key: 'vwap', label: 'VWAP', short: 'VWAP', group: 'overlay', description: '成交量加权均价（分时按交易日重置）', swatch: '#ffcf5c',
    params: [],
  },
  {
    key: 'volume', label: '成交量', short: 'VOL', group: 'pane', description: '成交量柱状图，红涨绿跌（A 股市值习惯）', swatch: '#e05a5a',
    params: [],
  },
  {
    key: 'macd', label: 'MACD (12, 26, 9)', short: 'MACD', group: 'pane', description: '指数平滑异同移动平均线，柱体为 2 × (DIF − DEA)', swatch: '#50b7ff',
    params: [
      param('fast', '快线', 12, 1, 100),
      param('slow', '慢线', 26, 2, 200),
      param('signal', '信号', 9, 1, 100),
    ],
    labelFor: (p) => `MACD (${p.fast}, ${p.slow}, ${p.signal})`,
  },
  {
    key: 'rsi', label: 'RSI (14)', short: 'RSI', group: 'pane', description: '相对强弱指标（Wilder 平滑，周期可调）', swatch: '#c284ff',
    params: periodParam(14), labelFor: (p) => `RSI (${p.period})`,
  },
  {
    key: 'kdj', label: 'KDJ (9, 3, 3)', short: 'KDJ', group: 'pane', description: '随机指标：周期与 K/D 平滑参数可调', swatch: '#f5c84c',
    params: [param('period', '周期', 9, 2, 100), param('k', 'K 平滑', 3, 1, 20), param('d', 'D 平滑', 3, 1, 20)],
    labelFor: (p) => `KDJ (${p.period}, ${p.k}, ${p.d})`,
  },
  {
    key: 'atr', label: 'ATR (14)', short: 'ATR', group: 'pane', description: '平均真实波幅（Wilder 平滑，周期可调）', swatch: '#f28e5e',
    params: periodParam(14), labelFor: (p) => `ATR (${p.period})`,
  },
];

export const INDICATOR_MAP = Object.fromEntries(
  INDICATOR_DEFINITIONS.map((d) => [d.key, d]),
) as Record<IndicatorKey, IndicatorDefinition>;

export function countActiveIndicators(state: IndicatorState): number {
  return INDICATOR_DEFINITIONS.reduce((sum, item) => sum + (state[item.key]?.enabled ? 1 : 0), 0);
}

export function cloneIndicatorState(state: IndicatorState): IndicatorState {
  return Object.fromEntries(
    Object.entries(state).map(([key, config]) => [key, { enabled: config.enabled, params: { ...config.params } }]),
  ) as IndicatorState;
}

export function indicatorLabel(def: IndicatorDefinition, config: IndicatorConfig): string {
  return def.labelFor ? def.labelFor(config.params) : def.label;
}

function clampParam(def: IndicatorParamDef, value: unknown): number {
  const numeric = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(numeric)) return def.default;
  const clamped = Math.max(def.min, Math.min(def.max, numeric));
  return Math.round(clamped / def.step) * def.step;
}

export function createDefaultIndicatorState(): IndicatorState {
  const state = {} as IndicatorState;
  for (const def of INDICATOR_DEFINITIONS) {
    state[def.key] = {
      enabled: def.key === 'ma5' || def.key === 'ma10' || def.key === 'ma20' || def.key === 'ma60' || def.key === 'volume',
      params: Object.fromEntries(def.params.map((p) => [p.key, p.default])),
    };
  }
  return state;
}

export const DEFAULT_INDICATORS: IndicatorState = createDefaultIndicatorState();

/**
 * Accept both the legacy `{ ma5: true }` boolean map (v1 localStorage) and the
 * current `{ ma5: { enabled, params } }` shape.  Invalid or out-of-range values
 * fall back to defaults so a corrupt localStorage entry cannot break the chart.
 */
export function sanitizeIndicatorState(raw: unknown): IndicatorState {
  const state = createDefaultIndicatorState();
  if (!raw || typeof raw !== 'object') return state;
  const record = raw as Record<string, unknown>;
  for (const def of INDICATOR_DEFINITIONS) {
    const value = record[def.key];
    if (typeof value === 'boolean') {
      state[def.key].enabled = value;
      continue;
    }
    if (!value || typeof value !== 'object') continue;
    const item = value as Record<string, unknown>;
    if (typeof item.enabled === 'boolean') state[def.key].enabled = item.enabled;
    const rawParams = item.params;
    if (rawParams && typeof rawParams === 'object') {
      const paramRecord = rawParams as Record<string, unknown>;
      for (const p of def.params) {
        if (p.key in paramRecord) state[def.key].params[p.key] = clampParam(p, paramRecord[p.key]);
      }
    }
  }
  return state;
}

export function setIndicatorParam(
  state: IndicatorState,
  key: IndicatorKey,
  paramKey: string,
  value: number,
): IndicatorState {
  const def = INDICATOR_MAP[key];
  const defParam = def.params.find((p) => p.key === paramKey);
  if (!defParam) return state;
  return {
    ...state,
    [key]: {
      ...state[key],
      params: { ...state[key].params, [paramKey]: clampParam(defParam, value) },
    },
  };
}

export interface IndicatorTemplate {
  id: string;
  name: string;
  builtin: boolean;
  state: IndicatorState;
}

function templateState(enabled: IndicatorKey[], params?: Partial<Record<IndicatorKey, Record<string, number>>>): IndicatorState {
  const state = createDefaultIndicatorState();
  for (const def of INDICATOR_DEFINITIONS) state[def.key].enabled = enabled.includes(def.key);
  if (params) {
    for (const [key, values] of Object.entries(params) as Array<[IndicatorKey, Record<string, number>]>) {
      for (const [paramKey, value] of Object.entries(values)) {
        state[key].params[paramKey] = value;
      }
    }
  }
  return state;
}

export function builtinIndicatorTemplates(): IndicatorTemplate[] {
  return [
    { id: 'default', name: '默认（均线 + 成交量）', builtin: true, state: createDefaultIndicatorState() },
    {
      id: 'trend', name: '趋势跟随', builtin: true,
      state: templateState(['ma20', 'ma60', 'ema20', 'volume', 'macd']),
    },
    {
      id: 'oscillator', name: '震荡 / 超买超卖', builtin: true,
      state: templateState(['boll20', 'volume', 'rsi', 'kdj']),
    },
    {
      id: 'volatility', name: '波动率', builtin: true,
      state: templateState(['boll20', 'volume', 'atr'], { boll20: { period: 20, stdDev: 2 }, atr: { period: 14 } }),
    },
  ];
}

export const INDICATOR_TEMPLATE_STORAGE_KEY = 'tdxview.indicatorTemplates.v1';

export function sanitizeCustomTemplates(raw: unknown): IndicatorTemplate[] {
  if (!Array.isArray(raw)) return [];
  const templates: IndicatorTemplate[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const record = item as Record<string, unknown>;
    if (typeof record.name !== 'string' || !record.name.trim()) continue;
    templates.push({
      id: typeof record.id === 'string' && record.id ? record.id : `custom-${templates.length}`,
      name: record.name.trim().slice(0, 28),
      builtin: false,
      state: sanitizeIndicatorState(record.state),
    });
    if (templates.length >= 20) break;
  }
  return templates;
}

export type Series = Array<number | null>;

export function sma(values: number[], period: number): Series {
  const out: Series = new Array(values.length).fill(null);
  let sum = 0;
  for (let i = 0; i < values.length; i += 1) {
    sum += values[i];
    if (i >= period) sum -= values[i - period];
    if (i >= period - 1) out[i] = sum / period;
  }
  return out;
}

export function ema(values: number[], period: number): Series {
  const out: Series = new Array(values.length).fill(null);
  if (values.length === 0) return out;
  const alpha = 2 / (period + 1);
  let prev = values[0];
  out[0] = prev;
  for (let i = 1; i < values.length; i += 1) {
    prev = alpha * values[i] + (1 - alpha) * prev;
    out[i] = prev;
  }
  return out;
}

export function rollingStd(values: number[], period: number): Series {
  const out: Series = new Array(values.length).fill(null);
  let sum = 0;
  let sumSq = 0;
  for (let i = 0; i < values.length; i += 1) {
    sum += values[i];
    sumSq += values[i] * values[i];
    if (i >= period) {
      sum -= values[i - period];
      sumSq -= values[i - period] * values[i - period];
    }
    if (i >= period - 1) {
      const mean = sum / period;
      out[i] = Math.sqrt(Math.max(0, sumSq / period - mean * mean));
    }
  }
  return out;
}

export function bollinger(values: number[], period = 20, mult = 2) {
  const mid = sma(values, period);
  const std = rollingStd(values, period);
  const up: Series = new Array(values.length).fill(null);
  const low: Series = new Array(values.length).fill(null);
  for (let i = 0; i < values.length; i += 1) {
    if (mid[i] != null && std[i] != null) {
      up[i] = mid[i]! + mult * std[i]!;
      low[i] = mid[i]! - mult * std[i]!;
    }
  }
  return { upper: up, middle: mid, lower: low };
}

export function rsi(values: number[], period = 14): Series {
  const out: Series = new Array(values.length).fill(null);
  if (values.length <= period) return out;
  let gain = 0;
  let loss = 0;
  for (let i = 1; i <= period; i += 1) {
    const diff = values[i] - values[i - 1];
    gain += Math.max(diff, 0);
    loss += Math.max(-diff, 0);
  }
  let avgGain = gain / period;
  let avgLoss = loss / period;
  out[period] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
  for (let i = period + 1; i < values.length; i += 1) {
    const diff = values[i] - values[i - 1];
    avgGain = (avgGain * (period - 1) + Math.max(diff, 0)) / period;
    avgLoss = (avgLoss * (period - 1) + Math.max(-diff, 0)) / period;
    out[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
  }
  return out;
}

export function macd(values: number[], fast = 12, slow = 26, signal = 9) {
  const emaFast = ema(values, fast);
  const emaSlow = ema(values, slow);
  const difRaw: number[] = values.map((_, i) =>
    emaFast[i] != null && emaSlow[i] != null ? emaFast[i]! - emaSlow[i]! : 0,
  );
  const deaRaw = ema(difRaw, signal);
  const dif: Series = new Array(values.length).fill(null);
  const dea: Series = new Array(values.length).fill(null);
  const hist: Series = new Array(values.length).fill(null);
  for (let i = 0; i < values.length; i += 1) {
    if (emaFast[i] == null || emaSlow[i] == null) continue;
    dif[i] = difRaw[i];
    dea[i] = deaRaw[i];
    hist[i] = deaRaw[i] != null ? (difRaw[i] - (deaRaw[i] as number)) * 2 : null;
  }
  return { dif, dea, hist };
}

export function kdj(highs: number[], lows: number[], closes: number[], period = 9, kSmooth = 3, dSmooth = 3) {
  const n = closes.length;
  const k: Series = new Array(n).fill(null);
  const d: Series = new Array(n).fill(null);
  const j: Series = new Array(n).fill(null);
  let prevK = 50;
  let prevD = 50;
  for (let i = 0; i < n; i += 1) {
    if (i < period - 1) continue;
    let hi = -Infinity;
    let lo = Infinity;
    for (let p = i - period + 1; p <= i; p += 1) {
      hi = Math.max(hi, highs[p]);
      lo = Math.min(lo, lows[p]);
    }
    const rsv = hi === lo ? 50 : ((closes[i] - lo) / (hi - lo)) * 100;
    prevK = ((kSmooth - 1) / kSmooth) * prevK + (1 / kSmooth) * rsv;
    prevD = ((dSmooth - 1) / dSmooth) * prevD + (1 / dSmooth) * prevK;
    k[i] = prevK;
    d[i] = prevD;
    j[i] = 3 * prevK - 2 * prevD;
  }
  return { k, d, j };
}

export function atr(highs: number[], lows: number[], closes: number[], period = 14): Series {
  const n = closes.length;
  const out: Series = new Array(n).fill(null);
  if (n === 0) return out;
  const tr: number[] = new Array(n).fill(0);
  for (let i = 0; i < n; i += 1) {
    if (i === 0) {
      tr[i] = highs[i] - lows[i];
    } else {
      tr[i] = Math.max(
        highs[i] - lows[i],
        Math.abs(highs[i] - closes[i - 1]),
        Math.abs(lows[i] - closes[i - 1]),
      );
    }
  }
  if (n <= period) return out;
  let prev = 0;
  for (let i = 1; i <= period; i += 1) prev += tr[i];
  prev /= period;
  out[period] = prev;
  for (let i = period + 1; i < n; i += 1) {
    prev = (prev * (period - 1) + tr[i]) / period;
    out[i] = prev;
  }
  return out;
}

export function vwap(
  times: Array<string | number>,
  highs: number[],
  lows: number[],
  closes: number[],
  volumes: number[],
): Series {
  const out: Series = new Array(closes.length).fill(null);
  let cumulativePV = 0;
  let cumulativeV = 0;
  let prevDateKey = '';
  for (let i = 0; i < closes.length; i += 1) {
    const t = times[i];
    let dateKey: string;
    if (typeof t === 'number') {
      dateKey = new Date(t * 1000).toISOString().slice(0, 10);
    } else {
      dateKey = t;
    }
    if (dateKey !== prevDateKey) {
      cumulativePV = 0;
      cumulativeV = 0;
      prevDateKey = dateKey;
    }
    const typical = (highs[i] + lows[i] + closes[i]) / 3;
    cumulativePV += typical * volumes[i];
    cumulativeV += volumes[i];
    out[i] = cumulativeV > 0 ? cumulativePV / cumulativeV : null;
  }
  return out;
}
