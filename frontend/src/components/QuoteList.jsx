import { useCallback, useEffect, useRef, useState } from 'react';
import { Plus, Search, Loader2, X, ArrowLeft, Receipt, ClipboardList, CheckCircle2, Pencil } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { btnGhost, btnPrimary, input } from './reviewUi';
import SpecEditor from './SpecEditor';
import QuoteEditor from './QuoteEditor';

/**
 * H/W SPEC 산정 › 견적서 (2026-12-11)
 *  - 목록: 견적 건(PJT 코드가 있거나 견적 회차가 있는 심의건)
 *  - 신규 등록: PJT 코드(monday, 여러 개)·업무명·라인·제품 → 상세
 *  - 상세: '요청 사양'(구매 사양 입력. 나중에 SPEC 산정 메뉴로 옮김) / '견적'(IMPORT·EXPORT·DOWNLOAD, 업체 비교·채택)
 */
const won = (v) => (v == null ? '' : Math.round(v).toLocaleString('ko-KR'));
const day = (s) => (s ? s.slice(0, 10) : '');

export default function QuoteList({ showToast }) {
  const [items, setItems] = useState(null);
  const [q, setQ] = useState('');
  const [adding, setAdding] = useState(false);
  const [openId, setOpenId] = useState(null);
  const load = useCallback(() => {
    apiJson(`/api/reviews/quote-cases/${q ? `?q=${encodeURIComponent(q)}` : ''}`).then(d => setItems(d.items)).catch(err => showToast(err.message, 'error'));
  }, [q, showToast]);
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [load]);

  if (openId) return <QuoteCase id={openId} showToast={showToast} onBack={() => { setOpenId(null); load(); }} />;
  return (
    <div className="flex-1 min-w-0 space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="mr-auto">
          <div className="text-xs text-slate-500">H/W SPEC 산정</div>
          <h1 className="text-2xl font-bold text-slate-800 flex items-center gap-2"><Receipt size={22} className="text-violet-600" /> 견적서</h1>
        </div>
        <div className="relative">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
          <input className={`${input} pl-8 w-72`} value={q} onChange={e => setQ(e.target.value)} placeholder="업무명·PJT 코드·제품·라인 검색" />
        </div>
        <button className={`${btnPrimary} px-4 py-2`} onClick={() => setAdding(true)}><Plus size={16} /> 신규 등록</button>
      </div>
      <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-slate-500 text-xs">
            <tr>
              <th className="text-left px-4 py-2.5">PJT 코드</th><th className="text-left px-3">업무명</th><th className="text-left px-3">라인 · 제품</th>
              <th className="text-left px-3">회차</th><th className="text-left px-3">견적서</th><th className="text-right px-3">채택</th><th className="text-right px-4">수정일</th>
            </tr>
          </thead>
          <tbody>
            {items === null ? <tr><td colSpan={7} className="p-8 text-center"><Loader2 className="animate-spin inline text-violet-500" /></td></tr>
              : items.length === 0 ? <tr><td colSpan={7} className="p-8 text-center text-slate-500">{q ? '찾는 견적 건이 없습니다.' : "아직 견적 건이 없습니다. '신규 등록'으로 PJT 코드와 제품 정보를 넣어 시작해 주세요."}</td></tr>
                : items.map(it => (
                  <tr key={it.id} onClick={() => setOpenId(it.id)} className="border-t border-slate-100 hover:bg-violet-50/40 cursor-pointer">
                    <td className="px-4 py-2.5 font-mono text-xs">{it.pjts.length ? it.pjts.map(p => <div key={p}>{p}</div>) : <span className="text-slate-400">-</span>}</td>
                    <td className="px-3 font-medium text-slate-800">{it.title}{!it.item_count && <span className="ml-2 text-xs text-amber-600">사양 없음</span>}</td>
                    <td className="px-3 text-slate-600">{[it.line, it.product].filter(Boolean).join(' · ') || '-'}</td>
                    <td className="px-3 text-slate-600">{it.round ? `${it.round.no}차 · ${it.round.stage_label}` : '-'}</td>
                    <td className="px-3 text-slate-600">{it.quotes.length ? it.quotes.join(', ') : '-'}</td>
                    <td className="px-3 text-right whitespace-nowrap">{it.adopted ? <span className="text-emerald-700 font-medium"><CheckCircle2 size={13} className="inline mr-1" />{it.adopted.vendor} {won(it.adopted.total)}</span> : <span className="text-slate-400">-</span>}</td>
                    <td className="px-4 text-right text-slate-500 tabular-nums">{day(it.updated_at)}</td>
                  </tr>
                ))}
          </tbody>
        </table>
      </div>
      {adding && <NewQuoteCase onClose={() => setAdding(false)} showToast={showToast} onCreated={(c) => { setAdding(false); setOpenId(c.id); }} />}
    </div>
  );
}

// PJT 코드 여러 개 고르기 (monday PJT 표, 끝 01)
function PjtMulti({ value, onChange, onFirst }) {
  const [q, setQ] = useState('');
  const [list, setList] = useState([]);
  const [open, setOpen] = useState(false);
  const seq = useRef(0);
  useEffect(() => {
    const w = q.trim();
    if (w.length < 2) return undefined;
    const n = ++seq.current;
    const t = setTimeout(() => apiJson(`/api/core/pjt-codes/search/?q=${encodeURIComponent(w)}`)
      .then(r => { if (n === seq.current) { setList(r.codes || []); setOpen(true); } }).catch(() => {}), 200);
    return () => clearTimeout(t);
  }, [q]);
  const pick = (p) => {
    if (!value.some(v => v.toUpperCase() === p.code.toUpperCase())) {
      if (!value.length) onFirst?.(p);
      onChange([...value, p.code]);
    }
    setQ(''); setOpen(false);
  };
  return (
    <div>
      <div className="flex flex-wrap gap-1.5 mb-1.5">
        {value.map(code => (
          <span key={code} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-violet-50 border border-violet-200 text-violet-700 font-mono text-xs">
            {code}<button type="button" onClick={() => onChange(value.filter(v => v !== code))} aria-label={`${code} 빼기`}><X size={12} /></button>
          </span>
        ))}
      </div>
      <div className="relative">
        <input className={`${input} font-mono`} value={q} onChange={e => setQ(e.target.value)} placeholder="PJT 코드 검색 (예: SECT1, DMS25, H26)"
          onFocus={() => list.length && setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)} />
        {open && q.trim().length >= 2 && (
          <ul className="absolute z-10 mt-1 w-full max-h-60 overflow-auto bg-white border border-slate-200 rounded-lg shadow-lg text-sm">
            {list.length === 0 && <li className="px-3 py-2 text-slate-500">맞는 PJT 코드가 없습니다. 기준정보 › PJT 코드에서 monday 자료를 먼저 가져와 주세요.</li>}
            {list.map(p => (
              <li key={p.code} onMouseDown={e => { e.preventDefault(); pick(p); }} className="px-3 py-1.5 cursor-pointer hover:bg-violet-50 flex gap-2">
                <span className="font-mono font-semibold">{p.code}</span>
                <span className="text-xs text-slate-500 truncate">{[p.site && `사이트 ${p.site}`, p.monday_status].filter(Boolean).join(' · ')}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function NewQuoteCase({ onClose, onCreated, showToast }) {
  const [f, setF] = useState({ title: '', line: '', product: '', year: String(new Date().getFullYear()), pjts: [] });
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF(s => ({ ...s, [k]: v }));
  // 코드 형식 H26-SECT1-DMS25-01: 셋째 구간이 제품+버전 (DMS25)
  const fromPjt = (p) => setF(s => ({ ...s, line: s.line || p.line || '', product: s.product || p.code.split('-')[2] || p.product || '',
    year: p.sales_year || s.year }));
  const save = async () => {
    setBusy(true);
    try { onCreated(await apiJson('/api/reviews/quote-cases/', jsonBody('POST', f))); showToast('견적 건을 등록했습니다. 요청 사양을 입력한 뒤 견적서를 IMPORT해 주세요.'); }
    catch (err) { showToast(err.message, 'error'); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-[100] bg-slate-900/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white rounded-2xl shadow-2xl w-[560px] max-w-full p-6 space-y-4" onClick={e => e.stopPropagation()} role="dialog" aria-label="견적 신규 등록">
        <div className="flex items-center"><h2 className="text-lg font-bold text-slate-800 mr-auto">견적 신규 등록</h2>
          <button onClick={onClose} className="p-1.5 text-slate-400 hover:text-slate-700" aria-label="닫기"><X size={18} /></button></div>
        <label className="block text-sm font-medium text-slate-700">PJT 코드 <span className="text-xs font-normal text-slate-500">(monday에서 발급된 코드, 여러 개 가능)</span>
          <div className="mt-1"><PjtMulti value={f.pjts} onChange={v => set('pjts', v)} onFirst={fromPjt} /></div>
        </label>
        <label className="block text-sm font-medium text-slate-700">업무명
          <input className={`${input} mt-1`} value={f.title} onChange={e => set('title', e.target.value)} placeholder="예: 미국 테일러 ATOMS" autoFocus /></label>
        <div className="grid grid-cols-3 gap-3">
          <label className="text-sm font-medium text-slate-700">라인<input className={`${input} mt-1`} value={f.line} onChange={e => set('line', e.target.value)} /></label>
          <label className="text-sm font-medium text-slate-700">제품<input className={`${input} mt-1`} value={f.product} onChange={e => set('product', e.target.value)} /></label>
          <label className="text-sm font-medium text-slate-700">연도<input className={`${input} mt-1`} value={f.year} onChange={e => set('year', e.target.value)} /></label>
        </div>
        <p className="text-xs text-slate-500">PJT 코드를 고르면 라인·제품·연도를 코드에서 채웁니다. 등록한 뒤 상세 화면에서 요청 사양을 입력하고 견적서를 IMPORT합니다.</p>
        <div className="flex justify-end gap-2">
          <button className={btnGhost} onClick={onClose}>취소</button>
          <button className={btnPrimary} onClick={save} disabled={busy || !f.title.trim()}>{busy ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />} 등록</button>
        </div>
      </div>
    </div>
  );
}

function QuoteCase({ id, showToast, onBack }) {
  const [c, setC] = useState(null);
  const [tab, setTab] = useState(null);
  const [pjts, setPjts] = useState(null);   // 편집 중인 PJT 목록
  const editorRef = useRef(null);
  const load = useCallback(() => apiJson(`/api/reviews/${id}/`).then(setC).catch(err => showToast(err.message, 'error')), [id, showToast]);
  useEffect(() => { load(); }, [load]);
  const codes = c?.pjts || [];
  const shown = tab || (c && c.item_count ? 'quote' : 'spec');
  const beforeQuote = useCallback(async () => {
    if (editorRef.current?.isDirty()) await editorRef.current.save();
  }, []);
  const go = async (t) => {
    if (t === 'quote' && editorRef.current?.isDirty()) {
      try { await editorRef.current.save(); } catch (err) { showToast(err.message, 'error'); return; }
    }
    await load(); setTab(t);
  };
  const savePjts = async () => {
    try { const d = await apiJson(`/api/reviews/${id}/pjts/`, jsonBody('PUT', { pjts })); setC(x => ({ ...x, pjts: d.pjts })); setPjts(null); showToast('PJT 코드를 저장했습니다.'); }
    catch (err) { showToast(err.message, 'error'); }
  };
  if (!c) return <div className="flex-1 flex items-center justify-center"><Loader2 className="animate-spin text-violet-500" /></div>;
  return (
    <div className="flex-1 min-w-0 flex flex-col gap-4">
      <div className="flex flex-wrap items-start gap-3">
        <button className={btnGhost} onClick={onBack}><ArrowLeft size={14} /> 목록</button>
        <div className="mr-auto min-w-0">
          <div className="text-xs text-slate-500">H/W SPEC 산정 › 견적서</div>
          <h1 className="text-xl font-bold text-slate-800 truncate">{c.title}</h1>
          <div className="text-sm text-slate-500">{[c.line, c.product, c.year].filter(Boolean).join(' · ')}</div>
          {pjts === null ? (
            <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
              {codes.map(p => <span key={p} className="px-2 py-0.5 rounded-full bg-violet-50 border border-violet-200 text-violet-700 font-mono text-xs">{p}</span>)}
              <button onClick={() => setPjts(codes)} className="text-xs text-slate-500 hover:text-violet-700 inline-flex items-center gap-1"><Pencil size={11} /> PJT 코드 {codes.length ? '고치기' : '넣기'}</button>
            </div>
          ) : (
            <div className="mt-2 w-[480px] max-w-full space-y-2">
              <PjtMulti value={pjts} onChange={setPjts} />
              <div className="flex gap-2"><button className={btnPrimary} onClick={savePjts}>저장</button><button className={btnGhost} onClick={() => setPjts(null)}>취소</button></div>
            </div>
          )}
        </div>
      </div>
      <div className="flex gap-1 border-b border-slate-200" role="tablist">
        {[['spec', '요청 사양', ClipboardList], ['quote', '견적', Receipt]].map(([k, label, Icon]) => (
          <button key={k} role="tab" aria-selected={shown === k} onClick={() => go(k)}
            className={`inline-flex items-center gap-1.5 px-4 py-2 text-sm font-bold rounded-t-lg border-b-2 ${shown === k ? 'border-violet-600 text-violet-700 bg-violet-50' : 'border-transparent text-slate-500 hover:bg-slate-50'}`}>
            <Icon size={14} /> {label}{k === 'spec' && <span className="text-xs font-normal text-slate-400">({c.item_count}줄)</span>}
          </button>
        ))}
        <span className="ml-auto self-center text-xs text-slate-400">요청 사양은 나중에 'SPEC 산정' 메뉴로 옮겨집니다.</span>
      </div>
      {shown === 'spec'
        ? <SpecEditor ref={editorRef} c={c} showToast={showToast} onCaseChanged={(nc) => nc && setC(nc)} />
        : <QuoteEditor key={c.item_count} c={c} embedded beforeLoad={beforeQuote} onClose={() => {}} showToast={showToast} />}
    </div>
  );
}
