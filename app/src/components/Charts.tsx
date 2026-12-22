import { useId, useMemo } from 'react';

export function Sparkline({
  values,
  width = 56,
  height = 22,
  color,
}: {
  values: number[];
  width?: number;
  height?: number;
  color?: string;
}) {
  const clean = values.filter((v) => Number.isFinite(v));
  if (clean.length < 2) return <span className="spark-empty" style={{ width, height }} />;
  const min = Math.min(...clean);
  const max = Math.max(...clean);
  const range = max - min || 1;
  const pad = 2;
  const points = clean.map((v, i) => {
    const x = pad + (i / (clean.length - 1)) * (width - pad * 2);
    const y = pad + (1 - (v - min) / range) * (height - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const stroke = color || (clean[clean.length - 1] >= clean[0] ? '#26a69a' : '#ef5350');
  return (
    <svg className="sparkline" width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      <polyline points={points.join(' ')} fill="none" stroke={stroke} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export interface MiniSeries {
  name: string;
  color: string;
  values: Array<number | null>;
  fill?: boolean;
  dashed?: boolean;
}

export function MiniLineChart({
  series,
  labels,
  height = 160,
  formatValue = (v: number) => v.toFixed(2),
  includeZero = false,
  yLabelWidth = 52,
}: {
  series: MiniSeries[];
  labels: string[];
  height?: number;
  formatValue?: (v: number) => string;
  includeZero?: boolean;
  yLabelWidth?: number;
}) {
  const gradientId = useId().replace(/:/g, '');
  const model = useMemo(() => {
    const all: number[] = [];
    for (const s of series) for (const v of s.values) if (v != null && Number.isFinite(v)) all.push(v);
    if (includeZero) all.push(0);
    if (all.length === 0) return null;
    let min = Math.min(...all);
    let max = Math.max(...all);
    if (max - min < 1e-12) {
      max += 1;
      min -= 1;
    }
    const pad = (max - min) * 0.08;
    min -= pad;
    max += pad;
    const n = Math.max(2, ...series.map((s) => s.values.length));
    const W = 1000;
    const H = 200;
    const xOf = (i: number) => (i / (n - 1)) * W;
    const yOf = (v: number) => H - ((v - min) / (max - min)) * H;
    const paths = series.map((s) => {
      let d = '';
      let started = false;
      s.values.forEach((v, i) => {
        if (v == null || !Number.isFinite(v)) {
          started = false;
          return;
        }
        const cmd = started ? 'L' : 'M';
        d += `${cmd}${xOf(i).toFixed(2)},${yOf(v).toFixed(2)} `;
        started = true;
      });
      const validIdx = s.values.map((v, i) => (v != null && Number.isFinite(v) ? i : -1)).filter((i) => i >= 0);
      let area = '';
      if (s.fill && validIdx.length > 1) {
        const first = validIdx[0];
        const last = validIdx[validIdx.length - 1];
        // Build area from contiguous runs so missing values do not create spans.
        let runStart: number | null = null;
        for (let i = 0; i <= s.values.length; i += 1) {
          const valid = i < s.values.length && s.values[i] != null && Number.isFinite(s.values[i] as number);
          if (valid && runStart == null) runStart = i;
          if (!valid && runStart != null) {
            const end = i - 1;
            if (end > runStart) {
              let seg = `M${xOf(runStart).toFixed(2)},${H} `;
              for (let p = runStart; p <= end; p += 1) seg += `L${xOf(p).toFixed(2)},${yOf(s.values[p] as number).toFixed(2)} `;
              seg += `L${xOf(end).toFixed(2)},${H} Z`;
              area += seg + ' ';
            }
            runStart = null;
          }
        }
        if (runStart != null && last > runStart) {
          let seg = `M${xOf(runStart).toFixed(2)},${H} `;
          for (let p = runStart; p <= last; p += 1) seg += `L${xOf(p).toFixed(2)},${yOf(s.values[p] as number).toFixed(2)} `;
          seg += `L${xOf(last).toFixed(2)},${H} Z`;
          area += seg;
        }
        if (validIdx.length) area = area || `M0,${H} L${W},${H} Z`;
      }
      return { ...s, d: d.trim(), area };
    });
    return { min, max, paths, yOf, H, xOf, n };
  }, [series, includeZero]);

  const xLabels = useMemo(() => {
    if (!labels.length) return [];
    const idx = [0, Math.floor((labels.length - 1) / 2), labels.length - 1];
    return Array.from(new Set(idx)).map((i) => labels[i]);
  }, [labels]);

  if (!model) {
    return <div className="mini-chart-empty" style={{ height }}>暂无可视化数据</div>;
  }

  const zeroInRange = model.min < 0 && model.max > 0;
  return (
    <div className="mini-chart" style={{ height }}>
      <div className="mini-chart-plot" style={{ left: yLabelWidth, right: 10, top: 8, bottom: 22 }}>
        <svg viewBox="0 0 1000 200" preserveAspectRatio="none" aria-hidden="true">
          <defs>
            {model.paths.map((s, idx) =>
              s.fill ? (
                <linearGradient key={idx} id={`${gradientId}-${idx}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={s.color} stopOpacity="0.24" />
                  <stop offset="100%" stopColor={s.color} stopOpacity="0.01" />
                </linearGradient>
              ) : null,
            )}
          </defs>
          {[0, 0.5, 1].map((f) => (
            <line key={f} x1="0" x2="1000" y1={f * 200} y2={f * 200} stroke="rgba(120,130,155,0.16)" strokeWidth="1" vectorEffect="non-scaling-stroke" />
          ))}
          {zeroInRange && (
            <line x1="0" x2="1000" y1={model.yOf(0)} y2={model.yOf(0)} stroke="rgba(160,170,190,0.3)" strokeDasharray="4 4" strokeWidth="1" vectorEffect="non-scaling-stroke" />
          )}
          {model.paths.map((s, idx) =>
            s.fill && s.area ? <path key={`a${idx}`} d={s.area} fill={`url(#${gradientId}-${idx})`} /> : null,
          )}
          {model.paths.map((s, idx) => (
            <path
              key={`l${idx}`}
              d={s.d}
              fill="none"
              stroke={s.color}
              strokeWidth="1.7"
              strokeLinejoin="round"
              strokeLinecap="round"
              strokeDasharray={s.dashed ? '6 5' : undefined}
              vectorEffect="non-scaling-stroke"
            />
          ))}
        </svg>
        <div className="mini-y-labels" style={{ left: -yLabelWidth - 4 }}>
          <span>{formatValue(model.max)}</span>
          <span>{formatValue((model.max + model.min) / 2)}</span>
          <span>{formatValue(model.min)}</span>
        </div>
        <div className="mini-x-labels">
          {xLabels.map((l, i) => (
            <span key={`${l}-${i}`}>{l}</span>
          ))}
        </div>
      </div>
    </div>
  );
}

export function QuantileBars({
  items,
  formatValue = (v: number) => v.toFixed(2),
}: {
  items: { label: string; value: number | null; count?: number | null }[];
  formatValue?: (v: number) => string;
}) {
  const finite = items.map((i) => i.value).filter((v): v is number => v != null && Number.isFinite(v));
  const maxAbs = Math.max(...finite.map((v) => Math.abs(v)), 1e-9);
  const zeroX = 50;
  return (
    <div className="quantile-bars">
      {items.map((item) => {
        const value = item.value;
        const width = value == null ? 0 : Math.max(1.5, (Math.abs(value) / maxAbs) * 46);
        const left = value != null && value < 0 ? zeroX - width : zeroX;
        const positive = (value ?? 0) >= 0;
        return (
          <div className="quantile-row" key={item.label}>
            <span className="quantile-label">{item.label}</span>
            <div className="quantile-track">
              <span className="quantile-zero" />
              <span
                className={`quantile-bar ${positive ? 'positive' : 'negative'}`}
                style={{ left: `${left}%`, width: `${width}%` }}
              />
            </div>
            <span className={`quantile-value ${positive ? 'up' : 'down'}`}>{value == null ? '—' : formatValue(value)}</span>
          </div>
        );
      })}
    </div>
  );
}
