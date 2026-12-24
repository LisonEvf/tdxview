import type { BackfillRunSummary, BackfillStatus, IngestRunSummary, IngestStatus } from '../types';

export const INGEST_PHASE_LABEL: Record<string, string> = {
  idle: '尚未运行',
  probing: '探测最新收盘日…',
  universe: '读取股票列表…',
  daily: '写入日线…',
  minutes: '写入分钟线…',
  quotes: '写入收盘报价…',
  writing: '写入 Parquet…',
  done: '已落库',
  skipped: '无需落库',
  error: '落库失败',
};

export function ingestPhaseLabel(phase: string | null | undefined): string {
  if (!phase) return INGEST_PHASE_LABEL.idle;
  return INGEST_PHASE_LABEL[phase] || phase;
}

export function ingestProgressText(status: IngestStatus | null): string {
  if (!status) return '读取落库状态…';
  if (status.running) {
    const label = ingestPhaseLabel(status.phase);
    const { done, total } = status.progress || { done: 0, total: 0 };
    return total > 0 ? `${label} ${done}/${total}` : label;
  }
  if (status.error) return `落库失败：${status.error}`;
  return status.message || ingestPhaseLabel(status.phase);
}

export function ingestIsRunning(status: IngestStatus | null): boolean {
  return Boolean(status?.running);
}

export function summarizeIngestRun(run: IngestRunSummary | null | undefined): string {
  if (!run) return '还没有运行记录';
  const stamp = (run.finishedAt || run.startedAt || '').replace('T', ' ').slice(0, 19);
  const target = run.targetDate || '最新收盘日';
  if (run.status === 'done') {
    const counts = run.counts || {};
    const daily = typeof counts.daily === 'number' ? counts.daily : 0;
    const minutes = typeof counts.minuteRows === 'number' ? counts.minuteRows : 0;
    const quotes = typeof counts.quotes === 'number' ? counts.quotes : 0;
    return `${stamp} · ${target} 已落库：日线 ${daily} / 分钟 ${minutes} / 快照 ${quotes}`;
  }
  if (run.status === 'skipped') return `${stamp} · ${run.message || '无需落库'}`;
  return `${stamp} · ${run.error || run.message || '落库失败'}`;
}

export const BACKFILL_PHASE_LABEL: Record<string, string> = {
  idle: '尚未回补',
  planning: '探测交易日历…',
  daily: '回补日线…',
  minute: '回补分钟线…',
  writing: '写入 Parquet…',
  done: '回补完成',
  skipped: '无需回补',
  error: '回补失败',
  cancelled: '已停止',
};

export function backfillPhaseLabel(phase: string | null | undefined): string {
  if (!phase) return BACKFILL_PHASE_LABEL.idle;
  return BACKFILL_PHASE_LABEL[phase] || phase;
}

export function backfillProgressText(status: BackfillStatus | null): string {
  if (!status) return '读取回补状态…';
  if (status.running) {
    const label = backfillPhaseLabel(status.phase);
    const { done, total, currentDate } = status.progress || { done: 0, total: 0 };
    const counts = total > 0 ? ` ${done}/${total}` : '';
    const day = currentDate ? ` · ${currentDate}` : '';
    return `${label}${counts}${day}`;
  }
  if (status.error) return `回补失败：${status.error}`;
  return status.message || backfillPhaseLabel(status.phase);
}

export function summarizeBackfillRun(run: BackfillRunSummary | null | undefined): string {
  if (!run) return '还没有回补记录';
  const stamp = (run.finishedAt || run.startedAt || '').replace('T', ' ').slice(0, 19);
  const range = `${run.start || '—'} → ${run.end || '—'}`;
  if (run.status === 'done') {
    const counts = run.counts || {};
    const daily = typeof counts.dailyRows === 'number' ? counts.dailyRows : 0;
    const minutes = typeof counts.minuteRows === 'number' ? counts.minuteRows : 0;
    return `${stamp} · ${range} 回补完成：日线 ${daily} 行 / 分钟 ${minutes} 行`;
  }
  if (run.status === 'skipped') return `${stamp} · ${range} · ${run.message || '没有缺失数据'}`;
  if (run.status === 'cancelled') return `${stamp} · ${range} · ${run.message || '已停止'}`;
  return `${stamp} · ${range} · ${run.error || run.message || '回补失败'}`;
}
