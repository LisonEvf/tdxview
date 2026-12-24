import { Database, HardDriveDownload, Minus, RefreshCw, Settings2, Square, TriangleAlert, X } from 'lucide-react';
import type { Health, IngestStatus } from '../types';
import { ingestPhaseLabel, ingestProgressText } from '../lib/ingest';

interface EmptyHistoryProps {
  health: Health;
  ingest: IngestStatus | null;
  busy: boolean;
  onRun: () => void;
  onRefresh: () => void;
  onOpenSettings: () => void;
  onOpenBackfill: () => void;
}

/**
 * First-run empty state: the local Parquet warehouse has no history yet.
 *
 * Historical research needs a backfilled snapshot; the runtime collector can
 * start from an empty warehouse but only lands one trading day at a time.
 */
export function EmptyHistory({ health, ingest, busy, onRun, onRefresh, onOpenSettings, onOpenBackfill }: EmptyHistoryProps) {
  const running = Boolean(ingest?.running);
  const progress = ingest?.progress || { done: 0, total: 0 };
  const percent = progress.total > 0 ? Math.max(0, Math.min(100, (progress.done / progress.total) * 100)) : 0;
  const enabled = Boolean(ingest?.enabled);
  const phase = running ? ingest?.phase : ingest?.phase === 'idle' || !ingest?.phase ? null : ingest?.phase;
  return (
    <div className="empty-history">
      <div className="empty-topbar">
        <span className="empty-topbar-brand">
          <span className="empty-topbar-mark" aria-hidden="true">T</span>
          <strong>TDXView</strong>
          <em>LOCAL</em>
        </span>
        <div className="window-controls">
          <button type="button" className="window-btn" title="最小化" aria-label="最小化" onClick={() => void window.tdxview.windowControls.minimize()}>
            <Minus size={15} />
          </button>
          <button type="button" className="window-btn" title="最大化或还原" aria-label="最大化或还原" onClick={() => void window.tdxview.windowControls.toggleMaximize()}>
            <Square size={12} />
          </button>
          <button type="button" className="window-btn window-btn-close" title="关闭" aria-label="关闭" onClick={() => void window.tdxview.windowControls.close()}>
            <X size={16} />
          </button>
        </div>
      </div>
      <div className="empty-history-card">
        <div className="empty-history-icon">
          <Database size={22} />
        </div>
        <div className="empty-history-kicker">NO LOCAL PARQUET HISTORY</div>
        <h2>本地还没有历史行情</h2>
        <p className="empty-history-lead">
          TDXView 的图表、因子研究与回测读取本机 Parquet 仓库；这个仓库目前是空的，应用仍可正常启动。
          可以立即用 TDX 上游落库最新收盘日，或在设置中开启「收盘自动落库」。
        </p>

        <div className="empty-history-status" data-ingest-running={running ? '1' : '0'}>
          {running ? (
            <>
              <div className="empty-history-status-row">
                <span className="loader-ring small" />
                <strong>{ingestProgressText(ingest)}</strong>
              </div>
              <div className="empty-history-progress" aria-label="落库进度">
                <span style={{ width: `${percent}%` }} />
              </div>
              <small>
                目标交易日 {ingest?.targetDate || '探测中…'} · 可在设置中查看完整进度
              </small>
            </>
          ) : (
            <>
              <strong>{ingest ? ingestPhaseLabel(ingest.phase) : '读取落库状态…'}</strong>
              <small>{ingest?.message || (enabled ? '自动落库已开启，交易日 15:30 后会检查最新收盘日。' : '自动落库未开启：到「设置 → 收盘自动落库」打开。')}</small>
            </>
          )}
        </div>

        <div className="empty-history-actions">
          <button
            type="button"
            className="btn btn-primary"
            data-empty-ingest-run="1"
            disabled={running || busy}
            onClick={onRun}
            title="落库最新已收盘交易日：日线、分钟线、收盘快照"
          >
            <HardDriveDownload size={14} /> {running ? '正在落库…' : '立即落库最新收盘日'}
          </button>
          <button type="button" className="btn btn-secondary" onClick={onOpenSettings}>
            <Settings2 size={14} /> 打开设置
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            data-empty-backfill-open="1"
            onClick={onOpenBackfill}
            title="打开设置中的「历史回补」，选择日期范围回补历史数据"
          >
            <Database size={14} /> 回补历史数据
          </button>
          <button type="button" className="btn btn-ghost" onClick={onRefresh} title="重新读取健康状态">
            <RefreshCw size={13} /> 重新检查
          </button>
        </div>

        <div className="empty-history-note">
          <TriangleAlert size={14} />
          <span>
            运行时落库从首个采集日开始向前累积，不会补齐历史。要立刻做因子评价与回测，仍需先回补或放置一份完整的历史
            Parquet 仓库。{phase === 'error' && ingest?.error ? ` 上次错误：${ingest.error}` : ''}
          </span>
        </div>

        <div className="empty-history-path">
          <span>仓库路径</span>
          <code title={health.warehouseRoot}>{health.warehouseRoot || '—'}</code>
        </div>
      </div>
    </div>
  );
}
