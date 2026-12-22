import { useEffect } from 'react';
import { Database, FlaskConical, Info, Keyboard, ShieldCheck, X } from 'lucide-react';
import type { AppInfo, Health } from '../types';

interface SettingsModalProps {
  open: boolean;
  onClose: () => void;
  health: Health | null;
  appInfo: AppInfo | null;
  onOpenData: () => void;
}

export function SettingsModal({ open, onClose, health, appInfo, onOpenData }: SettingsModalProps) {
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
                <strong>本地只读桌面客户端</strong>
                <small>无实时推送；行情读取本地 Parquet，不发上游请求</small>
              </div>
              <div className="settings-item">
                <span>通信边界</span>
                <strong>stdio JSONL → Electron IPC</strong>
                <small>不监听任何 HTTP / TCP / UDP 端口</small>
              </div>
              <div className="settings-item">
                <span>AI 研究（可选）</span>
                <strong>OpenAI 兼容 LLM Agent</strong>
                <small>仅配置 API Key 后由主进程出站对话；8 个本地只读工具</small>
              </div>
              <div className="settings-item">
                <span>行情快照</span>
                <strong>{health?.asOf || '—'}</strong>
                <small>{health ? `${health.firstDate} 至 ${health.lastDate} · 未复权` : '—'}</small>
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
                仅用于查看，不写回历史仓库，不参与因子/回测）。不连接券商、不发送订单。
                因子统计与策略回测基于历史数据，存在幸存者偏差、未复权价格及交易约束未建模等局限，不构成任何投资建议。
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
