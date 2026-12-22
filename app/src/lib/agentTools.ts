import type { LlmToolDefinition } from '../types';

/**
 * LLM tools exposed to the factor-research agent.
 *
 * Every tool is a thin, read-only wrapper over the local worker.  There is no
 * shell, filesystem, browser or generic HTTP tool: the model can only ask the
 * already-existing local factor / market-data APIs and receives compact JSON.
 */

export const AGENT_TOOLS: LlmToolDefinition[] = [
  {
    type: 'function',
    function: {
      name: 'search_factors',
      description:
        '在 158 个内置 Qlib Alpha158 因子中按 ID、中文标题、描述、表达式或分类搜索，返回精简元数据。确定候选因子 ID 时先用它，不要凭空编造。',
      parameters: {
        type: 'object',
        properties: {
          query: { type: 'string', description: '搜索词，如 ROC、动量、波动、Rsquare；空字符串返回示例因子。' },
          limit: { type: 'integer', minimum: 1, maximum: 12, description: '最多返回多少个因子，默认 6。' },
        },
        required: ['query'],
        additionalProperties: false,
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'get_factor_detail',
      description:
        '获取指定因子的完整历史评价摘要：RankIC、ICIR、IC 正收益率、五分组多空、覆盖率、最新截面排名前/后若干标的和近端 IC 日期序列。',
      parameters: {
        type: 'object',
        properties: {
          factor: { type: 'string', description: '因子 ID，例如 ROC20、RSQR20。' },
          window: { type: 'integer', minimum: 20, maximum: 300, description: '评价最近多少个有效交易日，默认 120。' },
          limit: { type: 'integer', minimum: 5, maximum: 60, description: '最新截面排名行数，默认 30。' },
        },
        required: ['factor'],
        additionalProperties: false,
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'run_factor_rotation',
      description:
        '运行“错位因子轮动”回测：每个调仓日只使用 cutoff 日及之前的滚动 RankIC，按滚动 ICIR 选前 K 个正 IC 因子，等权合成百分位排名并做多头部股票。返回滚动 IC/ICIR 摘要、轮动净值指标和调仓期选因子记录。这是研究 IC/IR 变化与因子选择的主要工具。',
      parameters: {
        type: 'object',
        properties: {
          factors: {
            type: 'array',
            items: { type: 'string' },
            maxItems: 24,
            description: '候选因子 ID，最多 24 个。省略时用系统默认的 16 个跨类别候选。',
          },
          horizon: { type: 'integer', enum: [1, 5, 10, 20, 40], description: '持有/调仓周期（交易日），默认 5。' },
          topPct: { type: 'number', enum: [0.1, 0.2, 0.3, 0.5], description: '每期做多综合排名最高的比例，默认 0.2。' },
          rollingWindow: { type: 'integer', minimum: 10, maximum: 120, description: '滚动 IC/ICIR 的 IC 观测窗口，默认 40。' },
          topKFactors: { type: 'integer', minimum: 1, maximum: 5, description: '每个调仓日选多少个正 IC 候选，默认 3。' },
          signalLag: { type: 'integer', minimum: 2, maximum: 20, description: '信号错位交易日数；q 后保证不使用未来 IC。' },
          window: { type: 'integer', minimum: 60, maximum: 500, description: '回测最近多少个有效交易日，默认 240。' },
          costBps: { type: 'number', minimum: 0, maximum: 200, description: '每期双边成本（bp），默认 20。' },
        },
        additionalProperties: false,
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'run_factor_backtest',
      description: '对单个因子运行动量式横截面回测（做多因子值最高比例，持有 horizon 日），返回收益/回撤/夏普/换手成本等指标。用于与错位多因子轮动作对比。',
      parameters: {
        type: 'object',
        properties: {
          factor: { type: 'string', description: '因子 ID，例如 ROC20。' },
          horizon: { type: 'integer', enum: [1, 5, 10, 20, 40], description: '持有周期，默认 5。' },
          topPct: { type: 'number', enum: [0.1, 0.2, 0.3, 0.5], description: '做多头部比例，默认 0.2。' },
          costBps: { type: 'number', minimum: 0, maximum: 200, description: '每期成本（bp），默认 20。' },
          window: { type: 'integer', minimum: 40, maximum: 300, description: '回测最近多少有效交易日，默认 120。' },
        },
        required: ['factor'],
        additionalProperties: false,
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'get_symbol_factor_snapshot',
      description: '获取某只 A 股最新交易日的一组因子快照（值、zscore、历史百分位、覆盖率），用于评估个股当前因子暴露。symbol 必须是 CN.SH.600519 或 CN.SZ.300750 形式。',
      parameters: {
        type: 'object',
        properties: {
          symbol: { type: 'string', description: '标的 ID，CN.SH.600519 形式。' },
          factors: {
            type: 'array',
            items: { type: 'string' },
            maxItems: 12,
            description: '可选因子 ID；省略用默认 8 个代表因子。',
          },
        },
        required: ['symbol'],
        additionalProperties: false,
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'get_factor_series',
      description: '获取某只股票的某个因子最近 N 个有效日度序列（日期、因子值、收盘价，附带简单统计）。',
      parameters: {
        type: 'object',
        properties: {
          symbol: { type: 'string', description: '标的 ID，CN.SH.600519 形式。' },
          factor: { type: 'string', description: '因子 ID，例如 ROC20。' },
          limit: { type: 'integer', minimum: 20, maximum: 250, description: '返回最近多少个有效点，默认 120。' },
        },
        required: ['symbol', 'factor'],
        additionalProperties: false,
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'get_universe_ranking',
      description: '获取当前本地快照的 A 股截面排行，用于找标的或看市场广度。可选排序：amount（成交额）、change_desc（涨幅）、change_asc（跌幅）、speed_desc（最近 1 分钟涨速）、gain5m_desc（5 分钟涨幅）、turnover_desc（换手率）、amplitude_desc（振幅）。',
      parameters: {
        type: 'object',
        properties: {
          sort: {
            type: 'string',
            enum: ['amount', 'change_desc', 'change_asc', 'speed_desc', 'gain5m_desc', 'turnover_desc', 'amplitude_desc'],
            description: '排序字段，默认 change_desc。',
          },
          limit: { type: 'integer', minimum: 3, maximum: 30, description: '返回多少只，默认 10。' },
        },
        additionalProperties: false,
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'search_symbols',
      description: '按代码、名称或别名搜索 A 股标的，返回 symbol/name/price/changePct，用于把用户说的股票名解析成 CN.SH.xxxxxx 标识。',
      parameters: {
        type: 'object',
        properties: {
          query: { type: 'string', description: '股票代码、名称或简称，例如 贵州茅台、茅台、600519。' },
          limit: { type: 'integer', minimum: 1, maximum: 15, description: '最多返回多少个，默认 5。' },
        },
        required: ['query'],
        additionalProperties: false,
      },
    },
  },
];

type AnyRecord = Record<string, any>;

function argString(args: AnyRecord, key: string, required = false): string | undefined {
  const value = args[key];
  if (value == null || value === '') {
    if (required) throw new Error(`参数 ${key} 必填`);
    return undefined;
  }
  return String(value).trim();
}

function argInt(args: AnyRecord, key: string, min: number, max: number, fallback?: number): number | undefined {
  const value = args[key];
  if (value == null || value === '') return fallback;
  const number = Number(value);
  if (!Number.isInteger(number) || number < min || number > max) {
    throw new Error(`参数 ${key} 必须是 ${min} 到 ${max} 的整数`);
  }
  return number;
}

function argNumber(args: AnyRecord, key: string, min: number, max: number, fallback?: number): number | undefined {
  const value = args[key];
  if (value == null || value === '') return fallback;
  const number = Number(value);
  if (!Number.isFinite(number) || number < min || number > max) {
    throw new Error(`参数 ${key} 必须在 ${min} 到 ${max} 之间`);
  }
  return number;
}

function cleanFactorList(value: unknown, max = 24): string[] | undefined {
  if (value == null) return undefined;
  if (!Array.isArray(value)) throw new Error('factors 必须是因子 ID 数组');
  const ids: string[] = [];
  for (const item of value) {
    if (typeof item !== 'string' || !item.trim()) continue;
    const id = item.trim().toUpperCase();
    if (!ids.includes(id)) ids.push(id);
  }
  if (ids.length === 0) return undefined;
  if (ids.length > max) throw new Error(`factors 最多 ${max} 个`);
  return ids;
}

function pickMeta(item: AnyRecord): AnyRecord {
  return {
    id: item.id,
    title: item.title,
    category: item.category,
    window: item.window,
    expression: item.expression,
    description: item.description,
  };
}

async function toolSearchFactors(args: AnyRecord): Promise<AnyRecord> {
  const query = argString(args, 'query', true) || '';
  const limit = argInt(args, 'limit', 1, 12, 6)!;
  const catalog = (await window.tdxview.request('factor_catalog', {})) as AnyRecord;
  const categoryLabel: Record<string, string> = {};
  for (const group of catalog.groups || []) categoryLabel[String(group.id)] = String(group.label);
  const needle = query.trim().toLowerCase();
  let matches: AnyRecord[] = (catalog.factors || []).map((factor: AnyRecord) => ({
    ...factor,
    categoryLabel: categoryLabel[String(factor.category)] || String(factor.category || ''),
  }));
  if (needle) {
    matches = matches.filter((factor: AnyRecord) =>
      [factor.id, factor.title, factor.description, factor.expression, factor.categoryLabel]
        .some((text: unknown) => String(text || '').toLowerCase().includes(needle)),
    );
  }
  return {
    query,
    totalMatches: matches.length,
    factors: matches.slice(0, limit).map((factor: AnyRecord) => {
      const meta = pickMeta(factor);
      meta.categoryLabel = factor.categoryLabel;
      return meta;
    }),
    hint: '这是精简目录；具体历史预测能力请用 get_factor_detail 或 run_factor_rotation 验证。',
  };
}

async function toolFactorDetail(args: AnyRecord): Promise<AnyRecord> {
  const factor = argString(args, 'factor', true)!.toUpperCase();
  const windowDays = argInt(args, 'window', 20, 300, 120)!;
  const limit = argInt(args, 'limit', 5, 60, 30)!;
  const detail = (await window.tdxview.request('factor_detail', {
    factor,
    universeSize: 300,
    window: windowDays,
    limit,
  })) as AnyRecord;
  const ranking = detail.ranking || [];
  return {
    factor: pickMeta(detail.factor),
    asOf: detail.asOf,
    sample: detail.sample,
    metrics: detail.metrics,
    quantiles: detail.quantiles,
    rankingTop: ranking.slice(0, Math.min(5, ranking.length)).map((row: AnyRecord) => ({
      rank: row.rank, symbol: row.symbol, name: row.name, price: row.price,
      changePct: row.changePct, factorValue: row.factorValue, zscore: row.zscore,
    })),
    recentIc: (detail.icSeries || []).slice(-20),
    method: detail.method,
  };
}

async function toolSymbolFactorSnapshot(args: AnyRecord): Promise<AnyRecord> {
  const symbol = argString(args, 'symbol', true)!.toUpperCase();
  const factors = cleanFactorList(args.factors, 12);
  const result = (await window.tdxview.request('factor_snapshot', {
    symbol,
    factors,
  })) as AnyRecord;
  return {
    symbol: result.symbol,
    name: result.name,
    asOf: result.asOf,
    items: (result.items || []).map((item: AnyRecord) => ({
      id: item.id,
      title: item.title,
      category: item.category,
      value: item.value,
      previous: item.previous,
      zscore: item.zscore,
      percentile: item.percentile,
      latestDate: item.latestDate,
      coverage: item.coverage,
      expression: item.expression,
    })),
    method: result.method,
  };
}

async function toolFactorSeries(args: AnyRecord): Promise<AnyRecord> {
  const symbol = argString(args, 'symbol', true)!.toUpperCase();
  const factor = argString(args, 'factor', true)!.toUpperCase();
  const limit = argInt(args, 'limit', 20, 250, 120)!;
  const result = (await window.tdxview.request('factor_series', { symbol, factor, limit })) as AnyRecord;
  const points = result.points || [];
  return {
    symbol: result.symbol,
    name: result.name,
    factor: pickMeta(result.factor),
    stats: result.stats,
    coverage: result.coverage,
    points: points.slice(-30),
    hint: `只返回最后 ${Math.min(30, points.length)} 个点；统计与覆盖率为完整返回点的统计。`,
  };
}

async function toolFactorRotation(args: AnyRecord): Promise<AnyRecord> {
  const factors = cleanFactorList(args.factors, 24);
  const params: Record<string, unknown> = {
    factors,
    horizon: argInt(args, 'horizon', 1, 40, 5),
    topPct: argNumber(args, 'topPct', 0.01, 1, 0.2),
    rollingWindow: argInt(args, 'rollingWindow', 10, 120, 40),
    topKFactors: argInt(args, 'topKFactors', 1, 5, 3),
    signalLag: argInt(args, 'signalLag', 2, 20, 2),
    window: argInt(args, 'window', 60, 500, 240),
    costBps: argNumber(args, 'costBps', 0, 200, 20),
    universeSize: 300,
  };
  if (params.factors == null) delete params.factors;
  const result = (await window.tdxview.request('factor_rotation', params)) as AnyRecord;
  return {
    asOf: result.asOf,
    params: result.params,
    metrics: result.metrics,
    latestPeriods: (result.periods || []).slice(-10),
    equityTail: (result.equityCurve || []).slice(-8),
    rollingSummary: (result.rolling?.factors || []).map((item: AnyRecord) => ({
      id: item.id, title: item.title, category: item.category,
      latestIc: item.latestIc, latestIcir: item.latestIcir,
      meanIc: item.meanIc, meanIcir: item.meanIcir, timesSelected: item.timesSelected,
    })),
    rollingWindow: result.rolling?.window,
    rollingDates: {
      first: result.rolling?.dates?.[0] ?? null,
      last: result.rolling?.dates?.[result.rolling?.dates?.length - 1] ?? null,
      count: result.rolling?.dates?.length ?? 0,
    },
    method: result.method,
    hint: '完整逐日滚动 IC/ICIR 曲线与调仓表已在界面的「因子轮动」面板展示；这里仅返回摘要。',
  };
}

async function toolFactorBacktest(args: AnyRecord): Promise<AnyRecord> {
  const factor = argString(args, 'factor', true)!.toUpperCase();
  const result = (await window.tdxview.request('backtest', {
    factor,
    horizon: argInt(args, 'horizon', 1, 40, 5),
    topPct: argNumber(args, 'topPct', 0.01, 1, 0.2),
    costBps: argNumber(args, 'costBps', 0, 200, 20),
    window: argInt(args, 'window', 40, 300, 120),
    universeSize: 300,
  })) as AnyRecord;
  return {
    factor: pickMeta(result.factor),
    params: result.params,
    metrics: result.metrics,
    latestHoldings: (result.latestHoldings || []).slice(0, 8),
    equityTail: (result.equityCurve || []).slice(-8),
    method: result.method,
  };
}

async function toolUniverseRanking(args: AnyRecord): Promise<AnyRecord> {
  const allowed = new Set(['amount', 'change_desc', 'change_asc', 'speed_desc', 'gain5m_desc', 'turnover_desc', 'amplitude_desc']);
  const sort = argString(args, 'sort') || 'change_desc';
  if (!allowed.has(sort)) throw new Error('不支持的排行 sort');
  const limit = argInt(args, 'limit', 3, 30, 10)!;
  const result = (await window.tdxview.request('universe', { sort, limit })) as AnyRecord;
  return {
    sort,
    asOf: result.asOf,
    total: result.total,
    items: (result.items || []).map((item: AnyRecord) => ({
      symbol: item.symbol,
      name: item.name,
      price: item.price,
      changePct: item.changePct,
      amount: item.amount,
      speedPct: item.speedPct ?? null,
      change5mPct: item.change5mPct ?? null,
      turnoverPct: item.turnoverPct ?? null,
      amplitudePct: item.amplitudePct ?? null,
    })),
  };
}

async function toolSearchSymbols(args: AnyRecord): Promise<AnyRecord> {
  const query = argString(args, 'query', true) || '';
  const limit = argInt(args, 'limit', 1, 15, 5)!;
  const result = (await window.tdxview.request('search', { query, limit })) as AnyRecord;
  return {
    query,
    total: result.total,
    items: (result.items || []).map((item: AnyRecord) => ({
      symbol: item.symbol,
      name: item.name,
      price: item.price,
      changePct: item.changePct,
    })),
  };
}

export async function executeAgentTool(name: string, argsJson: string): Promise<unknown> {
  let args: AnyRecord = {};
  if (argsJson && argsJson.trim()) {
    try {
      const parsed = JSON.parse(argsJson);
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('arguments 必须是 JSON 对象');
      }
      args = parsed;
    } catch (err) {
      throw new Error(`工具参数不是合法 JSON 对象：${err instanceof Error ? err.message : String(err)}`);
    }
  }
  switch (name) {
    case 'search_factors':
      return toolSearchFactors(args);
    case 'get_factor_detail':
      return toolFactorDetail(args);
    case 'run_factor_rotation':
      return toolFactorRotation(args);
    case 'run_factor_backtest':
      return toolFactorBacktest(args);
    case 'get_symbol_factor_snapshot':
      return toolSymbolFactorSnapshot(args);
    case 'get_factor_series':
      return toolFactorSeries(args);
    case 'get_universe_ranking':
      return toolUniverseRanking(args);
    case 'search_symbols':
      return toolSearchSymbols(args);
    default:
      throw new Error(`未知工具：${name}`);
  }
}
