// 모델 목록 캐시 (ModelPicker 가 씀) — GET /api/models/?type=
// → { models: 지금 쓰는 모델, more: 아직 안 쓰는 모델(기준정보·랙 그림, 검색할 때만 보임) }
import { apiJson } from '../api/client';
import { useEffect, useRef, useState } from 'react';

const cache = new Map(); // type → Promise<models[]>
export const loadModels = (type) => {
  if (!cache.has(type)) {
    cache.set(type, apiJson(`/api/models/?type=${encodeURIComponent(type || '')}`)
      .then((d) => ({ models: d.models || [], more: d.more || [] }))
      .catch(() => { cache.delete(type); return { models: [], more: [] }; }));
  }
  return cache.get(type);
};
// 저장한 뒤 새 모델이 목록에 보이도록
export const refreshModelChoices = () => cache.clear();

// 모델명 → 높이(U). 모르는 모델이면 null (2026-12-24 강민수) — GET /api/model-size/?model=
const sizeCache = new Map();
export const modelSize = (model) => {
  const key = (model || '').trim();
  if (!key) return Promise.resolve(null);
  if (!sizeCache.has(key)) {
    sizeCache.set(key, apiJson(`/api/model-size/?model=${encodeURIComponent(key)}`)
      .then((d) => d.size_u || null)
      .catch(() => { sizeCache.delete(key); return null; }));
  }
  return sizeCache.get(key);
};

// 모델을 고르거나 고쳐 쓰면 그 모델의 높이를 크기 칸에 자동으로 넣는다. 크기는 그 뒤 직접 바꿀 수 있음.
// 반환: 모델 기준 높이(모르면 null) · onModel: 모델 칸 onChange 에서 부름
export function useAutoSize(model, applySize) {
  const [known, setKnown] = useState({ model: '', size: null });
  const touched = useRef(false);
  const apply = useRef(applySize);
  useEffect(() => { apply.current = applySize; });
  useEffect(() => {
    let on = true;
    const t = setTimeout(() => modelSize(model).then((size) => {
      if (!on) return;
      setKnown({ model, size });
      if (touched.current && size) apply.current(size);
    }), 250);
    return () => { on = false; clearTimeout(t); };
  }, [model]);
  return { size: known.model === model ? known.size : null, onModel: () => { touched.current = true; } };
}

// 크기 칸 아래 안내 한 줄
export function sizeHint(known, current) {
  if (!known) return '';
  return Number(current) === known ? `모델 기준 ${known}U (자동)` : `모델 기준은 ${known}U · 직접 바꾼 값`;
}
