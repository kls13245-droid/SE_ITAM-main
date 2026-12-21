// 모델 고르기 (2026-12-18 강민수): 등록된 모델 목록을 스크롤·검색으로 고른다. 목록에 없으면 그대로 입력해도 된다.
// 목록 = GET /api/models/?type= (많이 쓴 순, 대소문자·띄어쓰기만 다른 표기는 한 줄). 랙 그림이 있는 모델은 '그림' 표시.
import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, Image as ImageIcon, Search } from 'lucide-react';
import { loadModels } from './modelChoices';

const norm = (s) => (s || '').toUpperCase().replace(/[\s_-]+/g, ' ').trim();

export default function ModelPicker({ value, onChange, type = '', placeholder = '모델 검색 또는 입력', className = '', id }) {
  const [open, setOpen] = useState(false);
  const [models, setModels] = useState([]);
  const [active, setActive] = useState(0);
  const boxRef = useRef(null);
  const listRef = useRef(null);

  useEffect(() => {
    let alive = true;
    loadModels(type).then((m) => { if (alive) setModels(m); });
    return () => { alive = false; };
  }, [type]);

  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);

  const q = norm(value);
  const shown = useMemo(() => {
    if (!q) return models;
    const words = q.split(' ');
    return models.filter((m) => { const n = norm(m.name); return words.every((w) => n.includes(w)); });
  }, [models, q]);
  const exact = models.some((m) => norm(m.name) === q);

  const pick = (name) => { onChange(name); setOpen(false); };
  const move = (d) => {
    const n = Math.max(0, Math.min(shown.length - 1, active + d));
    setActive(n);
    listRef.current?.children[n]?.scrollIntoView({ block: 'nearest' });
  };
  const onKey = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); if (!open) setOpen(true); else move(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1); }
    else if (e.key === 'Enter' && open && shown[active]) { e.preventDefault(); pick(shown[active].name); }
    else if (e.key === 'Escape' && open) { e.stopPropagation(); setOpen(false); }
  };

  return (
    <div ref={boxRef} className="relative">
      <div className="relative">
        <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" />
        <input id={id} value={value || ''} placeholder={placeholder} autoComplete="off"
          role="combobox" aria-expanded={open} aria-autocomplete="list"
          onChange={(e) => { onChange(e.target.value); setOpen(true); setActive(0); }}
          onFocus={() => setOpen(true)} onKeyDown={onKey}
          className={`${className} pl-8 pr-8`} />
        <button type="button" tabIndex={-1} aria-label="모델 목록 열기" onClick={() => setOpen((o) => !o)}
          className="absolute right-1.5 top-1/2 -translate-y-1/2 p-1 text-slate-400 hover:text-slate-700">
          <ChevronDown size={16} />
        </button>
      </div>
      {open && (
        <div className="absolute z-[90] mt-1 w-full min-w-[260px] bg-white border border-slate-200 rounded-lg shadow-xl">
          <div className="px-2.5 py-1.5 text-[11px] text-slate-500 border-b border-slate-100 flex justify-between">
            <span>등록된 모델 {shown.length}{q ? ` / ${models.length}` : ''}개 · 많이 쓴 순</span>
            <span>↑↓ Enter</span>
          </div>
          <ul ref={listRef} role="listbox" className="max-h-64 overflow-y-auto py-1">
            {shown.map((m, i) => (
              <li key={m.name} role="option" aria-selected={i === active}
                onMouseDown={(e) => { e.preventDefault(); pick(m.name); }} onMouseEnter={() => setActive(i)}
                className={`px-2.5 py-1.5 text-sm flex items-center gap-2 cursor-pointer ${i === active ? 'bg-blue-50 text-blue-800' : 'text-slate-700'}`}>
                <span className="flex-1 truncate">{m.name}</span>
                {m.face && <span title={`랙 그림: ${m.face}`} className="text-[10px] text-emerald-700 bg-emerald-50 rounded px-1 flex items-center gap-0.5"><ImageIcon size={10} />그림</span>}
                <span className="text-[11px] text-slate-400 tabular-nums w-10 text-right">{m.count}대</span>
              </li>
            ))}
            {shown.length === 0 && <li className="px-2.5 py-2 text-sm text-slate-400">맞는 모델이 없습니다.</li>}
          </ul>
          {q && !exact && (
            <button type="button" onMouseDown={(e) => { e.preventDefault(); setOpen(false); }}
              className="w-full text-left px-2.5 py-2 text-xs border-t border-slate-100 text-slate-600 hover:bg-slate-50">
              목록에 없는 새 모델로 입력: <b className="text-slate-800">{value}</b>
            </button>
          )}
        </div>
      )}
    </div>
  );
}
