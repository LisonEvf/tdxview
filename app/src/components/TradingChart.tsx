import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import {
  AreaSeries,
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  LineType,
  PriceScaleMode,
  createChart,
  createSeriesMarkers,
  createTextWatermark,
} from 'lightweight-charts';
import type {
  Bar,
  ChartScaleMode,
  ChartStyle,
  ExpressionEvaluation,
  ExpressionEvaluationState,
  ExpressionLayer,
  Interval,
} from '../types';
import type { IndicatorState } from '../lib/indicators';
import {
  atr,
  bollinger,
  ema,
  kdj,
  macd,
  rsi,
  sma,
  vwap,
  type Series,
} from '../lib/indicators';
import {
  fmtCompact,
  fmtNumber,
  fmtPct,
  fmtPrice,
  fmtVolume,
  formatFullTime,
  formatTimeLabel,
  fmtChange,
  signClass,
  INTERVAL_LABELS,
} from '../lib/format';
import {
  DRAWING_COLORS,
  FIB_LEVELS,
  makeDrawing,
  type ChartDrawing,
  type DrawPoint,
  type DrawingTool,
} from '../lib/drawings';

interface LegendSeriesDefinition {
  id: string;
  label: string;
  color: string;
}

interface HoverState {
  bar: Bar | null;
  prevClose: number | null;
  overlays: Record<string, number | null>;
}

interface TradingChartProps {
  bars: Bar[];
  interval: Interval;
  chartStyle: ChartStyle;
  scaleMode: ChartScaleMode;
  adjustLabel: string;
  compare: { symbol: string; name: string | null; bars: Bar[] } | null;
  indicators: IndicatorState;
  prevClose?: number | null;
  expressionLayers: ExpressionLayer[];
  expressionEvaluations: Record<string, ExpressionEvaluationState>;
  replayMode?: boolean;
  symbol: string;
  name: string | null;
  drawings: ChartDrawing[];
  activeTool: DrawingTool;
  onDrawingsChange: (next: ChartDrawing[]) => void;
  onToolConsumed: () => void;
}

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function chartTimeToKey(time: unknown): string {
  if (typeof time === 'string') return time;
  if (typeof time === 'number') return String(time);
  if (time && typeof time === 'object') {
    const t = time as { year?: number; month?: number; day?: number };
    if (t.year != null && t.month != null && t.day != null) {
      return `${t.year}-${pad2(t.month)}-${pad2(t.day)}`;
    }
  }
  return String(time);
}

function chartTimeToDisplay(time: unknown): string {
  if (typeof time === 'string') return time;
  if (typeof time === 'number') return formatFullTime(time);
  if (time && typeof time === 'object') {
    const t = time as { year?: number; month?: number; day?: number };
    if (t.year != null && t.month != null && t.day != null) {
      return `${t.year}-${pad2(t.month)}-${pad2(t.day)}`;
    }
  }
  return String(time);
}

function isIntraday(interval: Interval): boolean {
  return interval === 'intraday' || interval === '1m' || interval === '5m' || interval === '15m' || interval === '30m' || interval === '1h';
}

const INTRADAY_SLOTS = 240;

/**
 * A-share intraday has a fixed 240-minute axis: 09:30–11:29 and 13:00–14:59.
 * The live tick-chart endpoint only returns points up to "now"; pad the time
 * axis with Lightweight Charts whitespace points so the line does not stretch
 * a partial morning over the whole plot.  These points carry no price and are
 * not part of `bars`, so indicators/crosshair/expression indexing stay intact.
 */
function intradayWhitespace(bars: Bar[]): { time: number }[] {
  if (bars.length === 0) return [];
  const firstTime = Number(bars[0].time);
  const wall = bars[0].wallTime || '';
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(wall);
  let year: number;
  let month: number;
  let day: number;
  if (match) {
    year = Number(match[1]);
    month = Number(match[2]);
    day = Number(match[3]);
  } else if (Number.isFinite(firstTime)) {
    const d = new Date(firstTime * 1000);
    year = d.getUTCFullYear();
    month = d.getUTCMonth() + 1;
    day = d.getUTCDate();
  } else {
    return [];
  }
  const used = new Set(bars.map((bar) => Number(bar.time)));
  const extra: { time: number }[] = [];
  for (const [startMinute, count] of [[9 * 60 + 30, 120], [13 * 60, 120]] as const) {
    for (let offset = 0; offset < count; offset += 1) {
      const time = Math.floor(Date.UTC(year, month - 1, day, 0, startMinute + offset) / 1000);
      if (!used.has(time)) extra.push({ time });
    }
  }
  return extra;
}

function valueData(times: any[], values: Series): any[] {
  return times.map((time, i) => {
    const v = values[i];
    return v != null && Number.isFinite(v) ? { time, value: v } : { time };
  });
}

function lastFinite(values: Series): number | null {
  for (let i = values.length - 1; i >= 0; i -= 1) {
    const v = values[i];
    if (v != null && Number.isFinite(v)) return v;
  }
  return null;
}

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

function priceScaleModeFor(mode: ChartScaleMode): PriceScaleMode {
  if (mode === 'log') return PriceScaleMode.Logarithmic;
  if (mode === 'percent') return PriceScaleMode.Percentage;
  return PriceScaleMode.Normal;
}

const EXPR_MODE_LABELS: Record<ExpressionLayer['display'], string> = {
  curve: '曲线',
  points: '触发点',
  range: '触发区间',
};

const DRAWING_TYPE_LABELS: Record<ChartDrawing['type'], string> = {
  trend: '趋势线',
  hline: '水平线',
  vline: '垂直线',
  rect: '矩形',
  text: '文本',
  fib: '斐波那契',
  measure: '测量',
};

function isCurrentEvaluation(
  data: ExpressionEvaluation | null | undefined,
  layer: ExpressionLayer,
  symbol: string,
  interval: Interval,
): data is ExpressionEvaluation {
  return Boolean(data && data.symbol === symbol && data.interval === interval && data.expression === layer.expression);
}

export function TradingChart({
  bars,
  interval,
  chartStyle,
  scaleMode,
  adjustLabel,
  compare,
  indicators,
  prevClose = null,
  expressionLayers,
  expressionEvaluations,
  replayMode = false,
  symbol,
  name,
  drawings,
  activeTool,
  onDrawingsChange,
  onToolConsumed,
}: TradingChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mountRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<any>(null);
  const mainSeriesRef = useRef<any>(null);
  const legendSeriesRef = useRef<Map<string, any>>(new Map());
  const lastOverlayValuesRef = useRef<Record<string, number | null>>({});
  const barIndexRef = useRef<Map<string, number>>(new Map());
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [legendItems, setLegendItems] = useState<LegendSeriesDefinition[]>([]);
  const [hover, setHover] = useState<HoverState>({ bar: null, prevClose: null, overlays: {} });
  const [pending, setPending] = useState<DrawPoint | null>(null);
  const [cursorPoint, setCursorPoint] = useState<DrawPoint | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editingTextId, setEditingTextId] = useState<string | null>(null);
  const [, setViewVersion] = useState(0);
  const intraday = isIntraday(interval);
  const scaleModeRef = useRef(scaleMode);
  scaleModeRef.current = scaleMode;

  const barIndexMap = useMemo(() => {
    const map = new Map<string, number>();
    bars.forEach((bar, index) => map.set(chartTimeToKey(bar.time), index));
    return map;
  }, [bars]);

  const visibleExpressionLayers = useMemo(
    () => expressionLayers.filter((layer) => layer.visible),
    [expressionLayers],
  );
  const currentExpressionData = useMemo(() => {
    const result: Record<string, ExpressionEvaluation> = {};
    for (const layer of visibleExpressionLayers) {
      const data = expressionEvaluations[layer.id]?.data;
      if (isCurrentEvaluation(data, layer, symbol, interval)) result[layer.id] = data;
    }
    return result;
  }, [visibleExpressionLayers, expressionEvaluations, symbol, interval]);
  const expressionSignature = useMemo(
    () =>
      visibleExpressionLayers
        .map((layer) => {
          const data = currentExpressionData[layer.id];
          return [
            layer.id,
            layer.display,
            layer.color,
            layer.name,
            layer.expression,
            data
              ? `${data.barCount}:${data.values.length}:${data.count}:${data.rangeCount}:${data.lastValue ?? ''}:${data.values[0] ?? ''}`
              : 'pending',
          ].join('~');
        })
        .join('|'),
    [visibleExpressionLayers, currentExpressionData],
  );

  useEffect(() => {
    barIndexRef.current = barIndexMap;
  }, [barIndexMap]);

  // Rebuild the chart when the data set, chart style or indicator set changes.
  useEffect(() => {
    const container = containerRef.current;
    const mount = mountRef.current;
    if (!container || !mount || bars.length === 0) return undefined;

    const width = Math.max(320, container.clientWidth);
    const height = Math.max(260, container.clientHeight);
    let isDark = true;
    void isDark;

    const tickFormatter = (time: unknown, tickType: number): string => {
      if (typeof time === 'number') {
        const d = new Date(time * 1000);
        if (tickType === 3 || tickType === 4) return `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`;
        if (tickType === 0) return String(d.getUTCFullYear());
        return `${d.getUTCMonth() + 1}/${d.getUTCDate()}`;
      }
      const key = chartTimeToKey(time);
      const parts = key.split('-');
      if (parts.length === 3) {
        if (tickType === 0) return parts[0];
        if (tickType === 1) return `${Number(parts[1])}月`;
        if (tickType === 2) return `${Number(parts[1])}/${Number(parts[2])}`;
        return `${Number(parts[1])}/${Number(parts[2])}`;
      }
      return key;
    };

    const chart = createChart(mount, {
      width,
      height,
      layout: {
        background: { type: ColorType.Solid, color: '#10131b' },
        textColor: '#7f879b',
        fontSize: 11,
        fontFamily: "'Segoe UI', 'Microsoft YaHei', sans-serif",
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: 'rgba(39, 44, 58, 0.42)' },
        horzLines: { color: 'rgba(39, 44, 58, 0.42)' },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: 'rgba(141, 153, 181, 0.45)', width: 1, style: LineStyle.Dashed, labelBackgroundColor: '#2962ff' },
        horzLine: { color: 'rgba(141, 153, 181, 0.45)', width: 1, style: LineStyle.Dashed, labelBackgroundColor: '#2962ff' },
      },
      rightPriceScale: {
        borderColor: '#272c3a',
        entireTextOnly: true,
        minimumWidth: 66,
        mode: priceScaleModeFor(scaleModeRef.current),
      },
      timeScale: {
        borderColor: '#272c3a',
        timeVisible: intraday,
        secondsVisible: false,
        rightOffset: 7,
        barSpacing: 7,
        minBarSpacing: 0.35,
        tickMarkFormatter: tickFormatter as any,
      },
      localization: {
        locale: 'zh-CN',
        priceFormatter: (price: number) => (Math.abs(price) >= 1000 ? price.toFixed(2) : price.toFixed(2)),
        timeFormatter: (time: unknown) => chartTimeToDisplay(time),
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
      kineticScroll: { mouse: true, touch: true },
    });
    chartRef.current = chart;
    legendSeriesRef.current = new Map();
    const legendDefinitions: LegendSeriesDefinition[] = [];
    const lastValues: Record<string, number | null> = {};
    const addLegendSeries = (id: string, label: string, color: string, series: any, values: Series) => {
      legendDefinitions.push({ id, label, color });
      legendSeriesRef.current.set(id, series);
      lastValues[id] = lastFinite(values);
    };

    const times: any[] = bars.map((b) => b.time as any);
    const closes = bars.map((b) => b.close);
    let mainSeries: any;
    const displayStyle = interval === 'intraday' ? 'line' : chartStyle;
    const mainLineColor = interval === 'intraday' ? '#dfe8fb' : '#4c8dff';
    const indicatorsForInterval: IndicatorState =
      interval === 'intraday'
        ? (Object.fromEntries(
            Object.entries(indicators).map(([key, config]) => [key, { ...config, enabled: false }]),
          ) as IndicatorState)
        : indicators;

    if (displayStyle === 'line' || displayStyle === 'area') {
      if (displayStyle === 'line') {
        mainSeries = chart.addSeries(
          LineSeries,
          {
            color: mainLineColor,
            lineWidth: 2,
            priceLineColor: 'rgba(76, 141, 255, 0.55)',
            priceLineStyle: LineStyle.Dotted,
            lastValueVisible: true,
            crosshairMarkerRadius: 4,
            crosshairMarkerBorderColor: '#10131b',
            crosshairMarkerBackgroundColor: mainLineColor,
          },
          0,
        );
      } else {
        mainSeries = chart.addSeries(
          AreaSeries,
          {
            lineColor: '#4c8dff',
            lineWidth: 2,
            topColor: 'rgba(76, 141, 255, 0.32)',
            bottomColor: 'rgba(76, 141, 255, 0.015)',
            priceLineColor: 'rgba(76, 141, 255, 0.55)',
            priceLineStyle: LineStyle.Dotted,
            lastValueVisible: true,
            crosshairMarkerRadius: 4,
          },
          0,
        );
      }
      const lineData: any[] = bars.map((b, i) => ({ time: times[i], value: b.close }));
      if (interval === 'intraday') {
        lineData.push(...intradayWhitespace(bars));
        lineData.sort((a, b) => Number(a.time) - Number(b.time));
      }
      mainSeries.setData(lineData);
    } else {
      const hollow = displayStyle === 'hollow';
      mainSeries = chart.addSeries(
        CandlestickSeries,
        {
          upColor: hollow ? 'rgba(239, 83, 80, 0.03)' : '#ef5350',
          downColor: '#26a69a',
          borderVisible: hollow,
          borderUpColor: '#ef5350',
          borderDownColor: '#26a69a',
          wickVisible: true,
          wickUpColor: '#ef5350',
          wickDownColor: '#26a69a',
          priceLineStyle: LineStyle.Dotted,
          priceLineColor: 'rgba(160, 170, 190, 0.5)',
          lastValueVisible: true,
        },
        0,
      );
      mainSeries.setData(
        bars.map((b, i) => ({
          time: times[i],
          open: b.open,
          high: b.high,
          low: b.low,
          close: b.close,
        })),
      );
    }
    mainSeriesRef.current = mainSeries;

    // ---- main-pane overlays ------------------------------------------------
    const addOverlay = (id: string, label: string, color: string, values: Series) => {
      const series = chart.addSeries(
        LineSeries,
        {
          color,
          lineWidth: 1,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
          crosshairMarkerRadius: 2,
        },
        0,
      );
      series.setData(valueData(times, values));
      addLegendSeries(id, label, color, series, values);
    };

    if (interval === 'intraday') {
      const intradayAverages: Series = bars.map((b) => b.average ?? null);
      if (intradayAverages.some((value) => value != null && Number.isFinite(value))) {
        addOverlay('intraday-average', '分时均价', '#f5c84c', intradayAverages);
      }
      if (prevClose != null && Number.isFinite(prevClose)) {
        mainSeries.createPriceLine({
          price: prevClose,
          color: '#8e9db8',
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: '昨收',
        });
      }
    }

    const ma5 = indicatorsForInterval.ma5;
    if (ma5.enabled) addOverlay('ma5', `MA${ma5.params.period}`, '#f5c84c', sma(closes, ma5.params.period));
    const ma10 = indicatorsForInterval.ma10;
    if (ma10.enabled) addOverlay('ma10', `MA${ma10.params.period}`, '#de79cf', sma(closes, ma10.params.period));
    const ma20 = indicatorsForInterval.ma20;
    if (ma20.enabled) addOverlay('ma20', `MA${ma20.params.period}`, '#5aa7ff', sma(closes, ma20.params.period));
    const ma60 = indicatorsForInterval.ma60;
    if (ma60.enabled) addOverlay('ma60', `MA${ma60.params.period}`, '#b18cff', sma(closes, ma60.params.period));
    const ema20 = indicatorsForInterval.ema20;
    if (ema20.enabled) addOverlay('ema20', `EMA${ema20.params.period}`, '#ff9f43', ema(closes, ema20.params.period));
    const bollCfg = indicatorsForInterval.boll20;
    if (bollCfg.enabled) {
      const band = bollinger(closes, bollCfg.params.period, bollCfg.params.stdDev);
      addOverlay('boll-u', 'BOLL U', 'rgba(124, 140, 255, 0.76)', band.upper);
      addOverlay('boll-m', 'BOLL', '#7c8cff', band.middle);
      addOverlay('boll-l', 'BOLL L', 'rgba(124, 140, 255, 0.76)', band.lower);
    }
    if (indicatorsForInterval.vwap.enabled) {
      addOverlay(
        'vwap',
        'VWAP',
        '#ffcf5c',
        vwap(
          times,
          bars.map((b) => b.high),
          bars.map((b) => b.low),
          closes,
          bars.map((b) => b.volume),
        ),
      );
    }

    // ---- secondary panes ---------------------------------------------------
    const stretchFactors: number[] = [];
    if (indicatorsForInterval.volume.enabled) {
      // Volume is painted as a translucent overlay inside the main pane with
      // its own hidden scale.  This is the same approach as TradingView's
      // compact volume histogram and avoids a separate price axis.
      const volumeSeries = chart.addSeries(HistogramSeries, {
        priceScaleId: 'volume',
        priceFormat: { type: 'volume' },
        priceLineVisible: false,
        lastValueVisible: false,
        base: 0,
      }, 0);
      volumeSeries.setData(
        bars.map((b, i) => ({
          time: times[i],
          value: b.volume,
          color: b.close >= b.open ? 'rgba(239, 83, 80, 0.48)' : 'rgba(38, 166, 154, 0.5)',
        })),
      );
      volumeSeries.priceScale().applyOptions({
        scaleMargins: { top: 0.82, bottom: 0 },
        visible: false,
      });
      mainSeries.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.2 } });
    }
    const macdCfg = indicatorsForInterval.macd;
    if (macdCfg.enabled) {
      const pane = chart.addPane();
      const m = macd(closes, macdCfg.params.fast, macdCfg.params.slow, macdCfg.params.signal);
      const histSeries = pane.addSeries(HistogramSeries, {
        priceFormat: { type: 'price', precision: 3, minMove: 0.001 },
        priceLineVisible: false,
        lastValueVisible: false,
      });
      histSeries.setData(
        m.hist.map((v, i) =>
          v == null
            ? { time: times[i] }
            : { time: times[i], value: v, color: v >= 0 ? 'rgba(239, 83, 80, 0.62)' : 'rgba(38, 166, 154, 0.62)' },
        ),
      );
      const difSeries = pane.addSeries(LineSeries, {
        color: '#50b7ff',
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      difSeries.setData(valueData(times, m.dif));
      const deaSeries = pane.addSeries(LineSeries, {
        color: '#ffb454',
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      deaSeries.setData(valueData(times, m.dea));
      addLegendSeries('macd-dif', 'DIF', '#50b7ff', difSeries, m.dif);
      addLegendSeries('macd-dea', 'DEA', '#ffb454', deaSeries, m.dea);
      stretchFactors.push(1.15);
    }
    const rsiCfg = indicatorsForInterval.rsi;
    if (rsiCfg.enabled) {
      const pane = chart.addPane();
      const values = rsi(closes, rsiCfg.params.period);
      const series = pane.addSeries(LineSeries, {
        color: '#c284ff',
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      series.setData(valueData(times, values));
      series.createPriceLine({ price: 70, color: 'rgba(194, 132, 255, 0.28)', lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: '' });
      series.createPriceLine({ price: 30, color: 'rgba(194, 132, 255, 0.28)', lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: '' });
      addLegendSeries('rsi', `RSI${rsiCfg.params.period}`, '#c284ff', series, values);
      stretchFactors.push(1);
    }
    const kdjCfg = indicatorsForInterval.kdj;
    if (kdjCfg.enabled) {
      const pane = chart.addPane();
      const kd = kdj(
        bars.map((b) => b.high),
        bars.map((b) => b.low),
        closes,
        kdjCfg.params.period,
        kdjCfg.params.k,
        kdjCfg.params.d,
      );
      const kSeries = pane.addSeries(LineSeries, { color: '#f5c84c', lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      kSeries.setData(valueData(times, kd.k));
      const dSeries = pane.addSeries(LineSeries, { color: '#58a6ff', lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      dSeries.setData(valueData(times, kd.d));
      const jSeries = pane.addSeries(LineSeries, { color: '#e071c9', lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      jSeries.setData(valueData(times, kd.j));
      addLegendSeries('kdj-k', 'K', '#f5c84c', kSeries, kd.k);
      addLegendSeries('kdj-d', 'D', '#58a6ff', dSeries, kd.d);
      addLegendSeries('kdj-j', 'J', '#e071c9', jSeries, kd.j);
      stretchFactors.push(1);
    }
    const atrCfg = indicatorsForInterval.atr;
    if (atrCfg.enabled) {
      const pane = chart.addPane();
      const values = atr(
        bars.map((b) => b.high),
        bars.map((b) => b.low),
        closes,
        atrCfg.params.period,
      );
      const series = pane.addSeries(LineSeries, {
        color: '#f28e5e',
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      series.setData(valueData(times, values));
      addLegendSeries('atr', `ATR${atrCfg.params.period}`, '#f28e5e', series, values);
      stretchFactors.push(0.92);
    }

    // ---- Qlib expression layers -------------------------------------------
    // Curves get their own pane, trigger points become series markers, and
    // trigger ranges are painted by the SVG overlay in render().
    for (const layer of visibleExpressionLayers) {
      if (layer.display !== 'curve') continue;
      const data = currentExpressionData[layer.id];
      if (!data || data.barCount !== bars.length) continue;
      const pane = chart.addPane();
      const values: Series = data.values;
      const series = pane.addSeries(LineSeries, {
        color: layer.color,
        lineWidth: 2,
        lineType: data.isBoolean ? LineType.WithSteps : LineType.Simple,
        priceLineVisible: false,
        lastValueVisible: true,
        crosshairMarkerVisible: false,
        priceFormat: data.isBoolean
          ? { type: 'price', precision: 0, minMove: 1 }
          : { type: 'price', precision: 4, minMove: 0.0001 },
      });
      series.setData(valueData(times, values));
      const label = layer.name.length > 11 ? `${layer.name.slice(0, 11)}…` : layer.name;
      addLegendSeries(`expr:${layer.id}`, `fx ${label}`, layer.color, series, values);
      stretchFactors.push(1.05);
    }

    const markerEntries: Array<{ idx: number; color: string }> = [];
    for (const layer of visibleExpressionLayers) {
      if (layer.display !== 'points') continue;
      const data = currentExpressionData[layer.id];
      if (!data || data.barCount !== bars.length) continue;
      // A trigger point uses the main candlestick series; cap at the most
      // recent 400 per layer so pathological conditions cannot stall the UI.
      for (const idx of data.triggers.slice(-400)) {
        if (idx >= 0 && idx < bars.length) markerEntries.push({ idx, color: layer.color });
      }
    }
    markerEntries.sort((a, b) => a.idx - b.idx);
    if (markerEntries.length > 0) {
      createSeriesMarkers(
        mainSeries,
        markerEntries.map((entry) => ({
          time: times[entry.idx],
          position: 'belowBar',
          color: entry.color,
          shape: 'circle',
          size: 1,
        })),
      );
    }

    // ---- comparison overlay ------------------------------------------------
    // The compare symbol is plotted as percentage change from the first common
    // bar and lives on its own hidden overlay scale, so it never disturbs the
    // price range of the main series.
    if (compare && compare.symbol !== symbol && compare.bars.length > 0) {
      const compareClose = new Map<string, number>();
      for (const bar of compare.bars) compareClose.set(chartTimeToKey(bar.time), bar.close);
      const firstCommon = times.findIndex((time) => compareClose.has(chartTimeToKey(time)));
      if (firstCommon >= 0) {
        const base = compareClose.get(chartTimeToKey(times[firstCommon])) as number;
        if (base > 0) {
          const compareValues: Series = times.map((time) => {
            const value = compareClose.get(chartTimeToKey(time));
            return value != null && Number.isFinite(value) ? (value / base - 1) * 100 : null;
          });
          const compareSeries = chart.addSeries(
            LineSeries,
            {
              color: '#ffb454',
              lineWidth: 2,
              priceLineVisible: false,
              lastValueVisible: false,
              crosshairMarkerVisible: false,
              priceScaleId: 'compare',
            },
            0,
          );
          compareSeries.setData(valueData(times, compareValues));
          try {
            compareSeries.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.2 }, visible: false });
          } catch {
            /* overlay scale options are best-effort */
          }
          addLegendSeries(
            'compare',
            `对比 ${compare.name || compare.symbol} (%)`,
            '#ffb454',
            compareSeries,
            compareValues,
          );
        }
      }
    }

    // Give the main pane most of the height and keep sub-panes readable.
    const panes = chart.panes();
    panes.forEach((pane, idx) => {
      if (idx === 0) pane.setStretchFactor(5);
      else pane.setStretchFactor(stretchFactors[idx - 1] ?? 1);
    });

    createTextWatermark(panes[0] as any, {
      visible: true,
      horzAlign: 'center',
      vertAlign: 'center',
      lines: [
        {
          text: 'TDXView',
          color: 'rgba(128, 142, 172, 0.045)',
          fontSize: 62,
          fontFamily: "'Segoe UI', 'Microsoft YaHei', sans-serif",
        },
        {
          text: `${name || symbol}  ${symbol}`,
          color: 'rgba(128, 142, 172, 0.05)',
          fontSize: 16,
          fontFamily: "'Segoe UI', 'Microsoft YaHei', sans-serif",
        },
      ],
    });

    lastOverlayValuesRef.current = lastValues;
    setLegendItems(legendDefinitions);

    const visibleBars = intraday ? 150 : Math.min(210, Math.max(80, Math.floor(bars.length * 0.42)));
    if (interval === 'intraday') {
      // Always reserve the full 09:30–11:29 + 13:00–14:59 session.  A live
      // intraday feed only returns points up to "now"; without this the
      // morning's partial line would stretch across the whole plot.
      chart.timeScale().setVisibleLogicalRange({
        from: -0.5,
        to: Math.max(INTRADAY_SLOTS, bars.length) - 0.5,
      });
    } else if (bars.length > visibleBars) {
      chart.timeScale().setVisibleLogicalRange({ from: bars.length - visibleBars, to: bars.length + 3 });
    } else {
      chart.timeScale().fitContent();
    }

    const crosshairHandler = (param: any) => {
      if (!param || !param.point || param.time === undefined) {
        setHover({ bar: null, prevClose: null, overlays: {} });
        return;
      }
      const idx = barIndexRef.current.get(chartTimeToKey(param.time));
      if (idx == null) {
        setHover({ bar: null, prevClose: null, overlays: {} });
        return;
      }
      const bar = bars[idx];
      const prevClose = idx > 0 ? bars[idx - 1].close : bar.open;
      const overlays: Record<string, number | null> = {};
      for (const [id, series] of legendSeriesRef.current.entries()) {
        const data = param.seriesData?.get(series) as { value?: number } | undefined;
        overlays[id] = data && typeof data.value === 'number' && Number.isFinite(data.value) ? data.value : null;
      }
      setHover({ bar, prevClose, overlays });
    };
    chart.subscribeCrosshairMove(crosshairHandler);

    let raf = 0;
    const publishVisibleBars = () => {
      const range = chart.timeScale().getVisibleLogicalRange();
      if (range) {
        mount.dataset.visibleBars = String(Math.round(range.to - range.from + 1));
        mount.dataset.visibleRange = `${range.from.toFixed(1)}..${range.to.toFixed(1)}`;
      }
    };
    const visibleRangeHandler = () => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        publishVisibleBars();
        setViewVersion((v) => v + 1);
      });
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(visibleRangeHandler);
    publishVisibleBars();

    const resizeObserver = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (!rect) return;
      const w = Math.max(320, Math.floor(rect.width));
      const h = Math.max(260, Math.floor(rect.height));
      chart.applyOptions({ width: w, height: h });
      setSize((prev) => (prev.width === w && prev.height === h ? prev : { width: w, height: h }));
      setViewVersion((v) => v + 1);
    });
    resizeObserver.observe(container);
    setSize({ width, height });
    setViewVersion((v) => v + 1);

    return () => {
      resizeObserver.disconnect();
      if (raf) cancelAnimationFrame(raf);
      try {
        chart.unsubscribeCrosshairMove(crosshairHandler);
        chart.timeScale().unsubscribeVisibleLogicalRangeChange(visibleRangeHandler);
      } catch {
        /* chart may already be disposed */
      }
      chart.remove();
      if (chartRef.current === chart) {
        chartRef.current = null;
        mainSeriesRef.current = null;
      }
    };
  }, [bars, chartStyle, indicators, interval, intraday, name, symbol, expressionSignature, prevClose, compare]);

  // Price scale mode (linear / log / percent) is an option on the right
  // price scale; apply it in place so toggling does not reset the viewport.
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    try {
      chart.priceScale('right').applyOptions({ mode: priceScaleModeFor(scaleMode) });
    } catch {
      /* chart may already be disposed */
    }
  }, [scaleMode]);

  // Clear an unfinished two-point drawing when the tool or data changes.
  useEffect(() => {
    setPending(null);
    setCursorPoint(null);
    setHover({ bar: null, prevClose: null, overlays: {} });
    setSelectedId(null);
  }, [activeTool, symbol, interval]);

  // Selection / text editing belong to a single symbol+interval drawing store.
  useEffect(() => {
    setSelectedId(null);
    setEditingTextId(null);
  }, [symbol, interval]);

  // A changed bar array (reload, replay step) invalidates any hovered bar.
  useEffect(() => {
    setHover({ bar: null, prevClose: null, overlays: {} });
  }, [bars]);

  // Replay hides expression layers; also drop object selection so the editor
  // does not float over a historical replay view.
  useEffect(() => {
    if (!replayMode) return;
    setSelectedId(null);
    setEditingTextId(null);
  }, [replayMode]);

  // Drop selection when the object disappears (undo, clear, store reload).
  useEffect(() => {
    if (selectedId && !drawings.some((d) => d.id === selectedId)) setSelectedId(null);
    if (editingTextId && !drawings.some((d) => d.id === editingTextId)) setEditingTextId(null);
  }, [drawings, selectedId, editingTextId]);

  // Cursor object editing: Esc deselects, Delete removes the selected object.
  useEffect(() => {
    if (!selectedId && !editingTextId) return undefined;
    const handler = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      if (event.key === 'Escape') {
        setSelectedId(null);
        setEditingTextId(null);
        return;
      }
      if ((event.key === 'Delete' || event.key === 'Backspace') && selectedId) {
        event.preventDefault();
        onDrawingsChange(drawings.filter((item) => item.id !== selectedId));
        setSelectedId(null);
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [selectedId, editingTextId, drawings, onDrawingsChange]);

  useEffect(() => {
    if (activeTool === 'cursor') return undefined;
    const handler = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      setPending(null);
      setCursorPoint(null);
      onToolConsumed();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [activeTool, onToolConsumed]);

  const eventPoint = (event: ReactPointerEvent<SVGSVGElement>): DrawPoint | null => {
    const container = containerRef.current;
    const chart = chartRef.current;
    const series = mainSeriesRef.current;
    if (!container || !chart || !series) return null;
    const rect = container.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    const logical = chart.timeScale().coordinateToLogical(x);
    const price = series.coordinateToPrice(y);
    if (logical == null || price == null || !Number.isFinite(price)) return null;
    return { logical: Number(logical), price: Number(price) };
  };

  const handleLayerPointerDown = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (activeTool === 'cursor') return;
    const point = eventPoint(event);
    if (!point) return;
    event.preventDefault();
    event.stopPropagation();
    if (activeTool === 'hline' || activeTool === 'vline') {
      onDrawingsChange([...drawings, makeDrawing(activeTool, [point])]);
      onToolConsumed();
      return;
    }
    if (activeTool === 'text') {
      const created = makeDrawing('text', [point], '文本');
      onDrawingsChange([...drawings, created]);
      setSelectedId(created.id);
      setEditingTextId(created.id);
      onToolConsumed();
      return;
    }
    if (!pending) {
      setPending(point);
      setCursorPoint(point);
      return;
    }
    onDrawingsChange([...drawings, makeDrawing(activeTool, [pending, point])]);
    setPending(null);
    setCursorPoint(null);
    onToolConsumed();
  };

  const handleLayerPointerMove = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (!pending) return;
    const point = eventPoint(event);
    if (point) setCursorPoint(point);
  };

  const selectDrawing = (event: ReactPointerEvent<SVGElement>, id: string) => {
    if (activeTool !== 'cursor') return;
    event.preventDefault();
    event.stopPropagation();
    setSelectedId(id);
  };

  const updateDrawing = (id: string, patch: Partial<ChartDrawing>) => {
    onDrawingsChange(drawings.map((item) => (item.id === id ? { ...item, ...patch } : item)));
  };

  const removeSelectedDrawing = () => {
    if (!selectedId) return;
    onDrawingsChange(drawings.filter((item) => item.id !== selectedId));
    setSelectedId(null);
  };

  const convertPoint = (point: DrawPoint): [number, number] | null => {
    const chart = chartRef.current;
    const series = mainSeriesRef.current;
    if (!chart || !series || size.width === 0) return null;
    const x = chart.timeScale().logicalToCoordinate(point.logical);
    const y = series.priceToCoordinate(point.price);
    if (x == null || y == null) return null;
    return [x, y];
  };

  const priceScaleWidth = (() => {
    try {
      return chartRef.current?.priceScale('right')?.width?.() || 64;
    } catch {
      return 64;
    }
  })();
  const plotRight = Math.max(0, size.width - priceScaleWidth);
  const mainPaneHeight = (() => {
    try {
      return chartRef.current?.paneSize(0)?.height || size.height;
    } catch {
      return size.height;
    }
  })();

  const drawDrawing = (drawing: ChartDrawing) => {
    const color = drawing.color;
    const selected = drawing.id === selectedId;
    const hitStroke =
      activeTool === 'cursor'
        ? {
            pointerEvents: 'stroke' as const,
            cursor: 'pointer' as const,
            onPointerDown: (event: ReactPointerEvent<SVGElement>) => selectDrawing(event, drawing.id),
          }
        : { pointerEvents: 'none' as const };
    const hitFill =
      activeTool === 'cursor'
        ? {
            pointerEvents: 'all' as const,
            cursor: 'pointer' as const,
            onPointerDown: (event: ReactPointerEvent<SVGElement>) => selectDrawing(event, drawing.id),
          }
        : { pointerEvents: 'none' as const };
    const anchorDots = (points: Array<[number, number] | null>) => (
      <>
        {points.map((point, index) =>
          point ? (
            <circle
              key={index}
              cx={point[0]}
              cy={point[1]}
              r={selected ? 4 : 2.5}
              fill={selected ? '#ffffff' : '#10131b'}
              stroke={color}
              strokeWidth={1.2}
              pointerEvents="none"
            />
          ) : null,
        )}
      </>
    );

    if (drawing.type === 'hline') {
      const p = drawing.points[0];
      const y = mainSeriesRef.current?.priceToCoordinate?.(p.price);
      if (y == null) return null;
      return (
        <g key={drawing.id}>
          <line x1={0} y1={y} x2={plotRight} y2={y} stroke={color} strokeWidth={selected ? 2 : 1.2} />
          <rect x={Math.max(4, plotRight - 62)} y={y - 15} width={58} height={15} rx={2} fill="#1a2233" stroke="rgba(120,130,155,.4)" />
          <text x={plotRight - 33} y={y - 4} textAnchor="middle" fontSize={10} fill="#c8d2e8">
            {fmtPrice(p.price)}
          </text>
          <line x1={0} y1={y} x2={plotRight} y2={y} stroke="transparent" strokeWidth={10} {...hitStroke} />
        </g>
      );
    }
    if (drawing.type === 'vline') {
      const p = drawing.points[0];
      const x = chartRef.current?.timeScale()?.logicalToCoordinate(p.logical);
      if (x == null) return null;
      return (
        <g key={drawing.id}>
          <line x1={x} y1={0} x2={x} y2={Math.max(10, mainPaneHeight - 5)} stroke={color} strokeWidth={selected ? 2 : 1} strokeDasharray="5 4" />
          <line x1={x} y1={0} x2={x} y2={Math.max(10, mainPaneHeight - 5)} stroke="transparent" strokeWidth={12} {...hitStroke} />
        </g>
      );
    }
    if (drawing.type === 'text') {
      const point = convertPoint(drawing.points[0]);
      if (!point) return null;
      const label = drawing.text || '文本';
      const width = Math.max(26, label.length * 13 + 10);
      return (
        <g key={drawing.id} className="drawing-text">
          <rect x={point[0] - 2} y={point[1] - 16} width={width} height={20} rx={3} fill="rgba(16, 19, 27, 0.6)" stroke={selected ? color : 'transparent'} />
          <text x={point[0] + 2} y={point[1] - 2} fill={color} fontSize={12} fontWeight={600}>{label}</text>
          <rect x={point[0] - 4} y={point[1] - 20} width={width + 4} height={26} fill="transparent" {...hitFill} />
        </g>
      );
    }
    const a = convertPoint(drawing.points[0]);
    const b = convertPoint(drawing.points[1]);
    if (!a || !b) return null;
    if (drawing.type === 'trend') {
      return (
        <g key={drawing.id}>
          <line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke={color} strokeWidth={1.6} strokeLinecap="round" />
          {anchorDots([a, b])}
          <line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke="transparent" strokeWidth={12} {...hitStroke} />
        </g>
      );
    }
    if (drawing.type === 'rect') {
      const x = Math.min(a[0], b[0]);
      const y = Math.min(a[1], b[1]);
      const width = Math.max(1, Math.abs(b[0] - a[0]));
      const height = Math.max(1, Math.abs(b[1] - a[1]));
      return (
        <g key={drawing.id}>
          <rect x={x} y={y} width={width} height={height} fill="rgba(76, 141, 255, 0.11)" stroke={color} strokeWidth={selected ? 2 : 1.2} />
          {anchorDots([a, b])}
          <rect x={x} y={y} width={width} height={height} fill="transparent" {...hitFill} />
        </g>
      );
    }
    if (drawing.type === 'fib') {
      const x1 = Math.min(a[0], b[0]);
      const x2 = Math.max(a[0], b[0]);
      const p1 = drawing.points[0].price;
      const p2 = drawing.points[1].price;
      const series = mainSeriesRef.current;
      return (
        <g key={drawing.id} className="drawing-fib">
          {FIB_LEVELS.map((level) => {
            const price = p2 + (p1 - p2) * level;
            const y = series?.priceToCoordinate ? series.priceToCoordinate(price) : null;
            if (y == null) return null;
            const primary = level === 0.5 || level === 0.618;
            const strong = level === 0 || level === 1;
            return (
              <g key={level}>
                <line
                  className="fib-line"
                  x1={x1}
                  y1={y}
                  x2={Math.max(x2, x1 + 50)}
                  y2={y}
                  stroke={color}
                  strokeOpacity={primary ? 0.95 : 0.55}
                  strokeWidth={primary ? 1.4 : 1}
                  strokeDasharray={strong || primary ? undefined : '4 4'}
                />
                <text className="fib-label" x={x1 + 3} y={y - 3} fontSize={9} fill="#cbd7ee">
                  {`${(level * 100).toFixed(1)}% ${fmtPrice(price)}`}
                </text>
              </g>
            );
          })}
          {anchorDots([a, b])}
          <rect
            x={x1}
            y={Math.min(a[1], b[1])}
            width={Math.max(1, x2 - x1)}
            height={Math.max(1, Math.abs(a[1] - b[1]))}
            fill="transparent"
            {...hitFill}
          />
        </g>
      );
    }
    if (drawing.type === 'measure') {
      const x = Math.min(a[0], b[0]);
      const y = Math.min(a[1], b[1]);
      const width = Math.max(1, Math.abs(b[0] - a[0]));
      const height = Math.max(1, Math.abs(b[1] - a[1]));
      const start = drawing.points[0];
      const end = drawing.points[1];
      const diff = end.price - start.price;
      const pct = start.price !== 0 ? (end.price / start.price - 1) * 100 : 0;
      const bars = Math.abs(Math.round(end.logical) - Math.round(start.logical));
      const tone = diff >= 0 ? '#ef5350' : '#26a69a';
      const label = `${diff >= 0 ? '+' : ''}${diff.toFixed(2)} (${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%) · ${bars} 根`;
      const labelX = Math.min(Math.max(4, x + 4), Math.max(4, plotRight - 220));
      const labelY = Math.max(2, y - 24);
      return (
        <g key={drawing.id}>
          <rect x={x} y={y} width={width} height={height} fill="rgba(76, 141, 255, 0.12)" stroke={color} strokeDasharray="5 4" strokeWidth={1.1} />
          {anchorDots([a, b])}
          <rect x={labelX} y={labelY} width={214} height={18} rx={3} fill="rgba(16, 19, 27, 0.88)" stroke="rgba(120, 130, 155, 0.32)" />
          <text className="measure-label" x={labelX + 5} y={labelY + 12.5} fontSize={10} fill={tone}>{label}</text>
          <rect x={x} y={y} width={width} height={height} fill="transparent" {...hitFill} />
        </g>
      );
    }
    return null;
  };

  const pendingPreview = (() => {
    if (!pending || !cursorPoint || activeTool === 'cursor' || activeTool === 'hline' || activeTool === 'vline') return null;
    const a = convertPoint(pending);
    const b = convertPoint(cursorPoint);
    if (!a || !b) return null;
    if (activeTool === 'trend') {
      return <line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke="#4c8dff" strokeWidth={1.4} strokeDasharray="6 4" />;
    }
    return (
      <rect
        x={Math.min(a[0], b[0])}
        y={Math.min(a[1], b[1])}
        width={Math.abs(b[0] - a[0])}
        height={Math.abs(b[1] - a[1])}
        fill="rgba(76, 141, 255, 0.06)"
        stroke="#4c8dff"
        strokeWidth={1.1}
        strokeDasharray="5 4"
      />
    );
  })();

  const selectedDrawing = selectedId ? drawings.find((drawing) => drawing.id === selectedId) ?? null : null;
  const editingDrawing = editingTextId ? drawings.find((drawing) => drawing.id === editingTextId) ?? null : null;
  const editingAnchor = editingDrawing ? convertPoint(editingDrawing.points[0]) : null;

  const legendBar = hover.bar || bars[bars.length - 1] || null;
  const legendIndex = legendBar ? barIndexMap.get(chartTimeToKey(legendBar.time)) ?? -1 : -1;
  const legendPrevClose =
    hover.bar && hover.prevClose != null
      ? hover.prevClose
      : bars[legendIndex - 1]?.close ?? legendBar?.open ?? null;
  const legendChange =
    legendBar && legendPrevClose != null ? legendBar.close - legendPrevClose : null;
  const legendPct =
    legendBar && legendPrevClose ? ((legendBar.close - legendPrevClose) / legendPrevClose) * 100 : null;
  const legendDir = signClass(legendPct);
  const legendTimeLabel = legendBar ? chartTimeToDisplay(legendBar.time) : '';

  const currentOverlayValue = (id: string): number | null => {
    if (hover.bar) return hover.overlays[id] ?? null;
    return lastOverlayValuesRef.current[id] ?? null;
  };

  // Range layers are painted as translucent vertical bands in the main pane.
  // Convert their logical indices on every render so they stay anchored while
  // the user pans or zooms (viewVersion is bumped by the chart effect).
  const expressionRangeRects: React.ReactNode[] = [];
  if (chartRef.current && visibleExpressionLayers.some((layer) => layer.display === 'range')) {
    let visibleRange: { from: number; to: number } | null = null;
    try {
      visibleRange = chartRef.current.timeScale().getVisibleLogicalRange();
    } catch {
      visibleRange = null;
    }
    if (visibleRange) {
      for (const layer of visibleExpressionLayers) {
        if (layer.display !== 'range') continue;
        const data = currentExpressionData[layer.id];
        if (!data || data.barCount !== bars.length) continue;
        data.ranges.forEach((range, rangeIndex) => {
          const from = Math.max(range.from - 0.5, visibleRange!.from);
          const to = Math.min(range.to + 0.5, visibleRange!.to);
          if (to <= from) return;
          let x1: number | null = null;
          let x2: number | null = null;
          try {
            x1 = chartRef.current.timeScale().logicalToCoordinate(from as any);
            x2 = chartRef.current.timeScale().logicalToCoordinate(to as any);
          } catch {
            return;
          }
          if (x1 == null || x2 == null) return;
          const x = Math.min(x1, x2);
          const width = Math.max(1, Math.abs(x2 - x1));
          expressionRangeRects.push(
            <g key={`expr-range-${layer.id}-${rangeIndex}`}>
              <rect
                className="expr-range-band"
                x={x}
                y={0}
                width={width}
                height={Math.max(0, mainPaneHeight)}
                fill={layer.color}
                fillOpacity={0.13}
                stroke={layer.color}
                strokeOpacity={0.4}
                strokeWidth={1}
              />
              {width >= 72 && (
                <text x={x + 4} y={12} fontSize={9} fill={layer.color} fillOpacity={0.92}>
                  {layer.name.length > 16 ? `${layer.name.slice(0, 16)}…` : layer.name}
                </text>
              )}
            </g>,
          );
        });
      }
    }
  }

  const expressionLegend = replayMode ? [] : visibleExpressionLayers.map((layer) => {
    const state = expressionEvaluations[layer.id];
    const data = currentExpressionData[layer.id] ?? null;
    let summary = '计算中';
    let tone: 'pending' | 'ready' | 'muted' | 'error' = 'pending';
    if (state?.error) {
      summary = '不可用';
      tone = 'error';
    } else if (state?.loading) {
      summary = '计算中';
      tone = 'pending';
    } else if (!data) {
      summary = '等待结果';
      tone = 'pending';
    } else if (layer.display === 'curve') {
      summary = `最新 ${fmtNumber(data.lastValue, Math.abs(data.lastValue ?? 0) < 10 ? 3 : 2)}`;
      tone = 'ready';
    } else if (layer.display === 'points') {
      summary = data.count > 0 ? `${data.count} 个触发点` : '当前区间无触发';
      tone = data.count > 0 ? 'ready' : 'muted';
    } else {
      summary = data.count > 0 ? `${data.count} 个触发点 · ${data.rangeCount} 段区间` : '当前区间无触发';
      tone = data.count > 0 ? 'ready' : 'muted';
    }
    return { layer, data, state, summary, tone };
  });

  return (
    <div
      className="trading-chart"
      ref={containerRef}
      data-scale-mode={scaleMode}
      data-adjust-label={adjustLabel}
      data-compare={compare ? compare.symbol : ''}
    >
      <div className="tv-chart-mount" ref={mountRef} />

      {legendBar && (
        <div className="chart-legend">
          <div className="legend-title-row">
            <span className="legend-symbol">{name || symbol}</span>
            <span className="legend-code">{symbol}</span>
            <span className="legend-dot">·</span>
            <span className="legend-timeframe">{INTERVAL_LABELS[interval]}</span>
            <span className="legend-tag">{adjustLabel}</span>
            {legendTimeLabel && <span className="legend-date">{legendTimeLabel}</span>}
          </div>
          <div className="legend-price-row">
            <span className={`legend-price ${legendDir}`}>{fmtPrice(legendBar.close)}</span>
            <span className={`legend-change ${legendDir}`}>
              {fmtChange(legendChange)} ({fmtPct(legendPct)})
            </span>
          </div>
          <div className="legend-ohlc">
            <span>开 <b>{fmtPrice(legendBar.open)}</b></span>
            <span>高 <b>{fmtPrice(legendBar.high)}</b></span>
            <span>低 <b>{fmtPrice(legendBar.low)}</b></span>
            <span>收 <b>{fmtPrice(legendBar.close)}</b></span>
            <span>量 <b>{fmtVolume(legendBar.volume)}</b></span>
            {legendBar.amount != null && <span>额 <b>{fmtCompact(legendBar.amount)}</b></span>}
          </div>
          {legendItems.length > 0 && (
            <div className="legend-indicators">
              {legendItems.map((item) => {
                const value = currentOverlayValue(item.id);
                return (
                  <span className="legend-indicator" key={item.id}>
                    <i style={{ background: item.color }} />
                    {item.label} <b>{value == null ? '—' : fmtNumber(value, Math.abs(value) < 10 ? 3 : 2)}</b>
                  </span>
                );
              })}
            </div>
          )}
          {expressionLegend.length > 0 && (
            <div className="legend-expressions">
              {expressionLegend.map(({ layer, data, state, summary, tone }) => (
                <span
                  key={layer.id}
                  className={`legend-expr kind-${tone}`}
                  title={[
                    `${layer.name}: ${layer.expression}`,
                    ...(data?.warnings ?? []),
                    ...(state?.error ? [state.error] : []),
                  ].join('\n')}
                >
                  <i style={{ background: layer.color }} />
                  <b>{layer.name}</b>
                  <em>{EXPR_MODE_LABELS[layer.display]}</em>
                  <span className="legend-expr-summary">{summary}</span>
                  {data?.lookahead && <span className="legend-expr-warning">未来引用</span>}
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      <svg
        className={`draw-layer ${activeTool !== 'cursor' ? 'active' : ''}`}
        width={size.width || '100%'}
        height={size.height || '100%'}
        viewBox={size.width > 0 ? `0 0 ${size.width} ${size.height}` : undefined}
        onPointerDown={handleLayerPointerDown}
        onPointerMove={handleLayerPointerMove}
        onPointerLeave={() => {
          if (pending) setCursorPoint(pending);
        }}
        aria-hidden="true"
      >
        {expressionRangeRects}
        {drawings.map((drawing) => drawDrawing(drawing))}
        {pendingPreview}
        {activeTool !== 'cursor' && activeTool !== 'hline' && activeTool !== 'vline' && !pending && (
          <rect x={0} y={0} width={plotRight} height={Math.max(0, mainPaneHeight)} fill="transparent" />
        )}
      </svg>

      {selectedDrawing && activeTool === 'cursor' && (
        <div className="drawing-editor" role="toolbar" aria-label="画线对象编辑">
          <span className="drawing-editor-label">{DRAWING_TYPE_LABELS[selectedDrawing.type]}</span>
          {DRAWING_COLORS.map((swatch) => (
            <button
              key={swatch}
              className={`drawing-color-btn ${selectedDrawing.color === swatch ? 'active' : ''}`}
              style={{ background: swatch }}
              title={`颜色 ${swatch}`}
              aria-label={`画线颜色 ${swatch}`}
              onClick={() => updateDrawing(selectedDrawing.id, { color: swatch })}
            />
          ))}
          {selectedDrawing.type === 'text' && (
            <button
              className="drawing-editor-btn"
              title="编辑文本内容"
              onClick={() => setEditingTextId(selectedDrawing.id)}
            >
              编辑文字
            </button>
          )}
          <button className="drawing-editor-btn drawing-editor-delete" title="删除选中对象（Delete）" onClick={removeSelectedDrawing}>
            删除
          </button>
          <button className="drawing-editor-close" title="取消选择（Esc）" aria-label="取消选择" onClick={() => setSelectedId(null)}>
            ×
          </button>
        </div>
      )}

      {editingDrawing && editingAnchor && (
        <input
          className="drawing-text-input"
          autoFocus
          value={editingDrawing.text ?? ''}
          maxLength={80}
          aria-label="画线文本内容"
          style={{
            left: Math.max(4, Math.min(editingAnchor[0], Math.max(4, size.width - 180))),
            top: Math.max(4, editingAnchor[1] - 28),
          }}
          onChange={(event) => updateDrawing(editingDrawing.id, { text: event.target.value })}
          onKeyDown={(event) => {
            if (event.key === 'Enter' || event.key === 'Escape') {
              event.preventDefault();
              setEditingTextId(null);
            }
          }}
          onBlur={() => setEditingTextId(null)}
        />
      )}

      {activeTool !== 'cursor' && (
        <div className="draw-hint">
          {activeTool === 'hline'
            ? '点击图表放置水平线'
            : activeTool === 'vline'
              ? '点击图表放置垂直线'
              : activeTool === 'text'
                ? '点击图表放置文本，然后输入内容'
                : activeTool === 'measure'
                  ? pending
                    ? '选择第二个锚点完成测量'
                    : '点击第一个锚点开始测量'
                  : activeTool === 'fib'
                    ? pending
                      ? '选择第二个锚点完成斐波那契回撤'
                      : '点击第一个锚点开始斐波那契回撤'
                    : pending
                      ? '选择第二个锚点'
                      : '点击图表放置第一个锚点'}
          <kbd>Esc</kbd> 取消
        </div>
      )}
    </div>
  );
}
