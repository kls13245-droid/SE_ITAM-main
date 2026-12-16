// 구성도 편집 탭들이 같이 쓰는 함수 (2026-12-08)
export const clone = (o) => JSON.parse(JSON.stringify(o || {}));
export const fmt = (v) => new Date(v).toLocaleString('ko-KR', { dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Seoul' });
// 직접 입력 칸 표시 (모든 탭 같은 모양, 2026-12-16)
export const EDIT_CELL = 'outline outline-2 outline-dashed outline-amber-400 -outline-offset-2';
