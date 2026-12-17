import { apiFetch, jsonBody } from '../api/client';

/**
 * 미리 보기 PDF 받기: 서버는 작업 번호만 바로 주고 요청 밖에서 PDF를 만든다 → 2초마다 물어 끝나면 PDF 응답
 * (요청 120초 제한·502, 2026-12-16). payload = {drafts, only?(쪽 제목 정규식)}. 취소되면 null
 */
export async function fetchPdf(caseId, payload, sig, onElapsed) {
  const fail = async (res) => {
    let msg = `서버 오류 (${res.status})`;
    try { msg = (await res.json()).error || msg; } catch { /* 본문 없음 */ }
    throw new Error(msg);
  };
  const start = await apiFetch(`/api/reviews/${caseId}/preview/pdf/`, { ...jsonBody('POST', payload), signal: sig });
  if (!start.ok) await fail(start);
  const { job } = await start.json();
  // 창을 닫거나 다시 누르면 서버 작업도 멈춤 (아직 변환 전이면 변환하지 않음)
  sig.addEventListener('abort', () => { apiFetch(`/api/reviews/${caseId}/preview/pdf/${job}/`, { method: 'DELETE' }).catch(() => {}); }, { once: true });
  for (;;) {
    await new Promise(r => setTimeout(r, 1500));
    if (sig.aborted) return null;
    const res = await apiFetch(`/api/reviews/${caseId}/preview/pdf/${job}/`, { signal: sig });
    if (!res.ok) await fail(res);
    const st = await res.json();
    onElapsed?.(Math.round(st.elapsed || 0));
    if (st.state === 'done') {   // (2026-12-17) 쪽 목록은 JSON으로, PDF는 따로 (머리글이 커서 nginx 502 나던 것)
      const pdf = await apiFetch(`/api/reviews/${caseId}/preview/pdf/${job}/?pdf=1`, { signal: sig });
      if (!pdf.ok) await fail(pdf);
      pdf.previewMeta = st.meta || {};
      return pdf;
    }
  }
}

export function readMeta(res) {
  if (res?.previewMeta) return res.previewMeta;
  try { return JSON.parse(decodeURIComponent(res.headers.get('X-Preview-Meta') || '') || '{}'); } catch { return {}; }
}

