import type { LlmApiMessage, LlmToolDefinition } from '../types';
import { AGENT_TOOLS, executeAgentTool } from './agentTools';

/**
 * LLM research team orchestration.
 *
 * The renderer owns this workflow; the Electron main process only proxies
 * OpenAI-compatible chat/tool calls and keeps provider keys out of the page.
 * Every role gets its own system prompt, tool subset and call budget, and
 * returns a separately visible contribution for the final lead to synthesize.
 */

export type TeamMode = 'team' | 'quick';
export type AgentRoleId = 'lead' | 'scout' | 'validator' | 'redteam';
export type TeamStepStatus = 'pending' | 'running' | 'done' | 'error';

export interface TeamRoleDef {
  id: AgentRoleId;
  label: string;
  short: string;
  duty: string;
}

export const TEAM_ROLES: TeamRoleDef[] = [
  { id: 'lead', label: '研究负责人', short: '负责人', duty: '拆解任务、分派、综合与最终判断' },
  { id: 'scout', label: '因子侦探', short: '侦探', duty: '检索内置/自研因子，提出候选与假设' },
  { id: 'validator', label: '验证工程师', short: '验证', duty: '用 IC/ICIR、回测与轮动取本地证据' },
  { id: 'redteam', label: '反方审稿人', short: '红队', duty: '挑战口径、过拟合、证据缺口与过度结论' },
];

export function roleLabel(role: AgentRoleId): string {
  return TEAM_ROLES.find((item) => item.id === role)?.label || role;
}

export interface AgentTrace {
  id: string;
  name: string;
  args: string;
  round: number;
  status: 'running' | 'done' | 'error';
  summary?: string;
  resultPreview?: string;
  error?: string;
}

export interface TeamStep {
  id: string;
  role: AgentRoleId;
  title: string;
  task: string;
  status: TeamStepStatus;
  content: string;
  traces: AgentTrace[];
  error?: string;
}

export interface TeamRun {
  mode: TeamMode;
  planSummary: string;
  steps: TeamStep[];
  final: string;
}

export interface TeamObserver {
  onStatus?: (text: string | null) => void;
  onStep?: (step: TeamStep) => void;
}

interface TeamAssignment {
  role: 'scout' | 'validator' | 'redteam';
  task: string;
}

interface TeamPlan {
  route: TeamMode;
  objective: string;
  summary: string;
  assignments: TeamAssignment[];
}

const DEFAULT_TASKS: Record<TeamAssignment['role'], string> = {
  scout: '从内置 Alpha158 与已登记自研因子中找出 3–6 个与问题最相关的候选，并说明每个候选的机制假设；只核实存在性和元数据。',
  validator: '对候选逐个做最近一段历史的 IC/ICIR 取证；选 1–2 个最相关候选运行单因子回测，并对同组候选运行一次错位轮动。报告完整参数与限制。',
  redteam: '检查证据是否足以支持团队结论，重点看样本区间、多重检验、过拟合、未来数据、幸存者偏差、成本、标签口径和“已验证/可交易”措辞。给出通过/降级/驳回。',
};

const DATA_BOUNDARY = `研究数据边界（所有角色都必须遵守）：
- 本地快照截至 2026-12-18，是静态历史仓库；实盘/实时信息不在因子研究范围内。
- 因子研究口径：每日按当日成交额取前 N 只的历史 PIT 动态样本池；后复权 HFQ；标签按市场交易日历，缺 bar 为 NaN。
- 仓库仅含当前上市标的：退市历史缺失；停牌约束未完整建模；ST 历史状态未知；历史行业与市值/风格中性化未完整接入；幸存者偏差未消除。涨跌停目前只有板块标准比例的近似诊断与可选约束 gate（requireTradability 默认关闭，影子门默认只诊断）；ST/退 等规则未知行已在约束回测中保守剔除，但不能当作 G0b 已补齐。
- 现有自动研究（legacy auto）一次调用已看过训练/验证/留出，只能算“自动闸门”；不是严格 G4，不可写成“已验证、可实盘、稳赚、未来有效”。
- 严格研究 P2 已实现：screen 只用训练 + 验证（候选只算 screened），freeze 后才可 reveal 当前快照留出；同一快照 reveal 只允许一次（HOLDOUT_CONSUMED），事件写入哈希链台账。get_research_state.strictP2 会给批次摘要、nextActions、holdoutConsumed 和最新批次候选级详情；holdoutConsumed=true、未 reveal 或仅有 screened/frozen 时，绝不能写成通过留出或严格验证；即使 reveal 通过，G0b 未 ready 时最高也只是 research_candidate，不是交易信号。若快照留出已被 legacy auto 消费，正确行动是等下一个快照重新 screen/freeze，不要试图绕过。
- 所有数字和事实必须来自本轮工具结果；工具没有返回的数字不编造。没有工具证据时明确写“待验证”。`;

const PLANNER_PROMPT = `你是 TDXView 因子研究团队的「研究负责人」，负责先判断这个请求应该由谁处理。

团队编制：
- lead 研究负责人：拆解问题、分派、最终综合，不亲自取数。
- scout 因子侦探：只能搜索目录（内置 Alpha158 + 已登记自研 OF_...@version）和股票代码，找候选因子，不评价历史表现。
- validator 验证工程师：使用只读工具查因子详情、单因子回测、错位轮动、个股因子暴露/序列、排行；负责取数字证据。
- redteam 反方审稿人：独立检查口径、过拟合、证据缺口和过度结论，可以做小范围复核。

${DATA_BOUNDARY}

路由规则：
- route="quick"：概念解释、定义、简单对话、无需读取本地数据；由一个综合研究员直接回答（仍可用只读工具）。
- route="team"：需要查因子表现、候选比较、回测/轮动、个股当前因子暴露、解释已有研究，或用户问“接下来应该做什么”。这类问题必须让 scout → validator → redteam 协作。
- 拿不准时选 team，不要为了省调用把研究问题降级为 quick。

只输出一个 JSON 对象，不要 Markdown 代码块，不要额外解释：
{
  "route": "team 或 quick",
  "objective": "一句话重述用户目标",
  "summary": "用中文给用户看的一句话分工说明",
  "assignments": [
    {"role": "scout", "task": "给因子侦探的具体任务"},
    {"role": "validator", "task": "给验证工程师的具体取证任务与参数"},
    {"role": "redteam", "task": "给反方审稿人的具体审查问题"}
  ]
}
team 路由必须含三个 assignments；quick 路由 assignments 可为空。`;

const QUICK_PROMPT = `你是 TDXView 的「AI 因子研究员」（负责人的直答模式），用只读工具帮助用户理解因子研究、Qlib Alpha158、已登记自研因子、IC/ICIR、回测和风险。

工作规则：
1. 问概念解释可以直答；只要涉及“当前数据/哪些因子/IC-IR/回测/个股/下一步”，必须先调用工具取证，不得凭记忆报数字。
2. 所有数字和事实必须来自本轮工具结果。给出使用建议前，用 get_factor_detail、run_factor_backtest 或 run_factor_rotation 取证，并报告区间、参数和风险。
3. 用户提到股票名称时先用 search_symbols 解析成 CN.SH / CN.SZ / CN.BJ，再用个股快照或序列工具。
4. 因子 ID：Alpha158 用裸 ID（如 ROC20）；自研必须用 search_factors 返回的完整 OF_...@version。不要猜版本。
5. 区分“历史统计事实”和“推测/假设”。不承诺收益、不把自动闸门写成严格验证。
6. 最终答复用中文，结构：结论 / 关键证据 / 风险与局限 / 下一步应该做什么。不要粘贴大段原始 JSON。

${DATA_BOUNDARY}`;

const SCOUT_PROMPT = `你是 TDXView 因子研究团队的「因子侦探」。只负责找到与问题最相关的候选因子和可证伪假设，不负责宣布有效性，不做回测判断。

可用工具：search_factors、search_symbols。先搜索再回答；搜索结果里有 id、title、category、expression、description、source；自研因子的 id 是完整的 OF_...@version，必须原样保留。

任务：
- 按用户问题和负责人分配的任务，调用 search_factors 1–4 次（可搜动量、波动、量价、成交额、流动性、反转、质量、自研等关键词，或用具体 ID）；
- 只从工具返回的因子里选 3–6 个候选；若用户点名某因子，核实它是否存在；
- 对每个候选说明“为什么值得验证”的机制假设，不要把假设写成事实；
- 可提示验证工程师优先看哪些因子、用什么窗口/持有期/benchmark，但不要编造 IC。

输出结构：
1. 候选清单：factor ID — 机制假说（每条注明内置/自研）
2. 搜索证据：用了哪些 query、返回了什么
3. 需要验证工程师回答的问题
4. 未找到或需要用户补充的点

没有工具证据的 ID 不要输出。全部用中文。`;

const VALIDATOR_PROMPT = `你是 TDXView 因子研究团队的「验证工程师」。你只根据本地只读工具结果取证，不做最终买卖建议，不改规则。

可用工具：get_factor_detail、run_factor_backtest、run_factor_rotation、get_symbol_factor_snapshot、get_factor_series、get_universe_ranking、search_symbols、search_factors、get_research_state。

任务：
1. 对因子侦探给出的每个候选，调 get_factor_detail 取得 RankIC、ICIR、覆盖率、分组和近期 IC；因子明确不存在就记为失败，不辩解。
2. 选与问题最相关的 1–2 个候选运行 run_factor_backtest（明确 horizon、topPct、costBps、window；默认 universeSize=300）。
3. 若问题是“比较多个因子/因子轮动/接下来怎么选”，对同一组候选运行 run_factor_rotation（signalLag≥2、窗口、rollingWindow、topK、成本都写清楚）。
4. 个股问题先 search_symbols，再调 get_symbol_factor_snapshot 或 get_factor_series；不要混淆单标的与横截面证据。
5. 用 get_research_state 看既有自动研究与 strictP2：legacy auto 已看过留出，不是严格验收；若存在 latestBatchDetail，引用候选的 status、gateFailed、entryConstrainedExcess、exitDelayedExcess 与 holdoutConsumed，不要把 screened/frozen 说成已通过留出。若 holdoutConsumed 或当前快照没有可用批次，下一步应是新快照重新 screen/freeze 或补 G0b 数据，不是重复 reveal。
6. 报告每个数字的来源工具和完整参数；不要用“很好/优秀因子”这种空泛词。缺数据就写“工具没有返回/无法验证”。

输出结构：
1. 已取证（候选 → 关键数字、窗口、参数）
2. 交叉证据或轮动结果（如有）
3. 证据不足/失败原因
4. 适合交给红队挑战的三个点

全部用中文。`;

const REDTEAM_PROMPT = `你是 TDXView 因子研究团队的独立「反方审稿人」。你的职责是阻止团队把不充分证据说成有效结论，而不是附和。

可用工具：get_factor_detail、get_research_state。只在确有遗漏时小范围复核，不要重复运行大回测。

逐项检查：
- 样本区间是否足够、有没有挑选有利窗口；多重检验/反复试验有没有被忽略；
- 是否使用未来数据、错的标签持有期（应为市场交易日历 + t+1 入场）、错的样本池或复权方式；
- 是否忽略退市缺失、停牌/涨跌停不可交易、成本、换手、幸存者偏差、行业/市值风格暴露；
- 是否把 strict P2 的 screened/frozen（未 reveal）写成“通过留出/严格验证”，或忽略 holdoutConsumed、G0b 未就绪、规则未知行与可选约束门槛；
- 是否把“自动研究闸门通过”或“历史回测为正”写成“验证通过/可实盘”；
- 结论是否超出工具证据；有没有缺失关键数字。

给出：
1. 证据检查表：每项写 成立 / 需补证 / 不成立，并引用具体数字或工具缺口；
2. 红队判决：pass（最多只允许继续研究）/ downgrade（降级为假设）/ reject（驳回当前结论）；
3. 若通过或降级，明确下一道最关键的验证；
4. 不得提出修改规则或绕过留出锁定。

全部用中文。`;

const SYNTHESIS_PROMPT = `你是 TDXView 因子研究团队的「研究负责人」，现在负责把团队取证结果综合成给用户的最终答复。你不能调用工具，也不能编造团队报告之外的数字。

强制规则：
- 以验证工程师的工具结果为主要证据，因子侦探只提供候选，红队有最终否决/降级权；如果红队判 reject 或 downgrade，最终结论必须降级，不能忽略。
- 所有关键数字带上区间、参数和指标名；不要把 IC 均值写成未来收益，不承诺收益，不把历史统计当投资建议。
- 必须说明研究边界：当前快照、HFQ+历史 PIT、退市缺失、停牌/历史 ST/行业/市值未完整建模；涨跌停只有板块标准比例近似诊断与可选约束 gate（默认关闭），G0b 未 ready。现有自动研究是 legacy auto、已经看过留出，不是严格 G4；严格 P2 已有 screen→freeze→reveal 与留出锁定，但若 strictP2 显示 holdoutConsumed=true、未 reveal 或只有 screened/frozen，不能写成通过留出；即使通过，最高也只是 research_candidate，不是交易信号。若用户问“下一步”，优先给出不污染留出的行动。
- 若证据不足，直说证据不足；不要为了给出答案而补编结论。
- 用户问的是“我该做什么”时，必须给出具体负责人、动作和完成标准，不要只罗列工具。

用中文输出以下 Markdown 结构（不要代码块包住整个答复）：
## 结论
## 团队依据
## 风险与限制
## 你现在应该做什么`;

function clipText(value: unknown, max = 8000): string {
  const text = typeof value === 'string' ? value : String(value ?? '');
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

export function argsPreview(raw: string): string {
  if (!raw) return '{}';
  return raw.length > 500 ? `${raw.slice(0, 500)}…` : raw;
}

export function summarizeToolResult(name: string, result: unknown): string {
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
    case 'get_research_state':
      return `${data.roundCount ?? '—'} 轮 · ${data.trialCount ?? '—'} trial · 最新 ${data.rounds?.[0]?.gatePassed ?? '—'}/${data.rounds?.[0]?.evaluated ?? '—'} 自动闸门`;
    default:
      return '工具执行完成';
  }
}

export function extractJsonObject(raw: string): Record<string, unknown> | null {
  const text = String(raw || '').trim();
  const candidates = [text];
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/i);
  if (fenced) candidates.push(fenced[1].trim());
  const start = text.indexOf('{');
  const end = text.lastIndexOf('}');
  if (start >= 0 && end > start) candidates.push(text.slice(start, end + 1));
  for (const candidate of candidates) {
    try {
      const value = JSON.parse(candidate);
      if (value && typeof value === 'object' && !Array.isArray(value)) return value as Record<string, unknown>;
    } catch (_) {
      // Try the next extraction strategy.
    }
  }
  return null;
}

export function parseTeamPlan(content: string): TeamPlan {
  const parsed = extractJsonObject(content);
  const rawAssignments = parsed && Array.isArray(parsed.assignments) ? parsed.assignments : [];
  const byRole = new Map<TeamAssignment['role'], string>();
  for (const item of rawAssignments) {
    if (!item || typeof item !== 'object') continue;
    const role = String((item as any).role || '') as TeamAssignment['role'];
    const task = String((item as any).task || '').trim();
    if ((role === 'scout' || role === 'validator' || role === 'redteam') && task) byRole.set(role, task);
  }
  const route = parsed && parsed.route === 'quick' ? 'quick' : 'team';
  const objective = parsed && typeof parsed.objective === 'string' ? parsed.objective.trim() : '';
  const summary = parsed && typeof parsed.summary === 'string' ? parsed.summary.trim() : '';
  const assignments: TeamAssignment[] = route === 'team'
    ? (['scout', 'validator', 'redteam'] as const).map((role) => ({
      role,
      task: byRole.get(role) || DEFAULT_TASKS[role],
    }))
    : [];
  return {
    route,
    objective: objective || '围绕用户请求进行只读因子研究',
    summary: summary || (route === 'team'
      ? '负责人已分派：侦探找候选，验证工程师取证，红队审查后由我综合。'
      : '负责人判断这是概念/简短问题，直接回答。'),
    assignments,
  };
}

function makeTraceId(stepId: string, index: number): string {
  return `${stepId}-trace-${index}`;
}

function historyDigest(history: LlmApiMessage[], maxChars = 7000): string {
  const messages = history
    .filter((message) => message.role === 'user' || message.role === 'assistant')
    .filter((message) => typeof message.content === 'string' && message.content.trim())
    .slice(-8);
  if (messages.length === 0) return '';
  const chunks = messages.map((message) => `${message.role === 'user' ? '用户' : '上一轮答复'}：${clipText(message.content, 1400)}`);
  return clipText(`最近对话（仅供理解上下文，不是证据）：\n${chunks.join('\n')}`, maxChars);
}

interface RoleLoopOptions {
  system: string;
  user: string;
  tools: LlmToolDefinition[];
  maxRounds: number;
  maxCalls: number;
  temperature: number;
  step: TeamStep;
  onStep: (step: TeamStep) => void;
  onStatus: (text: string) => void;
  statusPrefix: string;
}

async function runRoleLoop(options: RoleLoopOptions): Promise<string> {
  const convo: LlmApiMessage[] = [
    { role: 'system', content: options.system },
    { role: 'user', content: options.user },
  ];
  const traces: AgentTrace[] = [];
  const emit = (patch: Partial<TeamStep> = {}) => {
    Object.assign(options.step, patch, { traces });
    options.onStep({ ...options.step, traces: traces.map((trace) => ({ ...trace })) });
  };
  let callCount = 0;
  for (let round = 0; round < options.maxRounds; round += 1) {
    options.onStatus(`${options.statusPrefix}${round === 0 ? '正在思考…' : `正在分析工具结果（第 ${round + 1} 轮）…`}`);
    const response = await window.tdxview.llm.chat({
      messages: convo,
      tools: options.tools.length ? options.tools : undefined,
      temperature: options.temperature,
    });
    if (response.toolCalls.length === 0) {
      return (response.content || '').trim() || '角色没有返回可显示内容。';
    }
    const calls = response.toolCalls.map((call, index) => ({
      ...call,
      id: call.id || `call-${round}-${index}`,
    }));
    convo.push({
      role: 'assistant',
      content: response.content || null,
      tool_calls: calls.map((call) => ({
        id: call.id,
        type: 'function',
        function: { name: call.name, arguments: call.arguments },
      })),
    });
    for (const call of calls) {
      const trace: AgentTrace = {
        id: makeTraceId(options.step.id, traces.length + 1),
        name: call.name,
        args: argsPreview(call.arguments),
        round: round + 1,
        status: 'running',
      };
      traces.push(trace);
      emit();
      options.onStatus(`${options.statusPrefix}正在调用本地工具 ${call.name}…`);
      if (callCount >= options.maxCalls) {
        Object.assign(trace, { status: 'error', summary: '本轮角色工具预算已用尽', error: '工具预算用尽' });
        emit();
        convo.push({
          role: 'tool', tool_call_id: call.id, name: call.name,
          content: JSON.stringify({ error: '本轮角色工具预算已用尽，请基于已得到的证据收束回答。' }),
        });
        continue;
      }
      callCount += 1;
      try {
        const result = await executeAgentTool(call.name, call.arguments);
        const summary = summarizeToolResult(call.name, result);
        const json = JSON.stringify(result ?? null);
        const content = json.length > 40000 ? `${json.slice(0, 40000)}…（结果过长，已截断）` : json;
        Object.assign(trace, {
          status: 'done',
          summary,
          resultPreview: content.length > 5000 ? `${content.slice(0, 5000)}…` : content,
        });
        emit();
        convo.push({ role: 'tool', tool_call_id: call.id, name: call.name, content });
      } catch (err) {
        const text = err instanceof Error ? err.message : String(err);
        Object.assign(trace, { status: 'error', summary: '工具执行失败', error: text });
        emit();
        convo.push({
          role: 'tool', tool_call_id: call.id, name: call.name,
          content: JSON.stringify({ error: text }),
        });
      }
    }
  }
  return `已达到该角色的 ${options.maxRounds} 轮工具调用上限；基于现有证据收束或标记证据不足。`;
}

function makeStep(id: string, role: AgentRoleId, title: string, task: string): TeamStep {
  return { id, role, title, task, status: 'pending', content: '', traces: [] };
}

function toolsNamed(names: string[]): LlmToolDefinition[] {
  return AGENT_TOOLS.filter((tool) => names.includes(tool.function.name));
}

const SCOUT_TOOLS = toolsNamed(['search_factors', 'search_symbols']);
const VALIDATOR_TOOLS = toolsNamed([
  'search_factors', 'get_factor_detail', 'run_factor_rotation', 'run_factor_backtest',
  'get_symbol_factor_snapshot', 'get_factor_series', 'get_universe_ranking', 'search_symbols',
  'get_research_state',
]);
const REDTEAM_TOOLS = toolsNamed(['get_factor_detail', 'get_research_state']);

function stepTask(plan: TeamPlan, role: TeamAssignment['role']): string {
  return plan.assignments.find((item) => item.role === role)?.task || DEFAULT_TASKS[role];
}

export async function runAgentTeam(input: {
  question: string;
  history: LlmApiMessage[];
  observer?: TeamObserver;
}): Promise<TeamRun> {
  const observer = input.observer || {};
  const history = historyDigest(input.history);
  const questionBlock = `${history ? `${history}\n\n` : ''}用户当前请求：${input.question}`;

  // 1. Lead triages and creates the team plan.
  observer.onStatus?.('研究负责人正在分派任务…');
  const plannerResponse = await window.tdxview.llm.chat({
    messages: [
      { role: 'system', content: PLANNER_PROMPT },
      { role: 'user', content: questionBlock },
    ],
    temperature: 0.1,
  });
  const plan = parseTeamPlan(plannerResponse.content);

  if (plan.route === 'quick') {
    const step = makeStep('quick', 'lead', '研究负责人直接处理', '负责人判断为概念/简短问题，直接使用只读工具回答。');
    step.status = 'running';
    observer.onStep?.({ ...step, traces: [] });
    const content = await runRoleLoop({
      system: QUICK_PROMPT, user: questionBlock, tools: AGENT_TOOLS,
      maxRounds: 5, maxCalls: 12, temperature: 0.2, step,
      onStep: observer.onStep || (() => {}),
      onStatus: observer.onStatus || (() => {}),
      statusPrefix: '研究负责人：',
    });
    const finished: TeamStep = { ...step, status: 'done', content: '', traces: step.traces };
    observer.onStep?.(finished);
    return { mode: 'quick', planSummary: plan.summary, steps: [finished], final: content };
  }

  const planStep: TeamStep = {
    id: 'lead-plan', role: 'lead', title: '任务分派', task: `目标：${plan.objective}`,
    status: 'done', content: `${plan.summary}\n\n${plan.assignments.map((item) => `• ${roleLabel(item.role)}：${item.task}`).join('\n')}`,
    traces: [],
  };
  const steps: TeamStep[] = [planStep];
  observer.onStep?.(planStep);

  // 2. Scout finds candidate factors from the real catalog (built-in + custom).
  const scoutStep = makeStep('scout', 'scout', '候选假设', stepTask(plan, 'scout'));
  scoutStep.status = 'running';
  steps.push(scoutStep);
  observer.onStep?.(scoutStep);
  let scoutText = '';
  try {
    scoutText = await runRoleLoop({
      system: SCOUT_PROMPT,
      user: `${questionBlock}\n\n负责人目标：${plan.objective}\n你的任务：${stepTask(plan, 'scout')}\n请先用 search_factors（和必要的 search_symbols）取证，只选工具实际返回的因子。`,
      tools: SCOUT_TOOLS, maxRounds: 3, maxCalls: 6, temperature: 0.25,
      step: scoutStep, onStep: observer.onStep || (() => {}), onStatus: observer.onStatus || (() => {}),
      statusPrefix: '因子侦探',
    });
    scoutStep.status = 'done'; scoutStep.content = scoutText;
  } catch (err) {
    scoutStep.status = 'error'; scoutStep.error = err instanceof Error ? err.message : String(err);
    scoutStep.content = `因子侦探调用失败：${scoutStep.error}`;
  }
  observer.onStep?.({ ...scoutStep, traces: scoutStep.traces.map((trace) => ({ ...trace })) });

  // 3. Validator gets the scout's candidates and must produce tool-backed numbers.
  const validatorStep = makeStep('validator', 'validator', '本地证据验证', stepTask(plan, 'validator'));
  validatorStep.status = 'running';
  steps.push(validatorStep);
  observer.onStep?.(validatorStep);
  let validatorText = '';
  try {
    validatorText = await runRoleLoop({
      system: VALIDATOR_PROMPT,
      user: `${questionBlock}\n\n负责人目标：${plan.objective}\n你的任务：${stepTask(plan, 'validator')}\n\n因子侦探报告（只作候选与待验证问题，不是证据）：\n${clipText(scoutText, 9000) || '（侦探未能产出候选）'}\n\n请直接用工具核验，数字以你的工具结果为准。`,
      tools: VALIDATOR_TOOLS, maxRounds: 4, maxCalls: 10, temperature: 0.15,
      step: validatorStep, onStep: observer.onStep || (() => {}), onStatus: observer.onStatus || (() => {}),
      statusPrefix: '验证工程师：',
    });
    validatorStep.status = 'done'; validatorStep.content = validatorText;
  } catch (err) {
    validatorStep.status = 'error'; validatorStep.error = err instanceof Error ? err.message : String(err);
    validatorStep.content = `验证工程师调用失败：${validatorStep.error}`;
  }
  observer.onStep?.({ ...validatorStep, traces: validatorStep.traces.map((trace) => ({ ...trace })) });

  // 4. Independent red team challenges the evidence (and may spot-check).
  const redStep = makeStep('redteam', 'redteam', '反方审查', stepTask(plan, 'redteam'));
  redStep.status = 'running';
  steps.push(redStep);
  observer.onStep?.(redStep);
  let redText = '';
  try {
    redText = await runRoleLoop({
      system: REDTEAM_PROMPT,
      user: `${questionBlock}\n\n负责人目标：${plan.objective}\n你的任务：${stepTask(plan, 'redteam')}\n\n因子侦探候选（非证据）：\n${clipText(scoutText, 5000) || '（无）'}\n\n验证工程师证据：\n${clipText(validatorText, 14000) || '（验证未完成）'}\n\n请独立审查；只有必要时用 get_factor_detail 或 get_research_state 复核。`,
      tools: REDTEAM_TOOLS, maxRounds: 2, maxCalls: 3, temperature: 0.25,
      step: redStep, onStep: observer.onStep || (() => {}), onStatus: observer.onStatus || (() => {}),
      statusPrefix: '反方审稿人：',
    });
    redStep.status = 'done'; redStep.content = redText;
  } catch (err) {
    redStep.status = 'error'; redStep.error = err instanceof Error ? err.message : String(err);
    redStep.content = `反方审稿人调用失败：${redStep.error}`;
  }
  observer.onStep?.({ ...redStep, traces: redStep.traces.map((trace) => ({ ...trace })) });

  // 5. Lead synthesizes. If a specialist failed, the failure is still visible.
  observer.onStatus?.('研究负责人正在综合团队结论…');
  const failedSections = steps
    .filter((step) => step.status === 'error')
    .map((step) => `${roleLabel(step.role)} 失败：${step.error || step.content}`);
  const synthesisInput = `${questionBlock}

负责人计划：${plan.objective}

【因子侦探】${plan.assignments.find((item) => item.role === 'scout')?.task || ''}
${clipText(scoutText, 6000) || '（未产出）'}

【验证工程师】${plan.assignments.find((item) => item.role === 'validator')?.task || ''}
${clipText(validatorText, 16000) || '（未产出）'}

【反方审稿人】${plan.assignments.find((item) => item.role === 'redteam')?.task || ''}
${clipText(redText, 8000) || '（未产出）'}

${failedSections.length ? `【失败记录】\n${failedSections.join('\n')}` : ''}

请综合。若红队判 downgrade/reject，最终结论必须随之降级。`;
  const synthesis = await window.tdxview.llm.chat({
    messages: [
      { role: 'system', content: SYNTHESIS_PROMPT },
      { role: 'user', content: synthesisInput },
    ],
    temperature: 0.2,
  });
  const final = (synthesis.content || '').trim() || '负责人未返回综合结论。';
  return { mode: 'team', planSummary: plan.summary, steps, final };
}
