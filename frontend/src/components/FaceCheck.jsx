import { Fragment, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { Download, Loader2, ScanSearch, X } from 'lucide-react';
import { apiJson } from '../api/client';
import { useFaceUrls } from './rackFaces';

/*
 * 그림 점검 (2026-12-23): 랙 장비 앞면 그림(Visio 스텐실)이 없는 모델을 모아 보여 준다 → 어떤 스텐실을 더 구해야 하는지.
 * 유지보수 랙 현황판과 심의 '구성도 편집 › 랙 실장도'에서 같은 창을 연다 (심의에서 열면 심의 장비만 먼저). 계산은 assets/rack_face_check.py
 */
const STATUS = {
  missing: ['그림 없음', 'bg-red-50 text-red-700 border-red-200', '이 모델의 스텐실을 구해 추가'],
  nofile: ['파일 없음', 'bg-red-50 text-red-700 border-red-200', '그림 목록에는 있으나 서버에 파일이 없음 — 다시 올리기'],
  nomodel: ['모델명 없음', 'bg-amber-50 text-amber-800 border-amber-200', '장비의 모델명부터 입력'],
  generic: ['기본 베젤', 'bg-amber-50 text-amber-800 border-amber-200', '같은 제조사 덮개로 대신함 — 모델 스텐실을 구하면 바뀜'],
  similar: ['비슷한 그림', 'bg-sky-50 text-sky-700 border-sky-200', '스텐실이 없는 모델이라 모양이 비슷한 모델로 대신함'],
  ok: ['있음', 'bg-emerald-50 text-emerald-700 border-emerald-200', ''],
};
const FILTERS = [['need', '부족한 것'], ['missing', '그림 없음'], ['nomodel', '모델명 없음'], ['generic', '기본 베젤'], ['similar', '비슷한 그림'], ['ok', '있음'], ['all', '전체']];
const pass = (f, s) => f === 'all' || (f === 'need' ? s !== 'ok' && s !== 'similar' : f === 'missing' ? s === 'missing' || s === 'nofile' : f === s);

export default function FaceCheckButton({ source = '', className = '' }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)} title="장비 앞면 그림(스텐실)이 없는 모델을 모아 봅니다"
        className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 text-sm text-slate-500 hover:text-slate-700 ${className}`}>
        <ScanSearch size={14} /> 그림 점검
      </button>
      {open && <FaceCheckModal source={source} onClose={() => setOpen(false)} />}
    </>
  );
}

function FaceCheckModal({ source, onClose }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [src, setSrc] = useState(source);
  const [filter, setFilter] = useState('need');
  const [open, setOpen] = useState(null);   // 펼친 줄
  useEffect(() => { apiJson('/api/rack-faces/check/').then(setData).catch((e) => setError(e.message)); }, []);
  useEffect(() => {   // 구성도 편집 창보다 먼저 Esc를 받는다
    const h = (e) => { if (e.key === 'Escape') { e.stopImmediatePropagation(); onClose(); } };
    window.addEventListener('keydown', h, true);
    return () => window.removeEventListener('keydown', h, true);
  }, [onClose]);

  const inSrc = useMemo(() => (data?.rows || []).map((r) => ({ ...r, n: src ? r.by[src] : r.count })).filter((r) => r.n > 0)
    .sort((a, b) => Object.keys(STATUS).indexOf(a.status) - Object.keys(STATUS).indexOf(b.status) || b.n - a.n), [data, src]);
  const rows = inSrc.filter((r) => pass(filter, r.status));
  const urls = useFaceUrls(rows.filter((r) => r.status !== 'nofile').map((r) => r.face?.file), true);
  const label = Object.fromEntries((data?.sources || []).map((s) => [s.key, s.label]));
  const where = (r) => r.places.filter((p) => !src || p.source === src);

  const download = () => {
    const esc = (v) => {
      const s = String(v ?? '');
      return `"${(/^[=+\-@]/.test(s) ? `'${s}` : s).replace(/"/g, '""')}"`;   // 엑셀이 수식으로 읽지 않게
    };
    const lines = rows.map((r) => [STATUS[r.status][0], r.maker, r.model, r.type_label, `${r.size}U`, r.n, r.face?.name || '',
      where(r).map((p) => `${label[p.source]}: ${p.where}${p.host ? ` (${p.host})` : ''}`).join(' / ')].map(esc).join(','));
    const blob = new Blob(['\uFEFF' + ['상태,제조사,모델,종류,크기,장비 수,지금 나오는 그림,위치(일부)', ...lines].join('\r\n')], { type: 'text/csv;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = '장비_그림_점검.csv';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  const chip = (on) => `px-2.5 py-1 rounded-lg border text-sm ${on ? 'border-blue-300 bg-blue-50 text-blue-700 font-semibold' : 'border-slate-200 text-slate-600 hover:bg-slate-50'}`;
  return createPortal(
    <div className="fixed inset-0 bg-slate-900/50 z-[120] flex items-center justify-center p-4" onMouseDown={onClose}>
      <div role="dialog" aria-label="장비 그림 점검" onMouseDown={(e) => e.stopPropagation()} className="bg-white rounded-2xl shadow-2xl w-full max-w-5xl max-h-[88vh] flex flex-col overflow-hidden">
        <div className="flex items-start gap-3 px-5 pt-4 pb-3 border-b border-slate-200">
          <div className="mr-auto">
            <h3 className="text-lg font-bold text-slate-800">장비 그림 점검</h3>
            <p className="text-xs text-slate-500">랙에 있는 장비를 모델별로 묶었습니다. KVM과 심의 디스크 선반은 스텐실을 쓰지 않아 뺐습니다. 줄을 누르면 위치가 나옵니다.</p>
          </div>
          <button onClick={download} disabled={!rows.length} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-slate-300 text-sm hover:bg-slate-50 disabled:opacity-50"><Download size={14} /> 목록 내려받기 (CSV)</button>
          <button onClick={onClose} aria-label="닫기" className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100"><X size={18} /></button>
        </div>
        {error ? <p className="p-6 text-sm text-red-600">{error}</p>
          : !data ? <div className="p-10 flex justify-center"><Loader2 className="animate-spin text-slate-400" /></div> : (
            <>
              <div className="px-5 py-3 space-y-2 border-b border-slate-100">
                {!data.enabled && <p className="text-sm text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">서버에 그림 폴더(rack_faces)나 그림 목록이 없어 모든 모델이 &apos;그림 없음&apos;으로 나옵니다.</p>}
                {data.skipped_cases.length > 0 && <p className="text-xs text-orange-700">랙을 계산하지 못해 뺀 심의건: {data.skipped_cases.join(', ')}</p>}
                <div className="flex flex-wrap gap-1.5" role="group" aria-label="대상">
                  {[{ key: '', label: '모든 메뉴' }, ...data.sources].map((s) => <button key={s.key} aria-pressed={src === s.key} onClick={() => { setSrc(s.key); setOpen(null); }} className={chip(src === s.key)}>{s.label}</button>)}
                </div>
                <div className="flex flex-wrap gap-1.5" role="group" aria-label="상태">
                  {FILTERS.map(([k, l]) => <button key={k} aria-pressed={filter === k} onClick={() => { setFilter(k); setOpen(null); }} className={chip(filter === k)}>{l} <b>{inSrc.filter((r) => pass(k, r.status)).length}</b></button>)}
                </div>
              </div>
              <div className="overflow-auto flex-1">
                {!rows.length ? <p className="p-8 text-center text-sm text-slate-500">해당하는 모델이 없습니다.</p> : (
                  <table className="w-full text-sm">
                    <thead className="sticky top-0 bg-slate-50 text-xs text-slate-500 z-10">
                      <tr>{['상태', '모델', '종류', '크기', '장비 수', '지금 나오는 그림', '할 일'].map((h) => <th key={h} className="text-left font-semibold px-3 py-2 whitespace-nowrap">{h}</th>)}</tr>
                    </thead>
                    <tbody>
                      {rows.map((r) => {
                        const key = `${r.model}|${r.size}|${r.type}|${r.status}|${r.face?.file || ''}`;
                        const [l, tone, todo] = STATUS[r.status];
                        const ps = where(r);
                        return (
                          <Fragment key={key}>
                            <tr onClick={() => setOpen(open === key ? null : key)} className="border-t border-slate-100 cursor-pointer hover:bg-slate-50">
                              <td className="px-3 py-2"><span className={`inline-block whitespace-nowrap border rounded px-1.5 py-0.5 text-xs font-bold ${tone}`}>{l}</span></td>
                              <td className="px-3 py-2"><button aria-expanded={open === key} className="text-left"><b className="text-slate-800">{r.model || '(비어 있음)'}</b>{r.maker && <span className="block text-xs text-slate-500">{r.maker}</span>}</button></td>
                              <td className="px-3 py-2 whitespace-nowrap">{r.type_label}</td>
                              <td className="px-3 py-2">{r.size}U</td>
                              <td className="px-3 py-2 font-bold">{r.n}</td>
                              <td className="px-3 py-2 w-48">{r.face ? <>{urls[r.face.file] && <img src={urls[r.face.file]} alt="" className="w-40 rounded-sm" style={{ height: Math.min(48, 16 * r.size) }} />}<span className="text-xs text-slate-500">{r.face.name}</span></> : <span className="text-slate-400">—</span>}</td>
                              <td className="px-3 py-2 text-xs text-slate-600">{todo}</td>
                            </tr>
                            {open === key && (
                              <tr className="bg-slate-50"><td colSpan={7} className="px-4 py-2 text-xs text-slate-700">
                                {ps.map((p, i) => <div key={i}><span className="text-slate-400">{label[p.source]}</span> {p.where}{p.host && <b className="ml-1.5 font-mono">{p.host}</b>}</div>)}
                                {r.n > ps.length && <div className="text-slate-400">외 {r.n - ps.length}대</div>}
                              </td></tr>
                            )}
                          </Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                )}
              </div>
            </>
          )}
      </div>
    </div>,
    document.body,
  );
}
