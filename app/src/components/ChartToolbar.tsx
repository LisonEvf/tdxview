import { useEffect, useRef, useState } from 'react';
import {
  Braces,
  ChartCandlestick,
  Check,
  ChevronDown,
  FlaskConical,
  RotateCcw,
  SlidersHorizontal,
} from 'lucide-react';
import type {
  AdjustType,
  ChartLayout,
  ChartScaleMode,
  ChartStyle,
  ExpressionEvaluationState,
  ExpressionLayer,
  Interval,
} from '../types';
import { INTERVAL_LABELS } from '../lib/format';
import {
  builtinIndicatorTemplates,
  cloneIndicatorState,
  createDefaultIndicatorState,
  INDICATOR_DEFINITIONS,
  indicatorLabel,
  setIndicatorParam,
  type IndicatorDefinition,
  type IndicatorKey,
  type IndicatorState,
  type IndicatorTemplate,
  countActiveIndicators,
} from '../lib/indicators';
import { ExpressionMenu } from './ExpressionMenu';

export const TIMEFRAMES: { id: Interval; label: string; title: string }[] = [
  { id: 'intraday', label: '分时', title: '最新交易日分时走势（价格线 + 均价线，240 根 1 分钟线）' },
  { id: '1m', label: '1分', title: '1 分钟' },
  { id: '5m', label: '5分', title: '5 分钟' },
  { id: '15m', label: '15分', title: '15 分钟' },
  { id: '30m', label: '30分', title: '30 分钟' },
  { id: '1h', label: '1时', title: '1 小时' },
  { id: '1D', label: '日', title: '日线' },
  { id: '1W', label: '周', title: '周线' },
  { id: '1M', label: '月', title: '月线' },
];

const CHART_STYLES: { id: ChartStyle; label: string }[] = [
  { id: 'candles', label: 'K线图' },
  { id: 'hollow', label: '空心K线' },
  { id: 'line', label: '收盘线' },
  { id: 'area', label: '面积图' },
];

interface ChartToolbarProps {
  interval: Interval;
  onIntervalChange: (interval: Interval) => void;
  chartStyle: ChartStyle;
  onChartStyleChange: (style: ChartStyle) => void;
  adjust: AdjustType;
  onAdjustChange: (adjust: AdjustType) => void;
  scaleMode: ChartScaleMode;
  onScaleModeChange: (mode: ChartScaleMode) => void;
  layout: ChartLayout;
  onLayoutChange: (layout: ChartLayout) => void;
  compareSymbol: string | null;
  onPickCompare: () => void;
  onClearCompare: () => void;
  indicators: IndicatorState;
  onToggleIndicator: (key: IndicatorKey) => void;
  onSetIndicators: (state: IndicatorState) => void;
  customTemplates: IndicatorTemplate[];
  onSaveTemplate: () => void;
  onDeleteTemplate: (id: string) => void;
  onOpenFactor: () => void;
  symbol: string;
  expressionLayers: ExpressionLayer[];
  expressionEvaluations: Record<string, ExpressionEvaluationState>;
  onChangeExpressionLayers: (layers: ExpressionLayer[]) => void;
}

export function ChartToolbar({
  interval,
  onIntervalChange,
  chartStyle,
  onChartStyleChange,
  adjust,
  onAdjustChange,
  scaleMode,
  onScaleModeChange,
  layout,
  onLayoutChange,
  compareSymbol,
  onPickCompare,
  onClearCompare,
  indicators,
  onToggleIndicator,
  onSetIndicators,
  customTemplates,
  onSaveTemplate,
  onDeleteTemplate,
  onOpenFactor,
  symbol,
  expressionLayers,
  expressionEvaluations,
  onChangeExpressionLayers,
}: ChartToolbarProps) {
  const [openMenu, setOpenMenu] = useState<'indicators' | 'expression' | null>(null);
  const [templatePick, setTemplatePick] = useState('');
  const indicatorButtonRef = useRef<HTMLButtonElement | null>(null);
  const expressionButtonRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!openMenu) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      const element = target instanceof Element ? target : null;
      if (element?.closest('.indicator-menu') || element?.closest('.expression-menu')) return;
      if (indicatorButtonRef.current?.contains(target) || expressionButtonRef.current?.contains(target)) return;
      setOpenMenu(null);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpenMenu(null);
    };
    window.addEventListener('pointerdown', onPointerDown, true);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('pointerdown', onPointerDown, true);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [openMenu]);

  const overlays = INDICATOR_DEFINITIONS.filter((d) => d.group === 'overlay');
  const panes = INDICATOR_DEFINITIONS.filter((d) => d.group === 'pane');
  const activeCount = countActiveIndicators(indicators);
  const visibleExpressionCount = expressionLayers.filter((layer) => layer.visible).length;
  const intervalLabel = INTERVAL_LABELS[interval];
  const templates = [...builtinIndicatorTemplates(), ...customTemplates];
  const pickedTemplate = templates.find((item) => item.id === templatePick) || null;

  const applyIndicators = (next: IndicatorState) => {
    onSetIndicators(next);
  };

  const renderIndicatorItem = (item: IndicatorDefinition) => {
    const config = indicators[item.key];
    const active = config.enabled;
    return (
      <div className={`indicator-cell ${active ? 'active' : ''}`} key={item.key}>
        <button
          role="checkbox"
          aria-checked={active}
          className={`indicator-item ${active ? 'active' : ''}`}
          onClick={() => {
            setTemplatePick('');
            onToggleIndicator(item.key);
          }}
          title={item.description}
        >
          <span className="indicator-swatch" style={{ background: item.swatch }} />
          <span className="indicator-item-text">
            <span className="indicator-name">{indicatorLabel(item, config)}</span>
            <span className="indicator-desc">{item.description}</span>
          </span>
          <span className="indicator-check">{active && <Check size={12} />}</span>
        </button>
        {active && item.params.length > 0 && (
          <div className="indicator-params">
            {item.params.map((p) => (
              <label className="indicator-param" key={p.key}>
                <span>{p.label}</span>
                <input
                  type="number"
                  min={p.min}
                  max={p.max}
                  step={p.step}
                  value={config.params[p.key]}
                  data-indicator={item.key}
                  data-param={p.key}
                  aria-label={`${item.label} ${p.label}`}
                  onChange={(event) => {
                    const value = event.target.valueAsNumber;
                    if (!Number.isFinite(value)) return;
                    setTemplatePick('');
                    applyIndicators(setIndicatorParam(indicators, item.key, p.key, value));
                  }}
                />
              </label>
            ))}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="chart-toolbar">
      <div className="tf-group" role="group" aria-label="时间周期">
        {TIMEFRAMES.map((tf) => (
          <button
            key={tf.id}
            className={`tf-btn ${interval === tf.id ? 'active' : ''}`}
            title={tf.title}
            onClick={() => {
              setOpenMenu(null);
              onIntervalChange(tf.id);
            }}
          >
            {tf.label}
          </button>
        ))}
      </div>

      <span className="tb-divider" />

      <label
        className={`tb-select-wrap ${interval === 'intraday' ? 'is-intraday' : ''}`}
        title={interval === 'intraday' ? '分时图使用收盘价线与分时均价线' : '切换图表类型'}
      >
        <ChartCandlestick size={14} />
        <select
          value={interval === 'intraday' ? 'line' : chartStyle}
          disabled={interval === 'intraday'}
          onChange={(event) => {
          setOpenMenu(null);
          onChartStyleChange(event.target.value as ChartStyle);
        }} aria-label="图表类型">
          {CHART_STYLES.map((style) => (
              <option key={style.id} value={style.id}>
                {interval === 'intraday' && style.id === 'line' ? '分时图' : style.label}
              </option>
          ))}
        </select>
        <ChevronDown size={12} className="tb-select-chevron" />
      </label>

      <span className="tb-divider" />

      <button
        ref={indicatorButtonRef}
        className={`tb-button ${openMenu === 'indicators' ? 'active' : ''}`}
        onClick={() => setOpenMenu((value) => (value === 'indicators' ? null : 'indicators'))}
        title={interval === 'intraday' ? '分时图使用专用分时均价线；切回分钟/日线周期后可调整技术指标' : '管理技术指标'}
        disabled={interval === 'intraday'}
        aria-expanded={openMenu === 'indicators'}
      >
        <SlidersHorizontal size={14} />
        <span>指标</span>
        <span className="tb-count">{activeCount}</span>
      </button>

      <button
        ref={expressionButtonRef}
        className={`tb-button tb-expr-button ${openMenu === 'expression' ? 'active' : ''}`}
        onClick={() => setOpenMenu((value) => (value === 'expression' ? null : 'expression'))}
        title="Qlib 表达式图层：曲线、触发点、触发区间"
        aria-expanded={openMenu === 'expression'}
      >
        <Braces size={14} />
        <span>表达式</span>
        <span className="tb-expr-count">{visibleExpressionCount}</span>
      </button>

      <label className="tb-select-wrap tb-adjust-wrap" title="复权方式：按除权除息参考价链式计算，不改变仓库原始数据">
        <select
          className="tb-adjust-select"
          value={adjust}
          aria-label="复权方式"
          onChange={(event) => {
            setOpenMenu(null);
            onAdjustChange(event.target.value as AdjustType);
          }}
        >
          <option value="none">不复权</option>
          <option value="qfq">前复权</option>
          <option value="hfq">后复权</option>
        </select>
        <ChevronDown size={12} className="tb-select-chevron" />
      </label>

      <label className="tb-select-wrap tb-scale-wrap" title="价格坐标：线性 / 对数 / 百分比（相对区间首个可见点）">
        <select
          className="tb-scale-select"
          value={scaleMode}
          aria-label="价格坐标"
          onChange={(event) => {
            setOpenMenu(null);
            onScaleModeChange(event.target.value as ChartScaleMode);
          }}
        >
          <option value="linear">线性</option>
          <option value="log">对数</option>
          <option value="percent">百分比</option>
        </select>
        <ChevronDown size={12} className="tb-select-chevron" />
      </label>

      <label className="tb-select-wrap tb-layout-wrap" title="图表布局：单图 / 四宫格（同一标的、四个独立周期）">
        <select
          className="tb-layout-select"
          value={layout}
          aria-label="图表布局"
          onChange={(event) => {
            setOpenMenu(null);
            onLayoutChange(event.target.value as ChartLayout);
          }}
        >
          <option value="single">单图</option>
          <option value="quad">四宫格</option>
        </select>
        <ChevronDown size={12} className="tb-select-chevron" />
      </label>

      <button
        className={`tb-button tb-compare-btn ${compareSymbol ? 'active' : ''}`}
        title="叠加对比标的：按共同区间的涨跌幅（%）绘制，使用独立坐标"
        onClick={onPickCompare}
      >
        <span>{compareSymbol ? `对比 ${compareSymbol.split('.').pop()}` : '对比'}</span>
      </button>
      {compareSymbol && (
        <button className="tb-compare-clear" title="移除对比叠加" aria-label="移除对比叠加" onClick={onClearCompare}>
          ×
        </button>
      )}

      <div className="tb-spacer" />

      <button className="tb-button tb-factor-shortcut" onClick={onOpenFactor} title="打开内置 Qlib Alpha158 因子实验室">
        <FlaskConical size={14} />
        <span>Qlib 因子</span>
        <span className="tb-factor-count">158</span>
      </button>

      {openMenu === 'indicators' && interval !== 'intraday' && (
        <div className="indicator-menu" role="dialog" aria-label="技术指标">
          <div className="indicator-menu-head">
            <div>
              <strong>技术指标</strong>
              <span>随图表实时计算 · 可叠加多个</span>
            </div>
            <button
              className="indicator-reset"
              onClick={() => {
                setTemplatePick('');
                applyIndicators(createDefaultIndicatorState());
              }}
              title="恢复默认指标组合"
            >
              <RotateCcw size={12} /> 恢复默认
            </button>
          </div>

          <div className="indicator-template-row">
            <label className="indicator-template-label">
              <span>模板</span>
              <select
                className="indicator-template-select"
                value={templatePick}
                aria-label="指标模板"
                onChange={(event) => {
                  const id = event.target.value;
                  setTemplatePick(id);
                  const template = templates.find((item) => item.id === id);
                  if (template) applyIndicators(cloneIndicatorState(template.state));
                }}
              >
                <option value="">选择指标模板…</option>
                {templates.map((template) => (
                  <option key={template.id} value={template.id}>
                    {template.name}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="indicator-template-save"
              title="把当前启用的指标与参数保存为自定义模板"
              onClick={() => {
                onSaveTemplate();
                setTemplatePick('');
              }}
            >
              保存当前
            </button>
            {pickedTemplate && !pickedTemplate.builtin && (
              <button
                className="indicator-template-delete"
                title="删除该自定义模板"
                onClick={() => {
                  onDeleteTemplate(pickedTemplate.id);
                  setTemplatePick('');
                }}
              >
                删除
              </button>
            )}
          </div>

          <div className="indicator-section-label">主图叠加</div>
          <div className="indicator-grid">
            {overlays.map(renderIndicatorItem)}
          </div>

          <div className="indicator-section-label">副图指标</div>
          <div className="indicator-grid">
            {panes.map(renderIndicatorItem)}
          </div>
        </div>
      )}
      {openMenu === 'expression' && (
        <ExpressionMenu
          symbol={symbol}
          interval={interval}
          intervalLabel={intervalLabel}
          layers={expressionLayers}
          evaluations={expressionEvaluations}
          onChangeLayers={onChangeExpressionLayers}
        />
      )}
    </div>
  );
}
