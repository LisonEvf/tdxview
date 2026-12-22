import { useEffect, useRef, useState } from 'react';
import { Check, Eye, EyeOff, KeyRound, Plus, RefreshCw, Settings2, Trash2, X } from 'lucide-react';
import type { LlmConfig, LlmProviderPreset, LlmProviderView } from '../types';

interface ProviderDraft {
  presetId: string;
  isNew: boolean;
  id: string;
  name: string;
  baseUrl: string;
  apiKeyEnv: string;
  modelsText: string;
  apiKey: string;
  keyAction: 'keep' | 'replace' | 'clear';
}

interface SettingsStatus {
  kind: 'ok' | 'error' | 'info';
  text: string;
}

interface LlmSettingsModalProps {
  open: boolean;
  onClose: () => void;
  onConfigChange: (config: LlmConfig) => void;
}

function cleanError(error: unknown): string {
  const text = error instanceof Error ? error.message : String(error);
  return text.replace(/^Error invoking remote method '[^']+': (?:Error: )?/, '');
}

function parseModels(text: string): string[] {
  const models: string[] = [];
  for (const part of text.split(/[\n,，]+/)) {
    const model = part.trim();
    if (model && !models.includes(model)) models.push(model);
  }
  return models;
}

function editDraft(provider: LlmProviderView): ProviderDraft {
  return {
    presetId: '',
    isNew: false,
    id: provider.id,
    name: provider.name,
    baseUrl: provider.baseUrl,
    apiKeyEnv: provider.apiKeyEnv,
    modelsText: provider.models.join('\n'),
    apiKey: '',
    keyAction: provider.hasStoredKey ? 'keep' : 'replace',
  };
}

function addDraft(preset: LlmProviderPreset | null): ProviderDraft {
  return {
    presetId: preset ? preset.id : 'custom',
    isNew: true,
    id: preset ? preset.id : '',
    name: preset ? preset.name : '',
    baseUrl: preset ? preset.baseUrl : '',
    apiKeyEnv: preset ? preset.apiKeyEnv : '',
    modelsText: preset ? preset.models.join('\n') : '',
    apiKey: '',
    keyAction: 'replace',
  };
}

export function LlmSettingsModal({ open, onClose, onConfigChange }: LlmSettingsModalProps) {
  const [config, setConfig] = useState<LlmConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState('');
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState<ProviderDraft | null>(null);
  const [status, setStatus] = useState<SettingsStatus | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [showKey, setShowKey] = useState(false);
  const [discovered, setDiscovered] = useState<string[]>([]);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const requestSeq = useRef(0);
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const backdropPressed = useRef(false);

  const applyConfig = (next: LlmConfig) => {
    setConfig(next);
    onConfigChange(next);
  };

  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    setLoading(true);
    setStatus(null);
    setAdding(false);
    setDiscovered([]);
    setPicked(new Set());
    setShowKey(false);
    const seq = ++requestSeq.current;
    window.tdxview.llm
      .getConfig()
      .then((next) => {
        if (cancelled || seq !== requestSeq.current) return;
        applyConfig(next);
        const provider = next.providers.find((item) => item.id === next.activeProviderId) || next.providers[0] || null;
        setSelectedId(provider?.id || '');
        setDraft(provider ? editDraft(provider) : null);
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled || seq !== requestSeq.current) return;
        setStatus({ kind: 'error', text: cleanError(err) });
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!open || !dialog) return undefined;
    if (!dialog.open) dialog.showModal();
    return () => {
      if (dialog.open) dialog.close();
    };
  }, [open]);

  if (!open) return null;

  const providers = config?.providers || [];
  const savedProvider = config?.providers.find((item) => item.id === draft?.id) || null;
  const availablePresets = (config?.presets || []).filter((preset) => !providers.some((provider) => provider.id === preset.id));
  const draftModels = parseModels(draft?.modelsText || '');

  const chooseProvider = (id: string) => {
    const provider = providers.find((item) => item.id === id);
    if (!provider) return;
    setAdding(false);
    setSelectedId(id);
    setDraft(editDraft(provider));
    setDiscovered([]);
    setPicked(new Set());
    setStatus(null);
    setShowKey(false);
  };

  const startAdd = () => {
    const preset = availablePresets[0] || null;
    setAdding(true);
    setSelectedId('');
    setDraft(addDraft(preset));
    setDiscovered([]);
    setPicked(new Set());
    setStatus(null);
    setShowKey(false);
  };

  const changePreset = (presetId: string) => {
    if (presetId === 'custom') {
      setDraft(addDraft(null));
    } else {
      const preset = config?.presets.find((item) => item.id === presetId) || null;
      setDraft(addDraft(preset));
    }
    setDiscovered([]);
    setPicked(new Set());
    setStatus(null);
  };

  const updateDraft = (patch: Partial<ProviderDraft>) => {
    setDraft((prev) => (prev ? { ...prev, ...patch } : prev));
    if (status?.kind === 'error') setStatus(null);
  };

  const saveDraft = async () => {
    if (!draft) return;
    if (!adding && draft.keyAction === 'replace' && !draft.apiKey.trim() && savedProvider?.hasStoredKey) {
      setStatus({ kind: 'error', text: '请输入新的 API Key，或取消「更换 API Key」。' });
      return;
    }
    const models = parseModels(draft.modelsText);
    setBusy('save');
    setStatus(null);
    try {
      let next: LlmConfig;
      if (adding) {
        next = await window.tdxview.llm.addProvider({
          presetId: draft.presetId,
          id: draft.id,
          name: draft.name,
          baseUrl: draft.baseUrl,
          apiKeyEnv: draft.apiKeyEnv,
          models,
          apiKey: draft.apiKey.trim() || undefined,
        });
        const savedId = draft.id.trim().toLowerCase();
        const provider = next.providers.find((item) => item.id === savedId) || next.providers[next.providers.length - 1];
        applyConfig(next);
        setAdding(false);
        setSelectedId(provider.id);
        setDraft(editDraft(provider));
        setStatus({ kind: 'ok', text: `已添加提供商「${provider.name}」。可在模型列表中选一个模型设为当前。` });
        setDiscovered([]);
        setPicked(new Set());
      } else {
        next = await window.tdxview.llm.updateProvider({
          id: draft.id,
          name: draft.name,
          baseUrl: draft.baseUrl,
          apiKeyEnv: draft.apiKeyEnv,
          models,
          ...(draft.keyAction === 'replace' && draft.apiKey.trim() ? { apiKey: draft.apiKey.trim() } : {}),
          ...(draft.keyAction === 'clear' ? { clearKey: true } : {}),
        });
        const provider = next.providers.find((item) => item.id === draft.id) || next.providers[0];
        applyConfig(next);
        setDraft(editDraft(provider));
        setSelectedId(provider.id);
        setStatus({ kind: 'ok', text: '提供商配置已保存。' });
        setDiscovered([]);
        setPicked(new Set());
      }
      setShowKey(false);
    } catch (err) {
      setStatus({ kind: 'error', text: cleanError(err) });
    } finally {
      setBusy(null);
    }
  };

  const deleteProvider = async () => {
    if (!draft || adding) return;
    setBusy('delete');
    setStatus(null);
    try {
      const next = await window.tdxview.llm.removeProvider({ id: draft.id });
      applyConfig(next);
      const provider = next.providers.find((item) => item.id === next.activeProviderId) || next.providers[0];
      setSelectedId(provider?.id || '');
      setDraft(provider ? editDraft(provider) : null);
      setDiscovered([]);
      setPicked(new Set());
      setStatus({ kind: 'ok', text: '提供商已删除。' });
    } catch (err) {
      setStatus({ kind: 'error', text: cleanError(err) });
    } finally {
      setBusy(null);
    }
  };

  const testProvider = async () => {
    if (!draft || adding) return;
    setBusy('test');
    setStatus(null);
    try {
      const result = await window.tdxview.llm.testProvider({ providerId: draft.id });
      setStatus({
        kind: 'ok',
        text: `连接成功 · ${result.providerId} / ${result.model} · ${result.latencyMs} ms · 回复：${result.reply || '（空）'}`,
      });
    } catch (err) {
      setStatus({ kind: 'error', text: cleanError(err) });
    } finally {
      setBusy(null);
    }
  };

  const discoverModels = async () => {
    if (!draft || adding) return;
    setBusy('discover');
    setStatus(null);
    try {
      const result = await window.tdxview.llm.discoverModels({ providerId: draft.id });
      setDiscovered(result.models);
      setPicked(new Set(result.models.filter((model) => draftModels.includes(model))));
      setStatus({
        kind: result.models.length ? 'ok' : 'info',
        text: result.models.length ? `发现 ${result.models.length} 个模型。勾选后点击「加入所选模型」，再保存提供商。` : '端点没有返回可用模型，请手动填写模型 ID。',
      });
    } catch (err) {
      setStatus({ kind: 'error', text: cleanError(err) });
    } finally {
      setBusy(null);
    }
  };

  const applyDiscovered = () => {
    if (picked.size === 0) {
      setStatus({ kind: 'info', text: '请先勾选要加入的模型。' });
      return;
    }
    const merged = [...draftModels];
    for (const model of discovered) {
      if (picked.has(model) && !merged.includes(model)) merged.push(model);
    }
    updateDraft({ modelsText: merged.join('\n') });
    setStatus({ kind: 'ok', text: `已加入 ${picked.size} 个模型到草稿，点击「保存提供商」后生效。` });
  };

  const selectModel = async (providerId: string, model: string) => {
    setBusy(`model:${model}`);
    setStatus(null);
    try {
      const next = await window.tdxview.llm.selectModel({ providerId, model });
      applyConfig(next);
      setStatus({ kind: 'ok', text: `当前模型已切换为 ${providerId} / ${model}；下一次请求生效。` });
    } catch (err) {
      setStatus({ kind: 'error', text: cleanError(err) });
    } finally {
      setBusy(null);
    }
  };

  const togglePicked = (model: string) => {
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(model)) next.delete(model);
      else next.add(model);
      return next;
    });
  };

  const isOutside = (dialog: HTMLDialogElement, event: { clientX: number; clientY: number }) => {
    const rect = dialog.getBoundingClientRect();
    return event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom;
  };

  return (
    <dialog
      ref={dialogRef}
      className="llm-settings-modal"
      aria-labelledby="llm-settings-title"
      onClose={onClose}
      onPointerDown={(event) => {
        backdropPressed.current = event.target === event.currentTarget && isOutside(event.currentTarget, event);
      }}
      onPointerUp={(event) => {
        if (backdropPressed.current && isOutside(event.currentTarget, event)) onClose();
        backdropPressed.current = false;
      }}
    >
        <header className="llm-settings-header">
          <span className="llm-settings-icon"><Settings2 size={18} /></span>
          <div>
            <div className="llm-settings-kicker">模型设置 · 参考 DSH：提供商 / 凭据 / 模型列表</div>
            <h2 id="llm-settings-title">管理模型提供商</h2>
          </div>
          <div className="llm-settings-head-note">
            <span>API Key 只写、不回显</span>
            <span>Provider ID 创建后不可改</span>
            <span>切换模型下一次请求生效</span>
          </div>
          <button className="iconbtn llm-settings-close" title="关闭模型设置（Esc）" aria-label="关闭模型设置" onClick={onClose} autoFocus>
            <X size={18} />
          </button>
        </header>

        <div className="llm-settings-body">
          <aside className="llm-provider-list">
            <div className="llm-provider-list-title">
              <span>已配置的提供商</span>
              <span className="llm-provider-count">{providers.length}</span>
            </div>
            {loading && <div className="llm-provider-loading">正在读取提供商配置…</div>}
            {providers.map((provider) => {
              const active = provider.id === config?.activeProviderId;
              return (
                <button
                  key={provider.id}
                  className={`llm-provider-card ${!adding && selectedId === provider.id ? 'active' : ''}`}
                  data-provider={provider.id}
                  onClick={() => chooseProvider(provider.id)}
                >
                  <div className="llm-provider-card-head">
                    <strong>{provider.name}</strong>
                    {active && <em>当前</em>}
                  </div>
                  <code>{provider.id}</code>
                  <div className="llm-provider-url">{provider.baseUrl}</div>
                  <div className="llm-provider-meta">
                    <span className={`llm-key-state ${provider.hasKey ? 'ok' : 'missing'}`}>
                      <i /> {provider.hasStoredKey ? '已保存 Key' : provider.hasEnvKey ? '环境变量 Key' : '缺少 Key'}
                    </span>
                    <span>{provider.models.length} 个模型</span>
                  </div>
                </button>
              );
            })}
            <button className="llm-add-provider" onClick={startAdd} disabled={loading}>
              <Plus size={14} /> 添加模型提供商
            </button>
            <p className="llm-provider-list-note">
              内置预设：{config?.presets.map((preset) => preset.name).join('、') || '—'}。也可以添加自定义 OpenAI 兼容 API。
            </p>
          </aside>

          <section className="llm-provider-editor">
            {loading && <div className="llm-editor-loading">载入中…</div>}
            {!loading && draft && (
              <>
                <div className="llm-editor-head">
                  <div>
                    <div className="llm-editor-kicker">{adding ? '新增提供商' : `编辑提供商 · ${draft.id}`}</div>
                    <h3>{adding ? '添加模型提供商' : draft.name}</h3>
                  </div>
                  {!adding && config && config.providers.length <= 1 && (
                    <span className="llm-editor-hint">至少保留一个提供商</span>
                  )}
                </div>

                {adding && (
                  <label className="llm-field">
                    <span>选择预设（Provider ID 创建后不可修改）</span>
                    <select
                      className="llm-preset-select"
                      value={draft.presetId || 'custom'}
                      onChange={(event) => changePreset(event.target.value)}
                    >
                      {availablePresets.map((preset) => (
                        <option key={preset.id} value={preset.id}>{preset.name} · {preset.id}</option>
                      ))}
                      <option value="custom">自定义 OpenAI 兼容 API</option>
                    </select>
                  </label>
                )}

                <div className="llm-editor-grid">
                  <label className="llm-field">
                    <span>显示名称</span>
                    <input
                      className="llm-provider-name"
                      value={draft.name}
                      onChange={(event) => updateDraft({ name: event.target.value })}
                      placeholder={adding ? '例如：公司网关 / Kimi' : ''}
                      disabled={busy !== null}
                    />
                  </label>
                  <label className="llm-field">
                    <span>Provider ID（小写字母/数字/._-，创建后不可改）</span>
                    <input
                      className="llm-provider-id"
                      value={draft.id}
                      onChange={(event) => updateDraft({ id: event.target.value })}
                      disabled={!adding || busy !== null}
                      placeholder="例如：my-gateway"
                      spellCheck={false}
                    />
                  </label>
                  <label className="llm-field llm-field-wide">
                    <span>Base URL（OpenAI 兼容接口根地址；可粘贴到 /chat/completions，会自动去掉该后缀）</span>
                    <input
                      className="llm-base-url"
                      value={draft.baseUrl}
                      onChange={(event) => updateDraft({ baseUrl: event.target.value })}
                      placeholder="https://api.deepseek.com 或 https://gateway.example/v1"
                      spellCheck={false}
                      disabled={busy !== null}
                    />
                  </label>
                  <label className="llm-field">
                    <span>API 协议</span>
                    <input value="OpenAI Chat Completions" readOnly disabled />
                  </label>
                  <label className="llm-field">
                    <span>API Key 环境变量（可选后备）</span>
                    <input
                      className="llm-api-key-env"
                      value={draft.apiKeyEnv}
                      onChange={(event) => updateDraft({ apiKeyEnv: event.target.value })}
                      placeholder="例如 DEEPSEEK_API_KEY"
                      spellCheck={false}
                      disabled={busy !== null}
                    />
                    {!adding && savedProvider && draft.apiKeyEnv === savedProvider.apiKeyEnv && savedProvider.apiKeyEnv && (
                      <small className={savedProvider.hasEnvKey ? 'llm-env-ok' : 'llm-env-missing'}>
                        {savedProvider.hasEnvKey ? '检测到该环境变量已设置（无保存 Key 时使用）' : '当前进程未检测到该环境变量'}
                      </small>
                    )}
                  </label>
                </div>

                <div className="llm-key-section">
                  <div className="llm-key-head"><KeyRound size={13} /> API Key <span>（凭据只写，不能读回明文）</span></div>
                  {!adding && savedProvider?.hasStoredKey && draft.keyAction === 'keep' && (
                    <div className="llm-key-saved">
                      <code className="llm-key-masked">{savedProvider.keyMasked}</code>
                      <span>{savedProvider.secureStorage ? 'safeStorage 加密保存' : '本机文件保存（系统安全存储不可用）'}</span>
                      <button className="llm-key-replace" onClick={() => { updateDraft({ keyAction: 'replace' }); setShowKey(false); }}>
                        更换 API Key
                      </button>
                      <button className="llm-key-clear" onClick={() => updateDraft({ keyAction: 'clear' })}>
                        清除 API Key
                      </button>
                    </div>
                  )}
                  {draft.keyAction === 'clear' && (
                    <div className="llm-key-clear-note">
                      保存后将清除本机保存的 API Key；环境变量仍可作为后备。
                      <button onClick={() => updateDraft({ keyAction: 'keep' })}>撤销</button>
                    </div>
                  )}
                  {draft.keyAction === 'replace' && (
                    <div className="llm-key-input-row">
                      <input
                        className="llm-api-key"
                        type={showKey ? 'text' : 'password'}
                        value={draft.apiKey}
                        onChange={(event) => updateDraft({ apiKey: event.target.value })}
                        placeholder={!adding && savedProvider?.hasStoredKey ? '输入新的 API Key（不修改请点上方「取消更换」）' : '输入 API Key；也可留空，使用环境变量或不配置 Key'}
                        autoComplete="off"
                        spellCheck={false}
                        disabled={busy !== null}
                      />
                      <button type="button" className="llm-key-eye" title={showKey ? '隐藏 API Key' : '显示 API Key'} aria-label={showKey ? '隐藏 API Key' : '显示 API Key'} aria-pressed={showKey} onClick={() => setShowKey((value) => !value)}>
                        {showKey ? <EyeOff size={14} /> : <Eye size={14} />}
                      </button>
                      {!adding && savedProvider?.hasStoredKey && (
                        <button className="llm-key-cancel" onClick={() => { updateDraft({ keyAction: 'keep', apiKey: '' }); setShowKey(false); }}>
                          取消更换
                        </button>
                      )}
                    </div>
                  )}
                  {adding && !config?.encryptionAvailable && (
                    <div className="llm-key-warning">当前系统安全存储不可用；保存的 API Key 会以本机文件形式保存。</div>
                  )}
                </div>

                <div className="llm-models-section">
                  <div className="llm-models-head">
                    <div>
                      <strong>模型列表</strong>
                      <span>每行/逗号一个模型 ID；至少一个才能对话。保存后点击模型可设为当前。</span>
                    </div>
                    <button className="btn btn-secondary btn-small llm-discover-models" disabled={adding || busy !== null} onClick={() => void discoverModels()} title={adding ? '请先保存提供商，再获取可用模型' : 'GET 提供商 /models 端点'}>
                      <RefreshCw size={12} /> 获取可用模型
                    </button>
                  </div>
                  <textarea
                    className="llm-models-input"
                    value={draft.modelsText}
                    onChange={(event) => updateDraft({ modelsText: event.target.value })}
                    rows={3}
                    spellCheck={false}
                    placeholder="deepseek-chat&#10;deepseek-reasoner"
                    disabled={busy !== null}
                  />
                  {discovered.length > 0 && (
                    <div className="llm-discovered">
                      <div className="llm-discovered-head">
                        <span>端点返回的模型（点击勾选）</span>
                        <button className="llm-add-discovered" disabled={picked.size === 0 || busy !== null} onClick={applyDiscovered}>
                          加入所选模型（{picked.size}）
                        </button>
                      </div>
                      <div className="llm-discovered-list">
                        {discovered.map((model) => (
                          <label key={model} className={`llm-discovered-item ${picked.has(model) ? 'picked' : ''}`}>
                            <input type="checkbox" checked={picked.has(model)} onChange={() => togglePicked(model)} />
                            <code>{model}</code>
                          </label>
                        ))}
                      </div>
                    </div>
                  )}
                  {!adding && savedProvider && savedProvider.models.length > 0 && (
                    <div className="llm-model-quick">
                      <span>当前会话模型（点击切换）</span>
                      <div>
                        {savedProvider.models.map((model) => {
                          const active = config?.activeProviderId === savedProvider.id && config?.activeModel === model;
                          return (
                            <button
                              key={model}
                              className={`llm-model-pick ${active ? 'active' : ''}`}
                              disabled={busy !== null}
                              onClick={() => void selectModel(savedProvider.id, model)}
                            >
                              {active && <Check size={11} />} {model}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>

                <div className="llm-editor-actions">
                  {!adding && (
                    <button className="btn btn-secondary btn-small llm-provider-delete" disabled={busy !== null || (config?.providers.length || 0) <= 1} onClick={() => void deleteProvider()} title={(config?.providers.length || 0) <= 1 ? '至少保留一个提供商' : '删除此提供商'}>
                      <Trash2 size={12} /> 删除提供商
                    </button>
                  )}
                  <span className="llm-editor-action-spacer" />
                  {!adding && (
                    <button className="btn btn-secondary btn-small llm-provider-test" disabled={busy !== null} onClick={() => void testProvider()}>
                      {busy === 'test' ? '测试中…' : '测试连接'}
                    </button>
                  )}
                  <button className="btn btn-primary btn-small llm-provider-save" disabled={busy !== null} onClick={() => void saveDraft()}>
                    {busy === 'save' ? '保存中…' : adding ? '保存提供商' : '保存提供商'}
                  </button>
                </div>
              </>
            )}
            {!loading && !draft && (
              <div className="llm-editor-empty">还没有选择提供商；点击左侧「添加模型提供商」开始。</div>
            )}
            <div className={`llm-settings-status ${status?.kind || ''}`} role="status">
              {status?.text || ''}
            </div>
            <div className="llm-settings-note">
              参考 DSH 的模型设置：内置/自定义提供商、写而不读的 API Key、环境变量后备、模型发现与可切换的当前模型。
              当前客户端协议支持 OpenAI Chat Completions（不包含 Anthropic / Gemini 原生协议）。配置文件：userData/llm-config.json。
            </div>
          </section>
        </div>
    </dialog>
  );
}
