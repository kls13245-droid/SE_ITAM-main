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
// 스토리지 라벨 끝 줄 (reviews/hwarch.usable_line과 같은 규칙): 숫자만 쓰면 TB, 비면 자리 글 ooTB (2026-12-10)
const usableLine = (v) => { const t = String(v || '').replace(/\s/g, ''); return `(Usable ${!t ? 'ooTB' : /^\d+(\.\d+)?$/.test(t) ? `${t}TB` : t})`; };
const devLines = (d) => (d.kind === 'storage' ? [...d.lines, usableLine(d.usable)] : d.lines);
// 같은 용도 합치기 (reviews/hwarch.tobe_servers와 같은 규칙, 2026-12-10)
//  신규 'X-S' ↔ 기존 'X' 또는 'X-A': pair면 TO-BE에서 한 박스 'X-A/S'(대수 합, 망 합, 상태 신규→증설), 아니면 기존 바로 옆
const roleS = (t) => { const m = /^(.+?)[-_=]\s*([AS])$/i.exec(String(t).trim()); return m ? [m[1].trim(), m[2].toUpperCase()] : null; };
const pairTarget = (n, olds, used) => {
  const r = roleS(n.title);
  if (n.row === 'asis' || !r || r[1] !== 'S') return null;
  return olds.find(o => { if (used.has(o.key)) return false; const ro = roleS(o.title); return ((ro && ro[1] === 'A') ? ro[0] : o.title).toUpperCase() === r[0].toUpperCase(); }) || null;
};
function tobeServers(rows) {
  const olds = rows.filter(x => x.row === 'asis'), news = rows.filter(x => x.row !== 'asis');
  const after = {}, used = new Set(), taken = new Set();
  news.forEach(n => { const o = pairTarget(n, olds, used); if (o) { after[o.key] = n; used.add(o.key); taken.add(n.key); } });
  const out = [];
  olds.forEach(o => {
    const n = after[o.key];
    if (n && n.pair) {
      const nets = Object.fromEntries(Object.keys({ ...o.nets, ...n.nets }).map(k => [k, !!(o.nets[k] || n.nets[k])]));
      out.push({ ...o, key: `${o.key}+${n.key}`, title: `${roleS(n.title)[0]}-A/S`, qty: o.qty + n.qty, status: n.status === '신규' ? '증설' : n.status,
        nets, vmhosts: [...(o.vmhosts || []), ...(n.vmhosts || [])], merged: [o.key, n.key] });
    } else { out.push(o); if (n) out.push(n); }
  });
  return [...out, ...news.filter(n => !taken.has(n.key))];
}
const FILL = { 신규: 'bg-sky-100', 증설: 'bg-green-100', 해지: 'bg-slate-300', 투자없음: 'bg-white' };

export default function HwPane({ c, showToast, onDirty, onDraft, bindRef }) {
  const [lay, setLay] = useState(null);
  const [rows, setRows] = useState([]);       // 서버 묶음 (순서 포함)
  const [devs, setDevs] = useState([]);
  const [split, setSplit] = useState('auto');   // AS-IS·TO-BE 쪽 나누기 (2026-12-09)
  const [saved, setSaved] = useState('');
  const [versions, setVersions] = useState([]);
  const [undo, setUndo] = useState([]);
  const [busy, setBusy] = useState('load');
  const [error, setError] = useState('');
  const url = `/api/reviews/${c.id}/diagrams/hw/`;
  const snap = (r, d, sp) => JSON.stringify([r.map(x => [x.key, x.status, x.nets, x.row, x.pair]), d.map(x => [x.key, x.status, x.nets, x.row, x.usable || '']), sp]);

  const take = useCallback((d) => {
    setLay(d.layout); setRows(d.layout.boxes); setDevs(d.layout.devices); setSplit(d.layout.split || 'auto');
    setSaved(snap(d.layout.boxes, d.layout.devices, d.layout.split || 'auto'));
    if (d.versions) setVersions(d.versions);
  }, []);
  useEffect(() => {
    (async () => {
      try { take(await apiJson(url)); } catch (err) { setError(err.message); } finally { setBusy(''); }
    })();
  }, [url, take]);

  const cur = snap(rows, devs, split);
  const dirty = !!lay && cur !== saved;
  useEffect(() => { onDirty?.(dirty); }, [dirty, onDirty]);

  const push = () => setUndo(u => [...u.slice(-49), JSON.stringify({ rows, devs, split })]);
  const edit = (isDev, key, fn) => { push(); (isDev ? setDevs : setRows)(l => l.map(x => (x.key === key ? fn(clone(x)) : x))); };
  const move = (key, d) => {
    push();
    setRows(l => { const i = l.findIndex(x => x.key === key); const j = i + d; if (j < 0 || j >= l.length) return l; const n = [...l]; [n[i], n[j]] = [n[j], n[i]]; return n; });
  };
  // 미리 보기에서 끌어 놓기: 같은 종류(서버·장비)끼리 순서를 바꾸고, 다른 줄(AS-IS/TO-BE)에 놓으면 구역도 바뀜 (2026-12-09)
  //  TO-BE 줄에는 기존 장비도 같이 그려지므로(2026-12-10) 장비 위에 놓으면 그 장비의 구역을 따름
  const dropTo = (fromKey, toKey, row) => {
    const isDev = fromKey.startsWith('dev:');
    const list = isDev ? devs : rows;
    const i = list.findIndex(x => x.key === fromKey);
    if (i < 0) return;
    if (toKey && toKey.startsWith('dev:') !== isDev) toKey = null;
    const target = toKey && list.find(x => x.key === toKey);
    if (target) row = target.row;
    push();
    const n = [...list];
    const [m] = n.splice(i, 1);
    const moved = { ...m, row: row || m.row };
    let j = toKey ? n.findIndex(x => x.key === toKey) : -1;
    if (j < 0) { const last = n.map(x => x.row).lastIndexOf(moved.row); j = last + 1; }
    n.splice(j, 0, moved);
    (isDev ? setDevs : setRows)(n);
  };
  const back = () => { if (!undo.length) return; const p = JSON.parse(undo[undo.length - 1]); setUndo(u => u.slice(0, -1)); setRows(p.rows); setDevs(p.devs); setSplit(p.split || 'auto'); };
  const payload = () => ({
    order: rows.map(x => x.key), dorder: devs.map(x => x.key), ...(split !== 'auto' ? { split } : {}),
    boxes: Object.fromEntries([...rows, ...devs].map(x => [x.key, { status: x.status, nets: x.nets, row: x.row, ...(x.kind === 'storage' ? { usable: x.usable || '' } : {}), ...('pair' in (x.auto || {}) ? { pair: !!x.pair } : {}) }])),
  });
  const save = async () => {
    setBusy('save');
    try {
      take(await apiJson(url, jsonBody('PUT', { data: payload() })));
      setUndo([]);
      showToast?.('HW 아키텍처를 저장했습니다. PPT·엑셀 만들기에 반영됩니다.');
    } catch (err) { showToast?.(err.message, 'error'); } finally { setBusy(''); }
  };
  // 한 창 미리 보기: 저장 전 값(고쳤을 때만)과 '모두 저장'용 저장 함수를 위로 알림 (2026-12-15)
  useEffect(() => { onDraft?.(dirty ? payload() : null); }, [dirty, cur]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (bindRef) bindRef.current = { save: dirty ? save : null }; });
  const reset = () => { push(); setSplit('auto'); setRows(rows.map(x => ({ ...x, ...clone(x.auto) }))); setDevs(devs.map(x => ({ ...x, ...clone(x.auto) }))); };
  const pickVersion = (v) => {   // 저장한 버전: 서버 계산 없이 화면에서 바로 얹음
    push();
    const e = v.data?.boxes || {};
    const apply = (x) => ({ ...x, ...clone(x.auto), ...(e[x.key] ? clone(e[x.key]) : {}) });
    const order = v.data?.order || [];
    const byKey = Object.fromEntries(rows.map(x => [x.key, x]));
    const sorted = [...order.filter(k => byKey[k]).map(k => byKey[k]), ...rows.filter(x => !order.includes(x.key))];
    const dorder = v.data?.dorder || [];
    const dKey = Object.fromEntries(devs.map(x => [x.key, x]));
    const dsorted = [...dorder.filter(k => dKey[k]).map(k => dKey[k]), ...devs.filter(x => !dorder.includes(x.key))];
    setRows(sorted.map(apply)); setDevs(dsorted.map(apply)); setSplit(v.data?.split || 'auto');
  };

  if (busy === 'load') return <Center><Loader2 className="animate-spin text-violet-500" /> HW 구성을 만드는 중입니다…</Center>;
  if (error) return <Center><Warn>{error}</Warn></Center>;
  if (!rows.length && !devs.length) return <Center>구매 사양에 서버·스토리지·스위치가 없습니다. (S/W만 구매하면 PPT HW 구성도는 'N/A'로 나갑니다)</Center>;
  const nets = lay.nets;

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 px-5 py-3 border-b border-slate-200">
        <div className="text-xs text-slate-500 mr-auto max-w-[760px]">
          서버 묶음·모델·사양은 구매 사양에서 자동입니다. 기존 장비는 AS-IS 줄에 놓이고 TO-BE 줄에도 그대로 내려오며, 신규 장비는 TO-BE 줄에 더해집니다.
          그림에서 장비를 끌어 순서·줄을 바꾸고, 표에서 상태(박스 색)와 망 연결(세로선)을 고치세요. 저장하면 PPT HW 구성도를 이 값으로 다시 그립니다.
        </div>
        <label className="inline-flex items-center gap-1 text-xs text-slate-600" title="서버가 많아 한 쪽에 넣기 어려우면 AS-IS·TO-BE를 한 쪽씩 그립니다">AS-IS·TO-BE
          <select value={split} onChange={e => { push(); setSplit(e.target.value); }} className="border border-slate-200 rounded-md px-1.5 py-1 text-xs">
            <option value="auto">자동 (많으면 쪽 나눔)</option><option value="one">한 쪽에</option><option value="two">한 쪽씩 (두 쪽)</option>
          </select></label>
        <Btn onClick={back} disabled={!undo.length}><Undo2 size={14} /> 한 단계 되돌리기</Btn>
        <Btn onClick={reset}><Eraser size={14} /> 모두 자동값으로</Btn>
        <button onClick={save} disabled={!dirty || busy === 'save'}
          className={`inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-sm font-bold text-white ${dirty ? 'bg-violet-600 hover:bg-violet-700 ring-2 ring-amber-300' : 'bg-violet-300'}`}>
          {busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {dirty ? '저장' : '저장됨'}</button>
      </div>
      <div className="flex-1 overflow-auto bg-slate-50 p-5 space-y-5">
        {lay.stale?.length > 0 && <Warn>구매 사양에서 사라진 장비의 편집값 {lay.stale.length}개는 쓰지 않습니다. 저장하면 지워집니다.</Warn>}
        <Preview rows={rows} devs={devs} nets={nets} onDrop={dropTo} />
        <div className="flex flex-wrap gap-5 items-start">
          <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto flex-1 min-w-[760px]">
            <table className="w-full text-sm border-collapse">
              <thead>
                <tr className="bg-slate-700 text-white text-xs">
                  <th className="px-2 py-2 text-left">장비</th><th className="px-2">순서</th><th className="px-2">구역</th><th className="px-2">상태 (박스 색)</th>
                  {nets.map(([k, label]) => <th key={k} className="px-2 whitespace-nowrap">{label}</th>)}
                  <th className="px-2">VM</th><th />
                </tr>
              </thead>
              <tbody>
                {[...rows.map(x => [false, x]), ...devs.map(x => [true, x])].map(([isDev, x], i) => {
                  const edSt = x.status !== x.auto.status;
                  const edRow = x.row !== x.auto.row || (!isDev && 'pair' in x.auto && !!x.pair !== !!x.auto.pair);
                  const edUs = isDev && x.kind === 'storage' && (x.usable || '') !== (x.auto.usable || '');
                  return (
                    <tr key={x.key} className={`border-t border-slate-100 ${isDev && i === rows.length ? 'border-t-2 border-slate-300' : ''}`}>
                      <td className="px-2 py-1.5"><div className="font-bold text-slate-800 whitespace-nowrap">{x.title}</div><div className="text-xs text-slate-500 whitespace-nowrap">{x.lines.join(' ')}{x.qty > 1 ? ` · ${x.qty}대` : ''}</div>
                        {isDev && x.kind === 'storage' && (
                          <label className="mt-1 flex items-center gap-1 text-xs text-slate-600 whitespace-nowrap" title="구매 사양 디스크 줄에서 계산. 모르면 PPT에 '(Usable ooTB)'로 나갑니다">Usable
                            <input value={x.usable || ''} onChange={e => edit(true, x.key, b => ({ ...b, usable: e.target.value }))} placeholder="예: 48TB"
                              className={`w-28 border rounded-md px-1.5 py-0.5 ${!x.usable ? 'bg-yellow-50 border-yellow-300' : edUs ? 'ring-2 ring-amber-300' : 'border-slate-200'}`} />
                            {!x.usable && <span className="text-amber-600">미입력 → ooTB</span>}
                          </label>)}</td>
                      <td className="px-2 text-center whitespace-nowrap">{!isDev && <>
                        <button onClick={() => move(x.key, -1)} disabled={i === 0} className="p-1 rounded hover:bg-slate-100 disabled:opacity-30" title="왼쪽으로"><ChevronLeft size={14} /></button>
                        <button onClick={() => move(x.key, 1)} disabled={i === rows.length - 1} className="p-1 rounded hover:bg-slate-100 disabled:opacity-30" title="오른쪽으로"><ChevronRight size={14} /></button></>}</td>
                      <td className="px-2 text-center">
                        <select value={x.row} onChange={e => edit(isDev, x.key, b => ({ ...b, row: e.target.value }))}
                          className={`border rounded-md px-2 py-1 text-sm ${edRow ? 'ring-2 ring-amber-300' : 'border-slate-200'}`}>
                          <option value="asis">기존 (AS-IS·TO-BE)</option><option value="tobe">신규 (TO-BE만)</option>
                        </select>
                        {!isDev && x.pair_with && x.row !== 'asis' && (
                          <label className={`mt-1 flex items-center justify-center gap-1 text-[11px] whitespace-nowrap ${x.pair !== x.auto.pair ? 'text-amber-700' : 'text-slate-600'}`}
                            title={`TO-BE에서 기존 ${x.pair_with}와 한 박스(A/S)로 그립니다. 끄면 바로 옆에 따로 그립니다`}>
                            <input type="checkbox" checked={!!x.pair} onChange={e => edit(false, x.key, b => ({ ...b, pair: e.target.checked }))} className="accent-violet-600" />
                            {x.pair_with}와 한 박스{x.auto.pair ? '' : ' (사양 다름)'}
                          </label>)}
                      </td>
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
                      <td className="px-1">{(edSt || edRow || edUs || JSON.stringify(x.nets) !== JSON.stringify(x.auto.nets)) &&
                        <button onClick={() => edit(isDev, x.key, b => ({ ...b, ...clone(b.auto) }))} title="자동값으로" className="p-1 rounded text-slate-400 hover:bg-slate-100"><RotateCcw size={13} /></button>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="text-xs text-slate-500 px-3 py-2">구역 자동: 기존 장비 = AS-IS와 TO-BE 모두, 신규 = TO-BE에만. 상태 색은 TO-BE 줄에 칠합니다(AS-IS 줄은 지금 모습이라 흰색). 망 자동: Active = 랙 실장도 LAN이 있는 서버, Standby = LAN 2회선, 관리용·미래로 = 모두, SAN = HBA가 있는 서버. 노란 칸 = 고친 값.</p>
          </div>
          <div className="w-[400px] shrink-0"><Versions versions={versions} cur={JSON.stringify(payload())} onPick={pickVersion} /></div>
        </div>
      </div>
    </>
  );
}


// PPT '구분/구성' 표와 같은 배치의 미리 보기 (2026-12-09)
//  - 슬라이드 칸 비율(가로:세로 ≈ 4.3:1)과 같은 판에, 엔진(_draw_hw)과 같은 비율로 서버 칸·망 선·장비를 놓는다
//  - 장비를 끌어 다른 장비 위에 놓으면 그 앞으로, 다른 줄의 빈 곳에 놓으면 그 줄 끝으로 옮김
function Preview({ rows, devs, nets, onDrop }) {
  const label = Object.fromEntries(nets);
  return (
    <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto">
      <div className="min-w-[900px]">
        <div className="grid grid-cols-[72px_1fr] bg-[#c7d7ee] text-xs font-bold text-slate-700 text-center">
          <div className="py-1 border-r border-white">구분</div><div className="py-1">구성</div>
        </div>
        {/* AS-IS = 기존 장비(지금 모습, 흰색) / TO-BE = 기존 장비를 그대로 내리고 + 신규 장비 (2026-12-10) */}
        <Band row="asis" servers={rows.filter(x => x.row === 'asis').map(asNow)} devices={devs.filter(x => x.row === 'asis').map(asNow)} label={label} onDrop={onDrop} />
        <Band row="tobe" servers={tobeServers(rows)}
          devices={[...devs.filter(x => x.row === 'asis'), ...devs.filter(x => x.row !== 'asis')]} label={label} onDrop={onDrop} />
      </div>
    </div>
  );
}

const asNow = (x) => ({ ...x, status: '투자없음' });

function Band({ row, servers, devices, label, onDrop }) {
  const [over, setOver] = useState(null);
  const used = new Set([...servers, ...devices].flatMap(x => Object.keys(x.nets).filter(k => x.nets[k])));
  const n = servers.length;
  const slot = 98 / Math.max(n, 1);
  const top = { act: 4, stb: 7.5, mgmt: 11 };
  const low = n ? { san: 72, mir: 75.5 } : { san: 30, mir: 33.5 };
  const ys = { ...top, ...low };
  const drag = (k) => ({ draggable: true, onDragStart: e => { e.dataTransfer.setData('text/plain', k); e.dataTransfer.effectAllowed = 'move'; } });
  const dropOn = (k) => ({
    onDragOver: e => { e.preventDefault(); e.stopPropagation(); setOver(k); },
    onDragLeave: () => setOver(o => (o === k ? null : o)),
    onDrop: e => { e.preventDefault(); e.stopPropagation(); setOver(null); onDrop(e.dataTransfer.getData('text/plain'), k, row); },
  });
  return (
    <div className="grid grid-cols-[72px_1fr] border-t border-slate-300">
      <div className="flex items-center justify-center text-sm font-bold text-slate-700 border-r border-slate-300">{row === 'asis' ? 'AS-IS' : 'TO-BE'}</div>
      <div {...dropOn(`row:${row}`)} className={`relative w-full ${over === `row:${row}` ? 'bg-violet-50' : ''}`} style={{ aspectRatio: '4.3 / 1' }}>
        {!servers.length && !devices.length && <div className="absolute inset-0 flex items-center justify-center text-sm text-slate-400">N/A <span className="ml-2 text-xs">(장비를 여기로 끌어 놓을 수 있습니다)</span></div>}
        {['act', 'stb', 'mgmt', 'san', 'mir'].filter(k => used.has(k)).map(k => (
          <div key={k} className={`absolute left-[1%] right-[1%] border-t ${NET_STYLE[k]}`} style={{ top: `${ys[k]}%` }}>
            <span className={`absolute -top-2 right-0 bg-white px-1 text-[9px] ${NET_TEXT[k]}`}>{label[k]}</span>
          </div>
        ))}
        {servers.map((x, i) => {
          const k = Math.min(Math.max(x.qty, 1), 6);
          return (
            <div key={x.key} {...drag(x.merged ? x.merged[0] : x.key)} {...dropOn(x.merged ? x.merged[0] : x.key)} title={x.merged ? '기존·신규를 한 박스로 그림 (표에서 끌 수 있음)' : '끌어서 순서·줄 바꾸기'}
              className={`absolute flex flex-col items-center cursor-grab ${over === x.key ? 'outline-2 outline-dashed outline-violet-500' : ''}`}
              style={{ left: `${1 + slot * i + slot * 0.04}%`, width: `${slot * 0.92}%`, top: '4%', bottom: '4%' }}>
              <div className="relative w-full" style={{ height: '15%' }}>
                {['act', 'stb', 'mgmt'].map((nk, j) => x.nets[nk] && (
                  <span key={nk} className={`absolute border-l ${NET_STYLE[nk]}`} style={{ left: `${44 + j * 6}%`, top: `${(ys[nk] - 4) / 0.92}%`, bottom: 0 }} />
                ))}
              </div>
              <div className="flex gap-0.5">{Array.from({ length: k }, (_, j) => <div key={j} className="w-4 h-5 border border-slate-500 bg-slate-200 rounded-sm" />)}</div>
              <div className={`max-w-full border border-slate-400 ${FILL[x.status]} text-center text-[10px] leading-tight px-2 py-0.5`}>
                <div className="font-bold truncate">{x.title}</div>{x.lines.map((l, j) => <div key={j} className="truncate">{l}</div>)}</div>
              <div className="flex gap-3 h-6">{['san', 'mir'].map(nk => <span key={nk} className={`border-l ${x.nets[nk] ? NET_STYLE[nk] : 'border-transparent'}`} />)}</div>
              <div className="w-full flex gap-0.5 mt-1">
                {x.vmhosts.map(h => (
                  <div key={h.host} className="flex-1 min-w-0 bg-orange-100 p-0.5 text-[9px] text-center">
                    <div className="truncate">{h.host.replace('P4M-', '')}</div>
                    {h.vms.map(v => <div key={v} className="bg-orange-300/70 my-0.5 font-bold truncate">{v}</div>)}
                  </div>
                ))}
              </div>
            </div>
          );
        })}
        <div className="absolute left-0 right-0 bottom-[2%] flex justify-center gap-[2%]">
          {devices.map(d => (
            <div key={d.key} {...drag(d.key)} {...dropOn(d.key)} title="끌어서 순서·줄 바꾸기"
              className={`w-[14%] flex flex-col items-center cursor-grab ${over === d.key ? 'outline-2 outline-dashed outline-violet-500' : ''}`}>
              <DevIcon kind={d.kind} />
              <div className={`max-w-full border border-slate-400 ${FILL[d.status]} text-center text-[10px] leading-tight px-2 py-0.5`}>
                <div className="font-bold truncate">{d.title}</div>{devLines(d).map((l, i) => <div key={i} className={`truncate ${l === '(Usable ooTB)' ? 'text-amber-600' : ''}`}>{l}</div>)}
                {d.qty > 1 && d.kind !== 'storage' && <div>x {d.qty}</div>}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// PPT와 같은 장비 그림: 스토리지 = 원통, 스위치 = 포트가 있는 납작한 상자
function DevIcon({ kind }) {
  if (kind === 'storage') return <div className="w-8 h-6 mb-0.5 bg-slate-300 border border-slate-500 rounded-[50%/25%]" />;
  return (
    <div className="w-[60%] h-2.5 mb-0.5 bg-slate-700 rounded-sm flex items-center justify-center gap-[3px] px-1">
      {Array.from({ length: 8 }, (_, i) => <span key={i} className="w-1 h-1 bg-sky-300" />)}
    </div>
  );
}
