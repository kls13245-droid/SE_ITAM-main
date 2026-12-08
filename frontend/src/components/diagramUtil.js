// 구성도 편집 탭들이 같이 쓰는 함수 (2026-12-08)
export const clone = (o) => JSON.parse(JSON.stringify(o || {}));
export const fmt = (v) => new Date(v).toLocaleString('ko-KR', { dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Seoul' });
