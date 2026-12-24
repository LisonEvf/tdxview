'use strict';

/**
 * TDXView desktop shell.
 *
 * Runtime market-data path:
 *   renderer (context-isolated) -> preload IPC -> main -> Python child process
 *   -> DuckDB/Parquet.   No HTTP/TDX server is started and no port is opened.
 * Market data never leaves the machine.  The optional "AI 研究" agent is the
 * only outbound network path: after the user explicitly saves a Base URL/API
 * Key, main sends HTTPS chat/tool requests to that OpenAI-compatible provider.
 * The Vite dev server and E2E mock server are development/test-only tools.
 */
const {
  app,
  BrowserWindow,
  ipcMain,
  dialog,
  shell,
  Menu,
  session,
  nativeImage,
  safeStorage,
  Notification,
} = require('electron');
const path = require('path');
const fs = require('fs');
const { spawn } = require('child_process');
const readline = require('readline');
const { startSnapshotWatcher } = require('./snapshot-watcher.cjs');

const APP_ROOT = path.resolve(__dirname, '..');
const ALLOWED_METHODS = new Set([
  'ping',
  'health',
  'search',
  'universe',
  'quote',
  'quotes',
  'ohlcv',
  'factor_catalog',
  'custom_factor_list',
  'custom_factor_register',
  'factor_series',
  'factor_snapshot',
  'factor_detail',
  'backtest',
  'evaluate_expression',
  'factor_rotation',
  'factor_research_state',
  'factor_research_round',
  'factor_research_round_detail',
  'factor_research_p2_screen',
  'factor_research_p2_freeze',
  'factor_research_p2_reveal',
  'factor_research_p2_detail',
  'factor_research_p2_list',
  'factor_research_p2_holdout_status',
  'factor_research_p2_brief',
  'factor_research_p2_memory',
  'factor_research_hypothesis_register',
  'factor_research_hypothesis_list',
  'factor_research_hypothesis_retire',
  'factor_research_hypothesis_review',
  'factor_research_g0b_audit',
  'factor_research_tradability_diagnostics',
  'live_status',
  'live_quote',
  'live_quotes',
  'live_ohlcv',
  'ingest_status',
  'ingest_configure',
  'ingest_run',
  'backfill_status',
  'backfill_start',
  'backfill_cancel',
]);

let mainWindow = null;
let worker = null;
let warehouseRoot = null;
let appInfo = null;
let smokeMode = false;
let snapshotWatcher = null;

function snapshotWatchPath() {
  return path.join(app.getPath('userData'), 'snapshot-watch.json');
}

function readSnapshotWatchState() {
  try {
    return JSON.parse(fs.readFileSync(snapshotWatchPath(), 'utf8'));
  } catch (_) {
    return null;
  }
}

function writeSnapshotWatchState(state) {
  try {
    fs.mkdirSync(path.dirname(snapshotWatchPath()), { recursive: true });
    fs.writeFileSync(snapshotWatchPath(), JSON.stringify(state), 'utf8');
  } catch (_) {
    /* watcher state is optional */
  }
}

function applySnapshotWatcher() {
  const available = !smokeMode && process.env.TDXVIEW_SNAPSHOT_WATCH !== '0';
  const state = readSnapshotWatchState() || {};
  const desired = available && state.enabled !== false;
  const dueEnabled = state.dueEnabled !== false;
  if (desired && !snapshotWatcher) {
    snapshotWatcher = startSnapshotWatcher({
      request: (method, params) => worker.request(method, params),
      notify: ({ title, body }) => {
        if (!Notification.isSupported()) return;
        const notification = new Notification({ title, body });
        notification.on('click', () => {
          if (!mainWindow) return;
          if (mainWindow.isMinimized()) mainWindow.restore();
          mainWindow.show();
          mainWindow.focus();
          if (!mainWindow.isDestroyed()) mainWindow.webContents.send('snapshot-watch:open-research');
        });
        notification.show();
      },
      readState: readSnapshotWatchState,
      writeState: writeSnapshotWatchState,
      intervalMs: Number(process.env.TDXVIEW_SNAPSHOT_POLL_MS) || 5 * 60 * 1000,
      initialDelayMs: 15000,
      dueEnabled,
      logger: (message) => console.warn('[snapshot-watcher]', message),
    });
  } else if (!desired && snapshotWatcher) {
    snapshotWatcher.stop();
    snapshotWatcher = null;
  }
  return { available, enabled: Boolean(snapshotWatcher), dueEnabled };
}

const LLM_STORE_VERSION = 2;
const LLM_PROTOCOL = 'openai-completions';
const LLM_PROVIDER_PRESETS = [
  {
    id: 'deepseek',
    name: 'DeepSeek',
    baseUrl: 'https://api.deepseek.com',
    apiKeyEnv: 'DEEPSEEK_API_KEY',
    models: ['deepseek-chat', 'deepseek-reasoner'],
  },
  {
    id: 'openai',
    name: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    apiKeyEnv: 'OPENAI_API_KEY',
    models: [],
  },
  {
    id: 'moonshotai',
    name: 'Moonshot Kimi',
    baseUrl: 'https://api.moonshot.cn/v1',
    apiKeyEnv: 'MOONSHOT_API_KEY',
    models: [],
  },
  {
    id: 'zai',
    name: '智谱 GLM',
    baseUrl: 'https://open.bigmodel.cn/api/paas/v4',
    apiKeyEnv: 'ZAI_API_KEY',
    models: [],
  },
];
let llmStoreCache = null;

function normalizeLlmBaseUrl(value) {
  const raw = String(value || '').trim();
  let parsed;
  try {
    parsed = new URL(raw);
  } catch (_) {
    throw new Error('LLM Base URL 不是合法 URL');
  }
  if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
    throw new Error('LLM Base URL 只支持 https://（或本机 http://localhost）');
  }
  if (parsed.username || parsed.password) throw new Error('LLM Base URL 不应包含用户名或密码');
  if (parsed.protocol === 'http:') {
    const host = parsed.hostname.toLowerCase();
    if (!['localhost', '127.0.0.1', '::1', '[::1]'].includes(host)) {
      throw new Error('HTTP 仅允许本机 localhost / 127.0.0.1；远程地址请使用 https://');
    }
  }
  parsed.search = '';
  parsed.hash = '';
  // Accept a pasted chat-completions endpoint as a provider base URL.  The
  // config, model discovery (/models) and chat (/chat/completions) all append
  // their own paths to this base.
  parsed.pathname = parsed.pathname.replace(/\/chat\/completions\/?$/i, '') || '/';
  return parsed.toString().replace(/\/+$/, '');
}

function normalizeLlmModel(value) {
  const model = String(value || '').trim();
  if (!model || model.length > 120 || !/^[A-Za-z0-9._:/@+-]+$/.test(model)) {
    throw new Error('LLM 模型名不合法（1–120 个字符，可用字母、数字和 . _ : / @ + -）');
  }
  return model;
}

function normalizeLlmProviderId(value) {
  const id = String(value || '').trim().toLowerCase();
  if (!/^[a-z][a-z0-9._-]{0,31}$/.test(id)) {
    throw new Error('Provider ID 不合法：需为 1–32 位小写字母/数字/._-，且以字母开头');
  }
  return id;
}

function normalizeLlmProviderName(value) {
  const name = String(value || '').trim();
  if (!name || name.length > 60) throw new Error('提供商显示名称需为 1–60 个字符');
  return name;
}

function normalizeLlmApiKeyEnv(value) {
  const envName = String(value || '').trim();
  if (envName && !/^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(envName)) {
    throw new Error('环境变量名不合法（例如 DEEPSEEK_API_KEY）');
  }
  return envName;
}

function normalizeLlmModelList(value) {
  if (!Array.isArray(value)) throw new Error('models 必须是模型 ID 数组');
  const models = [];
  for (const item of value) {
    if (typeof item !== 'string' || !item.trim()) continue;
    const model = normalizeLlmModel(item);
    if (!models.includes(model)) models.push(model);
  }
  if (models.length > 50) throw new Error('每个提供商最多 50 个模型');
  return models;
}

function maskLlmKey(key) {
  const chars = Array.from(String(key || ''));
  if (chars.length < 17) return '••••••';
  return `${chars.slice(0, 5).join('')}…${chars.slice(-4).join('')}`;
}

function decodeLlmKey(encoded, protectedFlag) {
  if (!encoded) return { key: null, protected: false };
  try {
    if (protectedFlag) {
      return { key: safeStorage.decryptString(Buffer.from(encoded, 'base64')), protected: true };
    }
    return { key: Buffer.from(encoded, 'base64').toString('utf8'), protected: false };
  } catch (_) {
    return { key: null, protected: false };
  }
}

function encodeLlmKey(key, wantProtected) {
  if (!key) return { key: null, protected: false };
  if (wantProtected) {
    try {
      return { key: safeStorage.encryptString(key).toString('base64'), protected: true };
    } catch (_) {
      /* fall back to local obfuscated storage and tell the UI */
    }
  }
  return { key: Buffer.from(String(key), 'utf8').toString('base64'), protected: false };
}

function llmConfigPath() {
  return path.join(app.getPath('userData'), 'llm-config.json');
}

function freshLlmStore() {
  const deepseek = LLM_PROVIDER_PRESETS[0];
  return {
    version: LLM_STORE_VERSION,
    activeProviderId: deepseek.id,
    activeModel: deepseek.models[0],
    providers: [{
      id: deepseek.id,
      name: deepseek.name,
      baseUrl: deepseek.baseUrl,
      protocol: LLM_PROTOCOL,
      apiKeyEnv: deepseek.apiKeyEnv,
      models: [...deepseek.models],
      key: null,
      keyProtected: false,
    }],
  };
}

function normalizeStoredProvider(raw) {
  if (!raw || typeof raw !== 'object') return null;
  try {
    const decoded = decodeLlmKey(raw.key, Boolean(raw.protected));
    return {
      id: normalizeLlmProviderId(raw.id),
      name: normalizeLlmProviderName(raw.name || raw.id),
      baseUrl: normalizeLlmBaseUrl(raw.baseUrl),
      protocol: LLM_PROTOCOL,
      apiKeyEnv: normalizeLlmApiKeyEnv(raw.apiKeyEnv),
      models: normalizeLlmModelList(Array.isArray(raw.models) ? raw.models : []),
      key: decoded.key,
      keyProtected: decoded.protected,
    };
  } catch (_) {
    return null;
  }
}

function normalizeActiveLlmSelection(store) {
  let active = store.providers.find((provider) => provider.id === store.activeProviderId) || null;
  if (!active) active = store.providers[0] || null;
  store.activeProviderId = active ? active.id : null;
  if (!active) {
    store.activeModel = null;
  } else if (!active.models.includes(store.activeModel)) {
    store.activeModel = active.models[0] || null;
  }
  return active;
}

function readLlmStore() {
  if (llmStoreCache) return llmStoreCache;
  const store = freshLlmStore();
  try {
    const raw = JSON.parse(fs.readFileSync(llmConfigPath(), 'utf8'));
    if (raw && raw.version === LLM_STORE_VERSION && Array.isArray(raw.providers)) {
      const providers = [];
      for (const item of raw.providers) {
        const provider = normalizeStoredProvider(item);
        if (provider && !providers.some((existing) => existing.id === provider.id)) providers.push(provider);
      }
      if (providers.length) store.providers = providers;
      store.activeProviderId = typeof raw.activeProviderId === 'string' ? raw.activeProviderId : null;
      store.activeModel = typeof raw.activeModel === 'string' ? raw.activeModel : null;
      normalizeActiveLlmSelection(store);
    } else if (raw && typeof raw.baseUrl === 'string') {
      // v1 migration: the single {baseUrl, model, key} config becomes the
      // DeepSeek provider profile. Existing users keep their endpoint/key.
      const provider = store.providers[0];
      try {
        provider.baseUrl = normalizeLlmBaseUrl(raw.baseUrl);
      } catch (_) { /* keep default */ }
      try {
        const model = normalizeLlmModel(raw.model);
        provider.models = [...new Set([...provider.models, model])];
        store.activeModel = model;
      } catch (_) { /* keep default */ }
      const decoded = decodeLlmKey(raw.key, Boolean(raw.protected));
      provider.key = decoded.key;
      provider.keyProtected = decoded.protected;
      store.activeProviderId = provider.id;
    }
  } catch (_) {
    /* first run or unreadable config */
  }
  normalizeActiveLlmSelection(store);
  llmStoreCache = store;
  return store;
}

function writeLlmStore(store) {
  const providers = store.providers.map((provider) => {
    const encoded = encodeLlmKey(provider.key, Boolean(provider.keyProtected));
    provider.keyProtected = encoded.protected;
    return {
      id: provider.id,
      name: provider.name,
      baseUrl: provider.baseUrl,
      protocol: provider.protocol || LLM_PROTOCOL,
      apiKeyEnv: provider.apiKeyEnv || '',
      models: provider.models || [],
      key: encoded.key,
      protected: encoded.protected,
    };
  });
  const payload = {
    version: LLM_STORE_VERSION,
    activeProviderId: store.activeProviderId,
    activeModel: store.activeModel,
    providers,
  };
  fs.writeFileSync(llmConfigPath(), JSON.stringify(payload, null, 2), 'utf8');
}

function llmKeySource(provider) {
  if (provider.key) return 'stored';
  if (provider.apiKeyEnv && process.env[provider.apiKeyEnv]) return 'env';
  return 'none';
}

function publicLlmConfig() {
  const store = readLlmStore();
  const active = store.providers.find((provider) => provider.id === store.activeProviderId) || null;
  const providers = store.providers.map((provider) => {
    const source = llmKeySource(provider);
    const hasEnvKey = Boolean(provider.apiKeyEnv && process.env[provider.apiKeyEnv]);
    return {
      id: provider.id,
      name: provider.name,
      baseUrl: provider.baseUrl,
      protocol: provider.protocol || LLM_PROTOCOL,
      apiKeyEnv: provider.apiKeyEnv || '',
      models: [...provider.models],
      hasStoredKey: Boolean(provider.key),
      hasEnvKey,
      hasKey: source !== 'none',
      keySource: source,
      keyMasked: provider.key ? maskLlmKey(provider.key) : '',
      secureStorage: Boolean(provider.key && provider.keyProtected),
    };
  });
  return {
    version: LLM_STORE_VERSION,
    providers,
    activeProviderId: store.activeProviderId,
    activeModel: store.activeModel,
    configured: Boolean(active && store.activeModel && llmKeySource(active) !== 'none'),
    encryptionAvailable: safeStorage.isEncryptionAvailable(),
    presets: LLM_PROVIDER_PRESETS.map((preset) => ({ ...preset, models: [...preset.models] })),
  };
}

function llmProviderOrThrow(store, providerId) {
  const id = normalizeLlmProviderId(providerId);
  const provider = store.providers.find((item) => item.id === id);
  if (!provider) throw new Error(`未找到模型提供商：${id}`);
  return provider;
}

function addLlmProvider(payload) {
  const info = payload && typeof payload === 'object' ? payload : {};
  const store = readLlmStore();
  const preset = LLM_PROVIDER_PRESETS.find((item) => item.id === String(info.presetId || '')) || null;
  const id = normalizeLlmProviderId(info.id || (preset ? preset.id : ''));
  if (store.providers.some((provider) => provider.id === id)) {
    throw new Error(`提供商 ID「${id}」已存在；Provider ID 不可重复，如需改 ID 请新建提供商`);
  }
  const provider = {
    id,
    name: normalizeLlmProviderName(info.name !== undefined ? info.name : (preset ? preset.name : id)),
    baseUrl: normalizeLlmBaseUrl(info.baseUrl !== undefined ? info.baseUrl : (preset ? preset.baseUrl : '')),
    protocol: LLM_PROTOCOL,
    apiKeyEnv: normalizeLlmApiKeyEnv(info.apiKeyEnv !== undefined ? info.apiKeyEnv : (preset ? preset.apiKeyEnv : '')),
    models: normalizeLlmModelList(info.models !== undefined ? info.models : (preset ? preset.models : [])),
    key: typeof info.apiKey === 'string' && info.apiKey.trim() ? info.apiKey.trim() : null,
    keyProtected: false,
  };
  if (provider.key) provider.keyProtected = safeStorage.isEncryptionAvailable();
  store.providers.push(provider);
  if (!store.activeProviderId) {
    store.activeProviderId = provider.id;
    store.activeModel = provider.models[0] || null;
  }
  normalizeActiveLlmSelection(store);
  writeLlmStore(store);
  return publicLlmConfig();
}

function updateLlmProvider(payload) {
  const info = payload && typeof payload === 'object' ? payload : {};
  const store = readLlmStore();
  const provider = llmProviderOrThrow(store, info.id);
  if (info.name !== undefined) provider.name = normalizeLlmProviderName(info.name);
  if (info.baseUrl !== undefined) provider.baseUrl = normalizeLlmBaseUrl(info.baseUrl);
  if (info.apiKeyEnv !== undefined) provider.apiKeyEnv = normalizeLlmApiKeyEnv(info.apiKeyEnv);
  if (info.models !== undefined) provider.models = normalizeLlmModelList(info.models);
  if (info.clearKey) {
    provider.key = null;
    provider.keyProtected = false;
  } else if (typeof info.apiKey === 'string' && info.apiKey.trim()) {
    provider.key = info.apiKey.trim();
    provider.keyProtected = safeStorage.isEncryptionAvailable();
  }
  normalizeActiveLlmSelection(store);
  writeLlmStore(store);
  return publicLlmConfig();
}

function removeLlmProvider(payload) {
  const store = readLlmStore();
  const provider = llmProviderOrThrow(store, payload && payload.id);
  if (store.providers.length <= 1) throw new Error('至少保留一个模型提供商');
  store.providers = store.providers.filter((item) => item.id !== provider.id);
  normalizeActiveLlmSelection(store);
  writeLlmStore(store);
  return publicLlmConfig();
}

function selectLlmModel(payload) {
  const info = payload && typeof payload === 'object' ? payload : {};
  const store = readLlmStore();
  const provider = llmProviderOrThrow(store, info.providerId);
  const requested = typeof info.model === 'string' ? info.model.trim() : '';
  const model = requested || provider.models[0] || null;
  if (model !== null && !provider.models.includes(model)) {
    throw new Error(`模型「${model}」不在提供商「${provider.id}」的模型列表中`);
  }
  store.activeProviderId = provider.id;
  store.activeModel = model;
  writeLlmStore(store);
  return publicLlmConfig();
}

function normalizeLlmMessages(messages) {
  if (!Array.isArray(messages) || messages.length === 0 || messages.length > 120) {
    throw new Error('LLM messages 必须是非空数组（最多 120 条）');
  }
  const clean = [];
  for (const message of messages) {
    if (!message || typeof message !== 'object') continue;
    const role = String(message.role || '');
    if (!['system', 'user', 'assistant', 'tool'].includes(role)) continue;
    const item = {
      role,
      content: typeof message.content === 'string' ? message.content : null,
    };
    if (role === 'assistant' && Array.isArray(message.tool_calls)) {
      item.tool_calls = message.tool_calls
        .filter((call) => call && typeof call === 'object' && call.function && typeof call.function === 'object')
        .slice(0, 20)
        .map((call) => ({
          id: String(call.id || ''),
          type: 'function',
          function: {
            name: String(call.function.name || ''),
            arguments: typeof call.function.arguments === 'string'
              ? call.function.arguments
              : JSON.stringify(call.function.arguments || {}),
          },
        }));
      if (item.tool_calls.length === 0) delete item.tool_calls;
    }
    if (role === 'tool') {
      item.tool_call_id = String(message.tool_call_id || '');
      item.name = String(message.name || '');
    }
    clean.push(item);
  }
  if (!clean.some((message) => message.role === 'user')) throw new Error('LLM messages 中缺少用户消息');
  return clean;
}

function normalizeLlmTools(tools) {
  if (!Array.isArray(tools)) return undefined;
  return tools
    .filter((tool) => tool && tool.type === 'function' && tool.function && typeof tool.function === 'object')
    .slice(0, 20)
    .map((tool) => ({
      type: 'function',
      function: {
        name: String(tool.function.name || ''),
        description: String(tool.function.description || ''),
        parameters: tool.function.parameters && typeof tool.function.parameters === 'object'
          ? tool.function.parameters
          : { type: 'object', properties: {} },
      },
    }));
}

function llmProviderTarget(providerId, requestedModel) {
  const store = readLlmStore();
  const provider = providerId
    ? llmProviderOrThrow(store, providerId)
    : (store.providers.find((item) => item.id === store.activeProviderId) || null);
  if (!provider) throw new Error('未选择模型提供商');
  let model = requestedModel || (provider.id === store.activeProviderId ? store.activeModel : null) || provider.models[0] || null;
  if (!model) throw new Error(`提供商「${provider.name}」尚未配置模型；请先在「管理模型提供商」中添加模型。`);
  model = normalizeLlmModel(model);
  if (!provider.models.includes(model)) throw new Error(`模型「${model}」不在提供商「${provider.name}」的模型列表中`);
  const source = llmKeySource(provider);
  if (source === 'none') {
    throw new Error(
      `提供商「${provider.name}」没有可用 API Key：请在模型设置中填写，`
      + `${provider.apiKeyEnv ? `或在环境变量 ${provider.apiKeyEnv} 中设置。` : '或配置环境变量名。'}`,
    );
  }
  const key = source === 'stored' ? provider.key : process.env[provider.apiKeyEnv];
  return { store, provider, model, key, keySource: source };
}

async function callLlm(payload, explicitTarget) {
  const target = explicitTarget || llmProviderTarget();
  const { provider, model, key } = target;
  const messages = normalizeLlmMessages(payload.messages);
  const tools = normalizeLlmTools(payload.tools);
  const url = `${provider.baseUrl}/chat/completions`;
  const body = {
    model,
    messages,
    stream: false,
    temperature: Number.isFinite(Number(payload.temperature)) ? Math.max(0, Math.min(2, Number(payload.temperature))) : 0.2,
  };
  if (tools && tools.length) {
    body.tools = tools;
    body.tool_choice = 'auto';
  }
  const started = Date.now();
  let response;
  try {
    response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        Authorization: `Bearer ${key}`,
      },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(120000),
    });
  } catch (err) {
    const name = err && err.name === 'TimeoutError' ? '请求超时（120 秒）' : String(err && err.message ? err.message : err);
    throw new Error(`LLM 网络请求失败：${name}`);
  }
  const rawText = await response.text();
  let data = null;
  try {
    data = rawText ? JSON.parse(rawText) : null;
  } catch (_) {
    data = null;
  }
  if (!response.ok) {
    const providerMessage = data && data.error && data.error.message ? data.error.message : rawText.slice(0, 400);
    throw new Error(`LLM 请求失败（HTTP ${response.status}）：${providerMessage}`);
  }
  if (!data) throw new Error('LLM 返回的不是合法 JSON');
  if (data.error) throw new Error(`LLM 返回错误：${String(data.error.message || data.error)}`);
  const choice = Array.isArray(data.choices) ? data.choices[0] : null;
  if (!choice || !choice.message) throw new Error('LLM 返回缺少 choices[0].message');
  const message = choice.message;
  let content = '';
  if (typeof message.content === 'string') content = message.content;
  else if (Array.isArray(message.content)) {
    content = message.content.map((part) => (typeof part === 'string' ? part : String(part && part.text ? part.text : ''))).join('');
  }
  const toolCalls = Array.isArray(message.tool_calls)
    ? message.tool_calls.map((call) => ({
      id: String(call.id || ''),
      name: String(call.function && call.function.name ? call.function.name : ''),
      arguments: typeof call.function?.arguments === 'string'
        ? call.function.arguments
        : JSON.stringify(call.function?.arguments || {}),
    })).filter((call) => call.name)
    : [];
  return {
    content,
    toolCalls,
    finishReason: choice.finish_reason || null,
    usage: data.usage || null,
    model: data.model || model,
    providerId: provider.id,
    latencyMs: Date.now() - started,
  };
}

async function discoverLlmModels(providerId) {
  const store = readLlmStore();
  const provider = llmProviderOrThrow(store, providerId);
  const source = llmKeySource(provider);
  if (source === 'none') {
    throw new Error(
      `提供商「${provider.name}」没有可用 API Key：请先保存 API Key，`
      + `${provider.apiKeyEnv ? `或设置环境变量 ${provider.apiKeyEnv}。` : '或配置环境变量名。'}`,
    );
  }
  const key = source === 'stored' ? provider.key : process.env[provider.apiKeyEnv];
  const url = `${provider.baseUrl}/models`;
  let response;
  try {
    response = await fetch(url, {
      method: 'GET',
      headers: { Accept: 'application/json', Authorization: `Bearer ${key}` },
      signal: AbortSignal.timeout(30000),
    });
  } catch (err) {
    const name = err && err.name === 'TimeoutError' ? '请求超时（30 秒）' : String(err && err.message ? err.message : err);
    throw new Error(`模型发现网络请求失败：${name}`);
  }
  const rawText = await response.text();
  let data = null;
  try {
    data = rawText ? JSON.parse(rawText) : null;
  } catch (_) {
    data = null;
  }
  if (!response.ok) {
    const providerMessage = data && data.error && data.error.message ? data.error.message : rawText.slice(0, 400);
    throw new Error(`模型发现失败（HTTP ${response.status}）：${providerMessage}`);
  }
  const rows = Array.isArray(data) ? data
    : Array.isArray(data && data.data) ? data.data
      : Array.isArray(data && data.models) ? data.models
        : null;
  if (!rows) throw new Error('模型发现响应缺少 data/models 数组；请手动填写模型 ID');
  const models = [];
  for (const row of rows) {
    const candidate = typeof row === 'string' ? row : String(row && (row.id || row.name || row.model || row.slug) || '');
    if (!candidate.trim()) continue;
    try {
      const model = normalizeLlmModel(candidate);
      if (!models.includes(model)) models.push(model);
    } catch (_) { /* skip IDs with unsupported characters */ }
    if (models.length >= 200) break;
  }
  return { providerId: provider.id, models, count: models.length };
}

function firstExisting(paths) {
  for (const p of paths) {
    if (!p) continue;
    try {
      if (fs.existsSync(p)) return p;
    } catch (_) {
      /* ignore */
    }
  }
  return null;
}

function resolveWarehouse() {
  // An explicit override is honoured even before the directory exists: an
  // empty warehouse is a supported boot state and the worker creates it so
  // post-close landing can start there.
  const override = String(process.env.TDXVIEW_WAREHOUSE_ROOT || '').trim();
  if (override) return path.resolve(override);
  const candidates = [
    app.isPackaged
      ? path.join(process.resourcesPath, 'data', 'warehouse', '2026_12_parquet')
      : path.join(APP_ROOT, '..', 'data', 'warehouse', '2026_12_parquet'),
    path.join(APP_ROOT, 'data', 'warehouse', '2026_12_parquet'),
    path.join(path.dirname(app.getPath('exe')), 'data', 'warehouse', '2026_12_parquet'),
    path.join(path.dirname(app.getPath('exe')), '..', 'data', 'warehouse', '2026_12_parquet'),
    path.join(process.cwd(), 'data', 'warehouse', '2026_12_parquet'),
    path.join(process.cwd(), '..', 'data', 'warehouse', '2026_12_parquet'),
  ];
  const hit = firstExisting(candidates);
  if (hit) return path.resolve(hit);
  // Return the dev candidate so the renderer receives a useful path in errors.
  return path.resolve(path.join(APP_ROOT, '..', 'data', 'warehouse', '2026_12_parquet'));
}

function resolveWorkerScript() {
  const candidates = app.isPackaged
    ? [
        path.join(process.resourcesPath, 'app.asar.unpacked', 'worker', 'tdxview_worker.py'),
        path.join(process.resourcesPath, 'worker', 'tdxview_worker.py'),
        path.join(APP_ROOT, 'worker', 'tdxview_worker.py'),
      ]
    : [path.join(APP_ROOT, 'worker', 'tdxview_worker.py')];
  const hit = firstExisting(candidates);
  if (!hit) throw new Error('找不到本地因子工作进程脚本 worker/tdxview_worker.py');
  return hit;
}

function resolvePython() {
  const exeDir = path.dirname(app.getPath('exe'));
  const bundled = firstExisting([
    process.env.TDXVIEW_PYTHON,
    app.isPackaged ? path.join(process.resourcesPath, 'worker', 'tdxview-worker.exe') : null,
    app.isPackaged ? path.join(process.resourcesPath, 'app.asar.unpacked', 'worker', 'tdxview-worker.exe') : null,
    path.join(APP_ROOT, 'resources', 'worker', 'tdxview-worker.exe'),
    path.join(APP_ROOT, '.venv', 'Scripts', 'python.exe'),
    path.join(exeDir, 'worker', 'tdxview-worker.exe'),
  ]);
  if (bundled) {
    return { command: bundled, args: [], bundled: true };
  }
  return { command: process.env.TDXVIEW_PYTHON || 'python', args: [resolveWorkerScript()], bundled: false };
}

class LocalWorker {
  constructor() {
    this.proc = null;
    this.readline = null;
    this.pending = new Map();
    this.sequence = 0;
    this.stderrTail = [];
    this.starting = null;
    this.stopping = false;
  }

  logStderr(chunk) {
    const text = String(chunk || '');
    for (const line of text.split(/\r?\n/)) {
      if (!line.trim()) continue;
      this.stderrTail.push(line);
      if (this.stderrTail.length > 40) this.stderrTail.shift();
      console.error(line);
    }
  }

  start() {
    if (this.proc && !this.proc.killed && this.proc.exitCode === null) return Promise.resolve();
    if (this.starting) return this.starting;
    this.starting = new Promise((resolve, reject) => {
      let py;
      try {
        py = resolvePython();
      } catch (err) {
        this.starting = null;
        reject(err);
        return;
      }
      const cacheDir = path.join(app.getPath('userData'), 'factor-cache');
      const env = {
        ...process.env,
        PYTHONIOENCODING: 'utf-8',
        PYTHONUTF8: '1',
        PYTHONUNBUFFERED: '1',
        TDXVIEW_WAREHOUSE_ROOT: warehouseRoot,
        TDXVIEW_CACHE_DIR: cacheDir,
      };
      let child;
      try {
        child = spawn(py.command, py.args, {
          // In a packaged build APP_ROOT lives inside app.asar (not a real
          // directory for a child process); resources/ is the safe cwd there.
          cwd: app.isPackaged ? process.resourcesPath : APP_ROOT,
          env,
          windowsHide: true,
          stdio: ['pipe', 'pipe', 'pipe'],
        });
      } catch (err) {
        this.starting = null;
        reject(new Error(`无法启动行情工作进程: ${err.message}`));
        return;
      }
      this.proc = child;
      this.stderrTail = [];
      child.stdout.setEncoding('utf8');
      child.stderr.setEncoding('utf8');
      this.readline = readline.createInterface({ input: child.stdout, crlfDelay: Infinity });
      this.readline.on('line', (line) => this.handleLine(line));
      child.stderr.on('data', (chunk) => this.logStderr(chunk));
      child.on('error', (err) => {
        this.rejectAll(new Error(`行情工作进程错误: ${err.message}`));
      });
      child.on('exit', (code, signal) => {
        if (this.proc === child) this.proc = null;
        if (this.starting) this.starting = null;
        const detail = this.stderrTail.slice(-4).join(' | ');
        this.rejectAll(
          new Error(
            `行情工作进程已退出 (code=${code}, signal=${signal || 'none'})` +
              (detail ? `: ${detail}` : ''),
          ),
        );
      });
      // Resolve immediately after spawn; health/ping will prove it is alive.
      this.starting = null;
      resolve();
    });
    return this.starting;
  }

  rejectAll(error) {
    for (const [, pending] of this.pending) {
      if (pending.timer) clearTimeout(pending.timer);
      pending.reject(error);
    }
    this.pending.clear();
  }

  handleLine(line) {
    let message;
    try {
      message = JSON.parse(line);
    } catch (err) {
      console.error('[tdxview] worker emitted non-JSON line:', line.slice(0, 200));
      return;
    }
    const key = String(message.id);
    const pending = this.pending.get(key);
    if (!pending) {
      // Logging/progress events (if added later) are intentionally ignored.
      return;
    }
    this.pending.delete(key);
    if (pending.timer) clearTimeout(pending.timer);
    if (message.ok) pending.resolve(message.result);
    else {
      const error = new Error(message.error?.message || '本地行情查询失败');
      error.code = message.error?.code || 'WORKER_ERROR';
      pending.reject(error);
    }
  }

  async request(method, params = {}) {
    if (!ALLOWED_METHODS.has(method)) throw new Error(`不允许的工作进程方法: ${method}`);
    if (!warehouseRoot) throw new Error('行情仓库路径尚未初始化');
    await this.start();
    if (!this.proc || this.proc.exitCode !== null) {
      await new Promise((r) => setTimeout(r, 150));
      await this.start();
    }
    if (!this.proc) throw new Error('行情工作进程未运行');
    const id = String(++this.sequence);
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`本地查询超时: ${method}`));
        }
      }, method === 'factor_research_round' || method.startsWith('factor_research_p2_')
        ? 600000
        : (method === 'factor_detail' || method === 'backtest' || method === 'factor_rotation' ? 600000
          : method.startsWith('live_') ? 90000 : 60000));
      this.pending.set(id, { resolve, reject, timer });
      try {
        this.proc.stdin.write(JSON.stringify({ id, method, params: params || {} }) + '\n', 'utf8');
      } catch (err) {
        this.pending.delete(id);
        clearTimeout(timer);
        reject(err);
      }
    });
  }

  stop() {
    this.stopping = true;
    try {
      if (this.proc && this.proc.stdin.writable) this.proc.stdin.end();
    } catch (_) {
      /* ignore */
    }
    if (this.proc) {
      const child = this.proc;
      setTimeout(() => {
        try {
          if (child.exitCode === null) child.kill();
        } catch (_) {
          /* ignore */
        }
      }, 800).unref?.();
    }
    this.proc = null;
    this.rejectAll(new Error('应用正在退出'));
  }
}

function createWindow() {
  const iconPath = firstExisting([
    path.join(APP_ROOT, 'build', 'icon.png'),
    path.join(APP_ROOT, 'build', 'icon.ico'),
  ]);
  const win = new BrowserWindow({
    width: 1600,
    height: 980,
    minWidth: 1120,
    minHeight: 720,
    show: false,
    frame: false,
    backgroundColor: '#0e1016',
    title: 'TDXView',
    icon: iconPath || undefined,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
      devTools: !app.isPackaged || process.env.TDXVIEW_DEVTOOLS === '1',
    },
  });
  mainWindow = win;

  win.once('ready-to-show', () => {
    // Smoke captures also need a painted window; hidden windows can be
    // throttled and produce blank captures on some Windows GPU drivers.
    win.show();
  });
  win.on('closed', () => {
    if (mainWindow === win) mainWindow = null;
  });
  win.on('maximize', () => win.webContents.send('window:maximized', true));
  win.on('unmaximize', () => win.webContents.send('window:maximized', false));
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (event, url) => {
    const current = win.webContents.getURL();
    if (url !== current) event.preventDefault();
  });
  win.webContents.on('will-attach-webview', (event) => event.preventDefault());

  const devUrl = process.env.TDXVIEW_DEV_URL;
  if (devUrl) {
    win.loadURL(devUrl);
    if (!smokeMode) win.webContents.openDevTools({ mode: 'detach' });
  } else {
    win.loadFile(path.join(APP_ROOT, 'dist', 'index.html'));
  }

  if (smokeMode) {
    const shot = process.env.TDXVIEW_SMOKE_SCREENSHOT;
    const delay = Number(process.env.TDXVIEW_SMOKE_DELAY_MS || 6500);
    win.webContents.once('did-finish-load', () => {
      setTimeout(async () => {
        try {
          const image = await win.webContents.capturePage();
          if (shot) fs.writeFileSync(shot, image.toPNG());
          if (process.env.TDXVIEW_SMOKE_RESULT) {
            fs.writeFileSync(
              process.env.TDXVIEW_SMOKE_RESULT,
              JSON.stringify({ ok: true, url: win.webContents.getURL(), title: win.getTitle() }),
            );
          }
        } catch (err) {
          console.error('[tdxview] smoke capture failed', err);
        } finally {
          app.quit();
        }
      }, delay);
    });
  }
  return win;
}

function registerIpc() {
  ipcMain.handle('tdx:request', async (_event, payload) => {
    if (!payload || typeof payload !== 'object') throw new Error('无效请求');
    const { method, params } = payload;
    return worker.request(String(method || ''), params && typeof params === 'object' ? params : {});
  });

  ipcMain.handle('app:info', async () => appInfo);

  ipcMain.handle('llm:get-config', async () => publicLlmConfig());
  ipcMain.handle('llm:add-provider', async (_event, payload) => addLlmProvider(payload));
  ipcMain.handle('llm:update-provider', async (_event, payload) => updateLlmProvider(payload));
  ipcMain.handle('llm:remove-provider', async (_event, payload) => removeLlmProvider(payload));
  ipcMain.handle('llm:select-model', async (_event, payload) => selectLlmModel(payload));
  ipcMain.handle('llm:test-provider', async (_event, payload) => {
    const target = llmProviderTarget(payload && payload.providerId, payload && payload.model);
    const result = await callLlm({
      messages: [{ role: 'user', content: '只回复 OK，不要解释。' }],
      temperature: 0,
    }, target);
    return {
      ok: true,
      reply: result.content.slice(0, 200),
      model: result.model,
      providerId: result.providerId,
      latencyMs: result.latencyMs,
    };
  });
  ipcMain.handle('llm:discover-models', async (_event, payload) => discoverLlmModels(payload && payload.providerId));
  ipcMain.handle('llm:chat', async (_event, payload) => callLlm(payload || {}));

  ipcMain.handle('window:minimize', () => {
    if (mainWindow) mainWindow.minimize();
  });
  ipcMain.handle('window:toggle-maximize', () => {
    if (!mainWindow) return false;
    if (mainWindow.isMaximized()) mainWindow.unmaximize();
    else mainWindow.maximize();
    return mainWindow.isMaximized();
  });
  ipcMain.handle('window:is-maximized', () => (mainWindow ? mainWindow.isMaximized() : false));
  ipcMain.handle('window:close', () => {
    if (mainWindow) mainWindow.close();
  });

  ipcMain.handle('dialog:save-png', async (_event, payload) => {
    if (!mainWindow) return { saved: false, canceled: true };
    const safeSymbol = String(payload?.symbol || 'chart').replace(/[^A-Za-z0-9_.-]/g, '_');
    const safeInterval = String(payload?.interval || '1D').replace(/[^A-Za-z0-9_-]/g, '_');
    const result = await dialog.showSaveDialog(mainWindow, {
      title: '保存 TDXView 图表快照',
      defaultPath: path.join(
        app.getPath('pictures'),
        `TDXView_${safeSymbol}_${safeInterval}_${new Date().toISOString().slice(0, 10)}.png`,
      ),
      filters: [{ name: 'PNG 图片', extensions: ['png'] }],
    });
    if (result.canceled || !result.filePath) return { saved: false, canceled: true };
    const filePath = result.filePath.toLowerCase().endsWith('.png')
      ? result.filePath
      : `${result.filePath}.png`;
    const image = await mainWindow.webContents.capturePage();
    fs.writeFileSync(filePath, image.toPNG());
    return { saved: true, canceled: false, filePath };
  });

  ipcMain.handle('dialog:save-csv', async (_event, payload) => {
    if (!mainWindow) return { saved: false, canceled: true };
    const content = typeof payload?.content === 'string' ? payload.content : '';
    const defaultName = String(payload?.defaultName || 'tdxview-export.csv').replace(/[\\/:*?"<>|]/g, '_');
    const result = await dialog.showSaveDialog(mainWindow, {
      title: '导出 CSV',
      defaultPath: path.join(app.getPath('documents'), defaultName.toLowerCase().endsWith('.csv') ? defaultName : `${defaultName}.csv`),
      filters: [{ name: 'CSV 表格', extensions: ['csv'] }],
    });
    if (result.canceled || !result.filePath) return { saved: false, canceled: true };
    const filePath = result.filePath.toLowerCase().endsWith('.csv')
      ? result.filePath
      : `${result.filePath}.csv`;
    // UTF-8 BOM keeps Chinese headers readable in Excel on Windows.
    fs.writeFileSync(filePath, '\ufeff' + content, 'utf8');
    return { saved: true, canceled: false, filePath };
  });

  ipcMain.handle('notify:show', (_event, payload) => {
    const title = String(payload?.title ?? 'TDXView 通知').slice(0, 120);
    const body = String(payload?.body ?? '').slice(0, 500);
    try {
      if (!Notification.isSupported()) return { shown: false, supported: false };
      new Notification({ title, body }).show();
      return { shown: true, supported: true };
    } catch (err) {
      return {
        shown: false,
        supported: false,
        error: err && err.message ? err.message : String(err),
      };
    }
  });

  ipcMain.handle('snapshot-watch:get', () => ({
    available: !smokeMode && process.env.TDXVIEW_SNAPSHOT_WATCH !== '0',
    enabled: Boolean(snapshotWatcher),
    dueEnabled: (readSnapshotWatchState() || {}).dueEnabled !== false,
  }));

  ipcMain.handle('snapshot-watch:set', (_event, enabled) => {
    const state = readSnapshotWatchState() || {};
    writeSnapshotWatchState({ ...state, enabled: Boolean(enabled) });
    return applySnapshotWatcher();
  });

  ipcMain.handle('snapshot-watch:set-due', (_event, enabled) => {
    const state = readSnapshotWatchState() || {};
    writeSnapshotWatchState({ ...state, dueEnabled: Boolean(enabled) });
    if (snapshotWatcher) {
      snapshotWatcher.stop();
      snapshotWatcher = null;
    }
    return applySnapshotWatcher();
  });

  ipcMain.handle('shell:open-data-folder', async () => {
    if (!warehouseRoot) return { ok: false, error: '行情仓库未找到' };
    const error = await shell.openPath(warehouseRoot);
    return error ? { ok: false, error } : { ok: true };
  });
}

if (process.env.TDXVIEW_SMOKE_SCREENSHOT || process.env.TDXVIEW_SMOKE === '1') smokeMode = true;

const singleInstance = app.requestSingleInstanceLock();
if (!singleInstance) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
    }
  });

  app.whenReady().then(() => {
    Menu.setApplicationMenu(null);
    warehouseRoot = resolveWarehouse();
    worker = new LocalWorker();
    appInfo = {
      version: app.getVersion(),
      productName: 'TDXView',
      platform: process.platform,
      isPackaged: app.isPackaged,
      warehouseRoot,
      userData: app.getPath('userData'),
      electron: process.versions.electron,
      chrome: process.versions.chrome,
      node: process.versions.node,
      mode: smokeMode ? 'smoke' : app.isPackaged ? 'packaged' : 'development',
    };

    session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
    session.defaultSession.setPermissionCheckHandler(() => false);
    registerIpc();
    createWindow();
    applySnapshotWatcher();

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });

  app.on('before-quit', () => {
    try {
      if (snapshotWatcher) snapshotWatcher.stop();
      if (worker) worker.stop();
    } catch (_) {
      /* ignore */
    }
  });
  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
      try {
        if (worker) worker.stop();
      } catch (_) {
        /* ignore */
      }
      app.quit();
    }
  });
}
