import { useEffect, useRef, useState } from 'react';

// 랙 구성도 창(옮기기·직접 배치) 공통 도구 (2026-12-16 RackMoveModal 에서 뺌)
export const PX_MIN = 7, PX_MAX = 17;

export function findBuilding(siteData, id) {
  for (const c of siteData) {
    const b = (c.buildings || []).find(x => x.id === id);
    if (b) return { b, c };
  }
  return null;
}
export const busyAt = (rack, start, size, exceptId) => {
  const total = rack.total_u_space || 42;
  if (start < 1 || start + size - 1 > total) return `랙 높이(${total}U)를 벗어납니다.`;
  const hit = (rack.servers || []).find(s => s.id !== exceptId && s.start_u != null && start <= s.start_u + (s.size_u || 1) - 1 && start + size - 1 >= s.start_u);
  return hit ? `[${hit.hostname}] 장비와 겹칩니다.` : null;
};
// 구성도가 창 높이에 맞도록 1U 높이를 정한다
export function useFit(maxTotal) {
  const ref = useRef(null);
  const [px, setPx] = useState(12);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const fit = () => setPx(Math.max(PX_MIN, Math.min(PX_MAX, Math.floor(((el.clientHeight - 8) / maxTotal) * 2) / 2)));
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [maxTotal]);
  return [ref, px];
}

