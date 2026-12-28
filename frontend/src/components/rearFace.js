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

// (2026-12-28 강민수) 카드 실물 그림 — Visio 스텐실의 보드 카드(FlexLOM·OCP3·NDC)와 PCIe 카드 포트 그림
//  서버 데이터 폴더 rear_faces/cards 에 있을 때만 오고, 없으면 빈 목록 → 지금처럼 그린 그림
let cardsPromise = null;
export function loadRearCards() {
  if (!cardsPromise) {
    cardsPromise = apiJson('/api/rear-face/cards/').then(async (m) => {
      const files = [...new Set([...m.items.map((e) => e.file), ...Object.values(m.ports || {})])];
      const urls = {};
      await Promise.all(files.map(async (f) => {
        const r = await apiFetch(`/api/rear-face/img/?card=${encodeURIComponent(f)}&v=${m.version}`);
        if (r.ok) urls[f] = URL.createObjectURL(await r.blob());
      }));
      return {
        items: m.items.filter((e) => urls[e.file]).map((e) => ({ ...e, url: urls[e.file] })),
        ports: Object.fromEntries(Object.entries(m.ports || {}).filter(([, f]) => urls[f]).map(([k, f]) => [k, urls[f]])),
      };
    }).catch(() => ({ items: [], ports: {} }));
  }
  return cardsPromise;
}

export function useRearCards() {
  const [cards, setCards] = useState({ items: [], ports: {} });
  useEffect(() => { let live = true; loadRearCards().then((c) => { if (live) setCards(c); }); return () => { live = false; }; }, []);
  return cards;
}

// 보드 카드 슬롯 종류: 슬롯 이름(FLOM·OCP1·NDC) 또는 Riser 이름(FlexibleLOM·OCP)으로
export function boardForm(slotName, riserLabel) {
  const t = `${slotName || ''} ${riserLabel || ''}`;
  if (/FLOM|FLEXIBLE ?LOM|FLR/i.test(t)) return 'flr';
  if (/OCP/i.test(t)) return 'ocp3';
  if (/NDC/i.test(t)) return 'ndc';
  return null;
}

// 그림 파일 경로(HPE/…, Dell/…) 또는 모델 이름으로 제조사
export function faceVendor(face) {
  const f = `${face?.file || ''} ${face?.model_face || ''}`;
  if (/^HPE\/|\bDL\d{2,3}\b|PROLIANT/i.test(f)) return 'HPE';
  if (/^Dell\/|\bR\d{3}\b|POWEREDGE|\bC\d{4}\b/i.test(f)) return 'Dell';
  return '';
}

// 슬롯에 들어간 카드의 실물 그림 고르기 (2026-12-28)
//  보드 카드 슬롯: 제조사·슬롯 종류·카드가 같은 것 / Riser(PCIe): 제조사 그림 → 없으면 Generic, 전체 높이·LP 중 슬롯 모양에 가까운 것
export function pickCardArt(items, { vendor, form, card, slotRatio }) {
  if (!card) return null;
  const same = (x) => x.card === card.key && x.ports.length === card.ports;
  if (form) return items.find((x) => x.form === form && x.vendor === vendor && same(x)) || null;
  const pcie = items.filter((x) => x.form === 'pcie' && same(x));
  const pool = pcie.filter((x) => x.vendor === vendor).length ? pcie.filter((x) => x.vendor === vendor) : pcie.filter((x) => x.vendor === 'Generic');
  if (!pool.length) return null;
  if (!slotRatio) return pool[0];
  return pool.reduce((a, b) => (Math.abs(Math.log((b.ratio || 1) / slotRatio)) < Math.abs(Math.log((a.ratio || 1) / slotRatio)) ? b : a));
}
