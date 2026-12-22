export type DrawingTool = 'cursor' | 'trend' | 'hline' | 'vline' | 'rect' | 'text' | 'fib' | 'measure';
export type DrawingKind = Exclude<DrawingTool, 'cursor'>;

export interface DrawPoint {
  logical: number;
  price: number;
}

export interface ChartDrawing {
  id: string;
  type: DrawingKind;
  points: DrawPoint[];
  color: string;
  /** Only used by the 'text' tool. */
  text?: string;
}

export const DRAWINGS_STORAGE_KEY = 'tdxview.drawings.v1';
export const DRAWING_TYPES: DrawingKind[] = ['trend', 'hline', 'vline', 'rect', 'text', 'fib', 'measure'];
export const DRAWING_COLORS = ['#4c8dff', '#f5c84c', '#ef5350', '#26a69a', '#b98cff', '#ff9f43', '#e0e7f4'];
export const FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1] as const;

function defaultColor(type: DrawingKind): string {
  if (type === 'rect') return '#4c8dff';
  if (type === 'hline') return '#f5c84c';
  if (type === 'vline') return '#b98cff';
  if (type === 'text') return '#e0e7f4';
  return '#4c8dff';
}

export function makeDrawing(type: DrawingKind, points: DrawPoint[], text?: string): ChartDrawing {
  const id =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `d-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
  const drawing: ChartDrawing = {
    id,
    type,
    points,
    color: defaultColor(type),
  };
  if (type === 'text') drawing.text = text ?? '文本';
  return drawing;
}

function isPoint(value: unknown): value is DrawPoint {
  if (!value || typeof value !== 'object') return false;
  const point = value as Record<string, unknown>;
  return (
    typeof point.logical === 'number' &&
    Number.isFinite(point.logical) &&
    typeof point.price === 'number' &&
    Number.isFinite(point.price)
  );
}

/**
 * Tolerant parser for the localStorage drawing store.  The store is keyed by
 * `${symbol}:${interval}` and holds at most 140 drawings per key.
 */
export function sanitizeDrawingStore(raw: unknown): Record<string, ChartDrawing[]> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const store: Record<string, ChartDrawing[]> = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (!Array.isArray(value) || !key.includes(':')) continue;
    const items: ChartDrawing[] = [];
    for (const entry of value) {
      if (!entry || typeof entry !== 'object') continue;
      const item = entry as Record<string, unknown>;
      if (typeof item.id !== 'string' || !item.id) continue;
      if (!DRAWING_TYPES.includes(item.type as DrawingKind)) continue;
      const type = item.type as DrawingKind;
      const rawPoints = Array.isArray(item.points) ? item.points : [];
      const points = rawPoints.filter(isPoint).map((p) => ({ logical: p.logical, price: p.price }));
      const needed = type === 'hline' || type === 'vline' || type === 'text' ? 1 : 2;
      if (points.length < needed) continue;
      const color = typeof item.color === 'string' && /^#[0-9a-fA-F]{6}$/.test(item.color)
        ? item.color
        : defaultColor(type);
      const drawing: ChartDrawing = { id: item.id, type, points: points.slice(0, 2), color };
      if (type === 'text') {
        drawing.text = typeof item.text === 'string' ? item.text.slice(0, 80) : '文本';
      }
      items.push(drawing);
    }
    if (items.length > 0) store[key] = items.slice(-140);
  }
  return store;
}
