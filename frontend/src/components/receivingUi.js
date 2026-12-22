// 발주·납품 비교 화면 공용 상수 (입고 1-2)

export const btn = 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium border transition-colors disabled:opacity-50 disabled:cursor-not-allowed';
export const btnPrimary = `${btn} bg-emerald-600 text-white border-emerald-600 hover:bg-emerald-700`;
export const btnGhost = `${btn} bg-white text-slate-700 border-slate-300 hover:bg-slate-50`;
export const input = 'border border-slate-300 rounded-lg px-2.5 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500/40';

// 비교 결과: 표시 이름, 색
export const RESULTS = {
  same: { label: '일치', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  changed: { label: '변경', cls: 'bg-red-50 text-red-700 border-red-200' },
  upgrade: { label: '상위 규격', cls: 'bg-orange-50 text-orange-800 border-orange-200' },   // 화면 표시만 (판정은 changed, 사유 필요)
  product: { label: '다른 제품', cls: 'bg-red-50 text-red-700 border-red-200' },
  qty: { label: '수량 차이', cls: 'bg-red-50 text-red-700 border-red-200' },
  missing: { label: '누락', cls: 'bg-red-50 text-red-700 border-red-200' },
  added: { label: '심의에 없음 · 참고', cls: 'bg-slate-50 text-slate-500 border-slate-200' },   // 2026-12-18: 사유 안 받음
  unsure: { label: '확인 필요', cls: 'bg-amber-50 text-amber-700 border-amber-200' },
};
export const RESULT_ORDER = ['changed', 'product', 'qty', 'missing', 'added', 'unsure', 'same'];

export const BLOCKS = [['server', '서버'], ['storage', '스토리지'], ['nw', '네트워크'], ['etc', '기타']];
export const BLOCK_LABEL = Object.fromEntries(BLOCKS);

// 서버 사양 항목 (미리보기에서 고칠 수 있는 칸)
export const SPEC_FIELDS = ['CPU', '메모리', '디스크', 'NIC', 'HBA', 'GPU', '전원'];

export const SAME_CONFIRMED = '같음 확인';

export const fmtDate = (iso) => (iso ? iso.slice(0, 16).replace('T', ' ') : '');
