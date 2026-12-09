// 수명 주기·S/W 관리대장 화면에서 같이 쓰는 모양·상수 (2026-12-09)
export { btn, btnGhost, btnPrimary, input, fmtDateTime } from './masterUi';

export const btnDanger = 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium border transition-colors disabled:opacity-50 bg-white border-red-200 text-red-600 hover:bg-red-50';
export const btnSmall = 'inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-medium border bg-white border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-50';
export const th = 'px-3 py-2 text-left text-xs font-semibold text-slate-500 whitespace-nowrap';
export const td = 'px-3 py-2 text-sm text-slate-700 whitespace-nowrap';

// 상태 → 색 (라이선스·워런티 공통)
export const STATUS_STYLE = {
  active: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  supported: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  soon: 'bg-amber-50 text-amber-700 border-amber-200',
  support_soon: 'bg-amber-50 text-amber-700 border-amber-200',
  expired: 'bg-red-50 text-red-700 border-red-200',
  support_ended: 'bg-orange-50 text-orange-700 border-orange-200',
  no_period: 'bg-slate-50 text-slate-500 border-slate-200',
  no_support: 'bg-slate-50 text-slate-500 border-slate-200',
  retired: 'bg-slate-100 text-slate-400 border-slate-200',
};
export const WARRANTY_LABEL = { active: '워런티 중', soon: '종료 임박', expired: '종료' };
export const ANNOUNCE_STYLE = {
  announced: 'bg-blue-50 text-blue-700 border-blue-200',
  none: 'bg-slate-50 text-slate-500 border-slate-200',
  unknown: 'bg-amber-50 text-amber-700 border-amber-200',
};

export const fmtDate = (v) => v || '-';
