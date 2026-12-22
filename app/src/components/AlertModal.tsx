import { useEffect, useState } from 'react';
import { BellRing, Plus, Trash2, X } from 'lucide-react';
import type { Interval } from '../types';
import {
  ALERT_KINDS,
  ALERT_KIND_META,
  describeAlert,
  formatTriggerTime,
  type AlertDraft,
  type AlertKind,
  type AlertRule,
} from '../lib/alerts';
import { INTERVAL_LABELS } from '../lib/format';

interface AlertModalProps {
  open: boolean;
  symbol: string;
  name: string | null;
  price: number | null;
  rules: AlertRule[];
  onClose: () => void;
  onAdd: (draft: AlertDraft) => void;
  onToggle: (id: string) => void;
  onRemove: (id: string) => void;
  onTest: () => void;
}

const INDICATOR_INTERVALS: Interval[] = ['1m', '5m', '15m', '30m', '1h', '1D', '1W', '1M'];

export function AlertModal({
  open,
  symbol,
  name,
  price,
  rules,
  onClose,
  onAdd,
  onToggle,
  onRemove,
  onTest,
}: AlertModalProps) {
  const [kind, setKind] = useState<AlertKind>('price_above');
  const [threshold, setThreshold] = useState('');
  const [period, setPeriod] = useState('14');
  const [interval, setInterval] = useState<Interval>('1D');
  const meta = ALERT_KIND_META[kind];

  useEffect(() => {
    if (!open) return;
    setKind('price_above');
    setThreshold(String(ALERT_KIND_META.price_above.defaultThreshold(price)));
    setPeriod('14');
    setInterval('1D');
    // Reset the form only when the dialog opens; live quote refreshes while it
    // is open must not wipe what the user is typing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [open, onClose]);

  if (!open) return null;

  const applyKind = (next: AlertKind) => {
    setKind(next);
    setThreshold(String(ALERT_KIND_META[next].defaultThreshold(price)));
    setPeriod(next.startsWith('rsi_') ? '14' : '20');
  };

  const thresholdValue = Number(threshold);
  const periodValue = Number(period);
  const thresholdOk = !meta.needsThreshold || (threshold.trim() !== '' && Number.isFinite(thresholdValue));
  const periodOk = !meta.needsBars || (Number.isFinite(periodValue) && periodValue >= 2 && periodValue <= 250);
  const canAdd = thresholdOk && periodOk;

  const submit = () => {
    if (!canAdd) return;
    onAdd({
      kind,
      threshold: meta.needsThreshold ? thresholdValue : 0,
      interval: meta.needsBars ? interval : '1D',
      period: meta.needsBars ? Math.round(periodValue) : 14,
    });
  };

  const enabledCount = rules.filter((rule) => rule.enabled).length;

  return (
    <div
      className="modal-backdrop alert-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="alert-modal" role="dialog" aria-modal="true" aria-label="价格与指标预警">
        <div className="alert-modal-head">
          <div>
            <h2>
              <BellRing size={16} /> 价格与指标预警
            </h2>
            <p>每 15 秒在本地检查一次；条件由“不成立”变为“成立”时提醒一次，恢复后可再次触发。</p>
          </div>
          <button className="iconbtn alert-close" title="关闭" aria-label="关闭预警" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="alert-form">
          <div className="alert-form-symbol">
            <span className="alert-form-label">当前标的</span>
            <strong>{name || symbol}</strong>
            <code>{symbol}</code>
            {price != null && <em>现价 {price.toFixed(2)}</em>}
          </div>

          <div className="alert-form-grid">
            <label>
              <span>条件</span>
              <select className="alert-kind-select" value={kind} onChange={(event) => applyKind(event.target.value as AlertKind)}>
                {ALERT_KINDS.map((item) => (
                  <option key={item} value={item}>
                    {ALERT_KIND_META[item].label}
                  </option>
                ))}
              </select>
            </label>

            {meta.needsThreshold && (
              <label>
                <span>{kind.startsWith('rsi_') ? '阈值' : meta.unit === '元' ? '价格（元）' : '阈值（%）'}</span>
                <input
                  className="alert-threshold-input"
                  type="number"
                  step="0.01"
                  value={threshold}
                  onChange={(event) => setThreshold(event.target.value)}
                  aria-label="预警阈值"
                />
              </label>
            )}

            {meta.needsBars && (
              <>
                <label>
                  <span>周期</span>
                  <select className="alert-interval-select" value={interval} onChange={(event) => setInterval(event.target.value as Interval)}>
                    {INDICATOR_INTERVALS.map((item) => (
                      <option key={item} value={item}>
                        {INTERVAL_LABELS[item]}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>{kind.startsWith('rsi_') ? 'RSI 周期' : 'MA 周期'}</span>
                  <input
                    className="alert-period-input"
                    type="number"
                    min={2}
                    max={250}
                    step={1}
                    value={period}
                    onChange={(event) => setPeriod(event.target.value)}
                    aria-label="指标周期"
                  />
                </label>
              </>
            )}
          </div>

          <button className="alert-add-btn" disabled={!canAdd} onClick={submit}>
            <Plus size={13} /> 添加预警
          </button>
        </div>

        <div className="alert-list-head">
          <span>我的预警（{rules.length}）</span>
          <span className="alert-list-sub">启用 {enabledCount} 条 · 仅应用运行时生效</span>
        </div>

        <div className="alert-list" role="list" aria-label="预警列表">
          {rules.length === 0 && (
            <div className="alert-empty">
              <strong>还没有预警</strong>
              <span>在上方选择条件与阈值，为当前标的添加第一条预警。</span>
            </div>
          )}
          {rules.map((rule) => {
            const stateLabel = !rule.enabled
              ? '已暂停'
              : rule.lastState === true
                ? '条件成立'
                : rule.lastState === false
                  ? '等待触发'
                  : '等待检查';
            return (
              <div
                key={rule.id}
                className={`alert-row ${rule.enabled ? '' : 'paused'} ${rule.lastState === true ? 'hot' : ''}`}
                data-alert-id={rule.id}
                data-alert-kind={rule.kind}
                data-alert-state={!rule.enabled ? 'paused' : rule.lastState === true ? 'met' : rule.lastState === false ? 'waiting' : 'pending'}
                role="listitem"
              >
                <div className="alert-row-main">
                  <span className="alert-row-symbol">
                    {rule.name} <code>{rule.symbol.split('.').pop()}</code>
                  </span>
                  <span className="alert-row-desc">{describeAlert(rule)}</span>
                  <span className="alert-row-meta">
                    <span className={`alert-state-pill state-${stateLabel}`}>{stateLabel}</span>
                    <span>已触发 {rule.triggerCount} 次</span>
                    <span>{formatTriggerTime(rule.lastTriggeredAt)}</span>
                  </span>
                </div>
                <div className="alert-row-actions">
                  <button
                    className="alert-toggle"
                    title={rule.enabled ? '暂停该预警' : '启用该预警'}
                    aria-label={rule.enabled ? '暂停预警' : '启用预警'}
                    aria-pressed={rule.enabled}
                    onClick={() => onToggle(rule.id)}
                  >
                    {rule.enabled ? '暂停' : '启用'}
                  </button>
                  <button
                    className="alert-delete"
                    title="删除该预警"
                    aria-label="删除预警"
                    onClick={() => onRemove(rule.id)}
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              </div>
            );
          })}
        </div>

        <div className="alert-footer">
          <p>
            实时模式下价格类预警用实时上游报价，否则用本地快照（as of 最新交易日）；指标类预警用本地 {INTERVAL_LABELS[interval]} K 线
            与当前复权设置。系统通知失败时会降级为应用内提示。
          </p>
          <div className="alert-footer-actions">
            <button className="alert-test-btn" onClick={onTest}>
              发送测试通知
            </button>
            <button className="btn btn-primary btn-small" onClick={onClose}>
              完成
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
