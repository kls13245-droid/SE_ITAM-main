import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2, Save, Undo2, RotateCcw, Database } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { Btn, Center, Warn, Versions } from './diagramUi';
import { clone } from './diagramUtil';

/**
 * 구성도 편집 · DBMS 구성 탭 (2026-12-15)
 *  - 심의 PPT 'Ⅰ. 과제 개요 – 3. DBMS 구성' 쪽 (reviews/dbms.py, 엔진 fill_dbms)
 *  - DB 서버 = SW-수량산정에서 DBMS 라이선스가 잡힌 서버 (없으면 장비명에 DB). 여기서 직접 고를 수 있음
 *  - 회색 글 = 자동값·기본값, 노란 칸 = 고친 값. 비우면 다시 자동 (사용자 수는 직접 입력)
 *  - 1일 발생량·총 필요 용량은 리소스 산정 'Storage 용량 산정 근거'에서 용도에 DB가 들어간 줄 (엑셀 미리 보기 노란 칸)
 *  - 한 번 저장한 심의건만 PPT에 이 쪽을 만든다 (바탕 PPT의 DBA가 고친 쪽을 덮어쓰므로)
 */
const ROWS = [
  ['DB User', ['users', 'rto', 'hours']],
  ['Data', ['daily', 'total', 'trans', 'source']],
  ['DBMS 서버', ['mode', 'dbtype', 'backup', 'dr']],
  ['아래 글', ['os', 'server', 'storage']],
  ['그림', ['caption', 'server_label', 'storage_label']],
];

export default function DbmsPane({ c, showToast, onDirty, onDraft, bindRef, drafts }) {
  const [d, setD] = useState(null);           // 서버 응답
  const [servers, setServers] = useState(null);   // 고른 DB 서버 id (null = 자동)
  const [edits, setEdits] = useState({});
  const [saved, setSaved] = useState('');
  const [busy, setBusy] = useState('load');
  const [error, setError] = useState('');
  const url = `/api/reviews/${c.id}/diagrams/dbms/`;
  const draftRef = useRef(drafts);
  useEffect(() => { draftRef.current = drafts; }, [drafts]);
  const others = () => Object.fromEntries(Object.entries(draftRef.current || {}).filter(([k]) => k !== 'dbms'));

  const take = useCallback((r, keep) => {
    setD(r);
    if (!keep) {
      setServers(Array.isArray(r.data?.servers) ? r.data.servers : null);
      setEdits(clone(r.data?.pages));
      setSaved(JSON.stringify([Array.isArray(r.data?.servers) ? r.data.servers : null, r.data?.pages || {}]));
    }
  }, []);
  useEffect(() => {
    (async () => {
      try { take(await apiJson(url)); }
      catch (err) { setError(err.message); } finally { setBusy(''); }
    })();
  }, [url, take]);

  const payload = () => ({ ...(servers ? { servers } : {}), pages: edits });
  const cur = JSON.stringify([servers, edits]);
  const dirty = !!d && cur !== saved;
  const pending = !!d && (dirty || !d.saved);
  // 고쳤을 때만 미리 보기를 다시 만든다 (저장 전 심의건도 미리 보기에는 DBMS 쪽이 나옴 — 창을 열 때 한 번 더 만들던 것, 2026-12-15)
  useEffect(() => { onDirty?.(dirty); }, [dirty, onDirty]);
  useEffect(() => { onDraft?.(dirty ? payload() : null); }, [dirty, cur]);   // eslint-disable-line react-hooks/exhaustive-deps

  // DB 서버를 바꾸면 쪽(묶음·자동값)을 서버에서 다시 계산
  const recalc = async (sv) => {
    setServers(sv);
    try { take(await apiJson(url, jsonBody('POST', { data: { ...(sv ? { servers: sv } : {}), pages: edits }, drafts: others() })), true); }
    catch (err) { showToast?.(err.message, 'error'); }
  };
  const save = async () => {
    setBusy('save');
    try {
      take(await apiJson(url, jsonBody('PUT', { data: payload() })));
      showToast?.('DBMS 구성을 저장했습니다. PPT·엑셀 만들기에 DBMS 구성 쪽이 들어갑니다.');
    } catch (err) { showToast?.(err.message, 'error'); } finally { setBusy(''); }
  };
  useEffect(() => { if (bindRef) bindRef.current = { save: pending ? save : null }; });

  const setField = (pk, k, v, auto) => setEdits(p => {
    const next = clone(p);
    const e = { ...(next[pk] || {}) };
    if (v === auto || (typeof v === 'string' && v.trim() === '' && k !== 'users')) delete e[k]; else e[k] = v;
    if (Object.keys(e).length) next[pk] = e; else delete next[pk];
    return next;
  });

  if (busy === 'load' && !d) return <Center><Loader2 className="animate-spin text-violet-500" /> DB 서버를 찾는 중입니다…</Center>;
  if (error && !d) return <Center><Warn>{error}</Warn></Center>;
  const label = Object.fromEntries((d.fields || []).map(([k, l]) => [k, l]));
  const picked = new Set(servers ?? d.servers.filter(s => s.auto).map(s => s.id));

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 px-5 py-3 border-b border-slate-200">
        <div className="text-xs text-slate-500 mr-auto max-w-[680px]">
          'Ⅰ. 과제 개요 – 3. DBMS 구성' 쪽입니다. <b>회색</b> = 자동값·기본값(<span className="text-sky-700">원본 PPT</span> 표시는 기준 PPT 수정본에 적힌 값), <b>노란 칸</b> = 고친 값(비우면 다시 자동). 1일 발생량·총 필요 용량은 리소스 산정 'Storage 용량 산정 근거'에서 용도에 DB가 들어간 줄로 계산합니다.
          {!d.saved && <b className="text-amber-700"> 한 번 저장해야 PPT에 이 쪽이 들어갑니다.</b>}
        </div>
        <Btn onClick={() => { const [sv, pg] = JSON.parse(saved); recalc(sv); setEdits(pg); }} disabled={!dirty}><Undo2 size={14} /> 변경 취소</Btn>
        <button onClick={save} disabled={!pending || busy === 'save'}
          className={`inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-sm font-bold text-white ${pending ? 'bg-violet-600 hover:bg-violet-700 ring-2 ring-amber-300' : 'bg-violet-300'}`}>
          {busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {pending ? (d.saved ? '저장' : '처음 저장') : '저장됨'}</button>
      </div>
      <div className="flex-1 overflow-auto bg-slate-50 p-5 space-y-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-700 mb-2"><Database size={15} /> DB 서버
            <span className="font-normal text-xs text-slate-500">자동: SW-수량산정에 DBMS 라이선스가 잡힌 서버 (없으면 장비명에 DB)</span>
            {servers && <Btn onClick={() => recalc(null)}><RotateCcw size={13} /> 자동으로</Btn>}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {d.servers.map(s => (
              <label key={s.id} className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border text-xs cursor-pointer ${picked.has(s.id) ? 'bg-violet-50 border-violet-300 text-violet-800 font-bold' : 'border-slate-200 text-slate-600'}`}>
                <input type="checkbox" checked={picked.has(s.id)}
                  onChange={e => { const n = new Set(picked); if (e.target.checked) n.add(s.id); else n.delete(s.id); recalc([...n]); }} />
                {s.host}{s.auto && <span className="text-[10px] text-slate-400">자동</span>}
              </label>
            ))}
          </div>
        </div>
        {d.pages.length === 0 && <Warn>DB 서버가 없어 DBMS 구성 쪽을 만들지 않습니다. 위에서 DB 서버를 골라 주세요.</Warn>}
        {d.pages.map(p => {
          const e = edits[p.key] || {};
          const v = (k) => (k in e ? e[k] : p.val[k]);
          const ed = (k) => k in e;
          const inp = (k) => {
            const val = v(k) ?? '';
            const multi = String(val).includes('\n') || String(p.auto[k] ?? '').includes('\n');
            const cls = `w-full border rounded-md px-2 py-1 text-sm ${ed(k) ? 'bg-amber-50 border-amber-300' : 'border-slate-200 text-slate-700'} ${k === 'users' && !val ? 'bg-yellow-50 border-yellow-300' : ''}`;
            const common = { key: `${p.key}-${k}-${val}`, defaultValue: val, placeholder: k === 'users' ? '예: 100명 / 50명 (PM·DBA 입력)' : String(p.auto[k] ?? ''),
              onBlur: (ev) => ev.target.value !== String(val) && setField(p.key, k, ev.target.value, p.auto[k]) };
            return multi ? <textarea rows={Math.min(4, String(val).split('\n').length)} className={cls} {...common} /> : <input className={cls} {...common} />;
          };
          return (
            <div key={p.key} className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <div className="text-base font-bold text-slate-800">{p.title || c.title}</div>
                <span className="text-xs text-slate-500">DB 서버 {p.n}대 · {p.groups.map(g => g.name).join(', ')}</span>
                {Object.keys(e).length > 0 && <Btn onClick={() => setEdits(x => { const n = clone(x); delete n[p.key]; return n; })}><RotateCcw size={13} /> 모두 자동값으로</Btn>}
              </div>
              <div className="flex flex-wrap items-center gap-4 text-sm">
                <span className="text-slate-500 w-24">구성 종류</span>
                {d.kinds.map(k => (
                  <label key={k} className="inline-flex items-center gap-1">
                    <input type="radio" name={`kind-${p.key}`} checked={v('kind') === k} onChange={() => setField(p.key, 'kind', k, p.auto.kind)} />
                    <span className={v('kind') === k ? 'font-bold text-red-600' : ''}>{k}</span>
                  </label>
                ))}
                {ed('kind') && <span className="text-xs text-amber-700">자동: {p.auto.kind}</span>}
              </div>
              <div className="flex flex-wrap items-center gap-4 text-sm">
                <span className="text-slate-500 w-24">그림 형태</span>
                <select value={v('arch')} onChange={ev => setField(p.key, 'arch', ev.target.value, p.auto.arch)}
                  className={`border rounded-md px-2 py-1 ${ed('arch') ? 'bg-amber-50 border-amber-300' : 'border-slate-200'}`}>
                  {d.archs.map(([k, l]) => <option key={k} value={k}>{l}{k === p.auto.arch ? ' (자동)' : ''}</option>)}
                </select>
                <label className="inline-flex items-center gap-1">
                  <input type="checkbox" checked={!!v('async')} onChange={ev => setField(p.key, 'async', ev.target.checked, p.auto.async)} /> A-Sync DR 스토리지</label>
                {v('async') && <input defaultValue={v('dr_name')} key={`dr-${v('dr_name')}`} onBlur={ev => setField(p.key, 'dr_name', ev.target.value, p.auto.dr_name)}
                  placeholder="DR 스토리지 이름" className="border border-slate-200 rounded-md px-2 py-1 w-48" />}
              </div>
              <table className="w-full text-sm border-collapse">
                <tbody>
                  {ROWS.map(([group, keys]) => keys.map((k, i) => (
                    <tr key={k} className="border-t border-slate-100">
                      {i === 0 && <td rowSpan={keys.length} className="w-24 align-middle text-xs font-bold text-slate-600 bg-slate-50 px-2">{group}</td>}
                      <td className="w-56 px-2 py-1 text-xs text-slate-600">{label[k] || k}
                        {!ed(k) && p.src?.[k] && <span className="ml-1 px-1 rounded bg-sky-100 text-sky-700 text-[10px]" title={p.src[k] === 'ppt' ? '기준 PPT(수정본)의 DBMS 쪽에 적힌 값' : '기준 엑셀(수정본) 리소스 산정 Storage 표에서 계산'}>{p.src[k] === 'ppt' ? '원본 PPT' : '기준 엑셀'}</span>}</td>
                      <td className="px-1 py-1">{inp(k)}</td>
                      <td className="w-8">{ed(k) && <button title="자동값으로" onClick={() => setField(p.key, k, p.auto[k], p.auto[k])} className="p-1 text-slate-400 hover:text-violet-600"><RotateCcw size={13} /></button>}</td>
                    </tr>
                  )))}
                </tbody>
              </table>
            </div>
          );
        })}
        <div className="max-w-[520px]"><Versions versions={d.versions || []} cur={JSON.stringify(payload())} onPick={(ver) => { setEdits(clone(ver.data?.pages)); recalc(Array.isArray(ver.data?.servers) ? ver.data.servers : null); }} /></div>
      </div>
    </>
  );
}
