import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2, Save, Plus, Trash2, Undo2, Eraser, ChevronUp, ChevronDown, ChevronLeft, ChevronRight, RotateCcw, PackagePlus } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { Btn, Center, Warn, Versions } from './diagramUi';
import { clone } from './diagramUtil';

/**
 * 구성도 편집 · SW 아키텍처 탭 (2026-12-08)
 *  - 심의 PPT 'Technical Architecture 변화 (SW Configuration)' 쪽을 값으로 편집 (reviews/swarch.py)
 *  - 서버 박스는 구매 사양 서버를 역할별로 묶어 자동으로 만들고(DB-A·DB-S → DB-A/S), 프로그램은 SW-수량산정 제품이 기본
 *  - VM 박스는 '리소스 산정' 탭의 VM 이름. 박스 안 프로그램은 위→아래 순서(맨 아래 OS)로 PPT에 쌓인다
 *  - 저장하면 'PPT·엑셀 만들기'에서 엑셀 'SW 구성' 시트 → 엔진 fill_sw_config가 그 쪽을 다시 그린다
 *  - 2026-12-09: 기존 서버는 AS-IS(쪽 위), 신규는 TO-BE. 'SW 박스 추가'로 서버 없이도 박스를 직접 넣음 (S/W만 구매)
 */
const FIELDS = ['title', 'os', 'vm_os', 'programs', 'vms', 'public', 'private', 'row', 'pair'];
// 같은 용도 합치기 (reviews/swarch.tobe_boxes와 같은 규칙, 2026-12-10)
//  신규 'X-S' ↔ 기존 'X'·'X-A'(같은 틀): pair면 TO-BE에서 한 박스 'X-A/S'(VM 이어 붙임, 망 합), 아니면 기존 바로 옆
const roleS = (t) => { const m = /^(.+?)[-_=]\s*([AS])$/i.exec(String(t || '').trim()); return m ? [m[1].trim(), m[2].toUpperCase()] : null; };
const pairTarget = (n, boxes, used = new Set()) => {
  const r = roleS(n.title);
  if (n.row === 'asis' || !r || r[1] !== 'S') return null;
  return boxes.find(o => { if (o.row !== 'asis' || used.has(o.key) || o.group !== n.group) return false; const ro = roleS(o.title); return ((ro && ro[1] === 'A') ? ro[0] : o.title).toUpperCase() === r[0].toUpperCase(); }) || null;
};
function tobeBoxes(boxes) {
  const olds = boxes.filter(b => b.row === 'asis'), news = boxes.filter(b => b.row !== 'asis');
  const after = {}, used = new Set(), taken = new Set();
  news.forEach(n => { const o = pairTarget(n, olds, used); if (o) { after[o.key] = n; used.add(o.key); taken.add(n.key); } });
  const mark = olds.length > 0, out = [];
  olds.forEach(o => {
    const n = after[o.key];
    if (n && n.pair) out.push({ ...o, key: `${o.key}+${n.key}`, title: `${roleS(n.title)[0]}-A/S`, vms: [...o.vms, ...n.vms], public: o.public || n.public, private: o.private || n.private, merged: [o.key, n.key], grown: true });
    else { out.push(o); if (n) out.push({ ...n, added: mark }); }
  });
  return [...out, ...news.filter(n => !taken.has(n.key)).map(n => ({ ...n, added: mark }))];
}

export default function SwPane({ c, showToast, onDirty, onDraft, bindRef }) {
  const [lay, setLay] = useState(null);
  const [titles, setTitles] = useState({});   // 바깥 틀(과제·제품) 제목 {틀 키: 제목}
  const [boxes, setBoxes] = useState([]);
  const [split, setSplit] = useState('auto');   // AS-IS·TO-BE 쪽 나누기 (2026-12-09)
  const [saved, setSaved] = useState('');
  const [suggest, setSuggest] = useState([]);
  const [versions, setVersions] = useState([]);
  const [sel, setSel] = useState(null);
  const [undo, setUndo] = useState([]);
  const [busy, setBusy] = useState('load');
  const [error, setError] = useState('');
  const url = `/api/reviews/${c.id}/diagrams/sw/`;
  const snap = (t, b, sp) => JSON.stringify({ t, sp, b: b.map(x => [x.key, x.group, ...FIELDS.map(f => x[f])]) });

  const take = useCallback((d) => {
    const L = d.layout;
    const t = Object.fromEntries(L.frames.map(f => [f.key, f.title]));
    setLay(L); setTitles(t); setBoxes(L.boxes); setSplit(L.split || 'auto'); setSaved(snap(t, L.boxes, L.split || 'auto'));
    if (d.suggest) setSuggest(d.suggest);
    if (d.versions) setVersions(d.versions);
    setSel(s => s ?? L.boxes[0]?.key ?? null);
  }, []);
  useEffect(() => {
    (async () => {
      try { take(await apiJson(url)); } catch (err) { setError(err.message); } finally { setBusy(''); }
    })();
  }, [url, take]);

  const cur = snap(titles, boxes, split);
  const dirty = !!lay && cur !== saved;
  useEffect(() => { onDirty?.(dirty); }, [dirty, onDirty]);

  const push = () => setUndo(u => [...u.slice(-49), JSON.stringify({ titles, boxes, split })]);
  const change = (key, fn) => { push(); setBoxes(bs => bs.map(b => (b.key === key ? fn(clone(b)) : b))); };
  const move = (key, d) => {
    push();
    setBoxes(bs => {   // 같은 틀(과제) 안에서 옆 박스와 자리 바꿈
      const i = bs.findIndex(b => b.key === key);
      let j = i + d;
      while (j >= 0 && j < bs.length && bs[j].group !== bs[i].group) j += d;
      if (j < 0 || j >= bs.length) return bs;
      const n = [...bs]; [n[i], n[j]] = [n[j], n[i]]; return n;
    });
  };
  // 미리 보기에서 박스를 끌어 놓아 순서 바꾸기. 다른 구역(AS-IS/TO-BE) 박스 위에 놓으면 구역도 바뀜
  const dropOn = (from, to) => {
    const a = boxes.find(b => b.key === from), z = boxes.find(b => b.key === to);
    if (!a || !z || from === to || a.group !== z.group) return;
    push();
    setBoxes(bs => { const n = [...bs]; const i = n.findIndex(b => b.key === from); const [m] = n.splice(i, 1); const j = n.findIndex(b => b.key === to); n.splice(j, 0, { ...m, row: z.row }); return n; });
  };
  // 서버 없이 박스 직접 추가 (S/W만 구매 등)
  const addBox = (row = 'tobe') => {
    push();
    let i = 1;
    while (boxes.some(b => b.key === `m:${i}`)) i += 1;
    const key = `m:${i}`;
    const b = { key, title: `SW-${i}`, os: '', vm_os: '', programs: [], vms: [], public: false, private: true, row, manual: true,
      members: [], group: lay.frames[0]?.key ?? '', edited: [], auto: {} };
    b.auto = Object.fromEntries(FIELDS.map(f => [f, b[f]]));
    setBoxes(bs => [...bs, b]); setSel(key);
  };
  const removeBox = (key) => { push(); setBoxes(bs => bs.filter(b => b.key !== key)); setSel(null); };
  const back = () => { if (!undo.length) return; const p = JSON.parse(undo[undo.length - 1]); setUndo(u => u.slice(0, -1)); setTitles(p.titles); setBoxes(p.boxes); setSplit(p.split || 'auto'); };
  const payload = () => ({
    title: titles[''], titles: Object.fromEntries(Object.entries(titles).filter(([k]) => k !== '')), order: boxes.map(b => b.key),
    ...(split !== 'auto' ? { split } : {}),
    boxes: Object.fromEntries(boxes.filter(b => !b.manual).map(b => [b.key, Object.fromEntries(FIELDS.map(f => [f, b[f]]))])),
    extra: boxes.filter(b => b.manual).map(b => ({ key: b.key, group: b.group, ...Object.fromEntries(FIELDS.map(f => [f, b[f]])) })),
  });
  const save = async () => {
    setBusy('save');
    try {
      take(await apiJson(url, jsonBody('PUT', { data: payload() })));
      setUndo([]);
      showToast?.('SW 아키텍처를 저장했습니다. PPT·엑셀 만들기에 반영됩니다.');
    } catch (err) { showToast?.(err.message, 'error'); } finally { setBusy(''); }
  };
  useEffect(() => { onDraft?.(dirty ? payload() : null); }, [dirty, cur]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (bindRef) bindRef.current = { save: dirty ? save : null }; });
  const loadData = async (data) => {   // 저장한 버전·모두 자동값 (저장은 하지 않음)
    try {
      const d = await apiJson(`${url}calc/`, jsonBody('POST', { data }));
      push(); setTitles(Object.fromEntries(d.layout.frames.map(f => [f.key, f.title]))); setBoxes(d.layout.boxes); setSplit(d.layout.split || 'auto');
    } catch (err) { showToast?.(err.message, 'error'); }
  };

  if (busy === 'load') return <Center><Loader2 className="animate-spin text-violet-500" /> 서버 박스를 만드는 중입니다…</Center>;
  if (error) return <Center><Warn>{error}</Warn></Center>;
  if (!boxes.length) {
    return (
      <Center>
        <div className="text-center space-y-3">
          <div>구매 사양에 서버가 없습니다. S/W만 구매하는 경우 박스를 직접 넣어 SW 구성도를 그릴 수 있습니다.</div>
          <button onClick={() => addBox('tobe')} className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-bold text-white bg-violet-600 hover:bg-violet-700"><PackagePlus size={15} /> SW 박스 추가</button>
          {dirty && <div><button onClick={save} className="text-sm text-violet-700 underline">저장</button></div>}
        </div>
      </Center>
    );
  }
  const box = boxes.find(b => b.key === sel) || boxes[0];

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 px-5 py-3 border-b border-slate-200">
        <div className="text-xs text-slate-500 mr-auto max-w-[720px]">
          서버 박스는 구매 사양 서버를 역할별로 묶어 만듭니다 (기존 서버 = AS-IS에 두고 TO-BE에도 그대로, 신규 = TO-BE에 추가). 서버 없이 S/W만 사면 'SW 박스 추가'로 넣으세요. 그림에서 박스를 고르고 오른쪽에서 프로그램·VM·망 선을 고치세요. 순서는 박스를 끌어 놓거나 오른쪽 ‹ › 버튼으로 바꿉니다.
          프로그램은 위→아래 순서로 쌓이고 OS는 맨 아래입니다. VM 이름은 '리소스 산정' 탭에서 가져옵니다.
        </div>
        <label className="inline-flex items-center gap-1 text-xs text-slate-600" title="서버가 많아 한 쪽에 넣기 어려우면 AS-IS·TO-BE를 한 쪽씩 그립니다">AS-IS·TO-BE
          <select value={split} onChange={e => { push(); setSplit(e.target.value); }} className="border border-slate-200 rounded-md px-1.5 py-1 text-xs">
            <option value="auto">자동 (많으면 쪽 나눔)</option><option value="one">한 쪽에</option><option value="two">한 쪽씩 (두 쪽)</option>
          </select></label>
        <Btn onClick={() => addBox('tobe')}><PackagePlus size={14} /> SW 박스 추가</Btn>
        <Btn onClick={back} disabled={!undo.length}><Undo2 size={14} /> 한 단계 되돌리기</Btn>
        <Btn onClick={() => loadData({})}><Eraser size={14} /> 모두 자동값으로</Btn>
        <button onClick={save} disabled={!dirty || busy === 'save'}
          className={`inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-sm font-bold text-white ${dirty ? 'bg-violet-600 hover:bg-violet-700 ring-2 ring-amber-300' : 'bg-violet-300'}`}>
          {busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {dirty ? '저장' : '저장됨'}</button>
      </div>
      <div className="flex-1 overflow-auto bg-slate-50">
        {lay.stale?.length > 0 && <div className="mx-5 mt-4"><Warn>구매 사양에서 사라진 서버 박스의 편집값 {lay.stale.length}개는 쓰지 않습니다. 저장하면 지워집니다.</Warn></div>}
        <div className="flex flex-wrap gap-5 p-5 items-start">
          <div className="flex-1 min-w-[620px] space-y-2">
            {lay.frames.map(f => (
              <label key={f.key} className="flex items-center gap-2 text-sm">
                <span className="text-slate-500 shrink-0">바깥 틀 제목{lay.frames.length > 1 ? ' (과제별)' : ''}</span>
                <input value={titles[f.key] ?? ''} onChange={e => setTitles(t => ({ ...t, [f.key]: e.target.value }))} placeholder={f.auto_title}
                  className={`flex-1 border rounded-md px-2 py-1.5 ${(titles[f.key] ?? '') !== f.auto_title ? 'bg-amber-50 border-amber-300' : 'border-slate-200'}`} />
              </label>
            ))}
            <Preview frames={lay.frames} titles={titles} boxes={boxes} sel={box.key} setSel={setSel} dropOn={dropOn} />
          </div>
          <div className="w-[400px] shrink-0 space-y-4">
            <BoxEditor box={box} idx={boxes.filter(b => b.group === box.group).indexOf(box)} count={boxes.filter(b => b.group === box.group).length} change={change} move={move} suggest={suggest} onRemove={removeBox} />
            <Versions versions={versions} cur={JSON.stringify(payload())} onPick={(v) => loadData(clone(v.data))} />
          </div>
        </div>
        <datalist id="sw-suggest">{suggest.map(s => <option key={s} value={s} />)}</datalist>
      </div>
    </>
  );
}

// PPT 쪽과 같은 모양의 미리 보기: 위 AS-IS(기존 서버), 아래 TO-BE (박스 폭은 VM 수에 비례, 프로그램은 아래에서 위로)
function Preview({ frames, titles, boxes, sel, setSel, dropOn }) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto divide-y divide-sky-200">
      {['asis', 'tobe'].map(row => {
        // TO-BE = AS-IS 박스를 그대로 내리고 + 추가(신규) 박스, 같은 용도 신규는 합치거나 바로 옆 (2026-12-10)
        const bs = row === 'asis' ? boxes.filter(b => b.row === 'asis') : tobeBoxes(boxes);
        return (
          <div key={row} className="grid grid-cols-[76px_1fr]">
            <div className="flex items-center justify-center text-sm font-bold text-slate-700">[ {row === 'asis' ? 'AS-IS' : 'TO-BE'} ]</div>
            {bs.length ? <PreviewRow frames={frames.filter(f => bs.some(b => b.group === f.key))} titles={titles} boxes={bs} sel={sel} setSel={setSel} dropOn={dropOn} />
              : <div className="p-6 text-center text-sm text-slate-400">N/A</div>}
          </div>
        );
      })}
    </div>
  );
}

function PreviewRow({ frames, titles, boxes, sel, setSel, dropOn }) {
  const [over, setOver] = useState(null);
  return (
    <div className="p-4 overflow-x-auto">
      <div className="w-max min-w-full">
      <div className="flex gap-3 items-stretch">
      {frames.map(f => (
      <div key={f.key} className="relative border border-slate-800 pt-6 pb-1 px-3 flex-1">
        <div className="absolute -top-3 left-1/2 -translate-x-1/2 bg-white px-3 text-blue-700 text-base whitespace-nowrap">{titles[f.key]}</div>
        <div className="flex gap-3 items-stretch">
          {boxes.filter(b => b.group === f.key).map(b => (
            <div key={b.key} style={{ flex: Math.max(1, b.vms.length), minWidth: 96 * Math.max(1, b.vms.length) }} title={b.merged ? `${b.title} (기존·신규 합친 박스)` : b.title}
              draggable onDragStart={e => { const k = b.merged ? b.merged[0] : b.key; e.dataTransfer.setData('text/plain', k); e.dataTransfer.effectAllowed = 'move'; setSel(k); }}
              onDragOver={e => { e.preventDefault(); setOver(b.key); }} onDragLeave={() => setOver(o => (o === b.key ? null : o))}
              onDrop={e => { e.preventDefault(); setOver(null); dropOn(e.dataTransfer.getData('text/plain'), b.merged ? b.merged[0] : b.key); }}
              className={`flex flex-col items-center cursor-grab ${over === b.key ? 'outline-2 outline-dashed outline-violet-400' : ''}`}>
              <button onClick={() => setSel(b.merged ? b.merged[1] : b.key)}
                className={`relative w-full border border-slate-800 mt-3 pt-5 px-1.5 pb-1.5 min-h-[300px] flex flex-col justify-end gap-1 text-left ${sel === b.key || b.merged?.includes(sel) ? 'outline outline-3 outline-amber-400' : 'hover:bg-violet-50/40'}`}>
                <span className="absolute -top-2.5 left-1/2 -translate-x-1/2 bg-white px-1 text-[11px] text-blue-700 whitespace-nowrap max-w-full truncate">{b.title}</span>
                {b.vms.length > 0 && (
                  <div className="flex gap-1 flex-1 mb-1">
                    {b.vms.map((v, i) => (
                      <div key={i} className="relative flex-1 min-w-0 border border-slate-600 pt-3 px-1 pb-1 flex flex-col justify-end gap-0.5">
                        <span className="absolute -top-2 left-1/2 -translate-x-1/2 bg-white px-0.5 text-[10px] whitespace-nowrap max-w-full truncate">{v.name}</span>
                        {v.programs.map((p, k) => <Bar key={k} small>{p}</Bar>)}
                      </div>
                    ))}
                  </div>
                )}
                {b.programs.map((p, k) => <Bar key={k}>{p}</Bar>)}
                {vmOsLine(b.vm_os) && <Bar free={b.free_linux}>{vmOsLine(b.vm_os)}</Bar>}
                {b.os && <Bar free={b.free_linux && !b.vm_host}>{b.os}</Bar>}
                {(b.edited.length > 0 || FIELDS.some(f => JSON.stringify(b[f]) !== JSON.stringify(b.auto[f]))) && <span className="absolute top-1 right-1 w-2 h-2 rounded-full bg-amber-400" title="고친 박스" />}
              </button>
              <div className="flex gap-2 h-8">
                <span className={`w-0.5 ${b.public ? 'bg-red-500' : 'bg-transparent'}`} />
                <span className={`w-0.5 ${b.private ? 'bg-blue-600' : 'bg-transparent'}`} />
              </div>
            </div>
          ))}
        </div>
      </div>
      ))}
      </div>
        <div className="mt-0 h-0.5 bg-red-500" /><div className="text-[11px] text-red-600 -mt-0.5">Public</div>
        <div className="mt-0.5 h-0.5 bg-blue-600" /><div className="text-[11px] text-blue-700 text-right">Private Network</div>
      </div>
    </div>
  );
}
// VM OS 막대 글: 'OS Ubuntu 22.04' (엑셀·PPT와 같은 규칙: 앞의 'OS '는 한 번만)
const vmOsLine = (v) => { const s = (v || '').trim().replace(/^OS\s+/i, ''); return s ? `OS ${s}` : ''; };
function Bar({ children, small, free }) {
  return (
    <div className={`relative border border-slate-800 bg-white text-center font-bold truncate ${small ? 'text-[9px] py-0' : 'text-[10px] py-0.5'}`}>
      {children}
      {free && <span className="absolute right-0.5 top-1/2 -translate-y-1/2 rounded bg-emerald-100 text-emerald-700 px-1 text-[9px] font-bold" title="무상 Linux — 라이선스 구매 없음 (PPT에는 OS 이름만 나옵니다)">무상</span>}
    </div>
  );
}
function FreeTag() {
  return <span className="ml-1 rounded bg-emerald-100 text-emerald-700 px-1.5 py-0.5 text-[10px] font-bold" title="SW 수량 산정의 '무상 Linux' 칸에 수가 있는 서버입니다. 라이선스는 잡지 않습니다.">무상 Linux</span>;
}

function BoxEditor({ box, idx, count, change, move, suggest, onRemove }) {
  const set = (f, v) => change(box.key, b => ({ ...b, [f]: v }));
  const ed = (f) => box.edited.includes(f) || JSON.stringify(box[f]) !== JSON.stringify(box.auto[f]);
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
      <div className="flex items-center gap-1">
        <div className="text-sm font-bold text-slate-700 mr-auto truncate">{box.auto.title}
          <span className="ml-1 font-normal text-xs text-slate-500">{box.members.length > 1 ? `${box.members.join(', ')}` : ''}</span></div>
        <Btn onClick={() => move(box.key, -1)} disabled={idx === 0} title="왼쪽으로"><ChevronLeft size={14} /></Btn>
        <Btn onClick={() => move(box.key, 1)} disabled={idx === count - 1} title="오른쪽으로"><ChevronRight size={14} /></Btn>
        {box.manual
          ? <Btn onClick={() => onRemove(box.key)} title="직접 넣은 박스 삭제"><Trash2 size={13} /></Btn>
          : <Btn onClick={() => change(box.key, b => ({ ...b, ...clone(box.auto) }))} title="이 박스를 자동값으로"><RotateCcw size={13} /></Btn>}
      </div>
      <Field label="구역" on={ed('row')}>
        <select value={box.row || 'tobe'} onChange={e => set('row', e.target.value)} className={inp(ed('row'))}>
          <option value="asis">기존 (AS-IS·TO-BE)</option><option value="tobe">신규 (TO-BE만)</option>
        </select>
      </Field>
      {box.pair_with && box.row !== 'asis' && (
        <label className={`flex items-center gap-1.5 text-sm ${box.pair !== box.auto.pair ? 'text-amber-700' : 'text-slate-700'}`}
          title="TO-BE에서 기존 박스와 한 박스(A/S)로 그립니다. 끄면 바로 옆에 따로 그립니다">
          <input type="checkbox" checked={!!box.pair} onChange={e => set('pair', e.target.checked)} />
          TO-BE에서 기존 <b>{box.pair_with}</b>와 한 박스{box.auto.pair ? '' : ' (OS·프로그램 다름)'}
        </label>)}
      <Field label="박스 이름" on={ed('title')}><input value={box.title} onChange={e => set('title', e.target.value)} className={inp(ed('title'))} /></Field>
      <Field label={<>OS (맨 아래){box.free_linux && !box.vm_host && <FreeTag />}</>} on={ed('os')}><input value={box.os} onChange={e => set('os', e.target.value)} className={inp(ed('os'))} /></Field>
      {(box.free_linux || box.vm_os || box.auto.vm_os) && (
        <Field label={<>VM OS (하이퍼바이저 위){box.free_linux && <FreeTag />}</>} on={ed('vm_os')}>
          <div><input value={box.vm_os || ''} onChange={e => set('vm_os', e.target.value)} placeholder="예: Ubuntu 22.04, CentOS 7.9, Rocky 9" className={`${inp(ed('vm_os'))} w-full`} />
          <p className="text-[11px] text-slate-400 mt-0.5">PPT에는 <b>OS 이름</b> 막대로 그려집니다. 비우면 그리지 않습니다.</p></div>
        </Field>)}
      <div className="flex gap-4 text-sm">
        <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={box.public} onChange={e => set('public', e.target.checked)} /> <span className="text-red-600 font-bold">Public</span> 선</label>
        <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={box.private} onChange={e => set('private', e.target.checked)} /> <span className="text-blue-700 font-bold">Private</span> 선</label>
      </div>
      <ProgList label="프로그램 (위→아래, OS 위에 쌓임)" list={box.programs} on={(l) => set('programs', l)} edited={ed('programs')} />
      <div className={`rounded-lg border p-2 space-y-2 ${ed('vms') ? 'border-amber-300 bg-amber-50/40' : 'border-slate-200'}`}>
        <div className="flex items-center text-xs font-bold text-slate-600">VM 박스 <span className="font-normal text-slate-500 ml-1">기본 = 리소스 산정 VM 이름</span>
          <button onClick={() => set('vms', [...box.vms, { name: `VM-${box.vms.length + 1}`, programs: [] }])} className="ml-auto inline-flex items-center gap-1 text-violet-600 hover:underline"><Plus size={12} /> VM 추가</button></div>
        {box.vms.length === 0 && <div className="text-xs text-slate-400">VM 없음</div>}
        {box.vms.map((v, i) => (
          <div key={i} className="bg-white rounded-md border border-slate-200 p-2 space-y-1.5">
            <div className="flex items-center gap-1">
              <input value={v.name} onChange={e => set('vms', box.vms.map((x, k) => (k === i ? { ...x, name: e.target.value } : x)))} className="flex-1 border border-slate-200 rounded px-2 py-1 text-sm" />
              <MiniBtn onClick={() => set('vms', swap(box.vms, i, -1))} disabled={i === 0} title="왼쪽으로"><ChevronLeft size={12} /></MiniBtn>
              <MiniBtn onClick={() => set('vms', swap(box.vms, i, 1))} disabled={i === box.vms.length - 1} title="오른쪽으로"><ChevronRight size={12} /></MiniBtn>
              <MiniBtn onClick={() => set('vms', box.vms.filter((_, k) => k !== i))} title="VM 박스 삭제"><Trash2 size={12} /></MiniBtn>
            </div>
            <ProgList list={v.programs} on={(l) => set('vms', box.vms.map((x, k) => (k === i ? { ...x, programs: l } : x)))} compact />
          </div>
        ))}
      </div>
      {suggest.length === 0 ? null : <p className="text-[11px] text-slate-400">입력 칸에서 자주 쓰는 프로그램 이름을 고를 수 있습니다.</p>}
    </div>
  );
}

function ProgList({ label, list, on, edited, compact }) {
  const [draft, setDraft] = useState('');
  const ref = useRef(null);
  const add = () => { const s = draft.trim(); if (!s) return; on([...list, s]); setDraft(''); ref.current?.focus(); };
  return (
    <div className={compact ? 'space-y-1' : `rounded-lg border p-2 space-y-1 ${edited ? 'border-amber-300 bg-amber-50/40' : 'border-slate-200'}`}>
      {label && <div className="text-xs font-bold text-slate-600">{label}</div>}
      {list.map((p, i) => (
        <div key={i} className="flex items-center gap-1">
          <input value={p} list="sw-suggest" onChange={e => on(list.map((x, k) => (k === i ? e.target.value : x)))} className="flex-1 border border-slate-200 rounded px-2 py-0.5 text-sm bg-white" />
          <MiniBtn onClick={() => on(swap(list, i, -1))} disabled={i === 0} title="위로"><ChevronUp size={12} /></MiniBtn>
          <MiniBtn onClick={() => on(swap(list, i, 1))} disabled={i === list.length - 1} title="아래로"><ChevronDown size={12} /></MiniBtn>
          <MiniBtn onClick={() => on(list.filter((_, k) => k !== i))} title="삭제"><Trash2 size={12} /></MiniBtn>
        </div>
      ))}
      <div className="flex items-center gap-1">
        <input ref={ref} value={draft} list="sw-suggest" onChange={e => setDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') add(); }}
          placeholder="프로그램 추가 (Enter)" className="flex-1 border border-dashed border-slate-300 rounded px-2 py-0.5 text-sm bg-white" />
        <MiniBtn onClick={add} title="추가"><Plus size={12} /></MiniBtn>
      </div>
    </div>
  );
}

const swap = (l, i, d) => { const j = i + d; if (j < 0 || j >= l.length) return l; const n = [...l]; [n[i], n[j]] = [n[j], n[i]]; return n; };
const inp = (on) => `w-full border rounded-md px-2 py-1 text-sm ${on ? 'bg-amber-50 border-amber-300' : 'border-slate-200'}`;
function Field({ label, children }) {
  return <label className="grid grid-cols-[88px_1fr] items-center gap-2 text-sm"><span className="text-slate-500 leading-tight">{label}</span>{children}</label>;
}
function MiniBtn({ children, ...p }) {
  return <button {...p} className="p-1 rounded border border-slate-200 text-slate-500 hover:bg-slate-50 disabled:opacity-30">{children}</button>;
}
