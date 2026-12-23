import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { X, Loader2, Save, Wand2, Eraser, Undo2, ChevronUp, ChevronDown, Server, Cpu, Boxes, Network, Type, Database, FileSearch, ArrowLeft, Eye, Plus, Trash2, Image as ImageIcon } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { Btn, Center, Warn, Versions } from './diagramUi';
import { clone, EDIT_CELL } from './diagramUtil';
import ResourcePane from './ResourcePane';
import SwPane from './SwPane';
import HwPane from './HwPane';
import PptPane from './PptPane';
import DbmsPane from './DbmsPane';
import PreviewPanel from './ReviewPreview';
import PagePreview from './PagePreview';
import KvmFace from './KvmFace';
import FaceCheckButton from './FaceCheck';
import { readFacePref, useFaceUrls, writeFacePref } from './rackFaces';

/**
 * 구성도 편집 (전체 화면 창, 2026-12-16 개편 — 시안 'MiSM 구성도 편집 화면 개편 시안')
 *  - 탭 = 그 쪽 한 장 편집. 탭 순서·번호 = 슬라이드 순서. 탭을 눌러도 서버 변환(PDF·엑셀 계산)을 하지 않는다
 *    (예전: 미리 보기를 열고 탭을 빠르게 누르면 LibreOffice 변환이 몰려 502)
 *  - '전체 문서 검토' 버튼을 눌렀을 때만 PPT를 만들어 PDF·엑셀로 본다 (저장 전 값 포함, 만든 자료에는 남지 않음)
 *  - 모든 탭이 같은 틀: 위 탭 줄 → 쪽 이름·범례 줄 → 본문(슬라이드 모양 편집 + 오른쪽 속성 칸)
 *  - 구매 사양으로 자동값을 계산하고(reviews/rack.py 등), 사용자가 고친 값만 저장한다 (ReviewDiagram)
 *  - 엑셀을 올린 심의건(editable=false)은 검토 화면만
 */
const ROW = 20;   // U 한 칸 높이 (px)
const COLS = '180px 36px 84px 200px 60px 44px 44px 44px 56px';
const KIND_STYLE = {
  server: 'bg-[repeating-linear-gradient(90deg,#6b7080_0_9px,#585d6b_9px_11px)]',
  gpu: 'bg-[repeating-linear-gradient(90deg,#4b5163_0_6px,#353a48_6px_8px)]',
  ctr: 'bg-gradient-to-b from-[#7a8296] to-[#5e6577]',
  switch: 'bg-[#23262f] bg-[radial-gradient(circle,#9ad_1.2px,transparent_1.6px)] bg-[length:7px_7px]',
  kvm: 'bg-[linear-gradient(90deg,#1c1f27_0_30%,#3d4250_30%)]',
  storage: 'bg-[repeating-linear-gradient(60deg,#2b2e36_0_8px,#33363f_8px_16px)]',
  shelf: 'bg-[repeating-linear-gradient(90deg,#3a3e48_0_5px,#4a4f5b_5px_7px)]',   // 디스크 선반(DAE): 디스크 칸 무늬
  etc: 'bg-[#8a8f9c]',
};
const VALUE_COLS = [['w', '전기'], ['lan', 'LAN'], ['pip', 'P.IP']];
const FIELDS = [['w', '전기(W)'], ['lan', 'LAN'], ['pip', 'P.IP'], ['ha', 'V.IP HA'], ['vm', 'V.IP VM'], ['priv', 'Private']];

// 탭 순서 = 슬라이드 순서. [키, 이름, 아이콘, 쪽 이름, 검토 화면에서 찾을 쪽(제목 정규식)·시트]
const TABS = [
  ['dbms', 'DBMS 구성', Database, 'Ⅰ. 과제 개요 – 3. DBMS 구성', { view: 'slides', match: 'DBMS 구성 종류|DBMS Architecture' }],
  ['sw', 'SW 아키텍처', Boxes, 'Technical Architecture 변화 (SW Configuration)', { view: 'slides', match: 'SW Configuration|SW 구성|S/W' }],
  ['hw', 'HW 아키텍처', Network, 'Technical Architecture 변화 (HW Configuration)', { view: 'slides', match: 'HW Configuration|HW 구성|H/W' }],
  ['res', '리소스 산정', Cpu, "엑셀 '리소스 산정' 시트 · 수량 산정 근거", { view: 'excel', sheet: '리소스 산정' }],
  ['rack', '랙 실장도', Server, '[별첨] Rack 실장도 · LAN/IP 필요 사항', { view: 'slides', match: '실장도' }],
  ['ppt', 'PPT 문구·도형', Type, '모든 쪽의 글·도형 위치', { view: 'slides' }],
];
// 범례 (모든 탭 같은 뜻)
const LEGEND = [
  ['border-2 border-dashed border-amber-400', '직접 입력 칸'],
  ['bg-amber-100', '고친 값'],
  ['bg-sky-100', '원본 PPT 값'],
  ['bg-slate-100', '자동'],
];

export default function DiagramEditor({ c, beforeLoad, onClose, showToast, editable = true }) {
  const [tab, setTab] = useState(TABS[0][0]);
  const [dirty, setDirty] = useState({});
  const [drafts, setDrafts] = useState({});
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  const [review, setReview] = useState(!editable);   // 전체 문서 검토 화면
  const [view, setView] = useState('slides');
  const [focus, setFocus] = useState(null);
  const [pptSeen, setPptSeen] = useState(false);   // PPT 탭은 처음 열 때 PPT를 만들어 읽으므로(몇 초) 눌렀을 때부터
  const [saving, setSaving] = useState(false);
  const [pageOpen, setPageOpen] = useState(false);   // 오른쪽 '이 쪽 미리 보기' (그 쪽 한 장만 PDF)
  const rackRef = useRef(null), resRef = useRef(null), hwRef = useRef(null), swRef = useRef(null), pptRef = useRef(null), dbmsRef = useRef(null);
  useEffect(() => {   // 화면의 구매 사양을 먼저 저장 (한 번)
    (async () => {
      try { if (beforeLoad) await beforeLoad(); setReady(true); } catch (err) { setError(err.message); }
    })();
  }, [beforeLoad]);
  const anyDirty = Object.values(dirty).some(Boolean);
  const close = useCallback(() => {
    if (anyDirty && !window.confirm('저장하지 않은 변경이 있습니다. 닫을까요?')) return;
    onClose();
  }, [anyDirty, onClose]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target?.tagName)) close(); };
    window.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = prev; };
  }, [close]);
  const setD = useCallback((k) => (v) => setDirty(d => (d[k] === v ? d : { ...d, [k]: v })), []);
  const onDirty = useMemo(() => ({ rack: setD('rack'), res: setD('res'), hw: setD('hw'), sw: setD('sw'), ppt: setD('ppt'), dbms: setD('dbms') }), [setD]);
  const setDraft = useCallback((k) => (v) => setDrafts(d => {
    if (v == null) { if (!(k in d)) return d; const n = { ...d }; delete n[k]; return n; }
    return JSON.stringify(d[k]) === JSON.stringify(v) ? d : { ...d, [k]: v };
  }), []);
  const onDraft = useMemo(() => ({ rack: setDraft('rack'), res: setDraft('res'), hw: setDraft('hw'), sw: setDraft('sw'), ppt: setDraft('ppt'), dbms: setDraft('dbms') }), [setDraft]);
  const sig = useMemo(() => JSON.stringify(drafts), [drafts]);
  // 리소스 산정(VM 이름)을 저장하면 HW·SW 아키텍처의 VM이 바뀌므로 다시 읽음
  const [swKey, setSwKey] = useState(0);
  const cur = TABS.find(t => t[0] === tab) || TABS[0];

  const pickTab = (k) => {
    setTab(k);
    setReview(false);
    if (k === 'ppt') setPptSeen(true);
  };
  const openReview = () => {   // 지금 탭이 그리는 쪽·시트부터 보여 줌
    const f = cur[4];
    setView(f.view);
    setFocus(p => ({ ...f, seq: (p?.seq || 0) + 1 }));
    setReview(true);
  };
  const onPptFocus = useCallback(() => {}, []);
  const onExcelEdit = useCallback((key, value) => { resRef.current?.applyExcel?.(key, value); }, []);
  const saveAll = async () => {
    setSaving(true);
    try {
      for (const r of [resRef, rackRef, hwRef, swRef, dbmsRef, pptRef]) {   // 리소스 산정 먼저 (HW·SW VM 이름)
        const fn = r.current?.save;
        if (fn) await fn();
      }
    } finally { setSaving(false); }
  };
  const nDirty = Object.values(dirty).filter(Boolean).length;
  const pageMatch = cur[4].view === 'slides' ? cur[4].match : null;   // 이 탭이 그리는 쪽 (PPT 문구 탭은 모든 쪽이라 없음)
  const paneCls = (k) => (!review && tab === k ? 'flex-1 flex flex-col min-h-0' : 'hidden');

  return createPortal(
    <div className="fixed inset-0 z-[100] bg-slate-900/40 flex" role="dialog" aria-modal="true" aria-label="구성도 편집">
      <div className="m-3 flex-1 bg-white rounded-2xl shadow-2xl flex flex-col min-w-0 overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 px-4 pt-2.5 border-b border-slate-200">
          <div className="text-base font-bold text-slate-800 truncate mr-3 pb-2 max-w-[260px]" title={c.title}>{editable ? '구성도 편집' : '전체 문서 검토'} · {c.title}</div>
          {editable && (
            <div className="flex gap-0.5 mr-auto" role="tablist">
              {TABS.map(([k, label, Icon], i) => (
                <button key={k} role="tab" aria-selected={!review && tab === k} onClick={() => pickTab(k)}
                  className={`inline-flex items-center gap-1.5 px-3 py-2 text-sm font-bold rounded-t-lg border-b-2 ${!review && tab === k ? 'border-violet-600 text-violet-700 bg-violet-50' : 'border-transparent text-slate-500 hover:bg-slate-50'}`}>
                  <span className="text-[11px] text-slate-400">{i + 1}</span><Icon size={14} /> {label}{dirty[k] && <span className="w-1.5 h-1.5 rounded-full bg-amber-500" title="저장 안 함" />}
                </button>
              ))}
            </div>
          )}
          {!editable && <div className="mr-auto" />}
          {editable && (
            <div className="flex items-center gap-1.5 pb-1.5">
              {review
                ? <button onClick={() => setReview(false)} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-bold border border-slate-200 text-slate-600 hover:bg-slate-50"><ArrowLeft size={14} /> 편집으로</button>
                : <button onClick={openReview} title="저장 전 값까지 넣어 PPT를 만들고 PDF·엑셀로 봅니다 (몇 초~수십 초, 만든 자료에는 남지 않음)"
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-bold border border-violet-300 text-violet-700 hover:bg-violet-50"><FileSearch size={14} /> 전체 문서 검토</button>}
              <button onClick={saveAll} disabled={!nDirty || saving}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-bold text-white ${nDirty ? 'bg-violet-600 hover:bg-violet-700' : 'bg-violet-300'}`}>
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {nDirty ? `모두 저장 (${nDirty})` : '모두 저장됨'}</button>
            </div>
          )}
          <button onClick={close} title="닫기 (Esc)" className="p-2 mb-1 rounded-lg text-slate-500 hover:bg-slate-100"><X size={18} /></button>
        </div>
        {editable && !review && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-2 border-b border-slate-200 bg-slate-50 text-xs">
            <span className="text-sm font-bold text-slate-800">{cur[3]}</span>
            <span className="text-slate-500">{pageMatch ? "실제 PPT 모양은 '이 쪽 미리 보기'(이 쪽 한 장) · 마지막 확인은 '전체 문서 검토'" : "마지막 확인은 '전체 문서 검토'"}</span>
            {pageMatch && (
              <button onClick={() => setPageOpen(o => !o)} title="저장 전 값까지 넣어 이 쪽 한 장만 실제 PPT 모양(PDF)으로 봅니다. 누를 때만 만듭니다"
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md font-bold border ${pageOpen ? 'border-violet-500 bg-violet-600 text-white' : 'border-violet-300 text-violet-700 bg-white hover:bg-violet-50'}`}>
                <Eye size={13} /> 이 쪽 미리 보기</button>
            )}
            <span className="flex-1" />
            {LEGEND.map(([cls, label]) => (
              <span key={label} className="inline-flex items-center gap-1.5 text-slate-600"><span className={`w-4 h-3 rounded-sm ${cls}`} />{label}</span>
            ))}
          </div>
        )}
        {error ? <Center><Warn>{error}</Warn></Center>
          : !ready ? <Center><Loader2 className="animate-spin text-violet-500" /> 구매 사양을 저장하는 중입니다…</Center>
            : (
              <div className="flex-1 flex min-h-0">
              <div className="flex-1 flex flex-col min-h-0 min-w-0">
                {editable && (
                  <>
                    <div className={paneCls('dbms')}><DbmsPane key={swKey} c={c} showToast={showToast} onDirty={onDirty.dbms} onDraft={onDraft.dbms} bindRef={dbmsRef} drafts={drafts} /></div>
                    <div className={paneCls('sw')}><SwPane key={swKey} c={c} showToast={showToast} onDirty={onDirty.sw} onDraft={onDraft.sw} bindRef={swRef} /></div>
                    <div className={paneCls('hw')}><HwPane key={swKey} c={c} showToast={showToast} onDirty={onDirty.hw} onDraft={onDraft.hw} bindRef={hwRef} /></div>
                    <div className={paneCls('res')}><ResourcePane c={c} showToast={showToast} onDirty={onDirty.res} onDraft={onDraft.res} bindRef={resRef} onSaved={() => setSwKey(k => k + 1)} /></div>
                    <div className={paneCls('rack')}><RackPane c={c} showToast={showToast} onDirty={onDirty.rack} onDraft={onDraft.rack} bindRef={rackRef} /></div>
                    {pptSeen && (
                      <div className={paneCls('ppt')}><PptPane c={c} showToast={showToast} onDirty={onDirty.ppt} onDraft={onDraft.ppt} bindRef={pptRef} drafts={drafts} onFocus={onPptFocus} /></div>
                    )}
                  </>
                )}
                {review && (
                  <PreviewPanel c={c} drafts={drafts} sig={sig} auto view={view} setView={setView} focus={focus}
                    onExcelEdit={editable ? onExcelEdit : null} />
                )}
              </div>
              {editable && !review && pageOpen && pageMatch && (
                <PagePreview key={tab} c={c} drafts={drafts} sig={sig} match={pageMatch} title={cur[3]} onClose={() => setPageOpen(false)} />
              )}
              </div>
            )}
      </div>
    </div>,
    document.body,
  );
}

function RackPane({ c, showToast, onDirty, onDraft, bindRef }) {
  const [data, setData] = useState({});
  const [saved, setSaved] = useState('{}');
  const [lay, setLay] = useState(null);
  const [versions, setVersions] = useState([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('load');
  const [undo, setUndo] = useState([]);
  const [sel, setSel] = useState(null);
  const [rackNo, setRackNo] = useState(1);
  // 장비 앞면 그림 (2026-12-23): 유지보수 랙 실장도와 같은 Visio 스텐실. 켜고 끄기도 유지보수 화면과 같은 설정
  const [showFaces, setShowFaces] = useState(readFacePref);
  const faceUrls = useFaceUrls((lay?.devices || []).map(d => d.face?.file), showFaces);
  const toggleFaces = () => { writeFacePref(!showFaces); setShowFaces(!showFaces); };
  const reqRef = useRef(0);

  const url = `/api/reviews/${c.id}/diagrams/rack/`;
  const load = useCallback(async () => {
    setBusy('load'); setError('');
    try {
      const d = await apiJson(url);
      setData(d.data || {}); setSaved(JSON.stringify(d.data || {})); setLay(d.layout); setVersions(d.versions || []);
    } catch (err) { setError(err.message); } finally { setBusy(''); }
  }, [url]);
  useEffect(() => { (async () => { await load(); })(); }, [load]);

  const dirty = JSON.stringify(data) !== saved;
  useEffect(() => { onDirty?.(dirty); }, [dirty, onDirty]);

  // 편집값을 바꾸면 서버에서 다시 계산 (저장은 하지 않음). 늦게 온 응답은 버린다
  const apply = useCallback(async (next, push = true) => {
    if (push) setUndo(u => [...u.slice(-49), JSON.stringify(data)]);
    setData(next);
    const id = ++reqRef.current;
    try {
      const d = await apiJson(`${url}calc/`, jsonBody('POST', { data: next }));
      if (id === reqRef.current) { setLay(d.layout); setData(d.data); }
    } catch (err) { showToast?.(err.message, 'error'); }
  }, [data, url, showToast]);

  const edit = (key, field, raw) => {
    const next = clone(data);
    next.units = next.units || {};
    const e = next.units[key] || {};
    const s = String(raw).trim();
    if (s === '' || Number.isNaN(Number(s))) delete e[field]; else e[field] = Math.max(0, Math.round(Number(s)));
    if (Object.keys(e).length) next.units[key] = e; else delete next.units[key];
    apply(next);
  };
  const editSpec = (no, field, v) => {
    const next = clone(data);
    next.spec = next.spec || {};
    const s = { ...(next.spec[no] || {}) };
    if (v.trim()) s[field] = v; else delete s[field];
    if (Object.keys(s).length) next.spec[no] = s; else delete next.spec[no];
    apply(next);
  };
  // 자리 이동: 처음 옮길 때 모든 장비의 지금 위치를 고정하고, 옮긴 장비만 새 자리로
  const moveTo = (dev, u, rack = dev.rack) => {
    const r = lay.racks[rack - 1];
    if (!r || u < 1 || u + dev.size - 1 > r.u) return false;
    const hit = lay.devices.some(o => o.key !== dev.key && o.rack === rack && o.u != null && u <= o.u + o.size - 1 && o.u <= u + dev.size - 1);
    if (hit) return false;
    const next = clone(data);
    next.units = next.units || {};
    lay.devices.forEach(o => { if (o.u != null) next.units[o.key] = { ...(next.units[o.key] || {}), u: o.u, rack: o.rack }; });
    next.units[dev.key] = { ...next.units[dev.key], u, rack };
    apply(next);
    return true;
  };
  // 직접 넣는 장비 (구매 사양에 없는 기존 장비 등, 2026-12-16)
  const addExtra = () => {
    const next = clone(data);
    const ex = next.extra || [];
    let i = 1;
    while (ex.some(x => x.key === `m${i}`)) i += 1;
    next.extra = [...ex, { key: `m${i}`, host: `기타 장비 ${i}`, kind: 'etc', model: '', size: 1 }];
    apply(next); setSel(`m${i}`);
  };
  const editExtra = (key, field, v) => {
    const next = clone(data);
    next.extra = (next.extra || []).map(x => (x.key === key ? { ...x, [field]: v } : x));
    apply(next);
  };
  const removeExtra = (key) => {
    const next = clone(data);
    next.extra = (next.extra || []).filter(x => x.key !== key);
    if (next.units) delete next.units[key];
    apply(next); setSel(null);
  };
  const autoPlace = () => {
    const next = clone(data);
    Object.values(next.units || {}).forEach(e => { delete e.u; delete e.rack; });
    Object.keys(next.units || {}).forEach(k => { if (!Object.keys(next.units[k]).length) delete next.units[k]; });
    apply(next);
  };
  const back = () => { if (!undo.length) return; const prev = JSON.parse(undo[undo.length - 1]); setUndo(u => u.slice(0, -1)); apply(prev, false); };
  const save = async () => {
    setBusy('save');
    try {
      const d = await apiJson(url, jsonBody('PUT', { data }));
      setData(d.data); setSaved(JSON.stringify(d.data)); setLay(d.layout); setVersions(d.versions || []);
      showToast?.('랙 실장도를 저장했습니다. PPT·엑셀 만들기에 반영됩니다.');
    } catch (err) { showToast?.(err.message, 'error'); } finally { setBusy(''); }
  };

  useEffect(() => { onDraft?.(dirty ? data : null); }, [dirty, data]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (bindRef) bindRef.current = { save: dirty ? save : null }; });

  const rack = lay?.racks?.[rackNo - 1];
  const devs = useMemo(() => (lay?.devices || []).filter(d => d.rack === rackNo), [lay, rackNo]);
  const selDev = lay?.devices?.find(d => d.key === sel);

  return (
    <>
        <div className="flex flex-wrap items-center gap-2 px-5 py-3 border-b border-slate-200">
          <div className="min-w-0 mr-auto">
            <div className="text-xs text-slate-500">✥ 장비 = 끌어서 U 위치 이동 · 노란 점선 칸 = 눌러서 바로 입력(비우면 자동값) · 합계·요약표 = 자동 집계(고칠 수 없음)</div>
          </div>
          <button onClick={toggleFaces} aria-pressed={showFaces}
            className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border text-sm ${showFaces ? 'border-blue-300 bg-blue-50 text-blue-700 font-semibold' : 'border-slate-200 text-slate-500 hover:text-slate-700'}`}
            title="장비 앞면 그림(Visio 스텐실)을 모델별로 보여 줍니다. 유지보수 랙 실장도와 같은 그림·같은 설정이고, 맞는 그림이 없는 모델은 기본 무늬로 그립니다">
            <ImageIcon size={14} /> 장비 그림
          </button>
          <FaceCheckButton source="review" className="py-1.5" />
          <Btn onClick={back} disabled={!undo.length}><Undo2 size={14} /> 한 단계 되돌리기</Btn>
          <Btn onClick={addExtra} disabled={!lay} title="구매 사양에 없는 장비(기존 장비·부속 등)를 랙에 직접 넣습니다"><Plus size={14} /> 장비 직접 추가</Btn>
          <Btn onClick={autoPlace} disabled={!lay}><Wand2 size={14} /> 자동 배치 다시</Btn>
          <Btn onClick={() => apply({})} disabled={!lay}><Eraser size={14} /> 모든 값 자동으로</Btn>
          <button onClick={save} disabled={!dirty || busy === 'save'}
            className={`inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-sm font-bold text-white ${dirty ? 'bg-violet-600 hover:bg-violet-700 ring-2 ring-amber-300' : 'bg-violet-300'}`}>
            {busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {dirty ? '저장' : '저장됨'}</button>
        </div>

        {busy === 'load' ? <Center><Loader2 className="animate-spin text-violet-500" /> 구매 사양으로 랙을 배치하는 중입니다…</Center>
          : error ? <Center><Warn>{error}</Warn></Center>
            : !lay?.devices?.length ? <Center>랙에 넣을 신규 장비(서버·스토리지·NW·KVM·SAN)가 구매 사양에 없습니다.</Center>
              : (
                <div className="flex-1 overflow-auto bg-slate-50">
                  {(lay.warnings.length > 0 || lay.stale.length > 0) && (
                    <div className="mx-5 mt-4 space-y-1">
                      {lay.warnings.map((w, i) => <Warn key={i}>{w}</Warn>)}
                      {lay.stale.length > 0 && <Warn>구매 사양에서 사라진 장비의 편집값 {lay.stale.length}개는 쓰지 않습니다. 저장하면 지워집니다.</Warn>}
                    </div>
                  )}
                  <div className="flex flex-wrap gap-6 p-5 items-start">
                    <div>
                      {lay.racks.length > 1 && (
                        <div className="flex gap-1 mb-2">
                          {lay.racks.map(r => (
                            <button key={r.no} onClick={() => setRackNo(r.no)}
                              className={`px-3 py-1 rounded-md text-xs font-bold ${r.no === rackNo ? 'bg-violet-600 text-white' : 'bg-white border border-slate-200 text-slate-600'}`}>랙 {r.no}</button>
                          ))}
                        </div>
                      )}
                      <RackSheet rack={rack} devs={devs} sel={sel} setSel={setSel} moveTo={moveTo} edit={edit} showFaces={showFaces} faceUrls={faceUrls} />
                    </div>
                    <div className="flex-1 min-w-[340px] max-w-[520px] space-y-4">
                      <Detail dev={selDev} racks={lay.racks} edit={edit} moveTo={moveTo} editExtra={editExtra} removeExtra={removeExtra} />
                      <Summary lay={lay} />
                      <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-2">
                        <div className="text-sm font-bold text-slate-700">SPEC (랙 {rackNo})</div>
                        {[['rack_size', 'Rack Size', rack.size_text], ['pdu', 'PDU', rack.pdu_text]].map(([f, label, val]) => (
                          <label key={f} className="flex items-center gap-2 text-sm">
                            <span className="w-20 shrink-0 text-slate-500">{label}</span>
                            <input defaultValue={val} key={`${rackNo}-${f}-${val}`} onBlur={e => e.target.value !== val && editSpec(String(rackNo), f, e.target.value)}
                              className={`flex-1 border rounded-md px-2 py-1.5 ${EDIT_CELL} ${data.spec?.[rackNo]?.[f] ? 'bg-amber-50 border-amber-300' : 'border-slate-200'}`} />
                          </label>
                        ))}
                        <p className="text-xs text-slate-500">ETC Rack 줄 Spec(예: 42U/600mm x 1075mm/32A PDU * 4ea)에서 읽습니다. 비우면 다시 자동.
                          {rack.pdu_capacity ? ` 총 ${rack.power.toLocaleString()}W / 이중화 기준 가용 ${rack.pdu_capacity.toLocaleString()}W (${Math.round(rack.power / rack.pdu_capacity * 100)}%)` : ''}</p>
                      </div>
                      <Versions versions={versions} cur={JSON.stringify(data)} onPick={(v) => apply(clone(v.data))} />
                    </div>
                  </div>
                </div>
              )}
    </>
  );
}

// 랙 그림 + 실장 표 (U 한 줄 = ROW px, 그림과 표가 같은 줄 높이)
function RackSheet({ rack, devs, sel, setSel, moveTo, edit, showFaces, faceUrls }) {
  const n = rack.u;
  const [drag, setDrag] = useState(null);
  const rowOf = (u) => n - u + 2;   // 1행 = 머리글
  const byTop = devs.map(d => ({ ...d, top: d.u + d.size - 1 }));
  const occupied = new Set(byTop.flatMap(d => Array.from({ length: d.size }, (_, i) => d.u + i)));
  // Product 칸: 같은 글이 이어지는 장비끼리 합침
  const products = [];
  [...byTop].sort((a, b) => b.top - a.top).forEach(d => {
    const label = d.product || '';
    const last = products[products.length - 1];
    if (last && last.label === label && last.bottom === d.top + 1 && label) { last.bottom = d.u; } else products.push({ label, top: d.top, bottom: d.u });
  });
  const onDown = (e, d) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    setDrag({ key: d.key, y0: e.clientY, u0: d.u, du: 0, moved: false });
  };
  const onMove = (e) => {
    if (!drag) return;
    const dy = e.clientY - drag.y0;
    setDrag(s => ({ ...s, du: -Math.round(dy / ROW), moved: s.moved || Math.abs(dy) > 3 }));
  };
  const onUp = (d) => {
    if (!drag) return;
    if (!drag.moved) setSel(d.key);
    else if (drag.du && !moveTo(d, drag.u0 + drag.du)) { /* 다른 장비와 겹치면 제자리 */ }
    else setSel(d.key);
    setDrag(null);
  };
  const cell = 'border-r border-b border-slate-200 flex items-center justify-center text-[12px] overflow-hidden whitespace-nowrap';
  return (
    <div className="relative bg-white border border-slate-300" style={{ display: 'grid', gridTemplateColumns: COLS, gridTemplateRows: `30px repeat(${n}, ${ROW}px) 26px`, width: 'max-content' }}>
      {['', 'No', 'Product', 'HOST', '전기', 'LAN', 'P.IP', 'V.IP', 'Private'].map((h, i) => (
        <div key={i} style={{ gridRow: 1, gridColumn: i + 1 }} className={`${cell} font-bold bg-indigo-50 ${i === 0 ? 'bg-transparent border-b-0' : ''}`}>{h}</div>
      ))}
      <div style={{ gridRow: `2 / span ${n}`, gridColumn: 1 }} className="bg-slate-100 border-x-[6px] border-slate-600" />
      {Array.from({ length: n }, (_, i) => n - i).map(u => (
        <div key={`no${u}`} style={{ gridRow: rowOf(u), gridColumn: 2 }} className={`${cell} text-slate-400`}>{u}</div>
      ))}
      {Array.from({ length: n }, (_, i) => n - i).filter(u => !occupied.has(u)).map(u => (
        [3, 4, 5, 6, 7, 8, 9].filter(col => col !== 3 || !products.some(p => p.label && u <= p.top && u >= p.bottom)).map(col => (
          <div key={`e${u}-${col}`} style={{ gridRow: rowOf(u), gridColumn: col }} className={cell} />
        ))
      ))}
      {products.map((p, i) => (
        <div key={`p${i}`} style={{ gridRow: `${rowOf(p.top)} / span ${p.top - p.bottom + 1}`, gridColumn: 3 }} className={`${cell} bg-indigo-50/60 whitespace-normal text-center leading-tight`}>{p.label}</div>
      ))}
      {byTop.map(d => {
        const span = { gridRow: `${rowOf(d.top)} / span ${d.size}` };
        const ed = (f) => d.edited.includes(f);
        const active = sel === d.key ? 'bg-indigo-100' : '';
        return [
          <div key={`h${d.key}`} style={{ ...span, gridColumn: 4 }} className={`${cell} ${active} px-1`} title={d.model}>{d.host}{d.existing && <span className="ml-1 text-[10px] text-slate-500" title="기존 장비 (랙 실장도·LAN/IP 별첨에 신규와 함께 들어갑니다)">(기존)</span>}</div>,
          ...VALUE_COLS.map(([f], i) => (
            <div key={`${f}${d.key}`} style={{ ...span, gridColumn: 5 + i }} className={`${cell} ${EDIT_CELL} ${ed(f) ? 'bg-amber-100' : active}`}>
              <NumInput value={d.val[f]} onCommit={(v) => edit(d.key, f, v)} label={`${d.host} ${f}`} />
            </div>
          )),
          <button key={`v${d.key}`} style={{ ...span, gridColumn: 8 }} onClick={() => setSel(d.key)} title="V.IP는 오른쪽에서 HA·VM으로 나눠 고칩니다"
            className={`${cell} ${EDIT_CELL} ${ed('ha') || ed('vm') ? 'bg-amber-100' : active}`}>{(d.val.ha + d.val.vm) || ''}</button>,
          <div key={`pv${d.key}`} style={{ ...span, gridColumn: 9 }} className={`${cell} ${EDIT_CELL} ${ed('priv') ? 'bg-amber-100' : active}`}>
            <NumInput value={d.val.priv} onCommit={(v) => edit(d.key, 'priv', v)} label={`${d.host} Private`} />
          </div>,
        ];
      })}
      {/* 랙 그림의 장비 (끌어서 이동) */}
      {byTop.map(d => {
        const isDrag = drag?.key === d.key && drag.moved;
        const shift = isDrag ? -drag.du * ROW : 0;
        const faceUrl = d.face ? faceUrls[d.face.file] : null;
        const kvm = showFaces && d.kind === 'kvm';   // KVM은 유지보수처럼 늘 KVM 앞면 그림
        const pictured = kvm || !!faceUrl;
        const host = d.host.replace(/^P4M-/, '');
        return (
          <div key={`r${d.key}`} onPointerDown={(e) => onDown(e, d)} onPointerMove={onMove} onPointerUp={() => onUp(d)}
            style={{ position: 'absolute', left: 8, width: 164, top: 30 + (n - d.top) * ROW + 1 + shift, height: d.size * ROW - 2, touchAction: 'none' }}
            className={`${pictured ? 'bg-slate-900 overflow-hidden' : `${KIND_STYLE[d.kind] || KIND_STYLE.server} justify-center`} rounded-sm flex items-center cursor-grab select-none shadow-inner
              ${sel === d.key ? 'outline outline-[3px] outline-yellow-400 z-10' : ''} ${isDrag ? 'opacity-80 z-20 cursor-grabbing' : ''}`}
            title={`${d.host} · ${d.model} · U${d.u}${d.size > 1 ? `–${d.top}` : ''} (끌어서 옮기기)${faceUrl && !kvm ? `\n그림: ${d.face.name}${d.face.generic ? ' (같은 제조사 기본 베젤)' : d.face.similar ? ' (비슷한 모델 그림)' : ''}` : ''}`}>
            {pictured ? (
              <>
                {kvm ? <KvmFace className="absolute inset-0 w-full h-full pointer-events-none select-none" />
                  : <img src={faceUrl} alt="" draggable={false} className="absolute inset-0 w-full h-full object-fill pointer-events-none select-none" />}
                <span className={`absolute left-1 top-1/2 -translate-y-1/2 max-w-[78%] truncate rounded-[3px] bg-black/70 text-white font-mono font-bold tracking-tight leading-tight px-1 ${d.size === 1 ? 'text-[9px]' : 'text-[10px] py-0.5'}`}>{host}{d.existing ? ' (기존)' : ''}</span>
              </>
            ) : <span className="text-[11px] font-bold text-white bg-black/35 px-1.5 rounded truncate max-w-[150px]">✥ {host}</span>}
          </div>
        );
      })}
      <div style={{ gridRow: n + 2, gridColumn: '4 / span 1' }} className={`${cell} font-bold bg-slate-100`} title="자동 집계 (고칠 수 없음)">합계</div>
      {['w', 'lan', 'pip', 'vip', 'priv'].map((k, i) => (
        <div key={k} style={{ gridRow: n + 2, gridColumn: 5 + i }} className={`${cell} font-bold bg-slate-100`}>
          {devs.reduce((s, d) => s + (k === 'vip' ? d.val.ha + d.val.vm : d.val[k]), 0)}{k === 'w' ? 'W' : ''}</div>
      ))}
    </div>
  );
}

function NumInput({ value, onCommit, label }) {
  return (
    <input key={value} defaultValue={value || ''} aria-label={label} inputMode="numeric"
      onBlur={e => String(e.target.value) !== String(value || '') && onCommit(e.target.value)}
      onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }}
      className="w-full h-full bg-transparent text-center outline-none focus:ring-2 focus:ring-violet-400" />
  );
}

const EXTRA_KINDS = [['etc', '기타 장비'], ['storage', '스토리지'], ['shelf', '디스크 선반(DAE)'], ['switch', '스위치'], ['server', '서버'], ['kvm', 'KVM']];
function Detail({ dev, racks, edit, moveTo, editExtra, removeExtra }) {
  if (!dev) {
    return <div className="bg-white rounded-xl border border-slate-200 p-4 text-sm text-slate-500">랙 그림이나 V.IP 칸을 누르면 자동값의 근거와 함께 여기서 고칠 수 있습니다.</div>;
  }
  const fieldVal = (f) => (f === 'size' ? dev.size : dev.val[f]);
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-4">
      <div className="text-base font-bold text-slate-800">{dev.host}{dev.existing && <span className="ml-1 text-xs font-normal text-slate-500">기존 장비</span>}</div>
      <div className="text-xs text-slate-500 mb-3">{[dev.maker, dev.model, `${dev.size}U`].filter(Boolean).join(' · ')}</div>
      {dev.manual && (
        <div className="rounded-lg border border-violet-200 bg-violet-50/40 p-2 mb-3 space-y-1.5 text-sm">
          <div className="flex items-center text-xs font-bold text-violet-700">직접 넣은 장비
            <button onClick={() => removeExtra(dev.key)} className="ml-auto inline-flex items-center gap-1 text-slate-500 hover:text-red-600"><Trash2 size={12} /> 삭제</button></div>
          {[['host', '이름'], ['model', '모델']].map(([f, l]) => (
            <label key={f} className="grid grid-cols-[48px_1fr] items-center gap-2"><span className="text-slate-500">{l}</span>
              <input key={`${dev.key}-${f}-${dev[f]}`} defaultValue={f === 'host' ? dev.host : dev.model} onBlur={e => e.target.value !== (f === 'host' ? dev.host : dev.model) && editExtra(dev.key, f, e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }} className="border border-slate-200 rounded-md px-2 py-1 bg-white" /></label>
          ))}
          <label className="grid grid-cols-[48px_1fr] items-center gap-2"><span className="text-slate-500">종류</span>
            <select value={dev.kind} onChange={e => editExtra(dev.key, 'kind', e.target.value)} className="border border-slate-200 rounded-md px-2 py-1 bg-white">
              {EXTRA_KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        </div>
      )}
      {dev.kind === 'storage' && (
        <div className="grid grid-cols-[80px_80px_1fr] gap-2 items-center py-1.5 text-sm">
          <span className="text-slate-600" title="디스크 선반(DAE). 심의에는 스토리지 1식으로 나와도 랙에는 선반이 따로 들어갑니다">디스크 선반</span>
          <input key={`${dev.key}-shelf-${dev.shelf}`} defaultValue={dev.shelf ?? 0} inputMode="numeric"
            onBlur={e => String(e.target.value) !== String(dev.shelf ?? 0) && edit(dev.key, 'shelf', e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }}
            className={`border rounded-md px-2 py-1 text-right ${EDIT_CELL} ${dev.edited.includes('shelf') ? 'bg-amber-50 border-amber-300' : 'border-slate-200'}`} />
          <span className="text-xs text-slate-500 leading-tight">자동 {dev.auto_shelf ?? 0} · {dev.why?.shelf}</span>
        </div>
      )}
      <div className="flex items-center gap-2 mb-3 text-sm">
        <Btn onClick={() => moveTo(dev, dev.u + 1)} title="한 칸 위로"><ChevronUp size={14} /></Btn>
        <Btn onClick={() => moveTo(dev, dev.u - 1)} title="한 칸 아래로"><ChevronDown size={14} /></Btn>
        <span>위치 <b>{dev.u != null ? `U${dev.u}${dev.size > 1 ? `–${dev.u + dev.size - 1}` : ''}` : '배치 못 함'}</b></span>
        {racks.length > 1 && (
          <select value={dev.rack || 1} onChange={e => {
            const r = Number(e.target.value);
            const top = racks[r - 1].u;
            for (let u = 1; u + dev.size - 1 <= top; u += 1) if (moveTo(dev, u, r)) break;
          }} className="ml-auto border border-slate-200 rounded-md px-2 py-1">
            {racks.map(r => <option key={r.no} value={r.no}>랙 {r.no}</option>)}
          </select>
        )}
      </div>
      {[['size', '크기(U)', `모델로 추정 ${dev.auto_size}U`], ...FIELDS.map(([f, l]) => [f, l, `자동 ${dev.auto[f]} · ${dev.why[f]}`])].map(([f, label, hint]) => (
        <div key={f} className="grid grid-cols-[80px_80px_1fr] gap-2 items-center py-1.5 border-t border-slate-100 text-sm">
          <span className="text-slate-600">{label}</span>
          <input key={`${dev.key}-${f}-${fieldVal(f)}`} defaultValue={fieldVal(f)} inputMode="numeric"
            onBlur={e => String(e.target.value) !== String(fieldVal(f)) && edit(dev.key, f, e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }}
            className={`border rounded-md px-2 py-1 text-right ${EDIT_CELL} ${dev.edited.includes(f) ? 'bg-amber-50 border-amber-300' : 'border-slate-200'}`} />
          <span className="text-xs text-slate-500 leading-tight">{hint}</span>
        </div>
      ))}
    </div>
  );
}

function Summary({ lay }) {
  return (
    <div className="bg-slate-50 rounded-xl border border-slate-200 p-4 space-y-3">
      <div className="text-sm font-bold text-slate-700">요약표 <span className="font-normal text-xs text-slate-500">실장 표를 집계 (직접 고치지 않음)</span></div>
      {lay.summary.map(t => (
        <table key={t.key} className="w-full text-xs border-collapse">
          <thead>
            <tr className="bg-indigo-700 text-white"><th className="text-left px-2 py-1">{t.title}</th><th className="px-2 text-right">{t.col}</th><th className="px-2 text-right">서버수</th><th className="px-2 text-right">합계</th></tr>
          </thead>
          <tbody>
            {t.rows.map((r, i) => (
              <tr key={i} className="border-b border-slate-100"><td className="px-2 py-1">{r.label}</td><td className="px-2 text-right">{r.per}{t.unit}</td><td className="px-2 text-right">{r.count}</td><td className="px-2 text-right">{r.total}{t.unit}</td></tr>
            ))}
            <tr className="bg-indigo-50 font-bold"><td className="px-2 py-1" colSpan={3}>총 합계</td><td className="px-2 text-right">{t.total}{t.unit}</td></tr>
          </tbody>
        </table>
      ))}
    </div>
  );
}

