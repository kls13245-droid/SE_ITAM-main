import { useCallback, useEffect, useState } from 'react';
import { Loader2, Save, Undo2, Eraser, ChevronLeft, ChevronRight, RotateCcw } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { Btn, Center, Warn, Versions } from './diagramUi';
import { clone } from './diagramUtil';

/**
 * 구성도 편집 · HW 아키텍처 탭 (2026-12-08)
 *  - 심의 PPT 'Technical Architecture 변화 (HW Configuration)' 쪽의 TO-BE 줄을 값으로 편집 (reviews/hwarch.py)
 *  - 서버 묶음·라벨(모델·사양)·대수는 구매 사양에서 자동. 고치는 값 = 상태(박스 색), 망 연결(세로선), 순서
 *  - VM은 '리소스 산정' 탭의 VM 이름을 서버 아래에 그림. 스토리지·SAN 스위치·스위치는 아래 줄
 *  - 저장하면 'PPT·엑셀 만들기'에서 엑셀 'HW 구성' 시트 → 엔진 fill_hw_config가 TO-BE 줄을 다시 그린다
 */
const NET_STYLE = {
  act: 'border-red-500', stb: 'border-red-500 border-dashed', mgmt: 'border-slate-500 border-dashed',
  san: 'border-orange-500', mir: 'border-slate-900',
};
const NET_TEXT = { act: 'text-red-600', stb: 'text-red-600', mgmt: 'text-slate-600', san: 'text-orange-600', mir: 'text-slate-900' };
const FILL = { 신규: 'bg-sky-100', 증설: 'bg-green-100', 해지: 'bg-slate-300', 투자없음: 'bg-white' };

export default function HwPane({ c, showToast, onDirty }) {
  const [lay, setLay] = useState(null);
  const [rows, setRows] = useState([]);       // 서버 묶음 (순서 포함)
  const [devs, setDevs] = useState([]);
  const [saved, setSaved] = useState('');
  const [versions, setVersions] = useState([]);
  const [undo, setUndo] = useState([]);
  const [busy, setBusy] = useState('load');
  const [error, setError] = useState('');
  const url = `/api/reviews/${c.id}/diagrams/hw/`;
  const snap = (r, d) => JSON.stringify([r.map(x => [x.key, x.status, x.nets]), d.map(x => [x.key, x.status, x.nets])]);

  const take = useCallback((d) => {
    setLay(d.layout); setRows(d.layout.boxes); setDevs(d.layout.devices); setSaved(snap(d.layout.boxes, d.layout.devices));
    if (d.versions) setVersions(d.versions);
  }, []);
  useEffect(() => {
    (async () => {
      try { take(await apiJson(url)); } catch (err) { setError(err.message); } finally { setBusy(''); }
    })();
  }, [url, take]);

  const cur = snap(rows, devs);
  const dirty = !!lay && cur !== saved;
  useEffect(() => { onDirty?.(dirty); }, [dirty, onDirty]);

  const push = () => setUndo(u => [...u.slice(-49), JSON.stringify({ rows, devs })]);
  const edit = (isDev, key, fn) => { push(); (isDev ? setDevs : setRows)(l => l.map(x => (x.key === key ? fn(clone(x)) : x))); };
  const move = (key, d) => {
    push();
    setRows(l => { const i = l.findIndex(x => x.key === key); const j = i + d; if (j < 0 || j >= l.length) return l; const n = [...l]; [n[i], n[j]] = [n[j], n[i]]; return n; });
  };
  const back = () => { if (!undo.length) return; const p = JSON.parse(undo[undo.length - 1]); setUndo(u => u.slice(0, -1)); setRows(p.rows); setDevs(p.devs); };
  const payload = () => ({
    order: rows.map(x => x.key),
    boxes: Object.fromEntries([...rows, ...devs].map(x => [x.key, { status: x.status, nets: x.nets }])),
  });
  const save = async () => {
    setBusy('save');
    try {
      take(await apiJson(url, jsonBody('PUT', { data: payload() })));
      setUndo([]);
      showToast?.('HW 아키텍처를 저장했습니다. PPT·엑셀 만들기에 반영됩니다.');
    } catch (err) { showToast?.(err.message, 'error'); } finally { setBusy(''); }
  };
  const reset = () => { push(); setRows(rows.map(x => ({ ...x, ...clone(x.auto) }))); setDevs(devs.map(x => ({ ...x, ...clone(x.auto) }))); };
  const pickVersion = (v) => {   // 저장한 버전: 서버 계산 없이 화면에서 바로 얹음
    push();
    const e = v.data?.boxes || {};
    const apply = (x) => ({ ...x, ...clone(x.auto), ...(e[x.key] ? clone(e[x.key]) : {}) });
    const order = v.data?.order || [];
    const byKey = Object.fromEntries(rows.map(x => [x.key, x]));
    const sorted = [...order.filter(k => byKey[k]).map(k => byKey[k]), ...rows.filter(x => !order.includes(x.key))];
    setRows(sorted.map(apply)); setDevs(devs.map(apply));
  };

  if (busy === 'load') return <Center><Loader2 className="animate-spin text-violet-500" /> HW 구성을 만드는 중입니다…</Center>;
  if (error) return <Center><Warn>{error}</Warn></Center>;
  if (!rows.length) return <Center>구매 사양에 서버가 없습니다.</Center>;
  const nets = lay.nets;

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 px-5 py-3 border-b border-slate-200">
        <div className="text-xs text-slate-500 mr-auto max-w-[760px]">
          서버 묶음·모델·사양은 구매 사양에서 자동입니다. 상태(박스 색)와 망 연결(세로선), 순서를 고치세요.
          VM은 '리소스 산정' 탭의 VM 이름으로 그립니다. 저장하면 PPT HW 구성도의 TO-BE 줄을 이 값으로 다시 그립니다.
        </div>
        <Btn onClick={back} disabled={!undo.length}><Undo2 size={14} /> 한 단계 되돌리기</Btn>
        <Btn onClick={reset}><Eraser size={14} /> 모두 자동값으로</Btn>
        <button onClick={save} disabled={!dirty || busy === 'save'}
          className={`inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-sm font-bold text-white ${dirty ? 'bg-violet-600 hover:bg-violet-700 ring-2 ring-amber-300' : 'bg-violet-300'}`}>
          {busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {dirty ? '저장' : '저장됨'}</button>
      </div>
      <div className="flex-1 overflow-auto bg-slate-50 p-5 space-y-5">
        {lay.stale?.length > 0 && <Warn>구매 사양에서 사라진 장비의 편집값 {lay.stale.length}개는 쓰지 않습니다. 저장하면 지워집니다.</Warn>}
        <Preview rows={rows} devs={devs} nets={nets} />
        <div className="flex flex-wrap gap-5 items-start">
          <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto flex-1 min-w-[760px]">
            <table className="w-full text-sm border-collapse">
              <thead>
                <tr className="bg-slate-700 text-white text-xs">
                  <th className="px-2 py-2 text-left">장비</th><th className="px-2">순서</th><th className="px-2">상태 (박스 색)</th>
                  {nets.map(([k, label]) => <th key={k} className="px-2 whitespace-nowrap">{label}</th>)}
                  <th className="px-2">VM</th><th />
                </tr>
              </thead>
              <tbody>
                {[...rows.map(x => [false, x]), ...devs.map(x => [true, x])].map(([isDev, x], i) => {
                  const edSt = x.status !== x.auto.status;
                  return (
                    <tr key={x.key} className={`border-t border-slate-100 ${isDev && i === rows.length ? 'border-t-2 border-slate-300' : ''}`}>
                      <td className="px-2 py-1.5"><div className="font-bold text-slate-800 whitespace-nowrap">{x.title}</div><div className="text-xs text-slate-500 whitespace-nowrap">{x.lines.join(' ')}{x.qty > 1 ? ` · ${x.qty}대` : ''}</div></td>
                      <td className="px-2 text-center whitespace-nowrap">{!isDev && <>
                        <button onClick={() => move(x.key, -1)} disabled={i === 0} className="p-1 rounded hover:bg-slate-100 disabled:opacity-30" title="왼쪽으로"><ChevronLeft size={14} /></button>
                        <button onClick={() => move(x.key, 1)} disabled={i === rows.length - 1} className="p-1 rounded hover:bg-slate-100 disabled:opacity-30" title="오른쪽으로"><ChevronRight size={14} /></button></>}</td>
                      <td className="px-2 text-center">
                        <select value={x.status} onChange={e => edit(isDev, x.key, b => ({ ...b, status: e.target.value }))}
                          className={`border rounded-md px-2 py-1 text-sm ${FILL[x.status]} ${edSt ? 'ring-2 ring-amber-300' : 'border-slate-200'}`}>
                          {lay.status.map(s => <option key={s} value={s}>{s}</option>)}
                        </select>
                      </td>
                      {nets.map(([k]) => (
                        <td key={k} className={`px-2 text-center ${x.nets[k] !== x.auto.nets[k] ? 'bg-amber-50' : ''}`}>
                          <input type="checkbox" checked={!!x.nets[k]} onChange={e => edit(isDev, x.key, b => ({ ...b, nets: { ...b.nets, [k]: e.target.checked } }))} className="w-4 h-4 accent-violet-600" />
                        </td>
                      ))}
                      <td className="px-2 text-xs text-slate-500 text-center">{isDev ? '' : (x.vmhosts.reduce((a, h) => a + h.vms.length, 0) || '-')}</td>
                      <td className="px-1">{(edSt || JSON.stringify(x.nets) !== JSON.stringify(x.auto.nets)) &&
                        <button onClick={() => edit(isDev, x.key, b => ({ ...b, ...clone(b.auto) }))} title="자동값으로" className="p-1 rounded text-slate-400 hover:bg-slate-100"><RotateCcw size={13} /></button>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="text-xs text-slate-500 px-3 py-2">자동: Active = 랙 실장도 LAN이 있는 서버, Standby = LAN 2회선, 관리용·미래로 = 모두, SAN = HBA가 있는 서버. 노란 칸 = 고친 값.</p>
          </div>
          <div className="w-[400px] shrink-0"><Versions versions={versions} cur={JSON.stringify(payload())} onPick={pickVersion} /></div>
        </div>
      </div>
    </>
  );
}

function Line({ k, label }) {
  return <div className={`relative border-t-2 ${NET_STYLE[k]} h-2`}><span className={`absolute -top-2.5 right-0 bg-white px-1 text-[10px] ${NET_TEXT[k]}`}>{label}</span></div>;
}

// PPT TO-BE 줄과 같은 배치의 간단한 미리 보기
function Preview({ rows, devs, nets }) {
  const used = new Set([...rows, ...devs].flatMap(x => Object.keys(x.nets).filter(k => x.nets[k])));
  const top = nets.filter(([k]) => ['act', 'stb', 'mgmt'].includes(k) && used.has(k));
  const low = nets.filter(([k]) => ['san', 'mir'].includes(k) && used.has(k));
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-4 overflow-x-auto">
      <div className="w-max min-w-full">
        <div className="space-y-1 mb-1">{top.map(([k, l]) => <Line key={k} k={k} label={l} />)}</div>
        <div className="flex gap-2 items-start">
          {rows.map(x => (
            <div key={x.key} className="w-[132px] shrink-0 flex flex-col items-center">
              <div className="flex gap-2 h-5">{['act', 'stb', 'mgmt'].map(k => <span key={k} className={`border-l-2 ${x.nets[k] ? NET_STYLE[k] : 'border-transparent'}`} />)}</div>
              <div className="flex gap-0.5 mb-0.5">{Array.from({ length: Math.min(x.qty, 6) }, (_, i) => <div key={i} className="w-5 h-6 border border-slate-500 bg-slate-200 rounded-sm" />)}</div>
              <div className={`w-full border border-slate-400 ${FILL[x.status]} text-center text-[10px] leading-tight px-1 py-1`}>
                <div className="font-bold truncate">{x.title}</div>{x.lines.map((l, i) => <div key={i} className="truncate">{l}</div>)}</div>
              <div className="flex gap-3 h-5">{['san', 'mir'].map(k => <span key={k} className={`border-l-2 ${x.nets[k] ? NET_STYLE[k] : 'border-transparent'}`} />)}</div>
            </div>
          ))}
        </div>
        <div className="space-y-1">{low.map(([k, l]) => <Line key={k} k={k} label={l} />)}</div>
        <div className="flex gap-2 items-start mt-2">
          {rows.map(x => (
            <div key={x.key} className="w-[132px] shrink-0 flex flex-col gap-1">
              {x.vmhosts.map(h => (
                <div key={h.host} className="bg-orange-100 p-1 text-[10px] text-center">
                  <div className="truncate">{h.host.replace('P4M-', '')}</div>
                  {h.vms.map(v => <div key={v} className="bg-orange-300/70 my-0.5 font-bold truncate">{v}</div>)}
                </div>
              ))}
            </div>
          ))}
        </div>
        <div className="flex gap-4 justify-center mt-3">
          {devs.map(d => (
            <div key={d.key} className={`w-[170px] border border-slate-400 ${FILL[d.status]} text-center text-[10px] px-1 py-1`}>
              <div className="font-bold truncate">{d.title}</div>{d.lines.map((l, i) => <div key={i} className="truncate">{l}</div>)}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
