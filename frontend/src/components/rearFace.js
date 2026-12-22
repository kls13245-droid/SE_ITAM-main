// 서버 후면 사진 불러오기·올리기·슬롯 맞추기 (2026-12-21 박동인) — 화면은 RearPhoto.jsx
import { useEffect, useState } from 'react';
import { apiFetch, apiJson } from '../api/client';

// (2026-12-22) 장비 모델명을 같이 보내면 모델별 후면 그림·슬롯 위치가 오고, 없으면 공용 사진
const metaCache = new Map(); // 모델명 → Promise<face>
const imgCache = new Map();  // 그림 주소 → objectURL
export function loadRearFace(force, model = '') {
  if (force) { metaCache.clear(); imgCache.clear(); }
  if (!metaCache.has(model)) {
    metaCache.set(model, apiJson(`/api/rear-face/?model=${encodeURIComponent(model)}`).then(async (m) => {
      if (!m.photo) return { ...m, url: null };
      const src = m.file ? `/api/rear-face/img/?file=${encodeURIComponent(m.file)}&v=${m.version}` : `/api/rear-face/img/?v=${m.version}`;
      if (!imgCache.has(src)) {
        const r = await apiFetch(src);
        imgCache.set(src, r.ok ? URL.createObjectURL(await r.blob()) : null);
      }
      return { ...m, url: imgCache.get(src) };
    }).catch(() => ({ photo: false, url: null })));
  }
  return metaCache.get(model);
}

// 사진 위치에 맞춰 risers 정리: 위치마다 Riser를 채우고(없으면 새 아이디), 슬롯 수는 사진 슬롯 수 이상
export function fitRisers(risers, layout) {
  const used = new Set(risers.map((r) => r.id));
  let n = Math.max(0, ...risers.map((r) => Number(String(r.id).slice(1)) || 0));
  return layout.risers.map((t, i) => {
    const r = risers[i];
    if (r) {
      const cards = [...r.cards];
      while (cards.length < t.slots.length) cards.push(null);
      return { ...r, kind: cards.length >= 4 ? 'riser4' : cards.length >= 3 ? 'riser3' : t.kind, cards };
    }
    let id = t.id;
    while (used.has(id)) { n += 1; id = `r${n}`; }
    used.add(id);
    return { id, kind: t.kind, cards: Array(t.slots.length).fill(null) };
  }).concat(risers.slice(layout.risers.length));
}

export function useRearFace(model = '') {
  const [face, setFace] = useState(null);
  useEffect(() => { let live = true; loadRearFace(false, model).then((f) => { if (live) setFace(f); }); return () => { live = false; }; }, [model]);
  const upload = (file) => {
    const fd = new FormData();
    fd.append('photo', file);
    return apiFetch('/api/rear-face/', { method: 'POST', body: fd }).then(async (r) => {
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || `서버 오류 (${r.status})`);
      const f = await loadRearFace(true, model);
      setFace(f);
      return f;
    });
  };
  return [face, upload];
}
