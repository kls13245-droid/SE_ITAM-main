import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Plus, Search, Loader2, X, ArrowLeft, Receipt, ClipboardList, CheckCircle2, Pencil, Wrench, RotateCcw, Trash2 } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { btnGhost, btnPrimary, input } from './reviewUi';
import SpecEditor from './SpecEditor';
import PjtMulti from './PjtMulti';
import QuoteEditor from './QuoteEditor';
import MenuIcon from './MenuIcon';
import DeleteConfirmModal from './DeleteConfirmModal';
import LinePicker from './LinePicker';

/**
 * H/W SPEC 산정 › 견적서 (2026-12-11)
 *  - 목록: 모든 심의건 (2026-12-22 강재규: PJT 코드·견적이 없는 건도. 견적 건 = 심의건이라 심의에서 만든 건도 바로 보임). 심의 상태도 같이 보임
 *  - 신규 등록: PJT 코드(monday, 여러 개)·업무명·라인·제품 → 상세
 *  - 상세: '요청 사양'(구매 사양 입력. 나중에 SPEC 산정 메뉴로 옮김) / '견적'(IMPORT·EXPORT·DOWNLOAD, 업체 비교·채택)
 *  - 유지보수 파츠 건 (2026-12-22): 장비 파츠 불량 등으로 받은 견적. 심의·요청 사양 없이 바로 IMPORT하고, 장애·유지보수 건과 이을 수 있다
 */
const won = (v) => (v == null ? '' : Math.round(v).toLocaleString('ko-KR'));
const day = (s) => (s ? s.slice(0, 10) : '');

const KINDS = [['', '전체'], ['REVIEW', '심의'], ['PARTS', '유지보수 파츠']];
const STATE_CLS = { WAIT: 'bg-slate-100 text-slate-600 border-slate-200', QUOTED: 'bg-blue-50 text-blue-700 border-blue-200',
  ADOPTED: 'bg-violet-50 text-violet-700 border-violet-200', DONE: 'bg-emerald-50 text-emerald-700 border-emerald-200' };
const PartsTag = () => <span className="inline-flex items-center gap-1 text-xs px-1.5 py-0.5 rounded border font-bold whitespace-nowrap bg-orange-50 text-orange-800 border-orange-200"><Wrench size={11} /> 유지보수 파츠</span>;
const PartsState = ({ s }) => <span className={`text-xs px-1.5 py-0.5 rounded border font-bold whitespace-nowrap ${STATE_CLS[s.key]}`}>{s.label}</span>;
const incidentLabel = (i) => [`[${i.kind_label}] ${i.title}`, i.asset || i.asset_name, i.occurred_on, i.status_label].filter(Boolean).join(' · ');

// 목록 필터 (2026-12-22): 기간은 견적일(없으면 등록일) 기준
const NO_FILTER = { year: '', quarter: '', month: '', site: '', line: '', product: '', title: '' };
// 라인 = 사업장 3자리 + 라인 3자리 (SEC C3W). 코드가 없는 예전 건만 적힌 라인명. 라인 3자리가 같아도 사업장이 다르면 다른 라인
const lineOf = (it) => (it.line_code ? `${it.line_code.slice(0, 3)} ${it.line_code.slice(3)}` : it.line);
const siteOf = (it) => it.line_code?.slice(0, 3) || '(없음)';
const quarterOf = (d) => String(Math.ceil(Number(d.slice(5, 7)) / 3));
const FILTERS = {
  year: ['연도', it => it.date.slice(0, 4), v => `${v}년`], quarter: ['분기', it => quarterOf(it.date), v => `${v}분기`],
  month: ['월', it => it.date.slice(5, 7), v => `${Number(v)}월`],
  site: ['사업장', siteOf, (v, names) => [v, names[v]].filter(Boolean).join(' ')], line: ['라인', it => lineOf(it) || '(없음)', (v, names) => [v, names[v]].filter(Boolean).join(' · ')],
  product: ['제품', it => it.product || '(없음)', v => v], title: ['업무', it => it.title, v => v],
};
const passes = (it, f, skip) => Object.entries(FILTERS).every(([k, [, get]]) => k === skip || !f[k] || get(it) === f[k]);
const PAGE = 20;

// 건 지우기 확인 창 (목록·상세 공통). 심의 견적 건은 ADB 심의와 같은 건이라 함께 지워짐
const deleteRequest = (c, showToast, onDone) => ({
  title: c.kind === 'PARTS' ? '유지보수 파츠 건 삭제' : '견적 건 삭제', target: c.title,
  warnings: ['올린 견적서 원본과 이 견적의 파츠 단가가 함께 지워집니다.',
    ...(c.kind === 'PARTS' ? [] : [`ADB 심의의 같은 건도 지워집니다: 구매 사양 ${c.item_count}줄, 만든 PPT·엑셀.`]),
    ...(c.passed ? [`심의가 '${c.status_label}' 상태인 건입니다.`] : [])],
  onConfirm: async (creds) => { await apiJson(`/api/reviews/${c.id}/`, jsonBody('DELETE', creds)); showToast(`'${c.title}' 건을 지웠습니다.`); onDone(); },
});

// focusId: 전체 검색·장애 건에서 연 견적 건 / newFor: 장애 건에서 '파츠 견적 등록' {id, title}
export default function QuoteList({ showToast, focusId = null, newFor = null, onOpenIncident, onOpenPrespec }) {
  const [items, setItems] = useState(null);
  const [sites, setSites] = useState({});   // 사업장 약어·'사업장 라인' → 이름
  const [q, setQ] = useState('');
  const [adding, setAdding] = useState(!!newFor);
  const [kind, setKind] = useState('');
  const [filter, setFilter] = useState(NO_FILTER);
  const [limit, setLimit] = useState(PAGE);
  const [deleting, setDeleting] = useState(null);
  const [openId, setOpenId] = useState(focusId);
  const load = useCallback(() => {
    apiJson(`/api/reviews/quote-cases/?${new URLSearchParams({ q })}`).then(d => { setItems(d.items); setSites({ ...d.sites, ...Object.fromEntries(d.items.filter(i => i.line_code && i.line !== i.line_code.slice(3)).map(i => [lineOf(i), i.line])) }); }).catch(err => showToast(err.message, 'error'));
  }, [q, showToast]);
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [load]);

  const byKind = useMemo(() => (items || []).filter(it => !kind || it.kind === kind), [items, kind]);
  const shown = useMemo(() => byKind.filter(it => passes(it, filter)), [byKind, filter]);
  const narrowed = Object.values(filter).some(Boolean);
  // 고를 수 있는 값은 다른 필터를 적용한 뒤 남은 것만 (건수 함께). 분기를 바꾸면 월을, 사업장을 바꾸면 라인을 비움
  const choices = (k) => {
    const n = {};
    for (const it of byKind) if (passes(it, filter, k)) { const v = FILTERS[k][1](it); n[v] = (n[v] || 0) + 1; }
    if (filter[k] && !n[filter[k]]) n[filter[k]] = 0;
    const list = Object.entries(n).sort(([a], [b]) => a.localeCompare(b, 'ko', { numeric: true }));
    return k === 'year' ? list.reverse() : list;
  };
  const pickFilter = (k, v) => { setFilter(f => ({ ...f, [k]: v, ...(k === 'quarter' && { month: '' }), ...(k === 'site' && { line: '' }) })); setLimit(PAGE); };

  if (openId) return <QuoteCase id={openId} showToast={showToast} onOpenIncident={onOpenIncident} onOpenPrespec={onOpenPrespec} onBack={() => { setOpenId(null); load(); }} />;
  return (
    <div className="flex-1 min-w-0 space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="mr-auto">
          <div className="text-xs text-slate-500">H/W SPEC 산정</div>
          <h1 className="text-2xl font-bold text-slate-800 flex items-center gap-2"><MenuIcon view="quotes" size={22} /> 견적서</h1>
        </div>
        <div className="relative">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
          <input className={`${input} pl-8 w-72`} value={q} onChange={e => setQ(e.target.value)} placeholder="업무명·PJT 코드·제품·라인 검색" />
        </div>
        <button className={`${btnPrimary} px-4 py-2`} onClick={() => setAdding(true)}><Plus size={16} /> 신규 등록</button>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="건 구분">
        {KINDS.map(([k, label]) => (
          <button key={k} onClick={() => { setKind(k); setLimit(PAGE); }} aria-pressed={kind === k}
            className={`px-3 py-1 rounded-full text-sm border ${kind === k ? 'bg-violet-600 border-violet-600 text-white font-bold' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{label}</button>
        ))}
      </div>
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="필터">
          {Object.entries(FILTERS).map(([k, [label, , show]]) => (
            <select key={k} value={filter[k]} onChange={e => pickFilter(k, e.target.value)} aria-label={`${label} 필터`} title={['year', 'quarter', 'month'].includes(k) ? '견적일 기준 (견적이 없으면 등록일)' : undefined}
              className={`max-w-[180px] border rounded-lg px-2 py-1.5 text-sm ${filter[k] ? 'border-violet-500 bg-violet-50 text-violet-800 font-bold' : 'bg-white border-slate-200 text-slate-600'}`}>
              <option value="">{label} 전체</option>
              {choices(k).map(([v, n]) => <option key={v} value={v}>{show(v, sites)} ({n})</option>)}
            </select>
          ))}
          {narrowed && <button onClick={() => { setFilter(NO_FILTER); setLimit(PAGE); }} className="text-sm text-slate-600 hover:text-violet-700 inline-flex items-center gap-1"><X size={13} /> 필터 지우기</button>}
        </div>
        {items && <span className="ml-auto text-sm text-slate-500">{shown.length}건{shown.length !== items.length && ` / 전체 ${items.length}건`}</span>}
      </div>
      <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-slate-500 text-xs">
            <tr>
              <th className="text-left px-4 py-2.5">PJT 코드</th><th className="text-left px-3">업무명</th><th className="text-left px-3">라인 · 제품</th>
              <th className="text-left px-3">상태</th><th className="text-left px-3">회차</th><th className="text-left px-3">견적서</th><th className="text-right px-3">채택 (VAT 별도)</th><th className="text-right px-3" title="받은 견적서의 가장 늦은 견적일. 없으면 등록일">견적일</th><th className="text-right px-3">수정일</th><th className="w-12"><span className="sr-only">삭제</span></th>
            </tr>
          </thead>
          <tbody>
            {items === null ? <tr><td colSpan={10} className="p-8 text-center"><Loader2 className="animate-spin inline text-violet-500" /></td></tr>
              : shown.length === 0 ? <tr><td colSpan={10} className="p-8 text-center text-slate-500">{q || kind || narrowed ? '찾는 견적 건이 없습니다.' : "아직 견적 건이 없습니다. '신규 등록'으로 PJT 코드와 제품 정보를 넣어 시작해 주세요."}</td></tr>
                : shown.slice(0, limit).map(it => (
                  <tr key={it.id} onClick={() => setOpenId(it.id)} className="border-t border-slate-100 hover:bg-violet-50/40 cursor-pointer">
                    <td className="px-4 py-2.5 font-mono text-xs whitespace-nowrap">{it.pjts.length ? it.pjts.map(p => <div key={p}>{p}</div>) : it.kind === 'PARTS' ? '-' : <span className="font-sans text-amber-600">PJT 코드 없음</span>}</td>
                    <td className="px-3 font-medium text-slate-800">{it.title}{it.kind !== 'PARTS' && !it.item_count && <span className="ml-2 text-xs text-amber-600">사양 없음</span>}
                      {it.incident && <div className="text-xs font-normal text-slate-500">[{it.incident.kind_label}] {it.incident.title}</div>}</td>
                    <td className="px-3 text-slate-600"><span className="whitespace-nowrap">{[lineOf(it), it.product].filter(Boolean).join(' · ') || '-'}</span>{it.line_code && it.line !== it.line_code.slice(3) && <div className="text-xs text-slate-500">{it.line}</div>}</td>
                    <td className="px-3 whitespace-nowrap">{it.kind === 'PARTS' ? <span className="inline-flex gap-1"><PartsTag /><PartsState s={it.parts_state} /></span>
                      : <span className={`text-xs px-1.5 py-0.5 rounded border font-bold ${it.passed ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-slate-100 text-slate-600 border-slate-200'}`}>심의 {it.status_label}</span>}</td>
                    <td className="px-3 text-slate-600 whitespace-nowrap">{it.round ? `${it.round.no}차 · ${it.round.stage_label}` : '-'}</td>
                    <td className="px-3 text-slate-600">{it.quotes.length ? it.quotes.join(', ') : '-'}</td>
                    <td className="px-3 text-right whitespace-nowrap">{it.adopted ? <span className="text-emerald-700 font-medium"><CheckCircle2 size={13} className="inline mr-1" />{it.adopted.vendor} {won(it.adopted.total)}</span> : <span className="text-slate-400">-</span>}</td>
                    <td className="px-3 text-right text-slate-600 tabular-nums whitespace-nowrap">{it.date_src === 'created' && <span className="text-xs text-slate-400 mr-1">등록</span>}{it.date}</td>
                    <td className="px-3 text-right text-slate-500 tabular-nums whitespace-nowrap">{day(it.updated_at)}</td>
                    <td className="pr-3 text-right"><button onClick={e => { e.stopPropagation(); setDeleting(it); }} title="삭제" aria-label={`${it.title} 삭제`} className="p-1.5 rounded text-slate-400 hover:text-red-600 hover:bg-red-50"><Trash2 size={14} /></button></td>
                  </tr>
                ))}
          </tbody>
        </table>
      </div>
      {shown.length > limit && <div className="text-center"><button className={btnGhost} onClick={() => setLimit(n => n + PAGE)}>더 보기 ({shown.length - limit}건 남음)</button></div>}
      {deleting && <DeleteConfirmModal onClose={() => setDeleting(null)} request={deleteRequest(deleting, showToast, load)} />}
      {adding && <NewQuoteCase newFor={newFor} onClose={() => setAdding(false)} showToast={showToast} onCreated={(c) => { setAdding(false); setOpenId(c.id); }} />}
    </div>
  );
}

// 장애·유지보수 건 고르기 (진행 중인 건을 위로)
function IncidentSelect({ value, onChange, showToast }) {
  const [items, setItems] = useState(null);
  useEffect(() => { apiJson('/api/incidents/?year=0').then(d => setItems([...d.items].sort((a, b) => (a.status === 'DONE') - (b.status === 'DONE')))).catch(err => showToast(err.message, 'error')); }, [showToast]);
  return (
    <select className={input} value={value || ''} onChange={e => onChange(Number(e.target.value) || null, items.find(i => i.id === Number(e.target.value)))} disabled={!items} aria-label="장애·유지보수 건">
      <option value="">{items ? '연결 안 함' : '불러오는 중…'}</option>
      {(items || []).map(i => <option key={i.id} value={i.id}>{incidentLabel(i)}</option>)}
    </select>
  );
}

// 업무명·라인·제품·연도 (신규 등록·고치기 공통). 라인명은 서버가 코드로 정함
function CaseFields({ f, set, pjts, noProduct = false }) {
  const setLine = (code) => { set('line_code', code); set('line', ''); };
  return (
    <>
      <label className="block text-sm font-medium text-slate-700">업무명
        <input className={`${input} mt-1`} value={f.title} onChange={e => set('title', e.target.value)} placeholder={f.kind === 'PARTS' ? '예: 5L DM 메인보드 교체' : '예: 미국 테일러 ATOMS'} autoFocus /></label>
      <div className="grid grid-cols-3 gap-3">
        <div className="text-sm font-medium text-slate-700">라인<div className="mt-1"><LinePicker value={f.line_code} text={f.line} pjts={pjts} onChange={v => setLine(v)} /></div></div>
        <label className="text-sm font-medium text-slate-700">제품<input className={`${input} mt-1 disabled:bg-slate-50`} value={f.product} disabled={noProduct} title={noProduct ? '과제가 여러 개인 심의건은 ADB 심의에서 고칩니다' : undefined} onChange={e => set('product', e.target.value)} /></label>
        <label className="text-sm font-medium text-slate-700">연도<input className={`${input} mt-1`} value={f.year} onChange={e => set('year', e.target.value)} /></label>
      </div>
      <p className="text-xs text-slate-500">라인은 {pjts.length ? 'PJT 코드에서 가져옵니다.' : 'PJT 코드에 있는 라인 중에서 고릅니다.'} 화면과 심의에는 라인명, 파일 이름에는 3자리 코드를 씁니다.</p>
    </>
  );
}

// 업무명·라인·제품·연도 고치기 (PUT /api/reviews/<id>/)
function EditCase({ c, onClose, onSaved, showToast }) {
  const [f, setF] = useState({ kind: c.kind, title: c.title, line: c.line, line_code: c.line_code, product: c.product, year: c.year });
  const save = async () => {
    const { title, line, line_code, product, year } = f;
    try { onSaved(await apiJson(`/api/reviews/${c.id}/`, jsonBody('PUT', { title, year, line, line_code, ...(c.projects?.length ? {} : { product }) }))); showToast('고쳤습니다.'); }
    catch (err) { showToast(err.message, 'error'); }
  };
  return (
    <div className="fixed inset-0 z-[100] bg-slate-900/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white rounded-2xl shadow-2xl w-[560px] max-w-full p-6 space-y-4" onClick={e => e.stopPropagation()} role="dialog" aria-label="기본 정보 고치기">
        <h2 className="text-lg font-bold text-slate-800">기본 정보 고치기</h2>
        <CaseFields f={f} set={(k, v) => setF(s => ({ ...s, [k]: v }))} pjts={c.pjts} noProduct={!!c.projects?.length} />
        <div className="flex justify-end gap-2"><button className={btnGhost} onClick={onClose}>취소</button>
          <button className={btnPrimary} onClick={save} disabled={!f.title.trim()}>저장</button></div>
      </div>
    </div>
  );
}

function NewQuoteCase({ onClose, onCreated, showToast, newFor }) {
  const [f, setF] = useState({ title: '', line: '', line_code: '', product: '', year: String(new Date().getFullYear()), pjts: [],
    kind: newFor ? 'PARTS' : 'REVIEW', incident: newFor?.id || null, ...(newFor && { title: newFor.title }) });
  const isParts = f.kind === 'PARTS';
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF(s => ({ ...s, [k]: v }));
  // 코드 형식 H26-SECT1-DMS25-01: 셋째 구간이 제품+버전 (DMS25)
  const fromPjt = (p) => {
    setF(s => ({ ...s, product: s.product || p.code.split('-')[2] || p.product || '', year: p.sales_year || s.year }));
  };
  const save = async () => {
    setBusy(true);
    try { onCreated(await apiJson('/api/reviews/quote-cases/', jsonBody('POST', { ...f, incident: isParts ? f.incident : null }))); showToast(isParts ? '유지보수 파츠 건을 등록했습니다. 견적서를 바로 IMPORT해 주세요.' : '견적 건을 등록했습니다. 요청 사양을 입력한 뒤 견적서를 IMPORT해 주세요.'); }
    catch (err) { showToast(err.message, 'error'); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-[100] bg-slate-900/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white rounded-2xl shadow-2xl w-[560px] max-w-full p-6 space-y-4" onClick={e => e.stopPropagation()} role="dialog" aria-label="견적 신규 등록">
        <div className="flex items-center"><h2 className="text-lg font-bold text-slate-800 mr-auto">견적 신규 등록</h2>
          <button onClick={onClose} className="p-1.5 text-slate-400 hover:text-slate-700" aria-label="닫기"><X size={18} /></button></div>
        <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="건 구분">
          {[['REVIEW', '심의 견적', '신규·증설 장비. 요청 사양을 넣고 심의로 이어집니다'], ['PARTS', '유지보수 파츠', '파츠 불량·교체. 심의와 요청 사양 없이 바로 올립니다']].map(([k, label, hint]) => (
            <button key={k} type="button" role="radio" aria-checked={f.kind === k} onClick={() => setF(s => ({ ...s, kind: k, pjts: k === 'PARTS' ? s.pjts : s.pjts.filter(c => c.endsWith('01')) }))}
              className={`text-left rounded-xl border px-3 py-2 ${f.kind === k ? 'border-violet-500 bg-violet-50 ring-1 ring-violet-500' : 'border-slate-200 hover:bg-slate-50'}`}>
              <div className="text-sm font-bold text-slate-800">{label}</div><div className="text-xs text-slate-500">{hint}</div></button>
          ))}
        </div>
        {isParts && <label className="block text-sm font-medium text-slate-700">장애·유지보수 건 <span className="text-xs font-normal text-slate-500">(선택)</span>
          <div className="mt-1"><IncidentSelect value={f.incident} showToast={showToast} onChange={(id, i) => setF(s => ({ ...s, incident: id, title: s.title || i?.title || '' }))} /></div></label>}
        <label className="block text-sm font-medium text-slate-700">PJT 코드 <span className="text-xs font-normal text-slate-500">({isParts ? '선택, 유지보수 51 등 모든 코드' : 'monday에서 발급된 코드'}, 여러 개 가능)</span>
          <div className="mt-1"><PjtMulti all={isParts} value={f.pjts} onChange={v => set('pjts', v)} onFirst={fromPjt} /></div>
        </label>
        <CaseFields f={f} set={set} pjts={f.pjts} />
        <p className="text-xs text-slate-500">PJT 코드를 고르면 라인·제품·연도를 코드에서 채웁니다. {isParts ? '등록하면 바로 견적서를 IMPORT할 수 있습니다.' : '등록한 뒤 상세 화면에서 요청 사양을 입력하고 견적서를 IMPORT합니다.'} 단가만 모을 견적서는 등록하지 말고 '파츠 단가' 탭에서 올려 주세요.</p>
        <div className="flex justify-end gap-2">
          <button className={btnGhost} onClick={onClose}>취소</button>
          <button className={btnPrimary} onClick={save} disabled={busy || !f.title.trim()}>{busy ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />} 등록</button>
        </div>
      </div>
    </div>
  );
}

function QuoteCase({ id, showToast, onBack, onOpenIncident, onOpenPrespec }) {
  const [c, setC] = useState(null);
  const [tab, setTab] = useState(null);
  const [pjts, setPjts] = useState(null);   // 편집 중인 PJT 목록
  const [linking, setLinking] = useState(false);   // 장애 건 고르는 중
  const [deleting, setDeleting] = useState(false);
  const [editing, setEditing] = useState(false);
  const editorRef = useRef(null);
  const load = useCallback(() => apiJson(`/api/reviews/${id}/`).then(setC).catch(err => showToast(err.message, 'error')), [id, showToast]);
  useEffect(() => { load(); }, [load]);
  const codes = c?.pjts || [];
  const isParts = c?.kind === 'PARTS';
  const shown = isParts ? 'quote' : tab || (c && c.item_count ? 'quote' : 'spec');
  const beforeQuote = useCallback(async () => {
    if (editorRef.current?.isDirty()) await editorRef.current.save();
  }, []);
  const go = async (t) => {
    if (t === 'quote' && editorRef.current?.isDirty()) {
      try { await editorRef.current.save(); } catch (err) { showToast(err.message, 'error'); return; }
    }
    await load(); setTab(t);
  };
  const setParts = async (payload, ok) => {
    try { setC(await apiJson(`/api/reviews/${id}/parts/`, jsonBody('PUT', payload))); setLinking(false); showToast(ok); }
    catch (err) { showToast(err.message, 'error'); }
  };
  const savePjts = async () => {
    try { const d = await apiJson(`/api/reviews/${id}/pjts/`, jsonBody('PUT', { pjts })); setC(x => ({ ...x, ...d })); setPjts(null); showToast('PJT 코드를 저장했습니다.'); }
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
          <div className="text-sm text-slate-500">{[lineOf(c), c.line_code && c.line !== c.line_code.slice(3) && c.line, c.product, c.year].filter(Boolean).join(' · ')}
            {isParts ? <span className="ml-2 inline-flex gap-1 align-middle"><PartsTag /><PartsState s={c.parts_state} /></span>
              : <span className={`ml-2 text-xs px-1.5 py-0.5 rounded border font-bold ${c.passed ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-slate-100 text-slate-600 border-slate-200'}`}>심의 {c.status_label}</span>}
            <button onClick={() => setEditing(true)} className="ml-2 text-xs text-slate-500 hover:text-violet-700 inline-flex items-center gap-1"><Pencil size={11} /> 고치기</button></div>
          {isParts && (linking ? (
            <div className="mt-2 flex gap-2 w-[560px] max-w-full"><IncidentSelect value={c.incident?.id} showToast={showToast} onChange={(v) => setParts({ incident: v }, v ? '장애·유지보수 건과 연결했습니다.' : '연결을 풀었습니다.')} />
              <button className={btnGhost} onClick={() => setLinking(false)}>취소</button></div>
          ) : (
            <div className="mt-1.5 flex flex-wrap items-center gap-2 text-sm">
              {c.incident && <button className="text-blue-700 hover:underline text-left" onClick={() => onOpenIncident?.(c.incident.id)} title="장애·유지보수 건 열기">{incidentLabel(c.incident)}</button>}
              <button onClick={() => setLinking(true)} className="text-xs text-slate-500 hover:text-violet-700 inline-flex items-center gap-1"><Pencil size={11} /> 장애·유지보수 건 {c.incident ? '바꾸기' : '연결하기'}</button>
            </div>
          ))}
          {pjts === null ? (
            <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
              {codes.map(p => <span key={p} className="px-2 py-0.5 rounded-full bg-violet-50 border border-violet-200 text-violet-700 font-mono text-xs">{p}</span>)}
              <button onClick={() => setPjts(codes)} className="text-xs text-slate-500 hover:text-violet-700 inline-flex items-center gap-1"><Pencil size={11} /> PJT 코드 {codes.length ? '고치기' : '넣기'}</button>
            </div>
          ) : (
            <div className="mt-2 w-[480px] max-w-full space-y-2">
              <PjtMulti all={isParts} value={pjts} onChange={setPjts} />
              <div className="flex gap-2"><button className={btnPrimary} onClick={savePjts}>저장</button><button className={btnGhost} onClick={() => setPjts(null)}>취소</button></div>
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
            {isParts && (c.status === 'DONE' ? <button className={btnGhost} onClick={() => setParts({ done: false }, '진행 중으로 되돌렸습니다.')}><RotateCcw size={14} /> 진행으로 되돌리기</button>
              : <button className={btnPrimary} onClick={() => setParts({ done: true }, '완료로 처리했습니다.')}><CheckCircle2 size={14} /> 완료 처리</button>)}
            <button className={btnGhost} onClick={() => setDeleting(true)} title="이 건 삭제"><Trash2 size={14} /> 삭제</button>
        </div>
      </div>
      {deleting && <DeleteConfirmModal onClose={() => setDeleting(false)} request={deleteRequest(c, showToast, onBack)} />}
      {editing && <EditCase c={c} onClose={() => setEditing(false)} showToast={showToast} onSaved={(nc) => { setC(nc); setEditing(false); }} />}
      {!isParts && <div className="flex gap-1 border-b border-slate-200" role="tablist">
        {[['spec', c.prespec ? '가견적 사양' : '요청 사양', ClipboardList], ['quote', '견적', Receipt]].map(([k, label, Icon]) => (
          <button key={k} role="tab" aria-selected={shown === k} onClick={() => go(k)}
            className={`inline-flex items-center gap-1.5 px-4 py-2 text-sm font-bold rounded-t-lg border-b-2 ${shown === k ? 'border-violet-600 text-violet-700 bg-violet-50' : 'border-transparent text-slate-500 hover:bg-slate-50'}`}>
            <Icon size={14} /> {label}{k === 'spec' && <span className="text-xs font-normal text-slate-400">({c.item_count}줄)</span>}
          </button>
        ))}
        {c.prespec
          ? <button className="ml-auto self-center text-xs text-indigo-700 hover:underline inline-flex items-center gap-1" onClick={() => onOpenPrespec?.(c.prespec.id)}
            title="이 건을 만든 가SPEC 열기">가SPEC <b className="font-mono">{c.prespec.no}</b>에서 넘김{c.prespec.supply ? <> · 가견적 공급가 <b>{Math.round(c.prespec.supply).toLocaleString('ko-KR')}</b> (예비비 {c.prespec.contingency}% 포함 {Math.round(c.prespec.total || 0).toLocaleString('ko-KR')})</> : ''} ↗</button>
          : <span className="ml-auto self-center text-xs text-slate-400">요청 사양은 나중에 'SPEC 산정' 메뉴로 옮겨집니다.</span>}
      </div>}
      {shown === 'spec'
        ? <SpecEditor ref={editorRef} c={c} showToast={showToast} onCaseChanged={(nc) => nc && setC(nc)} />
        : <QuoteEditor key={`${c.kind}-${c.item_count}`} c={c} onAnyChange={load} embedded beforeLoad={beforeQuote} onClose={() => {}} showToast={showToast} />}
    </div>
  );
}
