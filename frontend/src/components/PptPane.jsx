import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Loader2, Save, Undo2, RotateCcw, RefreshCw, Type, Move } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { Btn, Center, Warn, Versions } from './diagramUi';
import { clone } from './diagramUtil';

/**
 * 구성도 편집 · PPT 문구·도형 탭 (2026-12-15)
 *  - PPT·엑셀 만들기로 나오는 PPT의 쪽마다 글(문구)과 도형 위치·크기를 값으로 고친다 (reviews/pptedit.py)
 *  - 왼쪽 쪽 목록 → 가운데 쪽 배치(도형 상자, 끌어서 옮기기) → 아래 고르는 도형의 글·위치(cm)
 *  - 자동값(엔진이 만든 값)은 저장하지 않고 고친 칸만 저장. 만들 때 엔진 결과 위에 덮어씀
 *  - 실제 모양은 오른쪽 슬라이드 미리 보기에서 (저장 전 값으로 다시 만듦)
 */
const POS = [['x', '가로 위치'], ['y', '세로 위치'], ['w', '너비'], ['h', '높이']];
const KIND = { shape: '도형', picture: '그림', table: '표', group: '묶음', line: '선' };

export default function PptPane({ c, showToast, onDirty, onDraft, bindRef, drafts, onFocus }) {
  const [lay, setLay] = useState(null);       // {slides, w, h, stale}
  const [edits, setEdits] = useState({});     // {쪽 키: {도형 키: {text, x, y, w, h}}}
  const [saved, setSaved] = useState('{}');
  const [versions, setVersions] = useState([]);
  const [slideKey, setSlideKey] = useState(null);
  const [sel, setSel] = useState(null);
  const [textOnly, setTextOnly] = useState(true);
  const [undo, setUndo] = useState([]);
  const [busy, setBusy] = useState('load');
  const [error, setError] = useState('');
  const url = `/api/reviews/${c.id}/diagrams/ppt/`;
  const draftRef = useRef(drafts);
  useEffect(() => { draftRef.current = drafts; }, [drafts]);

  const load = useCallback(async (keepEdits) => {
    setBusy('load'); setError('');
    try {
      const others = Object.fromEntries(Object.entries(draftRef.current || {}).filter(([k]) => k !== 'ppt'));
      const d = await apiJson(url, jsonBody('POST', { drafts: others }));
      setLay(d); setVersions(d.versions || []);
      const e = d.data?.slides || {};
      setSaved(JSON.stringify(e));
      if (!keepEdits) setEdits(clone(e));
      setSlideKey(k => (k && d.slides.some(s => s.key === k) ? k : (d.slides.find(s => s.shapes.some(x => x.text)) || d.slides[0])?.key ?? null));
    } catch (err) { setError(err.message); } finally { setBusy(''); }
  }, [url]);
  useEffect(() => { (async () => { await load(false); })(); }, [load]);

  const cur = JSON.stringify(edits);
  const dirty = !!lay && cur !== saved;
  useEffect(() => { onDirty?.(dirty); }, [dirty, onDirty]);
  useEffect(() => { onDraft?.(dirty ? { slides: edits } : null); }, [dirty, cur]);   // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    setBusy('save');
    try {
      const d = await apiJson(url, jsonBody('PUT', { data: { slides: edits } }));
      const e = d.data?.slides || {};
      setEdits(clone(e)); setSaved(JSON.stringify(e)); setVersions(d.versions || []); setUndo([]);
      showToast?.('PPT 문구·도형을 저장했습니다. PPT·엑셀 만들기에 반영됩니다.');
    } catch (err) { showToast?.(err.message, 'error'); } finally { setBusy(''); }
  };
  useEffect(() => { if (bindRef) bindRef.current = { save: dirty ? save : null }; });

  const slide = lay?.slides.find(s => s.key === slideKey);
  useEffect(() => { if (slide) onFocus?.(slide.no); }, [slide?.no]);   // eslint-disable-line react-hooks/exhaustive-deps
  const shapes = useMemo(() => (slide?.shapes || []).filter(s => !textOnly || (s.text && s.text.trim()) || edits[slide.key]?.[s.key]), [slide, textOnly, edits]);
  const selShape = slide?.shapes.find(s => s.key === sel);
  const val = (s, f) => edits[slideKey]?.[s.key]?.[f] ?? s[f];
  const edited = (s, f) => edits[slideKey]?.[s.key] && f in edits[slideKey][s.key];

  const push = () => setUndo(u => [...u.slice(-49), JSON.stringify(edits)]);
  const setField = (s, f, raw) => {
    push();
    setEdits(p => {
      const next = clone(p);
      const sl = next[slideKey] || {};
      const e = { ...(sl[s.key] || {}) };
      let v = raw;
      if (f !== 'text') v = raw === '' || raw == null || Number.isNaN(Number(raw)) ? null : Math.round(Number(raw) * 100) / 100;
      if (v == null || v === s[f]) delete e[f]; else e[f] = v;
      if (Object.keys(e).length) sl[s.key] = e; else delete sl[s.key];
      if (Object.keys(sl).length) next[slideKey] = sl; else delete next[slideKey];
      return next;
    });
  };
  const resetShape = (s) => { push(); setEdits(p => { const n = clone(p); if (n[slideKey]) { delete n[slideKey][s.key]; if (!Object.keys(n[slideKey]).length) delete n[slideKey]; } return n; }); };
  const back = () => { if (!undo.length) return; setEdits(JSON.parse(undo[undo.length - 1])); setUndo(u => u.slice(0, -1)); };

  if (busy === 'load' && !lay) return <Center><Loader2 className="animate-spin text-violet-500" /> PPT를 만들어 쪽·도형을 읽는 중입니다… (몇 초 걸립니다)</Center>;
  if (error && !lay) return <Center><Warn>{error}</Warn></Center>;
  if (!lay?.slides.length) return <Center>PPT에 쪽이 없습니다.</Center>;
  const nEdited = Object.values(edits).reduce((a, v) => a + Object.keys(v).length, 0);

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 px-4 py-2.5 border-b border-slate-200">
        <div className="text-xs text-slate-500 mr-auto max-w-[640px]">
          만든 PPT의 <b>글</b>과 <b>도형 위치·크기(cm)</b>를 쪽마다 고칩니다. 고친 칸만 저장되고 PPT·엑셀 만들기 때 엔진 결과 위에 덮어씁니다.
          모양은 오른쪽 슬라이드 미리 보기로 확인하세요. <span className="font-bold text-slate-700">고친 도형 {nEdited}개</span>
        </div>
        <Btn onClick={() => load(true)} disabled={busy === 'load'} title="다른 탭에서 고친 값(저장 전 포함)으로 PPT를 다시 만들어 쪽·도형 목록을 새로 읽습니다">
          <RefreshCw size={14} className={busy === 'load' ? 'animate-spin' : ''} /> 목록 다시 읽기</Btn>
        <Btn onClick={back} disabled={!undo.length}><Undo2 size={14} /> 되돌리기</Btn>
        <button onClick={save} disabled={!dirty || busy === 'save'}
          className={`inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-sm font-bold text-white ${dirty ? 'bg-violet-600 hover:bg-violet-700 ring-2 ring-amber-300' : 'bg-violet-300'}`}>
          {busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {dirty ? '저장' : '저장됨'}</button>
      </div>
      {lay.stale?.length > 0 && <div className="px-4 pt-2"><Warn>쪽·도형이 바뀌어 찾지 못한 편집값 {lay.stale.length}개는 쓰지 않습니다 (저장하면 지워짐): {lay.stale.slice(0, 3).join(', ')}{lay.stale.length > 3 ? ' …' : ''}</Warn></div>}
      <div className="flex-1 flex min-h-0">
        <nav className="w-52 shrink-0 border-r border-slate-200 overflow-y-auto text-xs">
          {lay.slides.map(s => {
            const n = Object.keys(edits[s.key] || {}).length;
            return (
              <button key={s.key} onClick={() => { setSlideKey(s.key); setSel(null); }}
                className={`w-full text-left px-3 py-2 border-b border-slate-100 ${s.key === slideKey ? 'bg-violet-50 text-violet-700 font-bold' : 'text-slate-600 hover:bg-slate-50'}`}>
                <span className="text-slate-400 mr-1">{s.no}</span>{s.title}
                {n > 0 && <span className="ml-1 px-1 rounded bg-amber-100 text-amber-800 font-normal">{n}</span>}
              </button>
            );
          })}
        </nav>
        <div className="flex-1 min-w-0 overflow-auto bg-slate-50 p-4 space-y-3">
          {slide && <SlideMap lay={lay} slide={slide} val={val} sel={sel} setSel={setSel}
            onMove={(s, x, y) => { push(); setEdits(p => moveEdit(p, slideKey, s, x, y)); }} edits={edits[slideKey] || {}} />}
          {selShape ? (
            <ShapeForm s={selShape} val={val} edited={edited} setField={setField} reset={() => resetShape(selShape)} />
          ) : <div className="bg-white rounded-xl border border-slate-200 p-3 text-sm text-slate-500">쪽 배치에서 도형을 누르거나 아래 목록에서 고를 도형을 누르세요.</div>}
          <div className="bg-white rounded-xl border border-slate-200">
            <div className="flex items-center gap-2 px-3 py-2 border-b border-slate-100 text-sm font-bold text-slate-700">
              도형 {shapes.length}개
              <label className="ml-auto inline-flex items-center gap-1 text-xs font-normal text-slate-500">
                <input type="checkbox" checked={textOnly} onChange={e => setTextOnly(e.target.checked)} /> 글 있는 도형만</label>
            </div>
            <div className="max-h-72 overflow-y-auto divide-y divide-slate-100">
              {shapes.map(s => {
                const e = edits[slideKey]?.[s.key];
                return (
                  <button key={s.key} onClick={() => setSel(s.key)}
                    className={`w-full text-left px-3 py-1.5 text-xs flex items-center gap-2 ${sel === s.key ? 'bg-violet-50' : 'hover:bg-slate-50'}`}>
                    {s.text ? <Type size={12} className="shrink-0 text-slate-400" /> : <Move size={12} className="shrink-0 text-slate-400" />}
                    <span className="shrink-0 text-slate-400 w-14 truncate">{KIND[s.kind] || s.kind}{s.top ? '' : '(묶음)'}</span>
                    <span className={`flex-1 truncate ${e ? 'text-amber-800 font-bold' : 'text-slate-700'}`}>{(val(s, 'text') || s.name || '').replace(/\n/g, ' / ')}</span>
                    {e && <span className="shrink-0 w-1.5 h-1.5 rounded-full bg-amber-500" title="고친 도형" />}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="max-w-[520px]"><Versions versions={versions} cur={JSON.stringify({ slides: edits })} onPick={(v) => { push(); setEdits(clone(v.data?.slides)); }} /></div>
        </div>
      </div>
    </>
  );
}

function moveEdit(p, slideKey, s, x, y) {
  const next = clone(p);
  const sl = next[slideKey] || {};
  const e = { ...(sl[s.key] || {}) };
  for (const [f, v] of [['x', x], ['y', y]]) { if (v === s[f]) delete e[f]; else e[f] = v; }
  if (Object.keys(e).length) sl[s.key] = e; else delete sl[s.key];
  if (Object.keys(sl).length) next[slideKey] = sl; else delete next[slideKey];
  return next;
}

// 쪽 배치: 쪽에 바로 놓인 도형을 상자로 (cm 비율 그대로). 끌어서 옮기면 x·y가 바뀜
function SlideMap({ lay, slide, val, sel, setSel, onMove, edits }) {
  const svg = useRef(null);
  const [drag, setDrag] = useState(null);
  const tops = slide.shapes.filter(s => s.top && s.w != null && s.h != null);
  const scale = () => { const r = svg.current?.getBoundingClientRect(); return r && r.width ? lay.w / r.width : 1; };
  const down = (e, s) => {
    e.stopPropagation();
    setSel(s.key);
    e.currentTarget.setPointerCapture(e.pointerId);
    setDrag({ key: s.key, x0: e.clientX, y0: e.clientY, dx: 0, dy: 0, k: scale() });
  };
  const move = (e) => { if (drag) setDrag(d => ({ ...d, dx: (e.clientX - d.x0) * d.k, dy: (e.clientY - d.y0) * d.k })); };
  const up = (s) => {
    if (drag && (Math.abs(drag.dx) > 0.05 || Math.abs(drag.dy) > 0.05)) {
      const r2 = (v) => Math.round(v * 100) / 100;
      onMove(s, r2(val(s, 'x') + drag.dx), r2(val(s, 'y') + drag.dy));
    }
    setDrag(null);
  };
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-3">
      <div className="text-xs text-slate-500 mb-2"><b className="text-slate-700">{slide.no}쪽 배치</b> · 상자 = 쪽에 놓인 도형 (글자는 첫 줄만). 끌어서 옮기기, 누르면 아래에서 글·위치 고치기. 노란 상자 = 고친 도형</div>
      <svg ref={svg} viewBox={`0 0 ${lay.w} ${lay.h}`} className="w-full border border-slate-300 bg-slate-50 touch-none select-none" style={{ aspectRatio: `${lay.w} / ${lay.h}` }}>
        {tops.map(s => {
          const isD = drag?.key === s.key;
          const x = val(s, 'x') + (isD ? drag.dx : 0), y = val(s, 'y') + (isD ? drag.dy : 0);
          const w = Math.max(val(s, 'w'), 0.05), h = Math.max(val(s, 'h'), 0.05);
          const first = (val(s, 'text') || '').split('\n')[0];
          const on = sel === s.key, ed = !!edits[s.key];
          return (
            <g key={s.key} onPointerDown={(e) => down(e, s)} onPointerMove={move} onPointerUp={() => up(s)} className="cursor-move">
              <rect x={x} y={y} width={w} height={h} rx={0.05}
                fill={ed ? '#fef3c7' : s.kind === 'picture' ? '#e2e8f0' : s.kind === 'table' ? '#e0e7ff' : '#ffffff'} fillOpacity={0.85}
                stroke={on ? '#7c3aed' : ed ? '#f59e0b' : '#94a3b8'} strokeWidth={on ? 0.08 : 0.03} />
              {first && h > 0.35 && <text x={x + 0.1} y={y + Math.min(h - 0.05, 0.42)} fontSize={Math.min(0.36, h * 0.8)} fill="#334155" className="pointer-events-none">{first.slice(0, Math.max(3, Math.floor(w / 0.3)))}</text>}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function ShapeForm({ s, val, edited, setField, reset }) {
  const any = s.text != null ? ['text', ...POS.map(p => p[0])].some(f => edited(s, f)) : POS.some(([f]) => edited(s, f));
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-3 space-y-2">
      <div className="flex items-center gap-2">
        <div className="text-sm font-bold text-slate-800 truncate">{s.name}</div>
        <span className="text-xs text-slate-500">{KIND[s.kind] || s.kind}{s.top ? '' : ' · 묶음 안 도형 (글만 고침)'}</span>
        {any && <Btn onClick={reset}><RotateCcw size={13} /> 자동값으로</Btn>}
      </div>
      {s.text != null && (
        <label className="block text-sm">
          <span className="text-xs text-slate-500">글 (줄마다 문단 하나, 줄의 첫 글자 서식을 씀)</span>
          <textarea key={`${s.key}-${val(s, 'text')}`} defaultValue={val(s, 'text')} rows={Math.min(8, Math.max(2, (val(s, 'text') || '').split('\n').length))}
            onBlur={e => e.target.value !== val(s, 'text') && setField(s, 'text', e.target.value)}
            className={`mt-1 w-full border rounded-md px-2 py-1.5 font-mono text-xs ${edited(s, 'text') ? 'bg-amber-50 border-amber-300' : 'border-slate-200'}`} />
          {edited(s, 'text') && <span className="text-[11px] text-slate-400">자동값: {s.text.replace(/\n/g, ' / ').slice(0, 120)}</span>}
        </label>
      )}
      {s.top && (
        <div className="grid grid-cols-4 gap-2">
          {POS.map(([f, label]) => (
            <label key={f} className="text-xs text-slate-500">{label} (cm)
              <input key={`${s.key}-${f}-${val(s, f)}`} defaultValue={val(s, f) ?? ''} inputMode="decimal"
                onBlur={e => String(e.target.value) !== String(val(s, f) ?? '') && setField(s, f, e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }}
                className={`mt-0.5 w-full border rounded-md px-2 py-1 text-right text-sm ${edited(s, f) ? 'bg-amber-50 border-amber-300' : 'border-slate-200'}`} />
            </label>
          ))}
        </div>
      )}
    </div>
  );
}
