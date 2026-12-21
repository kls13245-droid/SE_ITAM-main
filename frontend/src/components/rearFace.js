// 서버 후면 사진 불러오기·올리기·슬롯 맞추기 (2026-12-21 박동인) — 화면은 RearPhoto.jsx
import { useEffect, useState } from 'react';
import { apiFetch, apiJson } from '../api/client';

let metaPromise = null;
let imgUrl = null;
export function loadRearFace(force) {
  if (!metaPromise || force) {
    metaPromise = apiJson('/api/rear-face/').then(async (m) => {
      if (!m.photo) return { ...m, url: null };
      if (!imgUrl || force) {
        const r = await apiFetch(`/api/rear-face/img/?v=${m.version}`);
        imgUrl = r.ok ? URL.createObjectURL(await r.blob()) : null;
      }
      return { ...m, url: imgUrl };
    }).catch(() => ({ photo: false, url: null }));
  }
  return metaPromise;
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
      return { ...r, kind: cards.length >= 3 ? 'riser3' : t.kind, cards };
    }
    let id = t.id;
    while (used.has(id)) { n += 1; id = `r${n}`; }
    used.add(id);
    return { id, kind: t.kind, cards: Array(t.slots.length).fill(null) };
  }).concat(risers.slice(layout.risers.length));
}

export function useRearFace() {
  const [face, setFace] = useState(null);
  useEffect(() => { let live = true; loadRearFace().then((f) => { if (live) setFace(f); }); return () => { live = false; }; }, []);
  const upload = (file) => {
    const fd = new FormData();
    fd.append('photo', file);
    return apiFetch('/api/rear-face/', { method: 'POST', body: fd }).then(async (r) => {
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || `서버 오류 (${r.status})`);
      const f = await loadRearFace(true);
      setFace(f);
      return f;
    });
  };
  return [face, upload];
}
