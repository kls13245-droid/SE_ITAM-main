// 랙 장비 앞면 그림 (2026-12-18 강민수)
// 서버 데이터 폴더(rack_faces)에 Visio 스텐실 그림이 있으면 모델명으로 찾아 랙 그림에 깐다.
// 그림은 로그인한 사람만 받을 수 있어서 blob 으로 받아 object URL 로 쓴다 (그림 복사도 그대로 됨).
import { useEffect, useState } from 'react';
import { apiFetch, apiJson } from '../api/client';

const PREF_KEY = 'misam.rackFaces';
const faceCache = new Map(); // key → face | null
const imgCache = new Map(); // file → Promise<objectURL|null>
let disabledOnServer = false;

export const faceKey = (s) =>
  `${s.model_name || ''}|${s.size_u || ''}|${s.specs?.asset_type || s.asset_type || ''}|${s.maker || s.specs?.maker || ''}`;

export function readFacePref() {
  try { return localStorage.getItem(PREF_KEY) !== 'off'; } catch { return true; }
}

export function writeFacePref(on) {
  try { localStorage.setItem(PREF_KEY, on ? 'on' : 'off'); } catch { /* 저장 못 해도 화면은 동작 */ }
}

function loadImage(file) {
  if (!imgCache.has(file)) {
    const path = file.split('/').map(encodeURIComponent).join('/');
    imgCache.set(file, apiFetch(`/api/rack-faces/img/${path}`)
      .then((r) => (r.ok ? r.blob() : null))
      .then((b) => (b ? URL.createObjectURL(b) : null))
      .catch(() => null));
  }
  return imgCache.get(file);
}

// servers 의 모델별 그림 → { [faceKey]: { ...face, url } }
export function useRackFaces(servers, enabled) {
  const [state, setState] = useState({ sig: '', faces: {} });
  const keys = [...new Set((servers || []).filter((s) => s.model_name).map(faceKey))].sort();
  const sig = keys.join('\n');

  useEffect(() => {
    if (!enabled || disabledOnServer || !keys.length) return undefined;
    let alive = true;
    const missing = keys.filter((k) => !faceCache.has(k));
    const fetchFaces = missing.length
      ? apiJson(`/api/rack-faces/resolve/?${missing.map((k) => {
        const [m, u, t, mk] = k.split('|');
        return `m=${encodeURIComponent(m)}&u=${encodeURIComponent(u)}&t=${encodeURIComponent(t)}&k=${encodeURIComponent(mk)}`;
      }).join('&')}`).then((d) => {
        if (!d.enabled) disabledOnServer = true;
        missing.forEach((k) => faceCache.set(k, d.faces?.[k] || null));
      }).catch(() => missing.forEach((k) => faceCache.set(k, null)))
      : Promise.resolve();
    fetchFaces.then(() => Promise.all(keys.map(async (k) => {
      const f = faceCache.get(k);
      if (!f) return [k, null];
      const url = await loadImage(f.file);
      return [k, url ? { ...f, url } : null];
    }))).then((pairs) => {
      if (alive) setState({ sig, faces: Object.fromEntries(pairs.filter(([, v]) => v)) });
    });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sig, enabled]);

  return enabled && state.sig === sig ? state.faces : {};
}

// 서버가 이미 고른 그림(file)들 → { [file]: objectURL } (심의 셋업 문서 랙 실장도, 2026-12-21)
export function useFaceUrls(files, enabled) {
  const [state, setState] = useState({ sig: '', urls: {} });
  const list = [...new Set((files || []).filter(Boolean))].sort();
  const sig = list.join('\n');
  useEffect(() => {
    if (!enabled || !list.length) return undefined;
    let alive = true;
    Promise.all(list.map(async (f) => [f, await loadImage(f)])).then((pairs) => {
      if (alive) setState({ sig, urls: Object.fromEntries(pairs.filter(([, u]) => u)) });
    });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sig, enabled]);
  return enabled && state.sig === sig ? state.urls : {};
}
