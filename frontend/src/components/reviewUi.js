import { apiJson } from '../api/client';

// ADB 심의·기준정보 화면이 같이 쓰는 버튼 모양, 파일 올리기 도우미

export const CIS_OK = /^Q4\w{2}-\w+$/;

export const btn = 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium border transition-colors disabled:opacity-50';
export const btnGhost = `${btn} bg-white border-slate-200 text-slate-600 hover:bg-slate-50`;
export const btnPrimary = `${btn} bg-blue-600 border-blue-600 text-white hover:bg-blue-700`;
export const input = 'w-full border border-slate-200 rounded-lg px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-blue-500';

export const upload = (url, file, extra = {}) => {
  const fd = new FormData();
  if (file) fd.append('file', file);
  Object.entries(extra).forEach(([k, v]) => fd.append(k, v ?? ''));
  return apiJson(url, { method: 'POST', body: fd });
};

// 과제(PJT) 그룹 색: 과제 순서대로 (심의건 수정·구매 사양 화면이 같이 씀)
export const PROJECT_COLORS = [
  'bg-violet-50 text-violet-700 border-violet-200',
  'bg-teal-50 text-teal-700 border-teal-200',
  'bg-orange-50 text-orange-700 border-orange-200',
  'bg-sky-50 text-sky-700 border-sky-200',
  'bg-pink-50 text-pink-700 border-pink-200',
];
export const projectColor = (i) => PROJECT_COLORS[(i < 0 ? 0 : i) % PROJECT_COLORS.length];

// 심의 현황판에서 고른 칸의 이름 (예: '2026년 · 진행'). pick = { year: null(전체) | '2026' | ''(연도 없음), stage: null | 'WAIT' ... }
export const pickLabel = (board, pick) => [pick.year === null ? '전체 연도' : pick.year ? `${pick.year}년` : '연도 없음',
  pick.stage ? board.stages.find(s => s.key === pick.stage)?.label : '모든 구분'].join(' · ');
