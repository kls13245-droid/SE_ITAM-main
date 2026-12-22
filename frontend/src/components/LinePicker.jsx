import { useEffect, useRef, useState } from 'react';
import { ChevronDown, X } from 'lucide-react';
import { apiJson } from '../api/client';
import { input } from './reviewUi';

// 라인 칸 (2026-12-22, 견적서·ADB 심의 공통): PJT 코드 둘째 구간 = 사업장 3자리 + 라인 3자리 (H26-SECC3W-… → SECC3W)
//  - PJT 코드가 있으면 그 코드의 라인을 보여 주기만 하고(저장할 때 서버가 넣음), 없으면 PJT 코드에 있는 라인 중에서 고른다
//  - 손으로 넣으면 같은 라인이 여러 이름으로 갈려서 목록에 없는 글자는 들어가지 않는다. 이름은 기준정보(core.CodeName)
const key = (s) => String(s || '').replace(/[\s\-_./]+/g, '').toUpperCase().replace(/라인$/, 'L');

const pjtLine = (pjts) => (pjts || []).map(c => c.split('-')[1] || '').find(x => x.length === 6)?.toUpperCase() || '';

// value: 라인 코드 6자리, text: 지금 라인명 (코드 없이 글로만 적힌 예전 건)
export default function LinePicker({ value, text = '', pjts, onChange, placeholder = '라인 고르기' }) {
  const [lines, setLines] = useState(null);
  const [q, setQ] = useState(null);   // null = 닫힘
  const [active, setActive] = useState(0);
  const box = useRef(null);
  const open = q !== null;
  useEffect(() => {
    let alive = true;
    apiJson('/api/reviews/lines/').then(d => { if (alive) setLines(d.lines); }).catch(() => { if (alive) setLines([]); });
    return () => { alive = false; };
  }, []);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (!box.current?.contains(e.target)) setQ(null); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);
  const fixed = pjtLine(pjts);
  const label = (code) => { const n = (lines || []).find(l => l.code === code)?.name; return [`${code.slice(0, 3)} ${code.slice(3)}`, n !== code.slice(3) && n].filter(Boolean).join(' · '); };
  const now = value ? label(value) : text;
  if (fixed) return <input className={`${input} bg-slate-50 font-normal`} value={label(fixed)} readOnly aria-label="라인" title="PJT 코드에서 가져온 라인입니다. 이름은 화면·심의 문구에, 3자리 코드는 파일 이름에 씁니다" />;
  const shown = (lines || []).filter(l => key(`${l.code}|${l.name}`).includes(key(q)));
  const pick = (v) => { onChange(v); setQ(null); };
  const onKey = (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (!open) setQ(''); else setActive(a => Math.max(0, Math.min(shown.length - 1, a + (e.key === 'ArrowDown' ? 1 : -1)))); }
    else if (e.key === 'Enter' && open) { e.preventDefault(); if (shown[active]) pick(shown[active].code); }
    else if (e.key === 'Escape' && open) { e.stopPropagation(); setQ(null); }
    else if (e.key === 'Tab') setQ(null);
  };
  return (
    <div ref={box} className="relative font-normal">
      <input className={`${input} pr-14`} value={open ? q : now} placeholder={(open && now) || placeholder} autoComplete="off" aria-label="라인"
        role="combobox" aria-expanded={open} aria-autocomplete="list" onFocus={() => { setQ(''); setActive(0); }} onClick={() => { if (!open) setQ(''); }}
        onChange={e => { setQ(e.target.value); setActive(0); }} onKeyDown={onKey} />
      <span className="absolute right-2 top-1/2 -translate-y-1/2 flex items-center text-slate-400">
        {now && !open && <button type="button" onClick={() => onChange('')} aria-label="라인 비우기" className="p-1 hover:text-slate-700"><X size={13} /></button>}
        <ChevronDown size={15} className="pointer-events-none" />
      </span>
      {open && (
        <ul role="listbox" className="absolute z-[90] mt-1 w-full min-w-[240px] max-h-64 overflow-y-auto py-1 bg-white border border-slate-200 rounded-lg shadow-xl text-sm">
          {shown.map((l, n) => (
            <li key={l.code} role="option" aria-selected={n === active} onMouseDown={e => { e.preventDefault(); pick(l.code); }} onMouseEnter={() => setActive(n)}
              className={`px-3 py-1.5 cursor-pointer flex gap-2 ${n === active ? 'bg-blue-50 text-blue-800' : 'text-slate-800'}`}><b className="font-mono whitespace-nowrap">{l.code.slice(0, 3)} {l.code.slice(3)}</b><span className="text-xs text-slate-500 truncate self-center">{l.name !== l.code.slice(3) && l.name}</span></li>
          ))}
          {!shown.length && <li className="px-3 py-2 text-slate-500">{lines === null ? '불러오는 중…' : lines.length ? 'PJT 코드에 없는 라인입니다.' : '기준정보 › PJT 코드에서 monday 자료를 먼저 가져와 주세요.'}</li>}
        </ul>
      )}
    </div>
  );
}
