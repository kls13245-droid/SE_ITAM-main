import { MEM_GENS, MEM_RANKS, MEM_TYPES, parseRank, rankKey, rankText } from './memSpec';

// 메모리 규격 입력 칸 (견적 줄 고치기 · 사내 입고 확정에서 같이 씀). 속도·랭크가 비면 노란 칸
export default function MemoryFields({ value, onChange }) {
  const set = (o) => onChange({ ...value, ...o });
  const cls = (empty) => `border rounded px-1.5 py-1 text-sm bg-white ${empty ? 'border-amber-400 !bg-amber-50' : 'border-slate-300'}`;
  const num = (v) => (v === '' ? null : Number(v));
  const ranks = MEM_RANKS.some(([r, w]) => rankKey({ rank: r, width: w }) === rankKey(value)) || !value.rank ? MEM_RANKS : [...MEM_RANKS, [value.rank, value.width]];
  return <>
    <select aria-label="세대" className={cls(false)} value={value.gen || ''} onChange={(e) => set({ gen: e.target.value || null })}>
      <option value="">세대</option>{MEM_GENS.map((g) => <option key={g}>{g}</option>)}
    </select>
    <span className="whitespace-nowrap"><input aria-label="용량 GB" type="number" min="1" className={`${cls(!value.gb)} w-16 text-right`} value={value.gb ?? ''} onChange={(e) => set({ gb: num(e.target.value) })} /> <span className="text-xs text-slate-500">GB</span></span>
    <span className="whitespace-nowrap"><input aria-label="속도 MT/s" type="number" min="800" step="100" list="mem-speeds" className={`${cls(!value.mts)} w-24 text-right`} value={value.mts ?? ''} placeholder="속도" onChange={(e) => set({ mts: num(e.target.value) })} /> <span className="text-xs text-slate-500">MT/s</span></span>
    <datalist id="mem-speeds">{[2400, 2666, 2933, 3200, 4800, 5600, 6400].map((s) => <option key={s} value={s} />)}</datalist>
    <select aria-label="랭크" className={cls(!value.rank)} value={rankKey(value)} onChange={(e) => set(parseRank(e.target.value))}>
      <option value="">랭크</option>{ranks.map(([r, w]) => <option key={`${r}/${w || ''}`} value={`${r}/${w || ''}`}>{rankText(r, w)}</option>)}
    </select>
    <select aria-label="종류" className={cls(false)} value={value.type || ''} onChange={(e) => set({ type: e.target.value || null })}>
      <option value="">종류</option>{MEM_TYPES.map((t) => <option key={t}>{t}</option>)}
    </select>
  </>;
}
