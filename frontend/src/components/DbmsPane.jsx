import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2, Save, Undo2, RotateCcw, Database, Eraser } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { Btn, Center, Warn, Versions, FitWidth } from './diagramUi';
import { clone, EDIT_CELL } from './diagramUtil';

/**
 * 구성도 편집 · DBMS 구성 탭 (2026-12-15, 2026-12-16 슬라이드 모양으로 개편)
 *  - 'Ⅰ. 과제 개요 – 3. DBMS 구성' 쪽을 슬라이드 모양 그대로 그리고, 칸을 누르면 오른쪽 속성 칸에서 고친다 (reviews/dbms.py)
 *  - 칸 색: 노란 점선 = 직접 입력 칸, 노란 바탕 = 고친 값, 하늘색 = 기준 PPT(수정본) 값, 회색 = 자동
 *  - DB 서버 = SW-수량산정에서 DBMS 라이선스가 잡힌 서버 (없으면 장비명에 DB). 오른쪽에서 직접 고를 수 있음
 *  - 1일 발생량·총 필요 용량: 기준 PPT 값 > 리소스 산정 Storage 표 계산값. 둘이 다르면 오른쪽에 계산값을 같이 보여 줌
 *  - 한 번 저장한 심의건만 PPT에 이 쪽을 만든다 (바탕 PPT의 DBA가 고친 쪽을 덮어쓰므로)
 */
// 표 줄: [분류, [칸 키]] — backup 칸은 'DB 백업/DR 구성 여부' 한 칸으로 보임
const TABLE = [
  ['DB User 항목', ['users', 'rto', 'hours']],
  ['Data', ['daily', 'total', 'trans', 'source']],
  ['DBMS 서버', ['mode', 'dbtype', 'backup']],
];
const ROW_LABEL = { users: '1일 사용자수 / 동시 접속 사용자수', rto: '시스템 등급 / 장애허용 시간(RTO)', hours: '주 사용 시간대',
  daily: '1일 발생량 / 보관주기', total: '총 필요 Storage 용량', trans: '트랜잭션 특성', source: 'Source 데이터',
  mode: '서비스 가동 형태', dbtype: 'DB 종류 및 버전', backup: 'DB 백업 / DR 구성 여부' };
const SRC_LABEL = { ppt: '기준 PPT(수정본)에 적힌 값', excel: "기준 엑셀 '리소스 산정' Storage 표에서 계산" };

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

  const [selRaw, setSel] = useState(null);   // {p: 쪽 키, k: 칸}
  if (busy === 'load' && !d) return <Center><Loader2 className="animate-spin text-violet-500" /> DB 서버를 찾는 중입니다…</Center>;
  if (error && !d) return <Center><Warn>{error}</Warn></Center>;
  const label = Object.fromEntries((d.fields || []).map(([k, l]) => [k, l]));
  const picked = new Set(servers ?? d.servers.filter(s => s.auto).map(s => s.id));
  const sel = selRaw && d.pages.some(p => p.key === selRaw.p) ? selRaw : (d.pages[0] ? { p: d.pages[0].key, k: 'users' } : null);
  const selPage = sel && d.pages.find(p => p.key === sel.p);
  const valOf = (p, k) => (k in (edits[p.key] || {}) ? edits[p.key][k] : p.val[k]);
  const isEd = (p, k) => k in (edits[p.key] || {});
  const tone = (p, k) => (isEd(p, k) ? 'bg-amber-100' : p.src?.[k] === 'ppt' ? 'bg-sky-100' : p.src?.[k] === 'excel' ? 'bg-sky-50' : 'bg-slate-50');
  const cell = (p, k, extra = '') => {
    const on = sel && sel.p === p.key && sel.k === k;
    return `${EDIT_CELL} ${tone(p, k)} ${on ? '!outline-violet-600 !outline-solid' : ''} ${extra} text-left cursor-pointer hover:brightness-95`;
  };
  const pick = (p, k) => setSel({ p: p.key, k });

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 px-5 py-2.5 border-b border-slate-200">
        <div className="text-xs text-slate-500 mr-auto">칸을 누르면 오른쪽에서 고칩니다.
          {!d.saved && <b className="text-amber-700"> 한 번 저장해야 PPT·엑셀 만들기에 이 쪽이 들어갑니다.</b>}</div>
        <Btn onClick={() => { const [sv, pg] = JSON.parse(saved); recalc(sv); setEdits(pg); }} disabled={!dirty}><Undo2 size={14} /> 변경 취소</Btn>
        <Btn onClick={() => setEdits({})} disabled={!Object.keys(edits).length}><Eraser size={14} /> 모두 자동값으로</Btn>
        <button onClick={save} disabled={!pending || busy === 'save'}
          className={`inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-sm font-bold text-white ${pending ? 'bg-violet-600 hover:bg-violet-700 ring-2 ring-amber-300' : 'bg-violet-300'}`}>
          {busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {pending ? (d.saved ? '저장' : '처음 저장') : '저장됨'}</button>
      </div>
      <div className="flex-1 flex min-h-0">
        <div className="flex-1 min-w-0 overflow-auto bg-slate-100 p-4 space-y-4">
          {d.pages.length === 0 && <Warn>DB 서버가 없어 DBMS 구성 쪽을 만들지 않습니다. 오른쪽에서 DB 서버를 골라 주세요.</Warn>}
          {d.pages.map(p => <FitWidth key={p.key}><Slide p={p} c={c} valOf={(k) => valOf(p, k)} cell={(k, x) => cell(p, k, x)} pick={(k) => pick(p, k)}
            setKind={(k) => { setField(p.key, 'kind', k, p.auto.kind); pick(p, 'kind'); }} /></FitWidth>)}
          <p className="text-xs text-slate-500">이 그림은 화면에서 바로 그린 모양입니다(서버를 거치지 않음). 실제 PPT 모양은 위쪽 '이 쪽 미리 보기'에서 확인하세요.</p>
        </div>
        <aside className="w-[360px] shrink-0 border-l border-slate-200 overflow-y-auto p-4 space-y-3 bg-white">
          {selPage && sel && <Inspector p={selPage} k={sel.k} label={label} val={valOf(selPage, sel.k)} edited={isEd(selPage, sel.k)}
            set={(v) => setField(selPage.key, sel.k, v, selPage.auto[sel.k])} />}
          {selPage && sel?.k === 'backup' && <Inspector p={selPage} k="dr" label={label} val={valOf(selPage, 'dr')} edited={isEd(selPage, 'dr')}
            set={(v) => setField(selPage.key, 'dr', v, selPage.auto.dr)} />}
          {selPage && (
            <div className="rounded-xl border border-slate-200 p-3 space-y-2 text-sm">
              <div className="font-bold text-slate-700">이 쪽 그림{d.pages.length > 1 ? ` · ${selPage.title}` : ''}</div>
              <label className="flex items-center justify-between gap-2">그림 형태
                <select value={valOf(selPage, 'arch')} onChange={ev => setField(selPage.key, 'arch', ev.target.value, selPage.auto.arch)}
                  className={`border rounded-md px-2 py-1 ${isEd(selPage, 'arch') ? 'bg-amber-50 border-amber-300' : 'border-slate-200'}`}>
                  {d.archs.map(([k, l]) => <option key={k} value={k}>{l}{k === selPage.auto.arch ? ' (자동)' : ''}</option>)}
                </select></label>
              <label className="flex items-center justify-between gap-2">A-Sync DR 스토리지
                <input type="checkbox" checked={!!valOf(selPage, 'async')} onChange={ev => setField(selPage.key, 'async', ev.target.checked, selPage.auto.async)} /></label>
              {valOf(selPage, 'async') && (
                <input defaultValue={valOf(selPage, 'dr_name')} key={`dr-${valOf(selPage, 'dr_name')}`} placeholder="DR 스토리지 이름"
                  onBlur={ev => setField(selPage.key, 'dr_name', ev.target.value, selPage.auto.dr_name)} className="w-full border border-slate-200 rounded-md px-2 py-1" />
              )}
            </div>
          )}
          <div className="rounded-xl border border-slate-200 p-3 space-y-2">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-700"><Database size={14} /> DB 서버
              {servers && <button onClick={() => recalc(null)} className="ml-auto text-xs font-normal text-violet-700 hover:underline">자동으로</button>}</div>
            <p className="text-xs text-slate-500">자동: SW-수량산정에 DBMS 라이선스가 잡힌 서버 (없으면 장비명에 DB)</p>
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
          <Versions versions={d.versions || []} cur={JSON.stringify(payload())} onPick={(ver) => { setEdits(clone(ver.data?.pages)); recalc(Array.isArray(ver.data?.servers) ? ver.data.servers : null); }} />
        </aside>
      </div>
    </>
  );
}

// 슬라이드 모양 (16:9): 왼쪽 구성 종류·활용 목적 상세 표, 오른쪽 Architecture 그림·아래 글
function Slide({ p, c, valOf, cell, pick, setKind }) {
  const arch = valOf('arch');
  const sto = valOf('storage_label');
  return (
    <div className="w-[1100px] aspect-[16/9] bg-white border border-slate-300 shadow-sm flex flex-col">
      <div className="bg-[#1a2b9c] text-white px-5 py-2 text-xl font-bold">Ⅰ. 과제 개요 <span className="text-sm">– 3. DBMS 구성</span></div>
      <div className="flex-1 flex gap-4 p-3 min-h-0 text-[12px]">
        <div className="flex-1 flex flex-col gap-1.5 min-w-0">
          <div className="font-bold text-[13px]">■ DBMS 구성 종류 ({p.title || c.title})</div>
          <div className={`flex gap-4 px-2 py-1.5 font-bold text-[13px] ${cell('kind')}`}>
            {['신규', '변경(증설)', '변경(교체)'].map(k => (
              <button key={k} onClick={() => setKind(k)} className={valOf('kind') === k ? 'text-red-600' : 'text-slate-700'}>{valOf('kind') === k ? '☑' : '☐'} {k}</button>
            ))}
          </div>
          <div className="font-bold text-[13px] mt-1">■ DBMS 활용 목적 상세</div>
          <table className="w-full border-collapse">
            <thead><tr className="bg-slate-100"><th className="border border-slate-300 px-2 py-1 w-[16%]">분류</th><th className="border border-slate-300 px-2 w-[38%]">상세 작성 항목</th><th className="border border-slate-300 px-2">구성 근거</th></tr></thead>
            <tbody>
              {TABLE.map(([group, keys]) => keys.map((k, i) => {
                const v = k === 'backup' ? `${valOf('backup') || '-'} / ${['', '없음'].includes(String(valOf('dr') || '').trim()) ? 'DR 구성 없음' : `DR : ${valOf('dr')}`}` : valOf(k);
                return (
                  <tr key={k}>
                    {i === 0 && <th rowSpan={keys.length} className="border border-slate-300 px-1 font-bold whitespace-pre-line">{group}</th>}
                    <td className="border border-slate-300 px-2 py-1 text-slate-700">{ROW_LABEL[k]}</td>
                    <td className="border border-slate-300 p-0"><button onClick={() => pick(k)} className={`w-full min-h-[26px] px-2 py-1 whitespace-pre-line ${cell(k)}`}>
                      {v || <span className="text-amber-700">입력 필요</span>}</button></td>
                  </tr>
                );
              }))}
            </tbody>
          </table>
        </div>
        <div className="flex-1 flex flex-col gap-1.5 min-w-0">
          <div className="font-bold text-[13px]">■ DBMS Architecture</div>
          <div className="flex-1 border border-slate-300 p-2 flex flex-col items-center gap-3 min-h-0">
            <button onClick={() => pick('caption')} className={`px-2 ${cell('caption')}`}>{valOf('caption')}</button>
            <ArchDrawing arch={arch} sto={sto} dr={valOf('async') ? (valOf('dr_name') || 'DR Storage') : ''}
              server={valOf('server_label') || 'DBMS'} nodes={String(valOf('labels') || '').split('/').map(x => x.trim()).filter(Boolean).slice(0, Math.max(p.n || 1, 1))}
              cell={cell} pick={pick} />
            <div className="self-stretch flex flex-col gap-0.5">
              {[['OS', 'os'], ['DBMS', 'dbtype'], ['서버', 'server'], ['스토리지', 'storage'], ['백업', 'backup']].map(([l, k]) => (
                <button key={l} onClick={() => pick(k)} className={`px-2 py-0.5 ${cell(k)}`}>– {l} : {valOf(k) || '-'}</button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

// DBMS Architecture 그림 — PPT 엔진(fill_dbms)과 같은 배치: 고른 서버 대수만큼(2026-12-16, 대마다 DB 라벨), 2대면 HA·이중화 화살표,
// 서버→스토리지 선, SAN이면 스위치 2대로 교차, A-Sync DR. 좌표는 그림 칸 기준 %. 단일 서버면 엔진처럼 스토리지를 그리지 않음
function ArchDrawing({ arch, sto, dr, server, nodes, cell, pick }) {
  arch = arch || 'das';
  let labels = nodes && nodes.length ? nodes : [server];
  if (arch === 'single') labels = labels.slice(0, 1);
  else { const k = Math.max(2, Math.min(labels.length, 8)); labels = [...labels, ...Array(k).fill(labels[labels.length - 1])].slice(0, k); }
  const xs = labels.map((_, i) => 4 + 92 * (i + 0.5) / labels.length);
  const scx = dr ? 38 : 50;
  const SB = 84, ST = 72;                          // 서버 라벨 아래 끝(px), 스토리지 위 끝(%)
  const sws = arch === 'san' ? [33, 62] : [];
  const lines = [];
  if (arch === 'san') {
    xs.forEach(x => sws.forEach(w => lines.push([`${x}%`, SB, `${w}%`, '44%', '#5B9BD5'])));
    if (sto) sws.forEach(w => lines.push([`${w}%`, 'calc(44% + 38px)', `${scx}%`, `${ST}%`, '#5B9BD5']));
  } else if (arch !== 'single' && sto) xs.forEach(x => lines.push([`${x}%`, SB, `${scx}%`, `${ST}%`, '#000']));
  const showSto = sto && arch !== 'single';
  return (
    <div className="relative self-stretch flex-1 min-h-[240px]">
      <svg className="absolute inset-0 w-full h-full pointer-events-none" aria-hidden>
        <defs><marker id="dbms-ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" fill="#1F3864" /></marker></defs>
        {lines.map(([x1, y1, x2, y2, c], i) => <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} stroke={c} strokeWidth="1.2" />)}
        {arch === 'san' && labels.length === 2 && <line x1="34%" y1="34" x2="66%" y2="34" stroke="#1F3864" strokeWidth="2" markerStart="url(#dbms-ar)" markerEnd="url(#dbms-ar)" />}
      </svg>
      {xs.map((x, i) => (
        <div key={i} className="absolute top-2 flex flex-col items-center gap-1 -translate-x-1/2" style={{ left: `${x}%` }}>
          <div className="w-9 h-12 bg-slate-200 border border-slate-500 rounded-sm" />
          <button onClick={() => pick('labels')} title="서버별 DB 라벨 (/로 나눔)" className={`px-2 py-0.5 text-[11px] font-bold text-white bg-[#ffc000] whitespace-nowrap ${cell('labels', '!bg-[#ffc000]')}`}>{labels[i]}</button>
        </div>
      ))}
      {arch === 'das' && labels.length === 2 && <div className="absolute left-1/2 -translate-x-1/2 top-6 px-3 py-0.5 border-2 border-slate-800 bg-white text-[11px] font-bold">◀ HA ▶</div>}
      {sws.map(x => <div key={x} className="absolute -translate-x-1/2 top-[44%] h-[38px] px-3 flex items-center bg-slate-600 text-white text-[11px] font-bold rounded text-center leading-tight" style={{ left: `${x}%` }}>SAN<br />Switch</div>)}
      {showSto && <button onClick={() => pick('storage_label')} style={{ left: `${scx}%`, top: `${ST}%` }}
        className={`absolute -translate-x-1/2 h-9 px-6 rounded-[50%/14px] bg-slate-400 text-white font-bold whitespace-nowrap ${cell('storage_label', '!bg-slate-400')}`}>{sto}</button>}
      {showSto && dr && <>
        <div className="absolute border-t border-[#5B9BD5]" style={{ left: `${scx + 11}%`, right: '30%', top: `calc(${ST}% + 18px)` }} />
        <div className="absolute -translate-x-1/2 text-[11px]" style={{ left: `${(scx + 11 + 70) / 2}%`, top: `calc(${ST}% - 2px)` }}>A Sync</div>
        <div className="absolute h-9 px-4 flex items-center rounded-[50%/14px] bg-slate-300 text-white font-bold whitespace-nowrap" style={{ left: '70%', top: `${ST}%` }}>{dr}</div>
      </>}
    </div>
  );
}

// 오른쪽 속성 칸: 고른 칸의 값·출처·자동값·계산값
function Inspector({ p, k, label, val, edited, set }) {
  const multi = String(val ?? '').includes('\n') || String(p.auto[k] ?? '').includes('\n') || ['server', 'storage', 'daily', 'total', 'dbtype', 'users'].includes(k);
  const calc = p.calc?.[k];
  const auto = p.auto[k];
  const src = p.src?.[k];
  const name = ROW_LABEL[k] || label[k] || k;
  if (k === 'kind') {
    return (
      <div className="rounded-xl border border-violet-200 p-3 space-y-1 text-sm">
        <div className="text-xs text-slate-500">고른 칸</div><div className="font-bold">구성 종류: <span className="text-red-600">{val}</span></div>
        <p className="text-xs text-slate-500">슬라이드에서 체크를 바로 누르세요. 자동: {auto}{edited && <button onClick={() => set(auto)} className="ml-2 text-violet-700 hover:underline">자동값으로</button>}</p>
      </div>
    );
  }
  return (
    <div className="rounded-xl border border-violet-200 p-3 space-y-2 text-sm">
      <div className="text-xs text-slate-500">고른 칸</div>
      <div className="text-base font-bold text-slate-800">{name}</div>
      {k === 'backup' && <p className="text-xs text-slate-500">표에는 'DB 백업 / DR 구성'으로 함께 나옵니다. DR은 아래 'DR 구성' 칸.</p>}
      {multi
        ? <textarea key={`${p.key}-${k}-${val}`} defaultValue={val ?? ''} rows={3} placeholder={k === 'users' ? '예: 100명 / 50명 (PM·DBA 입력)' : String(auto ?? '')}
          onBlur={e => e.target.value !== String(val ?? '') && set(e.target.value)} className={`w-full border rounded-lg px-2.5 py-2 ${edited ? 'bg-amber-50 border-amber-300' : 'border-slate-300'}`} />
        : <input key={`${p.key}-${k}-${val}`} defaultValue={val ?? ''} placeholder={String(auto ?? '')}
          onBlur={e => e.target.value !== String(val ?? '') && set(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }}
          className={`w-full border rounded-lg px-2.5 py-2 ${edited ? 'bg-amber-50 border-amber-300' : 'border-slate-300'}`} />}
      <div className="text-xs leading-relaxed bg-slate-50 rounded-lg px-2.5 py-2 text-slate-600">
        출처: <b className={edited ? 'text-amber-700' : src ? 'text-sky-700' : 'text-slate-700'}>{edited ? '화면에서 고친 값' : (SRC_LABEL[src] || '자동·기본값')}</b>
        {edited && <div>원래 값: {String(auto ?? '') || '(없음)'}</div>}
        {calc && calc !== val && <div>엑셀 계산값: <b>{calc}</b></div>}
      </div>
      <div className="flex gap-2">
        {calc && calc !== val && <Btn onClick={() => set(calc)}>엑셀 계산값 쓰기</Btn>}
        {edited && <Btn onClick={() => set(auto)}><RotateCcw size={13} /> 원래 값으로</Btn>}
      </div>
    </div>
  );
}

