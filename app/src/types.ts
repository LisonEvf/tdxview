export type Interval = 'intraday' | '1m' | '5m' | '15m' | '30m' | '1h' | '1D' | '1W' | '1M';
export type ChartStyle = 'candles' | 'hollow' | 'line' | 'area';
export type AdjustType = 'none' | 'qfq' | 'hfq';
export type ChartScaleMode = 'linear' | 'log' | 'percent';
export type ChartLayout = 'single' | 'quad';
export type BottomTab = 'overview' | 'strategy' | 'data';
export type LeftPanel =
  | 'watchlist'
  | 'hot'
  | 'gainers'
  | 'losers'
  | 'speed'
  | 'gain5m'
  | 'turnover'
  | 'amplitude';

export interface SymbolItem {
  symbol: string;
  code: string;
  market: 'SH' | 'SZ' | 'BJ' | string;
  name: string;
  rawName?: string | null;
  price: number | null;
  change: number | null;
  changePct: number | null;
  open?: number | null;
  high?: number | null;
  low?: number | null;
  prevClose?: number | null;
  volume?: number | null;
  amount?: number | null;
  turnoverPct?: number | null;
  amplitudePct?: number | null;
  peTtm?: number | null;
  week52High?: number | null;
  week52Low?: number | null;
  barsCount?: number | null;
  tradeDate?: string | null;
  speedPct?: number | null;
  change5mPct?: number | null;
  lastMinuteAt?: string | null;
  /** Present when this item was overlaid from the opt-in live TDX upstream. */
  live?: boolean;
  source?: string | null;
  transport?: string | null;
  fetchedAt?: string | null;
}

export interface Health {
  ok: boolean;
  service: string;
  transport: string;
  warehouseRoot: string;
  dataset: string;
  hasHistory: boolean;
  asOf: string | null;
  firstDate: string | null;
  lastDate: string | null;
  dailyBars: number;
  dailySymbols: number;
  minuteRows: number;
  minuteDays: number;
  minuteFirstDate: string | null;
  minuteLastDate: string | null;
  universeCount: number;
  universeDate: string | null;
  tradingDays: number;
  tableCount: number;
  factorCount: number;
  qlibVersion: string;
  adjustType: string;
  currency: string;
  transportDescription: string;
}

export interface IngestRunSummary {
  status: 'done' | 'skipped' | 'error' | string;
  origin: 'auto' | 'manual' | string;
  targetDate?: string | null;
  startedAt?: string | null;
  finishedAt?: string | null;
  counts?: Record<string, number | string | boolean | null>;
  message?: string | null;
  error?: string | null;
  asOf?: string | null;
  dailyBars?: number | null;
  minuteRows?: number | null;
}

export interface IngestStatus {
  enabled: boolean;
  running: boolean;
  phase: string;
  origin?: string | null;
  targetDate?: string | null;
  progress: { done: number; total: number };
  message?: string | null;
  error?: string | null;
  startedAt?: string | null;
  finishedAt?: string | null;
  lastRun?: IngestRunSummary | null;
  history?: IngestRunSummary[];
  schedule?: {
    afterClose: string;
    pollSeconds: number;
    retryMinutes: number;
    maxAttemptsPerDay: number;
  };
  hasHistory?: boolean;
  asOf?: string | null;
  dailyBars?: number | null;
  warehouseRoot?: string;
}

export interface BackfillJob {
  start: string;
  end: string;
  datasets: string[];
  scope?: string;
  requestedSymbols?: number | null;
  symbols?: number;
  tradingDays?: number | null;
  missingDaily?: number | null;
  missingMinute?: number | null;
}

export interface BackfillRunSummary {
  status: 'done' | 'skipped' | 'error' | 'cancelled' | string;
  start: string;
  end: string;
  datasets: string[];
  scope?: string | null;
  symbols?: number;
  tradingDays?: number | null;
  missingDaily?: number | null;
  missingMinute?: number | null;
  counts?: Record<string, number | string | boolean | null>;
  message?: string | null;
  error?: string | null;
  startedAt?: string | null;
  finishedAt?: string | null;
  asOf?: string | null;
}

export interface BackfillStatus {
  running: boolean;
  cancelling?: boolean;
  phase: string;
  progress: {
    done: number;
    total: number;
    unit?: string;
    currentDate?: string;
  };
  message?: string | null;
  error?: string | null;
  startedAt?: string | null;
  finishedAt?: string | null;
  job?: BackfillJob | null;
  lastRun?: BackfillRunSummary | null;
  limits?: {
    minDate: string;
    maxDailyCount: number;
    afterClose: string;
  };
  hasHistory?: boolean;
  asOf?: string | null;
  dailyBars?: number | null;
}

export interface AppInfo {
  version: string;
  productName: string;
  platform: string;
  isPackaged: boolean;
  warehouseRoot: string;
  userData: string;
  electron: string;
  chrome: string;
  node: string;
  mode: string;
}

export interface SearchResult {
  query: string;
  items: SymbolItem[];
  total: number;
}

export interface UniverseResult {
  items: SymbolItem[];
  total: number;
  limit: number;
  offset: number;
  sort: string;
  asOf: string;
}

export interface Bar {
  time: string | number;
  wallTime?: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  amount?: number | null;
  average?: number | null;
}

export interface OhlcvMeta {
  symbol: string;
  name: string | null;
  interval: Interval;
  intervalLabel: string;
  barCount: number;
  returnedBars: number;
  source: string;
  sourceTable: string;
  adjustType: string;
  adjustLabel: string;
  quality: string;
  startDate: string | null;
  endDate: string | null;
  volumeUnit: string;
  note: string;
  prevClose?: number | null;
  tradeDate?: string | null;
  averageMethod?: string | null;
}

export interface OhlcvResponse {
  symbol: string;
  name: string | null;
  interval: Interval;
  bars: Bar[];
  meta: OhlcvMeta;
}

export interface FactorMeta {
  id: string;
  base: string;
  window: number | null;
  title: string;
  category: string;
  description: string;
  expression: string;
}

export interface FactorGroup {
  id: string;
  label: string;
  description: string;
  count: number;
  factors: FactorMeta[];
}

export interface FactorCatalog {
  source: string;
  qlibVersion: string;
  license: string;
  count: number;
  windows: number[];
  labelExpression: string;
  groups: FactorGroup[];
  factors: FactorMeta[];
}

export interface FactorSparkPoint {
  date: string;
  value: number;
}

export interface FactorSnapshotItem extends FactorMeta {
  value: number | null;
  previous: number | null;
  change: number | null;
  zscore: number | null;
  percentile: number | null;
  latestDate: string | null;
  spark: FactorSparkPoint[];
  coverage: number | null;
}

export interface FactorSnapshot {
  symbol: string;
  name: string | null;
  asOf: string | null;
  items: FactorSnapshotItem[];
  method: { zscoreWindow: string; percentileWindow: string; note: string };
}

export interface FactorSeries {
  symbol: string;
  name: string | null;
  factor: FactorMeta;
  points: { date: string; value: number | null; close: number | null }[];
  stats: {
    count: number;
    min: number | null;
    max: number | null;
    mean: number | null;
    std: number | null;
    last: number | null;
    latestDate: string | null;
  };
  coverage: number | null;
}

export interface FactorDetail {
  factor: FactorMeta;
  asOf: string;
  sample: {
    size: number;
    universeLabel: string;
    window: number;
    evalDays: number;
    firstEvalDate: string;
    lastEvalDate: string;
    latestDate: string;
    latestCrossSectionCount: number;
  };
  metrics: {
    rankIc: number | null;
    icStd: number | null;
    icir: number | null;
    positiveRate: number | null;
    evalDays: number;
    coverage: number | null;
    longShortDaily: number | null;
  };
  icSeries: { date: string; ic: number | null; cum: number | null }[];
  quantiles: { q: number; label: string; avgReturn: number | null; count: number | null }[];
  ranking: {
    rank: number;
    symbol: string;
    code: string;
    name: string | null;
    price: number | null;
    changePct: number | null;
    factorValue: number | null;
    zscore: number | null;
    percentile: number | null;
  }[];
  method: Record<string, string>;
}

export interface BacktestResult {
  factor: FactorMeta;
  params: {
    horizon: number;
    topPct: number;
    costBps: number;
    universeSize: number;
    window: number;
    rebalanceCount: number;
  };
  metrics: {
    totalReturn: number | null;
    benchmarkTotalReturn: number | null;
    excessTotalReturn: number | null;
    annualizedReturn: number | null;
    benchmarkAnnualizedReturn: number | null;
    maxDrawdown: number | null;
    annualizedVolatility: number | null;
    sharpe: number | null;
    winRate: number | null;
    beatBenchmarkRate: number | null;
    informationRatio: number | null;
    turnoverCostPerRebalanceBps: number | null;
  };
  equityCurve: { date: string; equity: number; benchmark: number }[];
  periods: {
    date: string;
    selectedCount: number;
    grossReturn: number | null;
    benchmarkReturn: number | null;
    netReturn: number | null;
    equity: number | null;
  }[];
  latestHoldings: { symbol: string; name: string | null; factorValue: number | null; price: number | null }[];
  method: Record<string, string>;
}

export interface RotationSelectedFactor {
  factor: string;
  rollingIc: number | null;
  rollingIcir: number | null;
}

export interface FactorRotationParams {
  factors: string[];
  horizon: number;
  topPct: number;
  costBps: number;
  universeSize: number;
  rollingWindow: number;
  topKFactors: number;
  signalLag: number;
  window: number;
  rebalanceCount: number;
  activeRebalanceCount: number;
  cashRebalanceCount: number;
  factorSwitchCount: number;
  startDate: string;
  endDate: string;
}

export interface FactorRotationMetrics {
  totalReturn: number | null;
  benchmarkTotalReturn: number | null;
  excessTotalReturn: number | null;
  annualizedReturn: number | null;
  benchmarkAnnualizedReturn: number | null;
  maxDrawdown: number | null;
  annualizedVolatility: number | null;
  sharpe: number | null;
  winRate: number | null;
  beatBenchmarkRate: number | null;
  informationRatio: number | null;
  averageSelectedFactors: number | null;
}

export interface FactorRotationPeriod {
  date: string;
  cutoffDate: string;
  selectedFactors: RotationSelectedFactor[];
  active: boolean;
  selectedCount: number;
  grossReturn: number | null;
  benchmarkReturn: number | null;
  netReturn: number | null;
  equity: number | null;
  benchmark: number | null;
}

export interface FactorRotationRollingFactor {
  id: string;
  title: string | null;
  category: string | null;
  expression: string | null;
  ic: Array<number | null>;
  icir: Array<number | null>;
  latestIc: number | null;
  latestIcir: number | null;
  meanIc: number | null;
  meanIcir: number | null;
  timesSelected: number;
}

export interface FactorRotationResult {
  asOf: string;
  params: FactorRotationParams;
  metrics: FactorRotationMetrics;
  equityCurve: { date: string; equity: number | null; benchmark: number | null }[];
  periods: FactorRotationPeriod[];
  rolling: {
    window: number;
    dates: string[];
    factors: FactorRotationRollingFactor[];
    metric: string;
  };
  factorUsage: Record<string, number>;
  durationMs: number;
  method: Record<string, string>;
}

export interface FactorResearchMetric {
  days: number;
  icMean: number | null;
  icStd: number | null;
  icir: number | null;
  icWinRate: number | null;
  tStat: number | null;
}

export interface FactorResearchGateCheck {
  key: string;
  label: string;
  value: number | null;
  threshold: number | null;
  op: string;
  passed: boolean;
  related?: string;
}

export interface FactorResearchBacktest {
  periods: number;
  totalReturn: number | null;
  benchmarkTotalReturn: number | null;
  excessTotalReturn: number | null;
  annualizedReturn: number | null;
  maxDrawdown: number | null;
  sharpe: number | null;
  winRate: number | null;
  informationRatio: number | null;
  averageTurnover: number | null;
  equityCurve: {
    date: string;
    grossReturn: number | null;
    netReturn: number | null;
    benchmarkReturn: number | null;
    selected: number;
    equity: number | null;
    benchmark: number | null;
  }[];
}

export interface FactorResearchCandidate {
  id: string;
  signature: string;
  kind: 'single' | 'combination';
  name: string;
  displayName: string;
  family: string;
  source: string;
  expression: string;
  direction: number;
  members: { factor: string; direction: number; weight: number }[];
  train: FactorResearchMetric;
  validation: FactorResearchMetric;
  holdout: FactorResearchMetric;
  coverage: Record<'train' | 'validation' | 'holdout', number | null>;
  gate: {
    passed: boolean;
    checks: FactorResearchGateCheck[];
    failed: string[];
    failedLabels: string[];
    passedChecks: number;
    totalChecks: number;
  };
  status: 'validated' | 'rejected';
  incrementalValidationIc?: number | null;
  bestMemberValidationIc?: number | null;
  holdoutBacktest: FactorResearchBacktest;
}

export interface FactorResearchParams {
  factors: string[];
  horizon: number;
  window: number;
  trainRatio: number;
  validationRatio: number;
  universeSize: number;
  costBps: number;
  topPct: number;
  maxCombinations: number;
  comboSeedCount: number;
  minTrainIc: number;
  minTrainIcir: number;
  minValidationIc: number;
  minValidationIcir: number;
  minHoldoutIc: number;
  minCoverage: number;
  maxCorrelation: number;
}

export interface FactorResearchSplitPart {
  start: string;
  end: string;
  days: number;
}

export interface FactorResearchCounts {
  singleCount: number;
  combinationCount: number;
  evaluated: number;
  gatePassed: number;
  validatedSingles: number;
  validatedCombinations: number;
  comboSeeds: number;
  comboSeedFactors: string[];
  totalTrials: number;
  trialsBefore: number;
  gateFailureCounts?: Record<string, number>;
}

export interface FactorResearchRound {
  id: string;
  roundKey: string;
  createdAt: string;
  asOf: string;
  snapshot: string;
  params: FactorResearchParams;
  split: {
    window: number;
    purgeDays: number;
    train: FactorResearchSplitPart;
    validation: FactorResearchSplitPart;
    holdout: FactorResearchSplitPart;
    note: string;
  };
  counts: FactorResearchCounts;
  decision: string;
  stopReason: string;
  leader: FactorResearchCandidate | null;
  candidates: FactorResearchCandidate[];
  thresholds: Record<string, number>;
  method: Record<string, string>;
  durationMs: number;
  reused?: boolean;
}

export interface FactorResearchRoundSummary {
  id: string;
  createdAt: string;
  dataAsOf: string;
  roundKey: string;
  params: FactorResearchParams;
  gatePassed: number;
  evaluated: number;
  singleCount: number;
  combinationCount: number;
  trialCount: number;
  decision: string;
  stopReason: string;
  leader: {
    id: string;
    name: string;
    kind: 'single' | 'combination';
    validationIc: number | null;
    validationIcir: number | null;
    holdoutIc: number | null;
  } | null;
}

export interface FactorResearchState {
  asOf: string;
  roundCount: number;
  trialCount: number;
  rounds: FactorResearchRoundSummary[];
  latest: FactorResearchRound | null;
  defaults: FactorResearchParams;
  ledgerAvailable: boolean;
  methodNote: string;
}

export interface LlmProviderView {
  id: string;
  name: string;
  baseUrl: string;
  protocol: string;
  apiKeyEnv: string;
  models: string[];
  hasStoredKey: boolean;
  hasEnvKey: boolean;
  hasKey: boolean;
  keySource: 'stored' | 'env' | 'none';
  keyMasked: string;
  secureStorage: boolean;
}

export interface LlmProviderPreset {
  id: string;
  name: string;
  baseUrl: string;
  apiKeyEnv: string;
  models: string[];
}

export interface LlmConfig {
  version: number;
  providers: LlmProviderView[];
  activeProviderId: string | null;
  activeModel: string | null;
  configured: boolean;
  encryptionAvailable: boolean;
  presets: LlmProviderPreset[];
}

export interface LlmToolCall {
  id: string;
  name: string;
  arguments: string;
}

export interface LlmChatResult {
  content: string;
  toolCalls: LlmToolCall[];
  finishReason: string | null;
  usage: Record<string, unknown> | null;
  model: string;
  providerId: string;
  latencyMs: number;
}

export interface LlmToolDefinition {
  type: 'function';
  function: {
    name: string;
    description: string;
    parameters: Record<string, unknown>;
  };
}

export interface LlmApiMessage {
  role: 'system' | 'user' | 'assistant' | 'tool';
  content: string | null;
  tool_calls?: {
    id: string;
    type: 'function';
    function: { name: string; arguments: string };
  }[];
  tool_call_id?: string;
  name?: string;
}

export type ExpressionDisplay = 'curve' | 'points' | 'range';

export interface ExpressionLayer {
  id: string;
  name: string;
  expression: string;
  display: ExpressionDisplay;
  color: string;
  visible: boolean;
}

export interface ExpressionRange {
  from: number;
  to: number;
}

export interface ExpressionEvaluation {
  symbol: string;
  name: string | null;
  interval: Interval;
  intervalLabel: string | null;
  expression: string;
  values: Array<number | null>;
  isBoolean: boolean;
  triggers: number[];
  ranges: ExpressionRange[];
  count: number;
  rangeCount: number;
  lastValue: number | null;
  lastTruthy: boolean;
  latestTriggerIndex: number | null;
  latestTriggerTime: string | number | null;
  lookahead: boolean;
  usedFields: string[];
  usedFactors: string[];
  usedOperators: string[];
  warnings: string[];
  barCount: number;
  firstTime: string | number | null;
  lastTime: string | number | null;
  source: string | null;
  adjustLabel: string | null;
  note: string;
  method: Record<string, string>;
}

export interface ExpressionEvaluationState {
  loading: boolean;
  data: ExpressionEvaluation | null;
  error: string | null;
}

export interface AppApi {
  request<T = unknown>(method: string, params?: Record<string, unknown>): Promise<T>;
  appInfo(): Promise<AppInfo>;
  windowControls: {
    minimize(): Promise<void>;
    toggleMaximize(): Promise<boolean>;
    close(): Promise<void>;
    isMaximized(): Promise<boolean>;
    onMaximizeChange(callback: (maximized: boolean) => void): () => void;
  };
  savePng(options: { symbol?: string; interval?: string }): Promise<{ saved: boolean; canceled?: boolean; filePath?: string }>;
  saveCsv(options: { content: string; defaultName?: string }): Promise<{ saved: boolean; canceled?: boolean; filePath?: string }>;
  openDataFolder(): Promise<{ ok: boolean; error?: string }>;
  notify: {
    show(payload: { title: string; body: string }): Promise<{ shown: boolean; supported: boolean; error?: string }>;
  };
  snapshotWatch: {
    get(): Promise<{ available: boolean; enabled: boolean; dueEnabled: boolean }>;
    set(enabled: boolean): Promise<{ available: boolean; enabled: boolean; dueEnabled: boolean }>;
    setDue(enabled: boolean): Promise<{ available: boolean; enabled: boolean; dueEnabled: boolean }>;
    onOpenResearch(callback: () => void): () => void;
  };
  llm: {
    getConfig(): Promise<LlmConfig>;
    addProvider(payload: {
      presetId?: string;
      id?: string;
      name?: string;
      baseUrl?: string;
      apiKeyEnv?: string;
      models?: string[];
      apiKey?: string;
    }): Promise<LlmConfig>;
    updateProvider(payload: {
      id: string;
      name?: string;
      baseUrl?: string;
      apiKeyEnv?: string;
      models?: string[];
      apiKey?: string;
      clearKey?: boolean;
    }): Promise<LlmConfig>;
    removeProvider(payload: { id: string }): Promise<LlmConfig>;
    selectModel(payload: { providerId: string; model: string }): Promise<LlmConfig>;
    testProvider(payload?: { providerId?: string; model?: string }): Promise<{
      ok: boolean;
      reply: string;
      model: string;
      providerId: string;
      latencyMs: number;
    }>;
    discoverModels(payload: { providerId: string }): Promise<{ providerId: string; models: string[]; count: number }>;
    chat(payload: { messages: LlmApiMessage[]; tools?: LlmToolDefinition[]; temperature?: number }): Promise<LlmChatResult>;
  };
}
