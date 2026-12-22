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
  Wrench,
  X,
} from 'lucide-react';
import type { LlmApiMessage, LlmConfig } from '../types';
import { AGENT_TOOLS, executeAgentTool } from '../lib/agentTools';
import { LlmSettingsModal } from './LlmSettingsModal';

const SYSTEM_PROMPT = `你是 TDXView 的「AI 因子研究员」，通过只读工具帮助用户做 Qlib Alpha158 因子研究、挖掘、比较、使用选择与错位回测。

工作规则：
1. 所有数字和事实必须来自本轮工具结果。工具结果没有的数字不要编造；不足时明确说需要再查。
2. 问概念解释时可以直答；问“当前哪些因子好 / IC-IR 如何变化 / 怎么选因子 / 做什么回测”时，必须调用工具取证。先可用 search_factors 查候选，再用 get_factor_detail 或 run_factor_rotation 验证。
3. 讨论 IC/IR 随时间变化或“错位回测”时，优先调用 run_factor_rotation；说明滚动窗口、调仓周期、topK、signalLag、成本与样本区间。不要只看最近一个点 IC 就下结论。
4. 给出因子使用或选股建议前，用 run_factor_rotation 或 run_factor_backtest 取得指标，并同时报告历史区间、参数和风险。若只是提出假说，要明确标注“待验证”。
5. 用户提到股票名称时先用 search_symbols 解析出 CN.SH / CN.SZ / CN.BJ symbol，再用 get_symbol_factor_snapshot 或 get_factor_series。
6. 区分“历史统计事实”与“推测/假设”。不要承诺收益或可预测未来。
7. 最终答复用中文，简洁但结构化：结论 / 关键证据 / 风险与局限 / 下一步验证建议。给出可复现的因子 ID 和参数；不要粘贴大段工具原始 JSON。

数据与边界：
- 本地仓库是截至 2026-12-18 的静态历史快照，不是实时行情；分钟级指标截至 14:59。
- 固定样本池是最新交易日成交额前 300 只 A 股（幸存者偏差）；未复权，未建模停牌、涨跌停、ST、滑点等交易约束。
- IC 是日度 Spearman RankIC；ICIR = IC 均值 / IC 标准差（未年化）。run_factor_rotation 的 signalLag 至少 2，因为标签 close[t+2]/close[t+1]-1 要到 t+2 才可知。
- 工具全部只读本地 worker；没有交易、文件、浏览器或任意 HTTP 工具。`;
const SYSTEM_MESSAGE: LlmApiMessage = { role: 'system', content: SYSTEM_PROMPT };

const EXAMPLE_PROMPTS = [
  '先帮我筛一遍：最近 120 日哪些 Alpha158 因子的 IC 和 ICIR 比较稳定？给出证据和限制。',
  '比较 ROC20、RSQR20、STD20 的滚动 IC / ICIR 变化，并运行一次错位轮动回测告诉我参数和结果。',
  '给我一个 3 因子候选组合，并说明 IC/IR 变差时如何用错位回测决定是否继续使用。',
  '帮我看看贵州茅台当前的一组因子暴露：哪些高、哪些低，和它自身的近期分布相比如何？',
];

const TOOL_GUIDE: { name: string; label: string; description: string }[] = [
  { name: 'search_factors', label: '搜索因子', description: '158 因子目录搜索' },
  { name: 'get_factor_detail', label: '因子历史评价', description: 'IC / ICIR / 分组 / 截面' },
  { name: 'run_factor_rotation', label: '错位轮动回测', description: '滚动 ICIR 选因子 + 净值' },
  { name: 'run_factor_backtest', label: '单因子回测', description: '做多因子值头部股票' },
  { name: 'get_symbol_factor_snapshot', label: '个股因子暴露', description: '当前标的因子快照' },
  { name: 'get_factor_series', label: '个股因子序列', description: '单标的因子历史值' },
  { name: 'get_universe_ranking', label: '截面排行', description: '涨跌 / 成交额 / 涨速等' },
  { name: 'search_symbols', label: '股票搜索', description: '名称 → CN.SH.xxxxxx' },
];

interface AgentTrace {
  id: string;
  name: string;
  args: string;
  round: number;
  status: 'running' | 'done' | 'error';
  summary?: string;
  resultPreview?: string;
  error?: string;
}

interface AgentMessage {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  traces?: AgentTrace[];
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

function summarizeToolResult(name: string, result: unknown): string {
  const data = (result || {}) as Record<string, any>;
  switch (name) {
    case 'search_factors':
      return `${data.totalMatches ?? 0} 个匹配 · ${(data.factors || []).slice(0, 5).map((factor: any) => factor.id).join(' / ') || '无'}`;
    case 'get_factor_detail':
      return `${data.factor?.id ?? ''} · RankIC ${data.metrics?.rankIc ?? '—'} · ICIR ${data.metrics?.icir ?? '—'} · ${data.sample?.evalDays ?? '—'} 日`;
    case 'run_factor_rotation':
      return `策略 ${data.metrics?.totalReturn != null ? `${(data.metrics.totalReturn * 100).toFixed(2)}%` : '—'} · 超额 ${data.metrics?.excessTotalReturn != null ? `${(data.metrics.excessTotalReturn * 100).toFixed(2)}%` : '—'} · ${data.params?.rebalanceCount ?? '—'} 期`;
    case 'run_factor_backtest':
      return `${data.factor?.id ?? ''} · 总收益 ${data.metrics?.totalReturn != null ? `${(data.metrics.totalReturn * 100).toFixed(2)}%` : '—'} · 夏普 ${data.metrics?.sharpe ?? '—'}`;
    case 'get_symbol_factor_snapshot':
      return `${data.symbol ?? ''} · ${(data.items || []).length} 个因子`;
    case 'get_factor_series':
      return `${data.symbol ?? ''} ${data.factor?.id ?? ''} · ${data.stats?.count ?? 0} 个点`;
    case 'get_universe_ranking':
      return `${data.sort ?? ''} · ${(data.items || []).length} 只 · 首位 ${(data.items || [])[0]?.name ?? '—'}`;
    case 'search_symbols':
      return `${data.total ?? 0} 个结果 · ${(data.items || []).slice(0, 3).map((item: any) => item.name).join(' / ') || '无'}`;
    default:
      return '工具执行完成';
  }
}

function argsPreview(raw: string): string {
  if (!raw) return '{}';
  return raw.length > 500 ? `${raw.slice(0, 500)}…` : raw;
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
  const traceId = useRef(0);
  const runningRef = useRef(false);
  const convoRef = useRef<LlmApiMessage[]>([SYSTEM_MESSAGE]);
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
    convoRef.current = [SYSTEM_MESSAGE];
    setChatError(null);
    setInput('');
    setConversationVersion((v) => v + 1);
  };

  const updateAssistant = (assistantId: number, updater: (message: AgentMessage) => AgentMessage) => {
    setMessages((prev) => prev.map((message) => (message.id === assistantId ? updater(message) : message)));
  };

  const addTrace = (assistantId: number, trace: AgentTrace) => {
    updateAssistant(assistantId, (message) => ({
      ...message,
      traces: [...(message.traces || []), trace],
    }));
  };

  const patchTrace = (assistantId: number, id: string, patch: Partial<AgentTrace>) => {
    updateAssistant(assistantId, (message) => ({
      ...message,
      traces: (message.traces || []).map((trace) => (trace.id === id ? { ...trace, ...patch } : trace)),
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
    setTurnStatus('正在请求 LLM…');

    const userMessage: AgentMessage = { id: ++messageId.current, role: 'user', content: text };
    const assistantId = ++messageId.current;
    const placeholder: AgentMessage = { id: assistantId, role: 'assistant', content: '', traces: [] };
    setMessages((prev) => [...prev, userMessage, placeholder]);
    setConversationVersion((v) => v + 1);

    const turnConvo: LlmApiMessage[] = [...convoRef.current, { role: 'user', content: text }];
    try {
      let finalText = '';
      let exhausted = false;
      for (let round = 0; round < 7; round += 1) {
        setTurnStatus(round === 0 ? '正在请求 LLM…' : `模型正在分析工具结果（第 ${round + 1} 轮）…`);
        const response = await window.tdxview.llm.chat({
          messages: turnConvo,
          tools: AGENT_TOOLS,
          temperature: 0.2,
        });
        if (response.content && response.toolCalls.length === 0) {
          finalText = response.content.trim();
          break;
        }
        if (response.toolCalls.length === 0) {
          finalText = response.content.trim() || '模型没有返回可显示内容，请重试。';
          break;
        }
        const calls = response.toolCalls.map((call, idx) => ({
          ...call,
          id: call.id || `call-${round}-${idx}`,
        }));
        turnConvo.push({
          role: 'assistant',
          content: response.content || null,
          tool_calls: calls.map((call) => ({
            id: call.id,
            type: 'function',
            function: { name: call.name, arguments: call.arguments },
          })),
        });
        if (response.content) {
          updateAssistant(assistantId, (message) => ({ ...message, content: response.content }));
        }
        for (const call of calls) {
          const id = `trace-${++traceId.current}`;
          addTrace(assistantId, {
            id,
            name: call.name,
            args: argsPreview(call.arguments),
            round: round + 1,
            status: 'running',
          });
          setTurnStatus(`正在执行本地工具：${call.name}…`);
          let result: unknown = null;
          let errorText: string | null = null;
          try {
            result = await executeAgentTool(call.name, call.arguments);
          } catch (err) {
            errorText = cleanError(err);
          }
          if (errorText) {
            patchTrace(assistantId, id, { status: 'error', error: errorText, summary: '工具执行失败' });
            turnConvo.push({
              role: 'tool',
              tool_call_id: call.id,
              name: call.name,
              content: JSON.stringify({ error: errorText }),
            });
          } else {
            const summary = summarizeToolResult(call.name, result);
            const json = JSON.stringify(result ?? null);
            const content = json.length > 40000 ? `${json.slice(0, 40000)}…（结果过长，已截断）` : json;
            patchTrace(assistantId, id, {
              status: 'done',
              summary,
              resultPreview: content.length > 5000 ? `${content.slice(0, 5000)}…` : content,
            });
            turnConvo.push({ role: 'tool', tool_call_id: call.id, name: call.name, content });
          }
        }
        if (round === 6) exhausted = true;
      }
      if (!finalText) {
        finalText = exhausted
          ? '已达到 7 轮工具调用上限；请缩小问题范围或补充约束后再试。'
          : '模型没有返回最终文本，请重试。';
      }
      turnConvo.push({ role: 'assistant', content: finalText });
      convoRef.current = turnConvo.length > 70
        ? [SYSTEM_MESSAGE, ...turnConvo.slice(-60).filter((message) => message.role !== 'system')]
        : turnConvo;
      updateAssistant(assistantId, (message) => ({ ...message, content: finalText }));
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
    <div className="factor-modal agent-modal" role="dialog" aria-modal="true" aria-label="AI 因子研究员">
      <header className="factor-header agent-header">
        <div className="factor-header-title">
          <span className="factor-header-icon"><Bot size={20} /></span>
          <div>
            <div className="factor-header-kicker">Factor Research Copilot · Tool-using Agent</div>
            <h1>AI 因子研究员 <span>Local-factor Agent</span></h1>
          </div>
        </div>
        <div className={`agent-llm-pill ${llmConfig?.configured ? 'connected' : ''}`}>
          <span className="agent-llm-dot" />
          {llmConfig?.configured
            ? `LLM 可用 · ${activeProvider?.id} / ${llmConfig.activeModel}`
            : configLoading ? '读取 LLM 配置…' : 'LLM 尚未配置'}
        </div>
        <div className="agent-header-privacy">行情与因子计算在本机；仅对话请求经主进程发往你配置的 LLM</div>
        <button className="iconbtn agent-close" title="关闭 AI 研究（Esc）" aria-label="关闭 AI 研究" onClick={onClose}>
          <X size={19} />
        </button>
      </header>

      <div className="agent-body">
        <section className="agent-main">
          <div className="agent-chat" ref={chatScrollRef} data-conversation-version={conversationVersion}>
            {messages.length === 0 && (
              <div className="agent-empty">
                <span className="agent-empty-icon"><Sparkles size={24} /></span>
                <h2>让 Agent 用本地因子数据回答</h2>
                <p>
                  它会先查因子目录、IC/ICIR、滚动 ICIR 与错位回测，再给出结论。不会凭记忆编造数据；
                  所有工具都是只读本机 worker。
                </p>
                <div className="agent-capabilities">
                  <span><Check size={12} /> 158 因子搜索与比较</span>
                  <span><Check size={12} /> IC / ICIR 是否随时间变差</span>
                  <span><Check size={12} /> 错位轮动的因子选择与净值</span>
                  <span><Check size={12} /> 个股因子暴露与排行</span>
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
                    {message.role === 'assistant' && message.traces && message.traces.length > 0 && (
                      <div className="agent-traces">
                        {message.traces.map((trace) => (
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
                    )}
                    {message.content && <div className="agent-message-text">{message.content}</div>}
                    {running && isLast && message.role === 'assistant' && (
                      <div className="agent-thinking">
                        <span className="agent-spinner" /> {turnStatus || '正在研究…'}
                      </div>
                    )}
                    {!message.content && !running && message.role === 'assistant' && !message.error && !message.traces?.length && (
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
              placeholder={llmConfig?.configured ? '问一个因子研究问题，例如：ROC20 与 RSQR20 的滚动 ICIR 最近谁更稳定？' : '请先在右侧「管理模型提供商」中配置模型与 API Key，然后开始研究…'}
              rows={2}
              spellCheck={false}
              disabled={running}
            />
            <div className="agent-composer-actions">
              <span>Enter 发送 · Shift+Enter 换行 · 最多 7 轮工具调用</span>
              <button className="btn btn-primary btn-small agent-send" disabled={running || !input.trim() || !llmConfig?.configured} onClick={() => void submitPrompt()}>
                <Send size={13} /> {running ? '研究进行中…' : '发送'}
              </button>
            </div>
          </div>
        </section>

        <aside className="agent-side">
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
            <p>Agent 只调用本地只读工具，不连接券商、不下单；不会执行文件或任意网络工具。模型输出可能有误，请以工具结果与原始数据为准。</p>
            <p>ICIR 为日度 RankIC 均值 / 样本标准差（未年化）；轮动信号默认错位 2 个交易日，仅使用 IC cutoff 及之前的数据。</p>
            <p>固定最新成交额前 300 只样本池会带来幸存者偏差；未复权，未建模交易约束。历史回测不代表未来。</p>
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
