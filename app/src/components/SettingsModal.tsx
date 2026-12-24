import { useEffect, useState } from 'react';
import { Clock3, Database, FlaskConical, History, Info, Keyboard, ShieldCheck, X } from 'lucide-react';
import type { AppInfo, Health, IngestStatus } from '../types';
import { ingestProgressText, summarizeIngestRun } from '../lib/ingest';
import { BackfillPanel } from './BackfillPanel';

interface SettingsModalProps {
  open: boolean;
  onClose: () => void;
  health: Health | null;
  appInfo: AppInfo | null;
  onOpenData: () => void;
  favorites?: string[];
  focusSection?: 'backfill' | 'ingest' | null;
}

export function SettingsModal({ open, onClose, health, appInfo, onOpenData, favorites = [], focusSection = null }: SettingsModalProps) {
  const [snapshotWatch, setSnapshotWatch] = useState<{ available: boolean; enabled: boolean; dueEnabled: boolean } | null>(null);
  const [ingest, setIngest] = useState<IngestStatus | null>(null);
  const [ingestError, setIngestError] = useState<string | null>(null);
  const [ingestBusy, setIngestBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    void window.tdxview.snapshotWatch.get().then(setSnapshotWatch).catch(() => setSnapshotWatch(null));
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    let alive = true;
    let timer: number | undefined;
    const load = () => {
      window.tdxview
        .request<IngestStatus>('ingest_status')
        .then((status) => {
          if (!alive) return;
          setIngest(status);
          setIngestError(null);
          timer = window.setTimeout(load, status.running ? 1000 : 5000);
        })
        .catch((err) => {
          if (!alive) return;
          setIngestError(err instanceof Error ? err.message : String(err));
          timer = window.setTimeout(load, 5000);
        });
    };
    load();
    return () => {
      alive = false;
      if (timer) window.clearTimeout(timer);
    };
  }, [open]);

  const configureIngest = async (enabled: boolean) => {
    setIngestBusy(true);
    setIngestError(null);
    try {
      const status = await window.tdxview.request<IngestStatus>('ingest_configure', { enabled });
      setIngest(status);
    } catch (err) {
      setIngestError(err instanceof Error ? err.message : String(err));
    } finally {
      setIngestBusy(false);
    }
  };

  const runIngestNow = async () => {
    setIngestBusy(true);
    setIngestError(null);
    try {
      const status = await window.tdxview.request<IngestStatus>('ingest_run', {});
      setIngest(status);
    } catch (err) {
      setIngestError(err instanceof Error ? err.message : String(err));
    } finally {
      setIngestBusy(false);
    }
  };

  useEffect(() => {
    if (!open) return undefined;
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [open, onClose]);

  useEffect(() => {
    if (!open || !focusSection) return undefined;
    const timer = window.setTimeout(() => {
      document.getElementById(`settings-${focusSection}-section`)?.scrollIntoView({ block: 'start' });
    }, 80);
    return () => window.clearTimeout(timer);
  }, [open, focusSection]);

  if (!open) return null;

  return (
    <div
      className="modal-backdrop settings-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="settings-modal" role="dialog" aria-modal="true" aria-label="设置与关于">
        <div className="settings-header">
          <div>
            <span className="settings-kicker">TDXView {appInfo?.version ? `v${appInfo.version}` : ''}</span>
            <h2>设置与关于</h2>
          </div>
          <button className="iconbtn" title="关闭" aria-label="关闭设置" onClick={onClose}>
            <X size={18} />
          </button>
        </div>

        <div className="settings-body">
          <section className="settings-section">
            <h3><Database size={15} /> 数据与运行方式</h3>
            <div className="settings-grid">
              <div className="settings-item">
                <span>行情运行模式</span>
                <strong>本地优先 · 显式可选上游</strong>
                <small>历史研究只读 Parquet；实时查看与收盘落库都需显式开启</small>
              </div>
              <div className="settings-item">
                <span>通信边界</span>
                <strong>stdio JSONL → Electron IPC</strong>
                <small>不监听任何 HTTP / TCP / UDP 端口</small>
              </div>
              <div className="settings-item">
                <span>AI 研究（可选）</span>
                <strong>OpenAI 兼容 LLM Agent</strong>
                <small>仅配置 API Key 后由主进程出站对话；9 个本地只读工具</small>
              </div>
              <div className="settings-item">
                <span>行情快照</span>
                <strong>{health?.asOf || '—'}</strong>
                <small>{health && health.hasHistory ? `${health.firstDate} 至 ${health.lastDate} · 未复权` : '本地仓库暂无历史数据'}</small>
              </div>
              <div className="settings-item">
                <span>新快照提醒</span>
                <strong>{snapshotWatch?.enabled ? '后台 watcher 已启用' : snapshotWatch?.available ? '后台 watcher 已关闭' : '后台 watcher 不可用'}</strong>
                <label style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 4, cursor: snapshotWatch?.available ? 'pointer' : 'default' }}>
                  <input
                    type="checkbox"
                    data-snapshot-watch-toggle="1"
                    checked={Boolean(snapshotWatch?.enabled)}
                    disabled={!snapshotWatch?.available}
                    onChange={(event) => {
                      const enabled = event.target.checked;
                      void window.tdxview.snapshotWatch.set(enabled).then(setSnapshotWatch).catch(() => undefined);
                    }}
                  />
                  <small>asOf 前进时发系统通知；只提醒，不自动运行研究</small>
                </label>
                <label style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 3, cursor: snapshotWatch?.enabled ? 'pointer' : 'default' }}>
                  <input
                    type="checkbox"
                    data-snapshot-due-toggle="1"
                    checked={Boolean(snapshotWatch?.dueEnabled)}
                    disabled={!snapshotWatch?.enabled}
                    onChange={(event) => {
                      const dueEnabled = event.target.checked;
                      void window.tdxview.snapshotWatch.setDue(dueEnabled).then(setSnapshotWatch).catch(() => undefined);
                    }}
                  />
                  <small>假设卡到期时发系统通知（每天最多一次；不运行研究）</small>
                </label>
              </div>
              <div className="settings-item">
                <span>仓库规模</span>
                <strong>{health ? `${new Intl.NumberFormat('zh-CN').format(health.dailyBars)} 根日线` : '—'}</strong>
                <small>{health ? `${new Intl.NumberFormat('zh-CN').format(health.minuteRows)} 条分钟线` : '—'}</small>
              </div>
            </div>
            <div className="settings-path">
              <span>当前行情仓库</span>
              <code title={health?.warehouseRoot}>{health?.warehouseRoot || '—'}</code>
            </div>
            <button
              className="btn btn-secondary btn-small"
              onClick={() => {
                onClose();
                onOpenData();
              }}
            >
              <Database size={13} /> 查看数据仓库详情
            </button>
          </section>

          <section className="settings-section settings-ingest-section" id="settings-ingest-section">
            <h3><Clock3 size={15} /> 收盘自动落库</h3>
            <label className="settings-ingest-toggle">
              <input
                type="checkbox"
                data-ingest-toggle="1"
                checked={Boolean(ingest?.enabled)}
                disabled={!ingest || ingestBusy}
                onChange={(event) => void configureIngest(event.target.checked)}
              />
              <span>
                <strong>交易日 15:30 后自动落库最新收盘日</strong>
                <small>
                  显式开启后，worker 才会出站连接 TDX 上游：写入日线、1 分钟线、收盘快照、交易日历与新增标的。
                  只向前累积（每次一个交易日），不会回补历史。
                </small>
              </span>
            </label>
            <div className="settings-ingest-status" data-ingest-phase={ingest?.phase || ''}>
              <div className="settings-ingest-status-row">
                {ingest?.running && <span className="loader-ring small" />}
                <strong>{ingest ? ingestProgressText(ingest) : '读取落库状态…'}</strong>
              </div>
              {ingest?.running && (
                <div className="empty-history-progress" aria-label="落库进度">
                  <span
                    style={{
                      width: `${
                        ingest.progress.total > 0
                          ? Math.max(0, Math.min(100, (ingest.progress.done / ingest.progress.total) * 100))
                          : 0
                      }%`,
                    }}
                  />
                </div>
              )}
              <small>
                {summarizeIngestRun(ingest?.lastRun)}
                {ingest?.lastRun?.status === 'done' && ingest.lastRun.asOf
                  ? ` · asOf ${ingest.lastRun.asOf}`
                  : ''}
              </small>
              {ingestError && <small className="settings-ingest-error">{ingestError}</small>}
            </div>
            <div className="settings-ingest-actions">
              <button
                type="button"
                className="btn btn-secondary btn-small"
                data-ingest-run="1"
                disabled={!ingest || Boolean(ingest.running) || ingestBusy}
                onClick={() => void runIngestNow()}
                title="落库最新已收盘交易日：日线、分钟线、收盘快照"
              >
                立即落库最新收盘日
              </button>
              <small>
                {ingest?.enabled
                  ? `自动检查：${ingest.schedule?.afterClose || '15:30'} 后每 ${Math.round((ingest.schedule?.pollSeconds || 30) / 60) || 1} 分钟轮询一次，失败重试间隔 ${ingest.schedule?.retryMinutes || 10} 分钟`
                  : `自动落库当前${ingest ? '关闭' : '未知'}；手动落库随时可用（需已收盘）`}
              </small>
            </div>
            <small className="settings-ingest-note">
              落库写入同一本地仓库（{health?.warehouseRoot || '—'}）；写入前按 schema 校验并以临时文件替换分区。
              若上游暂无新交易日数据会自动跳过；要立刻做因子评价与回测，仍需先回补历史。
            </small>
          </section>

          <section className="settings-section" id="settings-backfill-section">
            <h3><History size={15} /> 历史回补（选择范围）</h3>
            <BackfillPanel health={health} favorites={favorites} />
          </section>

          <section className="settings-section">
            <h3><FlaskConical size={15} /> 内置 Qlib 因子库</h3>
            <div className="settings-qlib-card">
              <div className="settings-qlib-number">{health?.factorCount ?? 158}</div>
              <div>
                <strong>Microsoft Qlib Alpha158</strong>
                <p>
                  按 Qlib {health?.qlibVersion ?? '0.9.7'} 的日频 Alpha158 定义实现，支持 5 / 10 / 20 / 30 / 60
                  日窗口的 K 线形态、价格结构、动量、趋势、波动与量价共六类原始特征。
                </p>
                <p>
                  图表工具栏「表达式」可在当前周期运行 Qlib 风格表达式，绘制因子曲线、触发点与触发区间；
                  表达式由 AST 安全求值，不调用 eval，也不访问网络。
                </p>
                <div className="settings-tags">
                  <span>MIT License</span>
                  <span>不依赖 Qlib 运行时</span>
                  <span>本地 DuckDB + Pandas 计算</span>
                </div>
              </div>
            </div>
          </section>

          <section className="settings-section">
            <h3><Keyboard size={15} /> 快捷键与操作</h3>
            <div className="settings-shortcuts">
              <div><kbd>Ctrl</kbd> <kbd>K</kbd><span>打开标的搜索</span></div>
              <div><kbd>↑</kbd> <kbd>↓</kbd> <kbd>Enter</kbd><span>在搜索中选择并打开标的</span></div>
              <div><kbd>Esc</kbd><span>关闭弹层 / 取消当前画线</span></div>
              <div><span className="settings-mouse">滚轮 / 拖拽</span><span>缩放、平移图表；拖拽坐标轴可调整范围</span></div>
            </div>
          </section>

          <section className="settings-section">
            <h3><ShieldCheck size={15} /> 边界与声明</h3>
            <div className="settings-disclaimer">
              <Info size={15} />
              <p>
                TDXView 默认离线读取本地历史快照；顶部状态胶囊可手动开启实时行情（TDX 上游 TCP，
                仅用于查看，不写回历史仓库，不参与因子/回测）；「收盘自动落库」是另一个显式开关，开启后会把已收盘的
                最新交易日写入本地仓库。不连接券商、不发送订单。
             因子统计与策略回测基于历史 PIT 动态样本池与后复权价格；仓库仅含当前上市标的，退市、停牌/涨跌停/ST、行业与市值控制仍不完整，不构成任何投资建议。
              </p>
            </div>
            <div className="settings-build">
              <span>Electron {appInfo?.electron || '—'}</span>
              <span>Chromium {appInfo?.chrome || '—'}</span>
              <span>Node {appInfo?.node || '—'}</span>
              <span>{appInfo?.isPackaged ? '打包版本' : '开发 / 源码运行'}</span>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
