// 모델 목록 캐시 (ModelPicker 가 씀) — GET /api/models/?type=
import { apiJson } from '../api/client';

const cache = new Map(); // type → Promise<models[]>
export const loadModels = (type) => {
  if (!cache.has(type)) {
    cache.set(type, apiJson(`/api/models/?type=${encodeURIComponent(type || '')}`)
      .then((d) => d.models || [])
      .catch(() => { cache.delete(type); return []; }));
  }
  return cache.get(type);
};
// 저장한 뒤 새 모델이 목록에 보이도록
export const refreshModelChoices = () => cache.clear();
