import { useEffect, useRef, useState } from 'react';
import { CornerDownLeft, Search, Star, X } from 'lucide-react';
import type { SearchResult, SymbolItem } from '../types';
import { fmtCompact, fmtPct, fmtPrice, marketClass, marketLabel, signClass } from '../lib/format';

interface SearchModalProps {
  open: boolean;
  mode?: 'symbol' | 'compare';
  onClose: () => void;
  favoriteSet: Set<string>;
  onSelect: (item: SymbolItem) => void;
  onToggleFavorite: (symbol: string) => void;
}

function messageFromError(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function SearchModal({ open, mode = 'symbol', onClose, favoriteSet, onSelect, onToggleFavorite }: SearchModalProps) {
  const [query, setQuery] = useState('');
  const [items, setItems] = useState<SymbolItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const seqRef = useRef(0);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setActiveIndex(0);
    setError(null);
    window.setTimeout(() => inputRef.current?.focus(), 30);
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const seq = ++seqRef.current;
    setLoading(true);
    setError(null);
    const timer = window.setTimeout(() => {
      window.tdxview
        .request<SearchResult>('search', { query: query.trim(), limit: 24 })
        .then((result) => {
          if (seq !== seqRef.current) return;
          setItems(result.items || []);
          setActiveIndex(0);
          setLoading(false);
        })
        .catch((err) => {
          if (seq !== seqRef.current) return;
          setError(messageFromError(err));
          setItems([]);
          setLoading(false);
        });
    }, query ? 130 : 20);
    return () => {
      window.clearTimeout(timer);
    };
  }, [query, open]);

  useEffect(() => {
    if (!open) return undefined;
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      } else if (event.key === 'ArrowDown') {
        event.preventDefault();
        setActiveIndex((index) => (items.length ? (index + 1) % items.length : 0));
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        setActiveIndex((index) => (items.length ? (index - 1 + items.length) % items.length : 0));
      } else if (event.key === 'Enter') {
        if (items[activeIndex]) {
          event.preventDefault();
          onSelect(items[activeIndex]);
          onClose();
        }
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [open, items, activeIndex, onClose, onSelect]);

  if (!open) return null;

  return (
    <div
      className="modal-backdrop search-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className={`search-modal ${mode === 'compare' ? 'search-modal-compare' : ''}`} role="dialog" aria-modal="true" aria-label={mode === 'compare' ? '搜索对比标的' : '搜索标的'}>
        <div className="search-input-wrap">
          <Search size={18} />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={
              mode === 'compare'
                ? '搜索并叠加对比标的（按区间涨跌幅 % 绘制）'
                : '搜索 A 股代码或名称，例如 600519、宁德时代、茅台'
            }
            spellCheck={false}
            autoComplete="off"
            aria-label="搜索代码或名称"
          />
          {query && (
            <button className="search-clear" title="清空搜索" aria-label="清空搜索" onClick={() => setQuery('')}>
              <X size={15} />
            </button>
          )}
          <kbd className="search-esc">Esc</kbd>
        </div>

        <div className="search-meta-row">
          <span>{query.trim() ? `搜索结果${items.length ? ` · ${items.length} 个` : ''}` : '热门标的 · 按成交额排序'}</span>
          <span className="search-meta-right">
            {mode === 'compare' ? '对比叠加 · 区间涨跌幅 %' : '本地仓库 · 只读快照'}
          </span>
        </div>

        <div className="search-results" role="listbox" aria-label="搜索结果">
          {loading && items.length === 0 && (
            <div className="search-loading">
              <span className="loader-ring small" />
              正在本地索引中查找…
            </div>
          )}
          {error && <div className="search-empty">搜索失败：{error}</div>}
          {!loading && !error && items.length === 0 && (
            <div className="search-empty">
              <strong>没有找到匹配的标的</strong>
              <span>试试完整代码（如 600519）或简称（如 宁德时代）</span>
            </div>
          )}
          {items.map((item, index) => {
            const active = index === activeIndex;
            const isFav = favoriteSet.has(item.symbol);
            const direction = signClass(item.changePct);
            return (
              <div
                key={item.symbol}
                role="option"
                aria-selected={active}
                className={`search-row ${active ? 'active' : ''}`}
                onMouseEnter={() => setActiveIndex(index)}
                onClick={() => {
                  onSelect(item);
                  onClose();
                }}
              >
                <span className={`search-avatar ${marketClass(item.market)}`}>{marketLabel(item.market)}</span>
                <span className="search-ident">
                  <span className="search-name">{item.name}</span>
                  <span className="search-code">
                    {item.code} · {item.market} · 成交额 {fmtCompact(item.amount)}
                  </span>
                </span>
                <span className="search-price-wrap">
                  <span className={`search-price num ${direction}`}>{fmtPrice(item.price)}</span>
                  <span className={`search-pct num ${direction}`}>{fmtPct(item.changePct)}</span>
                </span>
                <button
                  className={`search-star ${isFav ? 'active' : ''}`}
                  title={isFav ? '移出自选' : '加入自选'}
                  aria-label={isFav ? '移出自选' : '加入自选'}
                  onClick={(event) => {
                    event.stopPropagation();
                    onToggleFavorite(item.symbol);
                  }}
                >
                  <Star size={15} fill={isFav ? 'currentColor' : 'none'} />
                </button>
              </div>
            );
          })}
        </div>

        <div className="search-footer">
          <span><kbd>↑</kbd><kbd>↓</kbd> 选择</span>
          <span><kbd><CornerDownLeft size={11} /></kbd> 打开</span>
          <span><kbd>Esc</kbd> 关闭</span>
          <span className="search-footer-right">行情数据来自本机 Parquet 仓库</span>
        </div>
      </div>
    </div>
  );
}
