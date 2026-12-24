import { useEffect, useMemo, useState } from 'react';
import { CalendarRange, History, Play, Square, TriangleAlert } from 'lucide-react';
import type { BackfillStatus, Health } from '../types';
import { backfillProgressText, summarizeBackfillRun } from '../lib/ingest';

interface BackfillPanelProps {
  health: Health | null;
  favorites: string[];
}

const MIN_DATE = '2014-01-01';

function pad(value: number): string {
  return String(value).padStart(2, '0');
}

function isoDate(value: Date): string {
  return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}`;
}

function parseIso(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const parsed = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function addDays(value: string, delta: number): string {
  const parsed = parseIso(value);
  if (!parsed) return value;
  parsed.setDate(parsed.getDate() + delta);
  return isoDate(parsed);
}

function addMonths(value: string, delta: number): string {
  const parsed = parseIso(value);
  if (!parsed) return value;
  parsed.setMonth(parsed.getMonth() + delta);
  return isoDate(parsed);
}

/** Default end: today after the close; before 15:30 on a weekday use yesterday. */
function defaultEnd(): string {
  const now = new Date();
  const minutes = now.getHours() * 60 + now.getMinutes();
  const weekday = now.getDay() >= 1 && now.getDay() <= 5;
  if (weekday && minutes < 15 * 60 + 30) {
    now.setDate(now.getDate() - 1);
  }
  return isoDate(now);
}

function countWeekdays(start: string, end: string): number {
  const a = parseIso(start);
  const b = parseIso(end);
  if (!a || !b || a > b) return 0;
  let count = 0;
  const cursor = new Date(a);
  while (cursor <= b) {
    const day = cursor.getDay();
    if (day !== 0 && day !== 6) count += 1;
    cursor.setDate(cursor.getDate() + 1);
  }
  return count;
}

function formatDuration(seconds: number): string {
  if (seconds < 60) return `${Math.max(1, Math.round(seconds))} 秒`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} 分钟`;
  return `${(seconds / 3600).toFixed(1)} 小时`;
}

export function BackfillPanel({ health, favorites }: BackfillPanelProps) {
  const [status, setStatus] = useState<BackfillStatus | null>(null);
  const [start, setStart] = useState<string>(() => {
    const end = defaultEnd();
    const asOf = health?.asOf && /^\d{4}-\d{2}-\d{2}$/.test(health.asOf) ? health.asOf : null;
    if (asOf) {
      const next = addDays(asOf, 1);
      return next <= end ? next : end;
    }
    return addDays(end, -90);
  });
  const [end, setEnd] = useState<string>(() => defaultEnd());
  const [daily, setDaily] = useState(true);
  const [minute, setMinute] = useState(false);
  const [scope, setScope] = useState<'all' | 'selected'>('all');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    const load = () => {
      window.tdxview
        .request<BackfillStatus>('backfill_status')
        .then((next) => {
          if (!alive) return;
          setStatus(next);
          timer = window.setTimeout(load, next.running ? 1000 : 5000);
        })
        .catch((err) => {
          if (!alive) return;
          setError(err instanceof Error ? err.message : String(err));
          timer = window.setTimeout(load, 8000);
        });
    };
    load();
    return () => {
      alive = false;
      if (timer) window.clearTimeout(timer);
    };
  }, [reloadKey]);

  const limitsMin = status?.limits?.minDate || MIN_DATE;
  const today = isoDate(new Date());
  const selectedFavorites = favorites;
  const symbolCountEstimate =
    scope === 'selected'
      ? selectedFavorites.length
      : health?.dailySymbols || health?.universeCount || 5600;
  const weekdays = useMemo(() => countWeekdays(start, end), [start, end]);
  const minuteRequests = weekdays * symbolCountEstimate;
  const minuteEstimateSeconds = minuteRequests * 0.03;
  const rangeInvalid = !parseIso(start) || !parseIso(end) || start > end || start < limitsMin || end > today;
  const running = Boolean(status?.running);

  const applyPreset = (preset: '1m' | '3m' | '1y' | 'all' | 'asof') => {
    if (preset === 'all') {
      setStart(limitsMin);
      return;
    }
    if (preset === 'asof') {
      const asOf = health?.asOf && /^\d{4}-\d{2}-\d{2}$/.test(health.asOf) ? health.asOf : null;
      if (asOf) {
        const next = addDays(asOf, 1);
        setStart(next <= end ? next : end);
      }
      return;
    }
    const months = preset === '1m' ? 1 : preset === '3m' ? 3 : 12;
    const candidate = addMonths(end, -months);
    setStart(candidate < limitsMin ? limitsMin : candidate);
  };

  const startBackfill = async () => {
    if (busy || running) return;
    if (rangeInvalid) {
      setError(`请检查回补范围：起始日期需 >= ${limitsMin}，且开始不晚于结束、结束不晚于今天。`);
      return;
    }
    if (!daily && !minute) {
      setError('至少选择一种回补数据类型：日线或分钟线');
      return;
    }
    if (scope === 'selected' && selectedFavorites.length === 0) {
      setError('自选列表为空：请先加入自选，或选择「全市场 A 股」');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const payload: Record<string, unknown> = { start, end, datasets: [daily ? 'daily' : '', minute ? 'minute' : ''].filter(Boolean) };
      if (scope === 'selected') payload.symbols = selectedFavorites;
      const response = await window.tdxview.request<BackfillStatus>('backfill_start', payload);
      setStatus(response);
      setReloadKey((key) => key + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const cancelBackfill = async () => {
    try {
      const response = await window.tdxview.request<BackfillStatus>('backfill_cancel', {});
      setStatus(response);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const progress = status?.progress || { done: 0, total: 0 };
  const percent = running && progress.total > 0 ? Math.max(0, Math.min(100, (progress.done / progress.total) * 100)) : 0;

  return (
    <div className="backfill-panel">
      <div className="backfill-range-row">
        <label className="backfill-field">
          <span>开始日期</span>
          <input
            type="date"
            data-backfill-start="1"
            min={limitsMin}
            max={end}
            value={start}
            onChange={(event) => setStart(event.target.value)}
            disabled={running}
          />
        </label>
        <span className="backfill-range-arrow">→</span>
        <label className="backfill-field">
          <span>结束日期</span>
          <input
            type="date"
            data-backfill-end="1"
            min={start}
            max={today}
            value={end}
            onChange={(event) => setEnd(event.target.value)}
            disabled={running}
          />
        </label>
        <div className="backfill-presets">
          <button type="button" className="backfill-preset" onClick={() => applyPreset('1m')} disabled={running}>近 1 月</button>
          <button type="button" className="backfill-preset" onClick={() => applyPreset('3m')} disabled={running}>近 3 月</button>
          <button type="button" className="backfill-preset" onClick={() => applyPreset('1y')} disabled={running}>近 1 年</button>
          <button type="button" className="backfill-preset" onClick={() => applyPreset('all')} disabled={running}>全部</button>
          {health?.asOf ? (
            <button type="button" className="backfill-preset" onClick={() => applyPreset('asof')} disabled={running} title={`从 asOf ${health.asOf} 的次日开始`}>
              asOf 之后
            </button>
          ) : null}
        </div>
      </div>

      <div className="backfill-options-row">
        <div className="backfill-checks">
          <label className="backfill-check">
            <input
              type="checkbox"
              data-backfill-daily="1"
              checked={daily}
              disabled={running}
              onChange={(event) => {
                const checked = event.target.checked;
                setDaily(checked);
                if (!checked) setMinute(false);
              }}
            />
            <span>
              <strong>日线</strong>
              <small>约 5,500 只股票的历史日线，含缺失交易日历与新增标的</small>
            </span>
          </label>
          <label className="backfill-check">
            <input
              type="checkbox"
              data-backfill-minute="1"
              checked={minute}
              disabled={running}
              onChange={(event) => {
                const checked = event.target.checked;
                setMinute(checked);
                if (checked) setDaily(true);
              }}
            />
            <span>
              <strong>分钟线（较慢）</strong>
              <small>逐标的逐交易日取分时，240 点/日；大范围会耗时很长</small>
            </span>
          </label>
        </div>
        <label className="backfill-field backfill-scope">
          <span>标的范围</span>
          <select
            data-backfill-scope="1"
            value={scope}
            disabled={running}
            onChange={(event) => setScope(event.target.value === 'selected' ? 'selected' : 'all')}
          >
            <option value="all">全市场 A 股</option>
            <option value="selected" disabled={selectedFavorites.length === 0}>
              仅当前自选（{selectedFavorites.length} 只）
            </option>
          </select>
        </label>
      </div>

      <div className="backfill-estimate">
        <CalendarRange size={13} />
        <span>
          范围 {start || '—'} → {end || '—'}：约 <b>{weekdays}</b> 个工作日 · 约 <b>{symbolCountEstimate.toLocaleString('zh-CN')}</b> 只标的
          {minute ? (
            <>
              ；分钟线约 <b>{minuteRequests.toLocaleString('zh-CN')}</b> 次请求，粗估 ≥{' '}
              <b>{formatDuration(minuteEstimateSeconds)}</b>
            </>
          ) : (
            <>；日线每个标的两条历史日线请求（未复权 + 前复权）</>
          )}
        </span>
      </div>

      {minute && minuteRequests > 5000 ? (
        <div className="backfill-warning">
          <TriangleAlert size={13} />
          <span>
            分钟线范围较大：逐标的逐日请求可能耗时数小时并受上游限流影响。建议缩小日期、改用「仅当前自选」，或先只回补日线。
          </span>
        </div>
      ) : null}

      <div className="backfill-notes">
        <span>· 只补缺失：已有数据的交易日会跳过，不覆盖、不重复写。</span>
        <span>· 回补日线后，若最新回补日比现有行情更新，会额外生成由日线推导的收盘快照（标记 DERIVED_EOD），让榜单/搜索沿用最新收盘。</span>
        <span>· 历史简单报价无法回补；回补完成后自动重建 DuckDB 视图并刷新 asOf。</span>
      </div>

      {error ? <div className="backfill-error">{error}</div> : null}

      <div className="backfill-status" data-backfill-phase={status?.phase || ''} data-backfill-running={running ? '1' : '0'}>
        <div className="backfill-status-row">
          {running ? <span className="loader-ring small" /> : <History size={14} />}
          <strong>{backfillProgressText(status)}</strong>
          {status?.phase === 'cancelled' ? <span className="backfill-cancelled-tag">已停止</span> : null}
        </div>
        {running ? (
          <>
            <div className="empty-history-progress" aria-label="回补进度">
              <span style={{ width: `${percent}%` }} />
            </div>
            <small>
              {status?.job ? `${status.job.start} → ${status.job.end} · ${status.job.datasets.join(' + ')}` : ''}
              {status?.cancelling ? ' · 正在停止，已写入的分区会保留' : ''}
            </small>
          </>
        ) : (
          <small>{summarizeBackfillRun(status?.lastRun)}</small>
        )}
      </div>

      <div className="backfill-actions">
        <button
          type="button"
          className="btn btn-primary btn-small"
          data-backfill-start-button="1"
          disabled={busy || running || rangeInvalid || (!daily && !minute)}
          onClick={() => void startBackfill()}
          title="开始历史回补（会出站连接 TDX 上游并写入本地仓库）"
        >
          <Play size={13} /> {running ? '回补进行中…' : '开始回补'}
        </button>
        {running ? (
          <button
            type="button"
            className="btn btn-secondary btn-small"
            data-backfill-cancel-button="1"
            disabled={Boolean(status?.cancelling)}
            onClick={() => void cancelBackfill()}
          >
            <Square size={11} /> {status?.cancelling ? '正在停止…' : '停止回补'}
          </button>
        ) : null}
        <small>
          {daily && minute
            ? '范围会写 md.bar + md.intraday_minute；分钟线按日逐个写入。'
            : daily
              ? '只写 md.bar（及缺失日历/标的、必要时推导最新收盘快照）。'
              : '只写 md.intraday_minute。'}
        </small>
      </div>
    </div>
  );
}
