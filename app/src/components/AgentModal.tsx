import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import {
  Bot,
  Check,
  CircleAlert,
  KeyRound,
  Send,
  Settings2,
  Sparkles,
  Trash2,
  Users,
  Wrench,
  X,
} from 'lucide-react';
import type { LlmApiMessage, LlmConfig } from '../types';
import { AGENT_TOOLS } from '../lib/agentTools';
import { roleLabel, runAgentTeam, TEAM_ROLES, type AgentTrace, type TeamStep } from '../lib/agentTeam';
import { LlmSettingsModal } from './LlmSettingsModal';

const EXAMPLE_PROMPTS = [
  '现在这批 Alpha158 和自研因子里，哪些值得继续研究？团队给我下一步行动。',
  '比较 ROC20、RSQR20、STD20：证据是什么？红队会反对什么？',
  '我想继续研究自研 VWCLV_5，但不想污染留出——现在应该做什么？',
  '我的研究台账里已经做过哪些自动研究？团队建议接下来不要重复什么？',
];

const TOOL_GUIDE: { name: string; label: string; description: string }[] = [
  { name: 'search_factors', label: '搜索因子', description: '158 内置 + 已登记自研' },
  { name: 'get_factor_detail', label: '因子历史评价', description: 'IC / ICIR / 分组 / 截面' },
  { name: 'run_factor_rotation', label: '错位轮动回测', description: '滚动 ICIR 选因子 + 净值' },
  { name: 'run_factor_backtest', label: '单因子回测', description: '做多因子值头部股票' },
  { name: 'get_symbol_factor_snapshot', label: '个股因子暴露', description: '当前标的因子快照' },
  { name: 'get_factor_series', label: '个股因子序列', description: '单标的因子历史值' },
  { name: 'get_universe_ranking', label: '截面排行', description: '涨跌 / 成交额 / 涨速等' },
  { name: 'search_symbols', label: '股票搜索', description: '名称 → CN.SH.xxxxxx' },
  { name: 'get_research_state', label: '自动研究台账', description: '已有轮次 / trial / 自动闸门' },
];

interface AgentMessage {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  traces?: AgentTrace[];
  team?: TeamStep[];
  mode?: 'team' | 'quick';
  error?: boolean;
}

interface ConfigMessage {
  kind: 'ok' | 'error' | 'info';
  text: string;
}

function cleanError(error: unknown): string {
  const text = error instanceof Error ? error.message : String(error);
  return text.replace(/^Error invoking remote method '[^']+': (?:Error: )?/, '');
}

function TraceList({ traces }: { traces: AgentTrace[] }) {
  if (!traces.length) return null;
  return (
    <div className="agent-traces">
      {traces.map((trace) => (
        <div className={`agent-trace ${trace.status}`} key={trace.id} data-tool={trace.name}>
          <span className="agent-trace-icon">
            {trace.status === 'running' && <span className="agent-spinner" />}
            {trace.status === 'done' && <Check size={12} />}
            {trace.status === 'error' && <CircleAlert size={12} />}
          </span>
          <div className="agent-trace-body">
            <div className="agent-trace-line">
              <strong>{TOOL_GUIDE.find((item) => item.name === trace.name)?.label || trace.name}</strong>
              <code>{trace.name}</code>
              <span>第 {trace.round} 轮</span>
            </div>
            <div className="agent-trace-summary">
              {trace.summary || (trace.status === 'running' ? '执行中…' : trace.error || '')}
            </div>
            {(trace.args !== '{}' || trace.resultPreview) && (
              <details className="agent-trace-details">
                <summary>查看参数与结果摘要</summary>
                <pre>{trace.args}{trace.resultPreview ? `\n\n${trace.resultPreview}` : ''}</pre>
              </details>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

function TeamStepCard({ step }: { step: TeamStep }) {
  const [open, setOpen] = useState(step.role === 'lead' || step.status === 'running' || step.status === 'error');
  useEffect(() => {
    if (step.status === 'running' || step.status === 'error') setOpen(true);
  }, [step.status]);
  const role = TEAM_ROLES.find((item) => item.id === step.role);
  return (
    <details
      className={`agent-team-step ${step.status} role-${step.role}`}
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        <span className={`agent-team-role role-${step.role}`}>{roleLabel(step.role)}</span>
        <strong>{step.title}</strong>
        <span className="agent-team-duty">{role?.duty}</span>
        <span className={`agent-team-state ${step.status}`}>
          {step.status === 'running' && <><span className="agent-spinner" /> 进行中</>}
          {step.status === 'done' && <><Check size={11} /> 已提交</>}
          {step.status === 'error' && <><CircleAlert size={11} /> 失败</>}
          {step.status === 'pending' && '等待'}
        </span>
      </summary>
      <div className="agent-team-step-body">
        <div className="agent-team-task">{step.task}</div>
        <TraceList traces={step.traces} />
        {step.content && <div className="agent-message-text">{step.content}</div>}
        {step.error && <div className="agent-team-error">{step.error}</div>}
      </div>
    </details>
  );
}

interface AgentModalProps {
  open: boolean;
  onClose: () => void;
}

export function AgentModal({ open, onClose }: AgentModalProps) {
  const [llmConfig, setLlmConfig] = useState<LlmConfig | null>(null);
  const [configLoading, setConfigLoading] = useState(true);
  const [testingConfig, setTestingConfig] = useState(false);
  const [configMessage, setConfigMessage] = useState<ConfigMessage | null>(null);
  const [llmSettingsOpen, setLlmSettingsOpen] = useState(false);

  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [input, setInput] = useState('');
  const [running, setRunning] = useState(false);
  const [turnStatus, setTurnStatus] = useState<string | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);
  const [conversationVersion, setConversationVersion] = useState(0);

  const messageId = useRef(0);
  const runningRef = useRef(false);
  const convoRef = useRef<LlmApiMessage[]>([]);
  const chatScrollRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  const loadConfig = async () => {
    setConfigLoading(true);
    try {
      const config = await window.tdxview.llm.getConfig();
      setLlmConfig(config);
    } catch (err) {
      setConfigMessage({ kind: 'error', text: cleanError(err) });
    } finally {
      setConfigLoading(false);
    }
  };

  useEffect(() => {
    if (!open) return;
    void loadConfig();
    // Refresh from disk whenever the panel is opened.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) setLlmSettingsOpen(false);
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !llmSettingsOpen) onClose();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [open, onClose, llmSettingsOpen]);

  useEffect(() => {
    const node = chatScrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [messages, running, turnStatus]);

  const testConfig = async () => {
    setTestingConfig(true);
    setConfigMessage(null);
    try {
      const result = await window.tdxview.llm.testProvider({});
      setConfigMessage({
        kind: 'ok',
        text: `连接成功 · ${result.providerId} / ${result.model} · ${result.latencyMs} ms · 回复：${result.reply || '（空）'}`,
      });
    } catch (err) {
      setConfigMessage({ kind: 'error', text: cleanError(err) });
    } finally {
      setTestingConfig(false);
    }
  };

  const chooseModel = async (value: string) => {
    const separator = value.indexOf('::');
    if (separator < 0) return;
    const providerId = value.slice(0, separator);
    const model = value.slice(separator + 2);
    setConfigMessage(null);
    try {
      const next = await window.tdxview.llm.selectModel({ providerId, model });
      setLlmConfig(next);
      setConfigMessage({ kind: 'ok', text: `当前模型已切换为 ${providerId} / ${model}；下一次请求生效。` });
    } catch (err) {
      setConfigMessage({ kind: 'error', text: cleanError(err) });
    }
  };

  const clearConversation = () => {
    if (runningRef.current) return;
    setMessages([]);
    convoRef.current = [];
    setChatError(null);
    setInput('');
    setConversationVersion((v) => v + 1);
  };

  const updateAssistant = (assistantId: number, updater: (message: AgentMessage) => AgentMessage) => {
    setMessages((prev) => prev.map((message) => (message.id === assistantId ? updater(message) : message)));
  };

  const upsertTeamStep = (assistantId: number, step: TeamStep) => {
    updateAssistant(assistantId, (message) => ({
      ...message,
      team: (() => {
        const team = message.team || [];
        return team.some((item) => item.id === step.id)
          ? team.map((item) => (item.id === step.id ? step : item))
          : [...team, step];
      })(),
    }));
  };

  const submitPrompt = async (override?: string) => {
    const text = (override ?? input).trim();
    if (!text || runningRef.current) return;
    if (!llmConfig?.configured) {
      setChatError('请先在右侧「模型连接」点击「管理模型提供商」，配置模型和 API Key（或环境变量），再开始对话。');
      return;
    }
    runningRef.current = true;
    setRunning(true);
    setChatError(null);
    setInput('');
    setTurnStatus('研究负责人正在分派任务…');

    const userMessage: AgentMessage = { id: ++messageId.current, role: 'user', content: text };
    const assistantId = ++messageId.current;
    const placeholder: AgentMessage = { id: assistantId, role: 'assistant', content: '', team: [] };
    setMessages((prev) => [...prev, userMessage, placeholder]);
    setConversationVersion((v) => v + 1);

    try {
      const result = await runAgentTeam({
        question: text,
        history: convoRef.current,
        observer: {
          onStatus: setTurnStatus,
          onStep: (step) => upsertTeamStep(assistantId, step),
        },
      });
      const nextHistory: LlmApiMessage[] = [
        ...convoRef.current,
        { role: 'user', content: text },
        { role: 'assistant', content: result.final },
      ];
      convoRef.current = nextHistory.slice(-20);
      updateAssistant(assistantId, (message) => ({
        ...message,
        content: result.final,
        team: result.steps,
        mode: result.mode,
      }));
    } catch (err) {
      const messageText = cleanError(err);
      setChatError(messageText);
      updateAssistant(assistantId, (message) => ({
        ...message,
        content: `请求失败：${messageText}`,
        error: true,
      }));
    } finally {
      runningRef.current = false;
      setRunning(false);
      setTurnStatus(null);
    }
  };

  const onInputKeyDown = (event: ReactKeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submitPrompt();
    }
  };

  if (!open) return null;

  const activeProvider = llmConfig?.providers.find((provider) => provider.id === llmConfig.activeProviderId) || null;
  const providersWithModels = llmConfig?.providers.filter((provider) => provider.models.length > 0) || [];

  return (
    <div className="factor-modal agent-modal" role="dialog" aria-modal="true" aria-label="因子研究 Agent 团队">
      <header className="factor-header agent-header">
        <div className="factor-header-title">
          <span className="factor-header-icon"><Bot size={20} /></span>
          <div>
            <div className="factor-header-kicker">Research Team · LLM Orchestrated · Read-only Tools</div>
            <h1>因子研究 Agent 团队 <span>4 roles</span></h1>
          </div>
        </div>
        <div className={`agent-llm-pill ${llmConfig?.configured ? 'connected' : ''}`}>
          <span className="agent-llm-dot" />
          {llmConfig?.configured
            ? `LLM 可用 · ${activeProvider?.id} / ${llmConfig.activeModel}`
            : configLoading ? '读取 LLM 配置…' : 'LLM 尚未配置'}
        </div>
        <div className="agent-header-privacy">负责人分派 · 侦探找候选 · 验证工程师取证 · 红队审查；行情与计算在本机，仅多轮对话请求发往你配置的 LLM</div>
        <button className="iconbtn agent-close" title="关闭 AI 研究（Esc）" aria-label="关闭 AI 研究" onClick={onClose}>
          <X size={19} />
        </button>
      </header>

      <div className="agent-body">
        <section className="agent-main">
          <div className="agent-chat" ref={chatScrollRef} data-conversation-version={conversationVersion}>
            {messages.length === 0 && (
              <div className="agent-empty">
                <span className="agent-empty-icon"><Users size={24} /></span>
                <h2>让 Agent 团队用本地因子数据回答</h2>
                <p>
                  研究负责人先拆任务，因子侦探从 158 个内置因子和已登记自研因子里找候选，
                  验证工程师只认本地工具数字，反方审稿人再挑错，最后由负责人告诉你下一步做什么。
                </p>
                <div className="agent-capabilities">
                  {TEAM_ROLES.map((role) => (
                    <span key={role.id}><Check size={12} /> {role.label}：{role.duty}</span>
                  ))}
                </div>
                <div className="agent-examples">
                  {EXAMPLE_PROMPTS.map((prompt) => (
                    <button key={prompt} className="agent-example" onClick={() => { setInput(prompt); inputRef.current?.focus(); }}>
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((message, index) => {
              const isLast = index === messages.length - 1;
              return (
                <div key={message.id} className={`agent-message-row ${message.role}`}>
                  {message.role === 'assistant' && (
                    <span className="agent-avatar"><Bot size={15} /></span>
                  )}
                  <div className={`agent-message ${message.role} ${message.error ? 'error' : ''}`}>
                    {message.role === 'assistant' && message.team && message.team.length > 0 && (
                      <div className="agent-team-run">
                        <div className="agent-team-run-head">
                          <span><Users size={13} /> Agent 团队协作</span>
                          <em>{message.mode === 'quick' ? '负责人直接处理' : '负责人 → 侦探 → 验证 → 红队 → 负责人'}</em>
                        </div>
                        {message.team.map((step) => <TeamStepCard key={step.id} step={step} />)}
                      </div>
                    )}
                    {message.content && <div className="agent-message-text">{message.content}</div>}
                    {running && isLast && message.role === 'assistant' && (
                      <div className="agent-thinking">
                        <span className="agent-spinner" /> {turnStatus || '正在研究…'}
                      </div>
                    )}
                    {!message.content && !running && message.role === 'assistant' && !message.error && !message.traces?.length && !(message.team?.length) && (
                      <div className="agent-message-text muted">（空回复）</div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          {chatError && (
            <div className="agent-chat-error" role="alert">
              <CircleAlert size={14} />
              <span>{chatError}</span>
            </div>
          )}

          <div className="agent-composer">
            <textarea
              ref={inputRef}
              className="agent-input"
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={onInputKeyDown}
              placeholder={llmConfig?.configured ? '向团队提问，例如：接下来应该验证哪个因子？或者：我的自动研究台账里有什么？' : '请先在右侧「管理模型提供商」中配置模型与 API Key，然后开始研究…'}
              rows={2}
              spellCheck={false}
              disabled={running}
            />
            <div className="agent-composer-actions">
              <span>负责人 → 侦探 → 验证 → 红队 → 负责人 · Enter 发送 · 可能多次调用 LLM</span>
              <button className="btn btn-primary btn-small agent-send" disabled={running || !input.trim() || !llmConfig?.configured} onClick={() => void submitPrompt()}>
                <Send size={13} /> {running ? '研究进行中…' : '发送'}
              </button>
            </div>
          </div>
        </section>

        <aside className="agent-side">
          <section className="agent-card agent-team-roster">
            <div className="agent-card-head">
              <h3><Users size={14} /> Agent 团队 <span>{TEAM_ROLES.length} 角色</span></h3>
            </div>
            <div className="agent-team-list">
              {TEAM_ROLES.map((role, index) => (
                <div className={`agent-team-member role-${role.id}`} key={role.id}>
                  <span className={`agent-team-role role-${role.id}`}>{role.short}</span>
                  <div>
                    <b>{index === 0 ? `负责人 · ${role.label}` : role.label}</b>
                    <span>{role.duty}</span>
                  </div>
                </div>
              ))}
            </div>
            <p className="agent-team-note">
              每个角色独立上下文、独立工具子集与调用预算。负责人分派后，侦探→验证→红队依次交接；红队判 downgrade/reject 时最终结论必须降级。
            </p>
          </section>

          <section className="agent-card">
            <div className="agent-card-head">
              <h3><Settings2 size={14} /> 模型连接</h3>
              <span className={`agent-connection-state ${llmConfig?.configured ? 'ok' : 'warn'}`}>
                {llmConfig?.configured ? '可用' : configLoading ? '读取中' : '待配置'}
              </span>
            </div>
            {llmConfig ? (
              <>
                <div className="agent-current-model">
                  <span>当前</span>
                  <strong>{activeProvider ? activeProvider.name : '未选择提供商'}</strong>
                  <code>{llmConfig.activeModel || '未选择模型'}</code>
                </div>
                <label className="agent-model-picker">
                  <span>切换模型（按提供商分组）</span>
                  <select
                    className="agent-model-select"
                    value={activeProvider && llmConfig.activeModel ? `${activeProvider.id}::${llmConfig.activeModel}` : ''}
                    onChange={(event) => void chooseModel(event.target.value)}
                    disabled={providersWithModels.length === 0 || testingConfig}
                  >
                    {providersWithModels.length === 0 && <option value="">请先配置模型</option>}
                    {llmConfig.providers.map((provider) => (
                      <optgroup key={provider.id} label={`${provider.name} · ${provider.id}`}>
                        {provider.models.length === 0 ? (
                          <option value="" disabled>（尚未配置模型）</option>
                        ) : provider.models.map((model) => {
                          const selected = provider.id === llmConfig.activeProviderId && model === llmConfig.activeModel;
                          return <option key={model} value={`${provider.id}::${model}`}>{selected ? '● ' : ''}{model}</option>;
                        })}
                      </optgroup>
                    ))}
                  </select>
                </label>
                {activeProvider && (
                  <div className="agent-connection-grid">
                    <div><span>提供商</span><b>{activeProvider.name} <code>{activeProvider.id}</code></b></div>
                    <div><span>凭据</span><b>{activeProvider.keySource === 'stored' ? `已保存 ${activeProvider.keyMasked}` : activeProvider.keySource === 'env' ? `环境变量 ${activeProvider.apiKeyEnv}` : '未配置'}</b></div>
                    <div><span>Base URL</span><code>{activeProvider.baseUrl}</code></div>
                  </div>
                )}
                <div className="agent-config-buttons">
                  <button
                    className="btn btn-primary btn-small llm-open-settings"
                    onClick={() => { setConfigMessage(null); setLlmSettingsOpen(true); }}
                  >
                    <Settings2 size={13} /> 管理模型提供商
                  </button>
                  <button className="btn btn-secondary btn-small llm-test-top" disabled={testingConfig || !llmConfig.configured} onClick={() => void testConfig()}>
                    {testingConfig ? '测试中…' : '测试连接'}
                  </button>
                </div>
                <p className="agent-security-note">
                  <KeyRound size={11} /> 参考 DSH：多提供商、API Key 只写不回显（safeStorage 可用时加密）、环境变量后备、
                  模型发现与当前模型切换。当前协议：OpenAI Chat Completions。
                </p>
              </>
            ) : (
              <div className="llm-loading">正在读取模型提供商配置…</div>
            )}
            <div className={`llm-config-status ${configMessage?.kind || ''}`} role="status">
              {configMessage?.text || (llmConfig && !llmConfig.configured ? '尚未配置可用模型与 API Key；点击「管理模型提供商」。' : '')}
            </div>
            {llmConfig?.encryptionAvailable === false && (
              <div className="llm-warning">系统安全存储不可用，API Key 将以本机文件形式保存。</div>
            )}
            {configLoading && <div className="llm-loading">正在读取配置…</div>}
          </section>

          <section className="agent-card">
            <div className="agent-card-head">
              <h3><Wrench size={14} /> Agent 工具 <span>{AGENT_TOOLS.length}</span></h3>
            </div>
            <div className="agent-tool-list">
              {TOOL_GUIDE.map((tool) => (
                <div className="agent-tool-item" key={tool.name}>
                  <span className="agent-tool-dot" />
                  <div><b>{tool.label}</b><code>{tool.name}</code></div>
                  <span>{tool.description}</span>
                </div>
              ))}
            </div>
          </section>

          <section className="agent-card agent-boundary">
            <h3><CircleAlert size={14} /> 研究边界</h3>
            <p>团队成员只调用本地只读工具，不连接券商、不下单；不会执行文件或任意网络工具。模型输出可能有误，请以工具结果与原始数据为准。</p>
            <p>负责人和红队不能绕过数据边界。现有自动研究称为 legacy auto：一次调用已看过训练/验证/留出，只是自动闸门，不是严格 holdout 验证。</p>
            <p>样本池为历史 PIT 每日成交额前 N 只、后复权；仓库仅含当前上市标的，仍缺退市历史、停牌/涨跌停、ST、行业/市值中性化。历史回测不代表未来。</p>
          </section>

          <button className="btn btn-secondary btn-small agent-clear" disabled={running || messages.length === 0} onClick={clearConversation}>
            <Trash2 size={13} /> 清空对话
          </button>
        </aside>
      </div>
      <LlmSettingsModal
        open={llmSettingsOpen}
        onClose={() => { setLlmSettingsOpen(false); void loadConfig(); }}
        onConfigChange={(next) => setLlmConfig(next)}
      />
    </div>
  );
}
