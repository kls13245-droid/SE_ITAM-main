import { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { apiJson } from '../api/client';
import { input } from './reviewUi';

// PJT 코드 여러 개 고르기 (monday PJT 표, 끝 01. all이면 51 유지보수 등 모든 코드 — 유지보수 파츠 견적 2026-12-22)
// H/W SPEC 산정 › 견적서(2026-12-11)와 ADB 심의(2026-12-15)가 같이 씀
export default function PjtMulti({ value, onChange, onFirst, all = false }) {
  const [q, setQ] = useState('');
  const [list, setList] = useState([]);
  const [open, setOpen] = useState(false);
  const seq = useRef(0);
  useEffect(() => {
    const w = q.trim();
    if (w.length < 2) return undefined;
    const n = ++seq.current;
    const t = setTimeout(() => apiJson(`/api/core/pjt-codes/search/?${all ? 'all=1&' : ''}q=${encodeURIComponent(w)}`)
      .then(r => { if (n === seq.current) { setList(r.codes || []); setOpen(true); } }).catch(() => {}), 200);
    return () => clearTimeout(t);
  }, [q, all]);
  const pick = (p) => {
    if (!value.some(v => v.toUpperCase() === p.code.toUpperCase())) {
      if (!value.length) onFirst?.(p);
      onChange([...value, p.code]);
    }
    setQ(''); setOpen(false);
  };
  return (
    <div>
      <div className="flex flex-wrap gap-1.5 mb-1.5">
        {value.map(code => (
          <span key={code} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-violet-50 border border-violet-200 text-violet-700 font-mono text-xs">
            {code}<button type="button" onClick={() => onChange(value.filter(v => v !== code))} aria-label={`${code} 빼기`}><X size={12} /></button>
          </span>
        ))}
      </div>
      <div className="relative">
        <input className={`${input} font-mono`} value={q} onChange={e => setQ(e.target.value)} placeholder="PJT 코드 검색 (예: SECT1, DMS25, H26)"
          onFocus={() => list.length && setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)} />
        {open && q.trim().length >= 2 && (
          <ul className="absolute z-10 mt-1 w-full max-h-60 overflow-auto bg-white border border-slate-200 rounded-lg shadow-lg text-sm">
            {list.length === 0 && <li className="px-3 py-2 text-slate-500">맞는 PJT 코드가 없습니다. 기준정보 › PJT 코드에서 monday 자료를 먼저 가져와 주세요.</li>}
            {list.map(p => (
              <li key={p.code} onMouseDown={e => { e.preventDefault(); pick(p); }} className="px-3 py-1.5 cursor-pointer hover:bg-violet-50 flex gap-2">
                <span className="font-mono font-semibold">{p.code}</span>
                <span className="text-xs text-slate-500 truncate">{[p.site && `사이트 ${p.site}`, p.monday_status].filter(Boolean).join(' · ')}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
