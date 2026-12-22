import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Info,
  Minus,
  MousePointer2,
  Percent,
  RefreshCw,
  RotateCcw,
  Ruler,
  Square,
  Trash2,
  TrendingUp,
  Type,
  Undo2,
} from 'lucide-react';
import type {
  AdjustType,
  ChartScaleMode,
  ChartStyle,
  ExpressionEvaluationState,
  ExpressionLayer,
  Interval,
  OhlcvResponse,
} from '../types';
import type { IndicatorState } from '../lib/indicators';
import { INTERVAL_LABELS } from '../lib/format';
import { TradingChart } from './TradingChart';
import {
  DRAWINGS_STORAGE_KEY,
  sanitizeDrawingStore,
  type ChartDrawing,
  type DrawingTool,
} from '../lib/drawings';

interface ChartPanelProps {
  symbol: string;
  interval: Interval;
  chartStyle: ChartStyle;
  adjust: AdjustType;
  scaleMode: ChartScaleMode;
  compareSymbol: string | null;
  indicators: IndicatorState;
  expressionLayers: ExpressionLayer[];
  expressionEvaluations: Record<string, ExpressionEvaluationState>;
  liveMode: boolean;
  fallbackName?: string | null;
  onIntervalChange: (interval: Interval) => void;
}

const TOOL_ITEMS: { key: DrawingTool; label: string; title: string; icon: React.ReactNode }[] = [
  { key: 'cursor', label: '光标', title: '光标 / 平移缩放（Esc）', icon: <MousePointer2 size={16} /> },
  { key: 'trend', label: '趋势线', title: '趋势线：依次点击两个锚点', icon: <TrendingUp size={16} /> },
  { key: 'hline', label: '水平线', title: '水平线：点击放置价格水平线', icon: <Minus size={16} /> },
  { key: 'vline', label: '垂直线', title: '垂直线：点击放置时间垂直线', icon: <Minus size={16} className="rotate-90" /> },
  { key: 'rect', label: '矩形', title: '矩形：依次点击对角两个锚点', icon: <Square size={15} /> },
  { key: 'text', label: '文本', title: '文本标注：点击图表放置，随后输入文字', icon: <Type size={15} /> },
  { key: 'fib', label: '斐波那契', title: '斐波那契回撤：依次点击两个锚点（0%–100% 共 7 档）', icon: <Percent size={15} /> },
  { key: 'measure', label: '测量', title: '测量：依次点击两个锚点，显示价差、涨跌幅与根数', icon: <Ruler size={15} /> },
];

function loadDrawingStore(): Record<string, ChartDrawing[]> {
  try {
    const raw = localStorage.getItem(DRAWINGS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return {};
    return sanitizeDrawingStore(parsed);
  } catch {
    return {};
  }
}

function messageFromError(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error);
}

export function ChartPanel({
  symbol,
  interval,
  chartStyle,
  adjust,
  scaleMode,
  compareSymbol,
  indicators,
  expressionLayers,
  expressionEvaluations,
  liveMode,
  fallbackName,
  onIntervalChange,
}: ChartPanelProps) {
  const [data, setData] = useState<OhlcvResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [liveNotice, setLiveNotice] = useState<string | null>(null);
  const [activeTool, setActiveTool] = useState<DrawingTool>('cursor');
  const [drawingStore, setDrawingStore] = useState<Record<string, ChartDrawing[]>>(loadDrawingStore);
  const [compareData, setCompareData] = useState<OhlcvResponse | null>(null);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [replayActive, setReplayActive] = useState(false);
  const [replayIndex, setReplayIndex] = useState<number | null>(null);
  const [replayPlaying, setReplayPlaying] = useState(false);
  const [replayStepMs, setReplayStepMs] = useState(500);

  const storageKey = `${symbol}:${interval}`;
  const drawings = drawingStore[storageKey] ?? [];

  useEffect(() => {
    try {
      localStorage.setItem(DRAWINGS_STORAGE_KEY, JSON.stringify(drawingStore));
    } catch {
      /* localStorage can be unavailable; drawings remain in memory */
    }
  }, [drawingStore]);

  useEffect(() => {
    setActiveTool('cursor');
    let cancelled = false;
    setLoading(true);
    setError(null);
    setData(null);
    setLiveNotice(null);
    const load = async () => {
      try {
        const response = await window.tdxview.request<OhlcvResponse>('ohlcv', { symbol, interval, adjust });
        if (cancelled) return;
        if (!response || !Array.isArray(response.bars) || response.bars.length === 0) {
          setError('该周期暂无本地 K 线数据');
        } else {
          setData(response);
        }
        setLoading(false);
      } catch (err) {
        if (cancelled) return;
        setError(messageFromError(err));
        setLoading(false);
      }
      if (!liveMode || cancelled) return;
      if (adjust !== 'none') {
        setLiveNotice('复权视图仅显示本地快照；实时行情为未复权，不会叠加到复权图上。');
        return;
      }
      try {
        const live = await window.tdxview.request<OhlcvResponse>('live_ohlcv', { symbol, interval });
        if (cancelled) return;
        if (live && Array.isArray(live.bars) && live.bars.length > 0) {
          setData(live);
          setError(null);
          setLoading(false);
        } else {
          setLiveNotice('实时上游未返回该周期数据，仍显示本地快照');
        }
      } catch (err) {
        if (cancelled) return;
        setLiveNotice(`实时上游不可用，仍显示本地快照：${messageFromError(err)}`);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [symbol, interval, reloadKey, liveMode, adjust]);

  // Refresh the optional live bars in place without flashing the local chart.
  // The initial local+live load is above; this only keeps an already-live
  // chart fresh while the mode is on.
  useEffect(() => {
    if (!liveMode || adjust !== 'none') return undefined;
    let cancelled = false;
    let inFlight = false;
    const refresh = async () => {
      if (inFlight || document.visibilityState !== 'visible') return;
      inFlight = true;
      try {
        const live = await window.tdxview.request<OhlcvResponse>('live_ohlcv', { symbol, interval });
        if (cancelled) return;
        if (live && Array.isArray(live.bars) && live.bars.length > 0) {
          setData(live);
          setError(null);
          setLiveNotice(null);
        } else {
          setLiveNotice('实时上游未返回该周期数据，当前显示本地快照');
        }
      } catch (err) {
        if (cancelled) return;
        setLiveNotice(`实时刷新失败，当前图表可能已过期：${messageFromError(err)}`);
      } finally {
        inFlight = false;
      }
    };
    const timer = window.setInterval(() => void refresh(), 15000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [liveMode, symbol, interval, reloadKey, adjust]);

  // Optional comparison overlay: same interval and adjustment as the main
  // chart, requested from the local snapshot only.
  useEffect(() => {
    if (!compareSymbol || compareSymbol === symbol) {
      setCompareData(null);
      setCompareError(null);
      return undefined;
    }
    let cancelled = false;
    setCompareData(null);
    setCompareError(null);
    window.tdxview
      .request<OhlcvResponse>('ohlcv', { symbol: compareSymbol, interval, adjust })
      .then((response) => {
        if (cancelled) return;
        if (response && Array.isArray(response.bars) && response.bars.length > 0) {
          setCompareData(response);
        } else {
          setCompareError('对比标的在该周期暂无本地数据');
        }
      })
      .catch((err) => {
        if (cancelled) return;
        setCompareError(messageFromError(err));
      });
    return () => {
      cancelled = true;
    };
  }, [compareSymbol, symbol, interval, adjust, reloadKey]);

  const comparePayload = useMemo(
    () => (compareData && compareSymbol ? { symbol: compareSymbol, name: compareData.name, bars: compareData.bars } : null),
    [compareData, compareSymbol],
  );

  // Replay is tied to one loaded local snapshot: leaving the symbol/interval,
  // changing adjustment or toggling live mode drops back to the full series.
  useEffect(() => {
    setReplayActive(false);
    setReplayPlaying(false);
    setReplayIndex(null);
  }, [symbol, interval, adjust, liveMode, reloadKey]);

  const replayTotal = data?.bars.length ?? 0;
  const replayAt =
    replayActive && replayIndex != null && replayTotal > 0
      ? Math.min(Math.max(replayIndex, 0), replayTotal - 1)
      : null;
  const visualBars = data
    ? replayAt != null
      ? data.bars.slice(0, replayAt + 1)
      : data.bars
    : [];

  useEffect(() => {
    if (!replayActive || !replayPlaying || replayAt == null || !data) return undefined;
    const lastIndex = data.bars.length - 1;
    if (replayAt >= lastIndex) {
      setReplayPlaying(false);
      return undefined;
    }
    const timer = window.setInterval(() => {
      setReplayIndex((index) => {
        if (index == null) return index;
        const next = index + 1;
        if (next >= lastIndex) {
          setReplayPlaying(false);
          return lastIndex;
        }
        return next;
      });
    }, replayStepMs);
    return () => window.clearInterval(timer);
  }, [replayActive, replayPlaying, replayAt, replayStepMs, data]);

  const startReplay = useCallback(() => {
    if (!data || data.bars.length < 30) {
      setLiveNotice('K 线数量不足，无法回放');
      return;
    }
    if (liveMode) {
      setLiveNotice('回放基于本地快照，请先关闭实时模式');
      return;
    }
    const start = Math.max(20, data.bars.length - 80);
    setReplayActive(true);
    setReplayPlaying(false);
    setReplayIndex(start);
    setActiveTool('cursor');
  }, [data, liveMode]);

  const exitReplay = useCallback(() => {
    setReplayActive(false);
    setReplayPlaying(false);
    setReplayIndex(null);
  }, []);

  const stepReplay = useCallback(() => {
    if (!data) return;
    setReplayPlaying(false);
    setReplayIndex((index) => (index == null ? index : Math.min(data.bars.length - 1, index + 1)));
  }, [data]);

  const setCurrentDrawings = useCallback(
    (next: ChartDrawing[]) => {
      setDrawingStore((prev) => {
        const trimmed = next.slice(-140);
        const copy = { ...prev };
        if (trimmed.length === 0) delete copy[storageKey];
        else copy[storageKey] = trimmed;
        return copy;
      });
    },
    [storageKey],
  );

  const consumeTool = useCallback(() => setActiveTool('cursor'), []);
  const meta = data?.meta;
  const isDaily = interval === '1D';

  const toolbar = useMemo(
    () => (
      <div className="draw-toolbar" role="toolbar" aria-label="画图工具">
        {TOOL_ITEMS.map((tool) => (
          <button
            key={tool.key}
            className={`draw-tool-btn ${activeTool === tool.key ? 'active' : ''}`}
            title={tool.title}
            aria-label={tool.label}
            aria-pressed={activeTool === tool.key}
            onClick={() => setActiveTool(tool.key)}
          >
            {tool.icon}
          </button>
        ))}
        <span className="draw-tool-sep" />
        <button
          className="draw-tool-btn"
          title="撤销上一笔画线"
          aria-label="撤销画线"
          disabled={drawings.length === 0}
          onClick={() => setCurrentDrawings(drawings.slice(0, -1))}
        >
          <Undo2 size={15} />
        </button>
        <button
          className="draw-tool-btn draw-tool-danger"
          title="清除当前标的与周期的所有画线"
          aria-label="清除全部画线"
          disabled={drawings.length === 0}
          onClick={() => setCurrentDrawings([])}
        >
          <Trash2 size={15} />
        </button>
      </div>
    ),
    [activeTool, drawings, setCurrentDrawings],
  );

  return (
    <div className="chart-panel" data-replay={replayAt != null ? 'on' : 'off'}>
      {data && !error && (
        <>
          {toolbar}
          <TradingChart
            bars={visualBars}
            interval={interval}
            chartStyle={chartStyle}
            scaleMode={scaleMode}
            adjustLabel={meta?.adjustLabel ?? '未复权'}
            compare={comparePayload}
            indicators={indicators}
            prevClose={data.meta.prevClose ?? null}
            expressionLayers={expressionLayers}
            expressionEvaluations={expressionEvaluations}
            replayMode={replayAt != null}
            symbol={symbol}
            name={data.name || fallbackName || null}
            drawings={drawings}
            activeTool={activeTool}
            onDrawingsChange={setCurrentDrawings}
            onToolConsumed={consumeTool}
          />
          <div className={`chart-source-tag ${meta?.quality === 'LIVE' ? 'live' : ''}`} title={meta?.note || ''}>
            <Info size={11} />
            {meta?.sourceTable} · {meta?.barCount ?? data.bars.length} 根 ·{' '}
            {meta?.quality === 'LIVE' ? '实时' : meta?.quality === 'PARTIAL' ? '部分质量' : '只读'}
          </div>
          {!replayActive && (
            <button
              className="replay-launch"
              title="K 线回放：从历史某一根开始逐根播放（仅本地快照，不支持实时模式）"
              onClick={startReplay}
            >
              回放
            </button>
          )}
          {replayAt != null && (
            <div className="replay-bar" role="group" aria-label="K 线回放">
              <span className="replay-label">
                回放 <b>{replayAt + 1}</b> / {replayTotal}
              </span>
              <input
                className="replay-slider"
                type="range"
                min={1}
                max={Math.max(1, replayTotal - 1)}
                value={replayAt}
                aria-label="回放位置"
                onChange={(event) => {
                  setReplayPlaying(false);
                  setReplayIndex(Number(event.target.value));
                }}
              />
              <button
                className="replay-btn replay-step-btn"
                title="前进一根"
                disabled={replayAt >= replayTotal - 1}
                onClick={stepReplay}
              >
                下一根
              </button>
              <button
                className="replay-btn replay-play-btn"
                title={replayPlaying ? '暂停回放' : '开始播放'}
                disabled={replayAt >= replayTotal - 1 && !replayPlaying}
                onClick={() => setReplayPlaying((value) => !value)}
              >
                {replayPlaying ? '暂停' : '播放'}
              </button>
              <select
                className="replay-speed-select"
                value={replayStepMs}
                aria-label="回放速度"
                onChange={(event) => setReplayStepMs(Number(event.target.value))}
              >
                <option value={1000}>慢速 1 根/秒</option>
                <option value={500}>中速 2 根/秒</option>
                <option value={200}>快速 5 根/秒</option>
              </select>
              <button className="replay-btn replay-exit-btn" onClick={exitReplay}>
                退出回放
              </button>
            </div>
          )}
        </>
      )}

      {liveNotice && !loading && (
        <div className="chart-live-note" role="status">
          {liveNotice}
        </div>
      )}

      {compareError && !loading && (
        <div className="chart-live-note chart-compare-note" role="status">
          对比叠加：{compareError}
        </div>
      )}

      {loading && (
        <div className={`chart-loading ${data ? 'overlay' : ''}`}>
          <div className="chart-loader">
            <div className="loader-ring" />
            <div>
              <strong>读取本地行情</strong>
              <span>{symbol} · {INTERVAL_LABELS[interval]}</span>
            </div>
          </div>
        </div>
      )}

      {error && !loading && (
        <div className="chart-error">
          <div className="chart-error-icon">
            <Info size={22} />
          </div>
          <strong>图表暂时无法显示</strong>
          <p>{error}</p>
          <div className="chart-error-actions">
            <button className="btn btn-secondary btn-small" onClick={() => setReloadKey((k) => k + 1)}>
              <RefreshCw size={13} /> 重试
            </button>
            {!isDaily && (
              <button className="btn btn-primary btn-small" onClick={() => onIntervalChange('1D')}>
                <RotateCcw size={13} /> 切换到日线
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
