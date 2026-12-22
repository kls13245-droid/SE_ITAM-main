// 메모리 규격 표시·입력 공용 (2026-12-22, 서버 catalog/mem_spec.py 와 같은 표기)
export const MEM_GENS = ['DDR5', 'DDR4', 'DDR3'];
export const MEM_TYPES = ['RDIMM', 'UDIMM', 'LRDIMM', 'MRDIMM'];
export const MEM_RANKS = [[1, null], [1, 4], [1, 8], [2, null], [2, 4], [2, 8], [4, null], [4, 4], [8, null], [8, 4]];
export const rankKey = (r) => (r?.rank ? `${r.rank}/${r.width || ''}` : '');
export const rankText = (rank, width) => (rank ? (width ? `${rank}Rx${width}` : `${rank}R`) : '');
export const parseRank = (v) => { const [a, b] = String(v || '').split('/'); return { rank: a ? Number(a) : null, width: b ? Number(b) : null }; };
export const memLabel = (m) => [m.gen, m.gb && `${m.gb}GB`, m.mts, rankText(m.rank, m.width), m.type].filter(Boolean).join(' ');
