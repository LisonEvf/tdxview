import { useMemo, useState } from 'react';
import {
  Check,
  CircleAlert,
  Eye,
  EyeOff,
  Pencil,
  Plus,
  Trash2,
  X,
} from 'lucide-react';
import type {
  ExpressionDisplay,
  ExpressionEvaluation,
  ExpressionEvaluationState,
  ExpressionLayer,
  Interval,
} from '../types';
import { fmtFactorValue } from '../lib/format';

export const EXPRESSION_COLORS = [
  '#4c8dff',
  '#f5c84c',
  '#e071c9',
  '#c284ff',
  '#26a69a',
  '#ff9f43',
  '#ef5350',
  '#58d6e8',
];

const MAX_LAYERS = 6;

const DISPLAY_META: Record<ExpressionDisplay, { label: string; description: string }> = {
  curve: {
    label: '曲线',
    description: '新增一个副图窗格，逐根绘制表达式数值；布尔表达式绘制 0/1 阶梯线。',
  },
  points: {
    label: '触发点',
    description: '在每个结果有限且 > 0 的 K 线上标记圆点，适合事件或条件触发。',
  },
  range: {
    label: '触发区间',
    description: '将连续触发（结果有限且 > 0）的 K 线合并为半透明背景区间。',
  },
};

const EXAMPLES: Record<ExpressionDisplay, string[]> = {
  curve: ['ROC20', 'Mean($close, 5) / $close', 'Std($close, 20) / $close'],
  points: [
    '(ROC20 > 1.05) & (RSQR20 > 0.7)',
    '($close > Mean($close, 20)) & ($volume > Mean($volume, 20))',
    'Corr($close, Log($volume + 1), 20) > 0.3',
  ],
  range: ['$close > Mean($close, 20)', '(ROC20 > 1.05) & (MA20 < 1)', 'RSV20 > 0.8'],
};

interface ExpressionMenuProps {
  symbol: string;
  interval: Interval;
  intervalLabel: string;
  layers: ExpressionLayer[];
  evaluations: Record<string, ExpressionEvaluationState>;
  onChangeLayers: (layers: ExpressionLayer[]) => void;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function newId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID();
  return `expr-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
}

export function ExpressionMenu({
  symbol,
  interval,
  intervalLabel,
  layers,
  evaluations,
  onChangeLayers,
}: ExpressionMenuProps) {
  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftName, setDraftName] = useState('');
  const [draftExpression, setDraftExpression] = useState('');
  const [draftDisplay, setDraftDisplay] = useState<ExpressionDisplay>('points');
  const [draftColor, setDraftColor] = useState(EXPRESSION_COLORS[0]);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const editorOpen = adding || editingId !== null;

  const usedColors = useMemo(() => new Set(layers.map((layer) => layer.color)), [layers]);

  const startAdd = () => {
    setEditingId(null);
    setAdding(true);
    setDraftName(`表达式 ${layers.length + 1}`);
    setDraftExpression('');
    setDraftDisplay('points');
    setDraftColor(EXPRESSION_COLORS.find((color) => !usedColors.has(color)) || EXPRESSION_COLORS[layers.length % EXPRESSION_COLORS.length]);
    setFormError(null);
  };

  const startEdit = (layer: ExpressionLayer) => {
    setAdding(false);
    setEditingId(layer.id);
    setDraftName(layer.name);
    setDraftExpression(layer.expression);
    setDraftDisplay(layer.display);
    setDraftColor(layer.color);
    setFormError(null);
  };

  const closeEditor = () => {
    setAdding(false);
    setEditingId(null);
    setFormError(null);
  };

  const saveDraft = async () => {
    const expression = draftExpression.trim();
    if (!expression) {
      setFormError('请输入 Qlib 表达式');
      return;
    }
    if (!editingId && layers.length >= MAX_LAYERS) {
      setFormError(`最多同时保存 ${MAX_LAYERS} 个表达式图层，请先删除一个。`);
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      // Validate against the same worker endpoint the chart will use, so an
      // invalid expression never becomes a broken saved layer.
      await window.tdxview.request<ExpressionEvaluation>('evaluate_expression', {
        symbol,
        interval,
        expression,
      });
      const name = draftName.trim() || `表达式 ${layers.length + 1}`;
      let next: ExpressionLayer[];
      if (editingId) {
        next = layers.map((layer) =>
          layer.id === editingId
            ? { ...layer, name, expression, display: draftDisplay, color: draftColor }
            : layer,
        );
      } else {
        next = [
          ...layers,
          {
            id: newId(),
            name,
            expression,
            display: draftDisplay,
            color: draftColor,
            visible: true,
          },
        ];
      }
      onChangeLayers(next);
      closeEditor();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const removeLayer = (id: string) => {
    onChangeLayers(layers.filter((layer) => layer.id !== id));
    if (editingId === id) closeEditor();
  };

  const toggleLayer = (id: string) => {
    onChangeLayers(layers.map((layer) => (layer.id === id ? { ...layer, visible: !layer.visible } : layer)));
  };

  const modeLabel = (display: ExpressionDisplay) => DISPLAY_META[display].label;

  const layerStatus = (layer: ExpressionLayer) => {
    if (!layer.visible) return { text: '已隐藏', kind: 'muted', detail: '' };
    const state = evaluations[layer.id];
    if (state?.error) return { text: state.error, kind: 'error', detail: '' };
    if (state?.loading) return { text: '计算中…', kind: 'loading', detail: '' };
    const data = state?.data;
    const current = data && data.symbol === symbol && data.interval === interval && data.expression === layer.expression;
    if (!data || !current) return { text: '等待计算…', kind: 'loading', detail: '' };
    if (data.count === 0 && layer.display !== 'curve') {
      return {
        text: '当前区间无触发',
        kind: 'muted',
        detail: [data.usedFactors.join(' · '), data.usedFields.join(' · ')].filter(Boolean).join(' · '),
      };
    }
    if (layer.display === 'points') {
      return { text: `${data.count} 个触发点`, kind: 'ready', detail: [data.usedFactors.join(' · '), data.usedFields.join(' · ')].filter(Boolean).join(' · ') };
    }
    if (layer.display === 'range') {
      return { text: `${data.count} 个触发点 · ${data.rangeCount} 段区间`, kind: 'ready', detail: [data.usedFactors.join(' · '), data.usedFields.join(' · ')].filter(Boolean).join(' · ') };
    }
    return {
      text: `最新 ${fmtFactorValue(data.lastValue)}${data.isBoolean ? '（布尔 0/1）' : ''}`,
      kind: 'ready',
      detail: [data.usedFactors.join(' · '), data.usedFields.join(' · ')].filter(Boolean).join(' · '),
    };
  };

  return (
    <div className="expression-menu" role="dialog" aria-label="Qlib 表达式图层">
      <div className="expr-menu-head">
        <div>
          <strong>Qlib 表达式图层</strong>
          <span>输入 Qlib 风格表达式，在当前周期 K 线上计算并叠加显示</span>
        </div>
        <span className="expr-head-meta">{symbol} · {intervalLabel}</span>
      </div>

      {!editorOpen && (
        <>
          <div className="expr-layer-list">
            {layers.length === 0 && (
              <div className="expr-empty">
                <div className="expr-empty-icon">ƒx</div>
                <strong>还没有表达式图层</strong>
                <p>
                  用 Qlib 表达式在图中画出因子曲线、触发点或触发区间。也可以直接引用内置
                  Alpha158 因子，例如 <code>ROC20</code> 或 <code>RSQR20</code>。
                </p>
                <div className="expr-empty-examples">
                  {['ROC20 > 1.05', '$close > Mean($close, 20)'].map((example) => (
                    <button
                      key={example}
                      className="expr-example-chip"
                      onClick={() => {
                        startAdd();
                        setDraftExpression(example);
                        setDraftDisplay(example.includes('>') ? 'range' : 'curve');
                      }}
                    >
                      {example}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {layers.map((layer) => {
              const status = layerStatus(layer);
              const state = evaluations[layer.id];
              const currentData = state?.data;
              return (
                <div className="expr-layer-row" data-layer-id={layer.id} key={layer.id}>
                  <button
                    className="expr-eye"
                    title={layer.visible ? '隐藏图层' : '显示图层'}
                    aria-label={layer.visible ? '隐藏图层' : '显示图层'}
                    aria-pressed={layer.visible}
                    onClick={() => toggleLayer(layer.id)}
                  >
                    {layer.visible ? <Eye size={15} /> : <EyeOff size={15} />}
                  </button>
                  <span className="expr-color-dot" style={{ background: layer.color }} />
                  <div className="expr-row-main">
                    <div className="expr-row-title">
                      <strong>{layer.name}</strong>
                      <span className={`expr-mode-pill mode-${layer.display}`}>{modeLabel(layer.display)}</span>
                      {currentData?.lookahead && (
                        <span className="expr-lookahead" title="表达式包含 Ref/Delta 负数，使用了未来数据">
                          未来引用
                        </span>
                      )}
                    </div>
                    <code className="expr-row-code" title={layer.expression}>{layer.expression}</code>
                    <div className={`expr-row-status kind-${status.kind}`}>
                      {status.kind === 'loading' && <span className="expr-mini-spinner" />}
                      <span className="expr-status-text">{status.text}</span>
                      {status.detail && <span className="expr-status-detail">· {status.detail}</span>}
                    </div>
                  </div>
                  <div className="expr-row-actions">
                    <button title="编辑表达式" aria-label="编辑表达式" onClick={() => startEdit(layer)}>
                      <Pencil size={13} />
                    </button>
                    <button title="删除表达式" aria-label="删除表达式" onClick={() => removeLayer(layer.id)}>
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="expr-menu-footer">
            <button className="btn btn-primary btn-small expr-add-btn" disabled={layers.length >= MAX_LAYERS} onClick={startAdd}>
              <Plus size={13} /> 新建表达式
            </button>
            <span className="expr-layer-count">{layers.length} / {MAX_LAYERS} 层</span>
          </div>
          <div className="expr-help-note">
            触发条件：结果有限且 &gt; 0。示例：<code>(ROC20 &gt; 1.05) &amp; ($close &gt; Mean($close, 20))</code>；
            取值曲线：<code>Mean($close, 5) / $close</code>。
          </div>
        </>
      )}

      {editorOpen && (
        <div className="expr-editor">
          <div className="expr-editor-head">
            <strong>{editingId ? '编辑表达式图层' : '新建表达式图层'}</strong>
            <button className="expr-cancel" title="取消编辑" aria-label="取消编辑" onClick={closeEditor}>
              <X size={15} />
            </button>
          </div>
          <div className="expr-editor-meta">{symbol} · {intervalLabel} · 按当前周期 K 线计算</div>

          <label className="expr-field">
            <span>图层名称</span>
            <input
              className="expr-name"
              value={draftName}
              onChange={(event) => setDraftName(event.target.value)}
              placeholder="例如：20 日动量突破"
              maxLength={36}
            />
          </label>

          <label className="expr-field">
            <span>Qlib 表达式</span>
            <textarea
              className="expr-input"
              value={draftExpression}
              onChange={(event) => {
                setDraftExpression(event.target.value);
                if (formError) setFormError(null);
              }}
              placeholder="例如：(ROC20 > 1.05) & ($close > Mean($close, 20))"
              spellCheck={false}
              autoFocus
              rows={3}
              maxLength={1000}
            />
          </label>

          <div className="expr-examples-label">示例（点击填入）</div>
          <div className="expr-examples">
            {EXAMPLES[draftDisplay].map((example) => (
              <button key={example} className="expr-example-chip" onClick={() => setDraftExpression(example)} title="填入此示例">
                {example}
              </button>
            ))}
          </div>

          <div className="expr-field-label">显示方式</div>
          <div className="expr-modes" role="radiogroup" aria-label="显示方式">
            {(Object.keys(DISPLAY_META) as ExpressionDisplay[]).map((mode) => (
              <button
                key={mode}
                role="radio"
                aria-checked={draftDisplay === mode}
                className={`expr-mode-btn ${draftDisplay === mode ? 'active' : ''}`}
                data-mode={mode}
                onClick={() => setDraftDisplay(mode)}
              >
                {draftDisplay === mode && <Check size={12} />}
                {DISPLAY_META[mode].label}
              </button>
            ))}
          </div>
          <div className="expr-mode-desc">{DISPLAY_META[draftDisplay].description}</div>

          <div className="expr-field-label">图层颜色</div>
          <div className="expr-colors" aria-label="图层颜色">
            {EXPRESSION_COLORS.map((color) => (
              <button
                key={color}
                className={`expr-color ${draftColor === color ? 'active' : ''}`}
                style={{ background: color }}
                title={color}
                aria-label={`选择颜色 ${color}`}
                aria-pressed={draftColor === color}
                onClick={() => setDraftColor(color)}
              >
                {draftColor === color && <Check size={11} />}
              </button>
            ))}
          </div>

          {formError && (
            <div className="expr-form-error" role="alert">
              <CircleAlert size={14} />
              <span>{formError}</span>
            </div>
          )}

          <div className="expr-editor-actions">
            <button className="btn btn-secondary btn-small expr-cancel-btn" onClick={closeEditor} disabled={saving}>
              取消
            </button>
            <button className="btn btn-primary btn-small expr-save" onClick={() => void saveDraft()} disabled={saving}>
              {saving ? '验证中…' : editingId ? '保存修改' : '验证并添加'}
            </button>
          </div>

          <div className="expr-syntax-note">
            字段：<code>$open $high $low $close $volume $amount $vwap</code>；
            也可使用内置 Alpha158 因子 ID（如 <code>ROC20</code>）。
            逻辑用 <code>&amp;</code> / <code>|</code> / <code>~</code>（需要给每个比较加括号），
            或 <code>And()</code> / <code>Or()</code> / <code>Not()</code>；也可以用 <code>&amp;&amp;</code> / <code>||</code>。
            支持 <code>Mean/Std/Ref/Corr/Slope/Rsquare/Quantile/If</code> 等 Qlib 算子。
          </div>
        </div>
      )}
    </div>
  );
}
