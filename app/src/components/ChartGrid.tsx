import type {
  AdjustType,
  ChartScaleMode,
  ChartStyle,
  ExpressionEvaluationState,
  ExpressionLayer,
  Interval,
} from '../types';
import type { IndicatorState } from '../lib/indicators';
import { ChartPanel } from './ChartPanel';
import { TIMEFRAMES } from './ChartToolbar';

export interface ChartGridProps {
  symbol: string;
  name: string | null;
  /** Four intervals: index 0 is the main chart interval. */
  intervals: Interval[];
  onIntervalChange: (index: number, interval: Interval) => void;
  chartStyle: ChartStyle;
  adjust: AdjustType;
  scaleMode: ChartScaleMode;
  compareSymbol: string | null;
  indicators: IndicatorState;
  expressionLayers: ExpressionLayer[];
  expressionEvaluations: Record<string, ExpressionEvaluationState>;
  liveMode: boolean;
}

/**
 * Four-chart layout: all panes follow the selected symbol and share chart
 * style / indicators / comparison / adjustment settings, but each pane has its
 * own interval.  Expression layers stay bound to the main pane because one
 * layer id has a single evaluation (symbol + interval) at a time.
 */
export function ChartGrid({
  symbol,
  name,
  intervals,
  onIntervalChange,
  chartStyle,
  adjust,
  scaleMode,
  compareSymbol,
  indicators,
  expressionLayers,
  expressionEvaluations,
  liveMode,
}: ChartGridProps) {
  return (
    <div className="chart-grid" data-grid-intervals={intervals.join(',')}>
      {intervals.map((interval, index) => (
        <section
          className="chart-grid-cell"
          key={index}
          data-pane={index}
          data-interval={interval}
          aria-label={`${index === 0 ? '主图' : `图 ${index + 1}`} · ${interval}`}
        >
          <div className="chart-grid-head">
            <span className="chart-grid-label">{index === 0 ? '主图' : `图 ${index + 1}`}</span>
            <span className="chart-grid-symbol">{name || symbol}</span>
            <span className="chart-grid-spacer" />
            <select
              className="pane-interval-select"
              data-pane={index}
              value={interval}
              aria-label={`${index === 0 ? '主图' : `图 ${index + 1}`} 周期`}
              onChange={(event) => onIntervalChange(index, event.target.value as Interval)}
            >
              {TIMEFRAMES.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </div>
          <div className="chart-grid-body">
            <ChartPanel
              symbol={symbol}
              interval={interval}
              chartStyle={chartStyle}
              adjust={adjust}
              scaleMode={scaleMode}
              compareSymbol={compareSymbol}
              indicators={indicators}
              expressionLayers={index === 0 ? expressionLayers : []}
              expressionEvaluations={index === 0 ? expressionEvaluations : {}}
              liveMode={liveMode}
              fallbackName={name}
              onIntervalChange={(next) => onIntervalChange(index, next)}
            />
          </div>
        </section>
      ))}
    </div>
  );
}
