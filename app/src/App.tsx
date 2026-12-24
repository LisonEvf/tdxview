import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Database, FlaskConical, RefreshCw, ShieldCheck } from 'lucide-react';
import type {
  AdjustType,
  AppInfo,
  BackfillStatus,
  Bar,
  BottomTab,
  ChartLayout,
  ChartScaleMode,
  ChartStyle,
  ExpressionDisplay,
  ExpressionEvaluation,
  ExpressionEvaluationState,
  ExpressionLayer,
  FactorCatalog,
  FactorSnapshot,
  Health,
  IngestStatus,
  Interval,
  LeftPanel,
  OhlcvResponse,
  SearchResult,
  SymbolItem,
  UniverseResult,
} from './types';
import { TopBar } from './components/TopBar';
import type { PrimaryNavKey } from './lib/navigation';
import { WatchlistPanel } from './components/WatchlistPanel';
import { ChartToolbar } from './components/ChartToolbar';
import { ChartPanel } from './components/ChartPanel';
import { ChartGrid } from './components/ChartGrid';
import { BottomDock } from './components/BottomDock';
import { RightSidebar } from './components/RightSidebar';
import { SearchModal } from './components/SearchModal';
import { FactorLabModal } from './components/FactorLabModal';
import { FactorRotationModal } from './components/FactorRotationModal';
import { ResearchModal } from './components/ResearchModal';
import { AgentModal } from './components/AgentModal';
import { SettingsModal } from './components/SettingsModal';
import { EmptyHistory } from './components/EmptyHistory';
import { AlertModal } from './components/AlertModal';
import {
  cloneIndicatorState,
  INDICATOR_TEMPLATE_STORAGE_KEY,
  sanitizeCustomTemplates,
  sanitizeIndicatorState,
  type IndicatorKey,
  type IndicatorState,
  type IndicatorTemplate,
} from './lib/indicators';
import {
  ALERT_STORAGE_KEY,
  describeAlert,
  evaluateAlert,
  makeAlertRule,
  sanitizeAlertRules,
  type AlertDraft,
  type AlertRule,
} from './lib/alerts';

const DEFAULT_FAVORITES = [
  'CN.SZ.300308',
  'CN.SZ.300502',
  'CN.SZ.300750',
  'CN.SH.600519',
  'CN.SH.688256',
  'CN.SZ.002371',
  'CN.SH.688981',
  'CN.SH.603986',
  'CN.SZ.002594',
  'CN.SH.600036',
  'CN.SZ.300059',
  'CN.SH.601138',
];

const INTERVALS: Interval[] = ['intraday', '1m', '5m', '15m', '30m', '1h', '1D', '1W', '1M'];
const CHART_STYLES: ChartStyle[] = ['candles', 'hollow', 'line', 'area'];
const ADJUST_TYPES: AdjustType[] = ['none', 'qfq', 'hfq'];
const SCALE_MODES: ChartScaleMode[] = ['linear', 'log', 'percent'];
const GRID_DEFAULT_INTERVALS: Interval[] = ['1h', '30m', '1D'];
const SYMBOL_PATTERN = /^CN\.(SH|SZ|BJ)\.\d{6}$/;
const PANEL_SORT: Record<Exclude<LeftPanel, 'watchlist'>, string> = {
  hot: 'amount',
  gainers: 'change_desc',
  losers: 'change_asc',
  speed: 'speed_desc',
  gain5m: 'gain5m_desc',
  turnover: 'turnover_desc',
  amplitude: 'amplitude_desc',
};
const EXPRESSION_STORAGE_KEY = 'tdxview.expressionLayers.v1';
const EXPRESSION_DISPLAYS: ExpressionDisplay[] = ['curve', 'points', 'range'];
const EXPRESSION_MAX_LAYERS = 6;

interface ToastItem {
  id: number;
  message: string;
  kind: 'info' | 'error' | 'success';
}

// Full-screen modal workspaces. At most one of these can be open at a time;
// `settings` is included so it obeys the same mutual-exclusion rule.
type ModalKey = 'factor' | 'rotation' | 'research' | 'agent' | 'settings' | null;

function loadStored<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function saveStored(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage is optional */
  }
}

function messageFromError(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function sanitizeExpressionLayers(raw: unknown): ExpressionLayer[] {
  if (!Array.isArray(raw)) return [];
  const result: ExpressionLayer[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const value = item as Record<string, unknown>;
    if (typeof value.expression !== 'string' || !value.expression.trim() || value.expression.length > 1000) continue;
    const display = EXPRESSION_DISPLAYS.includes(value.display as ExpressionDisplay)
      ? (value.display as ExpressionDisplay)
      : 'curve';
    const color = typeof value.color === 'string' && /^#[0-9a-fA-F]{6}$/.test(value.color)
      ? value.color
      : '#4c8dff';
    result.push({
      id: typeof value.id === 'string' && value.id ? value.id : `expr-restored-${result.length}`,
      name: typeof value.name === 'string' && value.name.trim() ? value.name.trim().slice(0, 36) : `表达式 ${result.length + 1}`,
      expression: value.expression.trim(),
      display,
      color,
      visible: value.visible !== false,
    });
    if (result.length >= EXPRESSION_MAX_LAYERS) break;
  }
  return result;
}

function BootScreen({
  failed,
  error,
  onRetry,
}: {
  failed: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  return (
    <div className="boot-screen">
      <div className="boot-glow" />
      <div className="boot-card">
        <div className="boot-brand">
          <span className="boot-mark">
            <svg viewBox="0 0 28 28" width="42" height="42" aria-hidden="true">
              <defs>
                <linearGradient id="boot-grad" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0" stopColor="#4c8dff" />
                  <stop offset="1" stopColor="#1c52e8" />
                </linearGradient>
              </defs>
              <rect x="1" y="1" width="26" height="26" rx="7" fill="url(#boot-grad)" />
              <path d="M7 19.5V15M11 19.5V10M15 19.5V13M19 19.5V7.5" stroke="#fff" strokeWidth="2.4" strokeLinecap="round" />
              <path d="M5.5 17.5L10 14L14 16L21.5 8.5" stroke="#fff" strokeOpacity=".75" strokeWidth="1.5" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </span>
          <div>
            <div className="boot-kicker">LOCAL MARKET WORKSPACE</div>
            <h1>TDXView</h1>
          </div>
        </div>
        <p className="boot-lead">本地行情分析、TradingView 式图表与 Qlib Alpha158 因子研究，全部在一台电脑上完成。</p>

        {failed ? (
          <div className="boot-error">
            <strong>本地行情引擎未能启动</strong>
            <p>{error || '未知错误'}</p>
            <button className="btn btn-primary" onClick={onRetry}>
              <RefreshCw size={15} /> 重试启动
            </button>
            <span>确认 Python 3.12、DuckDB、Pandas 与行情仓库可用；详见面板日志。</span>
          </div>
        ) : (
          <>
            <div className="boot-steps">
              <div><Database size={15} /><span>挂载本地 Parquet 行情仓库</span></div>
              <div><FlaskConical size={15} /><span>装载 158 个 Qlib Alpha158 因子</span></div>
              <div><ShieldCheck size={15} /><span>验证 stdio IPC 沙箱（不监听端口）</span></div>
            </div>
            <div className="boot-loading">
              <span className="loader-ring small" />
              正在载入本地数据引擎…
            </div>
          </>
        )}

        <div className="boot-foot">
          <span>本地快照 · 可选实时上游 · 无监听端口</span>
          <span>Qlib Alpha158 · MIT</span>
        </div>
      </div>
    </div>
  );
}

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [catalog, setCatalog] = useState<FactorCatalog | null>(null);
  const [appInfo, setAppInfo] = useState<AppInfo | null>(null);
  const [bootDone, setBootDone] = useState(false);
  const [bootError, setBootError] = useState<string | null>(null);
  const [bootKey, setBootKey] = useState(0);
  const [ingest, setIngest] = useState<IngestStatus | null>(null);
  const [ingestStarting, setIngestStarting] = useState(false);
  const [settingsFocus, setSettingsFocus] = useState<'backfill' | 'ingest' | null>(null);

  const [selectedSymbol, setSelectedSymbol] = useState<string>(() => {
    const saved = loadStored<string>('tdxview.symbol.v1', 'CN.SH.600519');
    return SYMBOL_PATTERN.test(saved) ? saved : 'CN.SH.600519';
  });
  const [interval, setInterval] = useState<Interval>(() => {
    const saved = loadStored<string>('tdxview.interval.v1', '1D');
    return INTERVALS.includes(saved as Interval) ? (saved as Interval) : '1D';
  });
  const [chartStyle, setChartStyle] = useState<ChartStyle>(() => {
    const saved = loadStored<string>('tdxview.chartStyle.v1', 'candles');
    return CHART_STYLES.includes(saved as ChartStyle) ? (saved as ChartStyle) : 'candles';
  });
  const [adjust, setAdjust] = useState<AdjustType>(() => {
    const saved = loadStored<string>('tdxview.adjust.v1', 'none');
    return ADJUST_TYPES.includes(saved as AdjustType) ? (saved as AdjustType) : 'none';
  });
  const [scaleMode, setScaleMode] = useState<ChartScaleMode>(() => {
    const saved = loadStored<string>('tdxview.scaleMode.v1', 'linear');
    return SCALE_MODES.includes(saved as ChartScaleMode) ? (saved as ChartScaleMode) : 'linear';
  });
  const [chartLayout, setChartLayout] = useState<ChartLayout>(() =>
    loadStored<string>('tdxview.chartLayout.v1', 'single') === 'quad' ? 'quad' : 'single',
  );
  const [gridIntervals, setGridIntervals] = useState<Interval[]>(() => {
    const saved = loadStored<unknown>('tdxview.gridIntervals.v1', null);
    if (Array.isArray(saved) && saved.length === 3 && saved.every((value) => INTERVALS.includes(value as Interval))) {
      return saved as Interval[];
    }
    return GRID_DEFAULT_INTERVALS;
  });
  const [compareSymbol, setCompareSymbol] = useState<string>(() => {
    const saved = loadStored<string>('tdxview.compareSymbol.v1', '');
    return typeof saved === 'string' && SYMBOL_PATTERN.test(saved) ? saved : '';
  });
  const [searchPurpose, setSearchPurpose] = useState<'symbol' | 'compare'>('symbol');
  const [indicators, setIndicators] = useState<IndicatorState>(() =>
    sanitizeIndicatorState(loadStored<unknown>('tdxview.indicators.v1', null)),
  );
  const [customTemplates, setCustomTemplates] = useState<IndicatorTemplate[]>(() =>
    sanitizeCustomTemplates(loadStored<unknown>(INDICATOR_TEMPLATE_STORAGE_KEY, [])),
  );
  const [favorites, setFavorites] = useState<string[]>(() => {
    const saved = loadStored<string[]>('tdxview.favorites.v1', DEFAULT_FAVORITES);
    if (!Array.isArray(saved)) return DEFAULT_FAVORITES;
    return saved.filter((s) => typeof s === 'string' && SYMBOL_PATTERN.test(s));
  });
  const [expressionLayers, setExpressionLayers] = useState<ExpressionLayer[]>(() =>
    sanitizeExpressionLayers(loadStored<unknown>(EXPRESSION_STORAGE_KEY, [])),
  );
  const [expressionEvaluations, setExpressionEvaluations] = useState<Record<string, ExpressionEvaluationState>>({});
  const expressionTokens = useRef<Record<string, number>>({});

  const [leftPanel, setLeftPanel] = useState<LeftPanel>('watchlist');
  const [watchItems, setWatchItems] = useState<SymbolItem[]>([]);
  const [watchLoading, setWatchLoading] = useState(true);
  const [watchError, setWatchError] = useState<string | null>(null);
  const [watchReloadKey, setWatchReloadKey] = useState(0);

  const [quote, setQuote] = useState<SymbolItem | null>(null);
  const [quoteLoading, setQuoteLoading] = useState(true);
  const [quoteReloadKey, setQuoteReloadKey] = useState(0);
  const [liveMode, setLiveMode] = useState<boolean>(
    () => loadStored<boolean>('tdxview.liveMode.v1', false) === true,
  );
  const [liveQuotes, setLiveQuotes] = useState<Record<string, SymbolItem>>({});
  const [liveUpdatedAt, setLiveUpdatedAt] = useState<string | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);

  const [snapshot, setSnapshot] = useState<FactorSnapshot | null>(null);
  const [snapshotLoading, setSnapshotLoading] = useState(true);
  const [snapshotError, setSnapshotError] = useState<string | null>(null);
  const [snapshotReloadKey, setSnapshotReloadKey] = useState(0);

  const [bottomTab, setBottomTab] = useState<BottomTab>('overview');
  const [bottomOpen, setBottomOpen] = useState(true);
  // One source of truth for the mutually exclusive modal workspaces. The
  // old four-boolean version needed hand-written "close the other three"
  // bookkeeping in every navigation handler and let keyboard shortcuts open a
  // modal behind the currently visible one.
  const [activeModal, setActiveModal] = useState<ModalKey>(null);
  const [factorLabFactor, setFactorLabFactor] = useState<string | null>('ROC20');
  const [searchOpen, setSearchOpen] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const toastId = useRef(0);
  const [alerts, setAlerts] = useState<AlertRule[]>(() =>
    sanitizeAlertRules(loadStored<unknown>(ALERT_STORAGE_KEY, [])),
  );
  const [alertsOpen, setAlertsOpen] = useState(false);
  const alertsRef = useRef<AlertRule[]>(alerts);
  alertsRef.current = alerts;

  const factorLabOpen = activeModal === 'factor';
  const rotationOpen = activeModal === 'rotation';
  const researchOpen = activeModal === 'research';
  const agentOpen = activeModal === 'agent';
  const settingsOpen = activeModal === 'settings';

  const ready = bootDone && !bootError && health != null;
  const hasHistory = Boolean(ready && health?.hasHistory && health.dailyBars > 0);
  const favoritesKey = favorites.join('|');
  const favoriteSet = useMemo(() => new Set(favorites), [favorites]);
  const liveSelected = liveMode ? liveQuotes[selectedSymbol] : undefined;
  const displayQuote = liveSelected ? (quote ? { ...quote, ...liveSelected } : liveSelected) : quote;
  const displayWatchItems = useMemo(
    () => (liveMode ? watchItems.map((item) => (liveQuotes[item.symbol] ? { ...item, ...liveQuotes[item.symbol] } : item)) : watchItems),
    [liveMode, watchItems, liveQuotes],
  );
  const liveState: 'idle' | 'connecting' | 'live' | 'error' = !liveMode
    ? 'idle'
    : liveError
      ? 'error'
      : liveUpdatedAt
        ? 'live'
        : 'connecting';

  const notify = useCallback((message: string, kind: 'info' | 'error' | 'success' = 'info') => {
    const id = ++toastId.current;
    setToasts((prev) => [...prev.slice(-2), { id, message, kind }]);
    window.setTimeout(
      () => setToasts((prev) => prev.filter((toast) => toast.id !== id)),
      kind === 'error' ? 5200 : 3400,
    );
  }, []);

  useEffect(() => window.tdxview.snapshotWatch.onOpenResearch(() => {
    setSearchOpen(false);
    setActiveModal('research');
  }), []);

  // ---- boot ---------------------------------------------------------------
  useEffect(() => {
    let alive = true;
    setBootDone(false);
    setBootError(null);
    Promise.all([
      window.tdxview.request<Health>('health'),
      window.tdxview.request<FactorCatalog>('factor_catalog'),
      window.tdxview.appInfo(),
    ])
      .then(([healthData, catalogData, info]) => {
        if (!alive) return;
        setHealth(healthData);
        setCatalog(catalogData);
        setAppInfo(info);
        setBootDone(true);
      })
      .catch((err) => {
        if (!alive) return;
        setBootError(messageFromError(err));
        setBootDone(true);
      });
    window.tdxview.windowControls.isMaximized().then((value) => {
      if (alive) setMaximized(Boolean(value));
    }).catch(() => undefined);
    const off = window.tdxview.windowControls.onMaximizeChange(setMaximized);
    return () => {
      alive = false;
      off();
    };
  }, [bootKey]);

  // ---- runtime ingest status ----------------------------------------------
  // The worker polls TDX after the close only when the user opted in.  The
  // renderer asks for its status cheaply so the empty state / settings page
  // can show progress, and reloads health once a new run finishes.
  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    // A very fast backfill can finish before the first poll observes a
    // "running" state.  Therefore any new terminal finishedAt (including the
    // first one seen after mount) triggers one health reload; otherwise a
    // quick run would never move the empty state to the workspace.
    let lastReloadedIngest: string | null = null;
    let lastReloadedBackfill: string | null = null;
    const load = () => {
      Promise.all([
        window.tdxview.request<IngestStatus>('ingest_status'),
        window.tdxview.request<BackfillStatus>('backfill_status'),
      ])
        .then(([status, backfill]) => {
          if (!alive) return;
          setIngest(status);
          const finished = status.lastRun?.finishedAt || null;
          if (finished && finished !== lastReloadedIngest) {
            lastReloadedIngest = finished;
            // A new run completed: re-read health (asOf / hasHistory).
            setBootKey((key) => key + 1);
          }
          const backfillFinished = backfill.lastRun?.finishedAt || null;
          if (backfillFinished && backfillFinished !== lastReloadedBackfill) {
            lastReloadedBackfill = backfillFinished;
            setBootKey((key) => key + 1);
          }
          timer = window.setTimeout(load, status.running || backfill.running ? 1000 : 4000);
        })
        .catch(() => {
          if (!alive) return;
          timer = window.setTimeout(load, 8000);
        });
    };
    load();
    return () => {
      alive = false;
      if (timer) window.clearTimeout(timer);
    };
  }, []);

  const runIngest = useCallback(async () => {
    if (ingestStarting) return;
    setIngestStarting(true);
    try {
      const status = await window.tdxview.request<IngestStatus>('ingest_run', {});
      setIngest(status);
    } catch (err) {
      notify(`无法开始落库：${messageFromError(err)}`, 'error');
    } finally {
      setIngestStarting(false);
    }
  }, [ingestStarting, notify]);

  const recheckHealth = useCallback(() => {
    window.tdxview
      .request<Health>('health')
      .then((value) => {
        setHealth(value);
        setBootKey((key) => key + 1);
      })
      .catch((err) => notify(`重新检查失败：${messageFromError(err)}`, 'error'));
  }, [notify]);

  // ---- local persistence ---------------------------------------------------
  useEffect(() => saveStored('tdxview.symbol.v1', selectedSymbol), [selectedSymbol]);
  useEffect(() => saveStored('tdxview.interval.v1', interval), [interval]);
  useEffect(() => saveStored('tdxview.chartStyle.v1', chartStyle), [chartStyle]);
  useEffect(() => saveStored('tdxview.adjust.v1', adjust), [adjust]);
  useEffect(() => saveStored('tdxview.scaleMode.v1', scaleMode), [scaleMode]);
  useEffect(() => saveStored('tdxview.chartLayout.v1', chartLayout), [chartLayout]);
  useEffect(() => saveStored('tdxview.gridIntervals.v1', gridIntervals), [gridIntervals]);
  useEffect(() => saveStored('tdxview.compareSymbol.v1', compareSymbol), [compareSymbol]);
  useEffect(() => saveStored('tdxview.indicators.v1', indicators), [indicators]);
  useEffect(() => saveStored(INDICATOR_TEMPLATE_STORAGE_KEY, customTemplates), [customTemplates]);
  useEffect(() => saveStored('tdxview.favorites.v1', favorites), [favorites]);
  useEffect(() => saveStored(EXPRESSION_STORAGE_KEY, expressionLayers), [expressionLayers]);
  useEffect(() => saveStored('tdxview.liveMode.v1', liveMode), [liveMode]);
  useEffect(() => saveStored(ALERT_STORAGE_KEY, alerts), [alerts]);
  useEffect(() => {
    if (liveMode) return;
    setLiveQuotes({});
    setLiveUpdatedAt(null);
    setLiveError(null);
  }, [liveMode]);

  useEffect(() => {
    if (!displayQuote) return;
    document.title = `${displayQuote.name} ${displayQuote.code} · ${displayQuote.price != null ? displayQuote.price.toFixed(2) : '—'} · TDXView`;
  }, [displayQuote]);

  // ---- selected quote ------------------------------------------------------
  useEffect(() => {
    if (!ready || !hasHistory) return undefined;
    let cancelled = false;
    setQuoteLoading(true);
    setQuote(null);
    window.tdxview
      .request<SymbolItem>('quote', { symbol: selectedSymbol })
      .then((data) => {
        if (cancelled) return;
        setQuote(data);
        setQuoteLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setQuote(null);
        setQuoteLoading(false);
        notify(`读取 ${selectedSymbol} 行情失败：${messageFromError(err)}`, 'error');
      });
    return () => {
      cancelled = true;
    };
  }, [selectedSymbol, quoteReloadKey, ready, hasHistory, notify]);

  // ---- watchlist / rankings ------------------------------------------------
  useEffect(() => {
    if (!ready || !hasHistory) return undefined;
    let cancelled = false;
    setWatchLoading(true);
    setWatchError(null);
    setWatchItems([]);
    if (leftPanel === 'watchlist' && favorites.length === 0) {
      setWatchLoading(false);
      return undefined;
    }
    const request =
      leftPanel === 'watchlist'
        ? window.tdxview
            .request<{ items: SymbolItem[] }>('quotes', { symbols: favorites })
            .then((res) => res.items)
        : window.tdxview
            .request<UniverseResult>('universe', {
              sort: PANEL_SORT[leftPanel],
              limit: 100,
            })
            .then((res) => res.items);
    request
      .then((items) => {
        if (cancelled) return;
        setWatchItems(items || []);
        setWatchLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setWatchError(messageFromError(err));
        setWatchLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [leftPanel, favoritesKey, watchReloadKey, ready, hasHistory, favorites]);

  // ---- opt-in live upstream (latest quote + watchlist only) ---------------
  // The live channel never feeds factor labels, ranking or research.  It is
  // a point-in-time overlay, and failures fall back to the local snapshot.
  useEffect(() => {
    if (!ready || !hasHistory || !liveMode) return undefined;
    let cancelled = false;
    let inFlight = false;
    const load = async () => {
      if (inFlight) return;
      inFlight = true;
      let quoteOk = false;
      try {
        try {
          const item = await window.tdxview.request<SymbolItem>('live_quote', { symbol: selectedSymbol });
          if (!cancelled) {
            setLiveQuotes((prev) => ({ ...prev, [item.symbol]: item }));
            setLiveUpdatedAt(item.fetchedAt ?? new Date().toISOString());
            setLiveError(null);
            quoteOk = true;
          }
        } catch (err) {
          if (!cancelled) {
            setLiveQuotes((prev) => {
              if (!(selectedSymbol in prev)) return prev;
              const next = { ...prev };
              delete next[selectedSymbol];
              return next;
            });
            setLiveError(messageFromError(err));
          }
        }
        if (!cancelled && quoteOk && leftPanel === 'watchlist' && favorites.length > 0) {
          try {
            const res = await window.tdxview.request<{ items: SymbolItem[]; fetchedAt?: string }>('live_quotes', {
              symbols: favorites,
            });
            if (!cancelled) {
              setLiveQuotes((prev) => {
                const next = { ...prev };
                for (const item of res.items) next[item.symbol] = item;
                return next;
              });
              if (res.items.length > 0) {
                setLiveUpdatedAt(res.fetchedAt ?? res.items[0].fetchedAt ?? new Date().toISOString());
              }
            }
          } catch {
            if (!cancelled) {
              setLiveQuotes((prev) => {
                const next = { ...prev };
                for (const symbol of favorites) delete next[symbol];
                return next;
              });
            }
          }
        }
      } finally {
        inFlight = false;
      }
    };
    void load();
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load();
    }, 15000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [ready, hasHistory, liveMode, selectedSymbol, leftPanel, favoritesKey]);

  // ---- price / indicator alerts --------------------------------------------
  // Edge-triggered: a rule fires only when its condition flips from not-met to
  // met.  Price rules use live quotes in live mode (local snapshot otherwise);
  // indicator rules always use the local OHLCV snapshot with the current
  // adjustment setting.  Everything stays inside this window: no server.
  useEffect(() => {
    if (!ready || !hasHistory) return undefined;
    if (!alerts.some((rule) => rule.enabled)) return undefined;
    let cancelled = false;
    let inFlight = false;
    const check = async () => {
      if (inFlight || cancelled) return;
      inFlight = true;
      try {
        const snapshot = alertsRef.current.filter((rule) => rule.enabled);
        if (snapshot.length === 0) return;
        const symbols = Array.from(new Set(snapshot.map((rule) => rule.symbol)));
        const quotesBySymbol: Record<string, SymbolItem> = {};
        try {
          const res = await window.tdxview.request<{ items: SymbolItem[] }>('quotes', { symbols });
          for (const item of res.items || []) quotesBySymbol[item.symbol] = item;
        } catch {
          /* missing quote -> condition stays unknown */
        }
        if (liveMode) {
          try {
            const res = await window.tdxview.request<{ items: SymbolItem[] }>('live_quotes', { symbols });
            for (const item of res.items || []) {
              quotesBySymbol[item.symbol] = { ...(quotesBySymbol[item.symbol] || {}), ...item };
            }
          } catch {
            /* local snapshot fallback remains */
          }
        }
        const barKeys = new Map<string, { symbol: string; interval: Interval }>();
        for (const rule of snapshot) {
          if (rule.kind.startsWith('rsi_') || rule.kind.startsWith('close_')) {
            barKeys.set(`${rule.symbol}|${rule.interval}`, { symbol: rule.symbol, interval: rule.interval });
          }
        }
        const barsByKey: Record<string, Bar[]> = {};
        await Promise.all(
          Array.from(barKeys.entries()).map(async ([key, item]) => {
            try {
              const res = await window.tdxview.request<OhlcvResponse>('ohlcv', {
                symbol: item.symbol,
                interval: item.interval,
                adjust,
              });
              barsByKey[key] = res.bars;
            } catch {
              /* missing bars -> condition stays unknown */
            }
          }),
        );
        if (cancelled) return;
        const evaluations = new Map<string, { state: boolean | null; fired: boolean }>();
        for (const rule of snapshot) {
          const quote = quotesBySymbol[rule.symbol];
          const state = evaluateAlert(rule, {
            price: quote?.price ?? null,
            changePct: quote?.changePct ?? null,
            bars: barsByKey[`${rule.symbol}|${rule.interval}`] ?? null,
          });
          evaluations.set(rule.id, { state, fired: state === true && rule.lastState !== true });
        }
        const fired = snapshot.filter((rule) => evaluations.get(rule.id)?.fired);
        const now = new Date().toISOString();
        setAlerts((prev) => {
          let changed = false;
          const next = prev.map((rule) => {
            const result = evaluations.get(rule.id);
            if (!result || result.state == null) return rule;
            if (result.state === rule.lastState && !result.fired) return rule;
            changed = true;
            return result.fired
              ? { ...rule, lastState: true, lastTriggeredAt: now, triggerCount: rule.triggerCount + 1 }
              : { ...rule, lastState: result.state };
          });
          return changed ? next : prev;
        });
        for (const rule of fired) {
          const text = `${rule.name}（${rule.symbol.split('.').pop()}）${describeAlert(rule)} 已触发`;
          notify(`预警：${text}`, 'success');
          try {
            void window.tdxview.notify?.show({ title: 'TDXView 预警', body: text });
          } catch {
            /* the in-app toast above still delivers the notice */
          }
        }
      } finally {
        inFlight = false;
      }
    };
    void check();
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void check();
    }, 15000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [ready, hasHistory, alerts, liveMode, adjust, notify]);

  // ---- factor snapshot for the selected symbol ----------------------------
  useEffect(() => {
    if (!ready || !hasHistory) return undefined;
    let cancelled = false;
    setSnapshotLoading(true);
    setSnapshotError(null);
    setSnapshot(null);
    window.tdxview
      .request<FactorSnapshot>('factor_snapshot', { symbol: selectedSymbol })
      .then((data) => {
        if (cancelled) return;
        setSnapshot(data);
        setSnapshotLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setSnapshotError(messageFromError(err));
        setSnapshotLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedSymbol, snapshotReloadKey, ready, hasHistory]);

  // ---- Qlib expression layers for the current symbol + interval -----------
  useEffect(() => {
    if (!ready || !hasHistory) return;
    const validIds = new Set(expressionLayers.map((layer) => layer.id));
    // Invalidate and clean removed layers; their late responses are ignored.
    for (const id of Object.keys(expressionTokens.current)) {
      if (!validIds.has(id)) delete expressionTokens.current[id];
    }
    setExpressionEvaluations((prev) => {
      const stale = Object.keys(prev).filter((id) => !validIds.has(id));
      if (stale.length === 0) return prev;
      const next = { ...prev };
      for (const id of stale) delete next[id];
      return next;
    });

    for (const layer of expressionLayers) {
      if (!layer.visible) {
        // Keep the last evaluation for a quick re-show, but invalidate any
        // in-flight request from before the hide.
        delete expressionTokens.current[layer.id];
        continue;
      }
      const token = (expressionTokens.current[layer.id] ?? 0) + 1;
      expressionTokens.current[layer.id] = token;
      setExpressionEvaluations((prev) => ({
        ...prev,
        [layer.id]: {
          loading: true,
          data: prev[layer.id]?.data ?? null,
          error: null,
        },
      }));
      window.tdxview
        .request<ExpressionEvaluation>('evaluate_expression', {
          symbol: selectedSymbol,
          interval,
          expression: layer.expression,
          adjust,
        })
        .then((data) => {
          if (expressionTokens.current[layer.id] !== token) return;
          setExpressionEvaluations((prev) => ({
            ...prev,
            [layer.id]: { loading: false, data, error: null },
          }));
        })
        .catch((err) => {
          if (expressionTokens.current[layer.id] !== token) return;
          setExpressionEvaluations((prev) => ({
            ...prev,
            [layer.id]: { loading: false, data: null, error: messageFromError(err) },
          }));
        });
    }
  }, [ready, hasHistory, selectedSymbol, interval, expressionLayers, adjust]);

  // ---- keyboard shortcuts --------------------------------------------------
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setActiveModal(null);
        setSearchPurpose('symbol');
        setSearchOpen(true);
        return;
      }
      if (event.key !== '/') return;
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || target?.isContentEditable) return;
      if (activeModal || searchOpen) return;
      event.preventDefault();
      setSearchPurpose('symbol');
      setSearchOpen(true);
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [activeModal, searchOpen]);

  // ---- actions -------------------------------------------------------------
  const selectSymbol = useCallback((symbol: string) => {
    setSelectedSymbol(symbol);
  }, []);

  const handleSelectSearch = useCallback((item: SymbolItem) => {
    if (searchPurpose === 'compare') {
      if (item.symbol === selectedSymbol) {
        notify('对比标的不能与当前主图相同', 'info');
        setSearchOpen(false);
        return;
      }
      setCompareSymbol(item.symbol);
      notify(`已叠加对比：${item.name}`, 'success');
      setSearchOpen(false);
      return;
    }
    setSelectedSymbol(item.symbol);
    setQuote(item);
    setSearchOpen(false);
    setActiveModal(null);
  }, [notify, searchPurpose, selectedSymbol]);

  const openSymbolSearch = useCallback(() => {
    setActiveModal(null);
    setSearchPurpose('symbol');
    setSearchOpen(true);
  }, []);

  const openCompareSearch = useCallback(() => {
    setActiveModal(null);
    setSearchPurpose('compare');
    setSearchOpen(true);
  }, []);

  const handlePickFromFactor = useCallback((symbol: string) => {
    setSelectedSymbol(symbol);
    setActiveModal(null);
    notify('已切换到所选标的', 'info');
  }, [notify]);

  const toggleFavorite = useCallback(
    (symbol: string) => {
      const exists = favoriteSet.has(symbol);
      setFavorites((prev) => {
        if (exists) return prev.filter((s) => s !== symbol);
        return prev.includes(symbol) ? prev : [...prev, symbol];
      });
      notify(exists ? '已移出自选' : '已加入自选', 'info');
    },
    [favoriteSet, notify],
  );

  const openFactor = useCallback((factorId?: string) => {
    setSearchOpen(false);
    setActiveModal('factor');
    if (factorId) setFactorLabFactor(factorId);
  }, []);

  // The TopBar only owns the full-screen workspaces. `策略测试` and `数据仓库`
  // are tabs of the bottom research dock (DOCK_TABS) and are reached there.
  const handleNavigate = useCallback((key: PrimaryNavKey) => {
    setSearchOpen(false);
    if (key === 'chart') {
      setActiveModal(null);
      setBottomOpen(false);
      return;
    }
    setActiveModal(key);
  }, []);

  const handleOpenData = useCallback(() => {
    setSearchOpen(false);
    setActiveModal(null);
    setBottomTab('data');
    setBottomOpen(true);
  }, []);

  const handleScreenshot = useCallback(async () => {
    try {
      const result = await window.tdxview.savePng({ symbol: selectedSymbol, interval });
      if (result.saved) notify(`快照已保存：${result.filePath}`, 'success');
    } catch (err) {
      notify(`保存快照失败：${messageFromError(err)}`, 'error');
    }
  }, [interval, notify, selectedSymbol]);

  const toggleIndicator = useCallback((key: IndicatorKey) => {
    setIndicators((prev) => ({ ...prev, [key]: { ...prev[key], enabled: !prev[key].enabled } }));
  }, []);

  const changePaneInterval = useCallback((index: number, next: Interval) => {
    if (index === 0) {
      setInterval(next);
      return;
    }
    setGridIntervals((prev) => prev.map((value, i) => (i === index - 1 ? next : value)));
  }, []);

  const saveIndicatorTemplate = useCallback(() => {
    const name = `自定义 ${customTemplates.length + 1}`;
    const template: IndicatorTemplate = {
      id: `custom-${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
      name,
      builtin: false,
      state: cloneIndicatorState(indicators),
    };
    setCustomTemplates((prev) => [...prev, template].slice(-20));
    notify(`已保存指标模板「${name}」`, 'success');
  }, [customTemplates.length, indicators, notify]);

  const deleteIndicatorTemplate = useCallback((id: string) => {
    setCustomTemplates((prev) => prev.filter((item) => item.id !== id));
    notify('已删除自定义指标模板', 'info');
  }, [notify]);

  const addAlert = useCallback((draft: AlertDraft) => {
    const rule = makeAlertRule({
      symbol: selectedSymbol,
      name: displayQuote?.name || selectedSymbol,
      kind: draft.kind,
      threshold: draft.threshold,
      interval: draft.interval,
      period: draft.period,
    });
    setAlerts((prev) => [...prev, rule].slice(-50));
    notify(`已添加预警：${describeAlert(rule)}`, 'success');
  }, [selectedSymbol, displayQuote, notify]);

  const toggleAlert = useCallback((id: string) => {
    setAlerts((prev) =>
      prev.map((rule) => (rule.id === id ? { ...rule, enabled: !rule.enabled, lastState: null } : rule)),
    );
  }, []);

  const removeAlert = useCallback((id: string) => {
    setAlerts((prev) => prev.filter((rule) => rule.id !== id));
  }, []);

  const sendTestNotification = useCallback(async () => {
    try {
      const result = await window.tdxview.notify.show({
        title: 'TDXView 测试通知',
        body: '系统通知通道正常；真实预警触发时会显示类似提醒。',
      });
      notify(
        result?.shown ? '测试通知已发送' : '当前系统不支持系统通知，将仅在应用内提示',
        result?.shown ? 'success' : 'error',
      );
    } catch (err) {
      notify(`测试通知失败：${messageFromError(err)}`, 'error');
    }
  }, [notify]);

  let activeNav: PrimaryNavKey = 'chart';
  if (factorLabOpen) activeNav = 'factor';
  else if (rotationOpen) activeNav = 'rotation';
  else if (researchOpen) activeNav = 'research';
  else if (agentOpen) activeNav = 'agent';

  if (!ready) {
    return <BootScreen failed={bootDone && !!bootError} error={bootError} onRetry={() => setBootKey((k) => k + 1)} />;
  }

  if (!hasHistory) {
    return (
      <div className="app-shell app-shell-empty">
        <EmptyHistory
          health={health!}
          ingest={ingest}
          busy={ingestStarting}
          onRun={() => void runIngest()}
          onRefresh={recheckHealth}
          onOpenSettings={() => {
            setSettingsFocus(null);
            setActiveModal('settings');
          }}
          onOpenBackfill={() => {
            setSettingsFocus('backfill');
            setActiveModal('settings');
          }}
        />
        <SettingsModal
          open={settingsOpen}
          onClose={() => {
            setSettingsFocus(null);
            setActiveModal(null);
          }}
          health={health}
          appInfo={appInfo}
          onOpenData={handleOpenData}
          favorites={favorites}
          focusSection={settingsFocus}
        />
        <div className="toast-stack" aria-live="polite">
          {toasts.map((toast) => (
            <button
              key={toast.id}
              className={`toast toast-${toast.kind}`}
              onClick={() => setToasts((prev) => prev.filter((t) => t.id !== toast.id))}
              title="点击关闭"
            >
              <span className="toast-dot" />
              <span>{toast.message}</span>
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <TopBar
        health={health}
        quote={displayQuote}
        activeNav={activeNav}
        liveMode={liveMode}
        liveState={liveState}
        liveUpdatedAt={liveUpdatedAt}
        liveError={liveError}
        onToggleLive={() => setLiveMode((value) => !value)}
        maximized={maximized}
        onNavigate={handleNavigate}
        onOpenSearch={openSymbolSearch}
        onScreenshot={() => void handleScreenshot()}
        alertCount={alerts.filter((rule) => rule.enabled).length}
        onOpenAlerts={() => setAlertsOpen(true)}
        onOpenSettings={() => {
          setSearchOpen(false);
          setSettingsFocus(null);
          setActiveModal('settings');
        }}
        onMinimize={() => void window.tdxview.windowControls.minimize()}
        onToggleMaximize={() => void window.tdxview.windowControls.toggleMaximize()}
        onClose={() => void window.tdxview.windowControls.close()}
      />

      <div className="workspace">
        <WatchlistPanel
          panel={leftPanel}
          items={displayWatchItems}
          loading={watchLoading}
          error={watchError}
          liveMode={liveMode}
          liveState={liveState}
          selectedSymbol={selectedSymbol}
          favoriteSet={favoriteSet}
          asOf={health?.asOf ?? null}
          onSelectSymbol={selectSymbol}
          onSelectPanel={setLeftPanel}
          onToggleFavorite={toggleFavorite}
          onOpenSearch={openSymbolSearch}
          onRetry={() => setWatchReloadKey((k) => k + 1)}
        />

        <main className="chart-column">
          <ChartToolbar
            interval={interval}
            onIntervalChange={setInterval}
            chartStyle={chartStyle}
            onChartStyleChange={setChartStyle}
            adjust={adjust}
            onAdjustChange={setAdjust}
            scaleMode={scaleMode}
            onScaleModeChange={setScaleMode}
            layout={chartLayout}
            onLayoutChange={setChartLayout}
            compareSymbol={compareSymbol || null}
            onPickCompare={openCompareSearch}
            onClearCompare={() => setCompareSymbol('')}
            indicators={indicators}
            onToggleIndicator={toggleIndicator}
            onSetIndicators={setIndicators}
            customTemplates={customTemplates}
            onSaveTemplate={saveIndicatorTemplate}
            onDeleteTemplate={deleteIndicatorTemplate}
            symbol={selectedSymbol}
            expressionLayers={expressionLayers}
            expressionEvaluations={expressionEvaluations}
            onChangeExpressionLayers={setExpressionLayers}
          />
          <div className={`chart-stage ${chartLayout === 'quad' ? 'is-quad' : ''}`}>
            {chartLayout === 'quad' ? (
              <ChartGrid
                symbol={selectedSymbol}
                name={displayQuote?.name ?? null}
                intervals={[interval, ...gridIntervals]}
                onIntervalChange={changePaneInterval}
                chartStyle={chartStyle}
                adjust={adjust}
                scaleMode={scaleMode}
                compareSymbol={compareSymbol || null}
                indicators={indicators}
                expressionLayers={expressionLayers}
                expressionEvaluations={expressionEvaluations}
                liveMode={liveMode}
              />
            ) : (
              <ChartPanel
                symbol={selectedSymbol}
                interval={interval}
                chartStyle={chartStyle}
                adjust={adjust}
                scaleMode={scaleMode}
                compareSymbol={compareSymbol || null}
                indicators={indicators}
                expressionLayers={expressionLayers}
                expressionEvaluations={expressionEvaluations}
                liveMode={liveMode}
                fallbackName={displayQuote?.name ?? null}
                onIntervalChange={setInterval}
              />
            )}
          </div>
          <BottomDock
            open={bottomOpen}
            tab={bottomTab}
            health={health}
            catalog={catalog}
            catalogLoading={!catalog}
            onTabChange={setBottomTab}
            onToggleOpen={() => setBottomOpen((v) => !v)}
            onOpenFactor={openFactor}
            onNotify={notify}
          />
        </main>

        <RightSidebar
          quote={displayQuote}
          loading={quoteLoading}
          health={health}
          snapshot={snapshot}
          snapshotLoading={snapshotLoading}
          snapshotError={snapshotError}
          onOpenFactor={openFactor}
          onRetrySnapshot={() => setSnapshotReloadKey((k) => k + 1)}
        />
      </div>

      <AlertModal
        open={alertsOpen}
        symbol={selectedSymbol}
        name={displayQuote?.name ?? null}
        price={displayQuote?.price ?? null}
        rules={alerts}
        onClose={() => setAlertsOpen(false)}
        onAdd={addAlert}
        onToggle={toggleAlert}
        onRemove={removeAlert}
        onTest={() => void sendTestNotification()}
      />

      <SearchModal
        open={searchOpen}
        mode={searchPurpose}
        onClose={() => setSearchOpen(false)}
        favoriteSet={favoriteSet}
        onSelect={handleSelectSearch}
        onToggleFavorite={toggleFavorite}
      />

      <FactorLabModal
        open={factorLabOpen}
        catalog={catalog}
        catalogLoading={!catalog}
        initialFactor={factorLabFactor}
        symbol={selectedSymbol}
        symbolName={displayQuote?.name ?? null}
        onPickSymbol={handlePickFromFactor}
        onClose={() => setActiveModal(null)}
        onNotify={notify}
      />

      <FactorRotationModal open={rotationOpen} onClose={() => setActiveModal(null)} />

      <ResearchModal open={researchOpen} onClose={() => setActiveModal(null)} />

      <AgentModal open={agentOpen} onClose={() => setActiveModal(null)} />

      <SettingsModal
        open={settingsOpen}
        onClose={() => {
          setSettingsFocus(null);
          setActiveModal(null);
        }}
        health={health}
        appInfo={appInfo}
        onOpenData={handleOpenData}
        favorites={favorites}
        focusSection={settingsFocus}
      />

      <div className="toast-stack" aria-live="polite">
        {toasts.map((toast) => (
          <button
            key={toast.id}
            className={`toast toast-${toast.kind}`}
            onClick={() => setToasts((prev) => prev.filter((t) => t.id !== toast.id))}
            title="点击关闭"
          >
            <span className="toast-dot" />
            <span>{toast.message}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
